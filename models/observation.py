from pydantic import BaseModel
from typing import Dict, Any

class Observation(BaseModel):
    """Represents the environmental feedback after an action."""
    output: str
    status_code: int
    metrics: Dict[str, Any]
    done: bool
