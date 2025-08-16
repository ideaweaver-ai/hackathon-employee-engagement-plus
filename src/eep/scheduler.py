"""APScheduler-based task scheduler for automated daily and weekly jobs."""

import logging
from datetime import date, datetime, timedelta
from typing import Optional, List

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from apscheduler.executors.pool import ThreadPoolExecutor

from .config import get_enabled_channels, get_runtime_setting
from .aggregate import get_aggregation_engine
from .insights import get_insights_generator
from .export import export_weekly_report
from .utils import get_current_week, get_previous_weeks


# Configure logging for scheduler
logging.basicConfig(level=logging.INFO)
scheduler_logger = logging.getLogger("eep.scheduler")


class TaskScheduler:
    """Automated task scheduler for Employee Engagement Pulse."""
    
    def __init__(self):
        """Initialize the scheduler with background execution."""
        # Configure executor
        executors = {
            'default': ThreadPoolExecutor(max_workers=4)
        }
        
        # Job defaults
        job_defaults = {
            'coalesce': True,  # Combine multiple missed executions
            'max_instances': 1,  # Only one instance of each job at a time
            'misfire_grace_time': 300  # 5 minutes grace period
        }
        
        self.scheduler = BackgroundScheduler(
            executors=executors,
            job_defaults=job_defaults,
            timezone='UTC'
        )
        
        self.is_running = False
        
        # Setup default jobs
        self._setup_default_jobs()
    
    def _setup_default_jobs(self) -> None:
        """Set up default scheduled jobs."""
        # Daily aggregation job - runs at 1:00 AM UTC
        self.scheduler.add_job(
            func=self._daily_aggregation_job,
            trigger=CronTrigger(hour=1, minute=0),
            id='daily_aggregation',
            name='Daily Metrics Aggregation',
            replace_existing=True
        )
        
        # Weekly aggregation and insights - runs Monday at 8:00 AM UTC
        self.scheduler.add_job(
            func=self._weekly_aggregation_job,
            trigger=CronTrigger(day_of_week='mon', hour=8, minute=0),
            id='weekly_aggregation',
            name='Weekly Metrics & Insights',
            replace_existing=True
        )
        
        # Weekly PDF export - runs Monday at 9:00 AM UTC
        self.scheduler.add_job(
            func=self._weekly_export_job,
            trigger=CronTrigger(day_of_week='mon', hour=9, minute=0),
            id='weekly_export',
            name='Weekly PDF Export',
            replace_existing=True
        )
        
        # Health check job - runs every 30 minutes
        self.scheduler.add_job(
            func=self._health_check_job,
            trigger=IntervalTrigger(minutes=30),
            id='health_check',
            name='System Health Check',
            replace_existing=True
        )
    
    def start(self) -> None:
        """Start the scheduler."""
        if not self.is_running:
            scheduler_logger.info("Starting task scheduler...")
            self.scheduler.start()
            self.is_running = True
            scheduler_logger.info("Task scheduler started successfully")
            
            # Log scheduled jobs
            jobs = self.scheduler.get_jobs()
            scheduler_logger.info(f"Scheduled {len(jobs)} jobs:")
            for job in jobs:
                scheduler_logger.info(f"  - {job.name} ({job.id}): {job.trigger}")
    
    def stop(self) -> None:
        """Stop the scheduler."""
        if self.is_running:
            scheduler_logger.info("Stopping task scheduler...")
            self.scheduler.shutdown(wait=True)
            self.is_running = False
            scheduler_logger.info("Task scheduler stopped")
    
    def _daily_aggregation_job(self) -> None:
        """Daily aggregation job - processes previous day's data."""
        scheduler_logger.info("Starting daily aggregation job")
        
        try:
            # Process previous day
            target_date = date.today() - timedelta(days=1)
            
            engine = get_aggregation_engine()
            enabled_channels = get_enabled_channels()
            
            if not enabled_channels:
                scheduler_logger.warning("No channels enabled for monitoring")
                return
            
            total_processed = 0
            
            for channel_id in enabled_channels:
                try:
                    count = engine.aggregate_daily(target_date, channel_id)
                    total_processed += count
                    
                    if count > 0:
                        scheduler_logger.info(f"Processed daily aggregation for {channel_id}: {count}")
                    
                except Exception as e:
                    scheduler_logger.error(f"Error processing daily aggregation for {channel_id}: {e}")
            
            scheduler_logger.info(f"Daily aggregation job completed: {total_processed} aggregations processed")
            
        except Exception as e:
            scheduler_logger.error(f"Daily aggregation job failed: {e}")
    
    def _weekly_aggregation_job(self) -> None:
        """Weekly aggregation and insights job - processes previous week's data."""
        scheduler_logger.info("Starting weekly aggregation and insights job")
        
        try:
            # Process previous week (last Monday)
            today = date.today()
            days_since_monday = today.weekday()
            last_monday = today - timedelta(days=days_since_monday + 7)  # Previous week's Monday
            
            engine = get_aggregation_engine()
            insights_generator = get_insights_generator()
            enabled_channels = get_enabled_channels()
            
            if not enabled_channels:
                scheduler_logger.warning("No channels enabled for monitoring")
                return
            
            total_aggregations = 0
            total_insights = 0
            
            for channel_id in enabled_channels:
                try:
                    # Weekly aggregation
                    agg_count = engine.aggregate_weekly(last_monday, channel_id)
                    total_aggregations += agg_count
                    
                    if agg_count > 0:
                        scheduler_logger.info(f"Processed weekly aggregation for {channel_id}")
                        
                        # Generate insights
                        insight_success = insights_generator.generate_and_save_insights(
                            channel_id, last_monday
                        )
                        
                        if insight_success:
                            total_insights += 1
                            scheduler_logger.info(f"Generated insights for {channel_id}")
                        else:
                            scheduler_logger.warning(f"Failed to generate insights for {channel_id}")
                    
                except Exception as e:
                    scheduler_logger.error(f"Error processing weekly data for {channel_id}: {e}")
            
            scheduler_logger.info(
                f"Weekly job completed: {total_aggregations} aggregations, "
                f"{total_insights} insights generated"
            )
            
        except Exception as e:
            scheduler_logger.error(f"Weekly aggregation job failed: {e}")
    
    def _weekly_export_job(self) -> None:
        """Weekly PDF export job - exports reports for previous week."""
        scheduler_logger.info("Starting weekly export job")
        
        try:
            # Check if exports are enabled
            enable_exports = get_runtime_setting("enable_weekly_exports", False)
            if not enable_exports:
                scheduler_logger.info("Weekly exports disabled, skipping")
                return
            
            # Export previous week
            today = date.today()
            days_since_monday = today.weekday()
            last_monday = today - timedelta(days=days_since_monday + 7)
            
            enabled_channels = get_enabled_channels()
            
            if not enabled_channels:
                scheduler_logger.warning("No channels enabled for monitoring")
                return
            
            successful_exports = 0
            
            for channel_id in enabled_channels:
                try:
                    # Export PDF
                    success = export_weekly_report(
                        channel_id=channel_id,
                        week_start=last_monday,
                        output_dir="exports",
                        format="pdf"
                    )
                    
                    if success:
                        successful_exports += 1
                        scheduler_logger.info(f"Exported PDF for {channel_id}")
                    else:
                        scheduler_logger.warning(f"Failed to export PDF for {channel_id}")
                
                except Exception as e:
                    scheduler_logger.error(f"Error exporting PDF for {channel_id}: {e}")
            
            scheduler_logger.info(f"Weekly export job completed: {successful_exports} PDFs exported")
            
        except Exception as e:
            scheduler_logger.error(f"Weekly export job failed: {e}")
    
    def _health_check_job(self) -> None:
        """Health check job - monitors system status."""
        scheduler_logger.debug("Running health check")
        
        try:
            from .db import get_db_session
            from .models import Message
            
            # Check database connectivity
            db = get_db_session()
            try:
                # Simple query to test database
                recent_messages = db.query(Message).filter(
                    Message.created_at >= datetime.utcnow() - timedelta(hours=24)
                ).count()
                
                scheduler_logger.debug(f"Health check: {recent_messages} messages in last 24h")
                
                # Check for stale data (no messages in 24h might indicate ingestion issues)
                if recent_messages == 0:
                    enabled_channels = get_enabled_channels()
                    if enabled_channels:
                        scheduler_logger.warning("No messages ingested in last 24 hours - check ingestion")
                
            finally:
                db.close()
        
        except Exception as e:
            scheduler_logger.error(f"Health check failed: {e}")
    
    def add_custom_job(self, func, trigger, job_id: str, name: str, **kwargs) -> None:
        """Add a custom job to the scheduler."""
        self.scheduler.add_job(
            func=func,
            trigger=trigger,
            id=job_id,
            name=name,
            replace_existing=True,
            **kwargs
        )
        scheduler_logger.info(f"Added custom job: {name} ({job_id})")
    
    def remove_job(self, job_id: str) -> bool:
        """Remove a job from the scheduler."""
        try:
            self.scheduler.remove_job(job_id)
            scheduler_logger.info(f"Removed job: {job_id}")
            return True
        except Exception as e:
            scheduler_logger.error(f"Failed to remove job {job_id}: {e}")
            return False
    
    def list_jobs(self) -> List[dict]:
        """List all scheduled jobs."""
        jobs = []
        for job in self.scheduler.get_jobs():
            jobs.append({
                "id": job.id,
                "name": job.name,
                "next_run": job.next_run_time,
                "trigger": str(job.trigger)
            })
        return jobs
    
    def run_job_now(self, job_id: str) -> bool:
        """Manually trigger a job to run immediately."""
        try:
            job = self.scheduler.get_job(job_id)
            if job:
                job.modify(next_run_time=datetime.now())
                scheduler_logger.info(f"Triggered job: {job_id}")
                return True
            else:
                scheduler_logger.error(f"Job not found: {job_id}")
                return False
        except Exception as e:
            scheduler_logger.error(f"Failed to trigger job {job_id}: {e}")
            return False
    
    def pause_job(self, job_id: str) -> bool:
        """Pause a scheduled job."""
        try:
            self.scheduler.pause_job(job_id)
            scheduler_logger.info(f"Paused job: {job_id}")
            return True
        except Exception as e:
            scheduler_logger.error(f"Failed to pause job {job_id}: {e}")
            return False
    
    def resume_job(self, job_id: str) -> bool:
        """Resume a paused job."""
        try:
            self.scheduler.resume_job(job_id)
            scheduler_logger.info(f"Resumed job: {job_id}")
            return True
        except Exception as e:
            scheduler_logger.error(f"Failed to resume job {job_id}: {e}")
            return False


# Global scheduler instance
_scheduler: Optional[TaskScheduler] = None


def get_scheduler() -> TaskScheduler:
    """Get global task scheduler instance (singleton)."""
    global _scheduler
    if _scheduler is None:
        _scheduler = TaskScheduler()
    return _scheduler


def start_scheduler() -> None:
    """Start the global task scheduler."""
    scheduler = get_scheduler()
    scheduler.start()


def stop_scheduler() -> None:
    """Stop the global task scheduler."""
    scheduler = get_scheduler()
    scheduler.stop()


# Convenience functions for manual job execution
def run_daily_aggregation(target_date: Optional[date] = None) -> int:
    """Manually run daily aggregation for a specific date."""
    if target_date is None:
        target_date = date.today() - timedelta(days=1)
    
    scheduler_logger.info(f"Running manual daily aggregation for {target_date}")
    
    engine = get_aggregation_engine()
    enabled_channels = get_enabled_channels()
    
    total_processed = 0
    
    for channel_id in enabled_channels:
        try:
            count = engine.aggregate_daily(target_date, channel_id)
            total_processed += count
        except Exception as e:
            scheduler_logger.error(f"Error in manual daily aggregation for {channel_id}: {e}")
    
    scheduler_logger.info(f"Manual daily aggregation completed: {total_processed} processed")
    return total_processed


def run_weekly_aggregation(week_start: Optional[date] = None) -> dict:
    """Manually run weekly aggregation and insights for a specific week."""
    if week_start is None:
        week_start = get_current_week() - timedelta(weeks=1)
    
    scheduler_logger.info(f"Running manual weekly aggregation for {week_start}")
    
    engine = get_aggregation_engine()
    insights_generator = get_insights_generator()
    enabled_channels = get_enabled_channels()
    
    results = {"aggregations": 0, "insights": 0}
    
    for channel_id in enabled_channels:
        try:
            # Weekly aggregation
            agg_count = engine.aggregate_weekly(week_start, channel_id)
            results["aggregations"] += agg_count
            
            if agg_count > 0:
                # Generate insights
                insight_success = insights_generator.generate_and_save_insights(
                    channel_id, week_start
                )
                if insight_success:
                    results["insights"] += 1
        
        except Exception as e:
            scheduler_logger.error(f"Error in manual weekly processing for {channel_id}: {e}")
    
    scheduler_logger.info(
        f"Manual weekly processing completed: {results['aggregations']} aggregations, "
        f"{results['insights']} insights"
    )
    return results
