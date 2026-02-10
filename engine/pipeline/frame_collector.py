"""
Frame Collector — v2

Parses the raw stdout from an instrumented C++ program,
extracts JSON frames from between the markers, and converts
them into our Pydantic Frame models.

Matches tracker.h v2 output format:
  { stepId, line, type, code, action, variables, callStack, visualization, invariants }
"""
import json
from typing import Any

from engine.config import FRAME_START_MARKER, FRAME_END_MARKER, MAX_FRAMES
from engine.models.frame import (
    Frame, VariableState, Visualization,
    Action, InvariantCheck, LLMEnrichment,
)


class FrameCollector:
    """Extract and parse frames from instrumented program output."""

    def collect(self, raw_output: str) -> list[Frame]:
        raw_frames = self._extract_raw_frames(raw_output)
        frames: list[Frame] = []
        prev_variables: dict[str, Any] = {}

        for raw in raw_frames[:MAX_FRAMES]:
            frame = self._parse_frame(raw, prev_variables)
            if frame:
                frames.append(frame)
                prev_variables = {
                    k: v.value for k, v in frame.variables.items()
                }

        return frames

    def _extract_raw_frames(self, output: str) -> list[dict]:
        """Extract JSON objects from between frame markers."""
        frames = []
        parts = output.split(FRAME_START_MARKER)
        for part in parts[1:]:
            if FRAME_END_MARKER in part:
                json_str = part.split(FRAME_END_MARKER)[0].strip()
                try:
                    frames.append(json.loads(json_str))
                except json.JSONDecodeError as e:
                    print(f"[WARN] Failed to parse frame JSON: {e}")
                    print(f"       Raw: {json_str[:200]}...")
        return frames

    def _parse_frame(self, raw: dict, prev_variables: dict) -> Frame | None:
        """Convert a raw JSON dict into a Frame model (v2 format)."""
        try:
            # ── Variables with change detection ───────────
            variables: dict[str, VariableState] = {}
            for name, var_data in raw.get("variables", {}).items():
                if isinstance(var_data, dict):
                    value = var_data.get("value")
                    var_type = var_data.get("type", "unknown")
                else:
                    value = var_data
                    var_type = type(var_data).__name__

                changed = (name not in prev_variables
                           or prev_variables.get(name) != value)
                variables[name] = VariableState(
                    type=var_type, value=value, changed=changed,
                )

            # ── Action ───────────────────────────────────
            action_raw = raw.get("action", {})
            action = Action(**action_raw) if isinstance(action_raw, dict) else Action()

            # ── Visualization ────────────────────────────
            viz = None
            viz_raw = raw.get("visualization")
            if viz_raw and isinstance(viz_raw, dict):
                viz = Visualization(
                    type=viz_raw.get("type", "array"),
                    data=viz_raw.get("data"),
                    highlights=viz_raw.get("highlights", []),
                    comparing=viz_raw.get("comparing", False),
                    swapAnimation=viz_raw.get("swapAnimation", []),
                    newArray=viz_raw.get("newArray"),
                    sorted=viz_raw.get("sorted", []),
                    complete=viz_raw.get("complete", False),
                    message=viz_raw.get("message", ""),
                )

            # ── Invariants ───────────────────────────────
            invariants = [
                InvariantCheck(
                    id=inv.get("id", ""),
                    label=inv.get("label", ""),
                    expression=inv.get("expression", ""),
                    holds=inv.get("holds", True),
                    explanation=inv.get("explanation", ""),
                )
                for inv in raw.get("invariants", [])
            ]

            # ── Changes delta ────────────────────────────
            changes = {}
            for name, vs in variables.items():
                if vs.changed:
                    changes[name] = {
                        "new": vs.value,
                        "old": prev_variables.get(name),
                    }

            return Frame(
                stepId=raw.get("stepId", 0),
                line=raw.get("line", 0),
                type=raw.get("type", "unknown"),
                code=raw.get("code", ""),
                action=action,
                variables=variables,
                callStack=raw.get("callStack", []),
                visualization=viz,
                invariants=invariants,
                changes=changes,
            )

        except Exception as e:
            print(f"[WARN] Failed to parse frame: {e}")
            import traceback; traceback.print_exc()
            return None

    def to_summary(self, frames: list[Frame]) -> list[dict]:
        """Compact summary for sending to the LLM."""
        return [
            {
                "stepId": f.stepId,
                "line": f.line,
                "type": f.type,
                "code": f.code,
                "variables": {
                    k: {"value": v.value, "changed": v.changed}
                    for k, v in f.variables.items()
                },
            }
            for f in frames
        ]
