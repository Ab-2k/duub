FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY app ./app
COPY static ./static
COPY scripts ./scripts

# Persistent disk mount point on Render Starter (/var/data)
RUN mkdir -p /var/data

ENV PORT=8000 \
    DATA_DIR=/var/data \
    DATABASE_PATH=/var/data/duub.sqlite3 \
    LOG_FILE_PATH=/var/data/app.log

EXPOSE 8000

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
