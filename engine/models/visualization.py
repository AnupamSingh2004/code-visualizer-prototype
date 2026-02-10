"""
Visualization payload models.

These define exactly what data each React component receives.
The frontend uses `viz_type` to pick the component, then
passes `data` as props.
"""
from __future__ import annotations
from typing import Any, Optional
from pydantic import BaseModel


# ─── Per-component data ──────────────────────────────────

class ArrayViz(BaseModel):
    """Props for <ArrayVisualization />"""
    values: list[Any]
    labels: list[str] = []            # per-cell labels (index, value, etc.)
    cell_colors: dict[int, str] = {}  # index → color class ("comparing", "sorted", "swapping")
    bar_heights: list[float] = []     # for bar-chart mode (values normalized 0-1)


class PointerViz(BaseModel):
    """Props for pointer arrows rendered above/below the array."""
    name: str           # "i", "j", "left", "mid", "right"
    index: int          # which cell this pointer points to
    color: str = ""     # CSS color / theme token
    position: str = "top"  # "top" or "bottom"


class LinkedListNodeViz(BaseModel):
    """One node in a linked-list visualization."""
    id: str
    value: Any
    next_id: Optional[str] = None
    highlighted: bool = False
    label: str = ""


class TreeNodeViz(BaseModel):
    """One node in a tree visualization."""
    id: str
    value: Any
    left_id: Optional[str] = None
    right_id: Optional[str] = None
    highlighted: bool = False
    label: str = ""


class GraphNodeViz(BaseModel):
    id: str
    value: Any
    x: float = 0
    y: float = 0
    highlighted: bool = False


class GraphEdgeViz(BaseModel):
    source: str
    target: str
    weight: Optional[float] = None
    highlighted: bool = False


# ─── Top-level payload (union-like) ─────────────────────

class VisualizationPayload(BaseModel):
    """
    The full visualization state shipped to the frontend.
    Only the relevant fields are populated based on viz_type.
    """
    # Array-based
    array: Optional[ArrayViz] = None
    pointers: list[PointerViz] = []

    # Linked list
    linked_list_nodes: list[LinkedListNodeViz] = []
    linked_list_head: Optional[str] = None

    # Tree
    tree_nodes: list[TreeNodeViz] = []
    tree_root: Optional[str] = None

    # Graph
    graph_nodes: list[GraphNodeViz] = []
    graph_edges: list[GraphEdgeViz] = []

    # Message / annotation overlay
    message: str = ""
