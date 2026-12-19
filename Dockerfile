FROM python:3.13-slim-bookworm AS builder
RUN apt-get update && apt-get install -y --no-install-recommends git
WORKDIR /build
COPY pyproject.toml .
COPY src/ src/
RUN python -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir . 'gunicorn>=23,<27'

FROM python:3.13-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends libsndfile1 \
    && rm -rf /var/lib/apt/lists/* && mkdir /data && chown 10001:10001 /data
COPY --from=builder /opt/venv /opt/venv
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 DJANGO_DEBUG=0 \
    PIANO_COACH_DATA_DIR=/data PIANO_COACH_LOG_PATH=/data/log.json
USER 10001:10001
WORKDIR /data
EXPOSE 8000
HEALTHCHECK --interval=5s --timeout=4s --retries=6 CMD ["/opt/venv/bin/python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/health', timeout=3)"]
CMD ["/opt/venv/bin/gunicorn", "--bind=0.0.0.0:8000", "--workers=1", "--threads=2", "--timeout=180", "piano_coach.wsgi:application"]
