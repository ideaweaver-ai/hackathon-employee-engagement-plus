"""Aggregation engine for daily and weekly metrics with burnout scoring."""

import json
from datetime import date, timedelta
from typing import List, Dict, Any, Optional, Tuple
from sqlalchemy.orm import Session
from sqlalchemy import and_, func, or_

from .db import get_db_session
from .models import Message, Reaction, DailyAgg, WeeklyAgg, Channel
from .utils import (
    get_week_start, get_date_range_for_week, is_after_hours,
    calculate_trend_arrow, scale_up, get_burnout_level,
    extract_keywords_simple, get_previous_weeks
)


class AggregationEngine:
    """Engine for computing daily and weekly aggregated metrics."""
    
    def __init__(self):
        """Initialize aggregation engine."""
        pass
    
    def aggregate_daily(self, target_date: date, channel_id: str = None) -> int:
        """Aggregate daily metrics for a specific date and optionally channel.
        
        Returns number of aggregations created/updated.
        """
        db = get_db_session()
        aggregations_processed = 0
        
        try:
            # Get channels to process
            if channel_id:
                channels = [channel_id]
            else:
                # Get all enabled channels that have messages on this date
                channel_query = db.query(Channel.channel_id).filter(
                    and_(
                        Channel.is_enabled == True,
                        Channel.channel_id.in_(
                            db.query(Message.channel_id).filter(Message.date == target_date)
                        )
                    )
                )
                channels = [row[0] for row in channel_query.all()]
            
            for ch_id in channels:
                if self._aggregate_daily_channel(db, target_date, ch_id):
                    aggregations_processed += 1
            
            db.commit()
            
        except Exception as e:
            db.rollback()
            print(f"Error during daily aggregation: {e}")
        finally:
            db.close()
        
        return aggregations_processed
    
    def _aggregate_daily_channel(self, db: Session, target_date: date, channel_id: str) -> bool:
        """Aggregate daily metrics for a specific channel and date."""
        try:
            # Get all messages for this channel and date
            messages = db.query(Message).filter(
                and_(
                    Message.channel_id == channel_id,
                    Message.date == target_date
                )
            ).all()
            
            if not messages:
                return False
            
            # Calculate basic metrics
            msg_count = len(messages)
            
            # Sentiment metrics
            sentiment_scores = [msg.sent_score for msg in messages if msg.sent_score is not None]
            mean_sent = sum(sentiment_scores) / len(sentiment_scores) if sentiment_scores else 0.0
            
            neg_count = sum(1 for score in sentiment_scores if score < -0.2)
            pos_count = sum(1 for score in sentiment_scores if score > 0.2)
            
            neg_ratio = neg_count / msg_count if msg_count > 0 else 0.0
            pos_ratio = pos_count / msg_count if msg_count > 0 else 0.0
            
            # After hours calculation
            after_hours_count = 0
            for msg in messages:
                # Create datetime from date and hour
                msg_datetime = msg.created_at  # This should be the full datetime
                if is_after_hours(msg_datetime):
                    after_hours_count += 1
            
            after_hours_ratio = after_hours_count / msg_count if msg_count > 0 else 0.0
            
            # Emoji metrics from reactions
            reactions = db.query(Reaction).filter(
                and_(
                    Reaction.channel_id == channel_id,
                    Reaction.date == target_date
                )
            ).all()
            
            emoji_pos = sum(1 for r in reactions if r.sentiment_score > 0.2)
            emoji_neg = sum(1 for r in reactions if r.sentiment_score < -0.2)
            
            # Thread metrics
            thread_messages = [msg for msg in messages if msg.thread_ts is not None]
            thread_replies_count = len(thread_messages)
            
            # Calculate average thread depth (simplified)
            thread_depths = []
            for msg in messages:
                if msg.is_thread_root and msg.thread_ts is None:
                    # Count replies to this thread
                    replies = [m for m in messages if m.thread_ts == msg.ts]
                    if replies:
                        thread_depths.append(len(replies))
            
            avg_thread_depth = sum(thread_depths) / len(thread_depths) if thread_depths else 0.0
            
            # Extract top keywords
            message_texts = [msg.text for msg in messages if msg.text]
            top_keywords = extract_keywords_simple(message_texts, 10)
            
            # Check if daily aggregation already exists
            existing_agg = db.query(DailyAgg).filter(
                and_(
                    DailyAgg.date == target_date,
                    DailyAgg.channel_id == channel_id
                )
            ).first()
            
            if existing_agg:
                # Update existing aggregation
                existing_agg.msg_count = msg_count
                existing_agg.mean_sent = mean_sent
                existing_agg.neg_ratio = neg_ratio
                existing_agg.pos_ratio = pos_ratio
                existing_agg.after_hours_ratio = after_hours_ratio
                existing_agg.emoji_pos = emoji_pos
                existing_agg.emoji_neg = emoji_neg
                existing_agg.thread_replies_count = thread_replies_count
                existing_agg.avg_thread_depth = avg_thread_depth
                existing_agg.top_keywords = json.dumps(top_keywords)
            else:
                # Create new aggregation
                new_agg = DailyAgg(
                    date=target_date,
                    channel_id=channel_id,
                    msg_count=msg_count,
                    mean_sent=mean_sent,
                    neg_ratio=neg_ratio,
                    pos_ratio=pos_ratio,
                    after_hours_ratio=after_hours_ratio,
                    emoji_pos=emoji_pos,
                    emoji_neg=emoji_neg,
                    thread_replies_count=thread_replies_count,
                    avg_thread_depth=avg_thread_depth,
                    top_keywords=json.dumps(top_keywords)
                )
                db.add(new_agg)
            
            return True
            
        except Exception as e:
            print(f"Error aggregating daily data for {channel_id} on {target_date}: {e}")
            return False
    
    def aggregate_weekly(self, week_start: date, channel_id: str = None) -> int:
        """Aggregate weekly metrics for a specific week and optionally channel.
        
        Returns number of aggregations created/updated.
        """
        db = get_db_session()
        aggregations_processed = 0
        
        try:
            # Get channels to process
            if channel_id:
                channels = [channel_id]
            else:
                # Get all enabled channels that have daily aggregations for this week
                week_end = week_start + timedelta(days=6)
                channel_query = db.query(Channel.channel_id).filter(
                    and_(
                        Channel.is_enabled == True,
                        Channel.channel_id.in_(
                            db.query(DailyAgg.channel_id).filter(
                                and_(
                                    DailyAgg.date >= week_start,
                                    DailyAgg.date <= week_end
                                )
                            )
                        )
                    )
                )
                channels = [row[0] for row in channel_query.all()]
            
            for ch_id in channels:
                if self._aggregate_weekly_channel(db, week_start, ch_id):
                    aggregations_processed += 1
            
            db.commit()
            
        except Exception as e:
            db.rollback()
            print(f"Error during weekly aggregation: {e}")
        finally:
            db.close()
        
        return aggregations_processed
    
    def _aggregate_weekly_channel(self, db: Session, week_start: date, channel_id: str) -> bool:
        """Aggregate weekly metrics for a specific channel and week."""
        try:
            week_end = week_start + timedelta(days=6)
            
            # Get daily aggregations for this week
            daily_aggs = db.query(DailyAgg).filter(
                and_(
                    DailyAgg.channel_id == channel_id,
                    DailyAgg.date >= week_start,
                    DailyAgg.date <= week_end
                )
            ).all()
            
            if not daily_aggs:
                return False
            
            # Aggregate the daily metrics
            total_msg_count = sum(agg.msg_count for agg in daily_aggs)
            
            # Weighted average for sentiment (by message count)
            weighted_sent_sum = sum(agg.mean_sent * agg.msg_count for agg in daily_aggs)
            mean_sent = weighted_sent_sum / total_msg_count if total_msg_count > 0 else 0.0
            
            # Weighted averages for ratios
            weighted_neg_sum = sum(agg.neg_ratio * agg.msg_count for agg in daily_aggs)
            neg_ratio = weighted_neg_sum / total_msg_count if total_msg_count > 0 else 0.0
            
            weighted_pos_sum = sum(agg.pos_ratio * agg.msg_count for agg in daily_aggs)
            pos_ratio = weighted_pos_sum / total_msg_count if total_msg_count > 0 else 0.0
            
            weighted_after_hours_sum = sum(agg.after_hours_ratio * agg.msg_count for agg in daily_aggs)
            after_hours_ratio = weighted_after_hours_sum / total_msg_count if total_msg_count > 0 else 0.0
            
            # Sum emoji counts
            emoji_pos = sum(agg.emoji_pos for agg in daily_aggs)
            emoji_neg = sum(agg.emoji_neg for agg in daily_aggs)
            
            # Thread metrics
            thread_replies_count = sum(agg.thread_replies_count for agg in daily_aggs)
            thread_depths = [agg.avg_thread_depth for agg in daily_aggs if agg.avg_thread_depth > 0]
            avg_thread_depth = sum(thread_depths) / len(thread_depths) if thread_depths else 0.0
            
            # Calculate trends (compare with previous 4 weeks)
            previous_weeks = get_previous_weeks(4, week_start)
            sent_trend = self._calculate_weekly_trend(db, channel_id, previous_weeks, "mean_sent", mean_sent)
            neg_trend = self._calculate_weekly_trend(db, channel_id, previous_weeks, "neg_ratio", neg_ratio)
            activity_trend = self._calculate_weekly_trend(db, channel_id, previous_weeks, "msg_count", total_msg_count)
            
            # Calculate burnout score
            burnout_components = self._calculate_burnout_score(
                db, channel_id, week_start, neg_ratio, after_hours_ratio, 
                mean_sent, emoji_pos, emoji_neg, avg_thread_depth
            )
            
            burnout_score = burnout_components["total_score"]
            burnout_level = get_burnout_level(burnout_score)
            
            # Aggregate keywords from daily data
            all_keywords = []
            for agg in daily_aggs:
                if agg.top_keywords:
                    try:
                        keywords = json.loads(agg.top_keywords)
                        all_keywords.extend(keywords)
                    except json.JSONDecodeError:
                        pass
            
            # Get top keywords for the week
            keyword_counts = {}
            for keyword in all_keywords:
                keyword_counts[keyword] = keyword_counts.get(keyword, 0) + 1
            
            top_keywords = sorted(keyword_counts.items(), key=lambda x: x[1], reverse=True)[:10]
            top_keywords = [kw for kw, count in top_keywords]
            
            # Check if weekly aggregation already exists
            existing_agg = db.query(WeeklyAgg).filter(
                and_(
                    WeeklyAgg.week_start == week_start,
                    WeeklyAgg.channel_id == channel_id
                )
            ).first()
            
            if existing_agg:
                # Update existing aggregation
                existing_agg.msg_count = total_msg_count
                existing_agg.mean_sent = mean_sent
                existing_agg.neg_ratio = neg_ratio
                existing_agg.pos_ratio = pos_ratio
                existing_agg.after_hours_ratio = after_hours_ratio
                existing_agg.emoji_pos = emoji_pos
                existing_agg.emoji_neg = emoji_neg
                existing_agg.thread_replies_count = thread_replies_count
                existing_agg.avg_thread_depth = avg_thread_depth
                existing_agg.sent_trend = sent_trend
                existing_agg.neg_trend = neg_trend
                existing_agg.activity_trend = activity_trend
                existing_agg.burnout_score = burnout_score
                existing_agg.burnout_level = burnout_level
                existing_agg.burnout_s1 = burnout_components["s1"]
                existing_agg.burnout_s2 = burnout_components["s2"]
                existing_agg.burnout_s3 = burnout_components["s3"]
                existing_agg.burnout_s4 = burnout_components["s4"]
                existing_agg.burnout_s5 = burnout_components["s5"]
                existing_agg.top_keywords = json.dumps(top_keywords)
            else:
                # Create new aggregation
                new_agg = WeeklyAgg(
                    week_start=week_start,
                    channel_id=channel_id,
                    msg_count=total_msg_count,
                    mean_sent=mean_sent,
                    neg_ratio=neg_ratio,
                    pos_ratio=pos_ratio,
                    after_hours_ratio=after_hours_ratio,
                    emoji_pos=emoji_pos,
                    emoji_neg=emoji_neg,
                    thread_replies_count=thread_replies_count,
                    avg_thread_depth=avg_thread_depth,
                    sent_trend=sent_trend,
                    neg_trend=neg_trend,
                    activity_trend=activity_trend,
                    burnout_score=burnout_score,
                    burnout_level=burnout_level,
                    burnout_s1=burnout_components["s1"],
                    burnout_s2=burnout_components["s2"],
                    burnout_s3=burnout_components["s3"],
                    burnout_s4=burnout_components["s4"],
                    burnout_s5=burnout_components["s5"],
                    top_keywords=json.dumps(top_keywords)
                )
                db.add(new_agg)
            
            return True
            
        except Exception as e:
            print(f"Error aggregating weekly data for {channel_id} on {week_start}: {e}")
            return False
    
    def _calculate_weekly_trend(self, db: Session, channel_id: str, 
                              previous_weeks: List[date], metric: str, 
                              current_value: float) -> str:
        """Calculate trend arrow for a specific metric."""
        if not previous_weeks:
            return "→"
        
        # Get previous weekly aggregations
        previous_aggs = db.query(WeeklyAgg).filter(
            and_(
                WeeklyAgg.channel_id == channel_id,
                WeeklyAgg.week_start.in_(previous_weeks)
            )
        ).all()
        
        if not previous_aggs:
            return "→"
        
        # Extract metric values
        previous_values = []
        for agg in previous_aggs:
            if hasattr(agg, metric):
                value = getattr(agg, metric)
                if value is not None:
                    previous_values.append(value)
        
        return calculate_trend_arrow(current_value, previous_values)
    
    def _calculate_burnout_score(self, db: Session, channel_id: str, week_start: date,
                               neg_ratio: float, after_hours_ratio: float, 
                               mean_sent: float, emoji_pos: int, emoji_neg: int,
                               avg_thread_depth: float) -> Dict[str, float]:
        """Calculate burnout score and component breakdown."""
        
        # Component 1: Negative sentiment ratio (weight 0.35)
        s1 = scale_up(neg_ratio, 0.0, 0.5)  # Scale from 0-50% negative
        
        # Component 2: After hours ratio (weight 0.25)
        s2 = scale_up(after_hours_ratio, 0.0, 0.3)  # Scale from 0-30% after hours
        
        # Component 3: Sentiment drop flag (weight 0.20)
        s3 = 0.0
        try:
            # Get sentiment from 2 weeks ago
            two_weeks_ago = week_start - timedelta(weeks=2)
            prev_agg = db.query(WeeklyAgg).filter(
                and_(
                    WeeklyAgg.channel_id == channel_id,
                    WeeklyAgg.week_start == two_weeks_ago
                )
            ).first()
            
            if prev_agg and prev_agg.mean_sent is not None:
                sentiment_drop = prev_agg.mean_sent - mean_sent
                if sentiment_drop > 0.08:  # Significant drop
                    s3 = 1.0
        except:
            pass
        
        # Component 4: Emoji negative ratio (weight 0.10)
        s4 = 0.0
        if emoji_pos + emoji_neg > 0:
            emoji_neg_ratio = emoji_neg / (emoji_pos + emoji_neg)
            s4 = scale_up(emoji_neg_ratio, 0.0, 0.6)
        
        # Component 5: Thread depth (weight 0.10) - long firefights
        s5 = scale_up(min(avg_thread_depth, 10), 0.0, 10.0)  # Cap at 10 replies
        
        # Calculate total score
        total_score = int(100 * (0.35 * s1 + 0.25 * s2 + 0.20 * s3 + 0.10 * s4 + 0.10 * s5))
        total_score = max(0, min(100, total_score))  # Clamp to 0-100
        
        return {
            "total_score": total_score,
            "s1": s1,
            "s2": s2,
            "s3": s3,
            "s4": s4,
            "s5": s5
        }
    
    def aggregate_date_range(self, start_date: date, end_date: date, 
                           channel_id: str = None) -> Dict[str, int]:
        """Aggregate daily metrics for a date range."""
        results = {"daily": 0, "weekly": 0}
        
        current_date = start_date
        processed_weeks = set()
        
        # Process daily aggregations
        while current_date <= end_date:
            count = self.aggregate_daily(current_date, channel_id)
            results["daily"] += count
            
            # Check if we need to process weekly aggregation
            week_start = get_week_start(current_date)
            if week_start not in processed_weeks:
                # Only aggregate if the week is complete or it's the current week
                week_end = week_start + timedelta(days=6)
                if week_end <= end_date or week_start == get_week_start(date.today()):
                    count = self.aggregate_weekly(week_start, channel_id)
                    results["weekly"] += count
                    processed_weeks.add(week_start)
            
            current_date += timedelta(days=1)
        
        return results
    
    def get_daily_metrics(self, channel_id: str, start_date: date, 
                         end_date: date) -> List[Dict[str, Any]]:
        """Get daily metrics for a channel within a date range."""
        db = get_db_session()
        
        try:
            aggs = db.query(DailyAgg).filter(
                and_(
                    DailyAgg.channel_id == channel_id,
                    DailyAgg.date >= start_date,
                    DailyAgg.date <= end_date
                )
            ).order_by(DailyAgg.date).all()
            
            results = []
            for agg in aggs:
                results.append({
                    "date": agg.date.isoformat(),
                    "msg_count": agg.msg_count,
                    "mean_sent": agg.mean_sent,
                    "neg_ratio": agg.neg_ratio,
                    "pos_ratio": agg.pos_ratio,
                    "after_hours_ratio": agg.after_hours_ratio,
                    "emoji_pos": agg.emoji_pos,
                    "emoji_neg": agg.emoji_neg,
                    "top_keywords": json.loads(agg.top_keywords) if agg.top_keywords else []
                })
            
            return results
            
        finally:
            db.close()
    
    def get_weekly_metrics(self, channel_id: str, week_start: date) -> Optional[Dict[str, Any]]:
        """Get weekly metrics for a specific channel and week."""
        db = get_db_session()
        
        try:
            agg = db.query(WeeklyAgg).filter(
                and_(
                    WeeklyAgg.channel_id == channel_id,
                    WeeklyAgg.week_start == week_start
                )
            ).first()
            
            if not agg:
                return None
            
            return {
                "week_start": agg.week_start.isoformat(),
                "msg_count": agg.msg_count,
                "mean_sent": agg.mean_sent,
                "neg_ratio": agg.neg_ratio,
                "pos_ratio": agg.pos_ratio,
                "after_hours_ratio": agg.after_hours_ratio,
                "emoji_pos": agg.emoji_pos,
                "emoji_neg": agg.emoji_neg,
                "sent_trend": agg.sent_trend,
                "neg_trend": agg.neg_trend,
                "activity_trend": agg.activity_trend,
                "burnout_score": agg.burnout_score,
                "burnout_level": agg.burnout_level,
                "burnout_components": {
                    "s1": agg.burnout_s1,
                    "s2": agg.burnout_s2,
                    "s3": agg.burnout_s3,
                    "s4": agg.burnout_s4,
                    "s5": agg.burnout_s5
                },
                "top_keywords": json.loads(agg.top_keywords) if agg.top_keywords else []
            }
            
        finally:
            db.close()


# Global aggregation engine instance
_engine: Optional[AggregationEngine] = None


def get_aggregation_engine() -> AggregationEngine:
    """Get global aggregation engine instance (singleton)."""
    global _engine
    if _engine is None:
        _engine = AggregationEngine()
    return _engine
