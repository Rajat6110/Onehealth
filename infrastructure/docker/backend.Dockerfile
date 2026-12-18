# Full (non-slim) image: ships libgomp (needed by XGBoost) and curl (healthcheck) without apt access.
FROM python:3.12-bookworm AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY backend/requirements.txt ./requirements.txt
RUN pip install -r requirements.txt
COPY backend/ ./
COPY datasets/ /datasets/
ENV DATASETS_DIR=/datasets
RUN useradd --create-home --uid 1001 sentinel && chown -R sentinel /app
USER sentinel
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && python -m app.cli ${SEED_COMMAND:-seed} && uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers"]
