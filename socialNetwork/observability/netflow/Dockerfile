FROM python:3.12-alpine

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY collector.py /app/collector.py

USER 65534:65534
ENTRYPOINT ["python3", "/app/collector.py"]
