import os
import time
import subprocess
import json
from datetime import datetime
from pathlib import Path
from typing import Optional, List, Dict, Any
import threading
from dataclasses import dataclass, asdict


@dataclass
class RecordingFrame:
    timestamp: float
    terminal_output: str
    metrics: Dict[str, Any]
    step_count: int


class SessionRecorder:
    def __init__(self, session_id: str, output_dir: str = "data/recordings"):
        self.session_id = session_id
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.frames: List[RecordingFrame] = []
        self.start_time = time.time()
        self._recording = False
        self._lock = threading.Lock()

    def start(self):
        self._recording = True
        self.frames = []
        self.start_time = time.time()

    def capture_frame(
        self,
        terminal_output: str,
        metrics: Dict[str, Any],
        step_count: int
    ):
        if not self._recording:
            return

        with self._lock:
            self.frames.append(RecordingFrame(
                timestamp=time.time() - self.start_time,
                terminal_output=terminal_output,
                metrics=metrics,
                step_count=step_count
            ))

    def stop(self) -> str:
        self._recording = False
        return self.export_recording()

    def export_recording(self) -> str:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"recording_{self.session_id}_{timestamp}.json"
        filepath = self.output_dir / filename

        data = {
            "session_id": self.session_id,
            "recorded_at": datetime.now().isoformat(),
            "total_frames": len(self.frames),
            "duration": self.frames[-1].timestamp if self.frames else 0,
            "frames": [asdict(f) for f in self.frames]
        }

        with open(filepath, 'w') as f:
            json.dump(data, f, indent=2)

        return str(filepath)

    def export_gif_script(self) -> str:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"frames_{self.session_id}_{timestamp}"
        frame_dir = self.output_dir / filename
        frame_dir.mkdir(parents=True, exist_ok=True)

        for i, frame in enumerate(self.frames):
            txt_file = frame_dir / f"frame_{i:04d}.txt"
            with open(txt_file, 'w') as f:
                f.write(f"Step {frame.step_count} | Time: {frame.timestamp:.1f}s\n")
                f.write("=" * 50 + "\n")
                f.write(frame.terminal_output)
                f.write("\n\nMetrics:\n")
                for k, v in frame.metrics.items():
                    f.write(f"  {k}: {v}\n")

        return str(frame_dir)

    def get_summary(self) -> Dict[str, Any]:
        return {
            "session_id": self.session_id,
            "frames_captured": len(self.frames),
            "duration": self.frames[-1].timestamp if self.frames else 0,
            "is_recording": self._recording
        }


class VideoGenerator:
    @staticmethod
    def create_ascii_video(frames: List[RecordingFrame], output_path: str, fps: int = 2):
        output_file = Path(output_path)
        output_file.parent.mkdir(parents=True, exist_ok=True)

        with open(output_file, 'w') as f:
            for frame in frames:
                f.write(f"\033[2J\033[H")
                f.write(f"Step {frame.step_count} | Time: {frame.timestamp:.1f}s\n")
                f.write("=" * 50 + "\n")
                f.write(frame.terminal_output[:1000])
                f.write("\n\n")
                f.write(f"System Health: {frame.metrics.get('system_health', 0)*100:.0f}%\n")
                f.write(f"API P99: {frame.metrics.get('api_gateway_p99', 'N/A')}\n")
                time.sleep(1/fps)

    @staticmethod
    def create_html_replay(frames: List[RecordingFrame], session_id: str) -> str:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"replay_{session_id}_{timestamp}.html"
        filepath = Path("data/recordings") / filename
        filepath.parent.mkdir(parents=True, exist_ok=True)

        frames_json = json.dumps([
            {
                "step": f.step_count,
                "time": f.timestamp,
                "output": f.terminal_output,
                "metrics": f.metrics
            }
            for f in frames
        ])

        html_content = f"""<!DOCTYPE html>
<html>
<head>
    <title>Session Replay - {session_id}</title>
    <style>
        body {{ font-family: 'Courier New', monospace; background: #1e1e1e; color: #00ff00; padding: 20px; }}
        #terminal {{ background: #000; padding: 20px; border-radius: 10px; min-height: 400px; }}
        #controls {{ margin: 20px 0; }}
        button {{ padding: 10px 20px; margin: 0 5px; cursor: pointer; }}
        #progress {{ width: 100%; height: 10px; margin: 10px 0; }}
        .metric {{ display: inline-block; margin: 10px 20px; padding: 10px; background: #333; border-radius: 5px; }}
    </style>
</head>
<body>
    <h1>🎮 Session Replay: {session_id}</h1>
    <div id="controls">
        <button onclick="prevStep()">⏮️ Prev</button>
        <button onclick="togglePlay()">▶️ Play/Pause</button>
        <button onclick="nextStep()">⏭️ Next</button>
        <span id="stepInfo">Step: 0/0</span>
    </div>
    <input type="range" id="progress" min="0" max="0" onchange="goToStep(this.value)">
    <div class="metric">Health: <span id="health">0%</span></div>
    <div class="metric">Latency: <span id="latency">N/A</span></div>
    <div class="metric">Time: <span id="time">0.0s</span></div>
    <div id="terminal"></div>
    
    <script>
        const frames = {frames_json};
        let currentStep = 0;
        let playing = false;
        let interval = null;
        
        function updateDisplay() {{
            if (frames.length === 0) return;
            const frame = frames[currentStep];
            document.getElementById('terminal').innerText = `Step ${{frame.step}} | Time: ${{frame.time.toFixed(1)}}s\n${{'='.repeat(50)}}\n${{frame.output}}`;
            document.getElementById('health').innerText = (frame.metrics.system_health * 100).toFixed(0) + '%';
            document.getElementById('latency').innerText = frame.metrics.api_gateway_p99 || 'N/A';
            document.getElementById('time').innerText = frame.time.toFixed(1) + 's';
            document.getElementById('stepInfo').innerText = `Step: ${{currentStep + 1}}/${{frames.length}}`;
            document.getElementById('progress').max = frames.length - 1;
            document.getElementById('progress').value = currentStep;
        }}
        
        function nextStep() {{ if (currentStep < frames.length - 1) {{ currentStep++; updateDisplay(); }}}}
        function prevStep() {{ if (currentStep > 0) {{ currentStep--; updateDisplay(); }}}}
        function goToStep(n) {{ currentStep = parseInt(n); updateDisplay(); }}
        
        function togglePlay() {{
            playing = !playing;
            if (playing) {{
                interval = setInterval(() => {{
                    if (currentStep < frames.length - 1) nextStep();
                    else {{ playing = false; clearInterval(interval); }}
                }}, 1000);
            }} else {{
                clearInterval(interval);
            }}
        }}
        
        updateDisplay();
    </script>
</body>
</html>"""

        with open(filepath, 'w') as f:
            f.write(html_content)

        return str(filepath)


class ScreenshotCapture:
    @staticmethod
    def capture_console_frame(
        terminal_output: str,
        metrics: Dict[str, Any],
        step: int,
        width: int = 80
    ) -> str:
        lines = []
        lines.append(f"╔{'═' * (width - 2)}╗")
        lines.append(f"║ {'KUBE-SRE-SIM':^{width-4}} ║")
        lines.append(f"╠{'═' * (width - 2)}╣")
        lines.append(f"║ Step: {step:<8} Health: {metrics.get('system_health', 0)*100:>5.1f}% {' ' * 20} ║")
        lines.append(f"║ Latency: {metrics.get('api_gateway_p99', 'N/A'):<15} CPU: {metrics.get('db_proxy_cpu', 'N/A'):<10} ║")
        lines.append(f"╠{'═' * (width - 2)}╣")
        
        output_lines = terminal_output.split('\n')[:15]
        for line in output_lines:
            truncated = line[:width - 6] if len(line) > width - 6 else line
            lines.append(f"║ {truncated:<{width-4}} ║")
        
        while len(lines) < 25:
            lines.append(f"║ {' ' * (width-4)} ║")
        
        lines.append(f"╚{'═' * (width - 2)}╝")
        
        return '\n'.join(lines)


class GIFGenerator:
    @staticmethod
    def create_progress_gif(
        frames: List[RecordingFrame],
        session_id: str,
        duration: int = 3
    ) -> Optional[str]:
        try:
            from PIL import Image, ImageDraw, ImageFont
            
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"progress_{session_id}_{timestamp}.gif"
            filepath = Path("data/recordings") / filename
            filepath.parent.mkdir(parents=True, exist_ok=True)
            
            width, height = 400, 300
            frames_images = []
            total_frames = len(frames)
            
            if total_frames == 0:
                return None
            
            for i, frame in enumerate(frames):
                img = Image.new('RGB', (width, height), color=(30, 30, 30))
                draw = ImageDraw.Draw(img)
                
                try:
                    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 14)
                except:
                    font = ImageFont.load_default()
                
                draw.text((10, 10), f"Step: {frame.step_count}", fill=(0, 255, 0), font=font)
                draw.text((10, 30), f"Time: {frame.timestamp:.1f}s", fill=(255, 255, 0), font=font)
                
                health = frame.metrics.get('system_health', 0)
                bar_width = 200
                draw.rectangle([10, 60, 10 + bar_width, 80], outline=(100, 100, 100))
                draw.rectangle([10, 60, 10 + int(bar_width * health), 80], fill=(0, 255, 0) if health > 0.5 else (255, 165, 0) if health > 0.25 else (255, 0, 0))
                
                draw.text((10, 90), "Terminal Output:", fill=(200, 200, 200), font=font)
                y_pos = 110
                for line in frame.terminal_output.split('\n')[:10]:
                    if y_pos < height - 20:
                        draw.text((10, y_pos), line[:50], fill=(0, 255, 0), font=font)
                        y_pos += 15
                
                progress = int((i / total_frames) * 100)
                draw.rectangle([10, height - 30, width - 10, height - 10], outline=(100, 100, 100))
                draw.rectangle([10, height - 30, 10 + int((width - 20) * (i / total_frames)), height - 10], fill=(100, 149, 237))
                draw.text((10, height - 25), f"Progress: {progress}%", fill=(255, 255, 255), font=font)
                
                frames_images.append(img)
            
            if frames_images:
                frame_duration = max(100, int((duration * 1000) / len(frames_images)))
                frames_images[0].save(
                    filepath,
                    save_all=True,
                    append_images=frames_images[1:],
                    duration=frame_duration,
                    loop=0
                )
                return str(filepath)
            
        except ImportError:
            return None
        except Exception as e:
            return None
        
        return None


recorders: Dict[str, SessionRecorder] = {}


def start_recording(session_id: str) -> SessionRecorder:
    recorder = SessionRecorder(session_id)
    recorder.start()
    recorders[session_id] = recorder
    return recorder


def stop_recording(session_id: str) -> str:
    if session_id in recorders:
        return recorders[session_id].stop()
    return None


def capture_frame(
    session_id: str,
    terminal_output: str,
    metrics: Dict[str, Any],
    step_count: int
):
    if session_id in recorders:
        recorders[session_id].capture_frame(terminal_output, metrics, step_count)


def generate_replay_html(session_id: str) -> Optional[str]:
    if session_id in recorders:
        recorder = recorders[session_id]
        return VideoGenerator.create_html_replay(recorder.frames, session_id)
    return None


def generate_progress_gif(session_id: str) -> Optional[str]:
    if session_id in recorders:
        recorder = recorders[session_id]
        return GIFGenerator.create_progress_gif(recorder.frames, session_id)
    return None
