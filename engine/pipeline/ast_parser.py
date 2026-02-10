"""
BooleanStack — Tree-sitter AST Parser for C++

Step 2 of the diagram:
  Raw C++ code → tree-sitter → AST

Provides:
  - parse(code) → tree-sitter Tree
  - walk_ast(tree) → list of TrackingPoint (where to inject __track)
  - detect_structures(tree) → what data structures the code uses

This matches the diagram:
  Program
  └── FunctionDeclaration (bubbleSort)
      ├── params: [arr, n]
      └── body:
          └── ForStatement (i loop)
              └── ForStatement (j loop)
                  └── IfStatement
                      └── condition: arr[j] > arr[j+1]
                      └── consequent: ArraySwap
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Optional
import tree_sitter_cpp as tscpp
from tree_sitter import Language, Parser, Node

# ─── Initialize parser once ─────────────────────────────
CPP_LANG = Language(tscpp.language())
_parser = Parser(CPP_LANG)


# ─── Data classes for tracking points ───────────────────

@dataclass
class TrackingPoint:
    """A point in the code where we should inject a __track() call."""
    type: str               # "func_enter" | "func_exit" | "loop_enter" |
                            # "compare" | "swap" | "assignment" | "return" |
                            # "declaration" | "if_enter"
    line: int               # 1-based line number
    column: int             # 0-based column
    insert_line: int        # line number WHERE to insert the tracking call
    insert_position: str    # "before" | "after" — relative to insert_line
    code_text: str          # the actual source text at this point
    node_type: str          # tree-sitter node type
    details: dict = field(default_factory=dict)
    # details can contain:
    #   func_name, params, loop_var, loop_init, loop_cond,
    #   compare_left, compare_right, compare_op,
    #   swap_a, swap_b, var_name, var_value, etc.


@dataclass
class DetectedStructure:
    """A data structure found in the code."""
    name: str               # variable name
    kind: str               # "array" | "vector" | "linked_list" | "tree" | "stack" | "queue"
    element_type: str       # "int", "double", etc.
    size_var: Optional[str] = None     # variable holding size (e.g. "n")
    initial_values: list = field(default_factory=list)


@dataclass
class FunctionInfo:
    """Info about a function found in the code."""
    name: str
    return_type: str
    params: list[dict]      # [{name, type}, ...]
    body_start_line: int
    body_end_line: int
    node: Node = None


# ─── Public API ──────────────────────────────────────────

def parse(code: str):
    """Parse C++ code and return the tree-sitter Tree."""
    return _parser.parse(bytes(code, "utf8"))


def get_ast_text(tree, code: str) -> str:
    """Return a human-readable AST dump (for debugging / LLM context)."""
    lines = []
    _dump_node(tree.root_node, code, lines, depth=0, max_depth=8)
    return "\n".join(lines)


def find_functions(tree) -> list[FunctionInfo]:
    """Find all function definitions in the AST."""
    functions = []
    for node in tree.root_node.children:
        if node.type == "function_definition":
            func_info = _extract_function_info(node)
            if func_info:
                functions.append(func_info)
    return functions


def find_tracking_points(tree, code: str) -> list[TrackingPoint]:
    """
    Walk the AST and identify every point where we need to inject tracking.

    This is Step 3 of the diagram — "Identify Tracking Points":
    Each point becomes a __track() call in the instrumented code.
    """
    points = []
    source_lines = code.split("\n")

    for node in tree.root_node.children:
        if node.type == "function_definition":
            func_info = _extract_function_info(node)
            if func_info and func_info.name != "main":
                _walk_function(node, func_info, points, source_lines, code)

    # Sort by insert position (line, then by order of discovery)
    points.sort(key=lambda p: (p.insert_line, p.line))
    return points


def detect_structures(tree, code: str) -> list[DetectedStructure]:
    """
    Step 4 in alternate diagram — detect what data structures are used.
    Analyze AST patterns to find arrays, vectors, linked lists, etc.
    """
    structures = []
    _find_structures_in_node(tree.root_node, code, structures)
    return structures


# ─── AST Walking (private) ──────────────────────────────

def _walk_function(
    func_node: Node,
    func_info: FunctionInfo,
    points: list[TrackingPoint],
    source_lines: list[str],
    code: str,
):
    """Walk a function body and collect tracking points."""
    body = _find_child(func_node, "compound_statement")
    if not body:
        return

    # 1. Function entry — track right after opening brace
    points.append(TrackingPoint(
        type="func_enter",
        line=func_node.start_point[0] + 1,
        column=func_node.start_point[1],
        insert_line=body.start_point[0] + 1,  # after {
        insert_position="after",
        code_text=_get_line_text(source_lines, func_node.start_point[0]),
        node_type="function_definition",
        details={
            "func_name": func_info.name,
            "params": func_info.params,
            "return_type": func_info.return_type,
        },
    ))

    # 2. Walk body statements
    _walk_compound(body, func_info, points, source_lines, code, loop_depth=0)

    # 3. Function exit — track right before closing brace
    points.append(TrackingPoint(
        type="func_exit",
        line=body.end_point[0] + 1,
        column=body.end_point[1],
        insert_line=body.end_point[0] + 1,  # before }
        insert_position="before",
        code_text=f"{func_info.name} complete",
        node_type="function_definition",
        details={
            "func_name": func_info.name,
        },
    ))


def _walk_compound(
    compound: Node,
    func_info: FunctionInfo,
    points: list[TrackingPoint],
    source_lines: list[str],
    code: str,
    loop_depth: int,
):
    """Walk a compound_statement (block) and collect tracking points."""
    for child in compound.children:
        if child.type in ("{", "}"):
            continue
        _walk_statement(child, func_info, points, source_lines, code, loop_depth)


def _walk_statement(
    node: Node,
    func_info: FunctionInfo,
    points: list[TrackingPoint],
    source_lines: list[str],
    code: str,
    loop_depth: int,
):
    """Process a single statement node."""

    if node.type == "for_statement":
        _handle_for_statement(node, func_info, points, source_lines, code, loop_depth)

    elif node.type == "while_statement":
        _handle_while_statement(node, func_info, points, source_lines, code, loop_depth)

    elif node.type == "if_statement":
        _handle_if_statement(node, func_info, points, source_lines, code, loop_depth)

    elif node.type == "return_statement":
        _handle_return(node, func_info, points, source_lines, code)

    elif node.type == "expression_statement":
        _handle_expression(node, func_info, points, source_lines, code, loop_depth)

    elif node.type == "declaration":
        _handle_declaration(node, func_info, points, source_lines, code)

    elif node.type == "compound_statement":
        _walk_compound(node, func_info, points, source_lines, code, loop_depth)


def _handle_for_statement(
    node: Node, func_info: FunctionInfo,
    points: list[TrackingPoint], source_lines: list[str],
    code: str, loop_depth: int,
):
    """
    ForStatement → track loop entry + each iteration.
    Matches diagram: ForStatement (i loop) / ForStatement (j loop)
    """
    # Extract loop variable and bounds
    init_node = None
    cond_node = None
    update_node = None
    body_node = None

    # for ( init ; cond ; update ) body
    children = [c for c in node.children if c.type not in ("for", "(", ")", ";")]
    for child in node.children:
        if child.type == "declaration":
            init_node = child
        elif child.type == "binary_expression" and cond_node is None:
            cond_node = child
        elif child.type == "update_expression":
            update_node = child
        elif child.type == "compound_statement":
            body_node = child

    loop_var = _extract_loop_var(init_node)
    loop_header = _get_line_text(source_lines, node.start_point[0]).strip()

    # Track at the top of the loop body (each iteration)
    if body_node:
        points.append(TrackingPoint(
            type="loop_enter",
            line=node.start_point[0] + 1,
            column=node.start_point[1],
            insert_line=body_node.start_point[0] + 1,  # after {
            insert_position="after",
            code_text=loop_header,
            node_type="for_statement",
            details={
                "loop_var": loop_var,
                "loop_depth": loop_depth,
                "condition": _node_text(cond_node) if cond_node else "",
            },
        ))

        # Walk the body for nested statements
        _walk_compound(body_node, func_info, points, source_lines, code, loop_depth + 1)


def _handle_while_statement(
    node: Node, func_info: FunctionInfo,
    points: list[TrackingPoint], source_lines: list[str],
    code: str, loop_depth: int,
):
    """Handle while loops."""
    body_node = _find_child(node, "compound_statement")
    cond_node = _find_child(node, "parenthesized_expression") or _find_child(node, "binary_expression")

    if body_node:
        points.append(TrackingPoint(
            type="loop_enter",
            line=node.start_point[0] + 1,
            column=node.start_point[1],
            insert_line=body_node.start_point[0] + 1,
            insert_position="after",
            code_text=_get_line_text(source_lines, node.start_point[0]).strip(),
            node_type="while_statement",
            details={
                "loop_depth": loop_depth,
                "condition": _node_text(cond_node) if cond_node else "",
            },
        ))
        _walk_compound(body_node, func_info, points, source_lines, code, loop_depth + 1)


def _handle_if_statement(
    node: Node, func_info: FunctionInfo,
    points: list[TrackingPoint], source_lines: list[str],
    code: str, loop_depth: int,
):
    """
    IfStatement → check if condition is an array comparison.
    Matches diagram: IfStatement → condition: arr[j] > arr[j+1]
    """
    cond_node = _find_child(node, "parenthesized_expression") or _find_child(node, "condition_clause")
    consequence = _find_child(node, "compound_statement")

    # Detect array comparison: arr[j] > arr[j+1]
    compare_info = _detect_array_comparison(cond_node, code) if cond_node else None

    if compare_info:
        # This is a significant comparison — high significance
        points.append(TrackingPoint(
            type="compare",
            line=node.start_point[0] + 1,
            column=node.start_point[1],
            insert_line=node.start_point[0] + 1,
            insert_position="before",
            code_text=_get_line_text(source_lines, node.start_point[0]).strip(),
            node_type="if_statement",
            details=compare_info,
        ))
    else:
        points.append(TrackingPoint(
            type="if_enter",
            line=node.start_point[0] + 1,
            column=node.start_point[1],
            insert_line=node.start_point[0] + 1,
            insert_position="before",
            code_text=_get_line_text(source_lines, node.start_point[0]).strip(),
            node_type="if_statement",
            details={
                "condition": _node_text(cond_node) if cond_node else "",
            },
        ))

    # Walk the consequent body
    if consequence:
        _walk_compound(consequence, func_info, points, source_lines, code, loop_depth)

    # Walk else branch if present
    alt = _find_child(node, "else_clause")
    if alt:
        alt_body = _find_child(alt, "compound_statement") or _find_child(alt, "if_statement")
        if alt_body:
            if alt_body.type == "compound_statement":
                _walk_compound(alt_body, func_info, points, source_lines, code, loop_depth)
            else:
                _walk_statement(alt_body, func_info, points, source_lines, code, loop_depth)


def _handle_expression(
    node: Node, func_info: FunctionInfo,
    points: list[TrackingPoint], source_lines: list[str],
    code: str, loop_depth: int,
):
    """Handle expression_statement — detect swaps, assignments, function calls."""
    expr_text = _node_text(node).strip().rstrip(";")
    line_text = _get_line_text(source_lines, node.start_point[0]).strip()

    # Detect std::swap(arr[j], arr[j+1])
    call_node = _find_child_recursive(node, "call_expression")
    if call_node:
        swap_info = _detect_swap_call(call_node, code)
        if swap_info:
            # Track BEFORE swap
            points.append(TrackingPoint(
                type="swap",
                line=node.start_point[0] + 1,
                column=node.start_point[1],
                insert_line=node.start_point[0] + 1,
                insert_position="before",
                code_text=line_text,
                node_type="call_expression",
                details={**swap_info, "phase": "before"},
            ))
            # Track AFTER swap
            points.append(TrackingPoint(
                type="swap",
                line=node.start_point[0] + 1,
                column=node.start_point[1],
                insert_line=node.start_point[0] + 1,
                insert_position="after",
                code_text=line_text,
                node_type="call_expression",
                details={**swap_info, "phase": "after"},
            ))
            return

    # Detect array assignment: arr[i] = expr
    assign_node = _find_child_recursive(node, "assignment_expression")
    if assign_node:
        points.append(TrackingPoint(
            type="assignment",
            line=node.start_point[0] + 1,
            column=node.start_point[1],
            insert_line=node.start_point[0] + 1,
            insert_position="after",
            code_text=line_text,
            node_type="assignment_expression",
            details={"expression": expr_text},
        ))


def _handle_return(
    node: Node, func_info: FunctionInfo,
    points: list[TrackingPoint], source_lines: list[str],
    code: str,
):
    """Handle return statement."""
    points.append(TrackingPoint(
        type="return",
        line=node.start_point[0] + 1,
        column=node.start_point[1],
        insert_line=node.start_point[0] + 1,
        insert_position="before",
        code_text=_get_line_text(source_lines, node.start_point[0]).strip(),
        node_type="return_statement",
        details={"func_name": func_info.name},
    ))


def _handle_declaration(
    node: Node, func_info: FunctionInfo,
    points: list[TrackingPoint], source_lines: list[str],
    code: str,
):
    """Handle variable declaration."""
    var_name = None
    init_decl = _find_child(node, "init_declarator")
    if init_decl:
        ident = _find_child(init_decl, "identifier")
        if ident:
            var_name = _node_text(ident)

    if var_name:
        points.append(TrackingPoint(
            type="declaration",
            line=node.start_point[0] + 1,
            column=node.start_point[1],
            insert_line=node.start_point[0] + 1,
            insert_position="after",
            code_text=_get_line_text(source_lines, node.start_point[0]).strip(),
            node_type="declaration",
            details={"var_name": var_name},
        ))


# ─── Detection helpers ──────────────────────────────────

def _detect_array_comparison(cond_node: Node, code: str) -> dict | None:
    """
    Detect if a condition is comparing array elements:
      arr[j] > arr[j+1]
    Returns details dict or None.
    """
    # Look for binary_expression with > < >= <= == !=
    bin_expr = _find_child_recursive(cond_node, "binary_expression")
    if not bin_expr:
        return None

    # Check if both sides are subscript expressions: arr[x]
    children = [c for c in bin_expr.children if c.type not in ("<", ">", "<=", ">=", "==", "!=")]
    subs = [c for c in bin_expr.children if c.type == "subscript_expression"]

    if len(subs) >= 2:
        left = subs[0]
        right = subs[1]
        op_node = [c for c in bin_expr.children if c.type in ("<", ">", "<=", ">=", "==", "!=")]
        op = _node_text(op_node[0]) if op_node else "?"

        left_arr = _node_text(_find_child(left, "identifier"))
        left_idx = _extract_subscript_index(left)
        right_arr = _node_text(_find_child(right, "identifier"))
        right_idx = _extract_subscript_index(right)

        return {
            "compare_left_arr": left_arr,
            "compare_left_idx": left_idx,
            "compare_right_arr": right_arr,
            "compare_right_idx": right_idx,
            "compare_op": op,
        }

    return None


def _detect_swap_call(call_node: Node, code: str) -> dict | None:
    """
    Detect std::swap(arr[j], arr[j+1]) or swap(arr[j], arr[j+1]).
    """
    func_name_node = call_node.children[0] if call_node.child_count > 0 else None
    if not func_name_node:
        return None

    func_text = _node_text(func_name_node)
    if "swap" not in func_text.lower():
        return None

    # Get the argument list
    arg_list = _find_child(call_node, "argument_list")
    if not arg_list:
        return None

    # Find subscript expressions in arguments
    subs = [c for c in arg_list.children if c.type == "subscript_expression"]
    if len(subs) >= 2:
        arr_a = _node_text(_find_child(subs[0], "identifier"))
        idx_a = _extract_subscript_index(subs[0])
        arr_b = _node_text(_find_child(subs[1], "identifier"))
        idx_b = _extract_subscript_index(subs[1])

        return {
            "swap_arr": arr_a,
            "swap_idx_a": idx_a,
            "swap_idx_b": idx_b,
        }

    return None


def _extract_subscript_index(subscript_node: Node) -> str:
    """
    Extract the index expression from a subscript_expression node.
    AST: subscript_expression → identifier, subscript_argument_list → [ idx ]
    """
    arg_list = _find_child(subscript_node, "subscript_argument_list")
    if arg_list:
        # Get everything between [ and ] — skip the bracket tokens
        inner = [c for c in arg_list.children if c.type not in ("[", "]")]
        if inner:
            return _node_text(inner[0])
    return "?"


def _find_structures_in_node(node: Node, code: str, structures: list[DetectedStructure]):
    """Recursively scan for data structure declarations."""
    if node.type == "declaration":
        # Check for array: int arr[] = {1, 2, 3}
        init_decl = _find_child(node, "init_declarator")
        if init_decl:
            arr_decl = _find_child(init_decl, "array_declarator")
            if arr_decl:
                name_node = _find_child(arr_decl, "identifier")
                type_node = _find_child(node, "primitive_type")
                init_list = _find_child(init_decl, "initializer_list")

                name = _node_text(name_node) if name_node else "?"
                etype = _node_text(type_node) if type_node else "int"
                values = []
                if init_list:
                    for c in init_list.children:
                        if c.type == "number_literal":
                            values.append(int(_node_text(c)))

                structures.append(DetectedStructure(
                    name=name, kind="array", element_type=etype,
                    initial_values=values,
                ))

            # Check for size variable: int n = sizeof(arr)/sizeof(arr[0])
            ident = _find_child(init_decl, "identifier")
            if ident and _node_text(ident) == "n":
                # Try to link to an array
                for s in structures:
                    if s.kind == "array" and s.size_var is None:
                        s.size_var = "n"

    for child in node.children:
        _find_structures_in_node(child, code, structures)


# ─── Node utility helpers ───────────────────────────────

def _extract_function_info(node: Node) -> FunctionInfo | None:
    """Extract function name, return type, and params from a function_definition."""
    ret_type_node = _find_child(node, "primitive_type") or _find_child(node, "type_identifier")
    declarator = _find_child(node, "function_declarator")
    body = _find_child(node, "compound_statement")

    if not declarator or not body:
        return None

    name_node = _find_child(declarator, "identifier")
    param_list = _find_child(declarator, "parameter_list")

    name = _node_text(name_node) if name_node else "?"
    ret_type = _node_text(ret_type_node) if ret_type_node else "void"

    params = []
    if param_list:
        for child in param_list.children:
            if child.type == "parameter_declaration":
                p_type = _find_child(child, "primitive_type")
                p_name = _find_child(child, "identifier")
                p_arr = _find_child(child, "array_declarator")
                if p_arr:
                    p_name = _find_child(p_arr, "identifier")

                params.append({
                    "name": _node_text(p_name) if p_name else "?",
                    "type": _node_text(p_type) if p_type else "?",
                    "is_array": p_arr is not None,
                })

    return FunctionInfo(
        name=name,
        return_type=ret_type,
        params=params,
        body_start_line=body.start_point[0] + 1,
        body_end_line=body.end_point[0] + 1,
        node=node,
    )


def _extract_loop_var(init_node: Node) -> str | None:
    """Extract loop variable name from for-loop init declaration."""
    if not init_node:
        return None
    ident = _find_child_recursive(init_node, "identifier")
    return _node_text(ident) if ident else None


def _find_child(node: Node, child_type: str) -> Node | None:
    """Find the first direct child of a given type."""
    for c in node.children:
        if c.type == child_type:
            return c
    return None


def _find_child_recursive(node: Node, child_type: str) -> Node | None:
    """Find the first descendant of a given type (DFS)."""
    for c in node.children:
        if c.type == child_type:
            return c
        found = _find_child_recursive(c, child_type)
        if found:
            return found
    return None


def _node_text(node: Node | None) -> str:
    """Get the source text of a node."""
    if node is None:
        return ""
    return node.text.decode("utf8")


def _get_line_text(source_lines: list[str], line_idx: int) -> str:
    """Get source text at a 0-based line index."""
    if 0 <= line_idx < len(source_lines):
        return source_lines[line_idx]
    return ""


def _dump_node(node: Node, code: str, lines: list[str], depth: int, max_depth: int):
    """Recursively dump the AST for debugging."""
    if depth > max_depth:
        return
    indent = "  " * depth
    leaf = f" → {_node_text(node)}" if node.child_count == 0 else ""
    line = node.start_point[0] + 1
    lines.append(f"{indent}{node.type} [L{line}]{leaf}")
    for child in node.children:
        _dump_node(child, code, lines, depth + 1, max_depth)
