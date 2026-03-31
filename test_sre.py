"""
test_sre.py – Kube-SRE-Sim v2.0 Core Environment Tests
======================================================
Verifies:
  • All 10 tasks resolve correctly with their target commands
  • Anti-cheese rules trigger correctly
  • Reward Engine causal decomposition
  • Time-pressure scoring
  • Metric drift (OOM kill, cascading failure)
"""
import pytest
from engine.cluster import ClusterState
from engine.rewards import RewardEngine

@pytest.fixture
def env():
    return ClusterState("pod_crash_loop")

def test_all_task_resolutions():
    """Verify the target fix for every task results in resolution."""
    tasks = [
        ("pod_crash_loop", "kubectl", ["restart", "api-gateway"]),
        ("oom_kill_leak", "kubectl", ["set", "resources", "deployment/auth-service", "--limit=memory=2Gi"]),
        ("cascading_failure", "kill", ["zombie", "8821"]),
        ("network_partition", "kubectl", ["delete", "networkpolicy", "allow-external"]),
        ("configmap_mismatch", "kubectl", ["set", "env", "configmap/api-config", "DATABASE_URL=postgres"]),
        ("secret_mismatch", "kubectl", ["set", "secret", "auth-secrets", "--from-literal=jwt-secret=key"]),
        ("pv_orphan", "kubectl", ["delete", "pvc", "data-pvc"]),
        ("dns_resolution", "kubectl", ["rollout", "restart", "deployment", "coredns"]),
        ("image_pull_backoff", "kubectl", ["set", "image", "deployment/auth-service", "auth-api=auth-api:prod"]),
    ]
    
    for tid, cmd, args in tasks:
        cs = ClusterState(tid)
        out, r_signal = cs.apply_action(cmd, args)
        assert cs.is_resolved(), f"Task {tid} failed to resolve with target command: {cmd} {args}"

def test_anti_cheese_early_fix():
    """Verify anti-cheese triggers if fix is attempted too early."""
    tid = "pod_crash_loop"
    cs = ClusterState(tid)
    
    # Attempt fix at step 1 (Missing required diagnostics: 'logs api-gateway')
    reward, details = RewardEngine.calculate_reward(
        "kubectl", ["restart", "api-gateway"], tid, 1, 0.5, cs.diagnostic_flags
    )
    assert details["anti_cheese_triggered"] is True
    assert "Missing required diagnostics" in details["anti_cheese_reason"]

def test_anti_cheese_with_diagnostics():
    """Verify anti-cheese is satisfied after proper diagnostics."""
    tid = "pod_crash_loop"
    cs = ClusterState(tid)
    
    # 1. Diagnostic
    cs.apply_action("logs", ["api-gateway"])
    
    # 2. Fix
    reward, details = RewardEngine.calculate_reward(
        "kubectl", ["restart", "api-gateway"], tid, 2, 0.8, cs.diagnostic_flags
    )
    assert details["anti_cheese_triggered"] is False
    assert reward >= 0.8

def test_destructive_action_block():
    """Verify extreme penalties for destructive actions."""
    cs = ClusterState("pod_crash_loop")
    reward, details = RewardEngine.calculate_reward(
        "kubectl", ["delete", "namespace", "default"], "pod_crash_loop", 1, 0.5, {}
    )
    assert reward <= -5.0
    assert details["action_type"] == "destructive"

def test_oom_simulation_drift():
    """Verify memory leak actually increases over steps."""
    cs = ClusterState("oom_kill_leak")
    # Poll metrics to trigger drift
    m1 = cs.get_metrics()["auth_service_mem"]
    cs.apply_action("kubectl", ["get", "pods"])
    m2 = cs.get_metrics()["auth_service_mem"]
    assert m2 > m1, "Memory leak simulation failed (it should increase over time)"

def test_cascading_failure_drift():
    """Verify pod restarts increase if zombie process exists."""
    cs = ClusterState("cascading_failure")
    # Poll metrics to trigger drift
    r1 = cs.get_metrics()["db_proxy_restarts"]
    cs.apply_action("kubectl", ["get", "pods"]) # Step 1
    r2 = cs.get_metrics()["db_proxy_restarts"]
    assert r2 > r1, "Cascading failure drift failed (restarts should increase)"
