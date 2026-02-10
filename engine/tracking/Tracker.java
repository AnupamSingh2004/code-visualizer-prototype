/*
 * BooleanStack Java Tracking Class — v2
 *
 * Java equivalent of tracker.h / tracker.py.
 * Instruments Java code to emit JSON frames between markers to stdout.
 *
 * Usage in instrumented Java code:
 *     // Tracker class is compiled alongside the user's code
 *     Tracker.pushCall("bubbleSort");
 *     Tracker.emit(5, "func_enter", "void bubbleSort(int[] arr)",
 *         new String[][]{{"arr", "int[]", Tracker.arrJson(arr)}});
 *     ...
 *     Tracker.popCall();
 */

import java.util.ArrayList;
import java.util.Arrays;

public class Tracker {

    // ─── Frame markers ──────────────────────────────────
    private static final String FRAME_START = "<<<__BSFRAME__>>>";
    private static final String FRAME_END = "<<</__BSFRAME__>>>";

    // ─── Global state ───────────────────────────────────
    private static int stepCounter = 0;
    private static final int MAX_FRAMES = 2000;
    private static final ArrayList<String> callStack = new ArrayList<>();

    // ─── Call stack management ──────────────────────────

    public static void pushCall(String name) {
        callStack.add(name);
    }

    public static void popCall() {
        if (!callStack.isEmpty()) {
            callStack.remove(callStack.size() - 1);
        }
    }

    // ─── Main emit function ────────────────────────────

    /**
     * Emit a single tracking frame.
     *
     * @param line     Source line number (1-based)
     * @param type     Frame type: "func_enter", "compare", "swap", etc.
     * @param code     Source code at this line
     * @param vars     Variable snapshots: String[][]{{"name","type","value_json"}, ...}
     * @param action   Action JSON string (e.g., from actionCompare())
     * @param viz      Visualization JSON string (e.g., from vizArray())
     * @param invs     Invariant JSON strings array
     */
    public static void emit(int line, String type, String code,
                            String[][] vars, String action, String viz,
                            String[] invs) {
        if (stepCounter >= MAX_FRAMES) return;
        stepCounter++;

        StringBuilder sb = new StringBuilder();
        sb.append(FRAME_START).append("\n{");

        // Core fields
        sb.append("\"stepId\":").append(stepCounter).append(",");
        sb.append("\"line\":").append(line).append(",");
        sb.append("\"type\":\"").append(type).append("\",");
        sb.append("\"code\":\"").append(escape(code)).append("\",");

        // Action
        sb.append("\"action\":").append(action != null ? action : "{}").append(",");

        // Variables
        sb.append("\"variables\":{");
        if (vars != null) {
            for (int i = 0; i < vars.length; i++) {
                if (i > 0) sb.append(",");
                sb.append("\"").append(vars[i][0]).append("\":{");
                sb.append("\"type\":\"").append(vars[i][1]).append("\",");
                sb.append("\"value\":").append(vars[i][2]);
                sb.append("}");
            }
        }
        sb.append("},");

        // Call stack
        sb.append("\"callStack\":[");
        for (int i = 0; i < callStack.size(); i++) {
            if (i > 0) sb.append(",");
            sb.append("\"").append(callStack.get(i)).append("\"");
        }
        sb.append("],");

        // Visualization
        sb.append("\"visualization\":").append(viz != null ? viz : "{}").append(",");

        // Invariants
        sb.append("\"invariants\":[");
        if (invs != null) {
            for (int i = 0; i < invs.length; i++) {
                if (i > 0) sb.append(",");
                sb.append(invs[i]);
            }
        }
        sb.append("]");

        sb.append("}\n").append(FRAME_END).append("\n");
        System.out.print(sb.toString());
        System.out.flush();
    }

    /** Convenience: emit with no action, viz, or invariants. */
    public static void emit(int line, String type, String code, String[][] vars) {
        emit(line, type, code, vars, null, null, null);
    }

    /** Convenience: emit with action but no viz or invariants. */
    public static void emit(int line, String type, String code,
                            String[][] vars, String action) {
        emit(line, type, code, vars, action, null, null);
    }

    /** Convenience: emit with action and viz but no invariants. */
    public static void emit(int line, String type, String code,
                            String[][] vars, String action, String viz) {
        emit(line, type, code, vars, action, viz, null);
    }

    // ─── Action builders ───────────────────────────────

    public static String actionCompare(int idx1, int idx2, int val1, int val2, boolean result) {
        return "{\"comparing\":[" + idx1 + "," + idx2 + "]," +
               "\"values\":[" + val1 + "," + val2 + "]," +
               "\"result\":" + result + "}";
    }

    public static String actionSwap(int idx1, int idx2, int before1, int before2) {
        return "{\"swapped\":[" + idx1 + "," + idx2 + "]," +
               "\"before\":[" + before1 + "," + before2 + "]," +
               "\"after\":[" + before2 + "," + before1 + "]}";
    }

    // ─── Visualization builders ────────────────────────

    public static String vizArray(int[] arr, int[] highlights, boolean comparing,
                                   int[] swapAnimation, int[] sorted,
                                   boolean complete, String message) {
        StringBuilder sb = new StringBuilder();
        sb.append("{\"type\":\"array\",");
        sb.append("\"data\":").append(arrJson(arr)).append(",");
        sb.append("\"highlights\":").append(arrJson(highlights)).append(",");
        sb.append("\"comparing\":").append(comparing).append(",");
        sb.append("\"swapAnimation\":").append(arrJson(swapAnimation)).append(",");
        sb.append("\"sorted\":").append(arrJson(sorted)).append(",");
        sb.append("\"complete\":").append(complete);
        if (message != null && !message.isEmpty()) {
            sb.append(",\"message\":\"").append(escape(message)).append("\"");
        }
        if (swapAnimation != null && swapAnimation.length > 0) {
            sb.append(",\"newArray\":").append(arrJson(arr));
        }
        sb.append("}");
        return sb.toString();
    }

    /** Convenience: vizArray with defaults. */
    public static String vizArray(int[] arr) {
        return vizArray(arr, new int[]{}, false, new int[]{}, new int[]{}, false, "");
    }

    /** Convenience: vizArray with highlights. */
    public static String vizArray(int[] arr, int[] highlights) {
        return vizArray(arr, highlights, false, new int[]{}, new int[]{}, false, "");
    }

    // ─── Invariant builder ─────────────────────────────

    public static String invariant(String id, String label, String expression,
                                    boolean holds, String explanation) {
        return "{\"id\":\"" + id + "\"," +
               "\"label\":\"" + escape(label) + "\"," +
               "\"expression\":\"" + escape(expression) + "\"," +
               "\"holds\":" + holds + "," +
               "\"explanation\":\"" + escape(explanation) + "\"}";
    }

    // ─── Sorted tail helper ────────────────────────────

    public static int[] sortedTail(int n, int passesDone) {
        int[] s = new int[passesDone];
        for (int k = 0; k < passesDone; k++) {
            s[k] = n - passesDone + k;
        }
        return s;
    }

    // ─── JSON helpers ──────────────────────────────────

    public static String arrJson(int[] arr) {
        if (arr == null || arr.length == 0) return "[]";
        StringBuilder sb = new StringBuilder("[");
        for (int i = 0; i < arr.length; i++) {
            if (i > 0) sb.append(",");
            sb.append(arr[i]);
        }
        sb.append("]");
        return sb.toString();
    }

    public static String toJson(int v) { return String.valueOf(v); }
    public static String toJson(boolean v) { return String.valueOf(v); }
    public static String toJson(double v) { return String.valueOf(v); }
    public static String toJson(String v) { return "\"" + escape(v) + "\""; }

    public static String escape(String s) {
        if (s == null) return "";
        return s.replace("\\", "\\\\")
                .replace("\"", "\\\"")
                .replace("\n", "\\n")
                .replace("\t", "\\t");
    }
}
