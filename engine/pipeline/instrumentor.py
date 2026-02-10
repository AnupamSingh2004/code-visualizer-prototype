"""
BooleanStack — AST-Based C++ Instrumentor (v2)

Takes raw C++ source code and uses tree-sitter AST analysis to inject
__bs_emit() calls at every significant statement so we can capture
execution state frame-by-frame.

Pipeline:
  1.  Parse code with tree-sitter → AST           (ast_parser.parse)
  2.  Walk AST → list[TrackingPoint]               (ast_parser.find_tracking_points)
  3.  Detect data structures → list[Structure]     (ast_parser.detect_structures)
  4.  For each TrackingPoint, generate a C++ __bs_emit() call
  5.  Insert those calls into the source at the right line positions
  6.  Add #include "tracker.h" and call-stack push/pop in functions

This matches the Excalidraw diagram Step 3 → Step 4 exactly.
"""
from __future__ import annotations
import re
from typing import Optional

from engine.config import TRACKING_DIR
from engine.pipeline.ast_parser import (
    parse,
    find_functions,
    find_tracking_points,
    detect_structures,
    TrackingPoint,
    DetectedStructure,
    FunctionInfo,
)


def instrument_cpp(
    source_code: str,
    algorithm_info: Optional[dict] = None,
    invariant_expressions: Optional[dict] = None,
) -> str:
    """
    Instrument a C++ source file with tracking calls using tree-sitter AST.

    Returns the fully instrumented C++ source code ready to compile.
    """
    # ── Step 1: Parse & Analyse ──────────────────────────
    tree = parse(source_code)
    functions = find_functions(tree)
    tracking_points = find_tracking_points(tree, source_code)
    structures = detect_structures(tree, source_code)

    # Find the primary array structure (for visualization)
    primary_struct = _pick_primary_structure(structures)
    invariants = invariant_expressions or {}
    algo_invs = (algorithm_info or {}).get("invariants", [])

    # ── Step 2: Build insertion map ──────────────────────
    # Map: line_number → list[ (position, code_to_insert) ]
    # position is "before" or "after" the original line
    insertions: dict[int, list[tuple[str, str]]] = {}

    for tp in tracking_points:
        cpp_code = _generate_tracking_call(tp, primary_struct, algo_invs, invariants)
        if cpp_code:
            key = tp.insert_line
            if key not in insertions:
                insertions[key] = []
            insertions[key].append((tp.insert_position, cpp_code))

    # Also generate call-stack push/pop for non-main functions
    func_cs_inserts = _generate_callstack_inserts(functions)
    for line_num, items in func_cs_inserts.items():
        if line_num not in insertions:
            insertions[line_num] = []
        insertions[line_num].extend(items)

    # ── Step 3: Apply insertions to source lines ─────────
    lines = source_code.split("\n")
    result_lines: list[str] = []

    # Add tracker.h include after the last #include / using
    tracker_path = str(TRACKING_DIR / "tracker.h")
    header_line = f'#include "{tracker_path}"'
    header_inserted = False

    last_include_idx = -1
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("#include") or stripped.startswith("using "):
            last_include_idx = i

    for i, line in enumerate(lines):
        line_num = i + 1  # 1-based

        # Insert tracker.h after last include
        if i == last_include_idx and not header_inserted:
            result_lines.append(line)
            result_lines.append(header_line)
            header_inserted = True
            # Process any insertions for this line (after the include)
            if line_num in insertions:
                for pos, code in insertions[line_num]:
                    if pos == "after":
                        result_lines.append(code)
                # Handle "before" insertions — these should have been before
                # this line but we already appended it, so they're handled
                # below in the normal flow for other lines
            continue

        if not header_inserted and i == 0 and last_include_idx == -1:
            result_lines.append(header_line)
            header_inserted = True

        # Check if there are insertions for this line
        if line_num in insertions:
            befores = [(p, c) for p, c in insertions[line_num] if p == "before"]
            afters = [(p, c) for p, c in insertions[line_num] if p == "after"]

            # Insert "before" items first
            for _, code in befores:
                result_lines.append(code)
            # The original line
            result_lines.append(line)
            # Insert "after" items
            for _, code in afters:
                result_lines.append(code)
        else:
            result_lines.append(line)

    return "\n".join(result_lines)


# ═══════════════════════════════════════════════════════════
# TRACKING CALL GENERATORS
# ═══════════════════════════════════════════════════════════

def _generate_tracking_call(
    tp: TrackingPoint,
    primary: Optional[DetectedStructure],
    algo_invariants: list[dict],
    invariant_exprs: dict[str, str],
) -> str:
    """Generate the C++ __bs_emit() call for one TrackingPoint."""
    d = tp.details
    indent = "        "  # default indentation inside nested blocks

    if tp.type == "func_enter":
        return _gen_func_enter(tp, primary, indent)
    elif tp.type == "func_exit":
        return _gen_func_exit(tp, primary, algo_invariants, invariant_exprs, indent)
    elif tp.type == "loop_enter":
        return _gen_loop_enter(tp, primary, indent)
    elif tp.type == "compare":
        return _gen_compare(tp, primary, indent)
    elif tp.type == "swap":
        return _gen_swap(tp, primary, algo_invariants, invariant_exprs, indent)
    elif tp.type == "assignment":
        return _gen_assignment(tp, primary, indent)
    elif tp.type == "return":
        return _gen_return(tp, primary, algo_invariants, invariant_exprs, indent)
    elif tp.type == "declaration":
        return _gen_declaration(tp, primary, indent)
    elif tp.type == "if_enter":
        return _gen_if_enter(tp, primary, indent)
    else:
        return ""


def _gen_func_enter(tp: TrackingPoint, ps: Optional[DetectedStructure], indent: str) -> str:
    func_name = tp.details.get("func_name", "?")
    vars_list = _build_vars(ps)
    viz = _build_viz(ps) if ps else '"{}"'
    code_escaped = _cpp_escape(tp.code_text.strip())
    return (
        f'{indent}__bs_push_call("{func_name}");\n'
        f'{indent}__bs_emit({tp.line}, "func_enter", "{code_escaped}", '
        f'{vars_list}, "{{}}", {viz});'
    )


def _gen_func_exit(
    tp: TrackingPoint, ps: Optional[DetectedStructure],
    algo_invs: list, inv_exprs: dict, indent: str,
) -> str:
    func_name = tp.details.get("func_name", "?")
    vars_list = _build_vars(ps)
    viz = _build_viz(ps, complete=True) if ps else '"{}"'
    inv_code = _build_invariants(algo_invs, inv_exprs, "function_end")
    code_escaped = _cpp_escape(tp.code_text.strip())
    return (
        f'{indent}__bs_emit({tp.line}, "func_exit", "{code_escaped}", '
        f'{vars_list}, "{{}}", {viz}, {inv_code});\n'
        f'{indent}__bs_pop_call();'
    )


def _gen_loop_enter(tp: TrackingPoint, ps: Optional[DetectedStructure], indent: str) -> str:
    loop_var = tp.details.get("loop_var", "")
    vars_list = _build_vars(ps, extra_vars=[loop_var] if loop_var else [])
    viz = _build_viz(ps) if ps else '"{}"'
    code_escaped = _cpp_escape(tp.code_text.strip())
    return (
        f'{indent}__bs_emit({tp.line}, "loop", "{code_escaped}", '
        f'{vars_list}, "{{}}", {viz});'
    )


def _gen_compare(tp: TrackingPoint, ps: Optional[DetectedStructure], indent: str) -> str:
    d = tp.details
    arr = d.get("compare_left_arr", ps.name if ps else "arr")
    idx_l = d.get("compare_left_idx", "0")
    idx_r = d.get("compare_right_idx", "1")
    op = d.get("compare_op", ">")
    sz = ps.size_var if ps else "n"

    code_escaped = _cpp_escape(tp.code_text.strip())

    # Build action JSON at runtime: comparing, values, result
    action = (
        f'__bs_action_compare({idx_l}, {idx_r}, '
        f'{arr}[{idx_l}], {arr}[{idx_r}], '
        f'{arr}[{idx_l}] {op} {arr}[{idx_r}])'
    )

    # Build viz with highlights on the comparing indices
    viz = (
        f'__bs_viz_array({arr}, {sz}, '
        f'{{{idx_l}, {idx_r}}}, true)'  # highlights=[idx_l,idx_r], comparing=true
    )

    vars_list = _build_vars(ps, extra_vars=[idx_l, idx_r])

    return (
        f'{indent}__bs_emit({tp.line}, "compare", "{code_escaped}", '
        f'{vars_list}, {action}, {viz});'
    )


def _gen_swap(
    tp: TrackingPoint, ps: Optional[DetectedStructure],
    algo_invs: list, inv_exprs: dict, indent: str,
) -> str:
    d = tp.details
    phase = d.get("phase", "before")
    arr = d.get("swap_arr", ps.name if ps else "arr")
    idx_a = d.get("swap_idx_a", "0")
    idx_b = d.get("swap_idx_b", "1")
    sz = ps.size_var if ps else "n"

    code_escaped = _cpp_escape(tp.code_text.strip())

    if phase == "before":
        # Before swap — show what we're about to swap
        action = (
            f'__bs_action_swap({idx_a}, {idx_b}, '
            f'{arr}[{idx_a}], {arr}[{idx_b}])'
        )
        viz = (
            f'__bs_viz_array({arr}, {sz}, '
            f'{{{idx_a}, {idx_b}}}, false, '
            f'{{{idx_a}, {idx_b}}})'  # swapAnimation=[idx_a, idx_b]
        )
        return (
            f'{indent}__bs_emit({tp.line}, "swap_before", "{code_escaped}", '
            f'{_build_vars(ps, extra_vars=[idx_a, idx_b])}, {action}, {viz});'
        )
    else:
        # After swap — show result + invariants
        action = (
            f'__bs_action_swap({idx_a}, {idx_b}, '
            f'{arr}[{idx_b}], {arr}[{idx_a}])'  # values are now swapped
        )
        viz = (
            f'__bs_viz_array({arr}, {sz}, '
            f'{{{idx_a}, {idx_b}}}, false, '
            f'{{}}, {{}}, false)'  # no animation after
        )
        inv_code = _build_invariants(algo_invs, inv_exprs, "loop_body")
        return (
            f'{indent}__bs_emit({tp.line}, "swap_after", "{code_escaped}", '
            f'{_build_vars(ps, extra_vars=[idx_a, idx_b])}, {action}, {viz}, {inv_code});'
        )


def _gen_assignment(tp: TrackingPoint, ps: Optional[DetectedStructure], indent: str) -> str:
    vars_list = _build_vars(ps)
    viz = _build_viz(ps) if ps else '"{}"'
    code_escaped = _cpp_escape(tp.code_text.strip())
    return (
        f'{indent}__bs_emit({tp.line}, "assignment", "{code_escaped}", '
        f'{vars_list}, "{{}}", {viz});'
    )


def _gen_return(
    tp: TrackingPoint, ps: Optional[DetectedStructure],
    algo_invs: list, inv_exprs: dict, indent: str,
) -> str:
    vars_list = _build_vars(ps)
    viz = _build_viz(ps, complete=True) if ps else '"{}"'
    inv_code = _build_invariants(algo_invs, inv_exprs, "function_end")
    code_escaped = _cpp_escape(tp.code_text.strip())
    return (
        f'{indent}__bs_emit({tp.line}, "return", "{code_escaped}", '
        f'{vars_list}, "{{}}", {viz}, {inv_code});'
    )


def _gen_declaration(tp: TrackingPoint, ps: Optional[DetectedStructure], indent: str) -> str:
    var_name = tp.details.get("var_name", "")
    vars_list = _build_vars(ps, extra_vars=[var_name] if var_name else [])
    viz = _build_viz(ps) if ps else '"{}"'
    code_escaped = _cpp_escape(tp.code_text.strip())
    return (
        f'{indent}__bs_emit({tp.line}, "declaration", "{code_escaped}", '
        f'{vars_list}, "{{}}", {viz});'
    )


def _gen_if_enter(tp: TrackingPoint, ps: Optional[DetectedStructure], indent: str) -> str:
    vars_list = _build_vars(ps)
    viz = _build_viz(ps) if ps else '"{}"'
    code_escaped = _cpp_escape(tp.code_text.strip())
    return (
        f'{indent}__bs_emit({tp.line}, "if_enter", "{code_escaped}", '
        f'{vars_list}, "{{}}", {viz});'
    )


# ═══════════════════════════════════════════════════════════
# CALLSTACK INSERT HELPERS
# ═══════════════════════════════════════════════════════════

def _generate_callstack_inserts(functions: list[FunctionInfo]) -> dict[int, list[tuple[str, str]]]:
    """Generate __bs_push_call / __bs_pop_call for non-main functions.
    These are handled separately so they don't duplicate with func_enter/exit tracking."""
    # The push/pop is already embedded in _gen_func_enter / _gen_func_exit
    # so we return empty — keeping this function for potential future use
    return {}


# ═══════════════════════════════════════════════════════════
# BUILDER HELPERS
# ═══════════════════════════════════════════════════════════

def _build_vars(
    ps: Optional[DetectedStructure],
    extra_vars: list[str] = None,
) -> str:
    """Build the C++ vector<__bs_var> initializer."""
    entries = []

    if ps and ps.kind == "array":
        entries.append(
            f'__bs_var{{"{ps.name}", "array<{ps.element_type}>", '
            f'__bs_arr_json({ps.name}, {ps.size_var})}}'
        )
        if ps.size_var:
            entries.append(
                f'__bs_var{{"{ps.size_var}", "int", __bs_to_json({ps.size_var})}}'
            )

    seen = {ps.name, ps.size_var} if ps else set()
    for var in (extra_vars or []):
        var_clean = var.strip()
        if var_clean and var_clean not in seen and var_clean.isidentifier():
            entries.append(
                f'__bs_var{{"{var_clean}", "int", __bs_to_json({var_clean})}}'
            )
            seen.add(var_clean)

    return "{" + ", ".join(entries) + "}"


def _build_viz(
    ps: Optional[DetectedStructure],
    highlights: str = "{}",
    comparing: str = "false",
    complete: bool = False,
) -> str:
    """Build the C++ __bs_viz_array() call."""
    if not ps or ps.kind != "array":
        return '"{}"'
    comp = "true" if complete else "false"
    return (
        f'__bs_viz_array({ps.name}, {ps.size_var}, '
        f'{highlights}, {comparing}, '
        f'{{}}, {{}}, {comp})'  # no swap_animation, no sorted, complete flag
    )


def _build_invariants(
    algo_invariants: list[dict],
    invariant_exprs: dict[str, str],
    check_point: str,
) -> str:
    """Build the C++ vector<__bs_inv> initializer."""
    entries = []
    for inv in algo_invariants:
        if inv.get("check_point", "") == check_point or check_point == "loop_body":
            inv_id = inv.get("id", "unknown")
            expr = invariant_exprs.get(inv_id, "true")
            label = inv.get("label", inv_id)
            description = inv.get("expression", "")
            entries.append(
                f'__bs_inv{{"{inv_id}", '
                f'"{_cpp_escape(label)}", '
                f'"{_cpp_escape(description)}", '
                f'({expr}), '
                f'({expr}) ? "Invariant holds" : "VIOLATED"}}'
            )
    if not entries:
        return "{}"
    return "{" + ", ".join(entries) + "}"


def _pick_primary_structure(structures: list[DetectedStructure]) -> Optional[DetectedStructure]:
    """Pick the main data structure to visualize (usually the first array)."""
    for s in structures:
        if s.kind == "array":
            return s
    return structures[0] if structures else None


def _cpp_escape(s: str) -> str:
    """Escape a string for embedding in a C++ string literal."""
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
