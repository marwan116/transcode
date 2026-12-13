# One image for every service. Each Cloud Run service sets APP to pick its app:
#   APP=api | ui | splitter | worker | finalizer   ->   uvicorn ${APP}.app:create_app
# Build from the repo root (make image runs Cloud Build with cloudbuild.yaml).
FROM python:3.12-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --uid 1000 app

WORKDIR /app
RUN pip install --no-cache-dir "fastapi>=0.115" "uvicorn>=0.30" "google-cloud-storage>=2.18" "google-cloud-pubsub>=2.21" \
    "google-cloud-firestore>=2.19"

COPY libs/contracts/src ./libs/contracts/src
COPY libs/adapters/src ./libs/adapters/src
COPY services/splitter/src ./services/splitter/src
COPY services/worker/src ./services/worker/src
COPY services/finalizer/src ./services/finalizer/src
COPY services/api/src ./services/api/src
COPY services/ui/src ./services/ui/src

ENV PYTHONPATH=/app/libs/contracts/src:/app/libs/adapters/src:/app/services/splitter/src:/app/services/worker/src:/app/services/finalizer/src:/app/services/api/src:/app/services/ui/src \
    PYTHONUNBUFFERED=1
USER app
EXPOSE 8080
# Fails at startup if APP is unset, rather than serving the wrong app.
CMD ["sh", "-c", "uvicorn ${APP:?set APP to api, ui, splitter, worker or finalizer}.app:create_app --factory --host 0.0.0.0 --port ${PORT:-8080}"]
