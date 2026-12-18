"""Run from the repository root with the API running on port 8000."""
import json
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import joblib
import numpy as np
import pandas as pd

url = "http://127.0.0.1:8000/api/official/suggest-department"


def post(issue):
    request = Request(url, data=json.dumps(issue).encode(),
                      headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=10) as response:
        return json.load(response)


def verify():
    data = pd.read_csv("flagged_issues (1).csv")
    issues = data[data.assigned_department.isna()]
    results = pd.read_csv("predicted_unassigned.csv")
    assert len(results) == len(issues) == 3397
    assert results.id.is_unique and results.id.tolist() == issues.id.tolist()
    model = joblib.load("department_model.joblib")["pipeline"]
    clean = issues.description.str.replace(r"\[Ref #\d+\]", "", regex=True).str.strip()
    texts = issues.category + " " + (issues.title + " " + clean + " " + issues.location).str.strip()
    scores = model.predict_proba(texts)
    expected = np.where(scores.max(axis=1) < 0.5, "Needs Manual Review",
                        model.classes_[scores.argmax(axis=1)])
    assert (results.predicted_department == expected).all()
    np.testing.assert_allclose(results.confidence, scores.max(axis=1), atol=1e-8, rtol=0)
    print("PASS: all 3,397 IDs, departments and scores")
    fields = ["category", "title", "description", "location"]
    for i in results.drop_duplicates("predicted_department").index:
        issue = issues.iloc[i][fields].to_dict()
        answer = post(issue)
        assert answer["department"] == expected[i]
        assert abs(answer["confidence"] - results.confidence[i]) < 1e-8
        assert post(dict(issue, description=issue["description"] + " [Ref #123]")) == answer
    for invalid in [{}, dict(issue, title="   "), dict(issue, location=None)]:
        try:
            post(invalid)
        except HTTPError as exc:
            assert exc.code == 422
        else:
            raise AssertionError("Invalid request accepted")
    print("PASS: API examples, reference cleanup and invalid inputs")


if __name__ == "__main__":
    verify()
