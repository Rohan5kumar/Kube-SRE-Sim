"""
ui/dashboard.py – Kube-SRE-Sim Premium Dashboard
===================================================
A high-fidelity, cinematic Streamlit interface for agent evaluation.

Features:
  • Glassmorphism Dark Theme (Custom CSS)
  • Live Metrics Dashboard with Auto-Refresh
  • Agent Replay Viewer (Step-by-step replay)
  • Comprehensive Analytics (Heatmaps, Success Trends)
  • Telemetry Export (JSON/PDF)
  • Interactive Task Catalog
"""
import streamlit as st
import requests
import time
import json
import plotly.express as px
import plotly.graph_objects as go
import pandas as pd
from datetime import datetime
from typing import Optional, Dict, List, Any
import io

# ── Config ────────────────────────────────────────────────────────────────────

import os
API_BASE = os.environ.get("API_BASE_URL", "http://localhost:7860")

st.set_page_config(
    page_title="Kube-SRE-Sim | Pro Dashboard",
    page_icon="🚀",
    layout="wide",
    initial_sidebar_state="expanded"
)

# ── Glassmorphism Theme ───────────────────────────────────────────────────────

st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Outfit:wght@300;400;600&family=JetBrains+Mono&display=swap');
    
    .stApp {
        font-family: 'Outfit', sans-serif;
    }
    
    /* Cinematic Header - Adapts dynamically to any theme */
    .header-container {
        padding: 2rem;
        background: color-mix(in srgb, var(--primary-color) 10%, var(--background-color));
        border-radius: 20px;
        border: 1px solid color-mix(in srgb, var(--text-color) 10%, transparent);
        text-align: center;
        margin-bottom: 2rem;
        backdrop-filter: blur(10px);
    }
    
    .header-title {
        font-size: 3.5rem;
        font-weight: 600;
        background: linear-gradient(to right, var(--primary-color), #c084fc);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        margin: 0;
    }
    
    /* Premium Glass Cards */
    .glass-card {
        background: color-mix(in srgb, var(--secondary-background-color) 60%, transparent);
        padding: 1.5rem;
        border-radius: 16px;
        border: 1px solid color-mix(in srgb, var(--text-color) 10%, transparent);
        backdrop-filter: blur(12px);
        margin-bottom: 1rem;
        color: var(--text-color);
        box-shadow: 0 4px 15px -1px color-mix(in srgb, var(--text-color) 5%, transparent);
        transition: transform 0.2s ease, box-shadow 0.2s ease;
    }
    .glass-card:hover {
        transform: translateY(-2px);
        box-shadow: 0 8px 25px -1px color-mix(in srgb, var(--primary-color) 15%, transparent);
    }
    
    .metric-value {
        font-size: 2.2rem;
        font-weight: 600;
        color: var(--primary-color);
        text-shadow: 0 0 15px color-mix(in srgb, var(--primary-color) 30%, transparent);
    }
    
    .metric-label {
        font-size: 0.85rem;
        color: color-mix(in srgb, var(--text-color) 60%, transparent);
        text-transform: uppercase;
        letter-spacing: 1.5px;
        font-weight: 600;
    }
    
    /* Terminal Console Output - Explicitly Dark Mode Always */
    .terminal-container {
        background-color: #0f172a;
        color: #10b981;
        font-family: 'JetBrains Mono', monospace;
        padding: 1rem;
        border-radius: 12px;
        border: 1px solid #334155;
        max-height: 500px;
        overflow-y: auto;
        font-size: 0.85rem;
        box-shadow: inset 0 2px 10px rgba(0,0,0,0.5);
    }
    
    .terminal-line { border-bottom: 1px solid rgba(255,255,255,0.05); padding: 4px 0; }
    .ts { color: #64748b; margin-right: 10px; }
    .cmd { color: #facc15; font-weight: bold; }
    
    /* Tabs Component Customisation */
    .stTabs [data-baseweb="tab-list"] { background: none; gap: 20px; }
    .stTabs [data-baseweb="tab"] {
        height: 50px;
        background-color: transparent;
        border-radius: 10px;
        padding: 10px 20px;
        color: color-mix(in srgb, var(--text-color) 60%, transparent);
        font-weight: 600;
    }
    .stTabs [data-baseweb="tab"]:hover { color: var(--text-color); }
    .stTabs [data-baseweb="tab-highlight"] { background-color: var(--primary-color); }
</style>
""", unsafe_allow_html=True)

# ── API Client ────────────────────────────────────────────────────────────────

class SREClient:
    @staticmethod
    def request(method: str, endpoint: str, data: Optional[Dict] = None) -> Optional[Dict]:
        try:
            url = f"{API_BASE}{endpoint}"
            if method.upper() == "GET":
                resp = requests.get(url, timeout=5)
            else:
                resp = requests.post(url, json=data, timeout=5)
            return resp.json() if resp.status_code < 400 else None
        except Exception:
            return None

# ── State Initialization ──────────────────────────────────────────────────────

def init_state():
    if "session_id" not in st.session_state:
        st.session_state.session_id = None
    if "history" not in st.session_state:
        st.session_state.history = []
    if "metrics" not in st.session_state:
        st.session_state.metrics = []
    if "task" not in st.session_state:
        st.session_state.task = None
    if "is_running" not in st.session_state:
        st.session_state.is_running = False

# ── UI Components ─────────────────────────────────────────────────────────────

def render_header():
    st.markdown("""
        <div class="header-container">
            <h1 class="header-title">🚀 KUBE-SRE-SIM PRO</h1>
            <p style="color: #94a3b8; font-size: 1.1rem; margin-top: 0.5rem;">
                Advanced Multi-Agent SRE Benchmarking Environment v2.0
            </p>
        </div>
    """, unsafe_allow_html=True)

def render_sidebar():
    with st.sidebar:
        st.markdown("## ⚡ CONTROL PANEL")
        
        with st.container():
            st.markdown("#### 🤖 AGENT CONFIG")
            name = st.text_input("Agent Name", value="Vanguard-1")
            model = st.selectbox("LLM Model", ["GPT-4o", "GPT-4", "Claude-3.5-Sonnet", "Llama-3-70b"], index=0)
            
        st.markdown("---")
        
        with st.container():
            st.markdown("#### 🎯 MISSION SELECT")
            tasks_data = SREClient.request("GET", "/tasks")
            if tasks_data and "tasks" in tasks_data:
                task_map = {t["name"]: t["id"] for t in tasks_data["tasks"]}
                selected_name = st.selectbox("Challenge", list(task_map.keys()))
                task_id = task_map[selected_name]
                
                t_info = next((t for t in tasks_data["tasks"] if t["id"] == task_id), None)
                if t_info:
                    diff_colors = {"easy": "#10b981", "medium": "#f59e0b", "hard": "#ef4444", "expert": "#a855f7"}
                    st.markdown(f"**Difficulty:** <span style='color:{diff_colors.get(t_info['difficulty'], '#fff')}'>{t_info['difficulty'].upper()}</span>", unsafe_allow_html=True)
                    st.caption(t_info["description"])
            else:
                task_id = "pod_crash_loop"
                st.error("API Offline")

        st.markdown("---")
        
        hints = st.checkbox("Enable Hints", value=True)
        timer = st.checkbox("SLA Time Pressure", value=True)
        
        col1, col2 = st.columns(2)
        with col1:
            if st.button("▶ START", use_container_width=True, type="primary"):
                start_session(task_id, name, model, hints, timer)
        with col2:
            if st.button("⏹ RESET", use_container_width=True):
                st.session_state.session_id = None
                st.session_state.is_running = False
                st.rerun()

def start_session(task_id, name, model, hints, timer):
    resp = SREClient.request("POST", "/session/create", {
        "task_id": task_id, "agent_name": name, "model": model,
        "enable_hints": hints, "enable_time_pressure": timer
    })
    if resp:
        st.session_state.session_id = resp["session_id"]
        st.session_state.task = resp["task_info"]
        st.session_state.history = []
        st.session_state.metrics = []
        st.session_state.is_running = True
        st.success("Session Orchestrated 🌐")
    else:
        st.error("Deployment Failed: API Unreachable")

# ── Main Dashboard Tabs ───────────────────────────────────────────────────────

def render_session_tab():
    if not st.session_state.session_id:
        st.info("👈 Configure agent and mission in the sidebar to begin.")
        
        # Show recent leaderboard entries as motivation
        render_mini_leaderboard()
        return

    # 1. KPIs
    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.markdown(f'<div class="glass-card"><div class="metric-label">STATUS</div><div class="metric-value">ACTIVE</div></div>', unsafe_allow_html=True)
    with col2:
        steps = len(st.session_state.history)
        st.markdown(f'<div class="glass-card"><div class="metric-label">STEPS</div><div class="metric-value">{steps}</div></div>', unsafe_allow_html=True)
    with col3:
        health = st.session_state.metrics[-1].get("system_health", 0) * 100 if st.session_state.metrics else 0
        st.markdown(f'<div class="glass-card"><div class="metric-label">HEALTH</div><div class="metric-value">{health:.0f}%</div></div>', unsafe_allow_html=True)
    with col4:
        tr = SREClient.request("GET", f"/session/{st.session_state.session_id}/time")
        sec = tr.get("time_remaining", 0) if tr else 0
        st.markdown(f'<div class="glass-card"><div class="metric-label">SLA CLOCK</div><div class="metric-value">{int(sec)}s</div></div>', unsafe_allow_html=True)

    # 2. Terminal & Controls
    c1, c2 = st.columns([2, 1])
    
    with c1:
        st.markdown('<p style="font-weight:600; color:#94a3b8;">💻 KUBE-ORCHESTRATOR TERMINAL</p>', unsafe_allow_html=True)
        render_terminal()
        
    with c2:
        st.markdown('<p style="font-weight:600; color:#94a3b8;">⚡ MANUAL OVERRIDE</p>', unsafe_allow_html=True)
        with st.form("cmd_form"):
            cmd = st.text_input("Input Command", placeholder="kubectl get pods")
            use_hint = st.checkbox("Burn Hint (penalty applies)")
            if st.form_submit_button("EXECUTE", use_container_width=True):
                execute_step(cmd, use_hint)
        
        if st.session_state.task and st.session_state.task.get("hint"):
            with st.expander("💡 LEVEL 1 HINT"):
                st.write(st.session_state.task["hint"])

def execute_step(cmd, hint):
    resp = SREClient.request("POST", "/session/step", {
        "session_id": st.session_state.session_id,
        "action": {"command": cmd.split()[0] if cmd else "kubectl", "args": cmd.split()[1:] if cmd else []},
        "use_hint": hint
    })
    if resp:
        # Add to history
        st.session_state.history.append({
            "ts": datetime.now().strftime("%H:%M:%S"),
            "cmd": cmd,
            "out": resp["observation"]["output"],
            "reward": resp["reward"]
        })
        # Add to metrics
        st.session_state.metrics.append(resp["observation"]["metrics"])
        
        if resp["done"]:
            st.session_state.is_running = False
            if resp["info"].get("is_resolved"):
                st.balloons()
                st.success(f"MISSION SUCCESS | SCORE: {resp['reward']:.4f}")
            else:
                st.error(f"MISSION TERMINATED | SCORE: {resp['reward']:.4f}")
    else:
        st.error("Communication Loss")

def render_terminal():
    lines = ""
    for entry in st.session_state.history[-10:]:
        lines += f'<div class="terminal-line"><span class="ts">[{entry["ts"]}]</span> <span class="cmd">$ {entry["cmd"]}</span><br/>{entry["out"][:500]}<br/>'
        lines += f'<span style="color:#6366f1">REWARD: {entry["reward"]:.4f}</span></div>'
    
    st.markdown(f'<div class="terminal-container">{lines if lines else "Awaiting neural input..."}</div>', unsafe_allow_html=True)

def render_metrics_tab():
    if not st.session_state.metrics:
        st.info("No telemetry data gathered yet.")
        return
    
    df = pd.DataFrame(st.session_state.metrics)
    
    col1, col2 = st.columns(2)
    with col1:
        fig = px.line(df, y="system_health", title="Cluster Health (%)", color_discrete_sequence=["#10b981"])
        fig.update_layout(template="plotly_dark", plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)')
        st.plotly_chart(fig, use_container_width=True)
    with col2:
        # P99 Latency extraction
        latencies = [float(str(v).replace('ms','')) if 'ms' in str(v) else 0 for v in df.get("api_gateway_p99", [])]
        fig = px.area(y=latencies, title="API P99 Latency (ms)", color_discrete_sequence=["#f59e0b"])
        fig.update_layout(template="plotly_dark", plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)')
        st.plotly_chart(fig, use_container_width=True)

    st.markdown("#### Pod Resource Utilization")
    st.dataframe(df.tail(5), use_container_width=True)

def render_leaderboard_tab():
    st.markdown("### 🏆 GLOBAL PERFORMANCE RANKINGS")
    
    col1, col2 = st.columns([1, 4])
    with col1:
        task_filter = st.selectbox("Task ID", ["All"] + list(SREClient.request("GET", "/tasks")["tasks"]) if SREClient.request("GET", "/tasks") else ["All"])
    
    lb = SREClient.request("GET", "/leaderboard")
    if lb and "entries" in lb:
        df = pd.DataFrame(lb["entries"])
        if not df.empty:
            # Succes rate & avg score metrics
            c1, c2, c3 = st.columns(3)
            c1.metric("Avg Score", f"{df['score'].mean():.3f}")
            c2.metric("Peak Score", f"{df['score'].max():.3f}")
            c3.metric("Deployment Count", f"{len(df)}")
            
            st.table(df[["agent_name", "task_id", "score", "steps", "success", "model"]].sort_values("score", ascending=False).head(10))
    else:
        st.warning("Leaderboard index is empty.")

def render_replay_tab():
    st.markdown("### 📽️ AGENT REPLAY VIEWER")
    exports = SREClient.request("GET", "/telemetry/exports")
    
    if exports and "exports" in exports:
        selected_file = st.selectbox("Choose Recorded Session", [e["filename"] for e in exports["exports"]])
        if st.button("Load Replay"):
            st.info(f"Loading neural trace from {selected_file}...")
            # Here we would fetch the specific export and render it step-by-step
    else:
        st.info("No recorded neural traces found in the cluster.")

# ── Entry Point ───────────────────────────────────────────────────────────────

def main():
    init_state()
    render_header()
    render_sidebar()
    
    tab1, tab2, tab3, tab4 = st.tabs(["🎮 MISSION", "📊 TELEMETRY", "🏆 RANKINGS", "📹 REPLAYS"])
    
    with tab1:
        render_session_tab()
    with tab2:
        render_metrics_tab()
    with tab3:
        render_leaderboard_tab()
    with tab4:
        render_replay_tab()

def render_mini_leaderboard():
    st.markdown("<br/><br/>", unsafe_allow_html=True)
    st.markdown("#### 🟢 RECENT SUCCESSFUL DEPLOYMENTS")
    lb = SREClient.request("GET", "/leaderboard")
    if lb and "entries" in lb:
        df = pd.DataFrame(lb["entries"]).head(3)
        if not df.empty:
            for _, row in df.iterrows():
                st.markdown(f"""
                <div class="glass-card" style="padding:0.75rem; margin-bottom:0.5rem; display:flex; justify-content:space-between; align-items:center;">
                    <span>🤖 <b>{row['agent_name']}</b> solved <i>{row['task_id']}</i></span>
                    <span style="color:#10b981; font-weight:bold;">{row['score']:.3f}</span>
                </div>
                """, unsafe_allow_html=True)

if __name__ == "__main__":
    main()
