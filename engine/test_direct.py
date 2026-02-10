"""
BooleanStack — Direct test runner

Uses the hardcoded instrumented bubble sort to test:
  1. Compilation of tracker.h + instrumented code
  2. Frame collection from stdout
  3. Frame enrichment (template-based, no LLM needed)
  4. JSON output generation

Run:  python -m engine.test_direct
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from engine.config import OUTPUT_DIR, OLLAMA_MODEL
from engine.samples.bubble_sort_instrumented import get_code
from engine.pipeline.executor import Executor, ExecutionError
from engine.pipeline.frame_collector import FrameCollector
from engine.pipeline.enricher import FrameEnricher
from engine.llm.ollama_client import OllamaClient


def main():
    print("=" * 60)
    print("  BooleanStack Engine — Direct Test")
    print("=" * 60)

    # ── 1. Get instrumented code ─────────────────────────
    print("\n📝 Loading hardcoded instrumented bubble sort...")
    instrumented = get_code()
    print(f"   {instrumented.count(chr(10))} lines of instrumented C++")

    # Save for inspection
    debug_path = OUTPUT_DIR / "debug_instrumented.cpp"
    debug_path.write_text(instrumented)
    print(f"   Saved to: {debug_path}")

    # ── 2. Compile & Execute ─────────────────────────────
    print("\n⚡ Compiling and executing...")
    executor = Executor()

    try:
        t0 = time.time()
        raw_output = executor.compile_and_run(instrumented)
        exec_time = time.time() - t0
        print(f"   ✅ Execution complete in {exec_time:.3f}s")
        print(f"   Raw output: {len(raw_output)} bytes")
    except ExecutionError as e:
        print(f"\n❌ Execution failed:\n{e}")
        sys.exit(1)

    # ── 3. Collect frames ────────────────────────────────
    print("\n📦 Collecting frames...")
    collector = FrameCollector()
    frames = collector.collect(raw_output)
    print(f"   Collected {len(frames)} frames")

    if not frames:
        print("\n⚠️  No frames! Raw output:")
        print(raw_output[:2000])
        sys.exit(1)

    # Print frame summary
    print("\n📋 Frame Summary:")
    print(f"   {'Step':>4} {'Line':>4} {'Type':<20} {'Code':<40}")
    print(f"   {'─'*4} {'─'*4} {'─'*20} {'─'*40}")
    for f in frames:
        code_short = f.code[:37] + "..." if len(f.code) > 40 else f.code
        print(f"   {f.stepId:>4} {f.line:>4} {f.type:<20} {code_short:<40}")

    # ── 4. Enrich with explanations ──────────────────────
    print("\n💬 Enriching frames...")
    llm = OllamaClient()
    enricher = FrameEnricher(llm)

    algo_info = {
        "algorithm_name": "Bubble Sort",
        "algorithm_type": "sorting",
        "time_complexity": "O(n²)",
        "space_complexity": "O(1)",
        "invariants": [
            {
                "id": "sorted_suffix",
                "label": "Last i elements are sorted",
                "expression": "arr[n-i..n-1] is sorted and in final position",
                "check_point": "loop_end",
            },
            {
                "id": "fully_sorted",
                "label": "Array is completely sorted",
                "expression": "arr[0] <= arr[1] <= ... <= arr[n-1]",
                "check_point": "function_end",
            },
        ],
    }

    source_code = Path(__file__).parent.joinpath("samples", "bubble_sort.cpp").read_text()
    frames = enricher.enrich(frames, source_code, algo_info)

    # ── 5. Build & save output ───────────────────────────
    print("\n📄 Building output JSON...")

    output = {
        "metadata": {
            "algorithm": algo_info,
            "total_steps": len(frames),
            "execution_time_ms": round(exec_time * 1000),
            "source_language": "cpp",
            "llm_model": None,
            "engine_version": "0.1.0",
        },
        "source_code": source_code,
        "frames": [f.model_dump() for f in frames],
    }

    out_path = OUTPUT_DIR / "visualization.json"
    out_path.write_text(json.dumps(output, indent=2, default=str))
    print(f"   ✅ Saved to: {out_path}")
    print(f"   File size: {out_path.stat().st_size / 1024:.1f} KB")

    # ── 6. Print a sample frame ──────────────────────────
    print("\n🔍 Sample Frame (first comparison):")
    compare_frame = next(
        (f for f in frames if f.type == "compare"), frames[0]
    )
    print(json.dumps(compare_frame.model_dump(), indent=2, default=str)[:1000])

    # ── 7. Print invariant results ───────────────────────
    print("\n🔒 Invariant Results:")
    for f in frames:
        for inv in f.invariants:
            status = "✅" if inv.holds else "❌"
            print(f"   Step {f.stepId:>3} | {status} {inv.label}: {inv.explanation[:60]}")

    print("\n" + "=" * 60)
    print(f"  ✅ Test complete! {len(frames)} frames generated")
    print(f"  📄 Full JSON: {out_path}")
    print("=" * 60)


if __name__ == "__main__":
    main()
