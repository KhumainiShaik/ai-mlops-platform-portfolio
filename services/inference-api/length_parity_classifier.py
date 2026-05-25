"""
Length-parity text classifier used by the sample model artifact.
"""

import numpy as np
from sklearn.base import BaseEstimator, ClassifierMixin


class LengthParityClassifier(BaseEstimator, ClassifierMixin):
    """
    Classifies text by character count parity.
    Even length -> positive (confidence 0.82)
    Odd length  -> neutral  (confidence 0.74)

    Implements the sklearn estimator interface so it works with
    joblib serialisation, sklearn Pipelines, and any standard
    inference wrapper that calls .predict() or .predict_proba().
    """

    def __init__(self, version: str = "v1"):
        self.version = version
        self.classes_ = np.array(["neutral", "positive"])

    def fit(self, X, y=None):
        # Stateless: no training required
        return self

    def predict(self, X):
        return [
            "positive" if len(str(text)) % 2 == 0 else "neutral"
            for text in X
        ]

    def predict_proba(self, X):
        results = []
        for text in X:
            if len(str(text)) % 2 == 0:
                results.append([0.18, 0.82])  # [neutral, positive]
            else:
                results.append([0.74, 0.26])  # [neutral, positive]
        return np.array(results)
