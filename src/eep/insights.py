"""Insights generation module with Ollama LLM and rule-based fallback."""

import json
from datetime import date, timedelta
from typing import Dict, Any, Optional, List, Tuple
from dataclasses import dataclass

# Optional Ollama import
try:
    import ollama
    OLLAMA_AVAILABLE = True
except ImportError:
    OLLAMA_AVAILABLE = False

from .config import Config, get_runtime_setting
from .db import get_db_session
from .models import Insight, WeeklyAgg, Message, Channel
from .utils import get_date_range_for_week, anonymize_text, truncate_text


@dataclass
class InsightData:
    """Container for insight generation data."""
    summary_md: str
    actions_md: str
    risks_md: str
    generated_by: str
    model_name: Optional[str] = None


class InsightsGenerator:
    """Generate actionable insights from weekly aggregated data."""
    
    def __init__(self):
        """Initialize insights generator."""
        self.ollama_host = Config.OLLAMA_HOST
        self.ollama_model = get_runtime_setting("ollama_model", Config.OLLAMA_MODEL)
        self.insights_provider = get_runtime_setting("insights_provider", Config.INSIGHTS_PROVIDER)
    
    def generate_insights(self, channel_id: str, week_start: date) -> Optional[InsightData]:
        """Generate insights for a specific channel and week."""
        # Get weekly aggregation data
        weekly_data = self._get_weekly_data(channel_id, week_start)
        if not weekly_data:
            return None
        
        # Prepare context data
        context_data = self._prepare_context_data(channel_id, week_start, weekly_data)
        
        # Generate insights based on provider
        if self.insights_provider == "ollama" and OLLAMA_AVAILABLE:
            return self._generate_llm_insights(context_data)
        else:
            return self._generate_rule_based_insights(context_data)
    
    def _get_weekly_data(self, channel_id: str, week_start: date) -> Optional[Dict[str, Any]]:
        """Get weekly aggregation data from database."""
        db = get_db_session()
        
        try:
            agg = db.query(WeeklyAgg).filter(
                WeeklyAgg.channel_id == channel_id,
                WeeklyAgg.week_start == week_start
            ).first()
            
            if not agg:
                return None
            
            return {
                "msg_count": agg.msg_count,
                "mean_sent": agg.mean_sent,
                "neg_ratio": agg.neg_ratio,
                "pos_ratio": agg.pos_ratio,
                "after_hours_ratio": agg.after_hours_ratio,
                "burnout_score": agg.burnout_score,
                "burnout_level": agg.burnout_level,
                "sent_trend": agg.sent_trend,
                "neg_trend": agg.neg_trend,
                "activity_trend": agg.activity_trend,
                "emoji_pos": agg.emoji_pos,
                "emoji_neg": agg.emoji_neg,
                "top_keywords": json.loads(agg.top_keywords) if agg.top_keywords else [],
                "burnout_components": {
                    "s1": agg.burnout_s1,
                    "s2": agg.burnout_s2,
                    "s3": agg.burnout_s3,
                    "s4": agg.burnout_s4,
                    "s5": agg.burnout_s5
                }
            }
        
        finally:
            db.close()
    
    def _prepare_context_data(self, channel_id: str, week_start: date, 
                            weekly_data: Dict[str, Any]) -> Dict[str, Any]:
        """Prepare context data for insight generation."""
        db = get_db_session()
        
        try:
            # Get channel name
            channel = db.query(Channel).filter(Channel.channel_id == channel_id).first()
            channel_name = channel.name if channel else "unknown"
            
            # Get week date range
            week_end = week_start + timedelta(days=6)
            
            # Get sample messages for context
            sample_messages = db.query(Message).filter(
                Message.channel_id == channel_id,
                Message.date >= week_start,
                Message.date <= week_end,
                Message.sent_score.isnot(None)
            ).order_by(Message.sent_score).limit(10).all()
            
            # Prepare anonymized examples
            anonymized_examples = []
            for msg in sample_messages:
                if msg.text and abs(msg.sent_score) > 0.3:
                    anonymized_examples.append({
                        "sent": round(msg.sent_score, 2),
                        "text": anonymize_text(truncate_text(msg.text, 80))
                    })
            
            # Separate positive and negative keywords
            all_keywords = weekly_data.get("top_keywords", [])
            
            # Simple heuristic to separate positive/negative keywords
            # In a real implementation, you might use sentiment analysis on keywords
            positive_keywords = []
            negative_keywords = []
            
            # Common positive/negative word patterns
            positive_patterns = ["good", "great", "awesome", "excellent", "success", "win", "happy", 
                               "love", "like", "best", "perfect", "amazing", "fantastic", "wonderful"]
            negative_patterns = ["bad", "terrible", "awful", "problem", "issue", "error", "fail", 
                               "hate", "worst", "difficult", "hard", "struggle", "frustrated", "annoying"]
            
            for keyword in all_keywords:
                keyword_lower = keyword.lower()
                if any(pos in keyword_lower for pos in positive_patterns):
                    positive_keywords.append(keyword)
                elif any(neg in keyword_lower for neg in negative_patterns):
                    negative_keywords.append(keyword)
                else:
                    # Default assignment based on overall sentiment
                    if weekly_data.get("mean_sent", 0) > 0:
                        positive_keywords.append(keyword)
                    else:
                        negative_keywords.append(keyword)
            
            return {
                "week": week_start.isoformat(),
                "channel": channel_name,
                "stats": {
                    "msg_count": weekly_data["msg_count"],
                    "mean_sent": round(weekly_data["mean_sent"], 3),
                    "neg_ratio": round(weekly_data["neg_ratio"], 3),
                    "pos_ratio": round(weekly_data["pos_ratio"], 3),
                    "after_hours_ratio": round(weekly_data["after_hours_ratio"], 3),
                    "burnout_score": weekly_data["burnout_score"],
                    "trend": {
                        "mean_sent": weekly_data["sent_trend"],
                        "neg_ratio": weekly_data["neg_trend"],
                        "activity": weekly_data["activity_trend"]
                    }
                },
                "top_positive_terms": positive_keywords[:5],
                "top_negative_terms": negative_keywords[:5],
                "anonymized_examples": anonymized_examples[:5]
            }
        
        finally:
            db.close()
    
    def _generate_llm_insights(self, context_data: Dict[str, Any]) -> InsightData:
        """Generate insights using Ollama LLM."""
        system_prompt = """You are an HR analytics assistant. Produce concise, actionable weekly insights for a team based only on aggregated metrics and anonymized examples. Avoid naming individuals. Focus on trends, risks (burnout), and 3-5 practical actions a manager can take next week. Keep it under 180 words total. Use neutral, professional language.

Respond with valid JSON in this exact format:
{
  "summary": "2-3 sentence pulse summary",
  "risks": "Bullet list of risks and burnout indicators", 
  "actions": "3-5 bullet points of specific manager actions"
}"""
        
        user_content = json.dumps(context_data, indent=2)
        
        try:
            # Make request to Ollama
            response = ollama.chat(
                model=self.ollama_model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_content}
                ],
                options={
                    "temperature": 0.3,
                    "top_p": 0.9,
                    "num_predict": 500
                }
            )
            
            # Parse response
            response_text = response["message"]["content"].strip()
            
            # Try to extract JSON from response
            try:
                # Look for JSON content
                json_start = response_text.find('{')
                json_end = response_text.rfind('}') + 1
                
                if json_start >= 0 and json_end > json_start:
                    json_text = response_text[json_start:json_end]
                    parsed = json.loads(json_text)
                    
                    return InsightData(
                        summary_md=parsed.get("summary", ""),
                        risks_md=parsed.get("risks", ""),
                        actions_md=parsed.get("actions", ""),
                        generated_by="ollama",
                        model_name=self.ollama_model
                    )
                else:
                    # Fallback: treat entire response as summary
                    return InsightData(
                        summary_md=response_text,
                        risks_md="",
                        actions_md="",
                        generated_by="ollama",
                        model_name=self.ollama_model
                    )
                    
            except json.JSONDecodeError:
                # Fallback to rule-based if JSON parsing fails
                print("Failed to parse LLM JSON response, falling back to rule-based")
                return self._generate_rule_based_insights(context_data)
            
        except Exception as e:
            print(f"Error generating LLM insights: {e}")
            # Fallback to rule-based
            return self._generate_rule_based_insights(context_data)
    
    def _generate_rule_based_insights(self, context_data: Dict[str, Any]) -> InsightData:
        """Generate insights using rule-based templates."""
        stats = context_data["stats"]
        channel = context_data["channel"]
        
        # Generate summary
        summary_parts = []
        
        activity_desc = "low" if stats["msg_count"] < 20 else "moderate" if stats["msg_count"] < 100 else "high"
        summary_parts.append(f"The #{channel} channel had {activity_desc} activity with {stats['msg_count']} messages this week.")
        
        if stats["mean_sent"] > 0.1:
            sentiment_desc = "positive"
        elif stats["mean_sent"] < -0.1:
            sentiment_desc = "negative"
        else:
            sentiment_desc = "neutral"
        
        trend_desc = ""
        if stats["trend"]["mean_sent"] == "↑":
            trend_desc = " (improving)"
        elif stats["trend"]["mean_sent"] == "↓":
            trend_desc = " (declining)"
        
        summary_parts.append(f"Overall sentiment was {sentiment_desc}{trend_desc}.")
        
        if stats["burnout_score"] >= 70:
            summary_parts.append("High burnout risk detected.")
        elif stats["burnout_score"] >= 50:
            summary_parts.append("Moderate burnout risk observed.")
        
        summary_md = " ".join(summary_parts)
        
        # Generate risks
        risks = []
        
        if stats["burnout_score"] >= 70:
            risks.append("• **High burnout risk** - Multiple stress indicators present")
        elif stats["burnout_score"] >= 50:
            risks.append("• **Moderate burnout risk** - Monitor team closely")
        
        if stats["neg_ratio"] > 0.3:
            risks.append(f"• **High negative sentiment** - {stats['neg_ratio']:.1%} of messages were negative")
        
        if stats["after_hours_ratio"] > 0.2:
            risks.append(f"• **After-hours activity** - {stats['after_hours_ratio']:.1%} of messages sent outside work hours")
        
        if stats["trend"]["mean_sent"] == "↓":
            risks.append("• **Declining sentiment trend** - Team mood worsening over time")
        
        if not risks:
            risks.append("• No significant risks detected this week")
        
        risks_md = "\n".join(risks)
        
        # Generate actions
        actions = []
        
        if stats["burnout_score"] >= 70:
            actions.append("• Schedule 1:1s with team members to check on workload and stress levels")
            actions.append("• Review current project priorities and consider reducing scope")
            actions.append("• Encourage team to take breaks and use vacation time")
        elif stats["burnout_score"] >= 50:
            actions.append("• Monitor team workload and after-hours communication")
            actions.append("• Consider team retrospective to identify stress points")
        
        if stats["neg_ratio"] > 0.3:
            actions.append("• Address negative sentiment sources in next team meeting")
            actions.append("• Investigate if there are blockers or process issues")
        
        if stats["after_hours_ratio"] > 0.2:
            actions.append("• Discuss communication boundaries and expectations")
            actions.append("• Review if urgent issues require better handoff processes")
        
        if stats["pos_ratio"] > 0.4:
            actions.append("• Acknowledge and celebrate the positive energy in the team")
            actions.append("• Share positive feedback with team members")
        
        if len(actions) < 3:
            actions.append("• Continue regular team check-ins and feedback sessions")
            actions.append("• Monitor trends and follow up next week")
        
        # Limit to 5 actions
        actions = actions[:5]
        actions_md = "\n".join(actions)
        
        return InsightData(
            summary_md=summary_md,
            risks_md=risks_md,
            actions_md=actions_md,
            generated_by="rule-based"
        )
    
    def save_insights(self, channel_id: str, week_start: date, 
                     insight_data: InsightData) -> bool:
        """Save insights to database."""
        db = get_db_session()
        
        try:
            # Check if insights already exist
            existing = db.query(Insight).filter(
                Insight.channel_id == channel_id,
                Insight.week_start == week_start
            ).first()
            
            if existing:
                # Update existing insights
                existing.summary_md = insight_data.summary_md
                existing.risks_md = insight_data.risks_md
                existing.actions_md = insight_data.actions_md
                existing.generated_by = insight_data.generated_by
                existing.model_name = insight_data.model_name
            else:
                # Create new insights
                new_insight = Insight(
                    week_start=week_start,
                    channel_id=channel_id,
                    summary_md=insight_data.summary_md,
                    risks_md=insight_data.risks_md,
                    actions_md=insight_data.actions_md,
                    generated_by=insight_data.generated_by,
                    model_name=insight_data.model_name
                )
                db.add(new_insight)
            
            db.commit()
            return True
            
        except Exception as e:
            db.rollback()
            print(f"Error saving insights: {e}")
            return False
        finally:
            db.close()
    
    def get_insights(self, channel_id: str, week_start: date) -> Optional[Dict[str, Any]]:
        """Get insights from database."""
        db = get_db_session()
        
        try:
            insight = db.query(Insight).filter(
                Insight.channel_id == channel_id,
                Insight.week_start == week_start
            ).first()
            
            if not insight:
                return None
            
            return {
                "week_start": insight.week_start.isoformat(),
                "channel_id": insight.channel_id,
                "summary_md": insight.summary_md,
                "risks_md": insight.risks_md,
                "actions_md": insight.actions_md,
                "generated_by": insight.generated_by,
                "model_name": insight.model_name,
                "created_at": insight.created_at.isoformat()
            }
            
        finally:
            db.close()
    
    def generate_and_save_insights(self, channel_id: str, week_start: date) -> bool:
        """Generate and save insights for a specific channel and week."""
        insight_data = self.generate_insights(channel_id, week_start)
        
        if insight_data:
            return self.save_insights(channel_id, week_start, insight_data)
        
        return False
    
    def bulk_generate_insights(self, week_start: date, 
                             channel_ids: List[str] = None) -> Dict[str, bool]:
        """Generate insights for multiple channels for a specific week."""
        if channel_ids is None:
            # Get all enabled channels with weekly data
            from .config import get_enabled_channels
            channel_ids = get_enabled_channels()
        
        results = {}
        
        for channel_id in channel_ids:
            try:
                success = self.generate_and_save_insights(channel_id, week_start)
                results[channel_id] = success
                
                if success:
                    print(f"Generated insights for {channel_id} - {week_start}")
                else:
                    print(f"Failed to generate insights for {channel_id} - {week_start}")
                    
            except Exception as e:
                print(f"Error generating insights for {channel_id}: {e}")
                results[channel_id] = False
        
        return results


# Global insights generator instance
_generator: Optional[InsightsGenerator] = None


def get_insights_generator() -> InsightsGenerator:
    """Get global insights generator instance (singleton)."""
    global _generator
    if _generator is None:
        _generator = InsightsGenerator()
    return _generator
