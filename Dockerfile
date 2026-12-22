FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends iputils-ping && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir .

# config, database and status page live in /data so they survive restarts
WORKDIR /data
VOLUME ["/data"]
CMD ["uptime-monitor-lite", "-c", "/data/monitors.yaml", "run"]
