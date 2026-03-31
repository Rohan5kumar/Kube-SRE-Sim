import requests
import time
import json
import sys

BASE_URL = "http://localhost:7860"


def print_header(text: str):
    print(f"\n{'='*60}")
    print(f"  {text}")
    print(f"{'='*60}\n")


def print_success(text: str):
    print(f"✅ {text}")


def print_info(text: str):
    print(f"ℹ️  {text}")


def print_warning(text: str):
    print(f"⚠️  {text}")


def check_api():
    print_info("Checking API status...")
    try:
        resp = requests.get(f"{BASE_URL}/health", timeout=5)
        if resp.status_code == 200:
            data = resp.json()
            print_success(f"API Online - {data.get('total_tasks', 0)} tasks available")
            return True
    except Exception as e:
        print_warning(f"API not reachable: {e}")
        print_info("Start the API with: python main.py")
        return False
    return False


def demo_basic_functionality():
    print_header("Demo 1: Basic Environment Functionality")
    
    tasks = requests.get(f"{BASE_URL}/tasks").json()
    print_info(f"Available Tasks: {tasks.get('count', 0)}")
    
    for task in tasks.get("tasks", [])[:5]:
        print(f"  - {task['name']} ({task['difficulty']})")


def demo_session_creation():
    print_header("Demo 2: Session Management with Advanced Features")
    
    session = requests.post(f"{BASE_URL}/session/create", json={
        "task_id": "pod_crash_loop",
        "agent_id": "demo-agent",
        "agent_name": "Demo Agent",
        "model": "gpt-4",
        "enable_hints": True,
        "enable_time_pressure": True
    }).json()
    
    session_id = session.get("session_id")
    print_success(f"Session Created: {session_id}")
    print_info(f"Task: {session.get('task_info', {}).get('name')}")
    print_info(f"Time Limit: {session.get('task_info', {}).get('time_limit')}s")
    
    return session_id


def demo_hints_system(session_id: str):
    print_header("Demo 3: Progressive Hint System")
    
    for i in range(3):
        resp = requests.get(f"{BASE_URL}/session/{session_id}/hints").json()
        hint = resp.get("hint")
        if hint:
            print(f"  Hint Level {i+1}: {hint[:80]}...")
        else:
            print_info("No more hints available")
            break
    
    return session_id


def demo_time_pressure(session_id: str):
    print_header("Demo 4: Time Pressure Mode")
    
    resp = requests.get(f"{BASE_URL}/session/{session_id}/time").json()
    print_info(f"Time Pressure: {'Enabled' if resp.get('time_pressure_enabled') else 'Disabled'}")
    print_info(f"Time Remaining: {resp.get('time_remaining', 'N/A')}s")
    
    if resp.get("time_display"):
        display = resp["time_display"]
        print_info(f"Display: {display.get('display')}")
        print_info(f"Warning: {'Yes' if display.get('is_warning') else 'No'}")


def demo_action_execution(session_id: str):
    print_header("Demo 5: Action Execution with Rewards")
    
    actions = [
        {"command": "kubectl", "args": ["get", "pods"]},
        {"command": "kubectl", "args": ["describe", "api-gateway"]},
        {"command": "logs", "args": ["api-gateway"]},
    ]
    
    for action in actions:
        resp = requests.post(f"{BASE_URL}/session/step", json={
            "session_id": session_id,
            "action": action,
            "use_hint": False
        }).json()
        
        reward = resp.get("reward", 0)
        action_type = resp.get("info", {}).get("reward_details", {}).get("action_type", "unknown")
        print(f"  {action['command']} {' '.join(action['args'])} -> Reward: {reward:.3f} ({action_type})")
    
    return session_id


def demo_leaderboard():
    print_header("Demo 6: Leaderboard System")
    
    lb = requests.get(f"{BASE_URL}/leaderboard").json()
    print_info(f"Total Entries: {lb.get('count', 0)}")
    
    stats = requests.get(f"{BASE_URL}/leaderboard/stats").json()
    print_info(f"Win Rate: {stats.get('win_rate', 0)*100:.1f}%")
    print_info(f"Average Score: {stats.get('avg_score', 0):.3f}")


def demo_telemetry_export(session_id: str):
    print_header("Demo 7: Telemetry Export")
    
    exports = requests.get(f"{BASE_URL}/telemetry/exports").json()
    print_info(f"Exported Sessions: {exports.get('count', 0)}")
    
    telemetry = requests.get(f"{BASE_URL}/telemetry/export/{session_id}").json()
    if telemetry and not telemetry.get("error"):
        print_info("Telemetry data available")
        metrics = telemetry.get("metrics", {})
        print_info(f"Total Steps: {metrics.get('step_count', 0)}")
        print_info(f"Total Reward: {metrics.get('total_reward', 0):.3f}")


def demo_multi_agent():
    print_header("Demo 8: Multi-Agent Support")
    
    resp = requests.get(f"{BASE_URL}/multi-agent/status").json()
    print_info(f"Multi-Agent Supported: {resp.get('supported')}")
    print_info(f"Max Agents: {resp.get('max_agents')}")
    print_info(f"Coordination Modes: {', '.join(resp.get('coordination_modes', []))}")


def demo_realtime_metrics(session_id: str):
    print_header("Demo 9: Real-time Metrics")
    
    resp = requests.get(f"{BASE_URL}/state/{session_id}").json()
    metrics = resp.get("metrics", {})
    print_info(f"System Health: {metrics.get('system_health', 0)*100:.0f}%")
    print_info(f"API P99: {metrics.get('api_gateway_p99', 'N/A')}")
    print_info(f"Zombie Process: {metrics.get('zombie_process_active', False)}")
    
    pods = resp.get("pods", {})
    print_info(f"Pods: {len(pods)}")
    for name, pod in pods.items():
        print(f"  - {name}: {pod.get('status', 'Unknown')}")


def demo_all_tasks():
    print_header("Demo 10: All 10 SRE Challenges")
    
    tasks = requests.get(f"{BASE_URL}/tasks").json()
    
    by_difficulty = {}
    for task in tasks.get("tasks", []):
        diff = task.get("difficulty", "unknown")
        if diff not in by_difficulty:
            by_difficulty[diff] = []
        by_difficulty[diff].append(task.get("name"))
    
    for diff in ["easy", "medium", "hard", "expert"]:
        if diff in by_difficulty:
            print(f"\n  {diff.upper()}:")
            for name in by_difficulty[diff]:
                print(f"    - {name}")


def cleanup_session(session_id: str):
    requests.post(f"{BASE_URL}/session/complete", json={
        "session_id": session_id,
        "success": False
    })


def run_full_demo():
    print("\n" + "="*60)
    print("  🚀 KUBE-SRE-SIM v2.0 - FULL FEATURE DEMO")
    print("="*60)
    
    if not check_api():
        sys.exit(1)
    
    try:
        demo_basic_functionality()
        demo_all_tasks()
        
        session_id = demo_session_creation()
        
        demo_hints_system(session_id)
        demo_time_pressure(session_id)
        demo_action_execution(session_id)
        demo_realtime_metrics(session_id)
        demo_telemetry_export(session_id)
        demo_leaderboard()
        demo_multi_agent()
        
        cleanup_session(session_id)
        
        print_header("Demo Complete!")
        print_success("All features demonstrated successfully!")
        print_info("\nTo run the UI dashboard:")
        print("  streamlit run ui/dashboard.py")
        print("\nTo run API server:")
        print("  python main.py")
        print("\nTo run agent evaluation:")
        print("  python inference.py --task pod_crash_loop")
        
    except Exception as e:
        print_warning(f"Demo interrupted: {e}")


if __name__ == "__main__":
    run_full_demo()
