# Module 1: Kubernetes Inference Runtime Contract

This module builds the base inference service contract for Kubernetes. It is inspired by Module 1 in the implementation manual, but completed as a single practical repository document instead of scattered notes.

The central idea is simple: a container can be alive while the model inside it is not ready. Kubernetes must understand that difference before it sends traffic to an inference service.

## Scenario

A product team has converted a model notebook into an HTTP endpoint and asks the platform team to run it safely on Kubernetes. The web process starts quickly, but the model takes longer to load, warm up, or validate. If traffic reaches the pod as soon as the process starts, users can receive failed predictions even though Kubernetes thinks the workload is running.

Module 1 creates the first platform contract: traffic is allowed only after the model is ready.

## Target State

The branch contains a containerized FastAPI inference service with:

- `/healthz` for process liveness
- `/readyz` for model readiness
- `/predict` for inference
- `/metrics` for Prometheus scraping
- Docker packaging
- Kubernetes Deployment and Service YAML
- startup, liveness, and readiness probes
- a failure drill using `MODEL_WARMUP_SECONDS=120`
- Mermaid architecture source

The implementation uses a deterministic simulated classifier. That keeps Module 1 focused on runtime behavior rather than model accuracy, artifact storage, or training.

## Runtime Contract

`/healthz` answers one question: is the process alive?

It returns `200` as long as FastAPI can respond. It does not call the model, inspect model state, or perform inference. Kubernetes uses this endpoint for liveness. If it fails repeatedly, Kubernetes can restart the container.

`/readyz` answers a different question: is the inference service ready for traffic?

It returns `503` while the model is loading and returns `200` only after the model is available in memory. Kubernetes uses this endpoint for readiness. If it fails, the pod is removed from the Service endpoint list, so normal Service traffic does not route to it.

`/predict` follows the same readiness boundary.

Before the model is ready, prediction returns `503`. After readiness passes, it returns a deterministic classification response with label, confidence, model version, and request latency.

`/metrics` stays available so the platform can observe startup and failure states.

## Architecture

```mermaid
flowchart LR
    Client["Client<br/>(curl or app)"]
    Ingress["Ingress or<br/>port-forward"]
    SVC["Kubernetes Service<br/>routes only to Ready pods"]

    subgraph K8S["Kubernetes workload"]
        Startup["startupProbe<br/>GET /healthz"]
        Liveness["livenessProbe<br/>GET /healthz"]
        Readiness["readinessProbe<br/>GET /readyz"]
        Pod["FastAPI Pod<br/>inference-api"]
    end

    subgraph API["Runtime endpoints"]
        Health["/healthz<br/>process alive"]
        Ready["/readyz<br/>model loaded"]
        Predict["/predict<br/>inference"]
        Metrics["/metrics<br/>Prometheus format"]
    end

    ModelLoad["Model cold start<br/>MODEL_WARMUP_SECONDS"]
    Model["Model in memory"]
    Prometheus["Prometheus<br/>scraper"]

    Client -->|request| Ingress
    Ingress -->|traffic| SVC
    SVC -->|only after readiness passes| Pod

    Startup --> Health
    Liveness --> Health
    Readiness --> Ready

    Pod --> Health
    Pod --> Ready
    Pod --> Predict
    Pod --> Metrics
    Pod --> ModelLoad
    ModelLoad -->|sets ready=true| Model
    Predict -->|requires ready model| Model
    Prometheus -->|scrapes| Metrics
```

The same Mermaid source is kept in `docs/architecture/01-inference-readiness.mmd` for rendering diagrams.

## Repository Files

The module code is intentionally small:

```text
services/inference-api/
  app.py
  requirements.txt
  Dockerfile

platform/k8s/01-inference-readiness/
  deployment.yaml
  service.yaml

docs/architecture/
  01-inference-readiness.mmd

```

`services/inference-api/app.py` owns the FastAPI runtime contract. It starts a background model loader, exposes probe endpoints, blocks unsafe inference, and exports metrics.

`services/inference-api/Dockerfile` packages the service as a non-root container on port `8080`.

`platform/k8s/01-inference-readiness/deployment.yaml` defines the namespace, deployment, probes, resources, security context, environment variables, and Prometheus scrape annotations.

`platform/k8s/01-inference-readiness/service.yaml` exposes the pod through a ClusterIP Service. Kubernetes only sends Service traffic to pods whose readiness probe is passing.

## Application Behavior

The app reads two environment variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `MODEL_VERSION` | `simulated-v1` | Returned in readiness, prediction, and metric labels |
| `MODEL_WARMUP_SECONDS` | `20` | Simulates model loading time; set to `120` for the failure drill |

During startup, FastAPI becomes responsive first. The background model loader then sleeps for `MODEL_WARMUP_SECONDS`, creates the simulated classifier, marks the model ready, and updates the readiness metric.

This means `/healthz` can return `200` while `/readyz` returns `503`. That is the desired behavior.

## Metrics

The service exposes Prometheus metrics at `/metrics`:

| Metric | Meaning |
| --- | --- |
| `inference_requests_total{status,model_version}` | Prediction requests by outcome |
| `inference_latency_seconds{model_version}` | Prediction latency histogram |
| `inference_model_ready{model_version}` | `1` when ready, `0` while loading |
| `inference_model_load_duration_seconds{model_version}` | Startup model load duration |
| `inference_active_requests{model_version}` | In-flight prediction requests |

These metrics are enough for Module 1 because the objective is runtime readiness, not full observability. Dashboards, traces, alerts, and SLOs belong to later modules.

## Run Locally

From the repository root:

```bash
cd services/inference-api
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
MODEL_WARMUP_SECONDS=20 python app.py
```

In another terminal:

```bash
curl -i http://localhost:8080/healthz
curl -i http://localhost:8080/readyz
curl -i -X POST http://localhost:8080/predict \
  -H "Content-Type: application/json" \
  -d '{"text":"hello world"}'
curl -i http://localhost:8080/metrics
```

Expected behavior:

- `/healthz` returns `200` immediately.
- `/readyz` returns `503` while the simulated model is warming up.
- `/predict` returns `503` until readiness passes.
- After warmup, `/readyz` returns `200` and `/predict` returns a prediction.

## Build And Run With Docker

```bash
cd services/inference-api
docker build -t ai-inference-api:0.1.0 .
docker run --rm -p 8080:8080 -e MODEL_WARMUP_SECONDS=20 ai-inference-api:0.1.0
```

Use the same `curl` commands from the local section to validate the container.

## Deploy To Kubernetes

From the repository root:

```bash
kubectl apply -f platform/k8s/01-inference-readiness/deployment.yaml
kubectl apply -f platform/k8s/01-inference-readiness/service.yaml
kubectl get pod -n ai-demo --watch
```

Port-forward the Service:

```bash
kubectl port-forward svc/inference-api -n ai-demo 8080:8080
```

Validate the endpoints:

```bash
curl -i http://localhost:8080/healthz
curl -i http://localhost:8080/readyz
curl -i -X POST http://localhost:8080/predict \
  -H "Content-Type: application/json" \
  -d '{"text":"kubernetes readiness protects inference traffic"}'
curl -i http://localhost:8080/metrics
```

Inspect Kubernetes routing state:

```bash
kubectl get pods -n ai-demo
kubectl get endpoints -n ai-demo inference-api
kubectl describe pod -n ai-demo -l app=inference-api
kubectl logs -n ai-demo -l app=inference-api
```

## Failure Drill

The main operational proof for Module 1 is a slow model warmup.

```bash
kubectl set env deployment/inference-api MODEL_WARMUP_SECONDS=120 -n ai-demo
kubectl rollout restart deployment/inference-api -n ai-demo
```

During the two-minute warmup window:

- `/healthz` should return `200`
- `/readyz` should return `503`
- `/predict` should return `503`
- the pod may be running, but it should not be a ready Service endpoint
- `inference_model_ready{model_version="simulated-v1"}` should be `0`

This proves the key platform point: process health and model readiness are separate signals.

After warmup completes:

- `/readyz` returns `200`
- `/predict` returns prediction output
- the Service endpoint list includes the pod
- `inference_model_ready{model_version="simulated-v1"}` becomes `1`

To recover to normal warmup:

```bash
kubectl set env deployment/inference-api MODEL_WARMUP_SECONDS=20 -n ai-demo
kubectl rollout restart deployment/inference-api -n ai-demo
```

## What This Module Does Not Include

Module 1 does not load real external model artifacts. That belongs to Module 2, where the platform separates application images from model files and validates metadata/checksums before readiness.

Module 1 does not introduce Helm. That belongs to Module 3, where raw Kubernetes YAML becomes reusable environment-specific deployment configuration.

Module 1 does not provision GKE, Artifact Registry, Cloud Storage, or Workload Identity. That belongs to Module 4.

Module 1 does not add CI/CD gates. That belongs to Module 5.

Module 1 does not build full dashboards, alerts, traces, or SLOs. The metrics are present here, but the broader observability contract belongs to Module 6.

Keeping these boundaries clear prevents the first module from becoming too large. The goal is to make the runtime contract correct before building platform layers on top of it.