"""
pytest test_api.py
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import models
from main import app, get_db

# --- In-memory БД для тестов (StaticPool — одно соединение на все сессии) ---
TEST_DATABASE_URL = "sqlite:///:memory:"
engine = create_engine(
    TEST_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


@pytest.fixture(autouse=True)
def setup_db():
    models.Base.metadata.create_all(bind=engine)
    yield
    models.Base.metadata.drop_all(bind=engine)


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = override_get_db
client = TestClient(app)


# --- Хелпер: создать эксперимент ---
def create_experiment(name="test_exp", status="draft", changes=None):
    if changes is None:
        changes = [
            {
                "selector": "#btn",
                "element_type": "button",
                "element_text": "Click",
                "change_type": "text",
                "value_a": "Buy",
                "value_b": "Buy now",
            }
        ]
    return client.post(
        "/experiments",
        json={
            "name": name,
            "algorithm": "epsilon_greedy",
            "expected_cr": 10.0,
            "status": status,
            "changes": changes,
        },
    )


# ──────────────────────────────────────────────
# GET /experiments
# ──────────────────────────────────────────────

class TestListExperiments:
    def test_empty_list(self):
        r = client.get("/experiments")
        assert r.status_code == 200
        assert r.json() == []

    def test_returns_created(self):
        create_experiment("exp_a")
        create_experiment("exp_b")
        r = client.get("/experiments")
        assert r.status_code == 200
        names = [e["name"] for e in r.json()]
        assert "exp_a" in names
        assert "exp_b" in names


# ──────────────────────────────────────────────
# POST /experiments
# ──────────────────────────────────────────────

class TestCreateExperiment:
    def test_success(self):
        r = create_experiment("my_test")
        assert r.status_code == 200
        data = r.json()
        assert data["name"] == "my_test"
        assert data["status"] == "draft"
        assert data["algorithm"] == "epsilon_greedy"
        assert data["expected_cr"] == 10.0
        assert "id" in data

    def test_duplicate_name_fails(self):
        create_experiment("dup_exp")
        r = create_experiment("dup_exp")
        assert r.status_code == 409

    def test_active_status(self):
        r = create_experiment("active_exp", status="active")
        assert r.status_code == 200
        assert r.json()["status"] == "active"

    def test_multiple_changes(self):
        changes = [
            {"selector": "#h1", "element_type": "h1", "element_text": "Hello",
             "change_type": "text", "value_a": "Hello", "value_b": "Hi"},
            {"selector": ".cta", "element_type": "button", "element_text": "Go",
             "change_type": "text", "value_a": "Go", "value_b": "Start"},
        ]
        r = create_experiment("multi_change", changes=changes)
        assert r.status_code == 200


# ──────────────────────────────────────────────
# DELETE /experiments/{id}
# ──────────────────────────────────────────────

class TestDeleteExperiment:
    def test_delete_existing(self):
        exp_id = create_experiment("to_delete").json()["id"]
        r = client.delete(f"/experiments/{exp_id}")
        assert r.status_code == 200
        assert r.json()["status"] == "deleted"

    def test_deleted_not_in_list(self):
        exp_id = create_experiment("gone").json()["id"]
        client.delete(f"/experiments/{exp_id}")
        ids = [e["id"] for e in client.get("/experiments").json()]
        assert exp_id not in ids

    def test_delete_nonexistent(self):
        r = client.delete("/experiments/99999")
        assert r.status_code == 200  # endpoint возвращает 200 даже если не найден


# ──────────────────────────────────────────────
# PUT /experiments/{id}/status
# ──────────────────────────────────────────────

class TestUpdateStatus:
    def test_update_to_active(self):
        exp_id = create_experiment("status_test").json()["id"]
        r = client.put(f"/experiments/{exp_id}/status?status=active")
        assert r.status_code == 200
        assert r.json()["new_status"] == "active"

    def test_update_to_finished(self):
        exp_id = create_experiment("finish_test").json()["id"]
        r = client.put(f"/experiments/{exp_id}/status?status=finished")
        assert r.status_code == 200
        assert r.json()["new_status"] == "finished"

    def test_update_nonexistent(self):
        r = client.put("/experiments/99999/status?status=active")
        assert r.status_code == 404


# ──────────────────────────────────────────────
# GET /analytics
# ──────────────────────────────────────────────

class TestAnalytics:
    def test_no_events(self):
        create_experiment("analytics_exp")
        r = client.get("/analytics?experiment_name=analytics_exp")
        assert r.status_code == 200
        data = r.json()
        assert data["experiment_name"] == "analytics_exp"
        assert data["variants"]["A"]["views"] == 0
        assert data["variants"]["B"]["views"] == 0
        assert data["statistics"]["p_value"] == 1.0
        assert data["statistics"]["significant"] is False

    def test_nonexistent_experiment(self):
        r = client.get("/analytics?experiment_name=ghost_exp")
        assert r.status_code == 404

    def test_with_events(self):
        create_experiment("event_exp")
        for _ in range(3):
            client.post("/log_event", json={
                "user_id": f"user_{_}",
                "experiment_name": "event_exp",
                "variation": "A",
                "event_type": "view",
            })
        client.post("/log_event", json={
            "user_id": "user_click",
            "experiment_name": "event_exp",
            "variation": "A",
            "event_type": "click",
        })
        r = client.get("/analytics?experiment_name=event_exp")
        assert r.status_code == 200
        data = r.json()
        assert data["variants"]["A"]["views"] == 3
        assert data["variants"]["A"]["clicks"] == 1


# ──────────────────────────────────────────────
# POST /log_event
# ──────────────────────────────────────────────

class TestLogEvent:
    def test_log_view(self):
        create_experiment("log_exp")
        r = client.post("/log_event", json={
            "user_id": "u1",
            "experiment_name": "log_exp",
            "variation": "A",
            "event_type": "view",
        })
        assert r.status_code == 200
        assert r.json()["status"] == "success"
        assert "event_id" in r.json()

    def test_log_click(self):
        create_experiment("click_exp")
        r = client.post("/log_event", json={
            "user_id": "u2",
            "experiment_name": "click_exp",
            "variation": "B",
            "event_type": "click",
        })
        assert r.status_code == 200

    def test_log_nonexistent_experiment(self):
        r = client.post("/log_event", json={
            "user_id": "u3",
            "experiment_name": "ghost",
            "variation": "A",
            "event_type": "view",
        })
        assert r.status_code == 404


# ──────────────────────────────────────────────
# GET /client_config
# ──────────────────────────────────────────────

class TestClientConfig:
    def test_no_active_experiments(self):
        create_experiment("draft_only", status="draft")
        r = client.get("/client_config?url=https://example.com&user_id=u1")
        assert r.status_code == 200
        assert r.json()["active_experiments"] == []

    def test_active_experiment_in_config(self):
        create_experiment("active_cfg", status="active")
        r = client.get("/client_config?url=https://example.com&user_id=u1")
        assert r.status_code == 200
        exps = r.json()["active_experiments"]
        assert len(exps) == 1
        assert exps[0]["name"] == "active_cfg"
        assert "variant" in exps[0]
        assert "changes" in exps[0]


# ──────────────────────────────────────────────
# GET /export_csv
# ──────────────────────────────────────────────

class TestExportCsv:
    def test_csv_headers(self):
        create_experiment("csv_exp")
        r = client.get("/export_csv?experiment_name=csv_exp")
        assert r.status_code == 200
        assert "text/csv" in r.headers["content-type"]
        first_line = r.text.splitlines()[0]
        assert "ID" in first_line
        assert "Variation" in first_line

    def test_csv_nonexistent(self):
        r = client.get("/export_csv?experiment_name=ghost")
        assert r.status_code == 404
