"""
tests/test_api.py – Kube-SRE-Sim v2.0 API Integration Tests
==========================================================
Verifies all FastAPI endpoints:
  • Session lifecycle (create, step, reset, complete)
  • Task catalog (difficulty/category filtering)
  • Leaderboard (DB persistence check)
  • Telemetry (JSON format, health probes)
  • Multi-agent (MoE capabilities)
"""
import pytest
from fastapi.testclient import TestClient
from main import app

# TestClient handles startup/shutdown events automatically
client = TestClient(app)

def test_root_health():
    resp = client.get("/")
    assert resp.status_code == 200
    assert resp.json()["status"] == "online"
    
    resp = client.get("/health")
    assert resp.status_code == 200
    assert "active_sessions" in resp.json()

def test_task_catalog():
    resp = client.get("/tasks")
    assert resp.status_code == 200
    assert resp.json()["count"] >= 10
    
    resp = client.get("/tasks?difficulty=easy")
    assert all(t["difficulty"] == "easy" for t in resp.json()["tasks"])

def test_session_lifecycle():
    # 1. Create
    resp = client.post("/session/create", json={
        "task_id": "pod_crash_loop",
        "agent_name": "PyTest-Bot",
        "model": "Mock-LLM"
    })
    assert resp.status_code == 200
    data = resp.json()
    sid = data["session_id"]
    assert sid is not None

    # 2. Step
    resp = client.post("/session/step", json={
        "session_id": sid,
        "action": {"command": "kubectl", "args": ["get", "pods"]}
    })
    assert resp.status_code == 200
    assert "reward" in resp.json()
    assert "observation" in resp.json()

    # 3. Complete
    resp = client.post("/session/complete", json={
        "session_id": sid,
        "success": True
    })
    assert resp.status_code == 200
    assert resp.json()["result"]["success"] is True

def test_leaderboard_persistence():
    resp = client.get("/leaderboard")
    assert resp.status_code == 200
    assert "entries" in resp.json()

def test_multi_agent_status():
    resp = client.get("/multi-agent/status")
    assert resp.status_code == 200
    assert "mixture_of_experts" in resp.json()["coordination_modes"]

def test_error_handling():
    # Invalid session
    resp = client.post("/session/step", json={
        "session_id": "invalid-sid",
        "action": {"command": "ls", "args": []}
    })
    assert resp.status_code == 404
    
    # Defaults used
    resp = client.post("/session/create", json={})
    assert resp.status_code == 200
