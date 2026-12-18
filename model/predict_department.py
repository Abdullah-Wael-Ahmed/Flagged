"""Shared inference for the notebook and FastAPI."""
from pathlib import Path
import re
import joblib

# Load once per Python process. Use only the team's trusted model.
model_path = Path(__file__).resolve().with_name("department_model.joblib")
pipeline = joblib.load(model_path)["pipeline"]
THRESHOLD = 0.50


def predict_department(category: str, title: str, description: str, location: str) -> dict:
    clean_desc = re.sub(r"\[Ref #\d+\]", "", description).strip()
    body = " ".join([title, clean_desc, location]).strip()
    text = category + " " + body
    probabilities = pipeline.predict_proba([text])[0]
    index = probabilities.argmax()
    confidence = float(probabilities[index])
    department = str(pipeline.classes_[index])
    if confidence < THRESHOLD:
        department = "Needs Manual Review"
    return {"department": department, "confidence": confidence}
