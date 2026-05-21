# Dockerfile for Module 1: Kubernetes Inference Runtime Contract
# Builds a containerized FastAPI service with:
#   - Liveness probe (/healthz)
#   - Readiness probe (/readyz)  ← prevents traffic until model loaded
#   - Inference endpoint (/predict)
#   - Prometheus metrics (/metrics)
#
# Build:
#   docker build -t ai-inference-api:0.1.0 .
#
# Run locally:
#   docker run -p 8080:8080 -e MODEL_WARMUP_SECONDS=20 ai-inference-api:0.1.0
#
# Run with failure scenario (120s warmup):
#   docker run -p 8080:8080 -e MODEL_WARMUP_SECONDS=120 ai-inference-api:0.1.0
#
# Test endpoints:
#   curl http://localhost:8080/healthz
#   curl http://localhost:8080/readyz
#   curl -X POST http://localhost:8080/predict -H "Content-Type: application/json" \
#     -d '{"text":"hello world"}'
#   curl http://localhost:8080/metrics

FROM python:3.11-slim

WORKDIR /app

# Copy application files
COPY app.py requirements.txt ./

# Install dependencies
RUN pip install --no-cache-dir -r requirements.txt

# Security: run as non-root user
RUN useradd -m -u 1000 appuser && chown -R appuser:appuser /app
USER appuser

# Expose inference port
EXPOSE 8080

# Health check for docker run (optional; Kubernetes uses probe endpoints)
HEALTHCHECK --interval=10s --timeout=5s --start-period=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8080/healthz')"

# Start FastAPI server
CMD ["python", "-m", "uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8080"]
