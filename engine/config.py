"""
BooleanStack Engine Configuration
"""
from pathlib import Path

# ─── Paths ───────────────────────────────────────────────
ENGINE_DIR = Path(__file__).parent
PROJECT_ROOT = ENGINE_DIR.parent
OUTPUT_DIR = ENGINE_DIR / "output"
SAMPLES_DIR = ENGINE_DIR / "samples"
TRACKING_DIR = ENGINE_DIR / "tracking"
BUILD_DIR = ENGINE_DIR / ".build"

# Ensure dirs exist
OUTPUT_DIR.mkdir(exist_ok=True)
BUILD_DIR.mkdir(exist_ok=True)

# ─── Compiler ────────────────────────────────────────────
CXX = "g++"
CXX_FLAGS = ["-std=c++17", "-g", "-O0", "-fsanitize=undefined"]
COMPILE_TIMEOUT = 15  # seconds
EXECUTE_TIMEOUT = 10  # seconds
MAX_FRAMES = 2000     # safety limit

# ─── Ollama ──────────────────────────────────────────────
OLLAMA_BASE_URL = "http://localhost:11434"

# Recommended models (in order of preference):
#   1. codellama:7b       — fast, good for code instrumentation
#   2. qwen2.5-coder:7b   — best code understanding, but slow (thinks)
#   3. deepseek-coder:6.7b — strong code analysis
#   4. llama3.1:8b        — general purpose fallback
OLLAMA_MODEL = "codellama:7b"

OLLAMA_TIMEOUT = 300  # seconds per LLM call (instrumentation needs more time)

# ─── Frame markers (in C++ stdout) ──────────────────────
FRAME_START_MARKER = "<<<__BSFRAME__>>>"
FRAME_END_MARKER   = "<<</__BSFRAME__>>>"

# ─── Invariant check ────────────────────────────────────
INVARIANT_PASS = "✅"
INVARIANT_FAIL = "❌"
