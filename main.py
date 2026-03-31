"""
main.py – Kube-SRE-Sim v2.0 Production API
============================================
FastAPI server implementing the OpenEnv 2026 specification.

Production features:
  • Structured JSON logging via loguru
  • Per-IP rate limiting via slowapi
  • SQLite persistence (engine.db)
  • Prometheus /metrics endpoint
  • Request correlation IDs
  • Full input validation error messages
  • Startup / shutdown lifecycle management
"""
from __future__ import annotations

import os
import sys
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional

# ── Logging setup (must happen before any import that logs) ───────────────────
from loguru import logger

logger.remove()
log_level = os.getenv("LOG_LEVEL", "INFO")
logger.add(
    sys.stderr,
    format=(
        "<green>{time:YYYY-MM-DD HH:mm:ss}</green> | "
        "<level>{level: <8}</level> | "
        "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> | "
        "rid={extra[rid]} | {message}"
    ),
    level=log_level,
    colorize=True,
    serialize=os.getenv("LOG_JSON", "false").lower() == "true",
)
logger = logger.bind(rid="startup")

from fastapi import FastAPI, HTTPException, Request, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, JSONResponse
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
import uvicorn

from models.action import Action
from models.observation import Observation
from engine.cluster import ClusterState
from engine.tasks import TASK_REGISTRY, Difficulty
from engine.rewards import RewardEngine
from engine.session import session_manager
from engine.config import get_config
from engine.db import db

cfg = get_config()

# ── Rate limiter ──────────────────────────────────────────────────────────────

limiter = Limiter(key_func=get_remote_address, default_limits=[f"{cfg.rate_limit_per_minute}/minute"])

# ── Prometheus counters ───────────────────────────────────────────────────────

try:
    from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST, REGISTRY
    _prom_available = True
    
    # Cleanup previously registered SRE metrics on Uvicorn reload
    for collector in list(REGISTRY._collector_to_names.keys()):
        if any(name.startswith("sre_") for name in REGISTRY._collector_to_names[collector]):
            REGISTRY.unregister(collector)

    sessions_total   = Counter("sre_sessions", "Total sessions created", ["task_id"])
    steps_total      = Counter("sre_steps",    "Total steps executed",    ["task_id"])
    rewards_hist     = Histogram("sre_step_reward",  "Reward per step",         ["task_id"])
    success_total    = Counter("sre_success",  "Successful resolutions",  ["task_id"])
except ImportError:
    _prom_available = False
    logger.warning("prometheus_client not installed; /metrics endpoint disabled")


# ── Lifespan ──────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting Kube-SRE-Sim v2.0 …")
    await db.connect()
    logger.success(f"Database connected → {cfg.db_path}")
    yield
    logger.info("Shutting down …")
    await db.close()


# ── App ───────────────────────────────────────────────────────────────────────

app = FastAPI(
    title="Kube-SRE-Sim v2.0",
    description=(
        "Production-grade AI Agent SRE Benchmarking Environment.\n\n"
        "Implements the **OpenEnv 2026** specification with 10 Kubernetes "
        "failure scenarios, Mixture-of-Experts agent support, progressive "
        "hints, time-pressure scoring, and real-time telemetry."
    ),
    version="2.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    contact={"name": "Kube-SRE-Sim Team"},
    license_info={"name": "MIT"},
    lifespan=lifespan,
)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Middleware: request correlation ID + logging ───────────────────────────────

@app.middleware("http")
async def correlation_middleware(request: Request, call_next):
    rid = request.headers.get("X-Request-ID", str(uuid.uuid4())[:8])
    start = time.perf_counter()
    with logger.contextualize(rid=rid):
        response = await call_next(request)
        elapsed = (time.perf_counter() - start) * 1000
        logger.info(f"{request.method} {request.url.path} → {response.status_code} ({elapsed:.1f}ms)")
        response.headers["X-Request-ID"] = rid
        return response


# ── Validation error handler ──────────────────────────────────────────────────

@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    errors = [
        {"field": " → ".join(str(e) for e in err["loc"]), "msg": err["msg"]}
        for err in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": "Validation error", "errors": errors})


# ── Request / Response Models ─────────────────────────────────────────────────

class SessionCreate(BaseModel):
    task_id: str = Field("pod_crash_loop", description="ID of the SRE challenge")
    agent_id: str = Field("default-agent", description="Unique agent identifier")
    agent_name: str = Field("Human", description="Display name for leaderboard")
    model: str = Field("N/A", description="LLM model name (for leaderboard)")
    time_limit: Optional[int] = Field(None, ge=30, le=3600, description="Override task time limit (seconds)")
    enable_hints: bool = Field(True, description="Enable progressive hint system")
    enable_time_pressure: bool = Field(False, description="Enable SLA-aware time scoring")


class StepRequest(BaseModel):
    session_id: str = Field(..., min_length=4, description="Session ID from /session/create")
    action: Action
    use_hint: bool = Field(False, description="Consume a hint level for this step")


class CompleteRequest(BaseModel):
    session_id: str = Field(..., description="Session ID")
    success: bool = Field(True, description="Task resolution outcome")

# ── Environment ───────────────────────────────────────────────────────────────

class Environment:
    """Per-session simulation instance."""

    def __init__(self, task_id: str, session_id: str | None = None) -> None:
        self.task_id    = task_id
        self.session_id = session_id
        self.state_manager = ClusterState(task_id)
        self.step_count    = 0
        task_info          = TASK_REGISTRY.get_task(task_id)
        self.max_steps     = cfg.max_steps
        self.time_limit    = task_info.get("time_limit", 300) if task_info else 300

    def reset(self) -> Observation:
        self.step_count    = 0
        self.state_manager = ClusterState(self.task_id)
        logger.debug(f"Environment reset | task={self.task_id} session={self.session_id}")
        return self._get_obs("Cluster Reset. System state initialized.", 0)

    def step(self, action: Action, time_elapsed: float = 0.0) -> tuple:
        self.step_count += 1
        output, reward_signal = self.state_manager.apply_action(action.command, action.args)
        metrics = self.state_manager.get_metrics()

        reward, reward_details = RewardEngine.calculate_reward(
            command=action.command,
            args=action.args,
            task_id=self.task_id,
            step_count=self.step_count,
            system_health=metrics.get("system_health", 0.0),
            diagnostic_flags=self.state_manager.diagnostic_flags,
            hints_used=0,
            time_elapsed=time_elapsed,
            task_time_limit=self.time_limit,
        )

        is_fixed = self.state_manager.is_resolved()
        if is_fixed:
            reward = 1.0 - (0.01 * self.step_count)
            if reward_details.get("is_optimal"):
                reward = min(1.5, reward + 0.2)

        if self.session_id:
            session_manager.record_action(
                self.session_id, action.command, action.args,
                output, reward, reward_details,
            )

        done = is_fixed or reward_signal == -5.0 or self.step_count >= self.max_steps
        obs  = self._get_obs(output, 0 if reward_signal >= 0 else 1)
        obs.done = done

        logger.debug(
            f"Step {self.step_count}/{self.max_steps} | "
            f"cmd={action.command} {action.args} | reward={reward:.3f} | done={done}"
        )

        info = {
            "reward_details": reward_details,
            "step_count":     self.step_count,
            "is_resolved":    is_fixed,
            "metrics":        metrics,
        }
        return obs, reward, done, info

    def _get_obs(self, output: str, status_code: int) -> Observation:
        return Observation(
            output=output,
            status_code=status_code,
            metrics=self.state_manager.get_metrics(),
            done=False,
        )


environments: Dict[str, Environment] = {}


# ── Helper: persist session to DB ─────────────────────────────────────────────

async def _persist_session(session_id: str, result: Any) -> None:
    """Fire-and-forget DB write after session completion."""
    try:
        session = session_manager.get_session(session_id)
        if not session:
            return
        r = result.__dict__ if hasattr(result, "__dict__") else {}
        await db.save_session({
            "id":           session_id,
            "task_id":      session.get("task_id", ""),
            "agent_id":     session.get("agent_id", ""),
            "agent_name":   session.get("agent_name", ""),
            "model":        session.get("model", ""),
            "score":        r.get("score", 0.0),
            "steps":        r.get("steps", 0),
            "time_taken":   r.get("time_taken", 0.0),
            "hints_used":   r.get("hints_used", 0),
            "success":      1 if r.get("success") else 0,
            "created_at":   session.get("created_at", time.time()),
            "completed_at": time.time(),
        })
        await db.add_leaderboard_entry({
            "session_id": session_id,
            "agent_name": session.get("agent_name", ""),
            "task_id":    session.get("task_id", ""),
            "score":      r.get("score", 0.0),
            "steps":      r.get("steps", 0),
            "time_taken": r.get("time_taken", 0.0),
            "hints_used": r.get("hints_used", 0),
            "success":    1 if r.get("success") else 0,
            "model":      session.get("model", ""),
            "created_at": time.time(),
        })
    except Exception as e:
        logger.error(f"DB persist error for session {session_id}: {e}")


# ═══════════════════════════════════════════════════════════════════════════════
# Routes
# ═══════════════════════════════════════════════════════════════════════════════

@app.get("/", tags=["Meta"])
async def root() -> Dict[str, Any]:
    return {
        "status":      "online",
        "environment": "Kube-SRE-Sim v2.0",
        "version":     "2.0.0",
        "openenv":     "2026",
        "features": [
            "multi_agent", "mixture_of_experts", "leaderboard", "hints",
            "time_pressure", "telemetry_export", "10_tasks", "metrics_dashboard",
            "prometheus", "sqlite_persistence",
        ],
    }


@app.get("/health", tags=["Meta"])
async def health() -> Dict[str, Any]:
    return {
        "status":          "healthy",
        "tasks":           list(TASK_REGISTRY.TASKS.keys()),
        "total_tasks":     len(TASK_REGISTRY.TASKS),
        "active_sessions": len(environments),
        "discovery_ready": True,
        "db_connected":    db._conn is not None,
    }


@app.get("/metrics", tags=["Observability"])
async def prometheus_metrics():
    if not _prom_available:
        raise HTTPException(503, "prometheus_client not installed")
    return StreamingResponse(
        iter([generate_latest()]), media_type=CONTENT_TYPE_LATEST
    )


# ── Tasks ─────────────────────────────────────────────────────────────────────

@app.get("/tasks", tags=["Catalog"])
@limiter.limit("120/minute")
async def get_tasks(
    request: Request,
    difficulty: Optional[str] = None,
    category: Optional[str] = None,
) -> Dict[str, Any]:
    if difficulty:
        try:
            diff = Difficulty(difficulty.lower())
            task_ids = TASK_REGISTRY.get_tasks_by_difficulty(diff)
        except ValueError:
            raise HTTPException(400, f"Invalid difficulty '{difficulty}'. Valid: easy, medium, hard, expert")
    elif category:
        task_ids = TASK_REGISTRY.get_tasks_by_category(category)
    else:
        return {"tasks": TASK_REGISTRY.get_all_tasks(), "count": len(TASK_REGISTRY.TASKS)}

    tasks = []
    for tid in task_ids:
        t = TASK_REGISTRY.get_task(tid)
        if t:
            tasks.append({
                "id": tid, "name": t["name"], "description": t["description"],
                "difficulty": t["difficulty"].value, "category": t["category"],
                "time_limit": t["time_limit"],
            })
    return {"tasks": tasks, "count": len(tasks)}


# ── Session lifecycle ─────────────────────────────────────────────────────────

@app.post("/session/create", tags=["Session"])
@limiter.limit("30/minute")
async def create_session(request: Request, body: SessionCreate) -> Dict[str, Any]:
    if len(environments) >= cfg.max_sessions:
        raise HTTPException(503, f"Server at capacity ({cfg.max_sessions} max sessions). Try again later.")

    task_info = TASK_REGISTRY.get_task(body.task_id)
    if not task_info:
        raise HTTPException(404, f"Task '{body.task_id}' not found. GET /tasks for available tasks.")

    time_limit = body.time_limit or task_info.get("time_limit", 300)

    session_id = session_manager.create_session(
        task_id=body.task_id,
        agent_id=body.agent_id,
        agent_name=body.agent_name,
        model=body.model,
        time_limit=time_limit,
        enable_hints=body.enable_hints,
        enable_time_pressure=body.enable_time_pressure,
    )

    env = Environment(body.task_id, session_id)
    environments[session_id] = env
    obs = env.reset()

    if _prom_available:
        sessions_total.labels(task_id=body.task_id).inc()

    logger.info(f"Session created | id={session_id} task={body.task_id} agent={body.agent_name}")

    return {
        "session_id":  session_id,
        "observation": obs,
        "task_info": {
            "id":          body.task_id,
            "name":        task_info["name"],
            "description": task_info["description"],
            "difficulty":  task_info["difficulty"].value,
            "category":    task_info["category"],
            "time_limit":  time_limit,
            "hint":        task_info["hint"] if body.enable_hints else None,
        },
    }


@app.post("/session/step", tags=["Session"])
@limiter.limit("120/minute")
async def step(
    request: Request, body: StepRequest, background_tasks: BackgroundTasks
) -> Dict[str, Any]:
    if body.session_id not in environments:
        raise HTTPException(404, f"Session '{body.session_id}' not found or already completed.")

    env = environments[body.session_id]

    if session_manager.is_time_expired(body.session_id):
        result = session_manager.complete_session(body.session_id, success=False)
        del environments[body.session_id]
        background_tasks.add_task(_persist_session, body.session_id, result)
        return {
            "observation": env._get_obs("⏰ Time limit exceeded! Session terminated.", 1),
            "reward":      0.0,
            "done":        True,
            "info":        {"reason": "time_exceeded", "result": result.__dict__},
        }

    time_elapsed = time.time() - env.state_manager.metrics.get("_start_time", time.time())
    obs, reward, done, info = env.step(body.action, time_elapsed)

    if _prom_available:
        steps_total.labels(task_id=env.task_id).inc()
        rewards_hist.labels(task_id=env.task_id).observe(reward)

    if done:
        success = info.get("is_resolved", False)
        result  = session_manager.complete_session(body.session_id, success=success)
        del environments[body.session_id]
        info["result"] = result.__dict__
        background_tasks.add_task(_persist_session, body.session_id, result)
        if success and _prom_available:
            success_total.labels(task_id=env.task_id).inc()
        logger.info(f"Session completed | id={body.session_id} success={success} score={reward:.3f}")

    hint = None
    if body.use_hint and not done:
        hint = session_manager.use_hint(body.session_id)

    return {
        "observation":    obs,
        "reward":         round(reward, 4),
        "done":           done,
        "info":           info,
        "hint":           hint,
        "time_remaining": session_manager.get_time_remaining(body.session_id),
    }


@app.post("/session/reset", tags=["Session"])
async def reset_session(session_id: str) -> Dict[str, Any]:
    if session_id in environments:
        del environments[session_id]
    session = session_manager.get_session(session_id)
    if not session:
        raise HTTPException(404, "Session not found")
    task_id = session["task_id"]
    env = Environment(task_id, session_id)
    environments[session_id] = env
    obs = env.reset()
    return {"session_id": session_id, "observation": obs}


@app.post("/session/complete", tags=["Session"])
async def complete_session(
    body: CompleteRequest, background_tasks: BackgroundTasks
) -> Dict[str, Any]:
    session_id = body.session_id
    success = body.success
    env = environments.pop(session_id, None)
    result = session_manager.complete_session(session_id, success=success)
    background_tasks.add_task(_persist_session, session_id, result)
    return {"result": result.__dict__, "message": "Session completed successfully"}


@app.get("/session/{session_id}/hints", tags=["Session"])
async def get_hint(session_id: str) -> Dict[str, Any]:
    hint = session_manager.use_hint(session_id)
    return {"hint": hint, "message": "No more hints available" if hint is None else "Hint retrieved"}


@app.get("/session/{session_id}/time", tags=["Session"])
async def get_time_info(session_id: str) -> Dict[str, Any]:
    remaining = session_manager.get_time_remaining(session_id)
    if remaining is None:
        return {"time_pressure_enabled": False}
    session_obj = session_manager.get_session(session_id)
    task_info   = TASK_REGISTRY.get_task(session_obj["task_id"]) if session_obj else None
    difficulty  = task_info.get("difficulty", Difficulty.MEDIUM).value if task_info else "medium"
    time_pressure = session_manager.time_pressure
    return {
        "time_pressure_enabled": True,
        "time_remaining":        remaining,
        "time_display":          time_pressure.get_remaining_time_display(remaining),
        "time_rating":           time_pressure.get_time_rating(
            (session_obj["time_limit"] - remaining) if session_obj else 0, difficulty
        ),
        "is_expired": session_manager.is_time_expired(session_id),
    }


# ── Leaderboard ───────────────────────────────────────────────────────────────

@app.get("/leaderboard", tags=["Analytics"])
async def get_leaderboard(task_id: Optional[str] = None, limit: int = 10) -> Dict[str, Any]:
    # Try DB first, fall back to in-memory
    try:
        entries = await db.get_leaderboard(task_id=task_id, limit=limit)
        if entries:
            return {"entries": entries, "count": len(entries), "source": "db"}
    except Exception:
        pass
    top = session_manager.leaderboard.get_top(n=limit, task_id=task_id)
    return {"entries": [e.__dict__ for e in top], "count": len(top), "source": "memory"}


@app.get("/leaderboard/stats", tags=["Analytics"])
async def get_leaderboard_stats(agent_id: Optional[str] = None) -> Dict[str, Any]:
    try:
        return await db.get_stats(agent_name=agent_id)
    except Exception:
        return session_manager.leaderboard.get_stats(agent_id)


# ── Telemetry ─────────────────────────────────────────────────────────────────

@app.get("/telemetry/exports", tags=["Analytics"])
async def get_telemetry_exports() -> Dict[str, Any]:
    history = session_manager.telemetry.get_export_history()
    return {"exports": history, "count": len(history)}


@app.get("/telemetry/export/{session_id}", tags=["Analytics"])
async def export_session_telemetry(session_id: str) -> Dict[str, Any]:
    # Try DB first
    try:
        actions = await db.get_session_actions(session_id)
        if actions:
            return {"session_id": session_id, "actions": actions, "source": "db"}
    except Exception:
        pass
    session = session_manager.get_session(session_id)
    if not session:
        return {"error": "Session not found", "session_id": session_id}
    return {"session_id": session_id, "metrics": session["metrics"], "reward_history": session["reward_history"]}


@app.get("/telemetry/export/{session_id}/download", tags=["Analytics"])
async def download_session(session_id: str):
    """Download session as a JSON file."""
    import json
    try:
        session = session_manager.get_session(session_id)
        actions = await db.get_session_actions(session_id)
        payload = json.dumps({"session": session, "actions": actions}, default=str, indent=2)
        return StreamingResponse(
            iter([payload]),
            media_type="application/json",
            headers={"Content-Disposition": f"attachment; filename=session_{session_id[:8]}.json"},
        )
    except Exception as e:
        raise HTTPException(500, str(e))


# ── State & logs ──────────────────────────────────────────────────────────────

@app.get("/state/{session_id}", tags=["Session"])
async def get_state(session_id: str) -> Dict[str, Any]:
    if session_id not in environments:
        raise HTTPException(404, "Session not found")
    env = environments[session_id]
    return {
        "session_id":       session_id,
        "task_id":          env.task_id,
        "step_count":       env.step_count,
        "pods":             {n: p.model_dump() for n, p in env.state_manager.pods.items()},
        "metrics":          env.state_manager.get_metrics(),
        "diagnostic_flags": env.state_manager.diagnostic_flags,
    }


@app.get("/logs/{session_id}", tags=["Session"])
async def stream_logs(session_id: str, pod_name: str = "api-gateway") -> StreamingResponse:
    if session_id not in environments:
        raise HTTPException(404, "Session not found")
    env = environments[session_id]
    if pod_name not in env.state_manager.pods:
        raise HTTPException(404, f"Pod '{pod_name}' not found")
    def log_generator():
        for log in env.state_manager.pods[pod_name].logs:
            yield f"{log}\n"
    return StreamingResponse(log_generator(), media_type="text/plain")


@app.get("/metrics/realtime/{session_id}", tags=["Observability"])
async def realtime_metrics(session_id: str) -> StreamingResponse:
    if session_id not in environments:
        raise HTTPException(404, "Session not found")

    async def generator():
        import asyncio, json
        env = environments.get(session_id)
        while env and session_id in environments:
            metrics = env.state_manager.get_metrics()
            yield f"data: {json.dumps(metrics)}\n\n"
            await asyncio.sleep(1)

    return StreamingResponse(generator(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


# ── Multi-agent ───────────────────────────────────────────────────────────────

@app.get("/multi-agent/status", tags=["Inference"])
async def multi_agent_status() -> Dict[str, Any]:
    return {
        "supported":           True,
        "max_agents":          8,
        "coordination_modes":  ["sequential", "parallel", "supervisor", "mixture_of_experts"],
        "moe_specialists": [
            "Pod Failures", "Networking", "Resource Management",
            "Configuration", "Security", "Auto-scaling", "Storage", "Image Management",
        ],
        "best_of_n_samples":   cfg.moe_best_of_n,
        "description": (
            "Kube-SRE-Sim supports multi-agent collaboration with a Mixture-of-Experts "
            "router that assigns specialist agents per task category."
        ),
    }


# ── Docs helper ───────────────────────────────────────────────────────────────

@app.get("/docs/enhanced", tags=["Meta"])
async def enhanced_docs() -> Dict[str, Any]:
    return {
        "endpoints": {
            "POST /session/create":       "Create evaluation session",
            "POST /session/step":         "Execute action",
            "POST /session/reset":        "Reset session",
            "POST /session/complete":     "Manually complete session",
            "GET  /session/{id}/hints":   "Get next hint",
            "GET  /session/{id}/time":    "Time remaining + SLA rating",
            "GET  /state/{id}":           "Full cluster state snapshot",
            "GET  /leaderboard":          "Top scores (DB-backed)",
            "GET  /leaderboard/stats":    "Win rate, avg score, etc.",
            "GET  /tasks":                "List challenges (filter by difficulty/category)",
            "GET  /metrics/realtime/{id}":"SSE real-time metrics stream",
            "GET  /metrics":              "Prometheus metrics",
            "GET  /telemetry/exports":    "Session export list",
            "GET  /telemetry/export/{id}/download": "Download session JSON",
            "GET  /multi-agent/status":   "MoE agent capabilities",
            "GET  /health":               "Readiness probe",
        },
    }


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    uvicorn.run(
        "main:app",
        host=cfg.host,
        port=cfg.port,
        log_level=cfg.log_level.lower(),
        reload=cfg.debug,
        access_log=False,  # handled by our correlation middleware
    )
