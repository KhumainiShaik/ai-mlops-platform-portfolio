# Decision: External Model Artifact and Metadata Contract

**Module:** 02-model-artifacts-gcs
**Status:** Accepted

## Problem

Model files baked into the Docker image cause two problems:
1. Every model change triggers a full image rebuild and slow registry push.
   A 2.4GB image takes 4+ minutes to push and 3+ minutes to roll out per pod.
2. There is no operational record of which model version is running.
   Debugging a prediction regression requires reading container logs.

## Decision

Separate the application image from the model artifact:

- The application image contains only API code (app.py, artifact_loader.py,
  requirements.txt). It is built and versioned independently of the model.
- The model artifact lives in Cloud Storage under a versioned path:
  gs://BUCKET/models/MODEL_NAME/VERSION/model.joblib
  gs://BUCKET/models/MODEL_NAME/VERSION/metadata.yaml
- An initContainer fetches the artifact at pod startup into an emptyDir volume.
- artifact_loader.py validates the SHA-256 before marking the model ready.

## Consequences

- Model rollback is a separate operation from application rollback.
  Changing MODEL_GCS_PATH and rolling out the Deployment rolls the model
  without rebuilding the image.
- A corrupted or wrong-path artifact blocks readiness. The pod never serves
  traffic from an unvalidated artifact.
- The image build time drops from minutes (with model) to seconds (without).
- The metadata.yaml is the operational record: who published it, what version,
  what checksum, what input/output shape.
