"""Utility functions for Employee Engagement Pulse."""

import re
from datetime import datetime, date, timezone, timedelta, time as dt_time
from typing import List, Dict, Any, Optional, Tuple
import pytz
from .config import Config


def slack_ts_to_datetime(ts: str) -> datetime:
    """Convert Slack timestamp to datetime object."""
    return datetime.fromtimestamp(float(ts), tz=timezone.utc)


def datetime_to_slack_ts(dt: datetime) -> str:
    """Convert datetime to Slack timestamp string."""
    return str(dt.timestamp())


def get_week_start(date_obj: date) -> date:
    """Get the Monday of the week containing the given date."""
    days_since_monday = date_obj.weekday()
    monday = date_obj - timedelta(days=days_since_monday)
    return monday


def get_date_range_for_week(week_start: date) -> Tuple[date, date]:
    """Get the date range (Monday to Sunday) for a given week start."""
    week_end = week_start + timedelta(days=6)
    return week_start, week_end


def is_after_hours(dt: datetime, team_tz: str = None, 
                  work_start: str = None, work_end: str = None) -> bool:
    """Check if a datetime is outside work hours."""
    if team_tz is None:
        team_tz = Config.TEAM_TZ
    if work_start is None:
        work_start = Config.WORK_HOURS_START
    if work_end is None:
        work_end = Config.WORK_HOURS_END
    
    try:
        # Convert to team timezone
        tz = pytz.timezone(team_tz)
        local_dt = dt.astimezone(tz)
        
        # Parse work hours
        start_hour, start_min = map(int, work_start.split(':'))
        end_hour, end_min = map(int, work_end.split(':'))
        
        work_start_time = dt_time(start_hour, start_min)
        work_end_time = dt_time(end_hour, end_min)
        
        # Check if it's a weekend
        if local_dt.weekday() >= 5:  # Saturday = 5, Sunday = 6
            return True
        
        # Check if outside work hours
        current_time = local_dt.time()
        return current_time < work_start_time or current_time > work_end_time
        
    except Exception as e:
        print(f"Error checking after hours: {e}")
        return False


def anonymize_text(text: str, user_id: str = None) -> str:
    """Anonymize text by removing/masking PII."""
    if not text:
        return text
    
    # Replace user mentions with generic placeholders
    text = re.sub(r'<@[UW][A-Z0-9]+>', '@user', text)
    
    # Replace channel mentions
    text = re.sub(r'<#[C][A-Z0-9]+\|([^>]+)>', r'#\1', text)
    
    # Replace URLs with placeholder
    text = re.sub(r'http[s]?://[^\s<>"{}|\\^`[\]]+', '[URL]', text)
    
    # Replace email addresses
    text = re.sub(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b', '[EMAIL]', text)
    
    # Replace phone numbers (simple pattern)
    text = re.sub(r'\b\d{3}[-.]?\d{3}[-.]?\d{4}\b', '[PHONE]', text)
    
    return text


def anonymize_user_name(user_id: str, real_name: str = None) -> str:
    """Generate anonymized user name."""
    if not user_id:
        return "Anonymous"
    
    # Use last 4 characters of user_id for consistency
    suffix = user_id[-4:] if len(user_id) >= 4 else user_id
    return f"User_{suffix}"


def truncate_text(text: str, max_length: int = 100) -> str:
    """Truncate text to max length with ellipsis."""
    if not text or len(text) <= max_length:
        return text
    
    return text[:max_length-3] + "..."


def calculate_trend_arrow(current_value: float, previous_values: List[float], 
                         threshold: float = 0.05) -> str:
    """Calculate trend arrow based on current vs historical values."""
    if not previous_values:
        return "→"
    
    avg_previous = sum(previous_values) / len(previous_values)
    
    if current_value > avg_previous * (1 + threshold):
        return "↑"
    elif current_value < avg_previous * (1 - threshold):
        return "↓"
    else:
        return "→"


def scale_up(value: float, min_val: float = 0.0, max_val: float = 1.0) -> float:
    """Scale a value from [min_val, max_val] to [0, 1]."""
    if max_val <= min_val:
        return 0.0
    
    scaled = (value - min_val) / (max_val - min_val)
    return max(0.0, min(1.0, scaled))


def format_percentage(value: float, decimals: int = 1) -> str:
    """Format a ratio as a percentage string."""
    return f"{value * 100:.{decimals}f}%"


def format_sentiment_score(score: float) -> str:
    """Format sentiment score with appropriate sign and color indication."""
    if score > 0.2:
        return f"+{score:.2f}"
    elif score < -0.2:
        return f"{score:.2f}"
    else:
        return f"{score:.2f}"


def get_burnout_level(score: int) -> str:
    """Get burnout level based on score."""
    if score >= 70:
        return "High"
    elif score >= 50:
        return "Watch"
    else:
        return "Normal"


def get_burnout_color(level: str) -> str:
    """Get color class for burnout level."""
    color_map = {
        "High": "danger",
        "Watch": "warning", 
        "Normal": "success"
    }
    return color_map.get(level, "secondary")


def parse_date_string(date_str: str) -> Optional[date]:
    """Parse date string in various formats to date object."""
    formats = [
        "%Y-%m-%d",
        "%m/%d/%Y",
        "%m-%d-%Y",
        "%Y/%m/%d"
    ]
    
    for fmt in formats:
        try:
            return datetime.strptime(date_str, fmt).date()
        except ValueError:
            continue
    
    return None


def get_current_week() -> date:
    """Get the start of the current week (Monday)."""
    today = date.today()
    return get_week_start(today)


def get_previous_weeks(num_weeks: int, from_date: date = None) -> List[date]:
    """Get list of previous week start dates."""
    if from_date is None:
        from_date = get_current_week()
    
    weeks = []
    for i in range(num_weeks):
        week_start = from_date - timedelta(weeks=i+1)
        weeks.append(week_start)
    
    return weeks


def extract_keywords_simple(texts: List[str], top_k: int = 5) -> List[str]:
    """Simple keyword extraction without sklearn dependency."""
    if not texts:
        return []
    
    # Combine all texts
    combined = " ".join(texts).lower()
    
    # Simple word extraction
    words = re.findall(r'\b[a-zA-Z]{3,}\b', combined)
    
    # Filter out common stop words
    stop_words = {
        'the', 'and', 'for', 'are', 'but', 'not', 'you', 'all', 'can', 'had', 
        'her', 'was', 'one', 'our', 'out', 'day', 'get', 'has', 'him', 'his',
        'how', 'man', 'new', 'now', 'old', 'see', 'two', 'way', 'who', 'boy',
        'did', 'its', 'let', 'put', 'say', 'she', 'too', 'use', 'that', 'with',
        'have', 'this', 'will', 'your', 'from', 'they', 'know', 'want', 'been',
        'good', 'much', 'some', 'time', 'very', 'when', 'come', 'here', 'just',
        'like', 'long', 'make', 'many', 'over', 'such', 'take', 'than', 'them',
        'well', 'were', 'what', 'need', 'think', 'also', 'back', 'because',
        'before', 'being', 'between', 'both', 'could', 'does', 'each', 'even',
        'first', 'going', 'into', 'last', 'look', 'made', 'more', 'most',
        'only', 'other', 'should', 'since', 'still', 'their', 'there', 'these',
        'through', 'where', 'while', 'work', 'would', 'years', 'after', 'again',
        'around', 'came', 'every', 'great', 'might', 'never', 'people', 'right',
        'said', 'same', 'something', 'things', 'those', 'today', 'under', 'until',
        'without'
    }
    
    # Count words
    word_counts = {}
    for word in words:
        if word not in stop_words and len(word) > 3:
            word_counts[word] = word_counts.get(word, 0) + 1
    
    # Sort by frequency and return top k
    sorted_words = sorted(word_counts.items(), key=lambda x: x[1], reverse=True)
    return [word for word, count in sorted_words[:top_k]]


def create_weekly_summary_data(messages: List[Dict], reactions: List[Dict]) -> Dict[str, Any]:
    """Create summary data structure for weekly insights."""
    if not messages:
        return {
            "msg_count": 0,
            "mean_sent": 0.0,
            "neg_ratio": 0.0,
            "pos_ratio": 0.0,
            "after_hours_ratio": 0.0,
            "burnout_score": 0,
            "top_positive_terms": [],
            "top_negative_terms": [],
            "anonymized_examples": []
        }
    
    # Calculate basic metrics
    total_messages = len(messages)
    sentiment_scores = [msg.get("sent_score", 0.0) for msg in messages if msg.get("sent_score") is not None]
    
    mean_sent = sum(sentiment_scores) / len(sentiment_scores) if sentiment_scores else 0.0
    
    neg_count = sum(1 for score in sentiment_scores if score < -0.2)
    pos_count = sum(1 for score in sentiment_scores if score > 0.2)
    
    neg_ratio = neg_count / total_messages if total_messages > 0 else 0.0
    pos_ratio = pos_count / total_messages if total_messages > 0 else 0.0
    
    # Calculate after hours ratio
    after_hours_count = sum(1 for msg in messages if is_after_hours(
        datetime.fromisoformat(msg.get("created_at", "").replace("Z", "+00:00"))
    ))
    after_hours_ratio = after_hours_count / total_messages if total_messages > 0 else 0.0
    
    # Simple burnout score calculation
    burnout_s1 = scale_up(neg_ratio, 0, 0.5)  # neg_ratio component
    burnout_s2 = scale_up(after_hours_ratio, 0, 0.3)  # after_hours component
    burnout_score = int(100 * (0.6 * burnout_s1 + 0.4 * burnout_s2))
    
    # Extract keywords from positive and negative messages
    pos_texts = [msg.get("text", "") for msg in messages if msg.get("sent_score", 0) > 0.2]
    neg_texts = [msg.get("text", "") for msg in messages if msg.get("sent_score", 0) < -0.2]
    
    top_positive_terms = extract_keywords_simple(pos_texts, 5)
    top_negative_terms = extract_keywords_simple(neg_texts, 5)
    
    # Create anonymized examples
    examples = []
    for msg in messages:
        if len(examples) >= 5:
            break
        
        sent_score = msg.get("sent_score")
        text = msg.get("text", "")
        
        if sent_score is not None and text and abs(sent_score) > 0.3:
            examples.append({
                "sent": round(sent_score, 2),
                "text": anonymize_text(truncate_text(text, 80))
            })
    
    return {
        "msg_count": total_messages,
        "mean_sent": round(mean_sent, 3),
        "neg_ratio": round(neg_ratio, 3),
        "pos_ratio": round(pos_ratio, 3),
        "after_hours_ratio": round(after_hours_ratio, 3),
        "burnout_score": burnout_score,
        "top_positive_terms": top_positive_terms,
        "top_negative_terms": top_negative_terms,
        "anonymized_examples": examples
    }
