"""
LLM-Based Code Instrumentor — Multi-Language

Sends source code + tracker API + concrete example to the LLM.
Uses string concatenation (not .format) for C++/Java to avoid {{ }} escaping hell.

Supports: C++, Python, Java
Each language has:
  - Full API reference for its tracker
  - Complete before/after instrumented example
  - Strict rules for proper frame generation
  - Post-processing to fix common LLM mistakes
"""
import re
import os
from engine.config import TRACKING_DIR
from engine.llm.ollama_client import OllamaClient


def _strip_comments(code: str, language: str) -> str:
    """Strip comments to keep prompt smaller."""
    lines = code.split("\n")
    out = []
    in_block = False
    for line in lines:
        if language in ("cpp", "java"):
            # Handle block comments
            if in_block:
                if "*/" in line:
                    in_block = False
                    line = line[line.index("*/") + 2:]
                else:
                    continue
            if "/*" in line:
                before = line[:line.index("/*")]
                if "*/" in line[line.index("/*"):]:
                    rest = line[line.index("/*"):]
                    after = rest[rest.index("*/") + 2:]
                    line = before + after
                else:
                    in_block = True
                    line = before
            s = re.sub(r'//.*$', '', line).rstrip()
        elif language == "python":
            s = re.sub(r'#.*$', '', line).rstrip()
        else:
            s = line.rstrip()
        if s:
            out.append(s)
    return "\n".join(out)


# ═══════════════════════════════════════════════════════════
# PYTHON PROMPT
# ═══════════════════════════════════════════════════════════

PYTHON_TEMPLATE = '''You are a code instrumentation expert. Your job is to add tracking calls to Python code so that EVERY execution step is recorded as a JSON frame for visualization.

## TRACKER API — from tracker import *

### Call stack (ONCE per function, NOT inside loops):
bs_push_call("function_name")   # at the very start of function body
bs_pop_call()                   # at the very end of function body (before return)

### Emit a frame (call at EVERY significant point):
bs_emit(
    line=N,                     # 1-based line number from original source
    type="T",                   # one of: "func_enter", "func_exit", "loop", "compare", "swap", "assignment", "return"
    code="source line text",    # the original source code at this line
    variables={{                  # dict of ALL live variables — ALWAYS use list(arr) for lists!
        "var_name": ("type_str", value),   # e.g. ("int", 5) or ("list[int]", list(arr))
    }},
    action=...,                 # None, or bs_action_compare(...), or bs_action_swap(...)
    visualization=bs_viz_array(arr, highlights=[], comparing=False, swap_animation=[], sorted_indices=[], complete=False, message="")
)

### Action builders:
bs_action_compare(idx1, idx2, val1, val2, result_bool)
    # Returns: {{"comparing": [idx1, idx2], "values": [val1, val2], "result": result_bool}}

bs_action_swap(idx1, idx2, before_val1, before_val2)
    # Returns: {{"swapped": [idx1, idx2], "before": [before_val1, before_val2], "after": [before_val2, before_val1]}}

### Visualization builder:
bs_viz_array(arr, highlights=[], comparing=False, swap_animation=[], sorted_indices=[], complete=False, message="")
    # arr: the list (will be copied internally)
    # highlights: indices to highlight in the UI [i, j]
    # comparing: True when showing a comparison
    # swap_animation: [i, j] to animate swap
    # sorted_indices: list of indices known to be in final position
    # complete: True on the very last frame
    # message: optional status text

### Helper:
bs_sorted_tail(n, passes_done)  # returns [n-passes_done, ..., n-1]

## MANDATORY RULES — follow ALL of these exactly:

1. IMPORT: First line must be: import sys; sys.path.insert(0, "{tracking_dir}"); from tracker import *
2. bs_push_call/bs_pop_call: Called ONCE wrapping the ENTIRE function body. NEVER inside loops.
3. EMIT EVERYWHERE: You MUST emit at EVERY one of these points:
   - "func_enter": immediately after bs_push_call, showing initial state
   - "loop": at the START of every loop iteration (for/while), showing counters
   - "compare": at EVERY if/comparison, even when the condition is False and no swap happens
   - "swap": AFTER every swap/mutation, showing the result
   - "assignment": at important variable assignments
   - "func_exit": right before bs_pop_call, with complete=True
4. VARIABLES: Every bs_emit MUST include ALL live variables in scope. For mutable objects (lists, dicts), ALWAYS use list(arr) or arr.copy(). Never pass bare mutable references.
5. COMPARISONS: For every comparison:
   - Evaluate the condition into a variable BEFORE the if: e.g. cmp = arr[j] > arr[j+1]
   - Emit with type="compare", action=bs_action_compare(...), comparing=True, highlights=[i,j]
   - Then do the if using the pre-evaluated variable
6. SWAPS: For every swap:
   - Capture before values BEFORE the swap: b1, b2 = arr[i], arr[j]
   - Perform the swap
   - Emit AFTER with type="swap", action=bs_action_swap(i, j, b1, b2), swap_animation=[i,j]
7. SORTED INDICES: Track which elements are in their final position. For bubble sort use bs_sorted_tail(n, i+1) after pass i. For selection sort mark index i as sorted after placing element. For insertion sort the first i+1 elements are sorted. Adapt for other algorithms.
8. FINAL FRAME: The last emit must have complete=True, sorted_indices=list(range(n)), message="Sorted!" (or appropriate completion message).
9. REMOVE all print() calls from the original code. The tracker output goes to stdout.
10. PRESERVE the original algorithm logic exactly — do not change what the code does.

## COMPLETE EXAMPLE

Input:
```python
def bubble_sort(arr):
    n = len(arr)
    for i in range(n - 1):
        for j in range(n - i - 1):
            if arr[j] > arr[j + 1]:
                arr[j], arr[j + 1] = arr[j + 1], arr[j]

arr = [5, 2, 8, 1, 9]
bubble_sort(arr)
print(arr)
```

Output:
```python
import sys; sys.path.insert(0, "{tracking_dir}"); from tracker import *

def bubble_sort(arr):
    n = len(arr)
    bs_push_call("bubble_sort")
    bs_emit(line=1, type="func_enter", code="def bubble_sort(arr):",
        variables={{"arr": ("list[int]", list(arr)), "n": ("int", n)}},
        visualization=bs_viz_array(arr))
    for i in range(n - 1):
        bs_emit(line=3, type="loop", code="for i in range(n - 1):",
            variables={{"arr": ("list[int]", list(arr)), "i": ("int", i), "n": ("int", n)}},
            visualization=bs_viz_array(arr, sorted_indices=bs_sorted_tail(n, i)))
        for j in range(n - i - 1):
            bs_emit(line=4, type="loop", code="for j in range(n - i - 1):",
                variables={{"arr": ("list[int]", list(arr)), "i": ("int", i), "j": ("int", j), "n": ("int", n)}},
                visualization=bs_viz_array(arr, highlights=[j, j+1], sorted_indices=bs_sorted_tail(n, i)))
            cmp = arr[j] > arr[j + 1]
            bs_emit(line=5, type="compare", code="if arr[j] > arr[j + 1]:",
                variables={{"arr": ("list[int]", list(arr)), "i": ("int", i), "j": ("int", j), "n": ("int", n)}},
                action=bs_action_compare(j, j+1, arr[j], arr[j+1], cmp),
                visualization=bs_viz_array(arr, highlights=[j, j+1], comparing=True, sorted_indices=bs_sorted_tail(n, i)))
            if cmp:
                b1, b2 = arr[j], arr[j + 1]
                arr[j], arr[j + 1] = arr[j + 1], arr[j]
                bs_emit(line=6, type="swap", code="arr[j], arr[j + 1] = arr[j + 1], arr[j]",
                    variables={{"arr": ("list[int]", list(arr)), "i": ("int", i), "j": ("int", j), "n": ("int", n)}},
                    action=bs_action_swap(j, j+1, b1, b2),
                    visualization=bs_viz_array(arr, highlights=[j, j+1], swap_animation=[j, j+1], sorted_indices=bs_sorted_tail(n, i)))
    bs_emit(line=1, type="func_exit", code="# bubble_sort complete",
        variables={{"arr": ("list[int]", list(arr)), "n": ("int", n)}},
        visualization=bs_viz_array(arr, sorted_indices=list(range(n)), complete=True, message="Sorted!"))
    bs_pop_call()

arr = [5, 2, 8, 1, 9]
bubble_sort(arr)
```

## NOW INSTRUMENT THIS CODE

```python
{source_code}
```

Return ONLY the instrumented Python code inside a ```python``` block. No explanations before or after.'''


# ═══════════════════════════════════════════════════════════
# C++ PROMPT — uses string concat to avoid {{ }} hell
# ═══════════════════════════════════════════════════════════

def _build_cpp_prompt(source_code: str, tracker_include_path: str) -> str:
    """Build C++ instrumentation prompt with full API reference and example."""
    return (
        'You are a code instrumentation expert. Your job is to add tracking calls to C++ code so that EVERY execution step is recorded as a JSON frame for visualization.\n\n'
        '## TRACKER API — #include "' + tracker_include_path + '"\n\n'
        '### Call stack (ONCE per function, NOT inside loops):\n'
        '__bs_push_call("function_name");  // at function start\n'
        '__bs_pop_call();                  // at function end\n\n'
        '### Emit a frame:\n'
        '__bs_emit(\n'
        '    line_number,          // int: 1-based line from original source\n'
        '    "type",               // string: "func_enter", "func_exit", "loop", "compare", "swap", "assignment", "return"\n'
        '    "code text",          // string: the original source line\n'
        '    {var1, var2, ...},    // std::vector<__bs_var>: ALL live variables\n'
        '    action_json,          // string: "{}" or __bs_action_compare(...) or __bs_action_swap(...)\n'
        '    viz_json              // string: __bs_viz_array(...)\n'
        ');\n\n'
        '### Variable entry struct:\n'
        '__bs_var{"name", "type", value_json}\n'
        '  // value_json: use __bs_to_json(scalar) or __bs_arr_json(arr, n) for arrays\n'
        '  // Example: __bs_var{"i", "int", __bs_to_json(i)}\n'
        '  // Example: __bs_var{"arr", "array<int>", __bs_arr_json(arr, n)}\n\n'
        '### Action builders:\n'
        '__bs_action_compare(idx1, idx2, val1, val2, bool_result)\n'
        '  // Returns JSON: {"comparing":[idx1,idx2],"values":[val1,val2],"result":bool}\n\n'
        '__bs_action_swap(idx1, idx2, before_val1, before_val2)\n'
        '  // Returns JSON: {"swapped":[idx1,idx2],"before":[b1,b2],"after":[b2,b1]}\n\n'
        '### Visualization builder:\n'
        '__bs_viz_array(arr, n, highlights, comparing, swap_animation, sorted, complete, message)\n'
        '  // arr: int array pointer\n'
        '  // n: array size\n'
        '  // highlights: std::vector<int> of indices to highlight, e.g. {j, j+1}\n'
        '  // comparing: bool — true when showing a comparison\n'
        '  // swap_animation: std::vector<int> — {i, j} to animate swap, {} for none\n'
        '  // sorted: std::vector<int> — indices in final position, use __bs_sorted_tail(n, passes)\n'
        '  // complete: bool — true on very last frame\n'
        '  // message: std::string — e.g. "Sorted!"\n'
        '  // NOTE: most params have defaults, minimum call: __bs_viz_array(arr, n)\n\n'
        '### Helper:\n'
        '__bs_sorted_tail(n, passes_done)  // returns vector<int> {n-passes, ..., n-1}\n\n'
        '## MANDATORY RULES — follow ALL of these exactly:\n\n'
        '1. INCLUDE: Replace all existing #include lines with ONLY:\n'
        '     #include "' + tracker_include_path + '"\n'
        '     #include <algorithm>\n'
        '   The tracker header already includes <iostream>, <string>, <vector>, <sstream>.\n'
        '   Do NOT include <iostream> separately.\n'
        '2. __bs_push_call/__bs_pop_call: Called ONCE wrapping the function body. NEVER inside loops.\n'
        '3. EMIT EVERYWHERE — you MUST emit at EVERY one of these points:\n'
        '   - "func_enter": right after __bs_push_call, showing ALL parameters and initial state\n'
        '   - "loop": at the START of every loop iteration, showing loop counter variables\n'
        '   - "compare": at EVERY if/comparison, even when condition is false and no swap happens\n'
        '   - "swap": AFTER every swap/mutation, showing the result\n'
        '   - "func_exit": right before __bs_pop_call, with complete=true, message="Sorted!" or appropriate\n'
        '4. VARIABLES: Every __bs_emit MUST include ALL live variables:\n'
        '   - Always include the array: __bs_var{"arr","array<int>",__bs_arr_json(arr,n)}\n'
        '   - Always include array size: __bs_var{"n","int",__bs_to_json(n)}\n'
        '   - Always include loop counters: __bs_var{"i","int",__bs_to_json(i)}, __bs_var{"j","int",__bs_to_json(j)}\n'
        '5. COMPARISONS: For every comparison:\n'
        '   - Evaluate condition into a bool first: bool cmp = arr[j] > arr[j+1];\n'
        '   - Emit with type="compare", action=__bs_action_compare(j,j+1,arr[j],arr[j+1],cmp)\n'
        '   - viz: highlights={j,j+1}, comparing=true\n'
        '   - Then use: if (cmp) { ... }\n'
        '6. SWAPS: For every swap:\n'
        '   - Capture before values BEFORE swap: int b0=arr[j], b1=arr[j+1];\n'
        '   - Perform the swap: std::swap(arr[j], arr[j+1]);\n'
        '   - Emit AFTER with type="swap", action=__bs_action_swap(j,j+1,b0,b1), swap_animation={j,j+1}\n'
        '7. SORTED INDICES: Use __bs_sorted_tail(n, passes) to track finalized positions.\n'
        '8. FINAL FRAME: Last emit must have complete=true, message="Sorted!" or appropriate.\n'
        '9. REMOVE all std::cout/printf/print statements from original code.\n'
        '10. PRESERVE the original algorithm logic exactly. Add braces {} around all if/for bodies.\n'
        '11. The code MUST compile standalone with g++ -std=c++17.\n\n'
        '## COMPLETE EXAMPLE\n\n'
        'Input:\n```cpp\n'
        '#include <iostream>\n'
        '#include <algorithm>\n\n'
        'void bubbleSort(int arr[], int n) {\n'
        '    for (int i = 0; i < n-1; i++)\n'
        '        for (int j = 0; j < n-i-1; j++)\n'
        '            if (arr[j] > arr[j+1])\n'
        '                std::swap(arr[j], arr[j+1]);\n'
        '}\n\n'
        'int main() {\n'
        '    int arr[] = {5, 2, 8, 1, 9};\n'
        '    int n = 5;\n'
        '    bubbleSort(arr, n);\n'
        '    for (int i = 0; i < n; i++) std::cout << arr[i] << " ";\n'
        '    return 0;\n'
        '}\n'
        '```\n\n'
        'Output:\n```cpp\n'
        '#include "' + tracker_include_path + '"\n'
        '#include <algorithm>\n\n'
        'void bubbleSort(int arr[], int n) {\n'
        '    __bs_push_call("bubbleSort");\n'
        '    __bs_emit(1, "func_enter", "void bubbleSort(int arr[], int n)",\n'
        '        {__bs_var{"arr","array<int>",__bs_arr_json(arr,n)}, __bs_var{"n","int",__bs_to_json(n)}},\n'
        '        "{}", __bs_viz_array(arr, n));\n'
        '    for (int i = 0; i < n-1; i++) {\n'
        '        for (int j = 0; j < n-i-1; j++) {\n'
        '            __bs_emit(3, "loop", "for j",\n'
        '                {__bs_var{"arr","array<int>",__bs_arr_json(arr,n)}, __bs_var{"n","int",__bs_to_json(n)},\n'
        '                 __bs_var{"i","int",__bs_to_json(i)}, __bs_var{"j","int",__bs_to_json(j)}},\n'
        '                "{}", __bs_viz_array(arr, n, {j, j+1}, false, {}, __bs_sorted_tail(n, i)));\n'
        '            bool cmp = arr[j] > arr[j+1];\n'
        '            __bs_emit(4, "compare", "if (arr[j] > arr[j+1])",\n'
        '                {__bs_var{"arr","array<int>",__bs_arr_json(arr,n)}, __bs_var{"n","int",__bs_to_json(n)},\n'
        '                 __bs_var{"i","int",__bs_to_json(i)}, __bs_var{"j","int",__bs_to_json(j)}},\n'
        '                __bs_action_compare(j, j+1, arr[j], arr[j+1], cmp),\n'
        '                __bs_viz_array(arr, n, {j, j+1}, true, {}, __bs_sorted_tail(n, i)));\n'
        '            if (cmp) {\n'
        '                int b0 = arr[j], b1 = arr[j+1];\n'
        '                std::swap(arr[j], arr[j+1]);\n'
        '                __bs_emit(5, "swap", "std::swap(arr[j], arr[j+1])",\n'
        '                    {__bs_var{"arr","array<int>",__bs_arr_json(arr,n)}, __bs_var{"n","int",__bs_to_json(n)},\n'
        '                     __bs_var{"i","int",__bs_to_json(i)}, __bs_var{"j","int",__bs_to_json(j)}},\n'
        '                    __bs_action_swap(j, j+1, b0, b1),\n'
        '                    __bs_viz_array(arr, n, {j, j+1}, false, {j, j+1}, __bs_sorted_tail(n, i)));\n'
        '            }\n'
        '        }\n'
        '    }\n'
        '    __bs_emit(1, "func_exit", "// bubbleSort complete",\n'
        '        {__bs_var{"arr","array<int>",__bs_arr_json(arr,n)}, __bs_var{"n","int",__bs_to_json(n)}},\n'
        '        "{}", __bs_viz_array(arr, n, {}, false, {}, __bs_sorted_tail(n, n-1), true, "Sorted!"));\n'
        '    __bs_pop_call();\n'
        '}\n\n'
        'int main() {\n'
        '    int arr[] = {5, 2, 8, 1, 9};\n'
        '    int n = 5;\n'
        '    bubbleSort(arr, n);\n'
        '    return 0;\n'
        '}\n'
        '```\n\n'
        '## NOW INSTRUMENT THIS CODE\n\n'
        '```cpp\n' + source_code + '\n```\n\n'
        'Return ONLY the instrumented C++ code inside a ```cpp``` block. No explanations before or after.'
    )


# ═══════════════════════════════════════════════════════════
# JAVA PROMPT — uses string concat to avoid {{ }} hell
# ═══════════════════════════════════════════════════════════

def _build_java_prompt(source_code: str) -> str:
    """Build Java instrumentation prompt with full API reference and example."""
    return (
        'You are a code instrumentation expert. Your job is to add tracking calls to Java code so that EVERY execution step is recorded as a JSON frame for visualization.\n\n'
        '## TRACKER API — Tracker class (compiled alongside your code automatically)\n\n'
        '### Call stack (ONCE per function, NOT inside loops):\n'
        'Tracker.pushCall("function_name");  // at function start\n'
        'Tracker.popCall();                  // at function end\n\n'
        '### Emit a frame:\n'
        'Tracker.emit(\n'
        '    line,                   // int: 1-based line from original source\n'
        '    "type",                 // String: "func_enter", "func_exit", "loop", "compare", "swap", "assignment"\n'
        '    "code text",            // String: the original source line\n'
        '    new String[][]{...},    // String[][]: ALL live variables as {{"name","type","value_json"}, ...}\n'
        '    actionJson,             // String: null, or Tracker.actionCompare(...), or Tracker.actionSwap(...)\n'
        '    vizJson                 // String: Tracker.vizArray(...)\n'
        ');\n\n'
        '### Variable entries (String[][]):\n'
        'new String[][]{\n'
        '    {"arr", "int[]", Tracker.arrJson(arr)},\n'
        '    {"n", "int", Tracker.toJson(n)},\n'
        '    {"i", "int", Tracker.toJson(i)},\n'
        '    {"j", "int", Tracker.toJson(j)}\n'
        '}\n\n'
        '### Action builders:\n'
        'Tracker.actionCompare(idx1, idx2, val1, val2, boolResult)\n'
        '  // Returns: {"comparing":[idx1,idx2],"values":[val1,val2],"result":bool}\n\n'
        'Tracker.actionSwap(idx1, idx2, beforeVal1, beforeVal2)\n'
        '  // Returns: {"swapped":[idx1,idx2],"before":[b1,b2],"after":[b2,b1]}\n\n'
        '### Visualization builder:\n'
        'Tracker.vizArray(arr, highlights, comparing, swapAnimation, sorted, complete, message)\n'
        '  // arr: int[] — the array\n'
        '  // highlights: int[] — indices to highlight, e.g. new int[]{j, j+1}\n'
        '  // comparing: boolean — true when showing a comparison\n'
        '  // swapAnimation: int[] — {i, j} to animate swap, new int[]{} for none\n'
        '  // sorted: int[] — indices in final position, use Tracker.sortedTail(n, passes)\n'
        '  // complete: boolean — true on very last frame\n'
        '  // message: String — e.g. "Sorted!"\n'
        '  // Convenience: Tracker.vizArray(arr) — just the array, all defaults\n'
        '  // Convenience: Tracker.vizArray(arr, highlights) — with highlights only\n\n'
        '### Helpers:\n'
        'Tracker.toJson(int v)      // "5"\n'
        'Tracker.toJson(boolean v)  // "true"\n'
        'Tracker.toJson(String v)   // "\\"hello\\""\n'
        'Tracker.arrJson(int[] arr) // "[1,2,3]"\n'
        'Tracker.sortedTail(n, passesDone)  // int[] of {n-passes, ..., n-1}\n\n'
        '## MANDATORY RULES — follow ALL of these exactly:\n\n'
        '1. DO NOT import Tracker — it is compiled alongside your code automatically.\n'
        '2. The public class name MUST NOT be "Tracker". Keep the original class name or use "Solution".\n'
        '3. Tracker.pushCall/popCall: Called ONCE wrapping the function body. NEVER inside loops.\n'
        '4. EMIT EVERYWHERE — you MUST emit at EVERY one of these points:\n'
        '   - "func_enter": right after pushCall, showing ALL parameters and initial state\n'
        '   - "loop": at the START of every loop iteration, showing loop counter variables\n'
        '   - "compare": at EVERY if/comparison, even when condition is false and no swap\n'
        '   - "swap": AFTER every swap/mutation, showing the result\n'
        '   - "func_exit": right before popCall, with complete=true, message="Sorted!"\n'
        '5. VARIABLES: Every emit MUST include ALL live variables in scope.\n'
        '   Use Tracker.arrJson(arr) for arrays, Tracker.toJson(x) for scalars.\n'
        '6. COMPARISONS: For every comparison:\n'
        '   - Evaluate condition first: boolean cmp = arr[j] > arr[j+1];\n'
        '   - Emit with "compare", action=Tracker.actionCompare(j,j+1,arr[j],arr[j+1],cmp)\n'
        '   - Then use: if (cmp) { ... }\n'
        '7. SWAPS: For every swap:\n'
        '   - Capture before values BEFORE: int b0=arr[j], b1=arr[j+1];\n'
        '   - Do the swap\n'
        '   - Emit AFTER with "swap", action=Tracker.actionSwap(j,j+1,b0,b1), swapAnimation=new int[]{j,j+1}\n'
        '8. SORTED INDICES: Use Tracker.sortedTail(n, passes) for finalized positions.\n'
        '9. FINAL FRAME: Last emit must have complete=true, message="Sorted!" or appropriate.\n'
        '10. REMOVE all System.out.println/print from original code.\n'
        '11. PRESERVE the original algorithm logic exactly.\n'
        '12. The code MUST compile standalone with javac.\n\n'
        '## COMPLETE EXAMPLE\n\n'
        'Input:\n```java\n'
        'public class BubbleSort {\n'
        '    public static void bubbleSort(int[] arr) {\n'
        '        int n = arr.length;\n'
        '        for (int i = 0; i < n - 1; i++) {\n'
        '            for (int j = 0; j < n - i - 1; j++) {\n'
        '                if (arr[j] > arr[j + 1]) {\n'
        '                    int temp = arr[j];\n'
        '                    arr[j] = arr[j + 1];\n'
        '                    arr[j + 1] = temp;\n'
        '                }\n'
        '            }\n'
        '        }\n'
        '    }\n\n'
        '    public static void main(String[] args) {\n'
        '        int[] arr = {5, 2, 8, 1, 9};\n'
        '        bubbleSort(arr);\n'
        '    }\n'
        '}\n'
        '```\n\n'
        'Output:\n```java\n'
        'public class BubbleSort {\n'
        '    public static void bubbleSort(int[] arr) {\n'
        '        int n = arr.length;\n'
        '        Tracker.pushCall("bubbleSort");\n'
        '        Tracker.emit(2, "func_enter", "public static void bubbleSort(int[] arr)",\n'
        '            new String[][]{{"arr", "int[]", Tracker.arrJson(arr)}, {"n", "int", Tracker.toJson(n)}},\n'
        '            null, Tracker.vizArray(arr));\n'
        '        for (int i = 0; i < n - 1; i++) {\n'
        '            for (int j = 0; j < n - i - 1; j++) {\n'
        '                Tracker.emit(5, "loop", "for j",\n'
        '                    new String[][]{{"arr", "int[]", Tracker.arrJson(arr)}, {"n", "int", Tracker.toJson(n)},\n'
        '                        {"i", "int", Tracker.toJson(i)}, {"j", "int", Tracker.toJson(j)}},\n'
        '                    null, Tracker.vizArray(arr, new int[]{j, j+1}, false, new int[]{}, Tracker.sortedTail(n, i), false, ""));\n'
        '                boolean cmp = arr[j] > arr[j + 1];\n'
        '                Tracker.emit(6, "compare", "if (arr[j] > arr[j + 1])",\n'
        '                    new String[][]{{"arr", "int[]", Tracker.arrJson(arr)}, {"n", "int", Tracker.toJson(n)},\n'
        '                        {"i", "int", Tracker.toJson(i)}, {"j", "int", Tracker.toJson(j)}},\n'
        '                    Tracker.actionCompare(j, j+1, arr[j], arr[j+1], cmp),\n'
        '                    Tracker.vizArray(arr, new int[]{j, j+1}, true, new int[]{}, Tracker.sortedTail(n, i), false, ""));\n'
        '                if (cmp) {\n'
        '                    int b0 = arr[j], b1 = arr[j + 1];\n'
        '                    int temp = arr[j];\n'
        '                    arr[j] = arr[j + 1];\n'
        '                    arr[j + 1] = temp;\n'
        '                    Tracker.emit(7, "swap", "swap arr[j] and arr[j+1]",\n'
        '                        new String[][]{{"arr", "int[]", Tracker.arrJson(arr)}, {"n", "int", Tracker.toJson(n)},\n'
        '                            {"i", "int", Tracker.toJson(i)}, {"j", "int", Tracker.toJson(j)}},\n'
        '                        Tracker.actionSwap(j, j+1, b0, b1),\n'
        '                        Tracker.vizArray(arr, new int[]{j, j+1}, false, new int[]{j, j+1}, Tracker.sortedTail(n, i), false, ""));\n'
        '                }\n'
        '            }\n'
        '        }\n'
        '        Tracker.emit(2, "func_exit", "// bubbleSort complete",\n'
        '            new String[][]{{"arr", "int[]", Tracker.arrJson(arr)}, {"n", "int", Tracker.toJson(n)}},\n'
        '            null, Tracker.vizArray(arr, new int[]{}, false, new int[]{}, Tracker.sortedTail(n, n-1), true, "Sorted!"));\n'
        '        Tracker.popCall();\n'
        '    }\n\n'
        '    public static void main(String[] args) {\n'
        '        int[] arr = {5, 2, 8, 1, 9};\n'
        '        bubbleSort(arr);\n'
        '    }\n'
        '}\n'
        '```\n\n'
        '## NOW INSTRUMENT THIS CODE\n\n'
        '```java\n' + source_code + '\n```\n\n'
        'Return ONLY the instrumented Java code inside a ```java``` block. No explanations before or after.'
    )


# ═══════════════════════════════════════════════════════════
# POST-PROCESSING — fix common LLM mistakes automatically
# ═══════════════════════════════════════════════════════════

def _postprocess_python(code: str, tracking_dir: str) -> str:
    """Fix common LLM mistakes in Python instrumented code."""
    lines = code.split("\n")
    result = []

    # Ensure correct import line is present
    correct_import = f'import sys; sys.path.insert(0, "{tracking_dir}"); from tracker import *'
    has_correct_import = False
    for line in lines:
        if "from tracker import" in line and tracking_dir in line:
            has_correct_import = True
            break

    if not has_correct_import:
        # Remove any existing wrong import lines
        filtered = []
        for line in lines:
            if re.match(r'^\s*import\s+sys\s*;.*from\s+tracker\s+import', line):
                continue  # skip wrong import
            if re.match(r'^\s*from\s+tracker\s+import', line):
                continue  # skip bare import
            if re.match(r'^\s*sys\.path\.insert', line):
                continue  # skip stale sys.path
            filtered.append(line)
        result = [correct_import] + filtered
    else:
        result = lines

    # Remove any lingering print() calls (but not from tracker)
    final = []
    for line in result:
        stripped = line.strip()
        # Remove standalone print() but not bs_emit or tracker prints
        if re.match(r'^print\s*\(', stripped) and 'bs_emit' not in stripped:
            continue
        final.append(line)

    return "\n".join(final)


def _postprocess_cpp(code: str, tracker_include_path: str) -> str:
    """Fix common LLM mistakes in C++ instrumented code."""
    lines = code.split("\n")
    result = []

    correct_include = f'#include "{tracker_include_path}"'
    has_tracker = False
    has_algorithm = False

    for line in lines:
        stripped = line.strip()

        # Fix wrong tracker include paths
        if "tracker.h" in stripped and "#include" in stripped:
            if stripped != correct_include:
                result.append(correct_include)
                has_tracker = True
                continue
            else:
                has_tracker = True

        # Remove #include <iostream> — tracker.h already has it
        if stripped == '#include <iostream>':
            continue

        # Track if <algorithm> is included
        if stripped == '#include <algorithm>':
            has_algorithm = True

        # Remove cout/printf statements
        if 'std::cout' in stripped or 'printf(' in stripped:
            if '__bs_' not in stripped and 'BS_FRAME' not in stripped:
                continue

        result.append(line)

    # Ensure tracker include is present at the top
    if not has_tracker:
        result.insert(0, correct_include)

    # Ensure <algorithm> is after tracker (needed for std::swap)
    if not has_algorithm:
        # Find tracker include position and add after it
        for i, line in enumerate(result):
            if 'tracker.h' in line:
                result.insert(i + 1, '#include <algorithm>')
                break

    return "\n".join(result)


def _postprocess_java(code: str) -> str:
    """Fix common LLM mistakes in Java instrumented code."""
    lines = code.split("\n")
    result = []

    for line in lines:
        stripped = line.strip()

        # Remove any import Tracker statements (Tracker is compiled alongside)
        if re.match(r'^\s*import\s+.*Tracker\s*;', stripped):
            continue

        # Remove System.out.println/print (but not Tracker calls)
        if ('System.out.print' in stripped and
                'Tracker' not in stripped and
                'FRAME' not in stripped):
            continue

        result.append(line)

    # Check class name isn't Tracker
    code_out = "\n".join(result)
    if re.search(r'public\s+class\s+Tracker\b', code_out):
        code_out = re.sub(r'public\s+class\s+Tracker\b', 'public class Solution', code_out)

    return code_out


# ═══════════════════════════════════════════════════════════
# INSTRUMENTOR CLASS
# ═══════════════════════════════════════════════════════════

class LLMInstrumentor:
    """Instruments code using an LLM with concrete examples and post-processing."""

    def __init__(self, llm: OllamaClient | None = None):
        self.llm = llm or OllamaClient()
        self.tracking_dir = TRACKING_DIR
        # Absolute path for C++ includes: tracking/tracker.h
        self.tracker_include_path = str(TRACKING_DIR / "tracker.h")

    def instrument(
        self,
        source_code: str,
        language: str,
        algorithm_info: dict | None = None,
        max_retries: int = 2,
    ) -> str:
        if language not in ("cpp", "python", "java"):
            raise InstrumentationError(f"Unsupported language: {language}")

        clean_code = _strip_comments(source_code, language)
        prompt = self._build_prompt(clean_code, language)

        for attempt in range(max_retries + 1):
            raw_code = self._call_llm(prompt, language)

            if raw_code:
                # Post-process to fix common LLM mistakes
                instrumented = self._postprocess(raw_code, language)

                issues = self._validate(instrumented, language)
                if not issues:
                    return instrumented

                if attempt < max_retries:
                    prompt = self._build_fix_prompt(
                        clean_code, instrumented, issues, language
                    )
                    print(f"   ⚠️  Attempt {attempt + 1}: {issues[:300]}")
                    print(f"   🔄 Retrying...")
                else:
                    print(f"   ⚠️  Issues remain after {max_retries + 1} attempts: {issues[:300]}")
                    # Return anyway — might still work
                    return instrumented

        raise InstrumentationError("LLM failed to produce instrumented code")

    def _build_prompt(self, source_code: str, language: str) -> str:
        if language == "python":
            return PYTHON_TEMPLATE.format(
                source_code=source_code,
                tracking_dir=str(self.tracking_dir),
            )
        elif language == "cpp":
            return _build_cpp_prompt(source_code, self.tracker_include_path)
        elif language == "java":
            return _build_java_prompt(source_code)

    def _build_fix_prompt(
        self, original: str, broken: str, issues: str, language: str
    ) -> str:
        label = {"cpp": "C++", "python": "Python", "java": "Java"}[language]
        lang_tag = language if language != "cpp" else "cpp"

        # Build a targeted fix prompt that re-states the API
        api_reminder = ""
        if language == "python":
            api_reminder = (
                "REMINDER — Python tracker API:\n"
                "  bs_push_call('fn'), bs_pop_call()\n"
                "  bs_emit(line, type, code, variables={...}, action=..., visualization=...)\n"
                "  bs_action_compare(i,j,v1,v2,result), bs_action_swap(i,j,b1,b2)\n"
                "  bs_viz_array(arr, highlights=[], comparing=False, swap_animation=[], sorted_indices=[], complete=False, message='')\n"
                f"  First line: import sys; sys.path.insert(0, \"{self.tracking_dir}\"); from tracker import *\n"
                "  ALWAYS use list(arr) for mutable values in variables dict.\n\n"
            )
        elif language == "cpp":
            api_reminder = (
                "REMINDER — C++ tracker API:\n"
                f"  #include \"{self.tracker_include_path}\"\n"
                "  __bs_push_call(\"fn\"), __bs_pop_call()\n"
                "  __bs_emit(line, type, code, {vars}, action, viz)\n"
                "  __bs_var{\"name\",\"type\",value_json}\n"
                "  __bs_action_compare(i,j,v1,v2,cmp), __bs_action_swap(i,j,b1,b2)\n"
                "  __bs_viz_array(arr,n,highlights,comparing,swap_anim,sorted,complete,msg)\n"
                "  __bs_to_json(val), __bs_arr_json(arr,n), __bs_sorted_tail(n,passes)\n"
                "  Do NOT include <iostream>, tracker.h already includes it.\n\n"
            )
        elif language == "java":
            api_reminder = (
                "REMINDER — Java tracker API:\n"
                "  Tracker.pushCall(\"fn\"), Tracker.popCall()\n"
                "  Tracker.emit(line, type, code, new String[][]{{...}}, action, viz)\n"
                "  Tracker.actionCompare(i,j,v1,v2,cmp), Tracker.actionSwap(i,j,b1,b2)\n"
                "  Tracker.vizArray(arr, highlights, comparing, swapAnim, sorted, complete, msg)\n"
                "  Tracker.toJson(val), Tracker.arrJson(arr), Tracker.sortedTail(n,passes)\n"
                "  Class name must NOT be 'Tracker'. Do NOT import Tracker.\n\n"
            )

        return (
            f"Fix this instrumented {label} code. The following issues were found:\n"
            f"  {issues}\n\n"
            f"{api_reminder}"
            f"Original source code:\n```{lang_tag}\n{original}\n```\n\n"
            f"Broken instrumented code:\n```{lang_tag}\n{broken}\n```\n\n"
            f"Fix ALL the issues and return ONLY the corrected code in a ```{lang_tag}``` block."
        )

    def _postprocess(self, code: str, language: str) -> str:
        """Post-process LLM output to fix common mistakes."""
        if language == "python":
            return _postprocess_python(code, str(self.tracking_dir))
        elif language == "cpp":
            return _postprocess_cpp(code, self.tracker_include_path)
        elif language == "java":
            return _postprocess_java(code)
        return code

    def _call_llm(self, prompt: str, language: str) -> str | None:
        system = (
            "You are a code instrumentation expert. Return ONLY instrumented "
            "code in a single code block. No explanations, no commentary, "
            "no text before or after the code block."
        )
        raw = self.llm.generate(prompt, system=system, temperature=0.1)
        if not raw:
            return None
        return self._extract_code(raw, language)

    def _extract_code(self, response: str, language: str) -> str | None:
        """Extract code from LLM response, handling various markdown formats."""
        markers = {
            "cpp": ["```cpp", "```c++", "```C++"],
            "python": ["```python", "```py"],
            "java": ["```java"],
        }
        # Try language-specific markers first
        for marker in markers.get(language, []):
            if marker in response:
                code = response.split(marker, 1)[1].split("```")[0]
                return code.strip()

        # Try generic code block
        if "```" in response:
            parts = response.split("```")
            if len(parts) >= 3:
                code = parts[1]
                lines = code.split("\n")
                if lines and lines[0].strip().lower() in ["cpp", "c++", "python", "py", "java", ""]:
                    code = "\n".join(lines[1:])
                return code.strip()

        # Last resort — look for known patterns in raw response
        if language == "cpp" and ("#include" in response or "int main" in response):
            return response.strip()
        if language == "python" and ("def " in response or "from tracker" in response):
            return response.strip()
        if language == "java" and ("class " in response or "public static" in response):
            return response.strip()
        return None

    def _validate(self, code: str, language: str) -> str:
        """
        Validate instrumented code for correctness.
        Returns empty string if OK, or description of issues.
        """
        issues = []

        if language == "cpp":
            if "tracker.h" not in code:
                issues.append("Missing #include tracker.h")
            if "__bs_emit" not in code:
                issues.append("No __bs_emit calls found")
            else:
                emit_count = code.count("__bs_emit")
                if emit_count < 3:
                    issues.append(f"Only {emit_count} __bs_emit calls — need at least func_enter + loop/compare + func_exit")
            if "__bs_push_call" not in code:
                issues.append("Missing __bs_push_call")
            if "__bs_pop_call" not in code:
                issues.append("Missing __bs_pop_call")
            if '"func_enter"' not in code:
                issues.append("No func_enter emit")
            if '"func_exit"' not in code and '"return"' not in code:
                issues.append("No func_exit or return emit")
            if '"compare"' not in code:
                issues.append("No compare emit — every comparison must be tracked")
            # Check for stray cout/printf
            for line in code.split('\n'):
                s = line.strip()
                if ('std::cout' in s or 'printf(' in s) and not s.startswith('//') and '__bs_' not in s:
                    issues.append("Still has std::cout/printf — remove all print statements")
                    break
            # Check push/pop aren't duplicated excessively (sign of being in loops)
            push_count = code.count("__bs_push_call")
            pop_count = code.count("__bs_pop_call")
            if push_count > 3:
                issues.append(f"__bs_push_call appears {push_count} times — should be ONCE per function, NOT in loops")
            # Check variables are tracked
            if '__bs_var' not in code and '__bs_emit' in code:
                issues.append("No __bs_var in emit calls — must track all variables with __bs_var{{name,type,value}}")

        elif language == "python":
            if "from tracker import" not in code:
                issues.append("Missing 'from tracker import *'")
            if "bs_emit" not in code:
                issues.append("No bs_emit calls found")
            else:
                emit_count = code.count("bs_emit(")
                if emit_count < 3:
                    issues.append(f"Only {emit_count} bs_emit calls — need at least func_enter + loop/compare + func_exit")
            if "bs_push_call" not in code:
                issues.append("Missing bs_push_call")
            if "bs_pop_call" not in code:
                issues.append("Missing bs_pop_call")
            if '"func_enter"' not in code and "'func_enter'" not in code:
                issues.append("No func_enter emit")
            if ('"func_exit"' not in code and "'func_exit'" not in code and
                    '"return"' not in code and "'return'" not in code):
                issues.append("No func_exit or return emit")
            if '"compare"' not in code and "'compare'" not in code:
                issues.append("No compare emit — every comparison must be tracked")

        elif language == "java":
            if "Tracker.emit" not in code:
                issues.append("No Tracker.emit calls found")
            else:
                emit_count = code.count("Tracker.emit")
                if emit_count < 3:
                    issues.append(f"Only {emit_count} Tracker.emit calls — need at least func_enter + loop/compare + func_exit")
            if "Tracker.pushCall" not in code:
                issues.append("Missing Tracker.pushCall")
            if "Tracker.popCall" not in code:
                issues.append("Missing Tracker.popCall")
            if '"func_enter"' not in code:
                issues.append("No func_enter emit")
            if '"func_exit"' not in code:
                issues.append("No func_exit emit")
            if '"compare"' not in code:
                issues.append("No compare emit — every comparison must be tracked")
            # Check class isn't named Tracker
            if re.search(r'public\s+class\s+Tracker\b', code):
                issues.append("Class name must NOT be 'Tracker' — conflicts with tracking library")
            # Check for System.out
            for line in code.split('\n'):
                s = line.strip()
                if 'System.out.print' in s and not s.startswith('//') and 'Tracker' not in s:
                    issues.append("Still has System.out.print — remove all print statements")
                    break

        return "; ".join(issues) if issues else ""


class InstrumentationError(Exception):
    pass


def instrument_code(
    source_code: str,
    language: str,
    algorithm_info: dict | None = None,
    llm: OllamaClient | None = None,
) -> str:
    """
    Convenience function: instrument source code for any supported language.

    Args:
        source_code: The original source code to instrument
        language: "cpp", "python", or "java"
        algorithm_info: Optional algorithm analysis (not used currently, reserved for future)
        llm: Optional OllamaClient instance (created if not provided)

    Returns:
        Instrumented source code ready for compilation/execution

    Raises:
        InstrumentationError: if instrumentation fails after retries
    """
    return LLMInstrumentor(llm).instrument(source_code, language, algorithm_info)
