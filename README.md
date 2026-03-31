# 🚀 Kube-SRE-Sim v2.0
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![OpenEnv 2026](https://img.shields.io/badge/OpenEnv-2026-blue.svg)](https://openenv.org)
[![Docker](https://img.shields.io/badge/Docker-Ready-blue.svg)](https://www.docker.com/)

**Kube-SRE-Sim v2.0** is an advanced, production-grade SRE benchmarking environment designed for evaluating AI agents on complex Kubernetes troubleshooting scenarios. It implements the **OpenEnv 2026** specification with a focus on Mixture-of-Experts (MoE) coordination and high-fidelity telemetry.

---

## 🏗️ Architecture

```mermaid
graph TD
    User((User/Agent)) -->|HTTP/REST| API[FastAPI Gateway]
    API -->|Manage| SM[Session Manager]
    API -->|Evaluate| RE[Reward Engine]
    API -->|Query| DB[(SQLite Persistence)]
    SM -->|Orchestrate| CS[Cluster Simulation]
    CS -->|10 Tasks| TR[Task Registry]
    
    subgraph "Inference Layer"
        Inf[Inference Engine] -->|MoE| Router[Specialist Router]
        Router -->|Sample| BoN[Best-of-N Sampler]
    end

    API -->|Prometheus| Prom[Metrics Server]
    API -->|Websocket| UI[Premium Dashboard]
```

---

## ✨ Key Features
- **10 Core SRE Tasks:** From `PodCrashLoop` to `CascadingFailures` and `Storage Orphans`.
- **Mixture-of-Experts (MoE):** Task routing to specialist agents with Best-of-N sampling logic.
- **Production-Grade API:** Structured logging (Loguru), rate-limiting, and SQLite persistence.
- **Premium Dashboard:** Cinematic glassmorphism UI with live telemetry and replay viewer.
- **Advanced Rewards:** Causal decomposition, anti-cheese rules, and semantic similarity scoring.
- **Observability:** Native Prometheus `/metrics` endpoint and real-time SSE telemetry.

---

## 🚀 Quick Start

### Using Docker (Recommended)
```bash
# 1. Clone and launch
docker-compose up -d

# 2. Access the stack
# API:       http://localhost:7860/docs
# Dashboard: http://localhost:7860/dashboard (mapped via Streamlit)
```

### Local Development
```bash
# Install dependencies
pip install -r requirements.txt

# Start the full stack
make dev
```

---

## 🤖 MoE Inference
Evaluate your agents using the built-in MoE engine:
```python
from inference import run_multi_agent_eval, AgentConfig

agents = [AgentConfig(name="SRE-Pro", model="gpt-4o")]
result = run_multi_agent_eval("pod_crash_loop", agents, mode="mixture_of_experts")
print(f"Agent Score: {result['result']['score']}")
```

---

## 📊 Task Registry
| ID | Category | Difficulty | Goal |
|---|---|---|---|
| `pod_crash_loop` | Pod Failures | Easy | Fix crashing api-gateway |
| `oom_kill_leak` | Resources | Medium | Scale memory limits |
| `network_partition` | Networking | Hard | Remove blocking NetPol |
| `cascading_failure` | Reliability | Expert | Kill zombie processes |
| ...and 6 more | ... | ... | ... |

---

## 🛠️ Developer Commands
- `make test`: Run full SRE benchmark test suite.
- `make lint`: Check code quality with ruff.
- `make docker-build`: Build production-ready images.
- `make clean`: Reset local DB and cache.

---

## 📜 License
Internal MIT License. See `LICENSE` for details.
