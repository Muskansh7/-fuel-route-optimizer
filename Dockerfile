# Dockerfile for Railway deployment
FROM python:3.11-slim

# Set environment variables
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PIP_NO_CACHE_DIR=1

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Create app user
RUN useradd --create-home --shell /bin/bash app

# Set work directory
WORKDIR /app

# Install Python dependencies
COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

# Copy project
COPY . .

# Change ownership to app user
RUN chown -R app:app /app
USER app

# Collect static files
RUN python manage.py collectstatic --noinput

# Expose port (Railway uses $PORT)
EXPOSE 8000

# Run gunicorn
CMD gunicorn fuel_route_optimizer.wsgi:application --bind 0.0.0.0:$PORT --workers 3 --timeout 120