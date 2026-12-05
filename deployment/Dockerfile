# Lanes production image: Gunicorn, as an unprivileged user. Build it from the repository root:
#   docker build -f deployment/Dockerfile -t lanes .
# It needs SECRET_KEY. With DATABASE_URL it uses that database (PostgreSQL); without it, a SQLite file in
# /app/src/instance, the only folder the app may write to (mount a volume there to keep the data).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    APP_ENV=production \
    PORT=8000

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# The code stays owned by root, so the app cannot change it.
RUN useradd --create-home --uid 10001 lanes
COPY src/ ./src/
COPY deployment/gunicorn.conf.py ./deployment/
COPY deployment/database/sample_data.json ./deployment/database/
RUN mkdir -p /app/src/instance && chown lanes:lanes /app/src/instance
USER lanes

WORKDIR /app/src
EXPOSE 8000
# Python's urllib, as the slim image has no curl: a 503 from /healthz (no database) fails the check too.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 CMD ["python", "-c", \
    "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ['PORT'], timeout=4)"]
CMD ["gunicorn", "--config", "../deployment/gunicorn.conf.py", "wsgi:app"]
