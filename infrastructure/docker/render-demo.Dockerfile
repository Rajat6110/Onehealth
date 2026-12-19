# Single-container hosted demo: PostgreSQL + PostGIS and the API in one image.
# The database lives inside the container, so it is reset (and the synthetic demo reloaded)
# whenever the service restarts. Use docker-compose.yml with a managed database for real use.
FROM python:3.12-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PGDATA=/var/lib/postgresql/data
RUN apt-get update \
 && apt-get install -y --no-install-recommends postgresql-15 postgresql-15-postgis-3 \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY backend/requirements.txt .
RUN pip install -r requirements.txt
COPY backend/ .
COPY datasets/ /datasets/
ENV DATASETS_DIR=/datasets
COPY infrastructure/docker/render-demo-start.sh /usr/local/bin/start-demo
RUN chmod +x /usr/local/bin/start-demo

ENV DATABASE_URL=postgresql+psycopg://sentinel:sentinel@127.0.0.1:5432/sentinel \
    REDIS_URL= WORKER_ENABLED=false LLM_PROVIDER=offline DEMO_AUTOLOAD=true
EXPOSE 8000
CMD ["start-demo"]
