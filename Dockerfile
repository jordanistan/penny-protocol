FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
WORKDIR /app
# Apply Debian security fixes that the pinned upstream image has not picked up yet;
# Trivy in CI fails the build on fixed HIGH/CRITICAL findings.
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*
RUN useradd --uid 10001 --create-home penny && mkdir /app/data && chown penny:penny /app/data
COPY execution.py engine.py marketdata.py benchmarks.py protocol.py research.py inference.py metrics.py guardian.py competition.py progression.py storage.py websocket_feed.py replay.py app.py ./
COPY web ./web
USER penny
ENV PYTHONUNBUFFERED=1 PENNY_BIND=0.0.0.0 PENNY_DB=/app/data/penny.sqlite3
EXPOSE 8080
CMD ["python","app.py"]
