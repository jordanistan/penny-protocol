FROM python:3.12-slim
WORKDIR /app
RUN useradd --uid 10001 --create-home penny && mkdir /app/data && chown penny:penny /app/data
COPY execution.py engine.py marketdata.py protocol.py research.py inference.py metrics.py guardian.py competition.py progression.py storage.py websocket_feed.py replay.py app.py ./
COPY web ./web
USER penny
ENV PYTHONUNBUFFERED=1 PENNY_BIND=0.0.0.0 PENNY_DB=/app/data/penny.sqlite3
EXPOSE 8080
CMD ["python","app.py"]
