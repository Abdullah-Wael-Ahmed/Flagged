from fastapi import FastAPI
from pydantic import BaseModel, ConfigDict, Field
from predict_department import predict_department

app = FastAPI(title="Flagged Department Suggestions")


class Issue(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    category: str = Field(min_length=1)
    title: str = Field(min_length=1)
    description: str = Field(min_length=1)
    location: str = Field(min_length=1)


@app.post("/api/official/suggest-department")
def suggest_department(issue: Issue):
    return predict_department(issue.category, issue.title, issue.description, issue.location)
