"""SQLAlchemy database models for Employee Engagement Pulse."""

from datetime import datetime, date
from typing import Optional
from sqlalchemy import (
    Boolean, Column, DateTime, Date, Float, Integer, String, Text, 
    ForeignKey, UniqueConstraint, Index
)
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import relationship

Base = declarative_base()


class User(Base):
    """Slack users table."""
    __tablename__ = "users"
    
    user_id = Column(String(20), primary_key=True)
    real_name = Column(String(255))
    display_name = Column(String(255))
    team_id = Column(String(20))
    is_bot = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class Channel(Base):
    """Slack channels table."""
    __tablename__ = "channels"
    
    channel_id = Column(String(20), primary_key=True)
    name = Column(String(255))
    is_private = Column(Boolean, default=False)
    is_archived = Column(Boolean, default=False)
    is_enabled = Column(Boolean, default=True)  # For our tracking
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class Message(Base):
    """Slack messages table with sentiment analysis."""
    __tablename__ = "messages"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    channel_id = Column(String(20), ForeignKey("channels.channel_id"), nullable=False)
    ts = Column(String(20), nullable=False)  # Slack timestamp
    thread_ts = Column(String(20))  # Parent message timestamp if thread reply
    user_id = Column(String(20), ForeignKey("users.user_id"))
    text = Column(Text)
    permalink = Column(String(512))
    is_thread_root = Column(Boolean, default=False)
    is_bot = Column(Boolean, default=False)
    edited = Column(Boolean, default=False)
    date = Column(Date, nullable=False)
    hour = Column(Integer)  # 0-23
    
    # Sentiment analysis fields
    sent_score = Column(Float)  # Final ensemble score [-1, 1]
    sent_label = Column(String(10))  # 'pos', 'neu', 'neg'
    vader_score = Column(Float)  # VADER component
    hf_score = Column(Float)  # HuggingFace component
    emoji_pos_ct = Column(Integer, default=0)
    emoji_neg_ct = Column(Integer, default=0)
    emoji_score = Column(Float, default=0.0)
    keywords = Column(Text)  # JSON array of top keywords
    
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    channel = relationship("Channel", backref="messages")
    user = relationship("User", backref="messages")
    
    __table_args__ = (
        UniqueConstraint("channel_id", "ts", name="uq_message_channel_ts"),
        Index("ix_message_date", "date"),
        Index("ix_message_channel_date", "channel_id", "date"),
        Index("ix_message_thread", "thread_ts"),
    )


class Reaction(Base):
    """Slack reactions table."""
    __tablename__ = "reactions"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    message_ts = Column(String(20), nullable=False)
    channel_id = Column(String(20), ForeignKey("channels.channel_id"), nullable=False)
    name = Column(String(100), nullable=False)  # Emoji name without colons
    user_id = Column(String(20), ForeignKey("users.user_id"))
    date = Column(Date, nullable=False)
    sentiment_score = Column(Float, default=0.0)  # From emoji mapping
    
    created_at = Column(DateTime, default=datetime.utcnow)
    
    # Relationships
    channel = relationship("Channel", backref="reactions")
    user = relationship("User", backref="reactions")
    
    __table_args__ = (
        UniqueConstraint("message_ts", "channel_id", "name", "user_id", 
                        name="uq_reaction_msg_user_emoji"),
        Index("ix_reaction_date", "date"),
        Index("ix_reaction_channel_date", "channel_id", "date"),
    )


class DailyAgg(Base):
    """Daily aggregated metrics per channel."""
    __tablename__ = "daily_agg"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    date = Column(Date, nullable=False)
    channel_id = Column(String(20), ForeignKey("channels.channel_id"), nullable=False)
    
    # Message metrics
    msg_count = Column(Integer, default=0)
    mean_sent = Column(Float, default=0.0)
    neg_ratio = Column(Float, default=0.0)  # Share with score < -0.2
    pos_ratio = Column(Float, default=0.0)  # Share with score > 0.2
    after_hours_ratio = Column(Float, default=0.0)  # Outside 9-6 weekdays
    
    # Emoji metrics
    emoji_pos = Column(Integer, default=0)
    emoji_neg = Column(Integer, default=0)
    
    # Thread metrics
    thread_replies_count = Column(Integer, default=0)
    avg_thread_depth = Column(Float, default=0.0)
    
    # Top keywords (JSON)
    top_keywords = Column(Text)  # JSON array
    
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    channel = relationship("Channel", backref="daily_aggs")
    
    __table_args__ = (
        UniqueConstraint("date", "channel_id", name="uq_daily_agg_date_channel"),
        Index("ix_daily_agg_date", "date"),
        Index("ix_daily_agg_channel", "channel_id"),
    )


class WeeklyAgg(Base):
    """Weekly aggregated metrics per channel."""
    __tablename__ = "weekly_agg"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    week_start = Column(Date, nullable=False)  # Monday of the week
    channel_id = Column(String(20), ForeignKey("channels.channel_id"), nullable=False)
    
    # Aggregated metrics (same as daily)
    msg_count = Column(Integer, default=0)
    mean_sent = Column(Float, default=0.0)
    neg_ratio = Column(Float, default=0.0)
    pos_ratio = Column(Float, default=0.0)
    after_hours_ratio = Column(Float, default=0.0)
    emoji_pos = Column(Integer, default=0)
    emoji_neg = Column(Integer, default=0)
    thread_replies_count = Column(Integer, default=0)
    avg_thread_depth = Column(Float, default=0.0)
    
    # Trend indicators (vs 4-week average)
    sent_trend = Column(String(5))  # '↑', '→', '↓'
    neg_trend = Column(String(5))
    activity_trend = Column(String(5))
    
    # Burnout score components
    burnout_score = Column(Integer, default=0)  # 0-100
    burnout_level = Column(String(10))  # 'Normal', 'Watch', 'High'
    burnout_s1 = Column(Float, default=0.0)  # neg_ratio component
    burnout_s2 = Column(Float, default=0.0)  # after_hours component  
    burnout_s3 = Column(Float, default=0.0)  # sentiment drop flag
    burnout_s4 = Column(Float, default=0.0)  # emoji ratio component
    burnout_s5 = Column(Float, default=0.0)  # thread depth component
    
    # Top themes
    top_keywords = Column(Text)  # JSON array
    
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    channel = relationship("Channel", backref="weekly_aggs")
    
    __table_args__ = (
        UniqueConstraint("week_start", "channel_id", name="uq_weekly_agg_week_channel"),
        Index("ix_weekly_agg_week", "week_start"),
        Index("ix_weekly_agg_channel", "channel_id"),
    )


class Insight(Base):
    """Generated insights for weekly reports."""
    __tablename__ = "insights"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    week_start = Column(Date, nullable=False)
    channel_id = Column(String(20), ForeignKey("channels.channel_id"), nullable=False)
    
    summary_md = Column(Text)  # Pulse Summary section
    actions_md = Column(Text)  # Suggested Actions section
    risks_md = Column(Text)  # Risks & Burnout section
    
    generated_by = Column(String(50))  # 'ollama', 'rule-based'
    model_name = Column(String(100))  # e.g., 'qwen2.5:7b-instruct'
    
    created_at = Column(DateTime, default=datetime.utcnow)
    
    # Relationships
    channel = relationship("Channel", backref="insights")
    
    __table_args__ = (
        UniqueConstraint("week_start", "channel_id", name="uq_insight_week_channel"),
        Index("ix_insight_week", "week_start"),
        Index("ix_insight_channel", "channel_id"),
    )


class Setting(Base):
    """Application settings key-value store."""
    __tablename__ = "settings"
    
    key = Column(String(100), primary_key=True)
    value = Column(Text)
    description = Column(Text)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
