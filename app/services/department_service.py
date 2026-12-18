"""In-process department suggestion inference backed by the trained scikit-learn pipeline."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import re
from typing import Any

import joblib

MODEL_PATH = Path(__file__).resolve().parents[2] / "model" / "department_model.joblib"
CONFIDENCE_THRESHOLD = 0.50
MANUAL_REVIEW_LABEL = "Needs Manual Review"
_REF_PATTERN = re.compile(r"\[Ref #\d+\]")


@lru_cache(maxsize=1)
def load_department_pipeline() -> Any:
    """Load the trusted serialized scikit-learn pipeline once per Python process."""
    return joblib.load(MODEL_PATH)["pipeline"]


def suggest_department(
    *,
    category: str,
    title: str,
    description: str,
    location: str,
) -> dict[str, str | float]:
    """Predict the best department and confidence score without mutating application state."""
    pipeline = load_department_pipeline()
    clean_desc = _REF_PATTERN.sub("", description).strip()
    body = " ".join([title, clean_desc, location]).strip()
    text = f"{category} {body}"

    probabilities = pipeline.predict_proba([text])[0]
    best_index = int(probabilities.argmax())
    confidence = float(probabilities[best_index])
    department = str(pipeline.classes_[best_index])
    if confidence < CONFIDENCE_THRESHOLD:
        department = MANUAL_REVIEW_LABEL
    return {"department": department, "confidence": confidence}
