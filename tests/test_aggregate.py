"""Test aggregation engine functionality."""

import pytest
from datetime import date, datetime, timedelta
from unittest.mock import Mock, patch
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.eep.models import Base, Message, Reaction, DailyAgg, WeeklyAgg, Channel
from src.eep.aggregate import AggregationEngine
from src.eep.utils import get_week_start


@pytest.fixture
def in_memory_db():
    """Create an in-memory SQLite database for testing."""
    engine = create_engine("sqlite:///:memory:", echo=False)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    return SessionLocal


@pytest.fixture
def sample_channel(in_memory_db):
    """Create a sample channel for testing."""
    db = in_memory_db()
    try:
        channel = Channel(
            channel_id="C123456789",
            name="test-channel",
            is_private=False,
            is_enabled=True
        )
        db.add(channel)
        db.commit()
        return channel
    finally:
        db.close()


@pytest.fixture
def sample_messages(in_memory_db, sample_channel):
    """Create sample messages for testing."""
    db = in_memory_db()
    try:
        test_date = date(2024, 1, 15)  # Monday
        messages = []
        
        # Create messages with various sentiment scores
        message_data = [
            {"text": "Great work team!", "sent_score": 0.8, "hour": 10},
            {"text": "This is broken", "sent_score": -0.6, "hour": 14}, 
            {"text": "Meeting at 3pm", "sent_score": 0.0, "hour": 15},
            {"text": "Love this feature!", "sent_score": 0.7, "hour": 16},
            {"text": "Having issues", "sent_score": -0.4, "hour": 20},  # After hours
        ]
        
        for i, data in enumerate(message_data):
            message = Message(
                channel_id=sample_channel.channel_id,
                ts=f"1705344000.{i:06d}",  # Mock timestamp
                user_id="U123456789",
                text=data["text"],
                date=test_date,
                hour=data["hour"],
                sent_score=data["sent_score"],
                sent_label="pos" if data["sent_score"] > 0.2 else "neg" if data["sent_score"] < -0.2 else "neu",
                vader_score=data["sent_score"] * 0.9,
                emoji_pos_ct=1 if data["sent_score"] > 0 else 0,
                emoji_neg_ct=1 if data["sent_score"] < 0 else 0,
                created_at=datetime.utcnow()
            )
            messages.append(message)
            db.add(message)
        
        db.commit()
        return messages
    finally:
        db.close()


@pytest.fixture
def sample_reactions(in_memory_db, sample_messages):
    """Create sample reactions for testing."""
    db = in_memory_db()
    try:
        reactions = []
        
        # Add reactions to some messages
        reaction_data = [
            {"message_ts": sample_messages[0].ts, "name": "thumbsup", "sentiment_score": 0.6},
            {"message_ts": sample_messages[1].ts, "name": "thumbsdown", "sentiment_score": -0.6},
            {"message_ts": sample_messages[3].ts, "name": "heart", "sentiment_score": 0.8},
        ]
        
        for data in reaction_data:
            reaction = Reaction(
                message_ts=data["message_ts"],
                channel_id=sample_messages[0].channel_id,
                name=data["name"],
                user_id="U987654321",
                date=sample_messages[0].date,
                sentiment_score=data["sentiment_score"]
            )
            reactions.append(reaction)
            db.add(reaction)
        
        db.commit()
        return reactions
    finally:
        db.close()


class TestAggregationEngine:
    """Test cases for AggregationEngine class."""
    
    @patch('src.eep.aggregate.get_db_session')
    def test_aggregate_daily_channel(self, mock_get_db, in_memory_db, sample_messages, sample_reactions):
        """Test daily aggregation for a single channel."""
        db = in_memory_db()
        mock_get_db.return_value = db
        
        engine = AggregationEngine()
        test_date = date(2024, 1, 15)
        channel_id = "C123456789"
        
        # Run aggregation
        result = engine._aggregate_daily_channel(db, test_date, channel_id)
        
        assert result is True
        
        # Check that daily aggregation was created
        daily_agg = db.query(DailyAgg).filter(
            DailyAgg.date == test_date,
            DailyAgg.channel_id == channel_id
        ).first()
        
        assert daily_agg is not None
        assert daily_agg.msg_count == 5
        
        # Check sentiment calculations
        expected_mean_sent = (0.8 + (-0.6) + 0.0 + 0.7 + (-0.4)) / 5
        assert abs(daily_agg.mean_sent - expected_mean_sent) < 0.01
        
        # Check ratios
        assert daily_agg.neg_ratio == 2/5  # 2 negative messages out of 5
        assert daily_agg.pos_ratio == 2/5  # 2 positive messages out of 5
        assert daily_agg.after_hours_ratio == 1/5  # 1 after-hours message
        
        # Check emoji counts from reactions
        assert daily_agg.emoji_pos == 2  # thumbsup + heart
        assert daily_agg.emoji_neg == 1  # thumbsdown
    
    @patch('src.eep.aggregate.get_db_session')
    def test_aggregate_daily_no_messages(self, mock_get_db, in_memory_db):
        """Test daily aggregation with no messages."""
        db = in_memory_db()
        mock_get_db.return_value = db
        
        engine = AggregationEngine()
        test_date = date(2024, 1, 16)  # Different date with no messages
        channel_id = "C123456789"
        
        result = engine._aggregate_daily_channel(db, test_date, channel_id)
        
        assert result is False  # Should return False when no messages
    
    @patch('src.eep.aggregate.get_db_session')
    def test_aggregate_daily_update_existing(self, mock_get_db, in_memory_db, sample_messages):
        """Test updating existing daily aggregation."""
        db = in_memory_db()
        mock_get_db.return_value = db
        
        engine = AggregationEngine()
        test_date = date(2024, 1, 15)
        channel_id = "C123456789"
        
        # Create initial aggregation
        initial_agg = DailyAgg(
            date=test_date,
            channel_id=channel_id,
            msg_count=3,
            mean_sent=0.5
        )
        db.add(initial_agg)
        db.commit()
        
        # Run aggregation again
        result = engine._aggregate_daily_channel(db, test_date, channel_id)
        
        assert result is True
        
        # Check that existing record was updated
        updated_agg = db.query(DailyAgg).filter(
            DailyAgg.date == test_date,
            DailyAgg.channel_id == channel_id
        ).first()
        
        assert updated_agg.msg_count == 5  # Updated count
        assert updated_agg.mean_sent != 0.5  # Updated sentiment
    
    @patch('src.eep.aggregate.get_db_session')
    def test_aggregate_weekly_channel(self, mock_get_db, in_memory_db, sample_messages):
        """Test weekly aggregation for a single channel."""
        db = in_memory_db()
        mock_get_db.return_value = db
        
        # Create daily aggregation first
        test_date = date(2024, 1, 15)  # Monday
        week_start = get_week_start(test_date)
        channel_id = "C123456789"
        
        daily_agg = DailyAgg(
            date=test_date,
            channel_id=channel_id,
            msg_count=5,
            mean_sent=0.1,
            neg_ratio=0.4,
            pos_ratio=0.4,
            after_hours_ratio=0.2,
            emoji_pos=2,
            emoji_neg=1,
            thread_replies_count=1,
            avg_thread_depth=2.0
        )
        db.add(daily_agg)
        db.commit()
        
        engine = AggregationEngine()
        mock_get_db.return_value = db
        
        # Run weekly aggregation
        result = engine._aggregate_weekly_channel(db, week_start, channel_id)
        
        assert result is True
        
        # Check that weekly aggregation was created
        weekly_agg = db.query(WeeklyAgg).filter(
            WeeklyAgg.week_start == week_start,
            WeeklyAgg.channel_id == channel_id
        ).first()
        
        assert weekly_agg is not None
        assert weekly_agg.msg_count == 5
        assert weekly_agg.mean_sent == 0.1
        assert weekly_agg.neg_ratio == 0.4
        assert weekly_agg.pos_ratio == 0.4
        assert weekly_agg.after_hours_ratio == 0.2
        assert weekly_agg.emoji_pos == 2
        assert weekly_agg.emoji_neg == 1
        
        # Check burnout score was calculated
        assert weekly_agg.burnout_score >= 0
        assert weekly_agg.burnout_score <= 100
        assert weekly_agg.burnout_level in ["Normal", "Watch", "High"]
    
    @patch('src.eep.aggregate.get_db_session')
    def test_calculate_burnout_score(self, mock_get_db, in_memory_db):
        """Test burnout score calculation."""
        db = in_memory_db()
        mock_get_db.return_value = db
        
        engine = AggregationEngine()
        week_start = date(2024, 1, 15)
        channel_id = "C123456789"
        
        # Test high burnout scenario
        components = engine._calculate_burnout_score(
            db, channel_id, week_start,
            neg_ratio=0.5,  # High negative ratio
            after_hours_ratio=0.3,  # High after-hours
            mean_sent=-0.2,  # Negative sentiment
            emoji_pos=1,
            emoji_neg=5,  # More negative reactions
            avg_thread_depth=8.0  # Long threads
        )
        
        assert components["total_score"] > 50  # Should be high risk
        assert 0 <= components["s1"] <= 1
        assert 0 <= components["s2"] <= 1
        assert 0 <= components["s3"] <= 1
        assert 0 <= components["s4"] <= 1
        assert 0 <= components["s5"] <= 1
        
        # Test low burnout scenario
        components_low = engine._calculate_burnout_score(
            db, channel_id, week_start,
            neg_ratio=0.1,  # Low negative ratio
            after_hours_ratio=0.05,  # Low after-hours
            mean_sent=0.3,  # Positive sentiment
            emoji_pos=10,
            emoji_neg=1,  # More positive reactions
            avg_thread_depth=2.0  # Short threads
        )
        
        assert components_low["total_score"] < 30  # Should be low risk
    
    def test_burnout_score_components(self):
        """Test individual burnout score components."""
        from src.eep.utils import scale_up
        
        # Test scale_up function
        assert scale_up(0.0, 0.0, 1.0) == 0.0
        assert scale_up(1.0, 0.0, 1.0) == 1.0
        assert scale_up(0.5, 0.0, 1.0) == 0.5
        assert scale_up(2.0, 0.0, 1.0) == 1.0  # Should clamp to max
        assert scale_up(-1.0, 0.0, 1.0) == 0.0  # Should clamp to min
    
    @patch('src.eep.aggregate.get_db_session')
    def test_calculate_weekly_trend(self, mock_get_db, in_memory_db):
        """Test weekly trend calculation."""
        db = in_memory_db()
        mock_get_db.return_value = db
        
        # Create historical weekly data
        channel_id = "C123456789"
        base_date = date(2024, 1, 15)
        
        # Create 4 previous weeks with declining sentiment
        for i in range(4):
            week_start = base_date - timedelta(weeks=i+1)
            weekly_agg = WeeklyAgg(
                week_start=week_start,
                channel_id=channel_id,
                mean_sent=0.5 - (i * 0.1),  # Declining trend
                neg_ratio=0.2 + (i * 0.05),  # Increasing negative
                msg_count=100 - (i * 5)  # Declining activity
            )
            db.add(weekly_agg)
        
        db.commit()
        
        engine = AggregationEngine()
        mock_get_db.return_value = db
        
        # Test trend calculation
        previous_weeks = [base_date - timedelta(weeks=i) for i in range(1, 5)]
        
        # Current values showing improvement
        sent_trend = engine._calculate_weekly_trend(
            db, channel_id, previous_weeks, "mean_sent", 0.6
        )
        assert sent_trend == "↑"  # Should show improvement
        
        # Current values showing decline
        neg_trend = engine._calculate_weekly_trend(
            db, channel_id, previous_weeks, "neg_ratio", 0.4
        )
        assert neg_trend == "↑"  # Increasing negative ratio
    
    @patch('src.eep.aggregate.get_enabled_channels')
    @patch('src.eep.aggregate.get_db_session')
    def test_aggregate_daily_multiple_channels(self, mock_get_db, mock_get_channels, in_memory_db):
        """Test daily aggregation across multiple channels."""
        db = in_memory_db()
        mock_get_db.return_value = db
        mock_get_channels.return_value = ["C123456789", "C987654321"]
        
        # Create channels
        for channel_id in ["C123456789", "C987654321"]:
            channel = Channel(
                channel_id=channel_id,
                name=f"test-{channel_id[-3:]}",
                is_enabled=True
            )
            db.add(channel)
        
        # Create messages for both channels
        test_date = date(2024, 1, 15)
        for channel_id in ["C123456789", "C987654321"]:
            message = Message(
                channel_id=channel_id,
                ts=f"1705344000.{channel_id[-3:]}",
                text="Test message",
                date=test_date,
                hour=10,
                sent_score=0.5,
                sent_label="pos"
            )
            db.add(message)
        
        db.commit()
        
        engine = AggregationEngine()
        
        # Run aggregation for all channels
        count = engine.aggregate_daily(test_date)
        
        assert count == 2  # Should process both channels
        
        # Verify both aggregations were created
        aggs = db.query(DailyAgg).filter(DailyAgg.date == test_date).all()
        assert len(aggs) == 2
        
        channel_ids = [agg.channel_id for agg in aggs]
        assert "C123456789" in channel_ids
        assert "C987654321" in channel_ids


class TestAggregationUtils:
    """Test utility functions used by aggregation engine."""
    
    def test_get_week_start(self):
        """Test week start calculation."""
        from src.eep.utils import get_week_start
        
        # Test various days of the week
        monday = date(2024, 1, 15)  # Monday
        tuesday = date(2024, 1, 16)  # Tuesday
        sunday = date(2024, 1, 21)  # Sunday
        
        assert get_week_start(monday) == monday
        assert get_week_start(tuesday) == monday
        assert get_week_start(sunday) == monday
    
    def test_get_date_range_for_week(self):
        """Test date range calculation for a week."""
        from src.eep.utils import get_date_range_for_week
        
        week_start = date(2024, 1, 15)  # Monday
        start, end = get_date_range_for_week(week_start)
        
        assert start == week_start
        assert end == date(2024, 1, 21)  # Sunday
        assert (end - start).days == 6
    
    def test_calculate_trend_arrow(self):
        """Test trend arrow calculation."""
        from src.eep.utils import calculate_trend_arrow
        
        # Test improving trend
        assert calculate_trend_arrow(1.0, [0.8, 0.7, 0.6, 0.5]) == "↑"
        
        # Test declining trend
        assert calculate_trend_arrow(0.5, [0.8, 0.7, 0.6, 0.7]) == "↓"
        
        # Test stable trend
        assert calculate_trend_arrow(0.6, [0.6, 0.6, 0.6, 0.6]) == "→"
        
        # Test with no previous data
        assert calculate_trend_arrow(0.5, []) == "→"
    
    def test_get_burnout_level(self):
        """Test burnout level classification."""
        from src.eep.utils import get_burnout_level
        
        assert get_burnout_level(25) == "Normal"
        assert get_burnout_level(49) == "Normal"
        assert get_burnout_level(50) == "Watch"
        assert get_burnout_level(69) == "Watch"
        assert get_burnout_level(70) == "High"
        assert get_burnout_level(100) == "High"


class TestAggregationEdgeCases:
    """Test edge cases and error handling."""
    
    @patch('src.eep.aggregate.get_db_session')
    def test_aggregate_daily_database_error(self, mock_get_db):
        """Test handling of database errors during aggregation."""
        mock_db = Mock()
        mock_db.query.side_effect = Exception("Database error")
        mock_get_db.return_value = mock_db
        
        engine = AggregationEngine()
        
        # Should handle database errors gracefully
        count = engine.aggregate_daily(date.today(), "C123456789")
        assert count == 0  # Should return 0 on error
    
    def test_aggregate_date_range(self):
        """Test date range aggregation."""
        engine = AggregationEngine()
        
        start_date = date(2024, 1, 15)
        end_date = date(2024, 1, 21)  # One week
        
        with patch.object(engine, 'aggregate_daily') as mock_daily, \
             patch.object(engine, 'aggregate_weekly') as mock_weekly:
            
            mock_daily.return_value = 1
            mock_weekly.return_value = 1
            
            results = engine.aggregate_date_range(start_date, end_date)
            
            assert results["daily"] >= 7  # Should call daily for each day
            assert results["weekly"] >= 1  # Should call weekly for the week
    
    @patch('src.eep.aggregate.get_db_session')
    def test_get_metrics_no_data(self, mock_get_db, in_memory_db):
        """Test getting metrics when no data exists."""
        db = in_memory_db()
        mock_get_db.return_value = db
        
        engine = AggregationEngine()
        
        # Test daily metrics with no data
        daily_metrics = engine.get_daily_metrics(
            "C123456789", 
            date(2024, 1, 15), 
            date(2024, 1, 21)
        )
        assert daily_metrics == []
        
        # Test weekly metrics with no data
        weekly_metrics = engine.get_weekly_metrics("C123456789", date(2024, 1, 15))
        assert weekly_metrics is None
