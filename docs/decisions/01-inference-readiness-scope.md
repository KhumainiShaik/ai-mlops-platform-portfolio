# Inference Service Contract On Kubernetes - project scope
Problem: A product team has converted a model notebook into an HTTP endpoint and asks the platform team to run it safely on Kubernetes. The service starts quickly, but the model is not ready immediately. The first project creates the runtime contract that prevents Kubernetes from sending traffic before the model is loaded.
Target state: A containerized FastAPI service that proves liveness, readiness, prediction behavior, metrics, local Docker runtime, local Kubernetes deployment, negative readiness behavior, and GitHub evidence.
