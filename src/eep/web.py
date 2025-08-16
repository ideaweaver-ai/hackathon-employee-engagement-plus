"""FastAPI web application for Employee Engagement Pulse dashboard."""

import json
import csv
import io
from datetime import date, timedelta
from typing import List, Dict, Any, Optional
import pytz

from fastapi import FastAPI, Request, Form, HTTPException, Depends, Response
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from .config import Config, get_enabled_channels, get_runtime_setting, update_runtime_setting
from .db import get_db_session, get_setting, set_setting
from .models import Channel, WeeklyAgg, DailyAgg, Message, Insight
from .aggregate import get_aggregation_engine
from .insights import get_insights_generator
from .slack_ingest import get_ingester
from .utils import get_current_week, get_week_start, parse_date_string, get_date_range_for_week


def create_app() -> FastAPI:
    """Create and configure FastAPI application."""
    app = FastAPI(
        title="Employee Engagement Pulse",
        description="Privacy-first Slack sentiment analytics",
        version="0.1.0"
    )
    
    # Add session middleware for authentication
    app.add_middleware(SessionMiddleware, secret_key="your-secret-key-change-this")
    
    # Mount static files
    app.mount("/static", StaticFiles(directory="static"), name="static")
    
    # Configure templates
    templates = Jinja2Templates(directory="templates")
    
    # Authentication dependency
    def check_auth(request: Request) -> bool:
        """Check if user is authenticated."""
        dashboard_token = get_setting("dashboard_token")
        if not dashboard_token:
            return True  # No token set, allow access
        
        # Check session
        if request.session.get("authenticated"):
            return True
        
        # Check token parameter
        token_param = request.query_params.get("token")
        if token_param == dashboard_token:
            request.session["authenticated"] = True
            return True
        
        return False
    
    def require_auth(request: Request):
        """Dependency that requires authentication."""
        if not check_auth(request):
            raise HTTPException(status_code=401, detail="Authentication required")
    
    @app.get("/", response_class=HTMLResponse)
    async def home(request: Request, authenticated: bool = Depends(require_auth)):
        """Home page with channel and week selector."""
        db = get_db_session()
        
        try:
            # Get enabled channels
            enabled_channel_ids = get_enabled_channels()
            if not enabled_channel_ids:
                return templates.TemplateResponse("dashboard.html", {
                    "request": request,
                    "available_channels": [],
                    "weekly_metrics": None,
                    "daily_metrics": [],
                    "insights": None,
                    "messages": [("warning", "No channels configured. Please configure channels in Settings.")]
                })
            
            # Get channel details
            channels = db.query(Channel).filter(
                Channel.channel_id.in_(enabled_channel_ids)
            ).all()
            
            available_channels = [
                {"id": ch.channel_id, "name": ch.name}
                for ch in channels
            ]
            
            # Default to first channel and current week
            current_channel = request.query_params.get("channel_id", available_channels[0]["id"] if available_channels else "")
            week_param = request.query_params.get("week")
            
            if week_param:
                week_start = parse_date_string(week_param)
                if week_start:
                    week_start = get_week_start(week_start)
                else:
                    week_start = get_current_week()
            else:
                week_start = get_current_week()
            
            # Redirect to dashboard with parameters
            return RedirectResponse(
                url=f"/dashboard?channel_id={current_channel}&week={week_start}",
                status_code=302
            )
        
        finally:
            db.close()
    
    @app.get("/dashboard", response_class=HTMLResponse)
    async def dashboard(request: Request, authenticated: bool = Depends(require_auth)):
        """Main dashboard page."""
        db = get_db_session()
        
        try:
            # Get parameters
            channel_id = request.query_params.get("channel_id")
            week_param = request.query_params.get("week")
            
            # Get enabled channels
            enabled_channel_ids = get_enabled_channels()
            channels = db.query(Channel).filter(
                Channel.channel_id.in_(enabled_channel_ids)
            ).all()
            
            available_channels = [
                {"id": ch.channel_id, "name": ch.name}
                for ch in channels
            ]
            
            if not available_channels:
                return templates.TemplateResponse("dashboard.html", {
                    "request": request,
                    "available_channels": [],
                    "weekly_metrics": None,
                    "daily_metrics": [],
                    "insights": None,
                    "messages": [("warning", "No channels configured.")]
                })
            
            # Default channel
            if not channel_id or channel_id not in enabled_channel_ids:
                channel_id = available_channels[0]["id"]
            
            # Parse week
            if week_param:
                week_start = parse_date_string(week_param)
                if week_start:
                    week_start = get_week_start(week_start)
                else:
                    week_start = get_current_week()
            else:
                week_start = get_current_week()
            
            # Get channel name
            channel = db.query(Channel).filter(Channel.channel_id == channel_id).first()
            channel_name = channel.name if channel else "Unknown"
            
            # Get weekly metrics
            weekly_agg = db.query(WeeklyAgg).filter(
                WeeklyAgg.channel_id == channel_id,
                WeeklyAgg.week_start == week_start
            ).first()
            
            weekly_metrics = None
            if weekly_agg:
                weekly_metrics = {
                    "msg_count": weekly_agg.msg_count,
                    "mean_sent": weekly_agg.mean_sent,
                    "neg_ratio": weekly_agg.neg_ratio,
                    "pos_ratio": weekly_agg.pos_ratio,
                    "after_hours_ratio": weekly_agg.after_hours_ratio,
                    "emoji_pos": weekly_agg.emoji_pos,
                    "emoji_neg": weekly_agg.emoji_neg,
                    "burnout_score": weekly_agg.burnout_score,
                    "burnout_level": weekly_agg.burnout_level,
                    "sent_trend": weekly_agg.sent_trend,
                    "neg_trend": weekly_agg.neg_trend,
                    "activity_trend": weekly_agg.activity_trend,
                    "top_keywords": json.loads(weekly_agg.top_keywords) if weekly_agg.top_keywords else [],
                    "burnout_components": {
                        "s1": weekly_agg.burnout_s1,
                        "s2": weekly_agg.burnout_s2,
                        "s3": weekly_agg.burnout_s3,
                        "s4": weekly_agg.burnout_s4,
                        "s5": weekly_agg.burnout_s5
                    }
                }
            
            # Get daily metrics for the week
            week_end = week_start + timedelta(days=6)
            daily_aggs = db.query(DailyAgg).filter(
                DailyAgg.channel_id == channel_id,
                DailyAgg.date >= week_start,
                DailyAgg.date <= week_end
            ).order_by(DailyAgg.date).all()
            
            daily_metrics = []
            for agg in daily_aggs:
                daily_metrics.append({
                    "date": agg.date.isoformat(),
                    "mean_sent": agg.mean_sent,
                    "neg_ratio": agg.neg_ratio,
                    "pos_ratio": agg.pos_ratio,
                    "after_hours_ratio": agg.after_hours_ratio,
                    "msg_count": agg.msg_count
                })
            
            # Get insights
            insight = db.query(Insight).filter(
                Insight.channel_id == channel_id,
                Insight.week_start == week_start
            ).first()
            
            insights = None
            if insight:
                insights = {
                    "summary_md": insight.summary_md,
                    "risks_md": insight.risks_md,
                    "actions_md": insight.actions_md,
                    "generated_by": insight.generated_by,
                    "model_name": insight.model_name
                }
            
            return templates.TemplateResponse("dashboard.html", {
                "request": request,
                "available_channels": available_channels,
                "current_channel": channel_id,
                "channel_name": channel_name,
                "week_start": week_start.isoformat(),
                "weekly_metrics": weekly_metrics,
                "daily_metrics": json.dumps(daily_metrics),
                "insights": insights
            })
        
        finally:
            db.close()
    
    @app.get("/settings", response_class=HTMLResponse)
    async def settings_get(request: Request, authenticated: bool = Depends(require_auth)):
        """Settings page."""
        db = get_db_session()
        
        try:
            # Get available channels from Slack
            try:
                ingester = get_ingester()
                available_channels = ingester.get_channel_list()
            except Exception as e:
                available_channels = []
                print(f"Error fetching channels: {e}")
            
            # Get current settings
            current_settings = {
                "team_timezone": get_setting("team_timezone", "America/Los_Angeles"),
                "work_hours_start": get_setting("work_hours_start", "09:00"),
                "work_hours_end": get_setting("work_hours_end", "18:00"),
                "enable_hf_model": get_setting("enable_hf_model", "true").lower() == "true",
                "insights_provider": get_setting("insights_provider", "ollama"),
                "ollama_model": get_setting("ollama_model", "qwen2.5:7b-instruct"),
                "anonymize_data": get_setting("anonymize_data", "true").lower() == "true",
                "dashboard_token": get_setting("dashboard_token", ""),
                "exclusion_keywords": json.loads(get_setting("exclusion_keywords", '["confidential", "oncall-secrets", "private"]'))
            }
            
            # Common timezones
            timezones = [
                "America/Los_Angeles", "America/Denver", "America/Chicago", "America/New_York",
                "Europe/London", "Europe/Berlin", "Europe/Paris", "Asia/Tokyo", "Asia/Shanghai",
                "Australia/Sydney", "UTC"
            ]
            
            # System status
            message_count = db.query(Message).count()
            daily_count = db.query(DailyAgg).count()
            weekly_count = db.query(WeeklyAgg).count()
            insights_count = db.query(Insight).count()
            
            # Get last dates
            last_message = db.query(Message).order_by(Message.created_at.desc()).first()
            last_daily = db.query(DailyAgg).order_by(DailyAgg.updated_at.desc()).first()
            last_weekly = db.query(WeeklyAgg).order_by(WeeklyAgg.updated_at.desc()).first()
            last_insight = db.query(Insight).order_by(Insight.created_at.desc()).first()
            
            system_status = {
                "messages_count": message_count,
                "daily_aggs_count": daily_count,
                "weekly_aggs_count": weekly_count,
                "insights_count": insights_count,
                "slack_configured": bool(Config.SLACK_APP_TOKEN and Config.SLACK_BOT_TOKEN),
                "channels_configured": len(get_enabled_channels()) > 0,
                "enabled_channels_count": len(get_enabled_channels()),
                "hf_model_available": Config.ENABLE_HF_MODEL,
                "ollama_available": current_settings["insights_provider"] == "ollama",
                "last_message_date": last_message.created_at.strftime("%Y-%m-%d %H:%M") if last_message else None,
                "last_daily_agg_date": last_daily.updated_at.strftime("%Y-%m-%d") if last_daily else None,
                "last_weekly_agg_date": last_weekly.updated_at.strftime("%Y-%m-%d") if last_weekly else None,
                "last_insight_date": last_insight.created_at.strftime("%Y-%m-%d") if last_insight else None
            }
            
            return templates.TemplateResponse("settings.html", {
                "request": request,
                "available_channels": available_channels,
                "current_settings": current_settings,
                "timezones": timezones,
                "system_status": system_status
            })
        
        finally:
            db.close()
    
    @app.post("/settings")
    async def settings_post(request: Request, authenticated: bool = Depends(require_auth)):
        """Handle settings form submissions."""
        form = await request.form()
        action = form.get("action")
        
        messages = []
        
        try:
            if action == "update_channels":
                enabled_channels = form.getlist("enabled_channels")
                from .config import set_enabled_channels
                set_enabled_channels(enabled_channels)
                messages.append(("success", f"Updated channel configuration. {len(enabled_channels)} channels enabled."))
            
            elif action == "update_analysis":
                set_setting("team_timezone", form.get("team_timezone", "America/Los_Angeles"))
                set_setting("work_hours_start", form.get("work_hours_start", "09:00"))
                set_setting("work_hours_end", form.get("work_hours_end", "18:00"))
                set_setting("enable_hf_model", "true" if form.get("enable_hf_model") else "false")
                set_setting("insights_provider", form.get("insights_provider", "ollama"))
                if form.get("ollama_model"):
                    set_setting("ollama_model", form.get("ollama_model"))
                messages.append(("success", "Analysis settings updated."))
            
            elif action == "update_privacy":
                set_setting("anonymize_data", "true" if form.get("anonymize_data") else "false")
                exclusion_keywords = form.get("exclusion_keywords", "").split(",")
                exclusion_keywords = [kw.strip() for kw in exclusion_keywords if kw.strip()]
                set_setting("exclusion_keywords", json.dumps(exclusion_keywords))
                messages.append(("success", "Privacy settings updated."))
            
            elif action == "update_security":
                new_token = form.get("dashboard_token", "").strip()
                if new_token:
                    set_setting("dashboard_token", new_token)
                    messages.append(("success", "Dashboard token updated."))
                else:
                    messages.append(("info", "Dashboard token unchanged."))
        
        except Exception as e:
            messages.append(("error", f"Error updating settings: {e}"))
        
        # Redirect back to settings with messages
        response = RedirectResponse(url="/settings", status_code=302)
        # Note: In a real app, you'd use flash messages or session storage
        return response
    
    @app.post("/export/pdf")
    async def export_pdf(
        request: Request,
        channel_id: str = Form(...),
        week: str = Form(...),
        authenticated: bool = Depends(require_auth)
    ):
        """Export weekly report as PDF."""
        try:
            from .export import export_weekly_pdf
            
            week_start = parse_date_string(week)
            if not week_start:
                raise HTTPException(status_code=400, detail="Invalid week format")
            
            week_start = get_week_start(week_start)
            
            # Generate filename
            filename = f"{channel_id}_{week_start.isoformat()}.pdf"
            filepath = f"exports/{filename}"
            
            # Export PDF
            success = export_weekly_pdf(channel_id, week_start, filepath)
            
            if success:
                # Return file for download
                with open(filepath, "rb") as f:
                    pdf_content = f.read()
                
                return Response(
                    content=pdf_content,
                    media_type="application/pdf",
                    headers={"Content-Disposition": f"attachment; filename={filename}"}
                )
            else:
                raise HTTPException(status_code=500, detail="PDF generation failed")
        
        except ImportError:
            raise HTTPException(status_code=500, detail="PDF export not available")
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Export error: {e}")
    
    @app.get("/export/csv")
    async def export_csv(
        request: Request,
        channel_id: str,
        week: str,
        authenticated: bool = Depends(require_auth)
    ):
        """Export weekly data as CSV."""
        week_start = parse_date_string(week)
        if not week_start:
            raise HTTPException(status_code=400, detail="Invalid week format")
        
        week_start = get_week_start(week_start)
        week_end = week_start + timedelta(days=6)
        
        db = get_db_session()
        
        try:
            # Get daily data
            daily_aggs = db.query(DailyAgg).filter(
                DailyAgg.channel_id == channel_id,
                DailyAgg.date >= week_start,
                DailyAgg.date <= week_end
            ).order_by(DailyAgg.date).all()
            
            # Create CSV
            output = io.StringIO()
            writer = csv.writer(output)
            
            # Header
            writer.writerow([
                "Date", "Messages", "Mean Sentiment", "Negative %", "Positive %",
                "After Hours %", "Positive Reactions", "Negative Reactions"
            ])
            
            # Data rows
            for agg in daily_aggs:
                writer.writerow([
                    agg.date.isoformat(),
                    agg.msg_count,
                    f"{agg.mean_sent:.3f}",
                    f"{agg.neg_ratio * 100:.1f}%",
                    f"{agg.pos_ratio * 100:.1f}%",
                    f"{agg.after_hours_ratio * 100:.1f}%",
                    agg.emoji_pos,
                    agg.emoji_neg
                ])
            
            # Return CSV
            filename = f"{channel_id}_{week_start.isoformat()}.csv"
            
            return StreamingResponse(
                io.BytesIO(output.getvalue().encode()),
                media_type="text/csv",
                headers={"Content-Disposition": f"attachment; filename={filename}"}
            )
        
        finally:
            db.close()
    
    @app.get("/healthz")
    async def health_check():
        """Health check endpoint."""
        return {"status": "ok", "version": "0.1.0"}
    
    @app.get("/api/channels")
    async def api_channels(authenticated: bool = Depends(require_auth)):
        """API endpoint to get available channels."""
        try:
            ingester = get_ingester()
            channels = ingester.get_channel_list()
            return {"channels": channels}
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))
    
    @app.post("/api/aggregate")
    async def api_aggregate(
        request: Request,
        authenticated: bool = Depends(require_auth)
    ):
        """API endpoint to trigger aggregation."""
        data = await request.json()
        period = data.get("period", "daily")
        channel_id = data.get("channel_id")
        
        try:
            engine = get_aggregation_engine()
            
            if period == "daily":
                target_date = date.today() - timedelta(days=1)
                count = engine.aggregate_daily(target_date, channel_id)
            elif period == "weekly":
                week_start = get_current_week()
                count = engine.aggregate_weekly(week_start, channel_id)
            else:
                raise HTTPException(status_code=400, detail="Invalid period")
            
            return {"success": True, "count": count}
        
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))
    
    @app.post("/api/insights")
    async def api_insights(
        request: Request,
        authenticated: bool = Depends(require_auth)
    ):
        """API endpoint to generate insights."""
        data = await request.json()
        channel_id = data.get("channel_id")
        week = data.get("week")
        
        if not channel_id:
            raise HTTPException(status_code=400, detail="channel_id required")
        
        week_start = get_current_week()
        if week:
            parsed_week = parse_date_string(week)
            if parsed_week:
                week_start = get_week_start(parsed_week)
        
        try:
            generator = get_insights_generator()
            success = generator.generate_and_save_insights(channel_id, week_start)
            
            return {"success": success}
        
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))
    
    return app


# Create the app instance
app = create_app()
