FROM python:3.15-slim@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a
WORKDIR /app
# Apply Debian security fixes that the pinned upstream image has not picked up yet;
# Trivy in CI fails the build on fixed HIGH/CRITICAL findings.
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*
# The app is stdlib-only. pip (and its vendored urllib3/setuptools) is not needed at
# runtime and only adds attack surface and scanner findings.
RUN python -m pip uninstall -y pip setuptools wheel && ! python -m pip --version 2>/dev/null
RUN useradd --uid 10001 --create-home penny && mkdir /app/data && chown penny:penny /app/data
COPY execution.py engine.py candles.py marketdata.py benchmarks.py protocol.py research.py inference.py metrics.py guardian.py competition.py progression.py meeting.py redteam.py reports.py news.py storage.py websocket_feed.py replay.py app.py ./
COPY web ./web
USER penny
ENV PYTHONUNBUFFERED=1 PENNY_BIND=0.0.0.0 PENNY_DB=/app/data/penny.sqlite3
EXPOSE 8080
CMD ["python","app.py"]
