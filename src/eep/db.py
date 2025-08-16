"""Database configuration and session management."""

import os
from typing import Generator
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.pool import StaticPool

from .models import Base

# Database configuration
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./eep_data.db")

# Create engine with appropriate settings for SQLite
if DATABASE_URL.startswith("sqlite"):
    engine = create_engine(
        DATABASE_URL,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        echo=os.getenv("SQL_DEBUG", "false").lower() == "true"
    )
else:
    engine = create_engine(
        DATABASE_URL,
        echo=os.getenv("SQL_DEBUG", "false").lower() == "true"
    )

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def create_tables() -> None:
    """Create all database tables."""
    Base.metadata.create_all(bind=engine)


def get_db() -> Generator[Session, None, None]:
    """Get database session for dependency injection."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_db_session() -> Session:
    """Get database session for direct use."""
    return SessionLocal()


def init_database() -> None:
    """Initialize database with tables and default settings."""
    create_tables()
    
    # Insert default settings
    from .models import Setting
    db = get_db_session()
    
    default_settings = [
        {
            "key": "team_timezone", 
            "value": "America/Los_Angeles",
            "description": "Team timezone for after-hours calculation"
        },
        {
            "key": "work_hours_start", 
            "value": "09:00",
            "description": "Work day start time (HH:MM)"
        },
        {
            "key": "work_hours_end", 
            "value": "18:00",
            "description": "Work day end time (HH:MM)"
        },
        {
            "key": "enable_hf_model", 
            "value": "true",
            "description": "Enable HuggingFace transformer model for sentiment"
        },
        {
            "key": "insights_provider", 
            "value": "ollama",
            "description": "Insights generation provider (ollama|none)"
        },
        {
            "key": "ollama_model", 
            "value": "qwen2.5:7b-instruct",
            "description": "Ollama model name for insights generation"
        },
        {
            "key": "dashboard_token", 
            "value": "",
            "description": "Authentication token for web dashboard access"
        },
        {
            "key": "anonymize_data", 
            "value": "true",
            "description": "Anonymize user data in reports and exports"
        },
        {
            "key": "enabled_channels", 
            "value": "[]",
            "description": "JSON array of enabled channel IDs"
        },
        {
            "key": "exclusion_keywords", 
            "value": '["confidential", "oncall-secrets", "private"]',
            "description": "JSON array of keywords to skip in messages"
        }
    ]
    
    try:
        for setting_data in default_settings:
            existing = db.query(Setting).filter(Setting.key == setting_data["key"]).first()
            if not existing:
                setting = Setting(**setting_data)
                db.add(setting)
        
        db.commit()
    except Exception as e:
        db.rollback()
        print(f"Warning: Could not initialize default settings: {e}")
    finally:
        db.close()


def get_setting(key: str, default: str = "") -> str:
    """Get a setting value by key."""
    from .models import Setting
    db = get_db_session()
    try:
        setting = db.query(Setting).filter(Setting.key == key).first()
        return setting.value if setting else default
    finally:
        db.close()


def set_setting(key: str, value: str, description: str = "") -> None:
    """Set a setting value by key."""
    from .models import Setting
    db = get_db_session()
    try:
        setting = db.query(Setting).filter(Setting.key == key).first()
        if setting:
            setting.value = value
            if description:
                setting.description = description
        else:
            setting = Setting(key=key, value=value, description=description)
            db.add(setting)
        db.commit()
    finally:
        db.close()
