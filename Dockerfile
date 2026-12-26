# Seedsmith service. Pattern copied from RealmWeaver-MADWE's Dockerfile.
#   docker build -t seedsmith .
#   docker run -p 8000:8000 -e ACCESS_TOKEN seedsmith
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/src \
    PORT=8000

RUN useradd --create-home app
WORKDIR /app

COPY requirements-service.txt .
RUN pip install -r requirements-service.txt

COPY src/ src/

USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('PORT', '8000'), timeout=3)"
# One worker: the rate limit and daily budget are counted per process
CMD ["sh", "-c", "exec uvicorn seedsmith.service:app --host 0.0.0.0 --port ${PORT} --workers 1"]
