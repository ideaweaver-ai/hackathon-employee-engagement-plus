#!/usr/bin/env python3
"""
Script to create mock data for testing Employee Engagement Pulse.
This creates realistic Slack-like data without needing actual Slack integration.
"""

import random
from datetime import datetime, date, timedelta
from typing import List
import json

from src.eep.db import get_db_session, init_database
from src.eep.models import Channel, User, Message, Reaction, DailyAgg, WeeklyAgg
from src.eep.sentiment import analyze_message
from src.eep.aggregate import get_aggregation_engine
from src.eep.config import Config

# Mock data templates
POSITIVE_MESSAGES = [
    "Great work everyone! 🎉",
    "I love this new feature!",
    "Thanks for the help! Really appreciate it",
    "Awesome job on the deployment 👏",
    "This is working perfectly now",
    "Happy Friday everyone! 🌟",
    "Great collaboration today",
    "I'm excited about this project",
    "Thanks for the quick fix! 💪",
    "Love working with this team",
]

NEGATIVE_MESSAGES = [
    "This is broken again :(",
    "I'm frustrated with these bugs",
    "Why is this so complicated?",
    "This system is down again 😞",
    "I can't figure this out",
    "This is taking too long",
    "Another production issue :angry:",
    "This is really stressing me out",
    "I'm blocked on this task",
    "This keeps failing",
]

NEUTRAL_MESSAGES = [
    "Can someone review this PR?",
    "Meeting starts in 10 minutes",
    "Updated the documentation",
    "Deployed to staging",
    "Code review feedback addressed",
    "Standup at 9am tomorrow",
    "New ticket created",
    "Updated the requirements",
    "Merged the feature branch",
    "Database backup completed",
]

THREAD_MESSAGES = [
    "Let me investigate this",
    "I think I found the issue",
    "Can you try this solution?",
    "That worked, thanks!",
    "I'll create a ticket for this",
    "Good catch!",
    "I'll handle this",
    "Makes sense",
    "Agreed",
    "Let's discuss this tomorrow",
]

REACTIONS = [
    ("thumbsup", 0.7),
    ("heart", 0.8),
    ("fire", 0.6),
    ("thumbsdown", -0.6),
    ("confused", -0.2),
    ("angry", -0.8),
    ("sad", -0.7),
    ("eyes", 0.0),
    ("thinking", 0.0),
    ("check", 0.5),
]

def create_mock_channels() -> List[Channel]:
    """Create mock Slack channels."""
    channels = [
        Channel(
            channel_id="C1234567890",
            name="general",
            is_private=False
        ),
        Channel(
            channel_id="C1234567891", 
            name="engineering",
            is_private=False
        ),
        Channel(
            channel_id="C1234567892",
            name="product-team",
            is_private=True
        ),
    ]
    return channels

def create_mock_users() -> List[User]:
    """Create mock Slack users."""
    users = [
        User(user_id="U1001", real_name="Alice Johnson", display_name="alice", team_id="T123"),
        User(user_id="U1002", real_name="Bob Smith", display_name="bob", team_id="T123"),
        User(user_id="U1003", real_name="Carol Davis", display_name="carol", team_id="T123"),
        User(user_id="U1004", real_name="David Wilson", display_name="david", team_id="T123"),
        User(user_id="U1005", real_name="Eve Brown", display_name="eve", team_id="T123"),
        User(user_id="U1006", real_name="Frank Miller", display_name="frank", team_id="T123"),
    ]
    return users

def create_mock_messages(channels: List[Channel], users: List[User], days_back: int = 30) -> List[Message]:
    """Create mock messages over the past N days."""
    messages = []
    
    # Create timezone for proper timestamp handling
    tz = Config.get_timezone()
    
    # Track used timestamps per channel to avoid duplicates
    used_timestamps = {channel.channel_id: set() for channel in channels}
    
    for day_offset in range(days_back):
        current_date = datetime.now(tz) - timedelta(days=day_offset)
        
        # Vary message count by day (weekends have fewer messages)
        if current_date.weekday() >= 5:  # Weekend
            message_count = random.randint(5, 15)
        else:  # Weekday
            message_count = random.randint(20, 50)
            
        # Add some "burnout" patterns on certain days
        burnout_factor = 1.0
        if day_offset < 7:  # Recent week - higher stress
            burnout_factor = 1.5
        elif day_offset < 14:  # Two weeks ago - moderate stress
            burnout_factor = 1.2
            
        for _ in range(message_count):
            channel = random.choice(channels)
            user = random.choice(users)
            
            # Generate unique timestamp for this channel
            attempts = 0
            while attempts < 100:  # Prevent infinite loop
                # Generate timestamp during work hours mostly, but some after hours
                if random.random() < 0.8:  # 80% during work hours
                    hour = random.randint(9, 17)
                else:  # 20% after hours (burnout indicator)
                    hour = random.choice([7, 8, 19, 20, 21, 22])
                    
                minute = random.randint(0, 59)
                second = random.randint(0, 59)  # Add seconds for uniqueness
                timestamp = current_date.replace(hour=hour, minute=minute, second=second, microsecond=0)
                ts_key = timestamp.timestamp()
                
                if ts_key not in used_timestamps[channel.channel_id]:
                    used_timestamps[channel.channel_id].add(ts_key)
                    break
                attempts += 1
            else:
                # If we can't find a unique timestamp, skip this message
                continue
            
            # Choose message sentiment based on burnout factor
            sentiment_roll = random.random()
            if sentiment_roll < 0.15 * burnout_factor:  # More negative during burnout
                text = random.choice(NEGATIVE_MESSAGES)
            elif sentiment_roll < 0.5:
                text = random.choice(NEUTRAL_MESSAGES)
            else:
                text = random.choice(POSITIVE_MESSAGES)
                
            # Occasionally add thread messages
            thread_ts = None
            is_thread_root = True
            if random.random() < 0.3 and messages:  # 30% chance of being a thread reply
                # Find a recent message in the same channel to reply to
                recent_messages = [m for m in messages[-20:] if m.channel_id == channel.channel_id]
                if recent_messages:
                    parent = random.choice(recent_messages)
                    thread_ts = parent.thread_ts or parent.ts
                    is_thread_root = False
                    text = random.choice(THREAD_MESSAGES)
            
            message = Message(
                ts=ts_key,
                channel_id=channel.channel_id,
                user_id=user.user_id,
                text=text,
                thread_ts=thread_ts,
                is_thread_root=is_thread_root,
                is_bot=False,
                date=timestamp.date(),
                hour=timestamp.hour,
                permalink=f"https://example.slack.com/archives/{channel.channel_id}/p{int(ts_key)}"
            )
            
            # Analyze sentiment for the message
            sentiment_result = analyze_message(text)
            message.sent_score = sentiment_result.final_score
            message.sent_label = sentiment_result.final_label
            message.emoji_pos_ct = sentiment_result.emoji_pos_count
            message.emoji_neg_ct = sentiment_result.emoji_neg_count
            message.keywords = json.dumps(sentiment_result.keywords[:5])
            
            messages.append(message)
    
    return messages

def create_mock_reactions(messages: List[Message], users: List[User]) -> List[Reaction]:
    """Create mock reactions to messages."""
    reactions = []
    
    # Add reactions to about 30% of messages
    for message in random.sample(messages, min(len(messages), int(len(messages) * 0.3))):
        num_reactions = random.randint(1, 3)
        
        for _ in range(num_reactions):
            reaction_name, _ = random.choice(REACTIONS)
            user = random.choice(users)
            
            # Avoid duplicate reactions from same user
            existing = [r for r in reactions if r.message_ts == message.ts and r.user_id == user.user_id and r.name == reaction_name]
            if existing:
                continue
                
            reaction = Reaction(
                message_ts=message.ts,
                channel_id=message.channel_id,
                name=reaction_name,
                user_id=user.user_id,
                date=message.date
            )
            reactions.append(reaction)
    
    return reactions

def main():
    """Create all mock data."""
    print("🏗️  Creating mock data for Employee Engagement Pulse...")
    
    # Initialize database
    init_database()
    
    db = get_db_session()
    try:
        # Clear existing data
        print("🧹 Clearing existing data...")
        db.query(Reaction).delete()
        db.query(Message).delete() 
        db.query(DailyAgg).delete()
        db.query(WeeklyAgg).delete()
        db.query(User).delete()
        db.query(Channel).delete()
        
        # Create mock data
        print("👥 Creating users and channels...")
        channels = create_mock_channels()
        users = create_mock_users()
        
        for channel in channels:
            db.add(channel)
        for user in users:
            db.add(user)
        db.commit()
        
        print("💬 Creating messages (this may take a moment)...")
        messages = create_mock_messages(channels, users, days_back=30)
        for message in messages:
            db.add(message)
        db.commit()
        
        print("👍 Creating reactions...")
        reactions = create_mock_reactions(messages, users)
        for reaction in reactions:
            db.add(reaction)
        db.commit()
        
        print(f"✅ Created mock data:")
        print(f"   📺 Channels: {len(channels)}")
        print(f"   👤 Users: {len(users)}")
        print(f"   💬 Messages: {len(messages)}")
        print(f"   👍 Reactions: {len(reactions)}")
        
        # Enable channels in settings
        print("⚙️  Updating settings...")
        from src.eep.db import set_setting
        channel_ids = [c.channel_id for c in channels]
        set_setting("enabled_channels", json.dumps(channel_ids), "List of enabled channel IDs")
        
        print("📊 Running aggregations...")
        # Run aggregations
        engine = get_aggregation_engine()
        
        # Get date range for aggregations
        end_date = date.today()
        start_date = end_date - timedelta(days=30)
        
        # Daily aggregations
        current_date = start_date
        while current_date <= end_date:
            for channel in channels:
                engine.aggregate_daily(current_date, channel.channel_id)
            current_date += timedelta(days=1)
        
        # Weekly aggregations  
        from src.eep.utils import get_week_start
        weeks = set()
        current_date = start_date
        while current_date <= end_date:
            weeks.add(get_week_start(current_date))
            current_date += timedelta(days=1)
            
        for week_start in weeks:
            for channel in channels:
                engine.aggregate_weekly(week_start, channel.channel_id)
        
        print("🎉 Mock data creation complete!")
        print("\nNext steps:")
        print("1. Start the web dashboard: python -m src.eep.cli web --port 8000")
        print("2. Open http://localhost:8000 in your browser")
        print("3. View the dashboard with your mock data!")
        
    except Exception as e:
        print(f"❌ Error creating mock data: {e}")
        db.rollback()
        raise
    finally:
        db.close()

if __name__ == "__main__":
    main()
