# Failure Note: Inference Service Runtime Contract

**Module:** 01-inference-readiness
**Failure drill:** MODEL_WARMUP_SECONDS=120

## Injected failure

Changed `MODEL_WARMUP_SECONDS` from `20` to `120` in the Deployment env and rolled out.

```bash
kubectl set env deployment/inference-api MODEL_WARMUP_SECONDS=120 -n ai-demo
kubectl rollout restart deployment/inference-api -n ai-demo