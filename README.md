# Employee Engagement Pulse 📊

A privacy-first, open-source sentiment analytics tool for Slack teams. Monitor team mood, detect burnout risks, and get actionable insights to improve team wellbeing.

![Version](https://img.shields.io/badge/version-0.1.0-blue)
![Python](https://img.shields.io/badge/python-3.11+-green)
![License](https://img.shields.io/badge/license-MIT-blue)

## 🌟 Features

- **Real-time Sentiment Analysis**: Dual-engine approach using VADER + HuggingFace transformers
- **Burnout Detection**: Multi-factor scoring system with early warning indicators
- **Privacy by Design**: All processing happens locally, no data leaves your infrastructure
- **Rich Web Dashboard**: Interactive charts, trends, and actionable insights
- **Automated Insights**: AI-powered weekly reports using local Ollama LLM
- **PDF Export**: Professional weekly reports for management
- **Socket Mode**: No public webhooks required, works behind firewalls
- **Thread & Reaction Analysis**: Comprehensive message context understanding

## 🚀 Quick Start

### Prerequisites

- Python 3.11+
- Slack workspace with admin access
- (Optional) Ollama for AI insights
- (Optional) Docker for containerized deployment

### 1. Installation

```bash
# Clone the repository
git clone https://github.com/your-org/employee-engagement-plus.git
cd employee-engagement-plus

# Install dependencies
pip install -r requirements.txt

# Or using pip with pyproject.toml
pip install -e .

# Install Playwright browsers for PDF export
playwright install chromium
```

### 2. Slack App Setup

#### Create Slack App

1. Go to [api.slack.com/apps](https://api.slack.com/apps)
2. Click **"Create New App"** → **"From scratch"**
3. Name: `Employee Engagement Pulse`
4. Select your workspace

#### Configure Socket Mode

1. Go to **Socket Mode** in sidebar
2. Enable Socket Mode
3. Generate an **App-Level Token** with `connections:write` scope
4. Save the token (starts with `SLACK_APP_TOKEN_HERE`)

#### Set OAuth Scopes

Go to **OAuth & Permissions** and add these **Bot Token Scopes**:

```
channels:read
channels:history
groups:read
groups:history
reactions:read
users:read
team:read
```

#### Install to Workspace

1. Click **Install to Workspace**
2. Authorize the app
3. Save the **Bot User OAuth Token** (starts with `SLACK_BOT_TOKEN_HERE`)

#### Add Bot to Channels

Invite the bot to channels you want to monitor:
```
/invite @employee-engagement-pulse
```

### 3. Environment Configuration

Create a `.env` file:

```bash
# Slack Configuration (Required)
SLACK_APP_TOKEN=SLACK_APP_TOKEN_HERE
SLACK_BOT_TOKEN=SLACK_BOT_TOKEN_HERE

# Team Settings
TEAM_TZ=America/Los_Angeles
WORK_HOURS_START=09:00
WORK_HOURS_END=18:00

# Analysis Options
ENABLE_HF_MODEL=true
INSIGHTS_PROVIDER=ollama

# Ollama Configuration (Optional)
OLLAMA_HOST=http://localhost:11434
OLLAMA_MODEL=qwen2.5:7b-instruct

# Web Dashboard
DASHBOARD_TOKEN=your-secure-random-token-here
WEB_HOST=127.0.0.1
WEB_PORT=7860

# Privacy Settings
ANONYMIZE_DATA=true
```

### 4. Initialize Database

```bash
# Initialize database and settings
eep init

# Check system status
eep status
```

### 5. Configure Channels

```bash
# List available channels
eep configure --list-channels

# Add channels to monitor
eep configure --add-channel general
eep configure --add-channel engineering
eep configure --add-channel support

# Show currently enabled channels
eep configure --show-enabled
```

### 6. Backfill Historical Data

```bash
# Backfill last 30 days for all enabled channels
eep backfill --days 30

# Or backfill specific channel
eep backfill --days 14 --channel C1234567890
```

### 7. Start Services

#### Terminal 1: Real-time Ingestion
```bash
eep ingest
```

#### Terminal 2: Web Dashboard
```bash
eep web --port 7860
```

#### Terminal 3: Process Aggregations
```bash
# Run daily aggregation
eep aggregate --period daily --since 2024-01-01

# Run weekly aggregation and insights
eep aggregate --period weekly --since 2024-01-01
eep insights --week 2024-01-15
```

### 8. Access Dashboard

Open [http://localhost:7860](http://localhost:7860) in your browser.

If you set a `DASHBOARD_TOKEN`, append `?token=your-token` to the URL.

## 📖 Usage Guide

### CLI Commands

#### Configuration
```bash
# Channel management
eep configure --add-channel general
eep configure --remove-channel old-channel
eep configure --list-channels
eep configure --show-enabled

# System status
eep status
```

#### Data Processing
```bash
# Backfill historical data
eep backfill --days 30                    # All channels, 30 days
eep backfill --days 7 --channel C123      # Specific channel

# Real-time ingestion
eep ingest                                 # Start Socket Mode listener

# Aggregation
eep aggregate --period daily --since 2024-01-01
eep aggregate --period weekly --since 2024-01-01

# Insights generation
eep insights --week 2024-01-15            # Specific week
eep insights --provider ollama             # Force provider
```

#### Web & Export
```bash
# Start web dashboard
eep web --port 7860 --host 0.0.0.0

# Export reports
eep export --week 2024-01-15 --channel C123 --out report.pdf
```

### Web Dashboard

#### Main Dashboard
- **Channel & Week Selector**: Navigate between teams and time periods
- **KPI Cards**: Sentiment, negativity ratio, after-hours activity, burnout score
- **Interactive Charts**: Daily trends, sentiment distribution, reaction heatmaps
- **Insights Panel**: AI-generated weekly analysis and action items
- **Export Options**: PDF reports and CSV data downloads

#### Settings Page
- **Channel Configuration**: Enable/disable monitoring for specific channels
- **Analysis Settings**: Timezone, work hours, sentiment model options
- **Privacy Controls**: Anonymization, keyword exclusions
- **Security**: Dashboard access tokens
- **System Status**: Database stats, service health

### Understanding Metrics

#### Sentiment Score
- **Range**: -1 (very negative) to +1 (very positive)
- **Calculation**: Ensemble of VADER (rule-based) + HuggingFace transformer
- **Labels**: pos (>0.2), neu (-0.2 to 0.2), neg (<-0.2)

#### Burnout Score
- **Range**: 0-100 (higher = more risk)
- **Levels**: Normal (0-49), Watch (50-69), High (70-100)
- **Components**:
  - Negative sentiment ratio (35% weight)
  - After-hours activity (25% weight)
  - Sentiment decline flag (20% weight)
  - Negative emoji ratio (10% weight)
  - Thread complexity (10% weight)

#### Trends
- **↑** Improving (>5% increase vs 4-week average)
- **→** Stable (within ±5% of average)
- **↓** Declining (>5% decrease vs average)

## 🔧 Advanced Configuration

### Ollama Setup for AI Insights

1. **Install Ollama**:
   ```bash
   # macOS
   brew install ollama
   
   # Linux
   curl -fsSL https://ollama.ai/install.sh | sh
   ```

2. **Download Model**:
   ```bash
   ollama pull qwen2.5:7b-instruct
   # or
   ollama pull mistral:7b-instruct
   ```

3. **Start Ollama**:
   ```bash
   ollama serve
   ```

4. **Configure EEP**:
   ```bash
   # In .env file
   INSIGHTS_PROVIDER=ollama
   OLLAMA_MODEL=qwen2.5:7b-instruct
   ```

### Docker Deployment

```yaml
# docker-compose.yml
version: '3.8'

services:
  eep-web:
    build: .
    ports:
      - "7860:7860"
    environment:
      - SLACK_APP_TOKEN=${SLACK_APP_TOKEN}
      - SLACK_BOT_TOKEN=${SLACK_BOT_TOKEN}
      - DATABASE_URL=sqlite:///data/eep.db
    volumes:
      - ./data:/app/data
      - ./exports:/app/exports
    command: eep web --host 0.0.0.0

  eep-ingest:
    build: .
    environment:
      - SLACK_APP_TOKEN=${SLACK_APP_TOKEN}
      - SLACK_BOT_TOKEN=${SLACK_BOT_TOKEN}
      - DATABASE_URL=sqlite:///data/eep.db
    volumes:
      - ./data:/app/data
    command: eep ingest
    restart: unless-stopped

  ollama:
    image: ollama/ollama:latest
    ports:
      - "11434:11434"
    volumes:
      - ollama:/root/.ollama
    environment:
      - OLLAMA_MODELS=qwen2.5:7b-instruct

volumes:
  ollama:
```

```bash
# Start services
docker-compose up -d

# Initialize database
docker-compose exec eep-web eep init

# Configure channels
docker-compose exec eep-web eep configure --add-channel general
```

### Automated Scheduling

The application includes built-in task scheduling:

- **Daily Aggregation**: 1:00 AM UTC
- **Weekly Aggregation**: Monday 8:00 AM UTC  
- **Weekly Insights**: Monday 8:00 AM UTC
- **PDF Export**: Monday 9:00 AM UTC (if enabled)
- **Health Checks**: Every 30 minutes

To run with scheduler:

```python
# In your deployment script
from src.eep.scheduler import start_scheduler
from src.eep.web import create_app
import uvicorn

# Start background scheduler
start_scheduler()

# Start web app
app = create_app()
uvicorn.run(app, host="0.0.0.0", port=7860)
```

## 🧪 Testing

```bash
# Install test dependencies
pip install -e ".[dev]"

# Run all tests
pytest

# Run specific test categories
pytest -m unit              # Unit tests only
pytest -m "not slow"        # Skip slow tests
pytest tests/test_sentiment.py -v  # Specific module

# Run with coverage
pytest --cov=src/eep --cov-report=html
```

## 🔒 Privacy & Security

### Data Privacy
- **Local Processing**: All sentiment analysis happens on your infrastructure
- **No External APIs**: Default configuration uses only open-source models
- **Anonymization**: User names and PII are masked in reports
- **Keyword Exclusions**: Skip messages containing sensitive terms
- **Retention Control**: You control all data storage and retention

### Security Features
- **Token-based Auth**: Dashboard access requires authentication token
- **Socket Mode**: No public webhooks, works behind firewalls
- **SQLite**: Local database, no external database dependencies
- **HTTPS Ready**: Built-in support for reverse proxy deployment

### Compliance Considerations
- **GDPR**: Anonymization features help with privacy requirements
- **SOX/HIPAA**: Local deployment keeps data within your control
- **Audit Trail**: All processing is logged and traceable

## 🛠️ Development

### Project Structure
```
employee-engagement-plus/
├── src/eep/
│   ├── __init__.py
│   ├── cli.py              # Command-line interface
│   ├── config.py           # Configuration management
│   ├── db.py              # Database connection & utilities
│   ├── models.py          # SQLAlchemy ORM models
│   ├── slack_ingest.py    # Slack API integration
│   ├── sentiment.py       # Sentiment analysis engine
│   ├── aggregate.py       # Daily/weekly aggregation
│   ├── insights.py        # AI insights generation
│   ├── web.py            # FastAPI web application
│   ├── export.py         # PDF/CSV export functionality
│   ├── scheduler.py      # Background task scheduling
│   └── utils.py          # Utility functions
├── templates/            # Jinja2 HTML templates
├── static/              # CSS, JS assets
├── data/               # Emoji sentiment mapping
├── migrations/         # Database migrations
├── tests/             # Test suite
├── exports/           # Generated reports
└── requirements.txt   # Python dependencies
```

### Adding Features

1. **New Sentiment Models**: Extend `sentiment.py` with additional analyzers
2. **Custom Insights**: Modify `insights.py` templates or add new LLM providers
3. **Dashboard Widgets**: Add new charts in `templates/dashboard.html`
4. **Export Formats**: Extend `export.py` with new output formats
5. **Integrations**: Add new chat platforms alongside Slack

### Database Migrations

```bash
# Create new migration
alembic revision --autogenerate -m "Add new feature"

# Apply migrations
alembic upgrade head

# Check current version
alembic current
```

## 📊 Metrics & Monitoring

### Application Metrics
- Message processing rate
- Sentiment analysis latency
- Database query performance
- Background job success rates

### Business Metrics
- Team sentiment trends
- Burnout risk distribution
- After-hours communication patterns
- Engagement level changes

### Health Checks
- `/healthz` endpoint for load balancers
- Database connectivity monitoring
- Slack API connection status
- Background service health

## 🤝 Contributing

We welcome contributions! Please see our [Contributing Guide](CONTRIBUTING.md) for details.

### Development Setup
```bash
# Clone and setup
git clone https://github.com/your-org/employee-engagement-plus.git
cd employee-engagement-plus

# Create virtual environment
python -m venv venv
source venv/bin/activate  # or `venv\Scripts\activate` on Windows

# Install in development mode
pip install -e ".[dev]"

# Setup pre-commit hooks
pre-commit install

# Run tests
pytest
```

### Submitting Changes
1. Fork the repository
2. Create a feature branch (`git checkout -b feature/amazing-feature`)
3. Make your changes
4. Add tests for new functionality
5. Ensure all tests pass (`pytest`)
6. Commit your changes (`git commit -m 'Add amazing feature'`)
7. Push to the branch (`git push origin feature/amazing-feature`)
8. Open a Pull Request

## 📝 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## 🙏 Acknowledgments

- **VADER Sentiment**: [vaderSentiment](https://github.com/cjhutto/vaderSentiment)
- **HuggingFace**: [Transformers](https://huggingface.co/transformers/)
- **Slack SDK**: [python-slack-sdk](https://github.com/slackapi/python-slack-sdk)
- **FastAPI**: [FastAPI](https://fastapi.tiangolo.com/)
- **Chart.js**: [Chart.js](https://www.chartjs.org/)

## 📞 Support

### Getting Help
- **Documentation**: Check this README and inline code comments
- **Issues**: [GitHub Issues](https://github.com/your-org/employee-engagement-plus/issues)
- **Discussions**: [GitHub Discussions](https://github.com/your-org/employee-engagement-plus/discussions)

### Common Issues

#### Slack Connection Problems
```bash
# Check tokens
eep status

# Test Slack connection
python -c "from slack_sdk import WebClient; print(WebClient('your-bot-token').auth_test())"
```

#### Sentiment Analysis Issues
```bash
# Check HuggingFace model
python -c "from transformers import pipeline; pipeline('sentiment-analysis')"

# Disable HF model if needed
export ENABLE_HF_MODEL=false
```

#### PDF Export Problems
```bash
# Install Playwright browsers
playwright install chromium

# Check browser installation
playwright install --dry-run chromium
```

#### Database Issues
```bash
# Reset database
rm eep_data.db
eep init

# Check database
sqlite3 eep_data.db ".tables"
```

---

**Employee Engagement Pulse** - Helping teams thrive through data-driven insights 🚀
