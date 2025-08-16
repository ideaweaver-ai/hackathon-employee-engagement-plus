FROM python:3.11-slim

# Set working directory
WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y \
    gcc \
    g++ \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements first for better caching
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Install Playwright browsers
RUN playwright install chromium
RUN playwright install-deps chromium

# Copy application code
COPY . .

# Install the application
RUN pip install -e .

# Create directories
RUN mkdir -p data exports

# Expose port
EXPOSE 7860

# Default command
CMD ["eep", "web", "--host", "0.0.0.0", "--port", "7860"]
