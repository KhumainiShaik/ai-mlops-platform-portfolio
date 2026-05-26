# AI MLOps Platform Portfolio

Concise module overview and architecture only. Detailed steps live in the module manuals.

## Module 1: Kubernetes Inference Runtime Contract

**Context**: Establishes the runtime contract so Kubernetes only routes traffic after the model is ready. `/healthz` (process alive) and `/readyz` (model ready) are separated to prevent early traffic.

**Architecture**:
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

    style SVC fill:#4c6ef5,color:#fff,stroke:#243b8f
    style Pod fill:#339af0,color:#fff,stroke:#155e91
    style Health fill:#51cf66,color:#102a12,stroke:#2f9e44
    style Ready fill:#ff922b,color:#2b1600,stroke:#e8590c
    style ModelLoad fill:#ffe066,color:#332600,stroke:#fab005
    style Metrics fill:#e9ecef,color:#111,stroke:#868e96

```

## Module 2: External Model Artifact and Metadata Contract

**Context**: Separates the app image from model artifacts. An initContainer fetches the model from GCS, the API validates checksum + metadata before readiness, and bad artifacts fail closed.

**Architecture**:

```mermaid
flowchart LR
    GCS[(Cloud Storage\nmodel versions\nv1 / v2 / v3)]
    Registry[Artifact Registry\nlean app image\nAPI code only]

    subgraph Pod["Kubernetes Pod — ai-demo/inference-api"]
        Init["initContainer\nfetch-model\ngsutil cp gs://... /models/"]
        Vol[("emptyDir\n/models\nshared volume")]
        App["FastAPI container\nreads /models/\nvalidates checksum"]
    end

    Health["/healthz\nprocess alive"]
    Ready["/readyz\nartifact loaded\nchecksum valid"]
    Predict["/predict\nserves from loaded model"]
    Metrics["/metrics\nmodel_version label"]

    GCS --> Init
    Registry --> App
    Init --> Vol
    Vol --> App
    App --> Health
    App --> Ready
    App --> Predict
    App --> Metrics

    style SVC fill:#4c6ef5,color:#fff,stroke:#243b8f
    style Pod fill:#339af0,color:#fff,stroke:#155e91
    style Health fill:#51cf66,color:#102a12,stroke:#2f9e44
    style Ready fill:#ff922b,color:#2b1600,stroke:#e8590c
    style ModelLoad fill:#ffe066,color:#332600,stroke:#fab005
    style Metrics fill:#e9ecef,color:#111,stroke:#868e96

```

## Module 3: Helmized Deployment Contract (placeholder)

**Context**: Converts raw Kubernetes YAML into a Helm chart with environment-specific values and repeatable releases.

**Architecture**: [docs/architecture/03-helmized-deployment.mmd](docs/architecture/03-helmized-deployment.mmd)
