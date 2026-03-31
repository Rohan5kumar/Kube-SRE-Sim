from pydantic import BaseModel, Field
from typing import List

class Action(BaseModel):
    """Represents a discrete SRE action in the environment."""
    command: str = Field(..., description="The primary command executed (e.g., 'kubectl', 'curl')")
    args: List[str] = Field(default_factory=list, description="Arguments for the command execution")
