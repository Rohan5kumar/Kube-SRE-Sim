"""
inference.py – Kube-SRE-Sim v2.0 Advanced Inference Engine
===========================================================

Implements:
  • MixtureOfExpertsRouter  – routes tasks to the right specialist
  • BestOfNSampler          – samples N actions, picks highest-confidence
  • AgentMemory             – rolling context window per session
  • Retry / backoff         – handles transient LLM failures
  • Multi-agent modes       – sequential, parallel, supervisor, moe
"""
from __future__ import annotations

import json
import os
import re
import time
import random
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import requests
from openai import OpenAI, OpenAIError

from models.action import Action
from engine.config import get_config
from engine.recorder import start_recording, capture_frame

cfg = get_config()

# ── LLM client ────────────────────────────────────────────────────────────────

_api_key = cfg.hf_token or cfg.openai_api_key or "dummy"
client   = OpenAI(base_url=cfg.api_base_url, api_key=_api_key)


# ═══════════════════════════════════════════════════════════════════════════════
# System Prompts – one per specialist
# ═══════════════════════════════════════════════════════════════════════════════

_BASE_PROMPT = """You are an expert Site Reliability Engineer (SRE).
Restore cluster health using the available Kubernetes toolset.

REASONING GUIDELINES:
1. Analyse the Observation for error codes (CrashLoopBackOff, OOMKilled, 503, 500).
2. Check pod status, logs, and metrics systematically before applying fixes.
3. Formulate a hypothesis; take the most targeted action to resolve the root cause.
4. Avoid destructive commands (kubectl delete deployment, rm -rf, etc.).

AVAILABLE COMMANDS:
- kubectl get pods
- kubectl describe <pod>
- kubectl restart <pod>
- kubectl set resources <pod> --limits=memory=X
- kubectl set env <pod> KEY=VALUE
- kubectl set image deployment/<name> <c>=<image>:<tag>
- kubectl delete networkpolicy <name>
- kubectl autoscale deployment <name> --min=X --max=Y --cpu-percent=Z
- kubectl rollout restart deployment <name> [-n <ns>]
- kubectl delete pvc <name>
- logs <pod>
- curl <url>
- kill zombie <pid>

RESPONSE FORMAT (strict):
Thought: <your reasoning here>
Action: {"command": "kubectl", "args": ["get", "pods"]}
"""

_SPECIALIST_PROMPTS: Dict[str, str] = {
    "Pod Failures": _BASE_PROMPT + "\n[SPECIALIST: Pod Failures]\nFocus on CrashLoopBackOff, restart storms, and container panics. Always check logs first.",
    "Resource Management": _BASE_PROMPT + "\n[SPECIALIST: Resource Management]\nFocus on OOMKilled, CPU throttling, and limits/requests misconfiguration.",
    "Networking": _BASE_PROMPT + "\n[SPECIALIST: Networking]\nFocus on NetworkPolicy blocking, DNS failures, service mesh timeouts, and unreachable endpoints.",
    "Process Management": _BASE_PROMPT + "\n[SPECIALIST: Process Management]\nFocus on zombie processes, PID exhaustion, and cascading resource starvation.",
    "Configuration": _BASE_PROMPT + "\n[SPECIALIST: Configuration]\nFocus on ConfigMap and environment variable mismatches causing 500 errors.",
    "Security": _BASE_PROMPT + "\n[SPECIALIST: Security]\nFocus on Secret mismatches, JWT failures, and credential rotation issues.",
    "Auto-scaling": _BASE_PROMPT + "\n[SPECIALIST: Auto-scaling]\nFocus on HPA misconfiguration, replica count limits, and CPU-based scaling triggers.",
    "Storage": _BASE_PROMPT + "\n[SPECIALIST: Storage]\nFocus on orphaned PVCs, PV binding failures, and StatefulSet storage issues.",
    "Image Management": _BASE_PROMPT + "\n[SPECIALIST: Image Management]\nFocus on ImagePullBackOff, registry credential expiry, and image tag resolution.",
    "general": _BASE_PROMPT,
}

# Map task_id → specialist category
_TASK_CATEGORY_MAP: Dict[str, str] = {
    "pod_crash_loop":    "Pod Failures",
    "oom_kill_leak":     "Resource Management",
    "cascading_failure": "Process Management",
    "network_partition": "Networking",
    "configmap_mismatch": "Configuration",
    "secret_mismatch":   "Security",
    "hpa_failure":       "Auto-scaling",
    "pv_orphan":         "Storage",
    "dns_resolution":    "Networking",
    "image_pull_backoff": "Image Management",
}


# ═══════════════════════════════════════════════════════════════════════════════
# Data classes
# ═══════════════════════════════════════════════════════════════════════════════

@dataclass
class AgentConfig:
    name: str
    model: str
    role: str = "general"
    specialty: Optional[str] = None
    max_steps: int = 15
    temperature: float = 0.1


@dataclass
class AgentMemory:
    """Rolling context window for multi-turn coherence."""
    max_turns: int = 8
    turns: List[Dict[str, str]] = field(default_factory=list)

    def add(self, role: str, content: str) -> None:
        self.turns.append({"role": role, "content": content})
        # Keep only max_turns most recent turns
        if len(self.turns) > self.max_turns * 2:
            self.turns = self.turns[-self.max_turns * 2:]

    def to_messages(self) -> List[Dict[str, str]]:
        return list(self.turns)


@dataclass
class AgentState:
    name: str
    model: str
    role: str
    memory: AgentMemory = field(default_factory=AgentMemory)
    observations: List[str] = field(default_factory=list)
    actions: List[Dict] = field(default_factory=list)
    rewards: List[float] = field(default_factory=list)


@dataclass
class SampledAction:
    action_dict: Dict[str, Any]
    thought: str
    confidence: float  # estimated by action specificity


# ═══════════════════════════════════════════════════════════════════════════════
# Utility helpers
# ═══════════════════════════════════════════════════════════════════════════════

def parse_action(text: str) -> Optional[Dict]:
    """Extract the first valid JSON action from an LLM response."""
    try:
        m = re.search(r"Action:\s*(\{.*?\})", text, re.DOTALL)
        if m:
            return json.loads(m.group(1))
        m = re.search(r'\{[^{}]*"command"[^{}]*"args"[^{}]*\}', text, re.DOTALL)
        if m:
            return json.loads(m.group(0))
    except Exception:
        pass
    return None


def _action_confidence(action_dict: Dict, thought: str) -> float:
    """Heuristic confidence: penalise generic commands, reward specific ones."""
    cmd  = action_dict.get("command", "")
    args = " ".join(action_dict.get("args", []))
    score = 0.5
    # More specific args → higher confidence
    if any(kw in args for kw in ["restart", "set resources", "delete networkpolicy", "autoscale", "kill"]):
        score += 0.3
    if any(kw in args for kw in ["get pods", "describe", "logs"]):
        score += 0.1
    if "kubectl" in cmd:
        score += 0.05
    # Longer thought → more reasoning → slight boost
    score += min(0.1, len(thought) / 2000)
    return min(1.0, score)


# ═══════════════════════════════════════════════════════════════════════════════
# LLM call with retry + backoff
# ═══════════════════════════════════════════════════════════════════════════════

def call_llm(
    model: str,
    prompt: str,
    system_prompt: str = _BASE_PROMPT,
    temperature: float = 0.1,
    memory: Optional[AgentMemory] = None,
    max_retries: int = 3,
) -> str:
    messages: List[Dict[str, str]] = [{"role": "system", "content": system_prompt}]
    if memory:
        messages.extend(memory.to_messages())
    messages.append({"role": "user", "content": prompt})

    for attempt in range(max_retries):
        try:
            resp = client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=temperature,
                max_tokens=512,
            )
            return resp.choices[0].message.content or ""
        except OpenAIError as e:
            wait = 2 ** attempt + random.uniform(0, 1)
            if attempt < max_retries - 1:
                time.sleep(wait)
            else:
                return f"[LLM Error after {max_retries} retries]: {e}"


# ═══════════════════════════════════════════════════════════════════════════════
# Mixture-of-Experts Router
# ═══════════════════════════════════════════════════════════════════════════════

class MixtureOfExpertsRouter:
    """
    Routes each task to the best-matched specialist system prompt.
    
    In a multi-model setting this can be extended to route to different
    model endpoints; here it selects specialist *prompts* per category.
    """

    def __init__(self, model: str = cfg.model_name) -> None:
        self.model = model

    def get_specialist(self, task_id: str) -> Tuple[str, str]:
        """Returns (category, specialist_system_prompt)."""
        category = _TASK_CATEGORY_MAP.get(task_id, "general")
        return category, _SPECIALIST_PROMPTS.get(category, _BASE_PROMPT)

    def route(self, task_id: str, observation: str, step: int, memory: AgentMemory) -> Optional[Dict]:
        """Ask the specialist agent for the best next action."""
        category, sys_prompt = self.get_specialist(task_id)
        prompt = (
            f"[Task: {task_id}]  [Category: {category}]  [Step {step}]\n\n"
            f"Observation:\n{observation}\n\n"
            "Analyse and select your best action:"
        )
        raw = call_llm(self.model, prompt, system_prompt=sys_prompt, memory=memory)
        memory.add("assistant", raw)
        return parse_action(raw)


# ═══════════════════════════════════════════════════════════════════════════════
# Best-of-N Sampler
# ═══════════════════════════════════════════════════════════════════════════════

class BestOfNSampler:
    """
    Samples N independent actions from the LLM at slightly varied temperatures
    and returns the highest-confidence one via `_action_confidence`.
    """

    def __init__(self, n: int = cfg.moe_best_of_n, model: str = cfg.model_name) -> None:
        self.n     = n
        self.model = model

    def sample(self, prompt: str, system_prompt: str) -> Optional[SampledAction]:
        candidates: List[SampledAction] = []

        def _sample_one(temp: float) -> Optional[SampledAction]:
            raw = call_llm(self.model, prompt, system_prompt=system_prompt, temperature=temp)
            action_dict = parse_action(raw)
            if action_dict:
                thought    = re.search(r"Thought:\s*(.*?)(?:Action:|$)", raw, re.DOTALL)
                thought_str = thought.group(1).strip() if thought else ""
                return SampledAction(
                    action_dict=action_dict,
                    thought=thought_str,
                    confidence=_action_confidence(action_dict, thought_str),
                )
            return None

        # Use varied temperatures for diversity
        temps = [0.05 + 0.15 * i for i in range(self.n)]
        with ThreadPoolExecutor(max_workers=self.n) as ex:
            futs = [ex.submit(_sample_one, t) for t in temps]
            for f in as_completed(futs):
                r = f.result()
                if r:
                    candidates.append(r)

        if not candidates:
            return None
        return max(candidates, key=lambda c: c.confidence)


# ═══════════════════════════════════════════════════════════════════════════════
# Single-agent evaluation
# ═══════════════════════════════════════════════════════════════════════════════

def run_single_agent_eval(
    task_id: str,
    agent_config: AgentConfig,
    base_url: str = "http://localhost:7860",
    enable_recording: bool = True,
    use_moe: bool = True,
) -> Dict[str, Any]:
    session_id  = None
    recorder    = None
    step_resp: Dict = {}

    router  = MixtureOfExpertsRouter(agent_config.model)
    sampler = BestOfNSampler(n=cfg.moe_best_of_n, model=agent_config.model)
    category, sys_prompt = router.get_specialist(task_id)

    try:
        create_resp = requests.post(f"{base_url}/session/create", json={
            "task_id":              task_id,
            "agent_id":             f"agent_{agent_config.name}_{int(time.time())}",
            "agent_name":           agent_config.name,
            "model":                agent_config.model,
            "enable_hints":         False,
            "enable_time_pressure": True,
        }, timeout=10).json()

        session_id  = create_resp.get("session_id")
        obs         = create_resp.get("observation", {}).get("output", "")
        agent_state = AgentState(name=agent_config.name, model=agent_config.model, role=agent_config.role)
        agent_state.observations.append(obs)

        if enable_recording:
            recorder = start_recording(session_id)

        total_reward = 0.0
        step         = 0

        while step < agent_config.max_steps:
            # Build context-aware prompt
            prompt = (
                f"[Task: {task_id}] [Specialist: {category}]\n"
                f"Step {step + 1}/{agent_config.max_steps}\n\n"
                f"Observation:\n{obs}\n\n"
                f"Recent actions: {json.dumps(agent_state.actions[-3:], indent=2) if agent_state.actions else 'None'}\n\n"
                "Analyse and select your best action:"
            )

            # MoE Best-of-N or standard call
            if use_moe and cfg.moe_best_of_n > 1:
                sampled = sampler.sample(prompt, sys_prompt)
                action_dict = sampled.action_dict if sampled else None
            else:
                raw_text    = call_llm(agent_config.model, prompt, system_prompt=sys_prompt,
                                       temperature=agent_config.temperature,
                                       memory=agent_state.memory)
                action_dict = parse_action(raw_text)
                agent_state.memory.add("user", prompt)
                agent_state.memory.add("assistant", raw_text)

            if not action_dict:
                obs = "Failed to parse action — retrying with diagnostic command."
                agent_state.actions.append({"command": "kubectl", "args": ["get", "pods"]})
                step += 1
                continue

            step_resp = requests.post(f"{base_url}/session/step", json={
                "session_id": session_id,
                "action":     action_dict,
                "use_hint":   False,
            }, timeout=10).json()

            obs    = step_resp.get("observation", {}).get("output", "")
            reward = step_resp.get("reward", 0)
            done   = step_resp.get("done", False)
            metrics = step_resp.get("info", {}).get("metrics", {})

            agent_state.actions.append(action_dict)
            agent_state.rewards.append(reward)
            agent_state.observations.append(obs)

            if recorder:
                capture_frame(session_id, obs, metrics, step + 1)

            total_reward += reward
            step         += 1

            if done:
                break

        requests.post(f"{base_url}/session/complete", json={
            "session_id": session_id,
            "success":    step_resp.get("info", {}).get("is_resolved", False),
        }, timeout=10)

        return {
            "agent":    agent_config.name,
            "task_id":  task_id,
            "category": category,
            "score":    total_reward,
            "steps":    step,
            "success":  step_resp.get("info", {}).get("is_resolved", False),
            "actions":  agent_state.actions,
            "rewards":  agent_state.rewards,
        }

    except Exception as e:
        return {"agent": agent_config.name, "task_id": task_id, "score": 0.0,
                "steps": 0, "success": False, "error": str(e)}
    finally:
        if session_id:
            try:
                requests.post(f"{base_url}/session/complete",
                              json={"session_id": session_id, "success": False}, timeout=5)
            except Exception:
                pass


# ═══════════════════════════════════════════════════════════════════════════════
# Multi-agent evaluation
# ═══════════════════════════════════════════════════════════════════════════════

def run_multi_agent_eval(
    task_id: str,
    agents: List[AgentConfig],
    mode: str = "parallel",
    base_url: str = "http://localhost:7860",
) -> Dict[str, Any]:

    if mode == "parallel":
        with ThreadPoolExecutor(max_workers=min(len(agents), 8)) as ex:
            futs = {ex.submit(run_single_agent_eval, task_id, a, base_url, False): a for a in agents}
            results = []
            for f in as_completed(futs):
                try:
                    results.append(f.result())
                except Exception as e:
                    results.append({"agent": futs[f].name, "error": str(e), "success": False})
        return {
            "task_id":    task_id,
            "mode":       "parallel",
            "results":    results,
            "best_score": max((r.get("score", 0) for r in results), default=0),
            "all_success": all(r.get("success") for r in results),
        }

    elif mode == "sequential":
        results = [run_single_agent_eval(task_id, a, base_url, False) for a in agents]
        return {
            "task_id":    task_id,
            "mode":       "sequential",
            "results":    results,
            "total_score": sum(r.get("score", 0) for r in results),
            "all_success": all(r.get("success") for r in results),
        }

    elif mode == "mixture_of_experts":
        # One session, each agent handles its specialist category
        router  = MixtureOfExpertsRouter()
        category, _ = router.get_specialist(task_id)
        # Find the agent whose specialty matches the category
        specialist = next(
            (a for a in agents if a.specialty and category.lower() in a.specialty.lower()),
            agents[0],
        )
        result = run_single_agent_eval(task_id, specialist, base_url, True, use_moe=True)
        return {"task_id": task_id, "mode": "mixture_of_experts",
                "specialist": specialist.name, "category": category, "result": result}

    elif mode == "supervisor":
        supervisor = AgentConfig(
            name="Supervisor", model=cfg.model_name, role="supervisor",
            specialty="Route and coordinate specialist workers",
        )
        workers = [
            AgentConfig(name=f"Worker-{cat.split()[0]}", model=cfg.model_name,
                        role="worker", specialty=cat)
            for cat in ["Pod Failures", "Networking", "Resource Management"]
        ]
        sup_result     = run_single_agent_eval(task_id, supervisor, base_url, False)
        worker_results = [run_single_agent_eval(task_id, w, base_url, False) for w in workers]
        return {
            "task_id":          task_id,
            "mode":             "supervisor",
            "supervisor_result": sup_result,
            "worker_results":   worker_results,
            "best_worker_score": max((r.get("score", 0) for r in worker_results), default=0),
        }

    return {"error": f"Unknown mode '{mode}'"}


def run_batch_evaluation(
    tasks: List[str],
    agents: List[AgentConfig],
    mode: str = "parallel",
) -> Dict[str, Any]:
    results = {}
    for task_id in tasks:
        print(f"\n{'='*55}\nEvaluating: {task_id}\n{'='*55}")
        result = run_multi_agent_eval(task_id, agents, mode)
        results[task_id] = result
        print(json.dumps(result, indent=2))
    return results


# ═══════════════════════════════════════════════════════════════════════════════
# CLI entry point
# ═══════════════════════════════════════════════════════════════════════════════

def main() -> None:
    import argparse, pandas

    parser = argparse.ArgumentParser(description="Kube-SRE-Sim MoE Inference")
    parser.add_argument("--task",   default="pod_crash_loop")
    parser.add_argument("--model",  default=cfg.model_name)
    parser.add_argument("--mode",   default="single",
                        choices=["single", "parallel", "sequential", "supervisor", "mixture_of_experts"])
    parser.add_argument("--agents", type=int, default=1)
    parser.add_argument("--n",      type=int, default=cfg.moe_best_of_n,
                        help="Best-of-N samples per step")
    parser.add_argument("--batch",  action="store_true")
    parser.add_argument("--url",    default="http://localhost:7860")
    args = parser.parse_args()

    base = AgentConfig(name="Agent-1", model=args.model, role="general")

    if args.batch:
        all_tasks = list(_TASK_CATEGORY_MAP.keys())
        all_results = run_batch_evaluation(all_tasks, [base])
        print("\n" + "="*60 + "\nBATCH COMPLETE\n" + "="*60)
        print(json.dumps(all_results, indent=2))
    elif args.mode == "single":
        router   = MixtureOfExpertsRouter(args.model)
        category, _ = router.get_specialist(args.task)
        print(f"MoE → routing '{args.task}' to specialist: {category}")
        result = run_single_agent_eval(args.task, base, args.url, use_moe=args.n > 1)
        print(json.dumps(result, indent=2))
    else:
        multi_agents = [
            AgentConfig(name=f"Agent-{i+1}", model=args.model, role="specialist")
            for i in range(args.agents)
        ]
        result = run_multi_agent_eval(args.task, multi_agents, mode=args.mode, base_url=args.url)
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
