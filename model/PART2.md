# Flagged | Part 2

Copy these files into the repository root alongside the team's trusted department_model.joblib and flagged_issues (1).csv. The helper uses the same feature order and reference cleanup as step3_modeling.ipynb.

## Local demo

Use Python 3.12. In the repository root run

```sh
python -m pip install -r requirements-part2.txt
python -m uvicorn api_example:app --reload
```

Open http://127.0.0.1:8000/docs and select POST /api/official/suggest-department. Click Try it out and Execute with this example.

```json
{"category":"Network","title":"WiFi problem","description":"I cannot connect to WiFi","location":"Building A"}
```

Expected result with the supplied model

```json
{"department":"Needs Manual Review","confidence":0.4395851943617583}
```

The helper loads the model once per process. It returns the highest predicted probability and suggests a department at or above 0.50. Lower scores trigger manual review. The endpoint only suggests a department and does not update a database.

## Reproduce the export

Run `python -m jupyter notebook` in a second terminal. Open predict_unassigned.ipynb and run all cells. The notebook checks the expected 3,397 rows for this dataset version and regenerates predicted_unassigned.csv. Join on id for the original issue details. The export omits author names and notes.

| Outcome | Issues |
| --- | ---: |
| IT | 1,085 |
| Campus Services | 683 |
| Academic Affairs | 650 |
| Facilities | 629 |
| Student Affairs | 29 |
| Needs Manual Review | 321 |
| Total | 3,397 |

These counts measure suggestions. Accuracy cannot be computed on unlabeled issues. Part 1 reported low Student Affairs F1 (0.03), so review suggestions before operational use.

## Verify the submission

With Uvicorn running on port 8000, run `python verify_part2.py` from a second terminal in this directory. The script compares all exported IDs, predictions and scores to the original model. It also checks one API example per outcome, reference removal, and rejection of missing, blank and null inputs. Expect two PASS lines.
