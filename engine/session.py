import json
import uuid
import time
from datetime import datetime
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, field, asdict
from pathlib import Path
import threading


@dataclass
class SessionMetrics:
    step_count: int = 0
    total_reward: float = 0.0
    diagnostic_actions: int = 0
    fix_attempts: int = 0
    hints_used: int = 0
    start_time: float = 0.0
    end_time: float = 0.0
    time_elapsed: float = 0.0
    completed: bool = False
    success: bool = False
    action_history: List[Dict[str, Any]] = field(default_factory=list)


@dataclass
class AgentResult:
    agent_id: str
    agent_name: str
    model: str
    task_id: str
    score: float
    success: bool
    steps: int
    time_taken: float
    hints_used: int
    timestamp: str
    session_id: str


class Leaderboard:
    def __init__(self, storage_path: str = "data/leaderboard.json"):
        self.storage_path = Path(storage_path)
        try:
            self.storage_path.parent.mkdir(parents=True, exist_ok=True)
            # Test write access
            with open(self.storage_path, 'a'): pass
        except PermissionError:
            self.storage_path = Path("/tmp/leaderboard.json")
        self._lock = threading.Lock()
        self._entries: List[AgentResult] = []
        self._load()

    def _load(self):
        if self.storage_path.exists():
            try:
                with open(self.storage_path, 'r') as f:
                    data = json.load(f)
                    self._entries = [AgentResult(**r) for r in data]
            except (json.JSONDecodeError, TypeError):
                self._entries = []

    def _save(self):
        with open(self.storage_path, 'w') as f:
            json.dump([asdict(e) for e in self._entries], f, indent=2)

    def add_result(self, result: AgentResult):
        with self._lock:
            self._entries.append(result)
            self._entries.sort(key=lambda x: (-x.score, x.time_taken))
            self._save()

    def get_top(self, n: int = 10, task_id: Optional[str] = None) -> List[AgentResult]:
        with self._lock:
            filtered = self._entries
            if task_id:
                filtered = [e for e in filtered if e.task_id == task_id]
            return filtered[:n]

    def get_rankings(self, agent_id: str, task_id: Optional[str] = None) -> int:
        with self._lock:
            filtered = self._entries
            if task_id:
                filtered = [e for e in filtered if e.task_id == task_id]
            for i, entry in enumerate(filtered):
                if entry.agent_id == agent_id:
                    return i + 1
            return -1

    def get_stats(self, agent_id: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            if agent_id:
                filtered = [e for e in self._entries if e.agent_id == agent_id]
            else:
                filtered = self._entries

            if not filtered:
                return {"total_runs": 0, "avg_score": 0.0, "win_rate": 0.0}

            return {
                "total_runs": len(filtered),
                "avg_score": sum(e.score for e in filtered) / len(filtered),
                "win_rate": sum(1 for e in filtered if e.success) / len(filtered),
                "best_score": max(e.score for e in filtered),
                "avg_time": sum(e.time_taken for e in filtered) / len(filtered),
                "total_hints_used": sum(e.hints_used for e in filtered)
            }


class HintSystem:
    def __init__(self):
        self.hint_levels = {
            0: "Initial hint - directs attention",
            1: "Intermediate hint - narrows scope",
            2: "Advanced hint - suggests approach",
            3: "Solution hint - nearly complete answer"
        }

    def get_hint(self, task_id: str, level: int, max_level: int = 3) -> str:
        hints = self._get_task_hints(task_id)
        safe_level = min(level, max_level, len(hints) - 1)
        return hints[safe_level]

    def _get_task_hints(self, task_id: str) -> List[str]:
        base_hints = {
            "pod_crash_loop": [
                "Check the api-gateway pod status and logs",
                "The pod is crashing due to a panic",
                "Try restarting the deployment",
                "kubectl restart api-gateway"
            ],
            "oom_kill_leak": [
                "Check the auth-service memory usage in logs",
                "The memory limit (64Mi) is too low for the Java app",
                "Increase the memory limit for auth-service",
                "kubectl set resources auth-service --limits=memory=2Gi"
            ],
            "cascading_failure": [
                "Check db-proxy for resource issues",
                "There might be zombie processes consuming CPU",
                "List and kill zombie processes",
                "kill zombie 8821"
            ],
            "network_partition": [
                "Check network policies in the namespace",
                "Auth-service cannot reach db-proxy due to policy",
                "Delete the restrictive network policy",
                "kubectl delete networkpolicy allow-external"
            ],
            "configmap_mismatch": [
                "Check the environment variables for api-gateway",
                "The DATABASE_URL is missing or incorrect",
                "Update the configmap with correct values",
                "kubectl set env configmap/api-config DATABASE_URL=postgresql://db-proxy:5432/prod"
            ],
            "secret_mismatch": [
                "Check the secrets for auth-service",
                "The JWT_SECRET has been rotated",
                "Update the secret with correct value",
                "kubectl set secret auth-secrets --from-literal=jwt-secret=production-secret-key-2024"
            ],
            "hpa_failure": [
                "Check the HPA configuration for api-gateway",
                "The maxReplicas is too low for current traffic",
                "Increase the max replicas",
                "kubectl autoscale deployment api-gateway --min=2 --max=10 --cpu-percent=70"
            ],
            "pv_orphan": [
                "Check the PVC status",
                "The PVC is bound to a deleted PV",
                "Delete and recreate the PVC",
                "kubectl delete pvc data-pvc && kubectl apply -f -"
            ],
            "dns_resolution": [
                "Check CoreDNS status",
                "CoreDNS is in a restart loop",
                "Restart the CoreDNS deployment",
                "kubectl rollout restart deployment coredns -n kube-system"
            ],
            "image_pull_backoff": [
                "Check the image pull status",
                "The image tag is incorrect",
                "Update to the correct image",
                "kubectl set image deployment/auth-service auth-service=registry.internal/new-auth:stable"
            ]
        }
        return base_hints.get(task_id, ["No hints available for this task"])


class TimePressureManager:
    def __init__(self):
        self.sla_thresholds = {
            "easy": {"excellent": 60, "good": 120, "acceptable": 180},
            "medium": {"excellent": 90, "good": 180, "acceptable": 240},
            "hard": {"excellent": 120, "good": 240, "acceptable": 300},
            "expert": {"excellent": 180, "good": 300, "acceptable": 360}
        }

    def get_time_rating(self, elapsed: float, difficulty: str) -> str:
        thresholds = self.sla_thresholds.get(difficulty, self.sla_thresholds["medium"])
        if elapsed <= thresholds["excellent"]:
            return "excellent"
        elif elapsed <= thresholds["good"]:
            return "good"
        elif elapsed <= thresholds["acceptable"]:
            return "acceptable"
        return "slow"

    def get_time_bonus_multiplier(self, elapsed: float, difficulty: str) -> float:
        rating = self.get_time_rating(elapsed, difficulty)
        multipliers = {"excellent": 1.2, "good": 1.0, "acceptable": 0.7, "slow": 0.3}
        return multipliers.get(rating, 0.5)

    def get_remaining_time_display(self, remaining: float) -> Dict[str, Any]:
        minutes = int(remaining // 60)
        seconds = int(remaining % 60)
        is_critical = remaining < 30
        is_warning = remaining < 60
        
        return {
            "display": f"{minutes:02d}:{seconds:02d}",
            "is_critical": is_critical,
            "is_warning": is_warning,
            "seconds_remaining": int(remaining)
        }


class TelemetryExporter:
    def __init__(self, export_path: str = "data/telemetry"):
        self.export_path = Path(export_path)
        try:
            self.export_path.mkdir(parents=True, exist_ok=True)
            # Test write access
            test_file = self.export_path / ".test"
            with open(test_file, 'a'): pass
            test_file.unlink()
        except PermissionError:
            self.export_path = Path("/tmp/telemetry")
            self.export_path.mkdir(parents=True, exist_ok=True)

    def export_session(
        self,
        session_id: str,
        task_id: str,
        agent_id: str,
        metrics: SessionMetrics,
        reward_details: List[Dict[str, Any]],
        success: bool
    ) -> str:
        timestamp = datetime.now().isoformat()
        filename = f"{task_id}_{agent_id}_{int(time.time())}.json"
        filepath = self.export_path / filename

        data = {
            "session_id": session_id,
            "task_id": task_id,
            "agent_id": agent_id,
            "timestamp": timestamp,
            "success": success,
            "metrics": asdict(metrics),
            "reward_details": reward_details,
            "export_version": "1.0"
        }

        with open(filepath, 'w') as f:
            json.dump(data, f, indent=2)

        return str(filepath)

    def export_batch(self, results: List[AgentResult]) -> str:
        timestamp = datetime.now().isoformat()
        filename = f"batch_export_{int(time.time())}.json"
        filepath = self.export_path / filename

        data = {
            "timestamp": timestamp,
            "total_results": len(results),
            "results": [asdict(r) for r in results]
        }

        with open(filepath, 'w') as f:
            json.dump(data, f, indent=2)

        return str(filepath)

    def get_export_history(self) -> List[Dict[str, Any]]:
        history = []
        for file in sorted(self.export_path.glob("*.json")):
            try:
                with open(file, 'r') as f:
                    data = json.load(f)
                    history.append({
                        "filename": file.name,
                        "size_bytes": file.stat().st_size,
                        "timestamp": data.get("timestamp", "unknown"),
                        "task_id": data.get("task_id", "unknown")
                    })
            except json.JSONDecodeError:
                continue
        return history


class SessionManager:
    def __init__(self):
        self.sessions: Dict[str, Dict[str, Any]] = {}
        self.leaderboard = Leaderboard()
        self.hints = HintSystem()
        self.time_pressure = TimePressureManager()
        self.telemetry = TelemetryExporter()
        self._lock = threading.Lock()

    def create_session(
        self,
        task_id: str,
        agent_id: str,
        agent_name: str = "Human",
        model: str = "N/A",
        time_limit: int = 300,
        enable_hints: bool = True,
        enable_time_pressure: bool = False
    ) -> str:
        session_id = str(uuid.uuid4())[:8]
        
        with self._lock:
            self.sessions[session_id] = {
                "session_id": session_id,
                "task_id": task_id,
                "agent_id": agent_id,
                "agent_name": agent_name,
                "model": model,
                "time_limit": time_limit,
                "enable_hints": enable_hints,
                "enable_time_pressure": enable_time_pressure,
                "metrics": SessionMetrics(start_time=time.time()),
                "reward_history": [],
                "hints_used": 0,
                "diagnostic_flags": {},
                "start_time": time.time()
            }
        
        return session_id

    def get_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            return self.sessions.get(session_id)

    def update_session(self, session_id: str, **kwargs):
        with self._lock:
            if session_id in self.sessions:
                self.sessions[session_id].update(kwargs)

    def record_action(
        self,
        session_id: str,
        command: str,
        args: List[str],
        output: str,
        reward: float,
        reward_details: Dict[str, Any]
    ):
        with self._lock:
            if session_id not in self.sessions:
                return

            session = self.sessions[session_id]
            session["metrics"].step_count += 1
            session["metrics"].total_reward += reward
            session["metrics"].action_history.append({
                "step": session["metrics"].step_count,
                "command": command,
                "args": args,
                "output": output,
                "reward": reward,
                "reward_details": reward_details
            })

            if reward_details.get("action_type") == "diagnostic":
                session["metrics"].diagnostic_actions += 1
            elif reward_details.get("action_type") == "fix":
                session["metrics"].fix_attempts += 1

            session["reward_history"].append(reward_details)

    def use_hint(self, session_id: str) -> Optional[str]:
        with self._lock:
            if session_id not in self.sessions:
                return None

            session = self.sessions[session_id]
            if not session["enable_hints"]:
                return None

            level = session["hints_used"]
            task_id = session["task_id"]
            hint = self.hints.get_hint(task_id, level)
            
            session["hints_used"] += 1
            session["metrics"].hints_used = session["hints_used"]
            
            return hint

    def complete_session(self, session_id: str, success: bool) -> AgentResult:
        with self._lock:
            if session_id not in self.sessions:
                raise ValueError(f"Session {session_id} not found")

            session = self.sessions[session_id]
            session["metrics"].completed = True
            session["metrics"].success = success
            session["metrics"].end_time = time.time()
            session["metrics"].time_elapsed = (
                session["metrics"].end_time - session["metrics"].start_time
            )

            result = AgentResult(
                agent_id=session["agent_id"],
                agent_name=session["agent_name"],
                model=session["model"],
                task_id=session["task_id"],
                score=session["metrics"].total_reward,
                success=success,
                steps=session["metrics"].step_count,
                time_taken=session["metrics"].time_elapsed,
                hints_used=session["metrics"].hints_used,
                timestamp=datetime.now().isoformat(),
                session_id=session_id
            )

            self.leaderboard.add_result(result)
            
            self.telemetry.export_session(
                session_id=session_id,
                task_id=session["task_id"],
                agent_id=session["agent_id"],
                metrics=session["metrics"],
                reward_details=session["reward_history"],
                success=success
            )

            del self.sessions[session_id]
            
            return result

    def get_time_remaining(self, session_id: str) -> Optional[float]:
        with self._lock:
            if session_id not in self.sessions:
                return None

            session = self.sessions[session_id]
            if not session["enable_time_pressure"]:
                return None

            elapsed = time.time() - session["start_time"]
            return max(0, session["time_limit"] - elapsed)

    def is_time_expired(self, session_id: str) -> bool:
        remaining = self.get_time_remaining(session_id)
        return remaining is not None and remaining <= 0


session_manager = SessionManager()
