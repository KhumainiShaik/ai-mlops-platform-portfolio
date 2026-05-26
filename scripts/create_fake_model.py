#!/usr/bin/env python3
"""
Generates a deterministic fake sklearn classifier and saves it as model.joblib.
Prints the SHA-256 so it can be pasted into metadata.yaml.

Usage:
    python scripts/create_fake_model.py

Output:
    models/text-classifier/v1/model.joblib  (created or overwritten)
    SHA-256 printed to stdout

The model behaviour matches Module 1's SimulatedTextClassifier:
  even-length text → "positive" (confidence 0.82)
  odd-length  text → "neutral"  (confidence 0.74)

This is a platform engineering module. The classifier is intentionally trivial.
Replace this script with one that exports a real model (e.g. from MLflow,
a training run output, or a pre-trained HuggingFace model) for production use.
"""

import hashlib
import pathlib
import sys

import joblib


# Output paths

REPO_ROOT = pathlib.Path(__file__).parent.parent
SERVICE_DIR = REPO_ROOT / "services" / "inference-api"
sys.path.insert(0, str(SERVICE_DIR))

from length_parity_classifier import LengthParityClassifier
OUTPUT_DIR = REPO_ROOT / "models" / "text-classifier" / "v1"
OUTPUT_PATH = OUTPUT_DIR / "model.joblib"
METADATA_PATH = OUTPUT_DIR / "metadata.yaml"


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def update_metadata_sha256(metadata_path: pathlib.Path, sha256: str) -> None:
    """Replace the sha256 placeholder in metadata.yaml with the real value."""
    text = metadata_path.read_text()
    if "REPLACE_WITH_ACTUAL_SHA256" in text:
        text = text.replace("REPLACE_WITH_ACTUAL_SHA256", sha256)
        metadata_path.write_text(text)
        print(f"Updated {metadata_path} with sha256: {sha256}")
    else:
        print(f"metadata.yaml already has a sha256 value — not overwriting.")
        print(f"To reset: replace the sha256 line with 'REPLACE_WITH_ACTUAL_SHA256'")


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # Create and fit (stateless — fit is a no-op)
    clf = LengthParityClassifier(version="v1")
    clf.fit([])  # no-op

    # Verify the classifier works before saving
    test_cases = [
        ("hi", "positive"),         # length 2 — even
        ("hey", "neutral"),          # length 3 — odd
        ("hello", "neutral"),        # length 5 — odd
        ("planet", "positive"),      # length 6 — even
    ]
    for text, expected in test_cases:
        prediction = clf.predict([text])[0]
        assert prediction == expected, (
            f"Classifier sanity check failed: predict('{text}') = '{prediction}', expected '{expected}'"
        )
    print("Classifier sanity checks passed.")

    # Save
    joblib.dump(clf, OUTPUT_PATH, compress=3)
    print(f"Model saved: {OUTPUT_PATH}")
    print(f"File size:   {OUTPUT_PATH.stat().st_size:,} bytes")

    # Compute and display checksum
    sha256 = sha256_file(OUTPUT_PATH)
    print(f"SHA-256:     {sha256}")

    # Auto-update metadata.yaml if it has the placeholder
    if METADATA_PATH.exists():
        update_metadata_sha256(METADATA_PATH, sha256)
    else:
        print(f"metadata.yaml not found at {METADATA_PATH}")
        print(f"Add this line manually:\n  sha256: {sha256}")

    print("\nDone. Next steps:")
    print(
        "  1. Verify: python -c \"import sys; sys.path.insert(0, 'services/inference-api'); "
        f"import length_parity_classifier; import joblib; m = joblib.load('{OUTPUT_PATH}'); "
        "print(m.predict(['hello world']))\""
    )
    print(f"  2. For GCS: gsutil cp {OUTPUT_PATH} gs://YOUR_BUCKET/models/text-classifier/v1/model.joblib")
    print(f"             gsutil cp {METADATA_PATH} gs://YOUR_BUCKET/models/text-classifier/v1/metadata.yaml")


if __name__ == "__main__":
    main()