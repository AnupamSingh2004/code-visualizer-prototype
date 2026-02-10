# BooleanStack Engine

**A code visualization engine that transforms source code into step-by-step animated execution frames.**

BooleanStack takes algorithms written in **C++**, **Python**, or **Java**, instruments them with tracking calls using an LLM, executes the instrumented code, and produces a rich JSON visualization — every comparison, every swap, every variable change — ready for a frontend to render as an interactive animation.

---

## Table of Contents

- [How It Works](#how-it-works)
- [Architecture](#architecture)
- [Project Structure](#project-structure)
- [Prerequisites](#prerequisites)
- [Installation](#installation)
- [Usage](#usage)
- [Pipeline Deep Dive](#pipeline-deep-dive)
  - [1. Language Detection](#1-language-detection)
  - [2. LLM Instrumentation](#2-llm-instrumentation)
  - [3. Multi-Language Execution](#3-multi-language-execution)
  - [4. Frame Collection](#4-frame-collection)
- [Frame Format](#frame-format)
- [Tracker API](#tracker-api)
  - [Python Tracker](#python-tracker)
  - [C++ Tracker](#c-tracker)
  - [Java Tracker](#java-tracker)
- [Configuration](#configuration)
- [Sample Output](#sample-output)
- [Adding a New Sample](#adding-a-new-sample)
- [Supported Models](#supported-models)
- [Troubleshooting](#troubleshooting)

---

## How It Works

```
┌──────────────┐     ┌─────────────────┐     ┌──────────────┐     ┌──────────────────┐
│  Source Code  │ ──▶ │ LLM Instrumentor│ ──▶ │   Executor   │ ──▶ │  Frame Collector  │
│ (C++/Py/Java)│     │   (Ollama LLM)  │     │ (g++/python/ │     │  (parse JSON from │
│              │     │  + post-process  │     │    javac)    │     │   stdout markers) │
└──────────────┘     └─────────────────┘     └──────────────┘     └──────────────────┘
                                                                          │
                                                                          ▼
                                                                  ┌──────────────────┐
                                                                  │ visualization.json│
                                                                  │  (array of Frame  │
                                                                  │   objects + meta)  │
                                                                  └──────────────────┘
```

1. **Read** the source code and detect the language.
2. **Instrument** by sending the code + tracker API reference to a local LLM (via Ollama). The LLM injects tracking calls (`emit`, `pushCall`, `popCall`, `actionCompare`, `actionSwap`, `vizArray`, etc.) throughout the code.
3. **Post-process** the LLM output to fix common mistakes (wrong import paths, stray print statements, incorrect include paths).
4. **Validate** the instrumented code for correctness (tracker imports, emit calls, variable tracking, call stack management).
5. **Compile & Execute** in the appropriate runtime (g++ for C++, Python interpreter for Python, javac/java for Java).
6. **Collect** JSON frames from stdout (delimited by `<<<__BSFRAME__>>>` markers) and convert them into Pydantic `Frame` models with automatic change detection.
7. **Output** the final `visualization.json` with metadata, source code, and the complete frame array.

---

## Architecture

```
engine/
├── main_v3.py              # Primary entry point (multi-language, LLM pipeline)
├── main.py                 # Legacy v1 entry point (C++ only, AST-based)
├── config.py               # All configuration (paths, compiler flags, Ollama settings)
│
├── llm/
│   └── ollama_client.py    # Ollama HTTP client (generate, analyze, extract JSON)
│
├── models/
│   ├── frame.py            # Pydantic models: Frame, Action, Visualization, VariableState
│   └── visualization.py    # Visualization data structures
│
├── pipeline/
│   ├── llm_instrumentor.py # LLM-based instrumentor (C++, Python, Java prompts + post-processing)
│   ├── instrumentor.py     # Legacy AST-based C++ instrumentor
│   ├── ast_parser.py       # C++ AST parsing (used by legacy pipeline)
│   ├── multi_executor.py   # Multi-language compiler/runner
│   ├── frame_collector.py  # Parses JSON frames from stdout into Frame objects
│   └── enricher.py         # LLM-based frame enrichment (explanations)
│
├── tracking/
│   ├── tracker.h           # C++ tracking header — emits JSON frames to stdout
│   ├── tracker.py          # Python tracking module — equivalent of tracker.h
│   └── Tracker.java        # Java tracking class — equivalent of tracker.h
│
├── samples/
│   ├── bubble_sort.cpp     # Sample: Bubble Sort in C++
│   ├── bubble_sort.py      # Sample: Bubble Sort in Python
│   └── BubbleSort.java     # Sample: Bubble Sort in Java
│
└── output/
    └── visualization.json  # Generated output (frames + metadata)
```

---

## Prerequisites

| Dependency | Version | Purpose |
|---|---|---|
| **Python** | 3.11+ | Engine runtime |
| **Ollama** | Latest | Local LLM inference |
| **g++** | 9+ (C++17) | Compiling C++ samples |
| **javac / java** | 11+ | Compiling/running Java samples *(optional)* |
| **pydantic** | 2.x | Frame model validation |
| **requests** | Latest | Ollama HTTP client |

---

## Installation

### 1. Clone the repository

```bash
git clone https://github.com/orkait/booleanstack-proto.git
cd booleanstack-proto
```

### 2. Install Python dependencies

```bash
pip install pydantic requests
```

### 3. Install and start Ollama

```bash
# Install Ollama (Linux)
curl -fsSL https://ollama.com/install.sh | sh

# Pull the recommended model
ollama pull codellama:7b

# Ollama runs automatically as a service on port 11434
```

### 4. Verify the setup

```bash
# Check Ollama is running
curl http://localhost:11434/api/tags

# Check g++ is available (for C++ samples)
g++ --version

# Optional: Check Java (for Java samples)
javac -version
```

---

## Usage

### Run with a sample file

```bash
# Python sample — Bubble Sort
python -m engine.main_v3 --file engine/samples/bubble_sort.py

# C++ sample — Bubble Sort
python -m engine.main_v3 --file engine/samples/bubble_sort.cpp

# Java sample — Bubble Sort
python -m engine.main_v3 --file engine/samples/BubbleSort.java
```

### Run with a custom file

```bash
python -m engine.main_v3 --file /path/to/your/algorithm.py
python -m engine.main_v3 --file /path/to/your/algorithm.cpp
```

### Run with inline code

```bash
python -m engine.main_v3 --code "def foo(arr):
    for i in range(len(arr)):
        for j in range(len(arr)-i-1):
            if arr[j] > arr[j+1]:
                arr[j], arr[j+1] = arr[j+1], arr[j]

arr = [5, 3, 1]
foo(arr)"
```

### Skip LLM (C++ only — uses legacy AST instrumentor)

```bash
python -m engine.main_v3 --file engine/samples/bubble_sort.cpp --skip-llm
```

### Custom output path

```bash
python -m engine.main_v3 --file engine/samples/bubble_sort.py --output my_output.json
```

The output is written to `engine/output/visualization.json` by default.

---

## Pipeline Deep Dive

### 1. Language Detection

The `detect_language()` function in `multi_executor.py` determines the language from:
- **File extension** (`.cpp` → C++, `.py` → Python, `.java` → Java)
- **Content heuristics** as a fallback (`#include` → C++, `def ` → Python, `public static void main` → Java)

### 2. LLM Instrumentation

The `LLMInstrumentor` class in `llm_instrumentor.py` is the core of the pipeline. For each language it:

1. **Builds a comprehensive prompt** containing:
   - The full tracker API reference for that language
   - 10–12 mandatory instrumentation rules
   - A complete before/after example (e.g., raw bubble sort → fully instrumented bubble sort)
   - The user's source code to instrument

2. **Sends the prompt** to Ollama (default: `codellama:7b`, temperature 0.1)

3. **Extracts the code** from the LLM response (strips markdown fences, selects the largest code block)

4. **Post-processes** the output to fix common LLM mistakes:
   - **Python**: Fixes wrong `sys.path.insert` paths, removes stray `print()` calls
   - **C++**: Corrects `#include "tracker.h"` to use the absolute path, removes duplicate `<iostream>`, ensures `<algorithm>` is present, removes stray `cout`/`printf`
   - **Java**: Removes `import Tracker`, removes `System.out.print`, prevents class naming conflicts

5. **Validates** the instrumented code:
   - Checks for tracker include/import
   - Verifies presence of `push_call`/`pop_call`
   - Ensures `func_enter`, `func_exit`, and `compare` type emits exist
   - Checks for variable tracking (`__bs_var` in C++, proper `variables=` in Python)
   - Detects leftover stray print/cout statements

6. **Retries** (up to 2 times) if validation fails, sending the validation errors back to the LLM as a fix prompt.

### 3. Multi-Language Execution

The `MultiExecutor` class handles compilation and execution:

| Language | Compilation | Execution | Tracker |
|---|---|---|---|
| **C++** | `g++ -std=c++17 -g -O0 -fsanitize=undefined -I{tracking_dir_parent}` | Runs the compiled binary | `tracker.h` (included via `-I` flag) |
| **Python** | N/A (interpreted) | `python {file}` with `PYTHONPATH` set to include tracking dir | `tracker.py` (imported as module) |
| **Java** | `javac` with `Tracker.java` copied alongside | `java -cp {build_dir} {ClassName}` | `Tracker.java` (compiled alongside) |

All execution happens in a sandboxed build directory (`engine/.build/`).

### 4. Frame Collection

The `FrameCollector` parses stdout from the executed program:

1. Splits output on `<<<__BSFRAME__>>>` markers
2. Extracts JSON between start/end markers
3. Parses each JSON object into a Pydantic `Frame` model
4. Computes **change detection** automatically — for each variable, tracks `old` vs `new` values between consecutive frames
5. Sets the `changed` flag on `VariableState` when a variable's value differs from the previous frame

---

## Frame Format

Each execution step produces one `Frame` object. The frontend receives an array of these and plays them like a movie.

```json
{
  "stepId": 4,
  "line": 5,
  "type": "swap",
  "code": "std::swap(arr[j], arr[j+1])",
  "action": {
    "comparing": null,
    "values": null,
    "result": null,
    "swapped": [0, 1],
    "before": [64, 34],
    "after": [34, 64]
  },
  "variables": {
    "arr": { "type": "array<int>", "value": [34, 64, 25, 12, 22], "changed": true },
    "n":   { "type": "int", "value": 5, "changed": false },
    "i":   { "type": "int", "value": 0, "changed": false },
    "j":   { "type": "int", "value": 0, "changed": false }
  },
  "callStack": ["bubbleSort"],
  "visualization": {
    "type": "array",
    "data": [34, 64, 25, 12, 22],
    "highlights": [0, 1],
    "comparing": false,
    "swapAnimation": [0, 1],
    "newArray": [34, 64, 25, 12, 22],
    "sorted": [],
    "complete": false,
    "message": ""
  },
  "invariants": [],
  "explanation": { "short": "", "detailed": "", "algorithm_progress": "", "complexity_note": "" },
  "changes": {
    "arr": { "new": [34, 64, 25, 12, 22], "old": [64, 34, 25, 12, 22] }
  }
}
```

### Frame Types

| Type | Description |
|---|---|
| `func_enter` | A function was entered |
| `func_exit` | A function returned |
| `loop` | A loop iteration started (new values of loop variables) |
| `compare` | Two elements were compared |
| `swap` | Two elements were swapped |
| `assign` | A variable was assigned |
| `state` | Generic state snapshot |

### Visualization Fields

| Field | Type | Description |
|---|---|---|
| `type` | string | Data structure type: `"array"`, `"linked-list"`, `"tree"`, `"graph"` |
| `data` | array | Current state of the data structure |
| `highlights` | int[] | Indices currently being examined |
| `comparing` | bool | Whether a comparison is in progress |
| `swapAnimation` | int[] | `[i, j]` — indices to animate swapping |
| `newArray` | int[] | Array state after a swap |
| `sorted` | int[] | Indices known to be in their final sorted position |
| `complete` | bool | Whether the algorithm has finished |
| `message` | string | Status message (e.g., `"Sorted!"`) |

---

## Tracker API

Each language has a tracker library that emits JSON frames to stdout. The LLM instruments the code to call these functions.

### Python Tracker

```python
from tracker import *

bs_push_call("functionName")      # Push onto call stack
bs_pop_call()                     # Pop from call stack

bs_emit(line, type, code,         # Emit a frame
    variables={"name": ("type", value)},
    action={"comparing": [i,j], "values": [v1,v2], "result": True},
    viz={"type": "array", "data": arr, "highlights": [i,j]})

bs_action_compare(i, j, v1, v2, result)    # Build compare action dict
bs_action_swap(i, j, before, after)        # Build swap action dict
bs_viz_array(arr, highlights=[], comparing=False, swapAnimation=[], sorted_indices=[])
bs_sorted_tail(n, i)              # Returns list of sorted tail indices [n-1, n-2, ..., n-i]
```

### C++ Tracker

```cpp
#include "tracking/tracker.h"

__bs_push_call("functionName");   // Push onto call stack
__bs_pop_call();                  // Pop from call stack

__bs_emit(line, "type", "code",   // Emit a frame
    {__bs_var("name", "type", value)},    // variables
    __bs_action_compare(i, j, v1, v2, result),  // action
    __bs_viz_array(arr, n, {i,j}, true, {}, {})  // visualization
);

// Helpers
__bs_action_compare(i, j, v1, v2, result)  // compare action string
__bs_action_swap(i, j, b1, b2, a1, a2)     // swap action string
__bs_viz_array(arr, n, highlights, comparing, swapAnim, sorted)
__bs_sorted_tail(n, i)            // Returns sorted tail indices string
__bs_var("name", "int", value)    // Build variable JSON
```

### Java Tracker

```java
// Tracker.java is compiled alongside your code

Tracker.pushCall("functionName");   // Push onto call stack
Tracker.popCall();                  // Pop from call stack

Tracker.emit(line, "type", "code", // Emit a frame
    new String[][]{{"name", "int", Tracker.toJson(value)}},  // variables
    Tracker.actionCompare(i, j, v1, v2, result),              // action
    Tracker.vizArray(arr, highlights, comparing, swapAnim, sorted)
);

// Helpers
Tracker.actionCompare(i, j, v1, v2, result)
Tracker.actionSwap(i, j, b1, b2, a1, a2)
Tracker.vizArray(arr, highlights, comparing, swapAnim, sorted)
Tracker.sortedTail(n, i)
Tracker.toJson(value)              // Serialize to JSON
Tracker.arrJson(arr)               // Serialize int[] to JSON array
```

---

## Configuration

All configuration lives in `engine/config.py`:

| Setting | Default | Description |
|---|---|---|
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Ollama server URL |
| `OLLAMA_MODEL` | `codellama:7b` | LLM model for instrumentation |
| `OLLAMA_TIMEOUT` | `300` seconds | Timeout per LLM call |
| `CXX` | `g++` | C++ compiler |
| `CXX_FLAGS` | `["-std=c++17", "-g", "-O0", "-fsanitize=undefined"]` | Compiler flags |
| `COMPILE_TIMEOUT` | `15` seconds | Max compilation time |
| `EXECUTE_TIMEOUT` | `10` seconds | Max execution time |
| `MAX_FRAMES` | `2000` | Safety limit on frame count |
| `FRAME_START_MARKER` | `<<<__BSFRAME__>>>` | Frame delimiter in stdout |
| `FRAME_END_MARKER` | `<<</__BSFRAME__>>>` | Frame delimiter in stdout |

---

## Sample Output

Running the C++ bubble sort sample:

```bash
python -m engine.main_v3 --file engine/samples/bubble_sort.cpp
```

Produces 31 frames showing the complete execution:

```
Step  1: func_enter  → bubbleSort called with arr=[64, 34, 25, 12, 22]
Step  2: loop        → i=0, j=0, highlighting [0, 1]
Step  3: compare     → arr[0]=64 > arr[1]=34? → true
Step  4: swap        → swap(arr[0], arr[1]): [64,34] → [34,64]
Step  5: loop        → j=1, highlighting [1, 2]
Step  6: compare     → arr[1]=64 > arr[2]=25? → true
Step  7: swap        → swap(arr[1], arr[2]): [64,25] → [25,64]
  ...
Step 30: compare     → arr[0]=12 > arr[1]=22? → false (no swap needed)
Step 31: func_exit   → bubbleSort complete, arr=[12, 22, 25, 34, 64], sorted!
```

The `visualization.sorted` field progressively fills: `[] → [4] → [3,4] → [2,3,4] → ...` showing which elements have reached their final position — the core invariant of bubble sort.

---

## Adding a New Sample

1. Write your algorithm in `engine/samples/`:
   ```
   engine/samples/selection_sort.py
   ```

2. Run the pipeline:
   ```bash
   python -m engine.main_v3 --file engine/samples/selection_sort.py
   ```

3. The LLM will automatically instrument it with tracking calls. The output appears at `engine/output/visualization.json`.

> **Tip:** The code should contain a main/entry point that calls the algorithm with sample data. The LLM needs to see the full program to instrument it properly.

---

## Supported Models

The engine works with any Ollama model, but code-specialized models produce much better instrumentation:

| Model | Speed | Quality | Notes |
|---|---|---|---|
| `codellama:7b` | ⚡ Fast | ✅ Good | **Recommended** — reliable instrumentation |
| `qwen2.5-coder:7b` | 🐢 Slow | ✅ Excellent | Best code understanding, but uses "thinking" tokens |
| `deepseek-coder:6.7b` | ⚡ Fast | ✅ Good | Strong alternative |
| `llama3.1:8b` | ⚡ Fast | ⚠️ Fair | General purpose, less reliable for code |

To switch models, edit `OLLAMA_MODEL` in `engine/config.py` or pull a new model:

```bash
ollama pull qwen2.5-coder:7b
```

---

## Troubleshooting

### Ollama not reachable

```
[WARN] Ollama not reachable at http://localhost:11434
```

Make sure Ollama is running:
```bash
ollama serve    # or: systemctl start ollama
```

### LLM instrumentation is slow

Instrumentation typically takes 60–120 seconds with `codellama:7b`. This is normal — the LLM needs to generate the full instrumented code. Consider:
- Using a GPU-accelerated Ollama setup
- The result is cached in `engine/output/` — subsequent pipeline stages are fast (~1–2 seconds)

### `javac` not found

Java compilation requires the JDK:
```bash
sudo apt install default-jdk    # Debian/Ubuntu
```

### Compilation errors in instrumented code

The LLM may occasionally produce code that doesn't compile. The pipeline retries up to 2 times, sending the compiler errors back to the LLM. If it still fails:
- Check the instrumented code in `engine/output/debug_instrumented.{cpp,py,java}`
- Try a different LLM model
- Simplify the input code

### No frames collected

If the pipeline reports 0 frames:
- The instrumented code may have runtime errors — check stderr output
- The tracking calls may be missing — validate the instrumented code has `emit()` calls
- The frame markers may be malformed — check stdout for `<<<__BSFRAME__>>>` markers

---

## Legacy Pipeline (v1)

The original pipeline (`engine/main.py`) uses an AST-based approach for C++ only:

```bash
python -m engine.main --file engine/samples/bubble_sort.cpp
```

It parses the C++ AST directly to find instrumentation points (loops, comparisons, swaps) rather than using an LLM. This is faster but only supports C++ and handles a narrower range of code patterns. The v3 pipeline (`main_v3.py`) supersedes this for all new usage.

---

## License

This project is part of the BooleanStack platform by [Orkait](https://github.com/orkait).
