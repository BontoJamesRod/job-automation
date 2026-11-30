# Runs the job finder on any server / container host (Railway, Fly.io, a VPS, a Raspberry Pi...).
#   docker build -t job-autopilot .
#   docker run -d --name jobs --env-file .env -v "$PWD/config.yaml:/app/config.yaml:ro" \
#       -v "$PWD/data:/app/data" -v "$PWD/site:/app/site" job-autopilot
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY pyproject.toml README.md ./
COPY jobpilot ./jobpilot
RUN pip install --no-cache-dir . && useradd --create-home --uid 1000 app && mkdir -p data site && chown app data site
COPY config.yaml ./

USER app
VOLUME ["/app/data", "/app/site"]
ENTRYPOINT ["jobpilot"]
CMD ["run", "--every", "6h"]
