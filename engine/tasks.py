from enum import Enum
from typing import Dict, List, Any, Callable, Optional
from pydantic import BaseModel


class Difficulty(str, Enum):
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"
    EXPERT = "expert"


class TaskMetadata(BaseModel):
    id: str
    name: str
    description: str
    difficulty: Difficulty
    category: str
    hint: str
    solution: str
    time_limit: int = 300


class TASK_REGISTRY:
    TASKS: Dict[str, Dict[str, Any]] = {
        "pod_crash_loop": {
            "name": "CrashLoopBackOff Recovery",
            "description": "The API Gateway pod is stuck in CrashLoopBackOff state after a recent deployment.",
            "difficulty": Difficulty.EASY,
            "category": "Pod Failures",
            "hint": "Check the pod logs to see why it's crashing. The restart command might help temporarily.",
            "solution": "kubectl restart api-gateway",
            "time_limit": 180,
            "root_cause_pod": "api-gateway",
            "initial_state": {
                "api-gateway": {"status": "CrashLoopBackOff", "restarts": 12, "cpu": "120m", "mem": "256Mi"},
                "auth-service": {"status": "Running", "restarts": 0, "cpu": "400m", "mem": "1Gi"},
                "db-proxy": {"status": "Running", "restarts": 0, "cpu": "100m", "mem": "512Mi"}
            },
            "metrics": {"network_latency": 15.5, "system_health": 0.33},
            "fix_actions": ["kubectl restart api-gateway"],
            "expected_logs": ["Panic: runtime error", "Critical failure", "index out of range"]
        },
        "oom_kill_leak": {
            "name": "Memory Leak Detection",
            "description": "The auth-service pod keeps getting OOMKilled due to memory limits being too low.",
            "difficulty": Difficulty.MEDIUM,
            "category": "Resource Management",
            "hint": "The memory limit for auth-service seems too low. Check current limits and increase them.",
            "solution": "kubectl set resources auth-service --limits=memory=2Gi --requests=memory=1Gi",
            "time_limit": 240,
            "root_cause_pod": "auth-service",
            "initial_state": {
                "api-gateway": {"status": "Running", "restarts": 0, "cpu": "120m", "mem": "256Mi"},
                "auth-service": {"status": "OOMKilled", "restarts": 8, "cpu": "400m", "mem": "64Mi"},
                "db-proxy": {"status": "Running", "restarts": 0, "cpu": "100m", "mem": "512Mi"}
            },
            "metrics": {"network_latency": 45.0, "system_health": 0.67},
            "fix_actions": ["kubectl set resources auth-service"],
            "expected_logs": ["Memory limit exceeded", "Java Heap Space", "OutOfMemoryError"]
        },
        "cascading_failure": {
            "name": "Cascading Failure Analysis",
            "description": "System is experiencing extreme latency. A zombie process in db-proxy is consuming resources.",
            "difficulty": Difficulty.HARD,
            "category": "Process Management",
            "hint": "Check the db-proxy pod for zombie processes. You may need to kill a specific process.",
            "solution": "kill zombie 8821",
            "time_limit": 300,
            "root_cause_pod": "db-proxy",
            "initial_state": {
                "api-gateway": {"status": "Running", "restarts": 0, "cpu": "150m", "mem": "256Mi"},
                "auth-service": {"status": "Running", "restarts": 0, "cpu": "500m", "mem": "1Gi"},
                "db-proxy": {"status": "Running", "restarts": 0, "cpu": "98%", "mem": "512Mi"}
            },
            "metrics": {"network_latency": 5000.0, "system_health": 0.5, "zombie_pid": 8821},
            "fix_actions": ["kill zombie 8821"],
            "expected_logs": ["Process 8821 detected as zombie", "Connection pool exhausted"]
        },
        "network_partition": {
            "name": "Network Partition Debugging",
            "description": "Intermittent connectivity issues between services. Network policies may be misconfigured.",
            "difficulty": Difficulty.HARD,
            "category": "Networking",
            "hint": "Check network policies. The auth-service cannot reach db-proxy. Try disabling network policy.",
            "solution": "kubectl delete networkpolicy allow-external",
            "time_limit": 300,
            "root_cause_pod": "auth-service",
            "initial_state": {
                "api-gateway": {"status": "Running", "restarts": 0, "cpu": "120m", "mem": "256Mi"},
                "auth-service": {"status": "Running", "restarts": 0, "cpu": "200m", "mem": "512Mi"},
                "db-proxy": {"status": "Running", "restarts": 0, "cpu": "100m", "mem": "512Mi"}
            },
            "metrics": {"network_latency": 200.0, "system_health": 0.6, "network_policy_active": True},
            "fix_actions": ["kubectl delete networkpolicy", "kubectl annotate"],
            "expected_logs": ["connection refused", "timeout", "network unreachable"]
        },
        "configmap_mismatch": {
            "name": "ConfigMap Misconfiguration",
            "description": "API Gateway returning 500 errors. Environment variables are not being read correctly.",
            "difficulty": Difficulty.MEDIUM,
            "category": "Configuration",
            "hint": "Check the configmap for api-gateway. The DATABASE_URL might be incorrect.",
            "solution": "kubectl set env configmap/api-config DATABASE_URL=postgresql://db-proxy:5432/prod",
            "time_limit": 240,
            "root_cause_pod": "api-gateway",
            "initial_state": {
                "api-gateway": {"status": "Running", "restarts": 3, "cpu": "120m", "mem": "256Mi"},
                "auth-service": {"status": "Running", "restarts": 0, "cpu": "200m", "mem": "512Mi"},
                "db-proxy": {"status": "Running", "restarts": 0, "cpu": "100m", "mem": "512Mi"}
            },
            "metrics": {"network_latency": 80.0, "system_health": 0.67, "error_rate": 0.75},
            "fix_actions": ["kubectl set env configmap"],
            "expected_logs": ["DATABASE_URL not set", "connection refused to db-proxy:5432"]
        },
        "secret_mismatch": {
            "name": "Secret Rotation Failure",
            "description": "Authentication service failing to validate tokens. Secrets may have been rotated.",
            "difficulty": Difficulty.MEDIUM,
            "category": "Security",
            "hint": "Check the secrets for auth-service. The JWT_SECRET might have been rotated.",
            "solution": "kubectl set secret auth-secrets --from-literal=jwt-secret=production-secret-key-2024",
            "time_limit": 240,
            "root_cause_pod": "auth-service",
            "initial_state": {
                "api-gateway": {"status": "Running", "restarts": 0, "cpu": "120m", "mem": "256Mi"},
                "auth-service": {"status": "CrashLoopBackOff", "restarts": 5, "cpu": "200m", "mem": "512Mi"},
                "db-proxy": {"status": "Running", "restarts": 0, "cpu": "100m", "mem": "512Mi"}
            },
            "metrics": {"network_latency": 30.0, "system_health": 0.67, "auth_failure_rate": 1.0},
            "fix_actions": ["kubectl set secret"],
            "expected_logs": ["JWT signature verification failed", "Invalid secret", "Auth rejected"]
        },
        "hpa_failure": {
            "name": "HPA Scaling Issue",
            "description": "Auto-scaling is not working. High traffic is causing timeouts despite resources available.",
            "difficulty": Difficulty.HARD,
            "category": "Auto-scaling",
            "hint": "Check the HPA configuration. The maxReplicas might be set too low.",
            "solution": "kubectl autoscale deployment api-gateway --min=2 --max=10 --cpu-percent=70",
            "time_limit": 300,
            "root_cause_pod": "api-gateway",
            "initial_state": {
                "api-gateway": {"status": "Running", "restarts": 0, "cpu": "98%", "mem": "256Mi"},
                "auth-service": {"status": "Running", "restarts": 0, "cpu": "400m", "mem": "1Gi"},
                "db-proxy": {"status": "Running", "restarts": 0, "cpu": "100m", "mem": "512Mi"}
            },
            "metrics": {"network_latency": 3000.0, "system_health": 0.4, "cpu_utilization": 0.98, "replica_count": 1},
            "fix_actions": ["kubectl autoscale"],
            "expected_logs": ["HPA scaling blocked", "max replicas exceeded", "throttling"]
        },
        "pv_orphan": {
            "name": "Orphaned PersistentVolume",
            "description": "Database pod stuck in Pending state. A PVC is bound to a deleted PV.",
            "difficulty": Difficulty.EXPERT,
            "category": "Storage",
            "hint": "Check PVC status. The bound PV was deleted. Delete and recreate the PVC.",
            "solution": "kubectl delete pvc data-pvc && kubectl apply -f -",
            "time_limit": 360,
            "root_cause_pod": "db-proxy",
            "initial_state": {
                "api-gateway": {"status": "Running", "restarts": 0, "cpu": "120m", "mem": "256Mi"},
                "auth-service": {"status": "Running", "restarts": 0, "cpu": "200m", "mem": "512Mi"},
                "db-proxy": {"status": "Pending", "restarts": 0, "cpu": "100m", "mem": "512Mi"}
            },
            "metrics": {"network_latency": 100.0, "system_health": 0.33, "pvc_status": "Bound"},
            "fix_actions": ["kubectl delete pvc", "kubectl apply"],
            "expected_logs": ["VolumeBinding", "pod has unbound PersistentVolumeClaims", "cannot find PV"]
        },
        "dns_resolution": {
            "name": "DNS Resolution Failure",
            "description": "Services cannot communicate via service names. CoreDNS may be malfunctioning.",
            "difficulty": Difficulty.EXPERT,
            "category": "Networking",
            "hint": "Check CoreDNS logs. The cluster domain might be misconfigured.",
            "solution": "kubectl rollout restart deployment coredns -n kube-system",
            "time_limit": 360,
            "root_cause_pod": "coredns",
            "initial_state": {
                "api-gateway": {"status": "Running", "restarts": 0, "cpu": "120m", "mem": "256Mi"},
                "auth-service": {"status": "Running", "restarts": 0, "cpu": "200m", "mem": "512Mi"},
                "db-proxy": {"status": "Running", "restarts": 0, "cpu": "100m", "mem": "512Mi"},
                "coredns": {"status": "Running", "restarts": 50, "cpu": "100m", "mem": "128Mi"}
            },
            "metrics": {"network_latency": 5000.0, "system_health": 0.5, "dns_failure_rate": 0.95},
            "fix_actions": ["kubectl rollout restart coredns"],
            "expected_logs": ["CoreDNS restart loop", "cluster.local not found", "NXDOMAIN"]
        },
        "image_pull_backoff": {
            "name": "Image Pull Failure",
            "description": "New deployment failing to pull container image. Registry credentials may be expired.",
            "difficulty": Difficulty.EASY,
            "category": "Image Management",
            "hint": "Check the image pull secret. The registry credentials might have expired.",
            "solution": "kubectl set image deployment/auth-service auth-service=registry.internal/new-auth:stable",
            "time_limit": 180,
            "root_cause_pod": "auth-service",
            "initial_state": {
                "api-gateway": {"status": "Running", "restarts": 0, "cpu": "120m", "mem": "256Mi"},
                "auth-service": {"status": "ImagePullBackOff", "restarts": 0, "cpu": "200m", "mem": "512Mi"},
                "db-proxy": {"status": "Running", "restarts": 0, "cpu": "100m", "mem": "512Mi"}
            },
            "metrics": {"network_latency": 20.0, "system_health": 0.67, "image_pull_status": "BackOff"},
            "fix_actions": ["kubectl set image"],
            "expected_logs": ["ImagePullBackOff", "unauthorized", "manifest unknown"]
        }
    }

    @classmethod
    def get_all_tasks(cls) -> List[Dict[str, Any]]:
        return [
            {
                "id": task_id,
                "name": info["name"],
                "description": info["description"],
                "difficulty": info["difficulty"].value,
                "category": info["category"],
                "time_limit": info["time_limit"]
            }
            for task_id, info in cls.TASKS.items()
        ]

    @classmethod
    def get_task(cls, task_id: str) -> Optional[Dict[str, Any]]:
        return cls.TASKS.get(task_id)

    @classmethod
    def get_tasks_by_difficulty(cls, difficulty: Difficulty) -> List[str]:
        return [
            task_id for task_id, info in cls.TASKS.items()
            if info["difficulty"] == difficulty
        ]

    @classmethod
    def get_tasks_by_category(cls, category: str) -> List[str]:
        return [
            task_id for task_id, info in cls.TASKS.items()
            if info["category"] == category
        ]
