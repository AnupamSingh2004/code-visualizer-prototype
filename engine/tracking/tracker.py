"""
BooleanStack Python Tracking Module — v2

Python equivalent of tracker.h. Instruments Python code to emit
JSON frames between markers to stdout.

Usage in instrumented Python code:
    from tracker import *

    bs_push_call("bubbleSort")
    bs_emit(line=5, type="func_enter", code="def bubbleSort(arr):",
            variables={"arr": ("list[int]", arr.copy())})
    ...
    bs_pop_call()
"""
import json
import sys

# ─── Frame markers ──────────────────────────────────────
BS_FRAME_START = "<<<__BSFRAME__>>>"
BS_FRAME_END = "<<</__BSFRAME__>>>"

# ─── Global state ───────────────────────────────────────
_bs_step_counter = 0
_bs_max_frames = 2000
_bs_call_stack: list[str] = []


# ─── Call stack management ──────────────────────────────

def bs_push_call(name: str):
    """Push a function onto the call stack."""
    global _bs_call_stack
    _bs_call_stack.append(name)


def bs_pop_call():
    """Pop the current function from the call stack."""
    global _bs_call_stack
    if _bs_call_stack:
        _bs_call_stack.pop()


# ─── Main emit function ────────────────────────────────

def bs_emit(
    line: int,
    type: str,
    code: str,
    variables: dict | None = None,
    action: dict | None = None,
    visualization: dict | None = None,
    invariants: list | None = None,
):
    """
    Emit a single tracking frame to stdout.

    Args:
        line: Source line number (1-based)
        type: Frame type - "func_enter", "func_exit", "loop", "compare",
              "swap", "assignment", "return", "declaration", etc.
        code: The source code at this line
        variables: Dict of {name: (type_str, value)} or {name: {"type": t, "value": v}}
        action: Action dict (compare/swap details)
        visualization: Visualization dict
        invariants: List of invariant check dicts
    """
    global _bs_step_counter

    if _bs_step_counter >= _bs_max_frames:
        return
    _bs_step_counter += 1

    # Build variables dict
    vars_json = {}
    if variables:
        for name, val in variables.items():
            if isinstance(val, tuple) and len(val) == 2:
                vars_json[name] = {"type": val[0], "value": _serialize(val[1])}
            elif isinstance(val, dict) and "type" in val and "value" in val:
                vars_json[name] = {"type": val["type"], "value": _serialize(val["value"])}
            else:
                vars_json[name] = {"type": type(val).__name__, "value": _serialize(val)}

    frame = {
        "stepId": _bs_step_counter,
        "line": line,
        "type": type,
        "code": code,
        "action": action or {},
        "variables": vars_json,
        "callStack": list(_bs_call_stack),
        "visualization": visualization or {},
        "invariants": invariants or [],
    }

    output = f"{BS_FRAME_START}\n{json.dumps(frame)}\n{BS_FRAME_END}\n"
    sys.stdout.write(output)
    sys.stdout.flush()


# ─── Convenience builders ──────────────────────────────

def bs_action_compare(idx1: int, idx2: int, val1, val2, result: bool) -> dict:
    """Build a compare action dict."""
    return {
        "comparing": [idx1, idx2],
        "values": [val1, val2],
        "result": result,
    }


def bs_action_swap(idx1: int, idx2: int, before1, before2) -> dict:
    """Build a swap action dict."""
    return {
        "swapped": [idx1, idx2],
        "before": [before1, before2],
        "after": [before2, before1],
    }


def bs_viz_array(
    arr: list,
    highlights: list[int] | None = None,
    comparing: bool = False,
    swap_animation: list[int] | None = None,
    sorted_indices: list[int] | None = None,
    complete: bool = False,
    message: str = "",
) -> dict:
    """Build an array visualization dict."""
    viz = {
        "type": "array",
        "data": list(arr),  # copy
        "highlights": highlights or [],
        "comparing": comparing,
        "swapAnimation": swap_animation or [],
        "sorted": sorted_indices or [],
        "complete": complete,
    }
    if message:
        viz["message"] = message
    if swap_animation:
        viz["newArray"] = list(arr)  # post-swap snapshot
    return viz


def bs_sorted_tail(n: int, passes_done: int) -> list[int]:
    """Build sorted-suffix indices [n-passes_done, ..., n-1]."""
    return list(range(n - passes_done, n))


def bs_action_assign(name: str, old_value, new_value) -> dict:
    """Build an assignment action dict."""
    return {
        "assigned": name,
        "old_value": old_value,
        "new_value": new_value,
    }


# ─── Invariant builder ─────────────────────────────────

def bs_invariant(id: str, label: str, expression: str, holds: bool, explanation: str = "") -> dict:
    """Build an invariant check dict."""
    return {
        "id": id,
        "label": label,
        "expression": expression,
        "holds": holds,
        "explanation": explanation,
    }


# ─── Internal helpers ──────────────────────────────────

def _serialize(value):
    """Make a value JSON-serializable."""
    if isinstance(value, (int, float, bool, str)) or value is None:
        return value
    if isinstance(value, (list, tuple)):
        return [_serialize(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _serialize(v) for k, v in value.items()}
    if isinstance(value, set):
        return sorted(_serialize(v) for v in value)
    return str(value)
