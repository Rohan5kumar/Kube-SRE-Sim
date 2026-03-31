import random
import time
from typing import List

# ANSI Color Codes
RED = "\033[31m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
RESET = "\033[0m"

LOG_TEMPLATES = {
    "error": [
        f"{RED}ERROR{RESET} {{timestamp}} [{{service}}] {{message}}",
        f"{RED}FATAL{RESET} {{timestamp}} [{{service}}] {{message}}",
        f"{RED}CRITICAL{RESET} {{timestamp}} [{{service}}] {{message}}"
    ],
    "info": [
        f"{GREEN}INFO{RESET} {{timestamp}} [{{service}}] {{message}}",
        f"{YELLOW}DEBUG{RESET} {{timestamp}} [{{service}}] {{message}}"
    ]
}

NOISE_MSGS = [
    "Connection heartbeats stable.",
    "Health check passed for node-01.",
    "Garbage collection cycle completed in 45ms.",
    "API metrics push successful.",
    "Worker thread pool 4 active.",
    "Cache hit ratio: 0.94",
    "Incoming request /v1/health from 10.0.1.4"
]

def generate_ansi_logs(service: str, issues: List[str], count: int = 50) -> List[str]:
    logs = []
    ts = time.strftime("%Y-%m-%dT%H:%M:%SZ")
    
    # Add real issues
    for issue in issues:
        template = random.choice(LOG_TEMPLATES["error"])
        logs.append(template.format(timestamp=ts, service=service.upper(), message=issue))
    
    # Add noise (Red Herrings)
    for _ in range(count - len(issues)):
        is_error = random.random() < 0.1 # 10% noise errors
        cat = "error" if is_error else "info"
        msg = random.choice(NOISE_MSGS)
        template = random.choice(LOG_TEMPLATES[cat])
        logs.append(template.format(timestamp=ts, service=service.upper(), message=msg))
        
    random.shuffle(logs)
    return logs
