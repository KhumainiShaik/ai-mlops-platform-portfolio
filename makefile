# Makefile for Module 2: External Model Artifact and Metadata Contract
# Extends the Module 1 Makefile targets.

IMAGE_NAME   := ai-inference-api
IMAGE_TAG    := 2.0.0
NAMESPACE    := ai-demo
MODEL_DIR    := models/text-classifier/v1
GCS_BUCKET   := YOUR_BUCKET_NAME
GCS_PATH     := models/text-classifier/v1

# HOST_PATH: Set this to your absolute path for the models directory.
# On macOS/Linux: /Users/.../ai-mlops-platform-portfolio/models/text-classifier/v1
# On Windows: C:\Users\...\ai-mlops-platform-portfolio\models\text-classifier\v1 (or use WSL path)
# Default: current working directory
HOST_PATH    ?= $(shell pwd)/$(MODEL_DIR)

.PHONY: help model install test build run-local run-docker k8s-local k8s-gcs \
        k8s-forward k8s-delete k8s-drill k8s-recover upload-gcs clean

help:
	@echo ""
	@echo "  make model          Generate fake model.joblib and update metadata.yaml sha256"
	@echo "  make install        Install Python dependencies"
	@echo "  make build          Build lean Docker image (no model files)"
	@echo "  make run-local      Run with local /models mount (Docker)"
	@echo "  make run-docker     Alias for run-local"
	@echo "  make k8s-local      Deploy to local Kubernetes using hostPath"
	@echo "  make k8s-gcs        Deploy to GKE using GCS initContainer"
	@echo "  make k8s-forward    Port-forward Service to localhost:8080"
	@echo "  make k8s-drill      Inject wrong sha256 → confirm /readyz stays 503"
	@echo "  make k8s-recover    Restore correct sha256 and rollout"
	@echo "  make upload-gcs     Upload model files to GCS bucket"
	@echo "  make k8s-delete     Delete all Module 2 resources"
	@echo "  make clean          Remove build artefacts"
	@echo ""
	@echo "WINDOWS USAGE:"
	@echo "  make k8s-local HOST_PATH='C:\Users\...\models\text-classifier\v1'"
	@echo "  or use WSL path:"
	@echo "  make k8s-local HOST_PATH='/mnt/c/Users/.../models/text-classifier/v1'"
	@echo ""

model:
	python3 scripts/create_fake_model.py

install:
	pip3 install --no-cache-dir -r services/inference-api/requirements.txt


build:
	docker build -t $(IMAGE_NAME):$(IMAGE_TAG) services/inference-api/
	@echo ""
	@echo "Verify no model files in image:"
	@docker run --rm $(IMAGE_NAME):$(IMAGE_TAG) sh -c \
	  'if find / -name "*.joblib" -print -quit 2>/dev/null | grep -q .; then \
	     echo "WARNING: model files found in image"; \
	   else \
	     echo "OK: no model files in image"; \
	   fi'

run-local: build
	@echo "Running with local /models directory: $(MODEL_DIR)"
	docker run --rm -p 8080:8080 \
	  -e MODELS_DIR=/models \
	  -e SERVING_IMAGE_VERSION=$(IMAGE_TAG) \
	  -v $(shell pwd)/$(MODEL_DIR):/models:ro \
	  $(IMAGE_NAME):$(IMAGE_TAG)

run-docker: run-local

k8s-local: model build
	@echo "Using HOST_PATH: $(HOST_PATH)"
	sed 's|{{HOST_PATH}}|$(HOST_PATH)|g' kind-config.yaml > /tmp/kind-config-gen.yaml
	kind create cluster --config /tmp/kind-config-gen.yaml --name ai-mlops || true
	kind load docker-image $(IMAGE_NAME):$(IMAGE_TAG) --name ai-mlops
	kubectl apply -f platform/k8s/02-model-artifacts-gcs/deployment-local.yaml
	kubectl apply -f platform/k8s/02-model-artifacts-gcs/service.yaml
	kubectl rollout status deployment/inference-api -n $(NAMESPACE)

k8s-gcs:
	@echo "Ensure MODEL_BUCKET is set in deployment-gcs.yaml and image is pushed to Artifact Registry"
	kubectl apply -f platform/k8s/02-model-artifacts-gcs/deployment-gcs.yaml
	kubectl apply -f platform/k8s/02-model-artifacts-gcs/service.yaml
	kubectl rollout status deployment/inference-api -n $(NAMESPACE)

k8s-forward:
	kubectl port-forward svc/inference-api -n $(NAMESPACE) 8080:8080

k8s-drill:
	@echo "Injecting wrong sha256 into metadata.yaml..."
	cp $(MODEL_DIR)/metadata.yaml /tmp/metadata-backup.yaml
	sed -i 's/sha256: .*/sha256: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/' \
	  $(MODEL_DIR)/metadata.yaml
	kubectl rollout restart deployment/inference-api -n $(NAMESPACE)
	@echo "Watch: /healthz should stay 200, /readyz should stay 503"

k8s-recover:
	@echo "Restoring original metadata.yaml..."
	cp /tmp/metadata-backup.yaml $(MODEL_DIR)/metadata.yaml
	kubectl rollout restart deployment/inference-api -n $(NAMESPACE)
	kubectl rollout status deployment/inference-api -n $(NAMESPACE)

upload-gcs:
	gsutil cp $(MODEL_DIR)/model.joblib gs://$(GCS_BUCKET)/$(GCS_PATH)/model.joblib
	gsutil cp $(MODEL_DIR)/metadata.yaml gs://$(GCS_BUCKET)/$(GCS_PATH)/metadata.yaml
	@echo "Uploaded to gs://$(GCS_BUCKET)/$(GCS_PATH)/"
	gsutil ls -lh gs://$(GCS_BUCKET)/$(GCS_PATH)/

k8s-delete:
	kubectl delete -f platform/k8s/02-model-artifacts-gcs/ --ignore-not-found=true
