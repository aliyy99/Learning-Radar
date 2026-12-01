import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:  # lifespan: table creation + 7/A seed
        yield c


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    llm = r.json()["llm"]
    assert llm["provider"] == "none" and llm["enabled"] is False


def test_classes_seeded(client):
    classes = client.get("/api/classes").json()
    c = next(c for c in classes if c["name"] == "7/A")
    assert c["student_count"] == 30
    assert len(client.get(f"/api/classes/{c['id']}/students").json()) == 30


def test_create_class_and_student(client):
    c = client.post("/api/classes", json={"name": "7/B", "grade": 7}).json()
    s = client.post("/api/students", json={"class_id": c["id"], "name": "Test O.", "student_code": "T01"})
    assert s.status_code == 201
    dup = client.post("/api/students", json={"class_id": c["id"], "name": "X", "student_code": "T01"})
    assert dup.status_code == 409
    assert client.post("/api/students", json={"class_id": 9999, "name": "X", "student_code": "Z"}).status_code == 404


def test_validation_errors(client):
    assert client.get("/api/assessments/9999").status_code == 404
    assert client.post("/api/classes", json={"name": "", "grade": 7}).status_code == 422
    assert client.post("/api/assessments", json={"class_id": 1, "learning_objective": "x", "question_keys": ["NOPE"]}).status_code == 400


def test_full_demo_flow(client):
    class_id = next(c["id"] for c in client.get("/api/classes").json() if c["name"] == "7/A")
    bank = client.get("/api/question-bank").json()
    assert len(bank["questions"]) == 5

    a = client.post("/api/assessments", json={"class_id": class_id, "learning_objective": bank["learning_objectives"][0]})
    assert a.status_code == 201
    a = a.json()
    assert len(a["questions"]) == 5 and a["questions"][0]["label"] == "Q1"

    # Analysis without answers returns a meaningful error
    assert client.post(f"/api/diagnosis/{a['id']}").status_code == 400

    demo = client.get(f"/api/assessments/{a['id']}/demo-answers").json()
    assert demo["synthetic"] and len(demo["answers"]) == 150

    saved = client.post("/api/answers/bulk", json={"assessment_id": a["id"], "answers": demo["answers"]})
    assert saved.status_code == 200 and saved.json()["saved"] == 150

    # Saving an answer with another assessment's question is rejected
    bad = client.post("/api/answers/bulk", json={"assessment_id": a["id"], "answers": [{"student_id": 1, "question_id": 99999, "answer": "1"}]})
    assert bad.status_code == 400

    run = client.post(f"/api/diagnosis/{a['id']}").json()
    assert run["analyzed_students"] == 30 and run["analysis_mode"] == "rule_based"

    diags = client.get(f"/api/diagnosis/{a['id']}").json()
    assert len(diags) == 150
    assert all(d["evidence"] and d["status"] for d in diags)

    dash = client.get(f"/api/dashboard/{a['id']}").json()
    assert dash["has_results"]
    assert dash["summary"]["analyzed_students"] == 30
    assert dash["summary"]["no_issue_students"] == 10
    groups = {g["key"]: g["count"] for g in dash["groups"]}
    assert groups["addition"] == 8 and groups["comparison"] == 7 and groups["magnitude"] == 5
    assert len(dash["recommendations"]) >= 4
    assert all(r["steps"] and r["materials"] for r in dash["recommendations"])

    # Student detail
    sid = diags[0]["student_id"]
    detail = client.get(f"/api/diagnosis/{a['id']}", params={"student_id": sid}).json()
    assert len(detail) == 5 and {d["student_id"] for d in detail} == {sid}

    # Re-running the analysis does not duplicate old results
    client.post(f"/api/diagnosis/{a['id']}")
    assert len(client.get(f"/api/diagnosis/{a['id']}").json()) == 150
