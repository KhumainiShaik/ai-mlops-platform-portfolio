"""
Module 2: External Model Artifact and Metadata Contract

Validates the model artifact before it is loaded into the serving process.

Responsibilities:
  1. Read and parse metadata.yaml
  2. Verify the artifact file exists at the expected path
  3. Compute SHA-256 of the artifact and compare against metadata
  4. Load the model using joblib
  5. Return a validated ModelArtifact ready for use

The serving process (app.py) calls load_artifact() inside the background
model-loading thread. If any step fails, an exception is raised, model_ready
stays False, and /readyz continues to return 503.

Environment variables consumed:
    MODELS_DIR             - directory where initContainer placed the files (default: /models)
    SERVING_IMAGE_VERSION  - serving image version (optional, validates min_serving_image_version)
"""

import hashlib
import logging
import os
import pathlib
import re
from dataclasses import dataclass
from typing import Any

import joblib
import yaml

log = logging.getLogger("artifact-loader")

# SHA-256 placeholder used during local development.
# When metadata.yaml contains this value, checksum validation is skipped.
# Run create_fake_model.py to replace it with the real hash before production.
_PLACEHOLDER_SHA256 = "REPLACE_WITH_ACTUAL_SHA256"
_VERSION_RE = re.compile(r"^\s*(\d+)(?:\.(\d+))?(?:\.(\d+))?")

# Data types
@dataclass
class ModelMetadata:
    model_name: str
    model_version: str
    framework: str
    artifact: str
    sha256: str
    created_by: str
    created_at: str
    min_serving_image_version: str
    input_contract: dict
    output_contract: dict
    raw: dict  # full parsed YAML for downstream use

@dataclass
class ModelArtifact:
    metadata: ModelMetadata
    model: Any           # the loaded sklearn / joblib object
    artifact_path: str   # absolute path to the loaded file


# Internal helpers
def _sha256_file(path: pathlib.Path) -> str:
    """Compute SHA-256 of a file in streaming chunks to handle large models."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _parse_metadata(metadata_path: pathlib.Path) -> ModelMetadata:
    """
    Read and parse metadata.yaml. Raises if required fields are missing.
    Does not validate the artifact file — that is done separately.
    """
    if not metadata_path.exists():
        raise FileNotFoundError(
            f"metadata.yaml not found at {metadata_path}. "
            "The initContainer may have failed or the MODELS_DIR is wrong."
        )

    try:
        raw = yaml.safe_load(metadata_path.read_text())
    except yaml.YAMLError as exc:
        raise ValueError(f"metadata.yaml is not valid YAML: {exc}") from exc

    if not isinstance(raw, dict):
        raise ValueError(f"metadata.yaml must be a YAML mapping, got: {type(raw)}")

    required = ["model_name", "model_version", "framework", "artifact", "sha256"]
    missing = [k for k in required if k not in raw]
    if missing:
        raise ValueError(f"metadata.yaml is missing required fields: {missing}")

    return ModelMetadata(
        model_name=raw["model_name"],
        model_version=raw["model_version"],
        framework=raw["framework"],
        artifact=raw["artifact"],
        sha256=raw["sha256"],
        created_by=raw.get("created_by", "unknown"),
        created_at=raw.get("created_at", "unknown"),
        min_serving_image_version=raw.get("min_serving_image_version", "0.0.0"),
        input_contract=raw.get("input_contract", {}),
        output_contract=raw.get("output_contract", {}),
        raw=raw,
    )


def _validate_checksum(artifact_path: pathlib.Path, expected_sha256: str) -> str:
    """
    Compute actual SHA-256 and compare to expected.
    Returns the actual hash on success.
    Raises ValueError on mismatch.
    Skips validation if expected is the development placeholder.
    """
    if expected_sha256 == _PLACEHOLDER_SHA256:
        actual = _sha256_file(artifact_path)
        log.warning(
            "Checksum validation skipped: metadata.yaml contains placeholder sha256. "
            "Run create_fake_model.py to populate the real hash. "
            "Actual SHA-256: %s",
            actual,
        )
        return actual

    log.info("Computing SHA-256 for %s ...", artifact_path)
    actual = _sha256_file(artifact_path)

    if actual != expected_sha256:
        raise ValueError(
            f"Checksum mismatch for {artifact_path.name}:\n"
            f"  expected: {expected_sha256}\n"
            f"  actual:   {actual}\n"
            "The artifact may be corrupted or the wrong file is at this path. "
            "Update metadata.yaml sha256 or re-upload the correct artifact."
        )

    log.info("Checksum validated: %s", actual)
    return actual


def _parse_version(version: str) -> tuple[int, int, int]:
    match = _VERSION_RE.match(version or "")
    if not match:
        raise ValueError(f"Invalid version string: '{version}'")
    parts = [int(p) if p is not None else 0 for p in match.groups()]
    return parts[0], parts[1], parts[2]


def _enforce_min_serving_version(min_required: str, current: str) -> None:
    if not min_required:
        return
    required_version = _parse_version(min_required)
    current_version = _parse_version(current)
    if current_version < required_version:
        raise ValueError(
            "Serving image version is too old for this artifact:\n"
            f"  required: {min_required}\n"
            f"  current:  {current}"
        )


# Public API


def load_artifact(
    models_dir: str | None = None,
    serving_image_version: str | None = None,
) -> ModelArtifact:
    """
    Load and validate a model artifact from the models directory.

    Steps:
      1. Resolve models_dir from argument or MODELS_DIR env var
      2. Parse metadata.yaml
      3. Locate the artifact file
      4. Validate SHA-256 checksum
      5. Load model with joblib
      6. Return ModelArtifact

    Raises:
      FileNotFoundError  — metadata.yaml or artifact file is missing
      ValueError         — checksum mismatch, bad YAML, missing fields
      Exception          — joblib load failure (corrupt file, version mismatch)

    All exceptions propagate to the caller (app.py load_model thread),
    which keeps model_ready = False so /readyz returns 503.
    """
    resolved_dir = pathlib.Path(
        models_dir or os.getenv("MODELS_DIR", "/models")
    )
    resolved_serving_version = (
        serving_image_version or os.getenv("SERVING_IMAGE_VERSION")
    )

    log.info("Loading artifact from: %s", resolved_dir)

    # Step 1: Parse metadata
    metadata_path = resolved_dir / "metadata.yaml"
    metadata = _parse_metadata(metadata_path)
    log.info(
        "Metadata parsed: model=%s version=%s framework=%s",
        metadata.model_name,
        metadata.model_version,
        metadata.framework,
    )

    if resolved_serving_version:
        _enforce_min_serving_version(
            metadata.min_serving_image_version,
            resolved_serving_version,
        )

    # Step 2: Locate artifact
    artifact_path = resolved_dir / metadata.artifact
    if not artifact_path.exists():
        raise FileNotFoundError(
            f"Artifact file not found: {artifact_path}\n"
            f"metadata.artifact = '{metadata.artifact}'\n"
            "The initContainer may have failed to copy the file."
        )
    log.info("Artifact located: %s (%d bytes)", artifact_path, artifact_path.stat().st_size)

    # Step 3: Validate checksum
    _validate_checksum(artifact_path, metadata.sha256)

    # Step 4: Load model
    log.info("Loading model with joblib...")
    try:
        model = joblib.load(artifact_path)
    except Exception as exc:
        raise RuntimeError(
            f"joblib failed to load {artifact_path}: {exc}\n"
            "The artifact may be corrupted, incompatible with this Python/sklearn version, "
            "or not a joblib file."
        ) from exc

    log.info("Model loaded successfully: %s", type(model).__name__)

    return ModelArtifact(
        metadata=metadata,
        model=model,
        artifact_path=str(artifact_path),
    )