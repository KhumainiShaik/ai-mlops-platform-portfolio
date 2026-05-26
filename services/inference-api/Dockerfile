# services/inference-api/Dockerfile
# Module 2: External Model Artifact and Metadata Contract
#
# IMPORTANT: This Dockerfile does NOT copy model files into the image.
# The model is fetched at pod startup by an initContainer.
#
# Build:
#   docker build -t ai-inference-api:2.0.0 .
#
# Run locally (with a local /models directory):
#   docker run --rm -p 8080:8080 \
#     -e MODELS_DIR=/models \
#     -v $(pwd)/models/text-classifier/v1:/models \
#     ai-inference-api:2.0.0
#
# Verify the image has no model files:
#   docker run --rm ai-inference-api:2.0.0 find / -name "*.joblib" 2>/dev/null
#   # Expected: no output

FROM python:3.11-slim

WORKDIR /app

# Dependencies layer — rebuilds only when requirements.txt changes
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Application code only — no model files
COPY app.py artifact_loader.py length_parity_classifier.py ./

# /models is the mount point for the emptyDir volume populated by initContainer.
# Create the directory so the container can start even if the mount arrives late.
RUN mkdir -p /models

# Security: non-root user. Must match runAsUser in deployment YAML.
RUN useradd --no-create-home --uid 1000 appuser \
    && chown -R appuser:appuser /app /models
USER appuser

EXPOSE 8080

HEALTHCHECK --interval=10s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c \
    "import urllib.request; urllib.request.urlopen('http://localhost:8080/healthz')"

CMD ["python", "-m", "uvicorn", "app:app", \
     "--host", "0.0.0.0", "--port", "8080", "--workers", "1"]