"""Test insights generation functionality."""

import pytest
import json
from datetime import date, timedelta
from unittest.mock import Mock, patch, MagicMock
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.eep.models import Base, WeeklyAgg, Insight, Channel, Message
from src.eep.insights import InsightsGenerator, InsightData


@pytest.fixture
def in_memory_db():
    """Create an in-memory SQLite database for testing."""
    engine = create_engine("sqlite:///:memory:", echo=False)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    return SessionLocal


@pytest.fixture
def sample_weekly_data(in_memory_db):
    """Create sample weekly aggregation data."""
    db = in_memory_db()
    try:
        channel = Channel(
            channel_id="C123456789",
            name="test-channel",
            is_enabled=True
        )
        db.add(channel)
        
        week_start = date(2024, 1, 15)
        weekly_agg = WeeklyAgg(
            week_start=week_start,
            channel_id="C123456789",
            msg_count=150,
            mean_sent=0.1,
            neg_ratio=0.3,
            pos_ratio=0.4,
            after_hours_ratio=0.15,
            emoji_pos=25,
            emoji_neg=8,
            burnout_score=55,
            burnout_level="Watch",
            sent_trend="↓",
            neg_trend="↑",
            activity_trend="→",
            burnout_s1=0.6,
            burnout_s2=0.5,
            burnout_s3=0.0,
            burnout_s4=0.2,
            burnout_s5=0.3,
            top_keywords=json.dumps(["project", "deadline", "issue", "meeting", "help"])
        )
        db.add(weekly_agg)
        
        # Add some sample messages
        for i, (text, score) in enumerate([
            ("Great work on the project!", 0.7),
            ("We're having issues with the deployment", -0.5),
            ("Meeting scheduled for tomorrow", 0.0),
            ("This is really frustrating", -0.8),
            ("Love the new feature!", 0.6)
        ]):
            message = Message(
                channel_id="C123456789",
                ts=f"1705344000.{i:06d}",
                text=text,
                date=week_start,
                hour=10 + i,
                sent_score=score,
                sent_label="pos" if score > 0.2 else "neg" if score < -0.2 else "neu"
            )
            db.add(message)
        
        db.commit()
        return weekly_agg
    finally:
        db.close()


class TestInsightsGenerator:
    """Test cases for InsightsGenerator class."""
    
    def test_init(self):
        """Test InsightsGenerator initialization."""
        generator = InsightsGenerator()
        
        assert generator.ollama_host is not None
        assert generator.ollama_model is not None
        assert generator.insights_provider is not None
    
    @patch('src.eep.insights.get_db_session')
    def test_get_weekly_data(self, mock_get_db, in_memory_db, sample_weekly_data):
        """Test getting weekly aggregation data."""
        db = in_memory_db()
        mock_get_db.return_value = db
        
        generator = InsightsGenerator()
        channel_id = "C123456789"
        week_start = date(2024, 1, 15)
        
        weekly_data = generator._get_weekly_data(channel_id, week_start)
        
        assert weekly_data is not None
        assert weekly_data["msg_count"] == 150
        assert weekly_data["mean_sent"] == 0.1
        assert weekly_data["neg_ratio"] == 0.3
        assert weekly_data["pos_ratio"] == 0.4
        assert weekly_data["burnout_score"] == 55
        assert weekly_data["burnout_level"] == "Watch"
        assert "burnout_components" in weekly_data
    
    @patch('src.eep.insights.get_db_session')
    def test_get_weekly_data_not_found(self, mock_get_db, in_memory_db):
        """Test getting weekly data when no data exists."""
        db = in_memory_db()
        mock_get_db.return_value = db
        
        generator = InsightsGenerator()
        
        weekly_data = generator._get_weekly_data("C999999999", date(2024, 1, 15))
        
        assert weekly_data is None
    
    @patch('src.eep.insights.get_db_session')
    def test_prepare_context_data(self, mock_get_db, in_memory_db, sample_weekly_data):
        """Test preparing context data for insights generation."""
        db = in_memory_db()
        mock_get_db.return_value = db
        
        generator = InsightsGenerator()
        channel_id = "C123456789"
        week_start = date(2024, 1, 15)
        
        weekly_data = {
            "msg_count": 150,
            "mean_sent": 0.1,
            "neg_ratio": 0.3,
            "pos_ratio": 0.4,
            "after_hours_ratio": 0.15,
            "burnout_score": 55,
            "burnout_level": "Watch",
            "sent_trend": "↓",
            "neg_trend": "↑",
            "activity_trend": "→",
            "emoji_pos": 25,
            "emoji_neg": 8,
            "top_keywords": ["project", "deadline", "issue", "meeting", "help"]
        }
        
        context_data = generator._prepare_context_data(channel_id, week_start, weekly_data)
        
        assert context_data["week"] == "2024-01-15"
        assert context_data["channel"] == "test-channel"
        assert context_data["stats"]["msg_count"] == 150
        assert context_data["stats"]["burnout_score"] == 55
        assert "trend" in context_data["stats"]
        assert len(context_data["anonymized_examples"]) <= 5
        assert "top_positive_terms" in context_data
        assert "top_negative_terms" in context_data
    
    def test_generate_rule_based_insights_normal(self):
        """Test rule-based insights generation for normal scenario."""
        generator = InsightsGenerator()
        
        context_data = {
            "channel": "test-channel",
            "stats": {
                "msg_count": 80,
                "mean_sent": 0.2,
                "neg_ratio": 0.1,
                "pos_ratio": 0.6,
                "after_hours_ratio": 0.05,
                "burnout_score": 25,
                "trend": {"mean_sent": "→", "neg_ratio": "↓", "activity": "↑"}
            }
        }
        
        insights = generator._generate_rule_based_insights(context_data)
        
        assert isinstance(insights, InsightData)
        assert insights.generated_by == "rule-based"
        assert "test-channel" in insights.summary_md
        assert "moderate activity" in insights.summary_md
        assert "positive" in insights.summary_md
        assert "No significant risks" in insights.risks_md
        assert len(insights.actions_md.split("•")) >= 3  # At least 3 actions
    
    def test_generate_rule_based_insights_high_risk(self):
        """Test rule-based insights generation for high-risk scenario.""" 
        generator = InsightsGenerator()
        
        context_data = {
            "channel": "test-channel",
            "stats": {
                "msg_count": 200,
                "mean_sent": -0.1,
                "neg_ratio": 0.4,
                "pos_ratio": 0.2,
                "after_hours_ratio": 0.25,
                "burnout_score": 75,
                "trend": {"mean_sent": "↓", "neg_ratio": "↑", "activity": "↑"}
            }
        }
        
        insights = generator._generate_rule_based_insights(context_data)
        
        assert isinstance(insights, InsightData)
        assert "negative" in insights.summary_md
        assert "High burnout risk" in insights.summary_md
        assert "High burnout risk" in insights.risks_md
        assert "High negative sentiment" in insights.risks_md
        assert "After-hours activity" in insights.risks_md
        assert "Schedule 1:1s" in insights.actions_md
        assert "Review current project priorities" in insights.actions_md
    
    @patch('src.eep.insights.ollama')
    def test_generate_llm_insights_success(self, mock_ollama):
        """Test LLM insights generation with successful response."""
        # Mock ollama response
        mock_response = {
            "message": {
                "content": json.dumps({
                    "summary": "Team showing moderate stress with declining sentiment trends.",
                    "risks": "• Increasing negative sentiment\n• After-hours communication patterns",
                    "actions": "• Schedule team check-in\n• Review workload distribution\n• Address process blockers"
                })
            }
        }
        mock_ollama.chat.return_value = mock_response
        
        generator = InsightsGenerator()
        generator.insights_provider = "ollama"
        
        context_data = {
            "week": "2024-01-15",
            "channel": "test-channel",
            "stats": {"msg_count": 100, "burnout_score": 60},
            "top_positive_terms": ["good", "great"],
            "top_negative_terms": ["issue", "problem"],
            "anonymized_examples": []
        }
        
        insights = generator._generate_llm_insights(context_data)
        
        assert isinstance(insights, InsightData)
        assert insights.generated_by == "ollama"
        assert insights.model_name is not None
        assert "moderate stress" in insights.summary_md
        assert "negative sentiment" in insights.risks_md
        assert "Schedule team check-in" in insights.actions_md
        
        # Verify ollama was called with correct parameters
        mock_ollama.chat.assert_called_once()
        call_args = mock_ollama.chat.call_args
        assert call_args[1]["model"] is not None
        assert len(call_args[1]["messages"]) == 2  # system + user
    
    @patch('src.eep.insights.ollama')
    def test_generate_llm_insights_json_parse_error(self, mock_ollama):
        """Test LLM insights generation with JSON parsing error."""
        # Mock ollama response with invalid JSON
        mock_response = {
            "message": {
                "content": "This is not valid JSON content"
            }
        }
        mock_ollama.chat.return_value = mock_response
        
        generator = InsightsGenerator()
        generator.insights_provider = "ollama"
        
        context_data = {
            "week": "2024-01-15",
            "channel": "test-channel", 
            "stats": {"msg_count": 100, "burnout_score": 60},
            "top_positive_terms": [],
            "top_negative_terms": [],
            "anonymized_examples": []
        }
        
        # Should fallback to rule-based when JSON parsing fails
        with patch.object(generator, '_generate_rule_based_insights') as mock_rule_based:
            mock_rule_based.return_value = InsightData(
                summary_md="Fallback summary",
                risks_md="Fallback risks",
                actions_md="Fallback actions",
                generated_by="rule-based"
            )
            
            insights = generator._generate_llm_insights(context_data)
            
            assert insights.generated_by == "rule-based"
            mock_rule_based.assert_called_once()
    
    @patch('src.eep.insights.ollama')
    def test_generate_llm_insights_exception(self, mock_ollama):
        """Test LLM insights generation with exception."""
        # Mock ollama to raise exception
        mock_ollama.chat.side_effect = Exception("Connection error")
        
        generator = InsightsGenerator()
        generator.insights_provider = "ollama"
        
        context_data = {
            "week": "2024-01-15",
            "channel": "test-channel",
            "stats": {"msg_count": 100, "burnout_score": 60},
            "top_positive_terms": [],
            "top_negative_terms": [],
            "anonymized_examples": []
        }
        
        # Should fallback to rule-based when exception occurs
        with patch.object(generator, '_generate_rule_based_insights') as mock_rule_based:
            mock_rule_based.return_value = InsightData(
                summary_md="Fallback summary",
                risks_md="Fallback risks", 
                actions_md="Fallback actions",
                generated_by="rule-based"
            )
            
            insights = generator._generate_llm_insights(context_data)
            
            assert insights.generated_by == "rule-based"
            mock_rule_based.assert_called_once()
    
    @patch('src.eep.insights.get_db_session')
    def test_save_insights_new(self, mock_get_db, in_memory_db):
        """Test saving new insights to database."""
        db = in_memory_db()
        mock_get_db.return_value = db
        
        generator = InsightsGenerator()
        channel_id = "C123456789"
        week_start = date(2024, 1, 15)
        
        insight_data = InsightData(
            summary_md="Test summary",
            risks_md="Test risks",
            actions_md="Test actions",
            generated_by="test",
            model_name="test-model"
        )
        
        result = generator.save_insights(channel_id, week_start, insight_data)
        
        assert result is True
        
        # Verify insight was saved
        saved_insight = db.query(Insight).filter(
            Insight.channel_id == channel_id,
            Insight.week_start == week_start
        ).first()
        
        assert saved_insight is not None
        assert saved_insight.summary_md == "Test summary"
        assert saved_insight.risks_md == "Test risks"
        assert saved_insight.actions_md == "Test actions"
        assert saved_insight.generated_by == "test"
        assert saved_insight.model_name == "test-model"
    
    @patch('src.eep.insights.get_db_session')
    def test_save_insights_update_existing(self, mock_get_db, in_memory_db):
        """Test updating existing insights in database."""
        db = in_memory_db()
        
        # Create existing insight
        channel_id = "C123456789"
        week_start = date(2024, 1, 15)
        
        existing_insight = Insight(
            channel_id=channel_id,
            week_start=week_start,
            summary_md="Old summary",
            risks_md="Old risks",
            actions_md="Old actions",
            generated_by="old"
        )
        db.add(existing_insight)
        db.commit()
        
        mock_get_db.return_value = db
        
        generator = InsightsGenerator()
        
        insight_data = InsightData(
            summary_md="New summary",
            risks_md="New risks",
            actions_md="New actions", 
            generated_by="new",
            model_name="new-model"
        )
        
        result = generator.save_insights(channel_id, week_start, insight_data)
        
        assert result is True
        
        # Verify insight was updated
        updated_insight = db.query(Insight).filter(
            Insight.channel_id == channel_id,
            Insight.week_start == week_start
        ).first()
        
        assert updated_insight.summary_md == "New summary"
        assert updated_insight.risks_md == "New risks"
        assert updated_insight.actions_md == "New actions"
        assert updated_insight.generated_by == "new"
        assert updated_insight.model_name == "new-model"
    
    @patch('src.eep.insights.get_db_session')
    def test_get_insights(self, mock_get_db, in_memory_db):
        """Test getting insights from database."""
        db = in_memory_db()
        
        # Create insight
        channel_id = "C123456789"
        week_start = date(2024, 1, 15)
        
        insight = Insight(
            channel_id=channel_id,
            week_start=week_start,
            summary_md="Test summary",
            risks_md="Test risks",
            actions_md="Test actions",
            generated_by="test",
            model_name="test-model"
        )
        db.add(insight)
        db.commit()
        
        mock_get_db.return_value = db
        
        generator = InsightsGenerator()
        
        retrieved_insights = generator.get_insights(channel_id, week_start)
        
        assert retrieved_insights is not None
        assert retrieved_insights["summary_md"] == "Test summary"
        assert retrieved_insights["risks_md"] == "Test risks"
        assert retrieved_insights["actions_md"] == "Test actions"
        assert retrieved_insights["generated_by"] == "test"
        assert retrieved_insights["model_name"] == "test-model"
        assert "created_at" in retrieved_insights
    
    @patch('src.eep.insights.get_db_session')
    def test_get_insights_not_found(self, mock_get_db, in_memory_db):
        """Test getting insights when none exist."""
        db = in_memory_db()
        mock_get_db.return_value = db
        
        generator = InsightsGenerator()
        
        retrieved_insights = generator.get_insights("C999999999", date(2024, 1, 15))
        
        assert retrieved_insights is None
    
    @patch('src.eep.insights.get_enabled_channels')
    def test_bulk_generate_insights(self, mock_get_channels):
        """Test bulk insights generation for multiple channels."""
        mock_get_channels.return_value = ["C123456789", "C987654321"]
        
        generator = InsightsGenerator()
        week_start = date(2024, 1, 15)
        
        with patch.object(generator, 'generate_and_save_insights') as mock_generate:
            # Mock successful generation for first channel, failure for second
            mock_generate.side_effect = [True, False]
            
            results = generator.bulk_generate_insights(week_start)
            
            assert results["C123456789"] is True
            assert results["C987654321"] is False
            assert mock_generate.call_count == 2


class TestInsightDataClass:
    """Test the InsightData dataclass."""
    
    def test_insight_data_creation(self):
        """Test creating InsightData instance."""
        data = InsightData(
            summary_md="Test summary",
            risks_md="Test risks",
            actions_md="Test actions",
            generated_by="test",
            model_name="test-model"
        )
        
        assert data.summary_md == "Test summary"
        assert data.risks_md == "Test risks"
        assert data.actions_md == "Test actions"
        assert data.generated_by == "test"
        assert data.model_name == "test-model"
    
    def test_insight_data_optional_model_name(self):
        """Test InsightData with optional model_name."""
        data = InsightData(
            summary_md="Test summary",
            risks_md="Test risks",
            actions_md="Test actions",
            generated_by="rule-based"
        )
        
        assert data.model_name is None


class TestInsightsEdgeCases:
    """Test edge cases and error handling."""
    
    def test_generate_insights_no_weekly_data(self):
        """Test insights generation when no weekly data exists."""
        generator = InsightsGenerator()
        
        with patch.object(generator, '_get_weekly_data', return_value=None):
            insights = generator.generate_insights("C123456789", date(2024, 1, 15))
            
            assert insights is None
    
    def test_keyword_separation_heuristic(self):
        """Test the keyword separation logic."""
        generator = InsightsGenerator()
        
        # Test context data with mixed keywords
        context_data = {
            "channel": "test",
            "stats": {"mean_sent": 0.1},  # Slightly positive
            "top_keywords": ["great", "problem", "awesome", "issue", "good", "terrible"]
        }
        
        weekly_data = {"top_keywords": context_data["top_keywords"]}
        
        result = generator._prepare_context_data("C123", date.today(), weekly_data)
        
        # Should separate positive and negative keywords
        assert len(result["top_positive_terms"]) > 0
        assert len(result["top_negative_terms"]) > 0
        
        # Check that obviously positive/negative words are classified correctly
        all_positive = " ".join(result["top_positive_terms"]).lower()
        all_negative = " ".join(result["top_negative_terms"]).lower()
        
        assert "great" in all_positive or "awesome" in all_positive or "good" in all_positive
        assert "problem" in all_negative or "issue" in all_negative or "terrible" in all_negative
    
    @patch('src.eep.insights.get_db_session')
    def test_save_insights_database_error(self, mock_get_db):
        """Test handling database errors when saving insights."""
        mock_db = Mock()
        mock_db.query.side_effect = Exception("Database error")
        mock_get_db.return_value = mock_db
        
        generator = InsightsGenerator()
        
        insight_data = InsightData(
            summary_md="Test",
            risks_md="Test", 
            actions_md="Test",
            generated_by="test"
        )
        
        result = generator.save_insights("C123456789", date.today(), insight_data)
        
        assert result is False
    
    def test_context_data_with_no_messages(self):
        """Test context data preparation with no sample messages."""
        generator = InsightsGenerator()
        
        with patch('src.eep.insights.get_db_session') as mock_get_db:
            mock_db = Mock()
            mock_db.query.return_value.filter.return_value.filter.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = []
            mock_db.query.return_value.filter.return_value.first.return_value = Mock(name="test-channel")
            mock_get_db.return_value = mock_db
            
            weekly_data = {
                "msg_count": 0,
                "mean_sent": 0.0,
                "neg_ratio": 0.0,
                "pos_ratio": 0.0,
                "after_hours_ratio": 0.0,
                "burnout_score": 0,
                "sent_trend": "→",
                "neg_trend": "→",
                "activity_trend": "→",
                "emoji_pos": 0,
                "emoji_neg": 0,
                "top_keywords": []
            }
            
            context_data = generator._prepare_context_data(
                "C123456789", date.today(), weekly_data
            )
            
            assert context_data["anonymized_examples"] == []
            assert context_data["top_positive_terms"] == []
            assert context_data["top_negative_terms"] == []
