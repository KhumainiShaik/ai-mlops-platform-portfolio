# Decision: Inference Service Runtime Contract

**Module:** 01-inference-readiness
**Status:** Accepted

## Problem

A product team has converted a model notebook into an HTTP endpoint and asks the platform
team to run it safely on Kubernetes. The web process starts quickly, but the model takes
longer to load. Without a readiness contract, Kubernetes routes traffic to the pod before
the model is available, causing user-visible prediction failures on every pod restart or
scale event.

## Decision

Separate liveness and readiness into two distinct endpoints with different semantics:

- `/healthz` answers "is the process alive?" — used for liveness
- `/readyz` answers "is the model ready for traffic?" — used for readiness

The inference endpoint returns `503` while `model_ready` is false, as a belt-and-suspenders
guard in case traffic reaches the pod through a path other than the Service.

## Consequences

- Every AI inference service in this portfolio must implement both `/healthz` and `/readyz`.
- The readiness probe must not pass until the model is loaded, checksummed (Module 2),
  and ready to produce predictions.
- Prometheus metrics are always available regardless of model state, so the loading
  duration is observable from the start.

## What this module does not decide

- How model artifacts are stored and loaded (Module 2)
- How deployment configuration is managed across environments (Module 3)
- How autoscaling responds to request load (Module 7)
- How the platform measures and alerts on the readiness-to-traffic gap (Module 6)