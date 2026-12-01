import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import diagnosis_engine
from app.services.ai_service import AIService, LLMUnavailable
from tests.fakes import KeywordLLM


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:  # lifespan: table creation + 7/A seed
        yield c


@pytest.fixture
def use_llm(monkeypatch):
    """Replaces the real LLM with a deterministic fake for the analysis endpoint."""

    def install(provider):
        monkeypatch.setattr(diagnosis_engine, "AIService", lambda: AIService(provider, min_interval=0))
        return provider

    return install


def class_id(client):
    return next(c["id"] for c in client.get("/api/classes").json() if c["name"] == "7/A")


def demo_assessment(client):
    bank = client.get("/api/question-bank").json()
    a = client.post("/api/assessments", json={"class_id": class_id(client), "learning_objective": bank["learning_objectives"][0]}).json()
    demo = client.get(f"/api/assessments/{a['id']}/demo-answers").json()
    client.post("/api/answers/bulk", json={"assessment_id": a["id"], "answers": demo["answers"]})
    return a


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
    # No questions at all
    assert client.post("/api/assessments", json={"class_id": 1, "learning_objective": "x", "question_keys": []}).status_code == 400
    bad_custom = {"class_id": 1, "learning_objective": "x", "custom_questions": [{"question_text": "", "correct_answer": "1"}]}
    assert client.post("/api/assessments", json=bad_custom).status_code == 422


def test_custom_questions(client, use_llm):
    llm = use_llm(KeywordLLM())
    a = client.post("/api/assessments", json={
        "class_id": class_id(client), "subject": "Science", "topic": "Photosynthesis",
        "learning_objective": "Explain what plants need for photosynthesis.",
        "question_keys": ["FRAC_Q2_ADD_SAME"],
        "custom_questions": [{"question_text": "What gas do plants take in for photosynthesis?", "correct_answer": "Carbon dioxide"}],
    })
    assert a.status_code == 201
    a = a.json()
    assert [(q["label"], q["bank_key"]) for q in a["questions"]] == [("Q1", "FRAC_Q2_ADD_SAME"), ("Q2", "")]
    custom_q = a["questions"][1]["id"]
    students = client.get(f"/api/classes/{a['class_id']}/students").json()[:2]
    answers = [
        {"student_id": students[0]["id"], "question_id": custom_q, "answer": "carbon dioxide"},
        {"student_id": students[1]["id"], "question_id": custom_q, "answer": "Oxygen", "reasoning": "they breathe it like us, the top gas"},
    ]
    saved = client.post("/api/answers/bulk", json={"assessment_id": a["id"], "answers": answers}).json()
    assert saved["saved"] == 2

    run = client.post(f"/api/diagnosis/{a['id']}")
    assert run.status_code == 200, run.text
    prompt = llm.prompts[-1]
    assert "Photosynthesis" in prompt and "Carbon dioxide" in prompt
    diags = {d["student_id"]: d for d in client.get(f"/api/diagnosis/{a['id']}").json() if d["question_id"] == custom_q}
    assert diags[students[0]["id"]]["is_correct"] and diags[students[0]["id"]]["status"] == "no_issue_detected"
    wrong = diags[students[1]["id"]]
    assert not wrong["is_correct"] and wrong["misconception_code"] == "C1" and wrong["misconception_name"]


def test_analysis_requires_llm(client):
    a = demo_assessment(client)
    r = client.post(f"/api/diagnosis/{a['id']}")
    assert r.status_code == 503 and "LLM_PROVIDER" in r.json()["detail"]
    assert client.get(f"/api/diagnosis/{a['id']}").json() == []


def test_llm_down_keeps_previous_results(client, use_llm):
    a = demo_assessment(client)
    use_llm(KeywordLLM())
    assert client.post(f"/api/diagnosis/{a['id']}").status_code == 200
    before = client.get(f"/api/dashboard/{a['id']}").json()

    class Down(KeywordLLM):
        def complete_json(self, s, u, deadline=None):
            raise LLMUnavailable("503")

    use_llm(Down())
    from app.services.ai_service import clear_cache

    clear_cache()
    r = client.post(f"/api/diagnosis/{a['id']}")
    assert r.status_code == 503 and "previous results were kept" in r.json()["detail"]
    after = client.get(f"/api/dashboard/{a['id']}").json()
    assert after["summary"]["analyzed_students"] == before["summary"]["analyzed_students"] == 30
    assert after["categories"] == before["categories"]


def test_full_demo_flow(client, use_llm):
    llm = use_llm(KeywordLLM())
    cid = class_id(client)
    bank = client.get("/api/question-bank").json()
    assert len(bank["questions"]) == 5

    a = client.post("/api/assessments", json={"class_id": cid, "learning_objective": bank["learning_objectives"][0]})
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
    assert run["analyzed_students"] == 30 and run["analysis_mode"] == "llm"
    assert run["llm_calls"] == 5 and run["not_analyzed"] == 0 and run["categories_created"] >= 1
    assert len(llm.prompts) == 5

    diags = client.get(f"/api/diagnosis/{a['id']}").json()
    assert len(diags) == 150
    assert all(d["evidence"] and d["status"] and d["source"] == "llm" for d in diags)

    dash = client.get(f"/api/dashboard/{a['id']}").json()
    assert dash["has_results"]
    assert dash["summary"]["analyzed_students"] == 30
    cat_codes = [c["code"] for c in dash["categories"]]
    assert [d["code"] for d in dash["distribution"]] == cat_codes
    assert [g["key"] for g in dash["groups"]] == cat_codes + ["needs_info", "no_issue"]
    assert dash["recommendations"]
    assert all(r["steps"] and r["title"] for r in dash["recommendations"])
    # Correctness comes from the AI
    assert dash["summary"]["overall_success_rate"] is not None

    # Student detail
    sid = diags[0]["student_id"]
    detail = client.get(f"/api/diagnosis/{a['id']}", params={"student_id": sid}).json()
    assert len(detail) == 5 and {d["student_id"] for d in detail} == {sid}

    # Re-running the analysis does not duplicate old results or categories
    client.post(f"/api/diagnosis/{a['id']}")
    assert len(client.get(f"/api/diagnosis/{a['id']}").json()) == 150
    assert [c["code"] for c in client.get(f"/api/dashboard/{a['id']}").json()["categories"]] == cat_codes
