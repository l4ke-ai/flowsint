# RussianDocsOCR recognition API for Flowsint (CPU, no web UI, no document storage).
#
# Why not the upstream Dockerfile (RussianDocsOCR 4.13.0): its .dockerignore
# allowlist omits ocr_postprocessing/, and requirements.txt pins Pillow==13.0.0,
# which has no wheel for the Python 3.10 of its Ubuntu 22.04 base image.
# This image uses Python 3.12, installs the upstream pins unchanged and only
# serves POST /api/v1/recognize (run with PROCESSING_MODE=memory).
#
# The source comes from the build context "upstream", see docker-compose.rudocs.yml.
# Models are fetched during the build.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DATA_DIR=/app/data \
    COMPUTE_DEVICE=cpu \
    PROCESSING_MODE=memory

# libgomp1/libglib2.0-0: onnxruntime and opencv; unixodbc: pyodbc links libodbc at import.
RUN apt-get update && apt-get install -y --no-install-recommends \
        libgomp1 libglib2.0-0 unixodbc \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY --from=upstream requirements.txt requirements-service.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt -r requirements-service.txt

COPY --from=upstream document_processing/ ./document_processing/
COPY --from=upstream ocr_postprocessing/ ./ocr_postprocessing/
COPY --from=upstream service/ ./service/
COPY --from=upstream samples/ ./samples/

# Models are not in git: download and verify checksums (models.lock.json) at build time.
RUN python document_processing/fetch_models.py \
    && python document_processing/fetch_models.py --check \
    && python -c "import document_processing, service.ml.runtime"

# fetch_models writes files 0600 as root; the service runs unprivileged and must read them
# (otherwise /health stays "ok" while every /recognize answers 503 "runtime is not ready").
RUN useradd --system --uid 10001 rudocs \
    && chmod -R a+rX /app \
    && mkdir -p /app/data && chown rudocs /app/data
USER rudocs
# Fails the build if the service user cannot read every model file.
RUN python document_processing/fetch_models.py --check

EXPOSE 8002
HEALTHCHECK --interval=15s --timeout=3s --start-period=60s --retries=5 \
    CMD python -c "import urllib.request,sys; sys.exit(urllib.request.urlopen('http://127.0.0.1:8002/health', timeout=2).status != 200)"
CMD ["python", "-m", "uvicorn", "service.main:app", "--host", "0.0.0.0", "--port", "8002"]
