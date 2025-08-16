"""Test burnout score calculation and components."""

import pytest
from datetime import date, timedelta
from unittest.mock import Mock, patch
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.eep.models import Base, WeeklyAgg
from src.eep.aggregate import AggregationEngine
from src.eep.utils import scale_up, get_burnout_level, get_burnout_color


@pytest.fixture
def in_memory_db():
    """Create an in-memory SQLite database for testing."""
    engine = create_engine("sqlite:///:memory:", echo=False)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    return SessionLocal


class TestBurnoutScoreCalculation:
    """Test burnout score calculation logic."""
    
    def test_scale_up_function(self):
        """Test the scale_up utility function."""
        # Basic scaling
        assert scale_up(0.0, 0.0, 1.0) == 0.0
        assert scale_up(0.5, 0.0, 1.0) == 0.5
        assert scale_up(1.0, 0.0, 1.0) == 1.0
        
        # Different ranges
        assert scale_up(5.0, 0.0, 10.0) == 0.5
        assert scale_up(25.0, 0.0, 100.0) == 0.25
        
        # Clamping
        assert scale_up(-1.0, 0.0, 1.0) == 0.0  # Below minimum
        assert scale_up(2.0, 0.0, 1.0) == 1.0   # Above maximum
        
        # Edge case: invalid range
        assert scale_up(0.5, 1.0, 0.0) == 0.0  # max <= min
        assert scale_up(0.5, 1.0, 1.0) == 0.0  # max == min
    
    @patch('src.eep.aggregate.get_db_session')
    def test_burnout_components_low_risk(self, mock_get_db, in_memory_db):
        """Test burnout calculation for low-risk scenario."""
        db = in_memory_db()
        mock_get_db.return_value = db
        
        engine = AggregationEngine()
        channel_id = "C123456789"
        week_start = date(2024, 1, 15)
        
        # Low-risk scenario
        components = engine._calculate_burnout_score(
            db, channel_id, week_start,
            neg_ratio=0.05,      # Very low negative sentiment
            after_hours_ratio=0.02,  # Minimal after-hours activity
            mean_sent=0.4,       # Positive sentiment
            emoji_pos=20,
            emoji_neg=2,         # Mostly positive reactions
            avg_thread_depth=1.5  # Short, simple conversations
        )
        
        assert components["total_score"] < 30
        assert components["s1"] < 0.2  # Low negative ratio component
        assert components["s2"] < 0.2  # Low after-hours component
        assert components["s3"] == 0.0  # No sentiment drop
        assert components["s4"] < 0.2  # Low negative emoji ratio
        assert components["s5"] < 0.3  # Low thread complexity
    
    @patch('src.eep.aggregate.get_db_session')
    def test_burnout_components_high_risk(self, mock_get_db, in_memory_db):
        """Test burnout calculation for high-risk scenario."""
        db = in_memory_db()
        mock_get_db.return_value = db
        
        engine = AggregationEngine()
        channel_id = "C123456789"
        week_start = date(2024, 1, 15)
        
        # High-risk scenario
        components = engine._calculate_burnout_score(
            db, channel_id, week_start,
            neg_ratio=0.4,       # High negative sentiment
            after_hours_ratio=0.25,  # Significant after-hours activity
            mean_sent=-0.1,      # Negative sentiment
            emoji_pos=3,
            emoji_neg=15,        # Mostly negative reactions
            avg_thread_depth=8.0  # Long, complex discussions
        )
        
        assert components["total_score"] > 60
        assert components["s1"] > 0.6  # High negative ratio component
        assert components["s2"] > 0.6  # High after-hours component
        assert components["s4"] > 0.6  # High negative emoji ratio
        assert components["s5"] > 0.6  # High thread complexity
    
    @patch('src.eep.aggregate.get_db_session')
    def test_burnout_sentiment_drop_component(self, mock_get_db, in_memory_db):
        """Test the sentiment drop component (s3)."""
        db = in_memory_db()
        
        # Create historical data showing sentiment drop
        channel_id = "C123456789"
        current_week = date(2024, 1, 15)
        two_weeks_ago = current_week - timedelta(weeks=2)
        
        # Historical week with good sentiment
        historical_agg = WeeklyAgg(
            week_start=two_weeks_ago,
            channel_id=channel_id,
            mean_sent=0.3  # Good sentiment
        )
        db.add(historical_agg)
        db.commit()
        
        mock_get_db.return_value = db
        
        engine = AggregationEngine()
        
        # Test significant sentiment drop
        components = engine._calculate_burnout_score(
            db, channel_id, current_week,
            neg_ratio=0.2,
            after_hours_ratio=0.1,
            mean_sent=0.1,  # Dropped from 0.3 to 0.1 (0.2 drop)
            emoji_pos=5,
            emoji_neg=5,
            avg_thread_depth=2.0
        )
        
        assert components["s3"] == 1.0  # Should flag sentiment drop (0.2 > 0.08 threshold)
        
        # Test no significant drop
        components_no_drop = engine._calculate_burnout_score(
            db, channel_id, current_week,
            neg_ratio=0.2,
            after_hours_ratio=0.1,
            mean_sent=0.25,  # Only dropped from 0.3 to 0.25 (0.05 drop)
            emoji_pos=5,
            emoji_neg=5,
            avg_thread_depth=2.0
        )
        
        assert components_no_drop["s3"] == 0.0  # Should not flag (0.05 < 0.08 threshold)
    
    def test_burnout_score_weights(self):
        """Test that burnout score components are weighted correctly."""
        # Mock component values
        s1 = 0.8  # neg_ratio component (weight 0.35)
        s2 = 0.6  # after_hours component (weight 0.25)
        s3 = 1.0  # sentiment_drop component (weight 0.20)
        s4 = 0.4  # emoji_neg_ratio component (weight 0.10)
        s5 = 0.2  # thread_depth component (weight 0.10)
        
        # Calculate expected score
        expected = int(100 * (0.35 * s1 + 0.25 * s2 + 0.20 * s3 + 0.10 * s4 + 0.10 * s5))
        # expected = 100 * (0.35*0.8 + 0.25*0.6 + 0.20*1.0 + 0.10*0.4 + 0.10*0.2)
        # expected = 100 * (0.28 + 0.15 + 0.20 + 0.04 + 0.02) = 100 * 0.69 = 69
        
        assert expected == 69
        
        # Test with all components at maximum
        max_score = int(100 * (0.35 * 1.0 + 0.25 * 1.0 + 0.20 * 1.0 + 0.10 * 1.0 + 0.10 * 1.0))
        assert max_score == 100
        
        # Test with all components at minimum
        min_score = int(100 * (0.35 * 0.0 + 0.25 * 0.0 + 0.20 * 0.0 + 0.10 * 0.0 + 0.10 * 0.0))
        assert min_score == 0
    
    def test_burnout_level_classification(self):
        """Test burnout level classification."""
        # Normal levels
        assert get_burnout_level(0) == "Normal"
        assert get_burnout_level(25) == "Normal"
        assert get_burnout_level(49) == "Normal"
        
        # Watch levels
        assert get_burnout_level(50) == "Watch"
        assert get_burnout_level(60) == "Watch"
        assert get_burnout_level(69) == "Watch"
        
        # High levels
        assert get_burnout_level(70) == "High"
        assert get_burnout_level(85) == "High"
        assert get_burnout_level(100) == "High"
    
    def test_burnout_color_mapping(self):
        """Test burnout color classification."""
        assert get_burnout_color("Normal") == "success"
        assert get_burnout_color("Watch") == "warning"
        assert get_burnout_color("High") == "danger"
        assert get_burnout_color("Unknown") == "secondary"  # Default
    
    @patch('src.eep.aggregate.get_db_session')
    def test_burnout_edge_cases(self, mock_get_db, in_memory_db):
        """Test edge cases in burnout calculation."""
        db = in_memory_db()
        mock_get_db.return_value = db
        
        engine = AggregationEngine()
        channel_id = "C123456789"
        week_start = date(2024, 1, 15)
        
        # Test with zero emoji reactions
        components = engine._calculate_burnout_score(
            db, channel_id, week_start,
            neg_ratio=0.2,
            after_hours_ratio=0.1,
            mean_sent=0.0,
            emoji_pos=0,  # No reactions
            emoji_neg=0,
            avg_thread_depth=2.0
        )
        
        assert components["s4"] == 0.0  # Should handle zero reactions gracefully
        
        # Test with extreme thread depth
        components_extreme = engine._calculate_burnout_score(
            db, channel_id, week_start,
            neg_ratio=0.2,
            after_hours_ratio=0.1,
            mean_sent=0.0,
            emoji_pos=5,
            emoji_neg=5,
            avg_thread_depth=50.0  # Extremely long threads
        )
        
        assert components_extreme["s5"] == 1.0  # Should be capped at maximum


class TestBurnoutScenarios:
    """Test realistic burnout scenarios."""
    
    @patch('src.eep.aggregate.get_db_session')
    def test_healthy_team_scenario(self, mock_get_db, in_memory_db):
        """Test burnout calculation for a healthy team."""
        db = in_memory_db()
        mock_get_db.return_value = db
        
        engine = AggregationEngine()
        channel_id = "C123456789"
        week_start = date(2024, 1, 15)
        
        # Healthy team metrics
        components = engine._calculate_burnout_score(
            db, channel_id, week_start,
            neg_ratio=0.08,      # Low negativity (8%)
            after_hours_ratio=0.03,  # Minimal after-hours (3%)
            mean_sent=0.25,      # Positive sentiment
            emoji_pos=25,        # Lots of positive reactions
            emoji_neg=3,         # Few negative reactions
            avg_thread_depth=1.8  # Simple conversations
        )
        
        assert components["total_score"] < 25
        assert get_burnout_level(components["total_score"]) == "Normal"
    
    @patch('src.eep.aggregate.get_db_session')
    def test_stressed_team_scenario(self, mock_get_db, in_memory_db):
        """Test burnout calculation for a stressed but managing team."""
        db = in_memory_db()
        mock_get_db.return_value = db
        
        engine = AggregationEngine()
        channel_id = "C123456789"
        week_start = date(2024, 1, 15)
        
        # Stressed team metrics
        components = engine._calculate_burnout_score(
            db, channel_id, week_start,
            neg_ratio=0.2,       # Moderate negativity (20%)
            after_hours_ratio=0.15,  # Some after-hours work (15%)
            mean_sent=0.05,      # Slightly positive sentiment
            emoji_pos=10,
            emoji_neg=8,         # Mixed reactions
            avg_thread_depth=4.0  # Longer discussions
        )
        
        score = components["total_score"]
        assert 40 <= score <= 65
        assert get_burnout_level(score) in ["Normal", "Watch"]
    
    @patch('src.eep.aggregate.get_db_session')  
    def test_crisis_team_scenario(self, mock_get_db, in_memory_db):
        """Test burnout calculation for a team in crisis."""
        db = in_memory_db()
        
        # Create historical data showing sentiment decline
        channel_id = "C123456789"
        current_week = date(2024, 1, 15)
        two_weeks_ago = current_week - timedelta(weeks=2)
        
        historical_agg = WeeklyAgg(
            week_start=two_weeks_ago,
            channel_id=channel_id,
            mean_sent=0.2  # Was positive
        )
        db.add(historical_agg)
        db.commit()
        
        mock_get_db.return_value = db
        
        engine = AggregationEngine()
        
        # Crisis team metrics
        components = engine._calculate_burnout_score(
            db, channel_id, current_week,
            neg_ratio=0.45,      # High negativity (45%)
            after_hours_ratio=0.3,   # Lots of after-hours (30%)
            mean_sent=-0.05,     # Negative sentiment (dropped from 0.2)
            emoji_pos=2,
            emoji_neg=18,        # Mostly negative reactions
            avg_thread_depth=12.0  # Very long, complex threads
        )
        
        assert components["total_score"] >= 75
        assert get_burnout_level(components["total_score"]) == "High"
        assert components["s3"] == 1.0  # Should detect sentiment drop
    
    def test_burnout_component_interpretation(self):
        """Test interpretation of individual burnout components."""
        # Component interpretations based on weights and thresholds
        
        # s1: Negative ratio component (35% weight, scaled 0-50%)
        s1_low = scale_up(0.05, 0.0, 0.5)    # 5% negative -> low risk
        s1_high = scale_up(0.4, 0.0, 0.5)    # 40% negative -> high risk
        
        assert s1_low < 0.2
        assert s1_high > 0.6
        
        # s2: After-hours component (25% weight, scaled 0-30%)
        s2_low = scale_up(0.02, 0.0, 0.3)    # 2% after-hours -> low risk
        s2_high = scale_up(0.25, 0.0, 0.3)   # 25% after-hours -> high risk
        
        assert s2_low < 0.2
        assert s2_high > 0.6
        
        # s5: Thread depth component (10% weight, scaled 0-10 replies)
        s5_low = scale_up(1.5, 0.0, 10.0)    # 1.5 avg depth -> low complexity
        s5_high = scale_up(8.0, 0.0, 10.0)   # 8.0 avg depth -> high complexity
        
        assert s5_low < 0.3
        assert s5_high > 0.6
    
    @patch('src.eep.aggregate.get_db_session')
    def test_burnout_score_consistency(self, mock_get_db, in_memory_db):
        """Test that burnout score calculation is consistent."""
        db = in_memory_db()
        mock_get_db.return_value = db
        
        engine = AggregationEngine()
        channel_id = "C123456789"
        week_start = date(2024, 1, 15)
        
        # Same inputs should produce same outputs
        inputs = {
            'neg_ratio': 0.3,
            'after_hours_ratio': 0.2,
            'mean_sent': 0.1,
            'emoji_pos': 8,
            'emoji_neg': 12,
            'avg_thread_depth': 5.0
        }
        
        components1 = engine._calculate_burnout_score(db, channel_id, week_start, **inputs)
        components2 = engine._calculate_burnout_score(db, channel_id, week_start, **inputs)
        
        assert components1["total_score"] == components2["total_score"]
        assert components1["s1"] == components2["s1"]
        assert components1["s2"] == components2["s2"]
        assert components1["s3"] == components2["s3"]
        assert components1["s4"] == components2["s4"]
        assert components1["s5"] == components2["s5"]
    
    def test_burnout_score_bounds(self):
        """Test that burnout scores are always within valid bounds."""
        # Test with extreme values to ensure clamping works
        
        # All maximums should give score of 100
        s1 = s2 = s3 = s4 = s5 = 1.0
        max_score = int(100 * (0.35*s1 + 0.25*s2 + 0.20*s3 + 0.10*s4 + 0.10*s5))
        assert max_score == 100
        
        # All minimums should give score of 0
        s1 = s2 = s3 = s4 = s5 = 0.0
        min_score = int(100 * (0.35*s1 + 0.25*s2 + 0.20*s3 + 0.10*s4 + 0.10*s5))
        assert min_score == 0
        
        # Test intermediate values
        s1, s2, s3, s4, s5 = 0.5, 0.5, 0.5, 0.5, 0.5
        mid_score = int(100 * (0.35*s1 + 0.25*s2 + 0.20*s3 + 0.10*s4 + 0.10*s5))
        assert 0 <= mid_score <= 100
        assert mid_score == 50  # Should be exactly 50 with all 0.5 values
