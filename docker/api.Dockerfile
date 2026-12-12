# NEXUS API, setup and background jobs: one image, three commands (docker-compose.yml).
# Build from the repository root:  docker build -f docker/api.Dockerfile -t nexus-api .
FROM python:3.14-slim

# LightGBM needs the OpenMP library
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 10001 --create-home --shell /usr/sbin/nologin nexus

WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir --disable-pip-version-check -r backend/requirements.txt

COPY backend backend
COPY ml ml
COPY pipelines pipelines
COPY configs configs
COPY scripts scripts
COPY reports/phase15/evaluation_summary.json reports/phase15/evaluation_summary.json

# The folders the jobs write to. Compose mounts data, artifacts, mlruns and the batch reports; the other reports a
# job writes stay in its container, because the ones that matter are in the repository.
RUN mkdir -p data/raw data/staging data/processed data/synthetic artifacts mlruns documents reports/ml/batches \
    && chown -R nexus:nexus data artifacts mlruns documents reports

ENV PYTHONPATH=/app PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONIOENCODING=utf-8 \
    MPLBACKEND=Agg MPLCONFIGDIR=/tmp/matplotlib GIT_PYTHON_REFRESH=quiet
USER nexus
EXPOSE 8001
CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8001", "--no-access-log"]
