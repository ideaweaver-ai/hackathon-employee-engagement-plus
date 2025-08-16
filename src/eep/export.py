"""PDF export functionality using Playwright."""

import os
import asyncio
from datetime import date
from typing import Optional
from pathlib import Path

# Optional Playwright import
try:
    from playwright.async_api import async_playwright
    PLAYWRIGHT_AVAILABLE = True
except ImportError:
    PLAYWRIGHT_AVAILABLE = False

from .config import Config


async def _generate_pdf_async(channel_id: str, week_start: date, output_path: str) -> bool:
    """Generate PDF asynchronously using Playwright."""
    if not PLAYWRIGHT_AVAILABLE:
        raise ImportError("Playwright not available. Install with: pip install playwright")
    
    try:
        # Ensure output directory exists
        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        
        async with async_playwright() as p:
            # Launch browser
            browser = await p.chromium.launch(headless=True)
            
            try:
                # Create new page
                page = await browser.new_page()
                
                # Set viewport for consistent rendering
                await page.set_viewport_size({"width": 1200, "height": 800})
                
                # Construct dashboard URL
                dashboard_token = ""
                try:
                    from .db import get_setting
                    dashboard_token = get_setting("dashboard_token", "")
                except:
                    pass
                
                base_url = f"http://localhost:{Config.WEB_PORT}"
                dashboard_url = f"{base_url}/dashboard?channel_id={channel_id}&week={week_start.isoformat()}"
                
                if dashboard_token:
                    dashboard_url += f"&token={dashboard_token}"
                
                print(f"Loading dashboard URL: {dashboard_url}")
                
                # Navigate to dashboard
                await page.goto(dashboard_url, wait_until="networkidle")
                
                # Wait for charts to load
                await page.wait_for_timeout(3000)  # 3 seconds for charts to render
                
                # Hide navigation and footer for cleaner PDF
                await page.add_style_tag(content="""
                    .navbar, footer, .btn-group, form { display: none !important; }
                    .container { max-width: none !important; }
                    body { background: white !important; }
                    .card { margin-bottom: 1rem !important; }
                    h2 { margin-top: 0 !important; }
                """)
                
                # Generate PDF
                await page.pdf(
                    path=output_path,
                    format="Letter",
                    margin={
                        "top": "12mm",
                        "bottom": "12mm", 
                        "left": "12mm",
                        "right": "12mm"
                    },
                    print_background=True,
                    prefer_css_page_size=True
                )
                
                print(f"PDF generated successfully: {output_path}")
                return True
                
            finally:
                await browser.close()
                
    except Exception as e:
        print(f"Error generating PDF: {e}")
        return False


def export_weekly_pdf(channel_id: str, week_start: date, output_path: str) -> bool:
    """Export weekly dashboard as PDF.
    
    Args:
        channel_id: Slack channel ID
        week_start: Start date of the week (Monday)
        output_path: Path to save the PDF file
        
    Returns:
        True if successful, False otherwise
    """
    if not PLAYWRIGHT_AVAILABLE:
        print("Playwright not available. Install with: pip install playwright")
        print("Then run: playwright install chromium")
        return False
    
    try:
        # Run the async function
        return asyncio.run(_generate_pdf_async(channel_id, week_start, output_path))
    except Exception as e:
        print(f"PDF export failed: {e}")
        return False


def export_weekly_pdf_standalone(channel_id: str, week_start: date, output_path: str, 
                                web_host: str = "localhost", web_port: int = 7860,
                                dashboard_token: Optional[str] = None) -> bool:
    """Export PDF without depending on running web server.
    
    This version starts its own temporary web server for PDF generation.
    """
    if not PLAYWRIGHT_AVAILABLE:
        print("Playwright not available. Install with: pip install playwright")
        return False
    
    import threading
    import time
    import uvicorn
    from .web import create_app
    
    # Create temporary web server
    app = create_app()
    
    # Find available port
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(('', 0))
        temp_port = s.getsockname()[1]
    
    # Start server in background thread
    server_thread = threading.Thread(
        target=lambda: uvicorn.run(app, host=web_host, port=temp_port, log_level="error"),
        daemon=True
    )
    server_thread.start()
    
    # Wait for server to start
    time.sleep(2)
    
    try:
        # Generate PDF with temporary server
        async def _temp_generate_pdf():
            async with async_playwright() as p:
                browser = await p.chromium.launch(headless=True)
                
                try:
                    page = await browser.new_page()
                    await page.set_viewport_size({"width": 1200, "height": 800})
                    
                    # Construct URL
                    url = f"http://{web_host}:{temp_port}/dashboard?channel_id={channel_id}&week={week_start.isoformat()}"
                    if dashboard_token:
                        url += f"&token={dashboard_token}"
                    
                    await page.goto(url, wait_until="networkidle")
                    await page.wait_for_timeout(3000)
                    
                    # Style for PDF
                    await page.add_style_tag(content="""
                        .navbar, footer, .btn-group, form { display: none !important; }
                        .container { max-width: none !important; }
                        body { background: white !important; }
                        .card { margin-bottom: 1rem !important; }
                        h2 { margin-top: 0 !important; }
                    """)
                    
                    # Ensure output directory exists
                    os.makedirs(os.path.dirname(output_path), exist_ok=True)
                    
                    await page.pdf(
                        path=output_path,
                        format="Letter",
                        margin={"top": "12mm", "bottom": "12mm", "left": "12mm", "right": "12mm"},
                        print_background=True,
                        prefer_css_page_size=True
                    )
                    
                    return True
                    
                finally:
                    await browser.close()
        
        return asyncio.run(_temp_generate_pdf())
        
    except Exception as e:
        print(f"Standalone PDF export failed: {e}")
        return False


def export_csv_data(channel_id: str, week_start: date, output_path: str) -> bool:
    """Export weekly data as CSV file."""
    try:
        from datetime import timedelta
        import csv
        from .db import get_db_session
        from .models import DailyAgg
        
        week_end = week_start + timedelta(days=6)
        
        db = get_db_session()
        
        try:
            # Get daily data
            daily_aggs = db.query(DailyAgg).filter(
                DailyAgg.channel_id == channel_id,
                DailyAgg.date >= week_start,
                DailyAgg.date <= week_end
            ).order_by(DailyAgg.date).all()
            
            # Ensure output directory exists
            os.makedirs(os.path.dirname(output_path), exist_ok=True)
            
            # Write CSV
            with open(output_path, 'w', newline='', encoding='utf-8') as csvfile:
                writer = csv.writer(csvfile)
                
                # Header
                writer.writerow([
                    "Date", "Messages", "Mean Sentiment", "Negative %", "Positive %",
                    "After Hours %", "Positive Reactions", "Negative Reactions",
                    "Thread Replies", "Avg Thread Depth", "Top Keywords"
                ])
                
                # Data rows
                for agg in daily_aggs:
                    keywords = ""
                    if agg.top_keywords:
                        try:
                            import json
                            keywords = "; ".join(json.loads(agg.top_keywords))
                        except:
                            keywords = str(agg.top_keywords)
                    
                    writer.writerow([
                        agg.date.isoformat(),
                        agg.msg_count,
                        f"{agg.mean_sent:.3f}",
                        f"{agg.neg_ratio * 100:.1f}%",
                        f"{agg.pos_ratio * 100:.1f}%",
                        f"{agg.after_hours_ratio * 100:.1f}%",
                        agg.emoji_pos,
                        agg.emoji_neg,
                        agg.thread_replies_count,
                        f"{agg.avg_thread_depth:.1f}",
                        keywords
                    ])
            
            print(f"CSV exported successfully: {output_path}")
            return True
            
        finally:
            db.close()
    
    except Exception as e:
        print(f"CSV export failed: {e}")
        return False


def check_playwright_installation() -> bool:
    """Check if Playwright is properly installed."""
    if not PLAYWRIGHT_AVAILABLE:
        return False
    
    try:
        # Try to import and check if browsers are installed
        import subprocess
        result = subprocess.run(
            ["playwright", "install", "--dry-run", "chromium"],
            capture_output=True,
            text=True
        )
        return result.returncode == 0
    except:
        return False


def install_playwright_browsers() -> bool:
    """Install Playwright browsers."""
    try:
        import subprocess
        print("Installing Playwright browsers...")
        result = subprocess.run(
            ["playwright", "install", "chromium"],
            capture_output=True,
            text=True
        )
        
        if result.returncode == 0:
            print("Playwright browsers installed successfully")
            return True
        else:
            print(f"Failed to install Playwright browsers: {result.stderr}")
            return False
    except Exception as e:
        print(f"Error installing Playwright browsers: {e}")
        return False


# Utility function for CLI
def export_weekly_report(channel_id: str, week_start: date, 
                        output_dir: str = "exports", format: str = "pdf") -> bool:
    """Export weekly report in specified format.
    
    Args:
        channel_id: Slack channel ID
        week_start: Start date of the week
        output_dir: Output directory
        format: Export format ('pdf' or 'csv')
        
    Returns:
        True if successful
    """
    # Generate filename
    week_str = week_start.strftime("%Y-%m-%d")
    
    if format == "pdf":
        filename = f"{channel_id}_{week_str}.pdf"
        output_path = os.path.join(output_dir, filename)
        return export_weekly_pdf_standalone(channel_id, week_start, output_path)
    
    elif format == "csv":
        filename = f"{channel_id}_{week_str}.csv"
        output_path = os.path.join(output_dir, filename)
        return export_csv_data(channel_id, week_start, output_path)
    
    else:
        print(f"Unsupported format: {format}")
        return False
