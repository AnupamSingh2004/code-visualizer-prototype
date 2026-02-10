"""
Ollama LLM client for BooleanStack.

Handles:
  1. Code analysis  → identify algorithm, invariants, key variables
  2. Instrumentation guidance → where to insert tracking
  3. Frame enrichment → human-readable explanations per step

Recommended model: qwen2.5-coder:7b
  - Fast (~1-3s per call)
  - Excellent code understanding
  - Runs on 8GB+ VRAM

Fallback order: qwen2.5-coder:7b → codellama:7b → llama3.1:8b
"""
import json
import requests
from typing import Any, Optional

from engine.config import OLLAMA_BASE_URL, OLLAMA_MODEL, OLLAMA_TIMEOUT


class OllamaClient:
    def __init__(self, model: str = OLLAMA_MODEL, base_url: str = OLLAMA_BASE_URL):
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.api_url = f"{self.base_url}/api/generate"

    # ─── Raw generation ──────────────────────────────────
    def generate(self, prompt: str, system: str = "", temperature: float = 0.1) -> str:
        """Send a prompt to Ollama and return the full response text."""
        payload = {
            "model": self.model,
            "prompt": prompt,
            "system": system,
            "stream": False,
            "options": {
                "temperature": temperature,
                "num_predict": 8192,
            },
        }
        try:
            resp = requests.post(self.api_url, json=payload, timeout=OLLAMA_TIMEOUT)
            resp.raise_for_status()
            return resp.json().get("response", "")
        except requests.exceptions.ConnectionError:
            print(f"[WARN] Ollama not reachable at {self.base_url}. Using fallback.")
            return ""
        except Exception as e:
            print(f"[WARN] Ollama error: {e}. Using fallback.")
            return ""

    def generate_json(self, prompt: str, system: str = "") -> Optional[dict]:
        """Generate and parse JSON from Ollama. Returns None on failure."""
        raw = self.generate(prompt, system)
        if not raw:
            return None
        # Try to extract JSON from the response
        try:
            # Look for JSON block in markdown code fences
            if "```json" in raw:
                raw = raw.split("```json")[1].split("```")[0]
            elif "```" in raw:
                raw = raw.split("```")[1].split("```")[0]
            return json.loads(raw.strip())
        except json.JSONDecodeError:
            # Try to find any JSON object in the text
            start = raw.find("{")
            end = raw.rfind("}") + 1
            if start >= 0 and end > start:
                try:
                    return json.loads(raw[start:end])
                except json.JSONDecodeError:
                    pass
            return None

    # ─── High-level methods ──────────────────────────────

    def analyze_code(self, code: str, language: str = "cpp") -> dict:
        """
        Analyze code to identify:
          - algorithm_name
          - algorithm_type (sorting, searching, graph, etc.)
          - time_complexity
          - space_complexity
          - key_variables (which variables to track and why)
          - invariants (rules that must hold at specific points)
          - significant_lines (lines where important things happen)
        """
        system = """You are a computer science algorithm analysis expert.
Analyze the given code and return ONLY a JSON object with no extra text.
Be precise about invariants — these are properties that MUST be true
at specific points in the algorithm's execution."""

        prompt = f"""Analyze this {language} code and return a JSON object:

```{language}
{code}
```

Return EXACTLY this JSON structure:
{{
  "algorithm_name": "human readable name",
  "algorithm_type": "sorting|searching|graph|tree|dp|string|other",
  "time_complexity": "O(...)",
  "space_complexity": "O(...)",
  "key_variables": [
    {{
      "name": "variable_name",
      "role": "what this variable does in the algorithm",
      "track_type": "scalar|array|pointer|counter"
    }}
  ],
  "invariants": [
    {{
      "id": "short_id",
      "label": "Human readable name",
      "expression": "logical expression in terms of variables",
      "check_point": "where to check: loop_body|loop_end|function_end",
      "explanation": "why this invariant matters for correctness"
    }}
  ],
  "significant_lines": [
    {{
      "line": 1,
      "why": "reason this line is important"
    }}
  ]
}}"""

        result = self.generate_json(prompt, system)
        if result:
            return result

        # Fallback: return a basic analysis
        return self._fallback_analysis(code)

    def enrich_frames(self, code: str, algorithm_info: dict, frames_summary: list[dict]) -> list[dict]:
        """
        Given algorithm info and a summary of frames, generate
        human-readable explanations for each frame.

        We send a BATCH of frames (not one-by-one) to minimize LLM calls.
        """
        system = """You are an algorithm teaching assistant.
Generate clear, educational explanations for each execution step.
Return ONLY a JSON array."""

        # Only send essential frame info to keep prompt small
        compact_frames = []
        for f in frames_summary[:50]:  # limit to prevent token overflow
            compact_frames.append({
                "stepId": f.get("stepId"),
                "line": f.get("line"),
                "type": f.get("type", ""),
                "code": f.get("code", ""),
                "variables": {k: v.get("value") for k, v in f.get("variables", {}).items()},
            })

        prompt = f"""Algorithm: {algorithm_info.get('algorithm_name', 'unknown')}
Type: {algorithm_info.get('algorithm_type', 'unknown')}

Original code:
```
{code}
```

Here are the execution steps. For EACH step, provide a short and detailed explanation.
Return a JSON array of objects, one per step:

Steps:
{json.dumps(compact_frames, indent=2)}

Return format (JSON array):
[
  {{
    "stepId": 1,
    "short": "one line explanation",
    "detailed": "2-3 sentence educational explanation",
    "algorithm_progress": "e.g. Pass 1 of N, comparing element 0 with 1"
  }},
  ...
]"""

        result = self.generate_json(prompt, system)
        if isinstance(result, list):
            return result
        if isinstance(result, dict) and "explanations" in result:
            return result["explanations"]
        return []

    def generate_invariants_code(self, code: str, invariants: list[dict], language: str = "cpp") -> str:
        """
        Ask the LLM to generate C++ invariant-checking expressions
        that can be inserted into the instrumented code.
        """
        system = """You are a C++ expert. Generate invariant checking code.
Return ONLY the C++ code snippets, no explanations."""

        invariant_descriptions = json.dumps(invariants, indent=2)

        prompt = f"""Given this {language} code:

```{language}
{code}
```

And these invariants to check:
{invariant_descriptions}

For each invariant, generate a C++ boolean expression that evaluates to true when the invariant holds.
Return a JSON object mapping invariant id to C++ expression:

Example:
{{
  "sorted_suffix": "std::is_sorted(arr + n - i, arr + n)",
  "bounds_valid": "j >= 0 && j < n - i - 1"
}}

Return ONLY the JSON object."""

        result = self.generate_json(prompt, system)
        return result if result else {}

    # ─── Fallback (no LLM) ──────────────────────────────

    def _fallback_analysis(self, code: str) -> dict:
        """Basic pattern-matching fallback when LLM is unavailable."""
        code_lower = code.lower()

        algo_name = "Unknown Algorithm"
        algo_type = "other"

        if "sort" in code_lower or "bubble" in code_lower:
            algo_name = "Bubble Sort"
            algo_type = "sorting"
        elif "binary" in code_lower and "search" in code_lower:
            algo_name = "Binary Search"
            algo_type = "searching"
        elif "merge" in code_lower:
            algo_name = "Merge Sort"
            algo_type = "sorting"

        return {
            "algorithm_name": algo_name,
            "algorithm_type": algo_type,
            "time_complexity": "unknown",
            "space_complexity": "unknown",
            "key_variables": [],
            "invariants": [],
            "significant_lines": [],
        }

    # ─── Health check ────────────────────────────────────

    def is_available(self) -> bool:
        """Check if Ollama is running and the model is loaded."""
        try:
            resp = requests.get(f"{self.base_url}/api/tags", timeout=5)
            if resp.status_code == 200:
                models = [m["name"] for m in resp.json().get("models", [])]
                return any(self.model.split(":")[0] in m for m in models)
        except Exception:
            pass
        return False
