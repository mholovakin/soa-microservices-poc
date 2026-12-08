# One image for all services of the proof of concept; the command chooses the service (see compose.yaml).
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
ENV UVICORN_HOST=0.0.0.0 UVICORN_PORT=8000 UVICORN_LOG_LEVEL=warning
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY poc ./poc
EXPOSE 8000
CMD ["uvicorn", "poc.services.gateway:app"]
