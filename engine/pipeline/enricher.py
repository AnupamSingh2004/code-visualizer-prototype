"""
Frame Enricher — v2

Takes raw frames and enriches them with LLM-generated explanations.
Uses a batch approach: send all frames to the LLM once, get back
explanations, then merge them into the frames.

Updated for v2 frame format (stepId, type, code, action, callStack, visualization).
"""
from engine.models.frame import Frame, LLMEnrichment
from engine.llm.ollama_client import OllamaClient
from engine.pipeline.frame_collector import FrameCollector


class FrameEnricher:
    def __init__(self, llm: OllamaClient):
        self.llm = llm
        self.collector = FrameCollector()

    def enrich(
        self,
        frames: list[Frame],
        source_code: str,
        algorithm_info: dict,
    ) -> list[Frame]:
        """
        Add LLM-generated explanations to each frame.
        Falls back to template-based explanations if LLM is unavailable.
        """
        summaries = self.collector.to_summary(frames)
        explanations = self.llm.enrich_frames(source_code, algorithm_info, summaries)

        expl_map = {}
        for e in explanations:
            if isinstance(e, dict) and "stepId" in e:
                expl_map[e["stepId"]] = e

        for frame in frames:
            expl = expl_map.get(frame.stepId)
            if expl:
                frame.explanation = LLMEnrichment(
                    short=expl.get("short", ""),
                    detailed=expl.get("detailed", ""),
                    algorithm_progress=expl.get("algorithm_progress", ""),
                    complexity_note=expl.get("complexity_note", ""),
                )
            else:
                frame.explanation = self._template_explanation(frame, algorithm_info)

        return frames

    def _template_explanation(self, frame: Frame, algo_info: dict) -> LLMEnrichment:
        """Generate a basic explanation from the frame data (v2 format)."""
        ft = frame.type
        algo_name = algo_info.get("algorithm_name", "Algorithm")
        act = frame.action

        short = ""
        detailed = ""
        progress = ""

        if ft == "func_enter":
            short = f"Starting {algo_name}"
            arr_var = self._find_array_var(frame)
            if arr_var:
                detailed = (
                    f"The function begins with input array: {arr_var.value}. "
                    f"The algorithm will process this step by step."
                )
            progress = "Initialization"

        elif ft == "compare":
            if act.comparing and act.values:
                i, j = act.comparing
                v1, v2 = act.values
                result = act.result
                short = f"Comparing arr[{i}]={v1} with arr[{j}]={v2}"
                if result:
                    detailed = f"arr[{i}]={v1} > arr[{j}]={v2} → out of order, will swap."
                else:
                    detailed = f"arr[{i}]={v1} ≤ arr[{j}]={v2} → in order, no swap needed."

        elif ft == "swap_before":
            if act.swapped and act.before:
                i, j = act.swapped
                v1, v2 = act.before
                short = f"About to swap arr[{i}]={v1} and arr[{j}]={v2}"

        elif ft == "swap_after":
            if act.swapped and act.after:
                i, j = act.swapped
                v1, v2 = act.after
                short = f"Swapped → arr[{i}]={v1}, arr[{j}]={v2}"
                arr_var = self._find_array_var(frame)
                if arr_var:
                    detailed = f"Array is now: {arr_var.value}"

        elif ft == "loop":
            loop_vars = {k: v.value for k, v in frame.variables.items()
                         if v.type == "int" and k not in ("n",)}
            short = f"Loop iteration: {loop_vars}"
            progress = f"Step {frame.stepId}"

        elif ft in ("func_exit", "return"):
            arr_var = self._find_array_var(frame)
            short = f"{algo_name} complete!"
            if arr_var:
                detailed = f"Final sorted array: {arr_var.value}"
            progress = "Complete"

        elif ft == "declaration":
            changed = {k: v.value for k, v in frame.variables.items() if v.changed}
            short = f"Variable declared: {changed}"

        else:
            short = f"Step {frame.stepId}: {ft}"

        return LLMEnrichment(
            short=short,
            detailed=detailed,
            algorithm_progress=progress,
        )

    @staticmethod
    def _find_array_var(frame: Frame):
        """Find the first array-type variable in the frame."""
        return next(
            (v for v in frame.variables.values() if v.type.startswith("array")),
            None,
        )
