"""
OpenEnv 2026 Client for Kube-SRE-Sim

This module provides a client wrapper that follows the OpenEnv 2026 specification:
- reset() returns Observation directly
- step() returns (Observation, reward, done, info)
- Compatible with standard OpenEnv evaluation frameworks
"""

import httpx
import time
from typing import Dict, Any, Optional, List, Tuple
from dataclasses import dataclass
import os

from models.action import Action
from models.observation import Observation


@dataclass
class EnvConfig:
    base_url: str = "http://localhost:7860"
    task_id: str = "pod_crash_loop"
    agent_id: str = "default-agent"
    agent_name: str = "OpenEnv-Agent"
    model: str = "unknown"
    time_limit: Optional[int] = None
    enable_hints: bool = True
    enable_time_pressure: bool = False


class SREEnvironment:
    """
    OpenEnv 2026 compliant environment wrapper for Kube-SRE-Sim.
    
    This class provides the standard OpenEnv interface:
    - reset() -> Observation
    - step(action) -> (Observation, reward, done, info)
    """
    
    def __init__(
        self,
        task_id: str = "pod_crash_loop",
        base_url: str = None,
        agent_id: str = None,
        enable_hints: bool = False,
        enable_time_pressure: bool = False
    ):
        self.base_url = base_url or os.getenv("OPENENV_BASE_URL", "http://localhost:7860")
        self.task_id = task_id
        self.agent_id = agent_id or f"agent-{int(time.time())}"
        self.session_id: Optional[str] = None
        self.step_count = 0
        self.enable_hints = enable_hints
        self.enable_time_pressure = enable_time_pressure
        self._client = httpx.Client(timeout=30.0)
    
    def reset(self) -> Observation:
        """
        Reset the environment and return initial observation.
        
        OpenEnv 2026 spec: reset() returns Observation directly.
        """
        response = self._client.post(
            f"{self.base_url}/session/create",
            json={
                "task_id": self.task_id,
                "agent_id": self.agent_id,
                "agent_name": "OpenEnv-Agent",
                "model": "unknown",
                "enable_hints": self.enable_hints,
                "enable_time_pressure": self.enable_time_pressure
            }
        )
        response.raise_for_status()
        data = response.json()
        
        self.session_id = data["session_id"]
        self.step_count = 0
        
        obs_data = data["observation"]
        return Observation(
            output=obs_data.get("output", ""),
            status_code=obs_data.get("status_code", 0),
            metrics=obs_data.get("metrics", {}),
            done=obs_data.get("done", False)
        )
    
    def step(self, action: Action) -> Tuple[Observation, float, bool, Dict[str, Any]]:
        """
        Execute an action and return observation, reward, done, and info.
        
        OpenEnv 2026 spec: step() returns (Observation, reward, done, info)
        """
        if not self.session_id:
            raise RuntimeError("Environment not reset. Call reset() first.")
        
        self.step_count += 1
        
        response = self._client.post(
            f"{self.base_url}/session/step",
            json={
                "session_id": self.session_id,
                "action": {
                    "command": action.command,
                    "args": action.args
                },
                "use_hint": False
            }
        )
        response.raise_for_status()
        data = response.json()
        
        obs_data = data["observation"]
        obs = Observation(
            output=obs_data.get("output", ""),
            status_code=obs_data.get("status_code", 0),
            metrics=obs_data.get("metrics", {}),
            done=obs_data.get("done", False)
        )
        
        reward = data.get("reward", 0.0)
        done = data.get("done", False)
        info = data.get("info", {})
        info["time_remaining"] = data.get("time_remaining")
        
        return obs, reward, done, info
    
    def get_hint(self) -> Optional[str]:
        """Get a hint for the current task."""
        if not self.session_id:
            return None
        
        response = self._client.get(
            f"{self.base_url}/session/{self.session_id}/hints"
        )
        if response.status_code == 200:
            return response.json().get("hint")
        return None
    
    def get_metrics(self) -> Dict[str, Any]:
        """Get current environment metrics."""
        if not self.session_id:
            return {}
        
        response = self._client.get(
            f"{self.base_url}/state/{self.session_id}"
        )
        if response.status_code == 200:
            return response.json().get("metrics", {})
        return {}
    
    def close(self):
        """Close the environment and cleanup resources."""
        self._client.close()
    
    def __enter__(self):
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()


class RemoteEnvironment:
    """
    Async version of SREEnvironment for use with remote deployments.
    """
    
    def __init__(
        self,
        task_id: str = "pod_crash_loop",
        base_url: str = None
    ):
        self.base_url = base_url or os.getenv("OPENENV_BASE_URL", "http://localhost:7860")
        self.task_id = task_id
        self.session_id: Optional[str] = None
        self._client = httpx.AsyncClient(timeout=30.0)
    
    async def reset(self) -> Observation:
        """Reset the environment (async)."""
        response = await self._client.post(
            f"{self.base_url}/session/create",
            json={
                "task_id": self.task_id,
                "agent_id": f"async-agent-{int(time.time())}",
                "agent_name": "AsyncAgent"
            }
        )
        response.raise_for_status()
        data = response.json()
        
        self.session_id = data["session_id"]
        obs_data = data["observation"]
        
        return Observation(
            output=obs_data.get("output", ""),
            status_code=obs_data.get("status_code", 0),
            metrics=obs_data.get("metrics", {}),
            done=obs_data.get("done", False)
        )
    
    async def step(self, action: Action) -> Tuple[Observation, float, bool, Dict[str, Any]]:
        """Execute an action (async)."""
        if not self.session_id:
            raise RuntimeError("Environment not reset. Call reset() first.")
        
        response = await self._client.post(
            f"{self.base_url}/session/step",
            json={
                "session_id": self.session_id,
                "action": {
                    "command": action.command,
                    "args": action.args
                }
            }
        )
        response.raise_for_status()
        data = response.json()
        
        obs_data = data["observation"]
        obs = Observation(
            output=obs_data.get("output", ""),
            status_code=obs_data.get("status_code", 0),
            metrics=obs_data.get("metrics", {}),
            done=obs_data.get("done", False)
        )
        
        return (
            obs,
            data.get("reward", 0.0),
            data.get("done", False),
            data.get("info", {})
        )
    
    async def close(self):
        """Close the async client."""
        await self._client.aclose()


def create_environment(
    task_id: str = "pod_crash_loop",
    base_url: str = None,
    async_mode: bool = False
) -> SREEnvironment | RemoteEnvironment:
    """
    Factory function to create an environment instance.
    
    Args:
        task_id: The task ID to use
        base_url: The base URL for the API
        async_mode: If True, returns an async environment
    
    Returns:
        An SREEnvironment or RemoteEnvironment instance
    """
    if async_mode:
        return RemoteEnvironment(task_id=task_id, base_url=base_url)
    return SREEnvironment(task_id=task_id, base_url=base_url)


class Evaluator:
    """
    Helper class for running agent evaluations.
    """
    
    def __init__(self, base_url: str = None):
        self.base_url = base_url or os.getenv("OPENENV_BASE_URL", "http://localhost:7860")
        self._client = httpx.Client(timeout=60.0)
    
    def run_episode(
        self,
        task_id: str,
        agent_fn,
        max_steps: int = 50,
        verbose: bool = False
    ) -> Dict[str, Any]:
        """
        Run a complete episode with an agent function.
        
        Args:
            task_id: The task to evaluate
            agent_fn: Function that takes (observation) and returns an Action
            max_steps: Maximum steps per episode
            verbose: Print step-by-step output
        
        Returns:
            Episode results including total_reward, steps, done, etc.
        """
        env = SREEnvironment(task_id=task_id, base_url=self.base_url)
        obs = env.reset()
        
        total_reward = 0.0
        steps = 0
        done = False
        info = {}
        
        while steps < max_steps and not done:
            if verbose:
                print(f"\n[Step {steps + 1}]")
                print(f"Output: {obs.output[:200]}...")
                print(f"Metrics: {obs.metrics}")
            
            action = agent_fn(obs)
            
            if action is None:
                break
            
            obs, reward, done, info = env.step(action)
            total_reward += reward
            steps += 1
            
            if verbose:
                print(f"Action: {action.command} {' '.join(action.args)}")
                print(f"Reward: {reward:.3f}, Done: {done}")
        
        env.close()
        
        return {
            "task_id": task_id,
            "total_reward": total_reward,
            "steps": steps,
            "done": done,
            "info": info,
            "success": info.get("is_resolved", False)
        }
    
    def run_batch_eval(
        self,
        task_ids: List[str],
        agent_fn,
        max_steps: int = 50
    ) -> List[Dict[str, Any]]:
        """Run evaluation on multiple tasks."""
        results = []
        for task_id in task_ids:
            result = self.run_episode(task_id, agent_fn, max_steps)
            results.append(result)
        return results
    
    def close(self):
        self._client.close()


if __name__ == "__main__":
    print("Kube-SRE-Sim OpenEnv 2026 Client")
    print("=" * 40)
    
    env = SREEnvironment(task_id="pod_crash_loop")
    
    print("Resetting environment...")
    obs = env.reset()
    print(f"Initial observation: {obs.output[:100]}...")
    print(f"Metrics: {obs.metrics}")
    
    print("\nExecuting sample action...")
    action = Action(command="kubectl", args=["get", "pods"])
    obs, reward, done, info = env.step(action)
    
    print(f"Output: {obs.output[:200]}...")
    print(f"Reward: {reward:.3f}")
    print(f"Done: {done}")
    print(f"Info: {info}")
    
    env.close()
    print("\nEnvironment closed. Test complete!")
