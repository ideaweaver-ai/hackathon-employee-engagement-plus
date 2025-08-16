"""Configuration management for Employee Engagement Pulse."""

import os
import json
from typing import List, Optional, Dict, Any
from dotenv import load_dotenv
import pytz

# Load environment variables
load_dotenv()


class Config:
    """Application configuration management."""
    
    # Slack configuration
    SLACK_APP_TOKEN: str = os.getenv("SLACK_APP_TOKEN", "")
    SLACK_BOT_TOKEN: str = os.getenv("SLACK_BOT_TOKEN", "")
    
    # Database
    DATABASE_URL: str = os.getenv("DATABASE_URL", "sqlite:///./eep_data.db")
    SQL_DEBUG: bool = os.getenv("SQL_DEBUG", "false").lower() == "true"
    
    # Sentiment analysis
    ENABLE_HF_MODEL: bool = os.getenv("ENABLE_HF_MODEL", "true").lower() == "true"
    HF_MODEL_NAME: str = os.getenv("HF_MODEL_NAME", "cardiffnlp/twitter-roberta-base-sentiment-latest")
    
    # Insights generation
    INSIGHTS_PROVIDER: str = os.getenv("INSIGHTS_PROVIDER", "ollama")  # ollama|none
    OLLAMA_HOST: str = os.getenv("OLLAMA_HOST", "http://localhost:11434")
    OLLAMA_MODEL: str = os.getenv("OLLAMA_MODEL", "qwen2.5:7b-instruct")
    
    # Team settings
    TEAM_TZ: str = os.getenv("TEAM_TZ", "America/Los_Angeles")
    WORK_HOURS_START: str = os.getenv("WORK_HOURS_START", "09:00")
    WORK_HOURS_END: str = os.getenv("WORK_HOURS_END", "18:00")
    
    # Web dashboard
    DASHBOARD_TOKEN: str = os.getenv("DASHBOARD_TOKEN", "")
    WEB_HOST: str = os.getenv("WEB_HOST", "127.0.0.1")
    WEB_PORT: int = int(os.getenv("WEB_PORT", "7860"))
    
    # Privacy settings
    ANONYMIZE_DATA: bool = os.getenv("ANONYMIZE_DATA", "true").lower() == "true"
    
    # File paths
    DATA_DIR: str = os.getenv("DATA_DIR", "./data")
    EXPORTS_DIR: str = os.getenv("EXPORTS_DIR", "./exports")
    
    @classmethod
    def validate(cls) -> List[str]:
        """Validate required configuration and return list of errors."""
        errors = []
        
        if not cls.SLACK_APP_TOKEN:
            errors.append("SLACK_APP_TOKEN is required")
        elif not cls.SLACK_APP_TOKEN.startswith("xapp-YOUR-TOKEN-HERE"):
            errors.append("SLACK_APP_TOKEN should start with 'xapp-YOUR-TOKEN-HERE'")
            
        if not cls.SLACK_BOT_TOKEN:
            errors.append("SLACK_BOT_TOKEN is required")
        elif not cls.SLACK_BOT_TOKEN.startswith("xoxb-YOUR-TOKEN-HERE"):
            errors.append("SLACK_BOT_TOKEN should start with 'xoxb-YOUR-TOKEN-HERE'")
            
        # Validate timezone
        try:
            pytz.timezone(cls.TEAM_TZ)
        except pytz.exceptions.UnknownTimeZoneError:
            errors.append(f"Invalid timezone: {cls.TEAM_TZ}")
            
        # Validate work hours format
        for time_str, name in [(cls.WORK_HOURS_START, "WORK_HOURS_START"), 
                              (cls.WORK_HOURS_END, "WORK_HOURS_END")]:
            try:
                hours, minutes = time_str.split(":")
                if not (0 <= int(hours) <= 23 and 0 <= int(minutes) <= 59):
                    raise ValueError
            except (ValueError, AttributeError):
                errors.append(f"Invalid time format for {name}: {time_str} (should be HH:MM)")
        
        return errors
    
    @classmethod
    def get_timezone(cls) -> pytz.BaseTzInfo:
        """Get the configured timezone object."""
        return pytz.timezone(cls.TEAM_TZ)
    
    @classmethod
    def get_work_hours(cls) -> tuple[int, int, int, int]:
        """Get work hours as (start_hour, start_minute, end_hour, end_minute)."""
        start_h, start_m = map(int, cls.WORK_HOURS_START.split(":"))
        end_h, end_m = map(int, cls.WORK_HOURS_END.split(":"))
        return start_h, start_m, end_h, end_m


def get_enabled_channels() -> List[str]:
    """Get list of enabled channel IDs from database settings."""
    try:
        from .db import get_setting
        channels_json = get_setting("enabled_channels", "[]")
        return json.loads(channels_json)
    except (json.JSONDecodeError, ImportError):
        return []


def set_enabled_channels(channel_ids: List[str]) -> None:
    """Set list of enabled channel IDs in database settings."""
    try:
        from .db import set_setting
        set_setting("enabled_channels", json.dumps(channel_ids), 
                   "JSON array of enabled channel IDs")
    except ImportError:
        pass


def get_exclusion_keywords() -> List[str]:
    """Get list of exclusion keywords from database settings."""
    try:
        from .db import get_setting
        keywords_json = get_setting("exclusion_keywords", 
                                   '["confidential", "oncall-secrets", "private"]')
        return json.loads(keywords_json)
    except (json.JSONDecodeError, ImportError):
        return ["confidential", "oncall-secrets", "private"]


def should_skip_message(text: str) -> bool:
    """Check if a message should be skipped based on exclusion keywords."""
    if not text:
        return False
        
    text_lower = text.lower()
    exclusion_keywords = get_exclusion_keywords()
    
    return any(keyword.lower() in text_lower for keyword in exclusion_keywords)


def get_runtime_setting(key: str, default: Any = None) -> Any:
    """Get a setting value, preferring database over environment."""
    try:
        from .db import get_setting
        db_value = get_setting(key)
        if db_value:
            # Try to parse as JSON for complex types
            try:
                return json.loads(db_value)
            except json.JSONDecodeError:
                # Return as string if not valid JSON
                return db_value
        
        # Fall back to environment or default
        env_key = key.upper()
        return os.getenv(env_key, default)
    except ImportError:
        # Database not available, use environment
        env_key = key.upper()
        return os.getenv(env_key, default)


def update_runtime_setting(key: str, value: Any, description: str = "") -> None:
    """Update a runtime setting in the database."""
    try:
        from .db import set_setting
        if isinstance(value, (dict, list)):
            value_str = json.dumps(value)
        else:
            value_str = str(value)
        set_setting(key, value_str, description)
    except ImportError:
        pass


# Default emoji sentiment mapping
DEFAULT_EMOJI_SENTIMENT = {
    # Very positive
    "heart": 0.8, "heart_eyes": 0.8, "star-struck": 0.8, "partying_face": 0.8,
    "tada": 0.7, "clap": 0.7, "100": 0.7, "fire": 0.7, "rocket": 0.7,
    "thumbsup": 0.6, "+1": 0.6, "smile": 0.6, "grin": 0.6, "joy": 0.6,
    "raised_hands": 0.6, "pray": 0.6, "muscle": 0.6, "star": 0.6,
    
    # Positive
    "slightly_smiling_face": 0.4, "relaxed": 0.4, "ok_hand": 0.4,
    "point_up": 0.3, "eyes": 0.2, "thinking_face": 0.1,
    
    # Neutral
    "shrug": 0.0, "neutral_face": 0.0, "expressionless": 0.0,
    
    # Negative  
    "confused": -0.3, "disappointed": -0.4, "sweat": -0.4,
    "facepalm": -0.5, "man-facepalming": -0.5, "woman-facepalming": -0.5,
    "thumbsdown": -0.6, "-1": -0.6, "worried": -0.6, "fearful": -0.6,
    
    # Very negative
    "angry": -0.8, "rage": -0.8, "face_with_symbols_on_mouth": -0.8,
    "tired_face": -0.7, "weary": -0.7, "sob": -0.7, "cry": -0.7,
    "skull": -0.9, "skull_and_crossbones": -0.9, "x": -0.5,
    
    # Work-specific
    "coffee": 0.2, "computer": 0.1, "calendar": 0.0, "memo": 0.0,
    "warning": -0.3, "rotating_light": -0.4, "sos": -0.6, "red_circle": -0.4,
    "green_circle": 0.4, "white_check_mark": 0.5, "heavy_check_mark": 0.5,
    
    # Time/urgency related
    "hourglass": -0.2, "alarm_clock": -0.3, "stopwatch": -0.2,
    "clock12": 0.0, "calendar": 0.0, "date": 0.0,
}
