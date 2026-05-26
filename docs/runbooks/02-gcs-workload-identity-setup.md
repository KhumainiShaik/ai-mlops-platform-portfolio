# Module 2: GCS Access Setup Guide

## Problem
When the pod tries to fetch the model from GCS, it gets a 401 error:
```
ServiceException: 401 Anonymous caller does not have storage.objects.get access
```

This happens because the pod doesn't have credentials to access GCS.

## Solution: Workload Identity

Workload Identity allows Kubernetes Service Accounts (KSA) to impersonate Google Service Accounts (GSA).

## Prerequisites

```bash
# Set your project and cluster info
export PROJECT_ID="level-slate-494713-u5"
export CLUSTER_NAME="your-gke-cluster"
export REGION="europe-west2"
export BUCKET_NAME="ai-mlops-bucket-01"
```

## Setup Steps

### 1. Create a Google Service Account

```bash
# Create GSA for inference model serving
gcloud iam service-accounts create inference-api \
  --project=$PROJECT_ID \
  --display-name="Inference API Service Account"
```

### 2. Grant Storage Access to the GSA

```bash
# Grant the GSA permission to read objects from the bucket
gcloud storage buckets add-iam-policy-binding "gs://${BUCKET_NAME}" \
  --member="serviceAccount:inference-api@${PROJECT_ID}.iam.gserviceaccount.com" \
  --role="roles/storage.objectViewer"

# Verify the binding
gcloud storage buckets get-iam-policy "gs://${BUCKET_NAME}"
```

### 3. Enable Workload Identity on the GKE Cluster

```bash
# Check if Workload Identity is enabled
gcloud container clusters describe $CLUSTER_NAME \
  --region=$REGION \
  --format='value(workloadIdentityConfig.workloadPool)'

# If not enabled, enable it:
gcloud container clusters update $CLUSTER_NAME \
  --region=$REGION \
  --workload-pool="${PROJECT_ID}.svc.id.goog"
```

### 4. Bind KSA to GSA

```bash
# Allow the Kubernetes Service Account to impersonate the Google Service Account
gcloud iam service-accounts add-iam-policy-binding \
  "inference-api@${PROJECT_ID}.iam.gserviceaccount.com" \
  --role="roles/iam.workloadIdentityUser" \
  --member="serviceAccount:${PROJECT_ID}.svc.id.goog[ai-demo/inference-api-ksa]"
```

### 5. Deploy the Updated Manifest

```bash
# The deployment.yaml already has the correct configuration:
# - ServiceAccount with Workload Identity annotation
# - Pod using the KSA (serviceAccountName: inference-api-ksa)

kubectl apply -f platform/k8s/02-model-artifacts-gcs/deployment-gcs.yaml
kubectl apply -f platform/k8s/02-model-artifacts-gcs/service.yaml
```

### 6. Verify the Setup

```bash
# Wait for pod to start
kubectl get pod -n ai-demo -w

# Check pod events for errors
kubectl describe pod inference-api -n ai-demo

# Check logs from initContainer
kubectl logs -n ai-demo -l app=inference-api --all-containers=true -f
```

## Troubleshooting

### Pod stuck in "Init:0/1"

The initContainer is still running. This is normal while the model is being fetched.

```bash
# Check initContainer logs
kubectl logs -n ai-demo -l app=inference-api -c fetch-model -f
```

### Still getting 401 error after setup

**Check 1**: Verify the Workload Identity binding is correct

```bash
# List service accounts and their annotations
kubectl get serviceaccount -n ai-demo inference-api-ksa -o yaml | grep iam.gke.io

# Expected output:
#   iam.gke.io/gcp-service-account: inference-api@PROJECT_ID.iam.gserviceaccount.com
```

**Check 2**: Verify the GSA has the role binding

```bash
gcloud iam service-accounts get-iam-policy \
  inference-api@${PROJECT_ID}.iam.gserviceaccount.com

# Should show: roles/iam.workloadIdentityUser on the KSA
```

**Check 3**: Verify the bucket policy

```bash
gcloud storage buckets get-iam-policy "gs://${BUCKET_NAME}" | grep inference-api

# Should show: roles/storage.objectViewer for the GSA
```

**Check 4**: Verify the model artifacts exist in GCS

```bash
# List the bucket contents
gsutil ls -r "gs://${BUCKET_NAME}/models/"

# Should show:
#   gs://ai-mlops-bucket-01/models/text-classifier/v1/model.joblib
#   gs://ai-mlops-bucket-01/models/text-classifier/v1/metadata.yaml
```

**Check 5**: Test gsutil from the pod

```bash
# Enter the pod and test gsutil directly
kubectl exec -it -n ai-demo $(kubectl get pod -n ai-demo -l app=inference-api -o jsonpath='{.items[0].metadata.name}') -- /bin/bash

# Inside pod, test gsutil
gsutil ls gs://ai-mlops-bucket-01/
gsutil cp gs://ai-mlops-bucket-01/models/text-classifier/v1/model.joblib /tmp/test.joblib
```

## Quick Verification Checklist

```bash
# ✓ GSA exists
gcloud iam service-accounts describe inference-api@${PROJECT_ID}.iam.gserviceaccount.com

# ✓ GSA has objectViewer role on bucket
gcloud storage buckets get-iam-policy gs://${BUCKET_NAME} | grep inference-api

# ✓ Cluster has Workload Identity enabled
gcloud container clusters describe $CLUSTER_NAME --region=$REGION \
  --format='value(workloadIdentityConfig.workloadPool)'

# ✓ KSA has workloadIdentityUser role on GSA
gcloud iam service-accounts get-iam-policy \
  inference-api@${PROJECT_ID}.iam.gserviceaccount.com | grep ai-demo/inference-api-ksa

# ✓ Model artifacts in GCS
gsutil ls gs://${BUCKET_NAME}/models/text-classifier/v1/

# ✓ Pod is ready
kubectl get pod -n ai-demo -l app=inference-api
```

## Environment Variables in Deployment

The deployment uses:
- `MODEL_BUCKET=ai-mlops-bucket-01` - GCS bucket name
- `MODEL_GCS_PATH=models/text-classifier/v1` - Path within bucket
- `MODELS_DIR=/models` - Mount point in pod
- `SERVING_IMAGE_VERSION=2.0.0` - Version label

The initContainer fetches:
- `gs://ai-mlops-bucket-01/models/text-classifier/v1/model.joblib`
- `gs://ai-mlops-bucket-01/models/text-classifier/v1/metadata.yaml`

These are mounted to `/models` for the main inference container to read.

## Summary

After following these steps:
1. Pod will have credentials via Workload Identity
2. initContainer will fetch model from GCS
3. Main container will start inference service
4. Pod will become Ready
5. Service will route traffic to Ready pods
