/*
 * BooleanStack C++ Tracking Header — v2
 *
 * Matches the Excalidraw diagram's frame format exactly:
 *
 * Frame {
 *   stepId, line, type, code,
 *   action: { comparing, values, result, swapped, before, after },
 *   variables: { name: { type, value } },
 *   callStack: ["funcName"],
 *   visualization: { type, data, highlights, comparing, swapAnimation,
 *                     newArray, sorted, complete, message }
 * }
 *
 * The Python engine parses these JSON frames from stdout using markers.
 */

#ifndef BOOLEANSTACK_TRACKER_H
#define BOOLEANSTACK_TRACKER_H

#include <iostream>
#include <string>
#include <vector>
#include <sstream>
#include <algorithm>
#include <functional>
#include <cstring>

// ─── Frame markers ──────────────────────────────────────
#define BS_FRAME_START "<<<__BSFRAME__>>>"
#define BS_FRAME_END "<<</__BSFRAME__>>>"

// ─── Global state ───────────────────────────────────────
static int __bs_step_counter = 0;
static const int __bs_max_frames = 2000;
static std::vector<std::string> __bs_call_stack;

// ─── JSON helpers ───────────────────────────────────────

inline std::string __bs_escape(const std::string &s)
{
    std::string r;
    for (char c : s)
    {
        switch (c)
        {
        case '"':
            r += "\\\"";
            break;
        case '\\':
            r += "\\\\";
            break;
        case '\n':
            r += "\\n";
            break;
        case '\t':
            r += "\\t";
            break;
        default:
            r += c;
        }
    }
    return r;
}

inline std::string __bs_to_json(int v) { return std::to_string(v); }
inline std::string __bs_to_json(bool v) { return v ? "true" : "false"; }
inline std::string __bs_to_json(double v)
{
    std::ostringstream o;
    o << v;
    return o.str();
}
inline std::string __bs_to_json(const std::string &v) { return "\"" + __bs_escape(v) + "\""; }
inline std::string __bs_to_json(const char *v) { return "\"" + __bs_escape(v) + "\""; }

inline std::string __bs_arr_json(const int arr[], int n)
{
    std::string r = "[";
    for (int i = 0; i < n; i++)
    {
        if (i)
            r += ",";
        r += std::to_string(arr[i]);
    }
    return r + "]";
}

inline std::string __bs_vec_json(const std::vector<int> &v)
{
    std::string r = "[";
    for (size_t i = 0; i < v.size(); i++)
    {
        if (i)
            r += ",";
        r += std::to_string(v[i]);
    }
    return r + "]";
}

// ─── Call stack management ──────────────────────────────

inline void __bs_push_call(const std::string &name)
{
    __bs_call_stack.push_back(name);
}

inline void __bs_pop_call()
{
    if (!__bs_call_stack.empty())
        __bs_call_stack.pop_back();
}

inline std::string __bs_call_stack_json()
{
    std::string r = "[";
    for (size_t i = 0; i < __bs_call_stack.size(); i++)
    {
        if (i)
            r += ",";
        r += "\"" + __bs_call_stack[i] + "\"";
    }
    return r + "]";
}

// ─── Variable entry ─────────────────────────────────────

struct __bs_var
{
    std::string name;
    std::string type;
    std::string value_json; // already serialised

    std::string to_json() const
    {
        return "{\"type\":\"" + type + "\",\"value\":" + value_json + "}";
    }
};

// ─── Invariant entry ────────────────────────────────────

struct __bs_inv
{
    std::string id;
    std::string label;
    std::string expression;
    bool holds;
    std::string explanation;

    std::string to_json() const
    {
        return "{\"id\":\"" + id + "\","
                                   "\"label\":\"" +
               __bs_escape(label) + "\","
                                    "\"expression\":\"" +
               __bs_escape(expression) + "\","
                                         "\"holds\":" +
               (holds ? "true" : "false") + ","
                                            "\"explanation\":\"" +
               __bs_escape(explanation) + "\"}";
    }
};

// ═══════════════════════════════════════════════════════════
// MAIN TRACKING FUNCTION — matches diagram frame format
// ═══════════════════════════════════════════════════════════

inline void __bs_emit(
    int line,
    const std::string &type, // "func_enter", "loop", "compare", …
    const std::string &code, // source line text
    const std::vector<__bs_var> &vars,
    const std::string &action_json = "{}",
    const std::string &viz_json = "{}",
    const std::vector<__bs_inv> &invariants = {})
{
    if (__bs_step_counter >= __bs_max_frames)
        return;
    __bs_step_counter++;

    std::ostringstream out;
    out << BS_FRAME_START << "\n{";

    // Core fields
    out << "\"stepId\":" << __bs_step_counter << ",";
    out << "\"line\":" << line << ",";
    out << "\"type\":\"" << type << "\",";
    out << "\"code\":\"" << __bs_escape(code) << "\",";

    // Action object
    out << "\"action\":" << action_json << ",";

    // Variables
    out << "\"variables\":{";
    for (size_t i = 0; i < vars.size(); i++)
    {
        if (i)
            out << ",";
        out << "\"" << vars[i].name << "\":" << vars[i].to_json();
    }
    out << "},";

    // Call stack
    out << "\"callStack\":" << __bs_call_stack_json() << ",";

    // Visualization
    out << "\"visualization\":" << viz_json << ",";

    // Invariants
    out << "\"invariants\":[";
    for (size_t i = 0; i < invariants.size(); i++)
    {
        if (i)
            out << ",";
        out << invariants[i].to_json();
    }
    out << "]";

    out << "}\n"
        << BS_FRAME_END << "\n";
    std::cout << out.str() << std::flush;
}

// ═══════════════════════════════════════════════════════════
// CONVENIENCE BUILDERS — for action & visualization JSON
// ═══════════════════════════════════════════════════════════

// Compare action: { comparing: [i,j], values: [v1,v2], result: bool }
inline std::string __bs_action_compare(int idx1, int idx2,
                                       int val1, int val2, bool result)
{
    std::ostringstream o;
    o << "{\"comparing\":[" << idx1 << "," << idx2 << "],"
      << "\"values\":[" << val1 << "," << val2 << "],"
      << "\"result\":" << (result ? "true" : "false") << "}";
    return o.str();
}

// Swap action: { swapped: [i,j], before: [v1,v2], after: [v2,v1] }
inline std::string __bs_action_swap(int idx1, int idx2,
                                    int before1, int before2)
{
    std::ostringstream o;
    o << "{\"swapped\":[" << idx1 << "," << idx2 << "],"
      << "\"before\":[" << before1 << "," << before2 << "],"
      << "\"after\":[" << before2 << "," << before1 << "]}";
    return o.str();
}

// Array visualization builder
inline std::string __bs_viz_array(
    const int arr[], int n,
    const std::vector<int> &highlights = {},
    bool comparing = false,
    const std::vector<int> &swap_animation = {},
    const std::vector<int> &sorted = {},
    bool complete = false,
    const std::string &message = "")
{
    std::ostringstream o;
    o << "{\"type\":\"array\","
      << "\"data\":" << __bs_arr_json(arr, n) << ","
      << "\"highlights\":" << __bs_vec_json(highlights) << ","
      << "\"comparing\":" << (comparing ? "true" : "false") << ","
      << "\"swapAnimation\":" << __bs_vec_json(swap_animation) << ","
      << "\"sorted\":" << __bs_vec_json(sorted) << ","
      << "\"complete\":" << (complete ? "true" : "false");
    if (!message.empty())
    {
        o << ",\"message\":\"" << __bs_escape(message) << "\"";
    }
    if (!swap_animation.empty())
    {
        // snapshot newArray AFTER the swap was performed
        o << ",\"newArray\":" << __bs_arr_json(arr, n);
    }
    o << "}";
    return o.str();
}

// Build sorted-suffix indices [n-i, n-i+1, …, n-1]
inline std::vector<int> __bs_sorted_tail(int n, int passes_done)
{
    std::vector<int> s;
    for (int k = n - passes_done; k < n; k++)
        s.push_back(k);
    return s;
}

#endif // BOOLEANSTACK_TRACKER_H
