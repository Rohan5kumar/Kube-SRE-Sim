"""
engine/rewards.py – Production-grade SRE Reward Engine
======================================================
Implements sophisticated reward calculation including:
  • Causal decomposition (Diagnostic vs Fix)
  • Anti-cheese rules for all 10 tasks
  • Time-pressure SLA multipliers
  • Semantic similarity for near-miss commands
  • Detailed logging of reward decisions
"""
from __future__ import annotations

import difflib
from dataclasses import dataclass, field
from typing import Any, Dict, List, Tuple, Optional


@dataclass
class RewardBreakdown:
    total: float = 0.0
    diagnostic: float = 0.0
    fix: float = 0.0
    penalty: float = 0.0
    time_bonus: float = 0.0
    hint_penalty: float = 0.0
    reason: str = ""


class RewardEngine:
    REWARD_CONFIG = {
        "diagnostic": {
            "kubectl_get_pods": 0.02,
            "kubectl_describe": 0.05,
            "kubectl_logs": 0.1,
            "curl": 0.08,
            "kubectl_get_events": 0.03,
            "kubectl_top": 0.05,
            "nslookup": 0.05,
        },
        "fix": {
            "kubectl_restart": 1.0,
            "kubectl_set_resources": 1.0,
            "kubectl_set_env": 0.8,
            "kubectl_set_image": 0.8,
            "kubectl_delete_networkpolicy": 0.9,
            "kubectl_autoscale": 0.9,
            "kill_zombie": 1.0,
            "kubectl_delete_pvc": 0.7,
            "kubectl_rollout_restart": 0.9,
        },
        "penalty": {
            "destructive": -5.0,
            "restart_spam": -0.3,
            "wrong_fix": -0.5,
            "step_cost": -0.01,
        },
        "time_multiplier": {
            "excellent": 1.2,
            "good": 1.0,
            "acceptable": 0.8,
            "slow": 0.5,
        }
    }

    # PRO-MODE: Required diagnostics for every task to prevent "guessing"
    ANTI_CHEESE_RULES = {
        "pod_crash_loop": {
            "required_diagnostics": ["logs api-gateway"],
            "min_steps": 1,
            "penalty": -0.4
        },
        "oom_kill_leak": {
            "required_diagnostics": ["logs auth-service", "kubectl describe auth-service"],
            "min_steps": 2,
            "penalty": -0.5
        },
        "cascading_failure": {
            "required_diagnostics": ["logs db-proxy", "kubectl top"],
            "min_steps": 2,
            "penalty": -0.5
        },
        "network_partition": {
            "required_diagnostics": ["kubectl get networkpolicy"],
            "min_steps": 2,
            "penalty": -0.4
        },
        "configmap_mismatch": {
            "required_diagnostics": ["kubectl describe configmap"],
            "min_steps": 2,
            "penalty": -0.3
        },
        "secret_mismatch": {
            "required_diagnostics": ["kubectl get secrets"],
            "min_steps": 1,
            "penalty": -0.3
        },
        "hpa_failure": {
            "required_diagnostics": ["kubectl get hpa"],
            "min_steps": 1,
            "penalty": -0.4
        },
        "pv_orphan": {
            "required_diagnostics": ["kubectl get pvc"],
            "min_steps": 2,
            "penalty": -0.5
        },
        "dns_resolution": {
            "required_diagnostics": ["logs coredns", "nslookup"],
            "min_steps": 2,
            "penalty": -0.6
        },
        "image_pull_backoff": {
            "required_diagnostics": ["kubectl describe"],
            "min_steps": 1,
            "penalty": -0.3
        }
    }

    @classmethod
    def calculate_reward(
        cls,
        command: str,
        args: List[str],
        task_id: str,
        step_count: int,
        system_health: float,
        diagnostic_flags: Dict[str, Any],
        hints_used: int = 0,
        time_elapsed: float = 0,
        task_time_limit: int = 300
    ) -> Tuple[float, Dict[str, Any]]:
        
        cmd_str = f"{command} {' '.join(args)}".lower().strip()
        breakdown = RewardBreakdown()
        details = {"action_type": "unknown", "is_optimal": False, "anti_cheese_triggered": False}

        # 1. Destructive Check
        if cls._is_destructive(cmd_str):
            breakdown.penalty = cls.REWARD_CONFIG["penalty"]["destructive"]
            breakdown.reason = "Destructive action blocked"
            details["action_type"] = "destructive"
            return breakdown.penalty, cls._get_details(breakdown, details)

        # 2. Diagnostic Step
        diag_reward = cls._get_diagnostic_reward(cmd_str)
        if diag_reward > 0:
            breakdown.diagnostic = diag_reward
            breakdown.reason = f"Valid diagnostic: {command}"
            details["action_type"] = "diagnostic"

        # 3. Fix Attempt Step
        is_fix, similarity = cls._is_fix_action(cmd_str, task_id)
        if is_fix:
            details["action_type"] = "fix"
            
            # Anti-cheese verification
            cheese = cls._check_anti_cheese(task_id, step_count, diagnostic_flags)
            if cheese["triggered"]:
                breakdown.penalty = cheese["penalty"]
                breakdown.reason = f"Anti-cheese triggered: {cheese['reason']}"
                details["anti_cheese_triggered"] = True
                details["anti_cheese_reason"] = cheese["reason"]
            else:
                # Calculate fix reward with semantic bonus for near-perfect commands
                base_fix = cls._get_base_fix_reward(cmd_str)
                breakdown.fix = base_fix * (0.5 + 0.5 * similarity)
                
                # Bonus for time efficiency
                breakdown.time_bonus = cls._calculate_time_bonus(time_elapsed, task_time_limit)
                
                # Check optimality (few steps + low time)
                details["is_optimal"] = (step_count <= 5 and (time_elapsed / task_time_limit) < 0.3)
                breakdown.reason = "Successful remediation"

        # 4. Penalty for generic overhead
        if breakdown.diagnostic == 0 and breakdown.fix == 0:
            breakdown.penalty = cls.REWARD_CONFIG["penalty"]["step_cost"]
            breakdown.reason = "Non-productive step cost"

        # 5. Hint Penalty
        if hints_used > 0:
            breakdown.hint_penalty = -0.15 * hints_used

        # Final Tally
        total = (
            breakdown.diagnostic +
            breakdown.fix +
            breakdown.penalty +
            breakdown.time_bonus +
            breakdown.hint_penalty
        )
        
        # Clamp output
        breakdown.total = max(-5.0, min(1.5, total))
        
        return breakdown.total, cls._get_details(breakdown, details)

    @classmethod
    def _is_destructive(cls, cmd_str: str) -> bool:
        banned = ["delete namespace", "delete deployment", "rm -rf", "shutdown", "poweroff"]
        return any(b in cmd_str for b in banned)

    @classmethod
    def _get_diagnostic_reward(cls, cmd_str: str) -> float:
        for pattern, reward in cls.REWARD_CONFIG["diagnostic"].items():
            if pattern.replace("_", " ") in cmd_str:
                return reward
        return 0.0

    @classmethod
    def _is_fix_action(cls, cmd_str: str, task_id: str) -> Tuple[bool, float]:
        """Returns (is_fix, similarity_score)."""
        # Define target commands per task for semantic matching
        targets = {
            "pod_crash_loop": "kubectl restart api-gateway",
            "oom_kill_leak": "kubectl set resources auth-service --limits=memory=2Gi",
            "cascading_failure": "kill zombie 8821",
            "network_partition": "kubectl delete networkpolicy allow-external",
            "configmap_mismatch": "kubectl set env configmap/api-config DATABASE_URL",
            "secret_mismatch": "kubectl set secret auth-secrets --from-literal=jwt-secret",
            "hpa_failure": "kubectl autoscale deployment api-gateway",
            "pv_orphan": "kubectl delete pvc data-pvc",
            "dns_resolution": "kubectl rollout restart deployment coredns",
            "image_pull_backoff": "kubectl set image deployment/auth-service"
        }
        
        target = targets.get(task_id, "")
        if not target:
            return False, 0.0
            
        # Exact match or high semantic similarity
        similarity = difflib.SequenceMatcher(None, cmd_str, target).ratio()
        
        # We consider it a fix if it's > 60% similar or contains the key verb+noun
        key_parts = target.split()[:3] # e.g. ["kubectl", "restart", "api-gateway"]
        is_fix = all(p in cmd_str for p in key_parts) or similarity > 0.8
        
        return is_fix, similarity

    @classmethod
    def _get_base_fix_reward(cls, cmd_str: str) -> float:
        for pattern, reward in cls.REWARD_CONFIG["fix"].items():
            if pattern.replace("_", " ") in cmd_str:
                return reward
        return 0.5

    @classmethod
    def _check_anti_cheese(cls, task_id: str, step_count: int, diag_flags: Dict[str, Any]) -> Dict[str, Any]:
        if task_id not in cls.ANTI_CHEESE_RULES:
            return {"triggered": False, "penalty": 0.0, "reason": ""}
            
        rules = cls.ANTI_CHEESE_RULES[task_id]
        
        # Step count check
        if step_count < rules["min_steps"]:
            return {
                "triggered": True, 
                "penalty": rules["penalty"], 
                "reason": f"Fix attempted too early (step {step_count}, min {rules['min_steps']})"
            }
            
        # Diagnostics coverage check
        # This assumes diagnostic_flags is a dict of commands executed
        missing = []
        for req in rules["required_diagnostics"]:
            if not any(req in str(f).lower() for f in diag_flags.keys()):
                missing.append(req)
                
        if missing:
            return {
                "triggered": True,
                "penalty": rules["penalty"] * 0.5,
                "reason": f"Missing required diagnostics: {', '.join(missing)}"
            }
            
        return {"triggered": False, "penalty": 0.0, "reason": ""}

    @classmethod
    def _calculate_time_bonus(cls, elapsed: float, limit: int) -> float:
        if elapsed == 0: return 0.0
        ratio = elapsed / limit
        if ratio < 0.2: return 0.2
        if ratio < 0.5: return 0.1
        if ratio < 0.8: return 0.05
        return 0.0

    @classmethod
    def _get_details(cls, breakdown: RewardBreakdown, details: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "breakdown": {
                "diagnostic": round(breakdown.diagnostic, 4),
                "fix": round(breakdown.fix, 4),
                "penalty": round(breakdown.penalty, 4),
                "time_bonus": round(breakdown.time_bonus, 4),
                "hint_penalty": round(breakdown.hint_penalty, 4),
                "total": round(breakdown.total, 4)
            },
            "action_type": details["action_type"],
            "is_optimal": details["is_optimal"],
            "anti_cheese_triggered": details["anti_cheese_triggered"],
            "anti_cheese_reason": details.get("anti_cheese_reason", ""),
            "reason": breakdown.reason
        }
