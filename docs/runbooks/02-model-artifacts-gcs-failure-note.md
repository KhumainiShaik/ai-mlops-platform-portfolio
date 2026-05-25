# Failure Note: External Model Artifact and Metadata Contract

**Module:** 02-model-artifacts-gcs
**Failure drill:** Corrupt the checksum in metadata.yaml

## Injected failure

Edit `models/text-classifier/v1/metadata.yaml` and change the sha256 to a wrong value:

```bash
# Save the original first
grep sha256 models/text-classifier/v1/metadata.yaml > /tmp/original-sha256.txt

# Inject wrong checksum
sed -i 's/sha256: .*/sha256: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/' \
  models/text-classifier/v1/metadata.yaml

# For Kubernetes: rebuild and redeploy (or update the hostPath source)
# The pod will restart and the initContainer will copy the bad metadata.yaml
kubectl rollout restart deployment/inference-api -n ai-demo