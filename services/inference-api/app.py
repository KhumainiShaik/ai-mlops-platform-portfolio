"""
services/inference-api/app.py
Module 1: Kubernetes Inference Runtime Contract

Production-shaped FastAPI inference service with:
  /healthz   - liveness probe   (always fast, never touches model)
  /readyz    - readiness probe   (returns 503 until model is loaded)
  /predict   - inference         (returns 503 until model is loaded)
  /metrics   - Prometheus scrape (always available)

The critical pattern: the process can be alive (/healthz 200)
while the model is still loading (/readyz 503). Kubernetes must
never route traffic until /readyz returns 200.

Environment variables:
  MODEL_VERSION         - model version label (default: simulated-v1)
  MODEL_WARMUP_SECONDS  - seconds to simulate model loading (default: 20)
                          Set to 120 for the failure drill in Section 1.5.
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

# Logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
log = logging.getLogger("inference-api")

# Config from environment
MODEL_VERSION: str = os.getenv("MODEL_VERSION", "simulated-v1")

def read_warmup_seconds() -> int:
    raw_value = os.getenv("MODEL_WARMUP_SECONDS", "20")
    try:
        warmup_seconds = int(raw_value)
    except ValueError as exc:
        raise RuntimeError("MODEL_WARMUP_SECONDS must be an integer") from exc

    if warmup_seconds < 0:
        raise RuntimeError("MODEL_WARMUP_SECONDS must be greater than or equal to 0")
    return warmup_seconds


MODEL_WARMUP_SECONDS: int = read_warmup_seconds()

# Model state (shared between threads)
model_ready: bool = False
model_load_start: float = 0.0
model_load_end: float = 0.0
model_state_lock = threading.Lock()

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
    "1 when the model is loaded and ready to serve; 0 otherwise",
    ["model_version"],
)

MODEL_LOAD_DURATION = Gauge(
    "inference_model_load_duration_seconds",
    "Seconds taken to load the model at startup",
    ["model_version"],
)

ACTIVE_REQUESTS = Gauge(
    "inference_active_requests",
    "Number of in-flight /predict requests",
    ["model_version"],
)


# Simulated model
class SimulatedTextClassifier:
    """
    A deterministic stub that simulates a text classifier.
    Replace this class with a real model (e.g. sentence-transformers,
    sklearn Pipeline, or a TensorFlow/PyTorch model) without changing
    the probe or metrics logic above.
    """

    def __init__(self, version: str):
        self.version = version

    def predict(self, text: str) -> dict:
        # Deterministic: even-length strings → positive, odd → neutral.
        # Real model: return model.predict([text])[0] or similar.
        label = "positive" if len(text) % 2 == 0 else "neutral"
        confidence = 0.82 if label == "positive" else 0.74
        return {
            "label": label,
            "confidence": round(confidence, 4),
            "model_version": self.version,
        }


_classifier: SimulatedTextClassifier | None = None


def load_model() -> None:
    """
    Background thread: simulates slow model load (e.g. downloading weights,
    deserialising a large sklearn pipeline, loading a TF SavedModel).

    When MODEL_WARMUP_SECONDS=120 the failure drill shows /readyz returning
    503 for two minutes while /healthz stays 200 throughout — proving the
    liveness/readiness separation.
    """
    global model_ready, _classifier, model_load_start, model_load_end

    model_load_start = time.monotonic()
    MODEL_READY_GAUGE.labels(MODEL_VERSION).set(0)
    log.info("Model loading started (version=%s, warmup=%ds)", MODEL_VERSION, MODEL_WARMUP_SECONDS)

    # Simulate slow model initialisation
    time.sleep(MODEL_WARMUP_SECONDS)

    classifier = SimulatedTextClassifier(version=MODEL_VERSION)
    load_end = time.monotonic()

    with model_state_lock:
        _classifier = classifier
        model_ready = True
        model_load_end = load_end

    duration = round(load_end - model_load_start, 3)
    MODEL_READY_GAUGE.labels(MODEL_VERSION).set(1)
    MODEL_LOAD_DURATION.labels(MODEL_VERSION).set(duration)
    log.info("Model ready (version=%s, load_time=%.3fs)", MODEL_VERSION, duration)


# Lifespan (replaces deprecated on_event)
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: launch background model loader
    t = threading.Thread(target=load_model, daemon=True, name="model-loader")
    t.start()
    log.info("Application startup complete. Model loading in background.")
    yield
    # Shutdown
    log.info("Application shutdown.")


# FastAPI app
app = FastAPI(
    title="ai-inference-api",
    description="Module 1: Kubernetes inference runtime contract",
    version="0.1.0",
    lifespan=lifespan,
)


# Pydantic schemas
class PredictRequest(BaseModel):
    text: str = Field(
        ...,
        min_length=1,
        max_length=2048,
        description="Input text to classify. Must be non-empty.",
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
    model_version: str
    load_duration_seconds: float


# Probe endpoints
@app.get(
    "/healthz",
    response_model=HealthResponse,
    summary="Liveness probe",
    description=(
        "Returns 200 immediately as long as the process is running. "
        "Never calls the model. Kubernetes kills and restarts the pod "
        "if this returns non-200 repeatedly."
    ),
    tags=["probes"],
)
def healthz() -> HealthResponse:
    return HealthResponse(status="alive")


@app.get(
    "/readyz",
    response_model=ReadyResponse,
    summary="Readiness probe",
    description=(
        "Returns 200 only after the model has finished loading. "
        "Returns 503 while the model is still warming up. "
        "Kubernetes removes the pod from the Service endpoint list "
        "while this returns non-200 — no traffic is sent."
    ),
    tags=["probes"],
)
def readyz() -> ReadyResponse | JSONResponse:
    with model_state_lock:
        ready = model_ready
        load_duration_seconds = model_load_end - model_load_start

    if not ready:
        return JSONResponse(
            status_code=503,
            content={"status": "loading", "model_version": MODEL_VERSION},
        )
    return ReadyResponse(
        status="ready",
        model_version=MODEL_VERSION,
        load_duration_seconds=round(load_duration_seconds, 3),
    )


# Inference endpoint

@app.post(
    "/predict",
    response_model=PredictResponse,
    summary="Run inference",
    description=(
        "Classifies the input text. Returns 503 if the model is not yet loaded. "
        "Increments Prometheus counters for every outcome."
    ),
    tags=["inference"],
)
def predict(req: PredictRequest) -> PredictResponse | JSONResponse:
    with model_state_lock:
        ready = model_ready
        classifier = _classifier

    if not ready or classifier is None:
        REQUESTS.labels("not_ready", MODEL_VERSION).inc()
        return JSONResponse(
            status_code=503,
            content={"detail": "Model not ready. Check /readyz.", "status": "not_ready"},
        )

    ACTIVE_REQUESTS.labels(MODEL_VERSION).inc()
    start = time.perf_counter()
    try:
        result = classifier.predict(req.text)
        latency = time.perf_counter() - start
        LATENCY.labels(MODEL_VERSION).observe(latency)
        REQUESTS.labels("success", MODEL_VERSION).inc()
        return PredictResponse(
            label=result["label"],
            confidence=result["confidence"],
            model_version=result["model_version"],
            latency_ms=round(latency * 1000, 2),
        )
    except Exception as exc:
        REQUESTS.labels("error", MODEL_VERSION).inc()
        log.exception("Inference error: %s", exc)
        return JSONResponse(
            status_code=500,
            content={"detail": "Inference failed. See logs.", "status": "error"},
        )
    finally:
        ACTIVE_REQUESTS.labels(MODEL_VERSION).dec()


# Prometheus metrics endpoint

@app.get(
    "/metrics",
    summary="Prometheus metrics",
    description=(
        "Returns all Prometheus metrics in text exposition format. "
        "Scraped by prometheus-operator or kube-prometheus-stack. "
        "Add annotation prometheus.io/scrape: 'true' on the pod template "
        "so Prometheus discovers this endpoint automatically."
    ),
    tags=["observability"],
)
def metrics() -> Response:
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


# Local development entry point
if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="0.0.0.0", port=8080, reload=False, log_level="info")
