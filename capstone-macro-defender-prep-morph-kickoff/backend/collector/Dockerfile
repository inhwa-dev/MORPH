FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY src ./src
COPY tests ./tests

RUN useradd --create-home --shell /bin/sh collector \
    && mkdir -p /data/attachments \
    && chown -R collector:collector /app /data/attachments

USER collector

ENTRYPOINT ["python", "-m", "morph_collector.main"]
