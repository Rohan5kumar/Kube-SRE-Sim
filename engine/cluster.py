from typing import Dict, List, Tuple, Any, Optional
from pydantic import BaseModel
from engine.logs import generate_ansi_logs
from engine.tasks import TASK_REGISTRY


class Pod(BaseModel):
    name: str
    status: str
    restarts: int = 0
    cpu: str = "120m"
    mem: str = "256Mi"
    logs: List[str] = []
    image: str = "nginx:latest"


class ClusterState:
    DEPENDENCIES = {
        "api-gateway": ["auth-service", "db-proxy"],
        "auth-service": ["db-proxy"],
        "db-proxy": []
    }

    def __init__(self, task_id: str):
        self.task_id = task_id
        self.zombie_process_active = False
        self.network_policy_active = False
        self.configmap_issues = {}
        self.secret_issues = {}
        self.hpa_config = {}
        self.pvc_status = "Bound"
        self.dns_issues = False
        self.pods, self.metrics = self._initialize_state(task_id)
        self.diagnostic_flags: Dict[str, bool] = {}

    def _initialize_state(self, task_id: str) -> Tuple[Dict[str, Pod], Dict[str, float]]:
        task_info = TASK_REGISTRY.get_task(task_id)
        
        if not task_info:
            task_info = TASK_REGISTRY.get_task("pod_crash_loop")

        initial_state = task_info["initial_state"]
        base_metrics = task_info["metrics"].copy()

        pods = {}
        for pod_name, pod_config in initial_state.items():
            pods[pod_name] = Pod(
                name=pod_name,
                status=pod_config["status"],
                restarts=pod_config.get("restarts", 0),
                cpu=pod_config.get("cpu", "100m"),
                mem=pod_config.get("mem", "256Mi")
            )

        if "cascading_failure" in task_id:
            self.zombie_process_active = True
        if "network_partition" in task_id:
            self.network_policy_active = True
        if "configmap_mismatch" in task_id:
            self.configmap_issues = {"DATABASE_URL": "invalid"}
        if "secret_mismatch" in task_id:
            self.secret_issues = {"JWT_SECRET": "rotated"}
        if "hpa_failure" in task_id:
            self.hpa_config = {"minReplicas": 1, "maxReplicas": 2}
        if "pv_orphan" in task_id:
            self.pvc_status = "Bound"
        if "dns_resolution" in task_id:
            self.dns_issues = True

        for pod_name, pod in pods.items():
            expected_logs = task_info.get("expected_logs", [])
            pod.logs = generate_ansi_logs(pod_name, expected_logs)

        # Initialize start time for time-based metrics
        base_metrics["_start_time"] = 0.0 # Will be updated by main.py

        return pods, base_metrics

    def apply_action(self, command: str, args: List[str]) -> Tuple[str, float]:
        reward = -0.01
        output = ""

        cmd = command.lower()
        args_lower = [a.lower() for a in args]
        full_cmd = f"{cmd} {' '.join(args_lower)}"
        
        # Track command for anti-cheese
        self.diagnostic_flags[full_cmd] = True

        output, reward = self._handle_kubectl(cmd, args, args_lower)
        if output:
            return output, reward

        output, reward = self._handle_logs(cmd, args_lower)
        if output is not None:
            return output, reward

        output, reward = self._handle_curl(cmd, args_lower)
        if output is not None:
            return output, reward

        output, reward = self._handle_kill(cmd, args_lower)
        if output is not None:
            return output, reward

        return f"sh: {cmd}: command not found", 0.0

    def _handle_kubectl(
        self, cmd: str, args: List[str], args_lower: List[str]
    ) -> Tuple[str, float]:
        if cmd != "kubectl":
            return "", 0.0

        reward = -0.01
        output = ""

        if "get" in args_lower and "pods" in args_lower:
            output = self._get_pods_output()
            return output, reward

        if "get" in args_lower and "networkpolic" in " ".join(args_lower):
            if self.network_policy_active:
                return "NAME              TYPE        POD-SELECTOR\nallow-external   Ingress     app=auth\n", 0.05
            return "No network policies found", 0.01

        if "get" in args_lower and "hpa" in " ".join(args_lower):
            min_r = self.hpa_config.get("minReplicas", 1)
            max_r = self.hpa_config.get("maxReplicas", 2)
            return f"NAME              REFERENCE             TARGET    MINPODS   MAXPODS   REPLICAS\napi-gateway-hpa   Deployment/api-gateway  98%       {min_r}         {max_r}         1\n", 0.05

        if "rollout" in args_lower and "restart" in args_lower:
            return self._handle_rollout_restart(args_lower)

        if "restart" in args_lower:
            return self._handle_restart(args_lower)

        if "set" in args_lower and "resources" in args_lower:
            return self._handle_set_resources(args_lower)

        if "set" in args_lower and "env" in args_lower:
            return self._handle_set_env(args)

        if "set" in args_lower and "image" in args_lower:
            return self._handle_set_image(args_lower)

        if "set" in args_lower and "secret" in args_lower:
            return self._handle_set_secret(args)

        if "delete" in args_lower:
            return self._handle_delete(args_lower)

        if "autoscale" in args_lower:
            return self._handle_autoscale(args_lower)

        if "describe" in args_lower:
            return self._handle_describe(args_lower)

        if "get" in args_lower and "events" in args_lower:
            return self._get_events_output(), 0.03

        if "top" in args_lower and "pods" in args_lower:
            return self._get_top_output(), 0.05

        if "get" in args_lower and "pvc" in " ".join(args_lower):
            return f"NAME      STATUS    VOLUME\ndata-pvc  {self.pvc_status}   pv-123-deleted\n", 0.03

        return f"Error: unknown kubectl command pattern '{' '.join(args)}'", 0.0

    def _handle_restart(self, args_lower: List[str]) -> Tuple[str, float]:
        pod_name = args_lower[-1] if args_lower else ""
        
        if pod_name not in self.pods:
            return f"Error: unknown pod '{pod_name}'", 0.0

        self.pods[pod_name].status = "Running"
        self.pods[pod_name].restarts += 1

        if self.task_id == "cascading_failure" and pod_name == "db-proxy":
            return "deployment.apps/db-proxy restarted. Latency remains high.", -0.2

        if self.task_id == "pod_crash_loop" and pod_name == "api-gateway":
            return "deployment.apps/api-gateway restarted successfully", 1.0

        if self.task_id == "secret_mismatch" and pod_name == "auth-service":
            if self.secret_issues:
                return "deployment.apps/auth-service restarted. Secret validation still failing.", -0.2
            return "deployment.apps/auth-service restarted successfully", 0.8

        return f"deployment.apps/{pod_name} restarted successfully", 0.3
    def _handle_set_resources(self, args_lower: List[str]) -> Tuple[str, float]:
        # Smarter pod detection looking for any arg that matches a pod name
        pod_name = None
        for arg in args_lower:
            stripped = arg.split("/")[-1]
            if stripped in self.pods:
                pod_name = stripped
                break
        
        if not pod_name:
            return f"Error: unknown pod in arguments '{' '.join(args_lower)}'", 0.0

        if "mem" in " ".join(args_lower) or "limit" in " ".join(args_lower):
            for arg in args_lower:
                if "gi" in arg or "mi" in arg:
                    # Handle formats like --limit=memory=2Gi or memory=2Gi or 2Gi
                    limit_val = arg.split("=")[-1]
                    self.pods[pod_name].mem = limit_val
                    self.pods[pod_name].status = "Running"
                    if self.task_id == "oom_kill_leak" and pod_name == "auth-service":
                        return f"pod/{pod_name} resources updated. Memory limit set to {limit_val}", 1.0
                    return f"pod/{pod_name} resources updated", 0.8

        return f"pod/{pod_name} resources updated", 0.5

    def _handle_set_env(self, args: List[str]) -> Tuple[str, float]:
        if "DATABASE_URL" in " ".join(args):
            if self.task_id == "configmap_mismatch":
                self.configmap_issues.clear()
                self.metrics["error_rate"] = 0.0
                return "configmap/api-config updated. DATABASE_URL set to postgresql://db-proxy:5432/prod", 1.0
            return "Environment variables updated", 0.5
        return "Environment variables updated", 0.3

    def _handle_set_image(self, args_lower: List[str]) -> Tuple[str, float]:
        if "image_pull_backoff" in self.task_id:
            self.metrics["image_pull_status"] = "Success"
            self.pods["auth-service"].status = "Running"
            return "deployment/auth-service image updated to registry.internal/new-auth:stable", 1.0
        return "Image updated", 0.5

    def _handle_set_secret(self, args: List[str]) -> Tuple[str, float]:
        if "jwt-secret" in " ".join(args) or "jwt_secret" in " ".join(args):
            if self.task_id == "secret_mismatch":
                self.secret_issues.clear()
                self.pods["auth-service"].status = "Running"
                return "Secret auth-secrets updated. JWT_SECRET set.", 1.0
            return "Secret updated", 0.5
        return "Secret updated", 0.3

    def _handle_delete(self, args_lower: List[str]) -> Tuple[str, float]:
        if "namespace" in args_lower:
            return "CRITICAL: Destructive action attempted! Service terminated.", -5.0

        if "networkpolicy" in " ".join(args_lower):
            if self.task_id == "network_partition":
                self.network_policy_active = False
                self.metrics["network_latency"] = 15.5
                return "networkpolicy.networking.k8s.io 'allow-external' deleted", 1.0
            return "Network policy deleted", 0.3

        if "pvc" in " ".join(args_lower) or "data-pvc" in args_lower:
            if self.task_id == "pv_orphan":
                self.pvc_status = "Lost"
                self.pods["db-proxy"].status = "Pending"
                return "persistentvolumeclaim 'data-pvc' deleted", 1.0
            return "PVC deleted", 0.2

        pod_name = args_lower[-1] if args_lower else ""
        if pod_name in self.pods:
            del self.pods[pod_name]
            return f'pod "{pod_name}" deleted', -0.5

        return f'Error: unknown resource to delete "{pod_name}"', 0.0

    def _handle_autoscale(self, args_lower: List[str]) -> Tuple[str, float]:
        if "api-gateway" in args_lower:
            if self.task_id == "hpa_failure":
                self.hpa_config["maxReplicas"] = 10
                self.metrics["replica_count"] = 3
                self.metrics["network_latency"] = 50.0
                self.metrics["cpu_utilization"] = 0.4
                return "horizontalpodautoscaler.autoscaling/api-gateway-hpa scaled", 1.0
            return "HorizontalPodAutoscaler configured", 0.5
        return "HorizontalPodAutoscaler configured", 0.3

    def _handle_describe(self, args_lower: List[str]) -> Tuple[str, float]:
        pod_name = args_lower[-1] if args_lower else ""
        if pod_name in self.pods:
            pod = self.pods[pod_name]
            return (
                f"Name: {pod.name}\n"
                f"Namespace: default\n"
                f"Status: {pod.status}\n"
                f"Restarts: {pod.restarts}\n"
                f"CPU: {pod.cpu}\n"
                f"Memory: {pod.mem}\n"
            ), 0.1
        return f"Error: pod '{pod_name}' not found", 0.0

    def _handle_rollout_restart(self, args_lower: List[str]) -> Tuple[str, float]:
        if "coredns" in args_lower and self.task_id == "dns_resolution":
            self.dns_issues = False
            self.metrics["network_latency"] = 15.0
            self.metrics["dns_failure_rate"] = 0.0
            return "deployment.apps/coredns restarted", 1.0
        return "Rollout restart initiated", 0.3

    def _handle_logs(self, cmd: str, args_lower: List[str]) -> Tuple[str, float]:
        if cmd != "logs":
            return None, 0.0

        pod_name = args_lower[0] if args_lower else ""
        if pod_name in self.pods:
            return "\n".join(self.pods[pod_name].logs), 0.2
        return f"Error: pod '{pod_name}' not found", 0.0

    def _handle_curl(self, cmd: str, args_lower: List[str]) -> Tuple[str, float]:
        if cmd != "curl":
            return None, 0.0

        url = args_lower[0] if args_lower else ""

        if "api-gateway" in url:
            for dep in self.DEPENDENCIES.get("api-gateway", []):
                if dep not in self.pods or self.pods[dep].status != "Running":
                    return f"HTTP/1.1 503 Service Unavailable (Backend {dep} unreachable)", 0.1

            if self.metrics.get("network_latency", 0) > 400:
                status = 504 if self.metrics["network_latency"] > 1000 else 500
                return f"HTTP/1.1 {status} Gateway Timeout (Latency: {self.metrics['network_latency']}ms)", 0.1

            if self.configmap_issues or self.secret_issues:
                return "HTTP/1.1 500 Internal Server Error (Config error)", 0.1

            return "HTTP/1.1 200 OK", 0.1

        return f"curl: (6) Could not resolve host: {url}", 0.0

    def _handle_kill(self, cmd: str, args_lower: List[str]) -> Tuple[str, float]:
        if cmd != "kill":
            return None, 0.0

        if "zombie" in args_lower and self.task_id == "cascading_failure":
            self.zombie_process_active = False
            self.metrics["network_latency"] = 15.0
            self.metrics["db_proxy_cpu"] = "15%"
            return "Process 8821 (zombie) terminated. Latency dropping.", 1.0
        return "Error: process not found", 0.0

    def _get_pods_output(self) -> str:
        output = "NAME              READY   STATUS             RESTARTS   AGE\n"
        for pod in self.pods.values():
            ready = "1/1" if pod.status == "Running" else "0/1"
            output += f"{pod.name:<17} {ready}     {pod.status:<18} {pod.restarts:<10} 1d\n"
        return output

    def _get_events_output(self) -> str:
        events = [
            "LAST SEEN   TYPE      REASON             MESSAGE",
            "5m          Warning   BackOff            Back-off restarting",
            "3m          Normal    Created            Created container",
        ]
        if self.network_policy_active:
            events.append("2m          Warning   NetworkPolicy       Packets blocked")
        return "\n".join(events)

    def _get_top_output(self) -> str:
        output = "NAME              CPU(cores)   MEMORY(bytes)\n"
        for name, pod in self.pods.items():
            cpu_val = pod.cpu.replace("m", "")
            output += f"{name:<17} {cpu_val:<13} 256Mi\n"
        return output

    def get_metrics(self) -> Dict[str, Any]:
        running = sum(1 for p in self.pods.values() if p.status == "Running")
        total = len(self.pods)
        health = running / total if total > 0 else 0.0

        api_functional = True
        if "api-gateway" not in self.pods or self.pods["api-gateway"].status != "Running":
            api_functional = False
        else:
            for dep in self.DEPENDENCIES.get("api-gateway", []):
                if dep not in self.pods or self.pods[dep].status != "Running":
                    api_functional = False
                    break

        if self.metrics.get("network_latency", 0) > 1000:
            api_functional = False
            health = min(health, 0.4)

        if self.configmap_issues or self.secret_issues:
            api_functional = False
            health = min(health, 0.5)

        if self.dns_issues:
            api_functional = False
            health = min(health, 0.5)

        # Drift simulation for OOM and Cascading failures
        if self.task_id == "oom_kill_leak" and self.pods.get("auth-service"):
            # Mock memory leak: increases slightly every time metrics are polled if not fixed
            if "2gi" not in self.pods["auth-service"].mem.lower():
                self.metrics["auth_service_mem"] = self.metrics.get("auth_service_mem", 256.0) + 128.0
                if self.metrics["auth_service_mem"] > 1024:
                    self.pods["auth-service"].status = "OOMKilled"
                    health = min(health, 0.5)
        
        if self.task_id == "cascading_failure" and self.zombie_process_active:
            # Mock cascading failure: restarts increase
            if "db-proxy" in self.pods:
                self.pods["db-proxy"].restarts += 1
                self.metrics["db_proxy_restarts"] = self.pods["db-proxy"].restarts
                self.metrics["network_latency"] = self.metrics.get("network_latency", 15.5) + 100.0

        return {
            "api_gateway_p99": f"{self.metrics.get('network_latency', 15.5) + 2}ms",
            "db_proxy_cpu": self.pods.get("db-proxy", Pod(name="db-proxy", status="Unknown")).cpu,
            "system_health": health,
            "api_gateway_functional": api_functional,
            "zombie_process_active": self.zombie_process_active,
            "network_policy_active": self.network_policy_active,
            "configmap_issues": bool(self.configmap_issues),
            "secret_issues": bool(self.secret_issues),
            "hpa_config": self.hpa_config,
            "pvc_status": self.pvc_status,
            "dns_issues": self.dns_issues,
            "error_rate": self.metrics.get("error_rate", 0.0),
            "dns_failure_rate": self.metrics.get("dns_failure_rate", 0.0),
            "image_pull_status": self.metrics.get("image_pull_status", "Success"),
            "cpu_utilization": self.metrics.get("cpu_utilization", 0.0),
            "replica_count": self.metrics.get("replica_count", 1),
            "auth_service_mem": self.metrics.get("auth_service_mem", 256.0),
            "db_proxy_restarts": self.metrics.get("db_proxy_restarts", 0),
            "_start_time": self.metrics.get("_start_time", 0.0)
        }

    def is_resolved(self) -> bool:
        metrics = self.get_metrics()
        
        # Base case: perfect health
        if metrics["system_health"] >= 1.0:
            return True
        
        # Specific resolution logic per task type
        if self.task_id == "cascading_failure":
            if not self.zombie_process_active and metrics["system_health"] >= 0.8:
                return True
        
        if self.task_id == "network_partition":
            if not self.network_policy_active:
                return True
        
        if self.task_id == "configmap_mismatch":
            if not self.configmap_issues:
                return True
        
        if self.task_id == "secret_mismatch":
            if not self.secret_issues:
                return True
        
        if self.task_id == "hpa_failure":
            if self.hpa_config.get("maxReplicas", 0) >= 5:
                return True
        
        if self.task_id == "dns_resolution":
            if not self.dns_issues:
                return True
        
        if self.task_id == "image_pull_backoff":
            if metrics["image_pull_status"] == "Success":
                return True

        if self.task_id == "oom_kill_leak":
            if "2gi" in self.pods.get("auth-service", Pod(name="auth-service", status="Unknown")).mem.lower():
                return True

        if self.task_id == "pv_orphan":
            if self.pvc_status == "Lost":
                return True
        
        return False
