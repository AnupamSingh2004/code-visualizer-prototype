"""Pydantic models for the BooleanStack frame format — v2.

Matches the Excalidraw diagram frame schema exactly:
  stepId, line, type, code, action, variables, callStack,
  visualization, invariants

Every execution step produces one Frame — the frontend renders
the diff between consecutive frames as an animation.
"""
from __future__ import annotations
from typing import Any, Optional
from pydantic import BaseModel, Field


# ─── Variable ────────────────────────────────────────────

class VariableState(BaseModel):
    """Snapshot of a single variable at this step."""
    type: str                          # "int", "array<int>", etc.
    value: Any                         # actual value (scalar, list, …)
    changed: bool = False              # did it change from the previous frame?


# ─── Action ──────────────────────────────────────────────

class Action(BaseModel):
    """Describes what happened at this step (compare / swap / etc.)."""
    comparing: Optional[list[int]] = None   # [i, j]  indices being compared
    values: Optional[list[int]] = None      # [v1, v2]  values at those indices
    result: Optional[bool] = None           # comparison result
    swapped: Optional[list[int]] = None     # [i, j]  indices that were swapped
    before: Optional[list[int]] = None      # [v1, v2]  values before swap
    after: Optional[list[int]] = None       # [v2, v1]  values after swap


# ─── Visualization ───────────────────────────────────────

class Visualization(BaseModel):
    """
    Tells the frontend HOW to render this step.
    Maps `type` → React component.
    """
    type: str = "array"                # "array", "linked-list", "tree", "graph"
    data: Any = None                   # the current array / structure state
    highlights: list[int] = []         # indices to highlight
    comparing: bool = False            # are we in a comparison?
    swapAnimation: list[int] = []      # [idx_a, idx_b] → animate swap
    newArray: Optional[list[int]] = None  # array state after swap
    sorted: list[int] = []             # indices known to be in final position
    complete: bool = False             # is the algorithm done?
    message: str = ""                  # optional status message


# ─── Invariant ───────────────────────────────────────────

class InvariantCheck(BaseModel):
    """Result of checking one invariant at this step."""
    id: str
    label: str
    expression: str
    holds: bool
    explanation: str = ""


# ─── LLM Enrichment ─────────────────────────────────────

class LLMEnrichment(BaseModel):
    """LLM-generated explanations attached to a frame."""
    short: str = ""
    detailed: str = ""
    algorithm_progress: str = ""
    complexity_note: str = ""


# ─── Frame ───────────────────────────────────────────────

class Frame(BaseModel):
    """
    One atomic execution step.
    The frontend receives an array of these and plays them like a movie.
    Matches the Excalidraw diagram exactly.
    """
    stepId: int
    line: int                                              # 1-based source line
    type: str                                              # "func_enter", "loop", "compare", …
    code: str = ""                                         # the actual source line
    action: Action = Field(default_factory=Action)         # compare / swap details
    variables: dict[str, VariableState] = {}               # all live variables
    callStack: list[str] = []                              # ["bubbleSort"]
    visualization: Optional[Visualization] = None          # rendering instructions
    invariants: list[InvariantCheck] = []                   # invariant results
    explanation: LLMEnrichment = Field(default_factory=LLMEnrichment)
    changes: dict[str, Any] = {}                           # delta from previous frame
