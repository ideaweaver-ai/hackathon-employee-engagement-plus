"""Slack ingestion module using Socket Mode for real-time and backfill."""

import asyncio
import json
import time
from datetime import datetime, date, timezone, timedelta
from typing import List, Dict, Any, Optional, Set
import pytz
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError
from sqlalchemy.orm import Session
from sqlalchemy import and_, or_

from .config import Config, get_enabled_channels, should_skip_message
from .db import get_db_session
from .models import Message, Reaction, User, Channel
from .sentiment import analyze_message
from .utils import slack_ts_to_datetime, is_after_hours


class SlackIngester:
    """Slack message and reaction ingester with real-time and backfill capabilities."""
    
    def __init__(self):
        """Initialize Slack ingester with Socket Mode."""
        self.client = WebClient(token=Config.SLACK_BOT_TOKEN)
        self.app = App(
            token=Config.SLACK_BOT_TOKEN,
            # Socket Mode doesn't use signing secret
        )
        
        self.socket_handler = None
        self.running = False
        
        # Cache for users and channels
        self.users_cache: Dict[str, Dict] = {}
        self.channels_cache: Dict[str, Dict] = {}
        
        # Rate limiting
        self.last_api_call = 0
        self.min_api_interval = 1.0  # Minimum seconds between API calls
        
        self._setup_event_handlers()
    
    def _setup_event_handlers(self) -> None:
        """Set up Slack event handlers."""
        
        @self.app.event("message")
        def handle_message_events(event, say, logger):
            """Handle incoming message events."""
            try:
                self._process_message_event(event)
            except Exception as e:
                logger.error(f"Error processing message event: {e}")
        
        @self.app.event("reaction_added")
        def handle_reaction_added(event, logger):
            """Handle reaction added events."""
            try:
                self._process_reaction_event(event, added=True)
            except Exception as e:
                logger.error(f"Error processing reaction_added event: {e}")
        
        @self.app.event("reaction_removed")
        def handle_reaction_removed(event, logger):
            """Handle reaction removed events."""
            try:
                self._process_reaction_event(event, added=False)
            except Exception as e:
                logger.error(f"Error processing reaction_removed event: {e}")
    
    def _rate_limit(self) -> None:
        """Simple rate limiting for API calls."""
        now = time.time()
        elapsed = now - self.last_api_call
        if elapsed < self.min_api_interval:
            time.sleep(self.min_api_interval - elapsed)
        self.last_api_call = time.time()
    
    def _get_user_info(self, user_id: str) -> Optional[Dict]:
        """Get user info with caching."""
        if user_id in self.users_cache:
            return self.users_cache[user_id]
        
        try:
            self._rate_limit()
            response = self.client.users_info(user=user_id)
            if response["ok"]:
                user_data = response["user"]
                self.users_cache[user_id] = user_data
                return user_data
        except SlackApiError as e:
            print(f"Error fetching user info for {user_id}: {e}")
        
        return None
    
    def _get_channel_info(self, channel_id: str) -> Optional[Dict]:
        """Get channel info with caching."""
        if channel_id in self.channels_cache:
            return self.channels_cache[channel_id]
        
        try:
            self._rate_limit()
            response = self.client.conversations_info(channel=channel_id)
            if response["ok"]:
                channel_data = response["channel"]
                self.channels_cache[channel_id] = channel_data
                return channel_data
        except SlackApiError as e:
            print(f"Error fetching channel info for {channel_id}: {e}")
        
        return None
    
    def _upsert_user(self, db: Session, user_id: str) -> None:
        """Insert or update user in database."""
        if not user_id or user_id == "USLACKBOT":
            return
        
        user_info = self._get_user_info(user_id)
        if not user_info:
            return
        
        # Check if user exists
        existing_user = db.query(User).filter(User.user_id == user_id).first()
        
        if existing_user:
            # Update existing user
            existing_user.real_name = user_info.get("real_name", "")
            existing_user.display_name = user_info.get("display_name", "")
            existing_user.is_bot = user_info.get("is_bot", False)
            existing_user.updated_at = datetime.utcnow()
        else:
            # Create new user
            new_user = User(
                user_id=user_id,
                real_name=user_info.get("real_name", ""),
                display_name=user_info.get("display_name", ""),
                team_id=user_info.get("team_id", ""),
                is_bot=user_info.get("is_bot", False)
            )
            db.add(new_user)
    
    def _upsert_channel(self, db: Session, channel_id: str) -> None:
        """Insert or update channel in database."""
        channel_info = self._get_channel_info(channel_id)
        if not channel_info:
            return
        
        # Check if channel exists
        existing_channel = db.query(Channel).filter(Channel.channel_id == channel_id).first()
        
        if existing_channel:
            # Update existing channel
            existing_channel.name = channel_info.get("name", "")
            existing_channel.is_private = channel_info.get("is_private", False)
            existing_channel.is_archived = channel_info.get("is_archived", False)
            existing_channel.updated_at = datetime.utcnow()
        else:
            # Create new channel
            new_channel = Channel(
                channel_id=channel_id,
                name=channel_info.get("name", ""),
                is_private=channel_info.get("is_private", False),
                is_archived=channel_info.get("is_archived", False),
                is_enabled=channel_id in get_enabled_channels()
            )
            db.add(new_channel)
    
    def _process_message_event(self, event: Dict[str, Any]) -> None:
        """Process a message event from Slack."""
        channel_id = event.get("channel")
        user_id = event.get("user")
        text = event.get("text", "")
        ts = event.get("ts")
        thread_ts = event.get("thread_ts")
        
        # Skip if not in enabled channels
        if channel_id not in get_enabled_channels():
            return
        
        # Skip bot messages (except our own processing)
        if event.get("subtype") == "bot_message":
            return
        
        # Skip if message should be excluded
        if should_skip_message(text):
            print(f"Skipping message due to exclusion keywords: {text[:50]}...")
            return
        
        # Skip deleted messages
        if event.get("subtype") == "message_deleted":
            return
        
        # Process message
        db = get_db_session()
        try:
            # Ensure user and channel exist
            if user_id:
                self._upsert_user(db, user_id)
            self._upsert_channel(db, channel_id)
            
            # Check if message already exists
            existing_msg = db.query(Message).filter(
                and_(Message.channel_id == channel_id, Message.ts == ts)
            ).first()
            
            if existing_msg:
                # Update existing message (handle edits)
                existing_msg.text = text
                existing_msg.edited = True
                existing_msg.updated_at = datetime.utcnow()
                
                # Re-analyze sentiment
                if text:
                    sentiment = analyze_message(text)
                    existing_msg.sent_score = sentiment.final_score
                    existing_msg.sent_label = sentiment.final_label
                    existing_msg.vader_score = sentiment.vader_score
                    existing_msg.hf_score = sentiment.hf_score
                    existing_msg.emoji_score = sentiment.emoji_score
                    existing_msg.emoji_pos_ct = sentiment.emoji_pos_count
                    existing_msg.emoji_neg_ct = sentiment.emoji_neg_count
                    existing_msg.keywords = json.dumps(sentiment.keywords)
                
                db.commit()
                return
            
            # Create new message
            msg_datetime = slack_ts_to_datetime(ts)
            msg_date = msg_datetime.date()
            msg_hour = msg_datetime.hour
            
            # Analyze sentiment
            sentiment_result = None
            if text:
                sentiment_result = analyze_message(text)
            
            # Generate permalink
            permalink = f"https://slack.com/archives/{channel_id}/p{ts.replace('.', '')}"
            
            new_message = Message(
                channel_id=channel_id,
                ts=ts,
                thread_ts=thread_ts,
                user_id=user_id,
                text=text,
                permalink=permalink,
                is_thread_root=thread_ts is None and event.get("reply_count", 0) > 0,
                is_bot=event.get("subtype") == "bot_message",
                date=msg_date,
                hour=msg_hour
            )
            
            # Add sentiment data if available
            if sentiment_result:
                new_message.sent_score = sentiment_result.final_score
                new_message.sent_label = sentiment_result.final_label
                new_message.vader_score = sentiment_result.vader_score
                new_message.hf_score = sentiment_result.hf_score
                new_message.emoji_score = sentiment_result.emoji_score
                new_message.emoji_pos_ct = sentiment_result.emoji_pos_count
                new_message.emoji_neg_ct = sentiment_result.emoji_neg_count
                new_message.keywords = json.dumps(sentiment_result.keywords)
            
            db.add(new_message)
            db.commit()
            
            print(f"Processed message: {channel_id}/{ts} - {sentiment_result.final_label if sentiment_result else 'no-sentiment'}")
            
        except Exception as e:
            db.rollback()
            print(f"Error processing message {channel_id}/{ts}: {e}")
        finally:
            db.close()
    
    def _process_reaction_event(self, event: Dict[str, Any], added: bool = True) -> None:
        """Process a reaction added/removed event."""
        channel_id = event.get("item", {}).get("channel")
        message_ts = event.get("item", {}).get("ts")
        user_id = event.get("user")
        reaction_name = event.get("reaction")
        
        # Skip if not in enabled channels
        if channel_id not in get_enabled_channels():
            return
        
        db = get_db_session()
        try:
            # Ensure user exists
            if user_id:
                self._upsert_user(db, user_id)
            
            if added:
                # Add reaction
                existing_reaction = db.query(Reaction).filter(
                    and_(
                        Reaction.message_ts == message_ts,
                        Reaction.channel_id == channel_id,
                        Reaction.name == reaction_name,
                        Reaction.user_id == user_id
                    )
                ).first()
                
                if not existing_reaction:
                    # Get emoji sentiment score
                    from .sentiment import get_analyzer
                    analyzer = get_analyzer()
                    emoji_score = analyzer.emoji_sentiment.get(reaction_name, 0.0)
                    
                    reaction_date = slack_ts_to_datetime(message_ts).date()
                    
                    new_reaction = Reaction(
                        message_ts=message_ts,
                        channel_id=channel_id,
                        name=reaction_name,
                        user_id=user_id,
                        date=reaction_date,
                        sentiment_score=emoji_score
                    )
                    db.add(new_reaction)
                    db.commit()
                    
                    print(f"Added reaction: {reaction_name} ({emoji_score}) to {channel_id}/{message_ts}")
            
            else:
                # Remove reaction
                reaction_to_remove = db.query(Reaction).filter(
                    and_(
                        Reaction.message_ts == message_ts,
                        Reaction.channel_id == channel_id,
                        Reaction.name == reaction_name,
                        Reaction.user_id == user_id
                    )
                ).first()
                
                if reaction_to_remove:
                    db.delete(reaction_to_remove)
                    db.commit()
                    
                    print(f"Removed reaction: {reaction_name} from {channel_id}/{message_ts}")
        
        except Exception as e:
            db.rollback()
            print(f"Error processing reaction {channel_id}/{message_ts}: {e}")
        finally:
            db.close()
    
    def start_socket_mode(self) -> None:
        """Start Socket Mode listener for real-time events."""
        if not Config.SLACK_APP_TOKEN:
            raise ValueError("SLACK_APP_TOKEN is required for Socket Mode")
        
        self.socket_handler = SocketModeHandler(self.app, Config.SLACK_APP_TOKEN)
        self.running = True
        
        print("Starting Slack Socket Mode ingestion...")
        print(f"Monitoring channels: {get_enabled_channels()}")
        
        try:
            self.socket_handler.start()
        except KeyboardInterrupt:
            print("Stopping Socket Mode ingestion...")
            self.running = False
            if self.socket_handler:
                self.socket_handler.close()
    
    def stop_socket_mode(self) -> None:
        """Stop Socket Mode listener."""
        self.running = False
        if self.socket_handler:
            self.socket_handler.close()
    
    def backfill_channel(self, channel_id: str, days: int = 30) -> int:
        """Backfill messages for a specific channel."""
        print(f"Backfilling {days} days of messages for channel {channel_id}...")
        
        # Calculate date range
        end_date = datetime.now(timezone.utc)
        start_date = end_date - timedelta(days=days)
        oldest_ts = str(start_date.timestamp())
        latest_ts = str(end_date.timestamp())
        
        db = get_db_session()
        messages_processed = 0
        
        try:
            # Ensure channel exists in DB
            self._upsert_channel(db, channel_id)
            
            # Fetch messages using conversations.history
            cursor = None
            has_more = True
            
            while has_more:
                try:
                    self._rate_limit()
                    
                    # Build request parameters
                    params = {
                        "channel": channel_id,
                        "oldest": oldest_ts,
                        "latest": latest_ts,
                        "limit": 200,  # Max per request
                        "inclusive": True
                    }
                    
                    if cursor:
                        params["cursor"] = cursor
                    
                    response = self.client.conversations_history(**params)
                    
                    if not response["ok"]:
                        print(f"Error fetching messages: {response.get('error', 'Unknown error')}")
                        break
                    
                    messages = response["messages"]
                    has_more = response.get("has_more", False)
                    cursor = response.get("response_metadata", {}).get("next_cursor")
                    
                    # Process each message
                    for message in messages:
                        if self._process_backfill_message(db, channel_id, message):
                            messages_processed += 1
                    
                    # Also fetch thread replies for messages that have them
                    for message in messages:
                        if message.get("reply_count", 0) > 0:
                            thread_replies = self._fetch_thread_replies(channel_id, message["ts"])
                            for reply in thread_replies:
                                if self._process_backfill_message(db, channel_id, reply):
                                    messages_processed += 1
                    
                    # Commit batch
                    db.commit()
                    
                    print(f"Processed {len(messages)} messages (total: {messages_processed})")
                    
                except SlackApiError as e:
                    print(f"Slack API error during backfill: {e}")
                    break
                except Exception as e:
                    print(f"Error during backfill: {e}")
                    db.rollback()
                    break
        
        finally:
            db.close()
        
        print(f"Backfill complete: {messages_processed} messages processed for {channel_id}")
        return messages_processed
    
    def _fetch_thread_replies(self, channel_id: str, thread_ts: str) -> List[Dict]:
        """Fetch replies for a thread."""
        try:
            self._rate_limit()
            response = self.client.conversations_replies(
                channel=channel_id,
                ts=thread_ts,
                limit=200
            )
            
            if response["ok"]:
                # Skip the first message (it's the parent)
                return response["messages"][1:]
            
        except SlackApiError as e:
            print(f"Error fetching thread replies for {thread_ts}: {e}")
        
        return []
    
    def _process_backfill_message(self, db: Session, channel_id: str, message: Dict) -> bool:
        """Process a single message during backfill. Returns True if processed."""
        user_id = message.get("user")
        text = message.get("text", "")
        ts = message.get("ts")
        thread_ts = message.get("thread_ts")
        
        # Skip bot messages
        if message.get("subtype") == "bot_message":
            return False
        
        # Skip if message should be excluded
        if should_skip_message(text):
            return False
        
        # Check if message already exists
        existing_msg = db.query(Message).filter(
            and_(Message.channel_id == channel_id, Message.ts == ts)
        ).first()
        
        if existing_msg:
            return False  # Already processed
        
        try:
            # Ensure user exists
            if user_id:
                self._upsert_user(db, user_id)
            
            # Create message
            msg_datetime = slack_ts_to_datetime(ts)
            msg_date = msg_datetime.date()
            msg_hour = msg_datetime.hour
            
            # Analyze sentiment
            sentiment_result = None
            if text:
                sentiment_result = analyze_message(text)
            
            # Generate permalink
            permalink = f"https://slack.com/archives/{channel_id}/p{ts.replace('.', '')}"
            
            new_message = Message(
                channel_id=channel_id,
                ts=ts,
                thread_ts=thread_ts,
                user_id=user_id,
                text=text,
                permalink=permalink,
                is_thread_root=thread_ts is None and message.get("reply_count", 0) > 0,
                is_bot=message.get("subtype") == "bot_message",
                date=msg_date,
                hour=msg_hour
            )
            
            # Add sentiment data
            if sentiment_result:
                new_message.sent_score = sentiment_result.final_score
                new_message.sent_label = sentiment_result.final_label
                new_message.vader_score = sentiment_result.vader_score
                new_message.hf_score = sentiment_result.hf_score
                new_message.emoji_score = sentiment_result.emoji_score
                new_message.emoji_pos_ct = sentiment_result.emoji_pos_count
                new_message.emoji_neg_ct = sentiment_result.emoji_neg_count
                new_message.keywords = json.dumps(sentiment_result.keywords)
            
            db.add(new_message)
            
            # Process reactions if present
            reactions = message.get("reactions", [])
            for reaction in reactions:
                reaction_name = reaction["name"]
                reaction_users = reaction.get("users", [])
                
                # Get emoji sentiment score
                from .sentiment import get_analyzer
                analyzer = get_analyzer()
                emoji_score = analyzer.emoji_sentiment.get(reaction_name, 0.0)
                
                for reaction_user in reaction_users:
                    # Ensure reaction user exists
                    self._upsert_user(db, reaction_user)
                    
                    new_reaction = Reaction(
                        message_ts=ts,
                        channel_id=channel_id,
                        name=reaction_name,
                        user_id=reaction_user,
                        date=msg_date,
                        sentiment_score=emoji_score
                    )
                    db.add(new_reaction)
            
            return True
            
        except Exception as e:
            print(f"Error processing backfill message {ts}: {e}")
            return False
    
    def backfill_all_enabled_channels(self, days: int = 30) -> Dict[str, int]:
        """Backfill messages for all enabled channels."""
        enabled_channels = get_enabled_channels()
        results = {}
        
        for channel_id in enabled_channels:
            try:
                count = self.backfill_channel(channel_id, days)
                results[channel_id] = count
            except Exception as e:
                print(f"Error backfilling channel {channel_id}: {e}")
                results[channel_id] = 0
        
        return results
    
    def get_channel_list(self) -> List[Dict[str, str]]:
        """Get list of all channels the bot has access to."""
        channels = []
        
        try:
            # Get public channels
            self._rate_limit()
            response = self.client.conversations_list(
                types="public_channel,private_channel",
                exclude_archived=True,
                limit=1000
            )
            
            if response["ok"]:
                for channel in response["channels"]:
                    # Check if bot is a member
                    if channel.get("is_member", False):
                        channels.append({
                            "id": channel["id"],
                            "name": channel["name"],
                            "is_private": channel.get("is_private", False),
                            "is_enabled": channel["id"] in get_enabled_channels()
                        })
            
        except SlackApiError as e:
            print(f"Error fetching channel list: {e}")
        
        return channels


# Global ingester instance
_ingester: Optional[SlackIngester] = None


def get_ingester() -> SlackIngester:
    """Get global Slack ingester instance (singleton)."""
    global _ingester
    if _ingester is None:
        _ingester = SlackIngester()
    return _ingester
