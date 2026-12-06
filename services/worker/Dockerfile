# Worker image. Build from the repo root so the contracts library is in context:
#   gcloud builds submit --config cloudbuild.yaml --substitutions _IMAGE=...
FROM python:3.12-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --uid 1000 app

WORKDIR /app
RUN pip install --no-cache-dir "fastapi>=0.115" "uvicorn>=0.30" "google-cloud-storage>=2.18" "google-cloud-pubsub>=2.21"

COPY libs/contracts/src ./libs/contracts/src
COPY libs/adapters/src ./libs/adapters/src
COPY services/worker/src ./services/worker/src

ENV PYTHONPATH=/app/libs/contracts/src:/app/libs/adapters/src:/app/services/worker/src \
    PYTHONUNBUFFERED=1
USER app
EXPOSE 8080
CMD ["sh", "-c", "uvicorn worker.app:create_app --factory --host 0.0.0.0 --port ${PORT:-8080}"]
