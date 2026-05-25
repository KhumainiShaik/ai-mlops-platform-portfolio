"""
Module 2: External Model Artifact and Metadata Contract

Extends the Module 1 runtime contract:
  /healthz  - liveness (unchanged)
  /readyz   - readiness: now requires artifact validation to pass
  /predict  - inference: uses model loaded from /models/model.joblib
  /metrics  - Prometheus (unchanged)

What changed from Module 1:
  - Model is loaded from MODELS_DIR (/models) via artifact_loader.load_artifact()
  - Readiness depends on checksum validation, not just a sleep
  - MODEL_VERSION is read from metadata.yaml, not from env var alone
  - inference_model_version metric label reflects the artifact, not the image

Environment variables:
  MODELS_DIR            - path where initContainer placed model files (default: /models)
  SERVING_IMAGE_VERSION - this image's version, for compatibility checks (default: 0.2.0)
"""

import logging
import os
import threading
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response
from fastapi.responses import JSONResponse
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)
from pydantic import BaseModel, Field
from artifact_loader import ModelArtifact, load_artifact

# Logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
log = logging.getLogger("inference-api")

# Config
MODELS_DIR: str = os.getenv("MODELS_DIR", "/models")
SERVING_IMAGE_VERSION: str = os.getenv("SERVING_IMAGE_VERSION", "0.2.0")

# Shared state
model_ready: bool = False
model_load_start: float = 0.0
model_load_end: float = 0.0
model_state_lock = threading.Lock()
_artifact: ModelArtifact | None = None

# Prometheus metrics
REQUESTS = Counter(
    "inference_requests_total",
    "Total inference requests by outcome and model version",
    ["status", "model_version"],
)

LATENCY = Histogram(
    "inference_latency_seconds",
    "End-to-end inference latency in seconds",
    ["model_version"],
    buckets=[0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0],
)

MODEL_READY_GAUGE = Gauge(
    "inference_model_ready",
    "1 when the model artifact is loaded and validated; 0 otherwise",
    ["model_version"],
)

MODEL_LOAD_DURATION = Gauge(
    "inference_model_load_duration_seconds",
    "Seconds taken to load and validate the model artifact",
    ["model_version"],
)

ACTIVE_REQUESTS = Gauge(
    "inference_active_requests",
    "Number of in-flight /predict requests",
    ["model_version"],
)

# Initialise gauge at 0 with a temporary label before artifact version is known
MODEL_READY_GAUGE.labels("unknown").set(0)

# Model loading thread
def load_model() -> None:
    """
    Background thread: loads and validates the model artifact.

    On success: sets model_ready = True, updates Prometheus gauges.
    On failure: logs the exception, keeps model_ready = False.
                /readyz continues returning 503.

    All failures are intentional: a corrupted, missing, or checksummed-wrong
    artifact must block readiness. The pod will not join the Service endpoint
    list until this function succeeds.
    """
    global model_ready, _artifact, model_load_start, model_load_end

    model_load_start = time.monotonic()
    log.info("Artifact loading started from MODELS_DIR=%s", MODELS_DIR)

    try:
        artifact = load_artifact(
            models_dir=MODELS_DIR,
            serving_image_version=SERVING_IMAGE_VERSION,
        )
    except Exception as exc:
        log.exception(
            "Artifact loading failed — /readyz will remain 503: %s", exc
        )
        # Do not set model_ready = True. Pod stays unready indefinitely.
        # The pod must be fixed (correct artifact, re-upload, rollback) and restarted.
        return

    load_end = time.monotonic()
    version = artifact.metadata.model_version

    with model_state_lock:
        _artifact = artifact
        model_ready = True
        model_load_end = load_end

    duration = round(load_end - model_load_start, 3)
    MODEL_READY_GAUGE.labels(version).set(1)
    MODEL_READY_GAUGE.labels("unknown").set(0)  # clear placeholder
    MODEL_LOAD_DURATION.labels(version).set(duration)
    log.info(
        "Artifact ready: model=%s version=%s load_time=%.3fs artifact=%s",
        artifact.metadata.model_name,
        version,
        duration,
        artifact.artifact_path,
    )


# Lifespan
@asynccontextmanager
async def lifespan(app: FastAPI):
    t = threading.Thread(target=load_model, daemon=True, name="model-loader")
    t.start()
    log.info("Application startup complete. Artifact loading in background.")
    yield
    log.info("Application shutdown.")


# App
app = FastAPI(
    title="ai-inference-api",
    description="Module 2: External model artifact and metadata contract",
    version="0.2.0",
    lifespan=lifespan,
)


# Schemas
class PredictRequest(BaseModel):
    text: str = Field(
        ...,
        min_length=1,
        max_length=2048,
        description="Input text to classify.",
        examples=["This deployment works correctly on Kubernetes"],
    )


class PredictResponse(BaseModel):
    label: str
    confidence: float
    model_version: str
    latency_ms: float


class HealthResponse(BaseModel):
    status: str


class ReadyResponse(BaseModel):
    status: str
    model_name: str
    model_version: str
    artifact_path: str
    load_duration_seconds: float


# Probe endpoints
@app.get("/healthz", response_model=HealthResponse, tags=["probes"])
def healthz() -> HealthResponse:
    """
    Liveness probe. Unchanged from Module 1.
    Returns 200 immediately. Never touches the model or artifact.
    """
    return HealthResponse(status="alive")


@app.get("/readyz", tags=["probes"])
def readyz() -> ReadyResponse | JSONResponse:
    """
    Readiness probe.

    Returns 503 while artifact loading is in progress or has failed.
    Returns 200 only after artifact_loader.load_artifact() succeeds:
      - metadata.yaml parsed
      - model.joblib found
      - SHA-256 validated
      - model loaded by joblib

    This is the artifact contract: the pod does not serve traffic until
    the correct, intact artifact is loaded and validated.
    """
    with model_state_lock:
        ready = model_ready
        artifact = _artifact
        load_duration = model_load_end - model_load_start

    if not ready or artifact is None:
        return JSONResponse(
            status_code=503,
            content={"status": "loading", "models_dir": MODELS_DIR},
        )

    return ReadyResponse(
        status="ready",
        model_name=artifact.metadata.model_name,
        model_version=artifact.metadata.model_version,
        artifact_path=artifact.artifact_path,
        load_duration_seconds=round(load_duration, 3),
    )


# Inference endpoint

@app.post("/predict", response_model=PredictResponse, tags=["inference"])
def predict(req: PredictRequest) -> PredictResponse | JSONResponse:
    """
    Inference endpoint.

    Returns 503 if the artifact is not yet loaded or validation failed.
    Returns a prediction using the loaded sklearn model.
    The model_version in the response comes from metadata.yaml, not an env var.
    """
    with model_state_lock:
        ready = model_ready
        artifact = _artifact

    if not ready or artifact is None:
        REQUESTS.labels("not_ready", "unknown").inc()
        return JSONResponse(
            status_code=503,
            content={"detail": "Model artifact not ready. Check /readyz.", "status": "not_ready"},
        )

    version = artifact.metadata.model_version
    ACTIVE_REQUESTS.labels(version).inc()
    start = time.perf_counter()

    try:
        predictions = artifact.model.predict([req.text])
        probabilities = artifact.model.predict_proba([req.text])
        label = predictions[0]
        # predict_proba returns [neutral_prob, positive_prob]
        classes = list(artifact.model.classes_)
        label_idx = classes.index(label)
        confidence = round(float(probabilities[0][label_idx]), 4)

        latency = time.perf_counter() - start
        LATENCY.labels(version).observe(latency)
        REQUESTS.labels("success", version).inc()

        return PredictResponse(
            label=label,
            confidence=confidence,
            model_version=version,
            latency_ms=round(latency * 1000, 2),
        )
    except Exception as exc:
        REQUESTS.labels("error", version).inc()
        log.exception("Inference error: %s", exc)
        return JSONResponse(
            status_code=500,
            content={"detail": "Inference failed. See logs.", "status": "error"},
        )
    finally:
        ACTIVE_REQUESTS.labels(version).dec()


# Metrics 
@app.get("/metrics", tags=["observability"])
def metrics() -> Response:
    """Prometheus scrape endpoint. Always available regardless of model state."""
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


# Entry point
if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="0.0.0.0", port=8080, reload=False, log_level="info")