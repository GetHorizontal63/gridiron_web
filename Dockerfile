# Gridiron: a self-hosted fantasy football league (one container: the API, the live-scoring poller and the website).
#   docker build -t gridiron .
#   docker run -d -p 8080:8080 -v gridiron-data:/data gridiron
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    GRIDIRON_WEB_DIR=/app/web \
    GRIDIRON_DATA_DIR=/data

WORKDIR /app
COPY server/requirements.txt server/requirements.txt
RUN pip install --no-cache-dir -r server/requirements.txt

COPY server server
COPY web web

# run as an unprivileged user (uid 568 = TrueNAS's "apps" user, so files on a dataset are owned sensibly)
RUN useradd --uid 568 --create-home gridiron && mkdir -p /data && chown -R gridiron /data
USER gridiron
VOLUME /data
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/health', timeout=4)" || exit 1

WORKDIR /app/server
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers", "--forwarded-allow-ips", "*"]
