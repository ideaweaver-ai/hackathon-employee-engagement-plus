"""Command-line interface for Employee Engagement Pulse."""

import click
import sys
from datetime import date, datetime, timedelta
from typing import List, Optional

from .config import Config, get_enabled_channels, set_enabled_channels
from .db import init_database, get_setting, set_setting
from .slack_ingest import get_ingester
from .aggregate import get_aggregation_engine
from .insights import get_insights_generator
from .utils import parse_date_string, get_current_week, get_week_start


@click.group()
@click.version_option()
def main():
    """Employee Engagement Pulse - Slack sentiment analytics tool."""
    pass


@main.command()
@click.option('--add-channel', help='Add a channel ID or name to monitoring list')
@click.option('--remove-channel', help='Remove a channel ID or name from monitoring list')
@click.option('--list-channels', is_flag=True, help='List all available channels')
@click.option('--show-enabled', is_flag=True, help='Show currently enabled channels')
def configure(add_channel: Optional[str], remove_channel: Optional[str], 
              list_channels: bool, show_enabled: bool):
    """Configure channels and settings."""
    # Validate Slack configuration
    errors = Config.validate()
    if errors:
        click.echo("Configuration errors:")
        for error in errors:
            click.echo(f"  - {error}")
        sys.exit(1)
    
    ingester = get_ingester()
    
    if list_channels:
        click.echo("Available channels:")
        try:
            channels = ingester.get_channel_list()
            for channel in channels:
                status = "✓" if channel["is_enabled"] else " "
                privacy = "private" if channel["is_private"] else "public"
                click.echo(f"  [{status}] {channel['name']} ({channel['id']}) - {privacy}")
        except Exception as e:
            click.echo(f"Error fetching channels: {e}")
        return
    
    if show_enabled:
        enabled = get_enabled_channels()
        click.echo(f"Enabled channels: {enabled}")
        return
    
    if add_channel:
        enabled = get_enabled_channels()
        
        # Check if it's a channel name or ID
        if add_channel.startswith('#'):
            add_channel = add_channel[1:]  # Remove # prefix
        
        # Try to find channel by name or use as ID
        try:
            channels = ingester.get_channel_list()
            channel_id = None
            
            for channel in channels:
                if channel['name'] == add_channel or channel['id'] == add_channel:
                    channel_id = channel['id']
                    break
            
            if not channel_id:
                click.echo(f"Channel '{add_channel}' not found or bot is not a member")
                return
            
            if channel_id not in enabled:
                enabled.append(channel_id)
                set_enabled_channels(enabled)
                click.echo(f"Added channel {add_channel} ({channel_id}) to monitoring list")
            else:
                click.echo(f"Channel {add_channel} is already being monitored")
                
        except Exception as e:
            click.echo(f"Error adding channel: {e}")
    
    if remove_channel:
        enabled = get_enabled_channels()
        
        # Check if it's a channel name or ID
        if remove_channel.startswith('#'):
            remove_channel = remove_channel[1:]
        
        # Try to find and remove channel
        try:
            channels = ingester.get_channel_list()
            channel_id = None
            
            for channel in channels:
                if channel['name'] == remove_channel or channel['id'] == remove_channel:
                    channel_id = channel['id']
                    break
            
            if not channel_id:
                # Try to remove by ID directly
                channel_id = remove_channel
            
            if channel_id in enabled:
                enabled.remove(channel_id)
                set_enabled_channels(enabled)
                click.echo(f"Removed channel {remove_channel} from monitoring list")
            else:
                click.echo(f"Channel {remove_channel} was not being monitored")
                
        except Exception as e:
            click.echo(f"Error removing channel: {e}")


@main.command()
@click.option('--days', default=30, help='Number of days to backfill (default: 30)')
@click.option('--channel', help='Specific channel ID to backfill (default: all enabled)')
def backfill(days: int, channel: Optional[str]):
    """Backfill historical messages from Slack."""
    # Validate configuration
    errors = Config.validate()
    if errors:
        click.echo("Configuration errors:")
        for error in errors:
            click.echo(f"  - {error}")
        sys.exit(1)
    
    # Initialize database
    init_database()
    
    ingester = get_ingester()
    
    click.echo(f"Starting backfill for {days} days...")
    
    try:
        if channel:
            # Backfill specific channel
            count = ingester.backfill_channel(channel, days)
            click.echo(f"Backfilled {count} messages for channel {channel}")
        else:
            # Backfill all enabled channels
            enabled_channels = get_enabled_channels()
            if not enabled_channels:
                click.echo("No channels enabled for monitoring. Use 'eep configure --add-channel' first.")
                return
            
            results = ingester.backfill_all_enabled_channels(days)
            total_messages = sum(results.values())
            
            click.echo(f"Backfill complete! Processed {total_messages} total messages:")
            for ch_id, count in results.items():
                click.echo(f"  {ch_id}: {count} messages")
    
    except KeyboardInterrupt:
        click.echo("\nBackfill interrupted by user")
    except Exception as e:
        click.echo(f"Backfill error: {e}")
        sys.exit(1)


@main.command()
def ingest():
    """Start real-time message ingestion via Socket Mode."""
    # Validate configuration
    errors = Config.validate()
    if errors:
        click.echo("Configuration errors:")
        for error in errors:
            click.echo(f"  - {error}")
        sys.exit(1)
    
    # Check if channels are configured
    enabled_channels = get_enabled_channels()
    if not enabled_channels:
        click.echo("No channels enabled for monitoring. Use 'eep configure --add-channel' first.")
        sys.exit(1)
    
    # Initialize database
    init_database()
    
    ingester = get_ingester()
    
    try:
        click.echo("Starting Socket Mode ingestion...")
        click.echo("Press Ctrl+C to stop")
        ingester.start_socket_mode()
    except KeyboardInterrupt:
        click.echo("\nStopping ingestion...")
        ingester.stop_socket_mode()
    except Exception as e:
        click.echo(f"Ingestion error: {e}")
        sys.exit(1)


@main.command()
@click.option('--period', type=click.Choice(['daily', 'weekly']), default='daily', 
              help='Aggregation period (default: daily)')
@click.option('--since', help='Start date (YYYY-MM-DD, default: 30 days ago)')
@click.option('--channel', help='Specific channel ID (default: all enabled)')
def aggregate(period: str, since: Optional[str], channel: Optional[str]):
    """Aggregate daily or weekly metrics."""
    init_database()
    
    # Parse start date
    if since:
        start_date = parse_date_string(since)
        if not start_date:
            click.echo(f"Invalid date format: {since}")
            sys.exit(1)
    else:
        start_date = date.today() - timedelta(days=30)
    
    end_date = date.today()
    
    engine = get_aggregation_engine()
    
    click.echo(f"Aggregating {period} metrics from {start_date} to {end_date}...")
    
    try:
        if period == 'daily':
            current_date = start_date
            total_processed = 0
            
            while current_date <= end_date:
                count = engine.aggregate_daily(current_date, channel)
                total_processed += count
                
                if count > 0:
                    click.echo(f"  {current_date}: {count} aggregations")
                
                current_date += timedelta(days=1)
            
            click.echo(f"Daily aggregation complete: {total_processed} total aggregations")
        
        elif period == 'weekly':
            # Get all weeks in the range
            current_date = start_date
            weeks_processed = 0
            
            processed_weeks = set()
            
            while current_date <= end_date:
                week_start = get_week_start(current_date)
                
                if week_start not in processed_weeks:
                    count = engine.aggregate_weekly(week_start, channel)
                    if count > 0:
                        click.echo(f"  Week {week_start}: {count} aggregations")
                        weeks_processed += count
                    processed_weeks.add(week_start)
                
                current_date += timedelta(days=1)
            
            click.echo(f"Weekly aggregation complete: {weeks_processed} total aggregations")
    
    except Exception as e:
        click.echo(f"Aggregation error: {e}")
        sys.exit(1)


@main.command()
@click.option('--week', help='Week start date (YYYY-MM-DD, default: current week)')
@click.option('--provider', type=click.Choice(['ollama', 'none']), 
              help='Insights provider (default: from settings)')
@click.option('--channel', help='Specific channel ID (default: all enabled)')
def insights(week: Optional[str], provider: Optional[str], channel: Optional[str]):
    """Generate insights for a specific week."""
    init_database()
    
    # Parse week
    if week:
        week_start = parse_date_string(week)
        if not week_start:
            click.echo(f"Invalid date format: {week}")
            sys.exit(1)
        week_start = get_week_start(week_start)  # Ensure it's a Monday
    else:
        week_start = get_current_week()
    
    # Update provider if specified
    if provider:
        set_setting("insights_provider", provider, "Insights generation provider")
    
    generator = get_insights_generator()
    
    click.echo(f"Generating insights for week {week_start}...")
    
    try:
        if channel:
            # Generate for specific channel
            success = generator.generate_and_save_insights(channel, week_start)
            if success:
                click.echo(f"Generated insights for {channel}")
            else:
                click.echo(f"Failed to generate insights for {channel}")
        else:
            # Generate for all enabled channels
            results = generator.bulk_generate_insights(week_start)
            
            successful = sum(1 for success in results.values() if success)
            total = len(results)
            
            click.echo(f"Insights generation complete: {successful}/{total} successful")
            
            for ch_id, success in results.items():
                status = "✓" if success else "✗"
                click.echo(f"  [{status}] {ch_id}")
    
    except Exception as e:
        click.echo(f"Insights generation error: {e}")
        sys.exit(1)


@main.command()
@click.option('--port', default=7860, help='Port to run web server on (default: 7860)')
@click.option('--host', default='127.0.0.1', help='Host to bind to (default: 127.0.0.1)')
def web(port: int, host: str):
    """Start the web dashboard server."""
    init_database()
    
    # Import here to avoid dependency issues if web modules not available
    try:
        from .web import create_app
        import uvicorn
    except ImportError as e:
        click.echo(f"Web dependencies not available: {e}")
        click.echo("Install with: pip install fastapi uvicorn jinja2")
        sys.exit(1)
    
    app = create_app()
    
    click.echo(f"Starting web dashboard at http://{host}:{port}")
    
    # Check if dashboard token is set
    dashboard_token = get_setting("dashboard_token")
    if not dashboard_token:
        click.echo("Warning: No dashboard token set. Use web interface to configure authentication.")
    
    try:
        uvicorn.run(app, host=host, port=port, log_level="info")
    except KeyboardInterrupt:
        click.echo("\nStopping web server...")
    except Exception as e:
        click.echo(f"Web server error: {e}")
        sys.exit(1)


@main.command()
@click.option('--week', help='Week start date (YYYY-MM-DD, default: current week)')
@click.option('--channel', required=True, help='Channel ID to export')
@click.option('--out', help='Output filename (default: auto-generated)')
def export(week: Optional[str], channel: str, out: Optional[str]):
    """Export weekly report as PDF."""
    init_database()
    
    # Parse week
    if week:
        week_start = parse_date_string(week)
        if not week_start:
            click.echo(f"Invalid date format: {week}")
            sys.exit(1)
        week_start = get_week_start(week_start)
    else:
        week_start = get_current_week()
    
    # Generate output filename if not provided
    if not out:
        week_str = week_start.strftime("%Y-%m-%d")
        out = f"exports/{channel}_{week_str}.pdf"
    
    try:
        from .export import export_weekly_pdf
        
        click.echo(f"Exporting PDF for {channel}, week {week_start}...")
        
        success = export_weekly_pdf(channel, week_start, out)
        
        if success:
            click.echo(f"PDF exported successfully: {out}")
        else:
            click.echo("PDF export failed")
            sys.exit(1)
    
    except ImportError as e:
        click.echo(f"Export dependencies not available: {e}")
        click.echo("Install with: pip install playwright")
        sys.exit(1)
    except Exception as e:
        click.echo(f"Export error: {e}")
        sys.exit(1)


@main.command()
def init():
    """Initialize database and default settings."""
    try:
        click.echo("Initializing database...")
        init_database()
        click.echo("Database initialized successfully!")
        
        # Show next steps
        click.echo("\nNext steps:")
        click.echo("1. Set up your Slack app tokens in .env file:")
        click.echo("   SLACK_APP_TOKEN=xapp-YOUR-TOKEN-HERE...")
        click.echo("   SLACK_BOT_TOKEN=xoxb-YOUR-TOKEN-HERE...")
        click.echo("2. Configure channels: eep configure --list-channels")
        click.echo("3. Add channels: eep configure --add-channel general")
        click.echo("4. Backfill data: eep backfill --days 30")
        click.echo("5. Start ingestion: eep ingest")
        click.echo("6. Start web dashboard: eep web")
        
    except Exception as e:
        click.echo(f"Initialization error: {e}")
        sys.exit(1)


@main.command()
def status():
    """Show system status and configuration."""
    click.echo("Employee Engagement Pulse - Status")
    click.echo("=" * 40)
    
    # Check configuration
    errors = Config.validate()
    if errors:
        click.echo("❌ Configuration Issues:")
        for error in errors:
            click.echo(f"   {error}")
    else:
        click.echo("✅ Configuration: OK")
    
    # Check enabled channels
    enabled = get_enabled_channels()
    click.echo(f"📺 Enabled channels: {len(enabled)}")
    for ch_id in enabled:
        click.echo(f"   {ch_id}")
    
    # Check settings
    click.echo("\n⚙️  Settings:")
    settings_to_show = [
        "team_timezone", "enable_hf_model", "insights_provider", 
        "anonymize_data", "work_hours_start", "work_hours_end"
    ]
    
    for setting_key in settings_to_show:
        value = get_setting(setting_key, "not set")
        click.echo(f"   {setting_key}: {value}")
    
    # Check database
    try:
        from .db import get_db_session
        from .models import Message, DailyAgg, WeeklyAgg, Insight
        
        db = get_db_session()
        try:
            msg_count = db.query(Message).count()
            daily_count = db.query(DailyAgg).count()
            weekly_count = db.query(WeeklyAgg).count()
            insight_count = db.query(Insight).count()
            
            click.echo(f"\n📊 Database:")
            click.echo(f"   Messages: {msg_count}")
            click.echo(f"   Daily aggregations: {daily_count}")
            click.echo(f"   Weekly aggregations: {weekly_count}")
            click.echo(f"   Insights: {insight_count}")
            
        finally:
            db.close()
    
    except Exception as e:
        click.echo(f"\n❌ Database error: {e}")


if __name__ == '__main__':
    main()
