"""
BooleanStack Engine — Main Entry Point

This is the end-to-end pipeline:
  1. Read C++ source code
  2. Analyze with LLM (algorithm detection, invariant extraction)
  3. Instrument the code with tracking calls
  4. Compile & execute the instrumented code
  5. Collect frames from stdout
  6. Enrich frames with LLM explanations
  7. Output final JSON

Usage:
  python -m engine.main                          # run sample bubble sort
  python -m engine.main --file path/to/code.cpp  # run custom file
  python -m engine.main --code "int main(){...}" # inline code
"""
import json
import sys
import argparse
import time
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from engine.config import OUTPUT_DIR, SAMPLES_DIR, OLLAMA_MODEL
from engine.llm.ollama_client import OllamaClient
from engine.pipeline.instrumentor import instrument_cpp
from engine.pipeline.ast_parser import parse, find_functions, find_tracking_points, detect_structures
from engine.pipeline.executor import Executor, ExecutionError
from engine.pipeline.frame_collector import FrameCollector
from engine.pipeline.enricher import FrameEnricher
from engine.models.frame import Frame


def run_pipeline(
    source_code: str,
    output_path: str = None,
    skip_llm: bool = False,
    verbose: bool = True,
) -> dict:
    """
    Execute the full BooleanStack pipeline on a C++ source file.

    Returns the complete visualization JSON payload.
    """
    timings = {}
    t0 = time.time()

    # ── Step 1: Initialize LLM ───────────────────────────
    llm = OllamaClient()
    llm_available = False

    if not skip_llm:
        if verbose:
            print(f"🤖 Checking Ollama ({OLLAMA_MODEL})...")
        llm_available = llm.is_available()
        if llm_available:
            print(f"   ✅ Ollama ready with {OLLAMA_MODEL}")
        else:
            print(f"   ⚠️  Ollama not available — using fallback analysis")

    # ── Step 2: Analyze code with LLM ────────────────────
    if verbose:
        print("\n📊 Step 1: Analyzing code...")
    t1 = time.time()

    if llm_available:
        algorithm_info = llm.analyze_code(source_code, "cpp")
        if verbose:
            print(f"   Algorithm: {algorithm_info.get('algorithm_name', '?')}")
            print(f"   Type: {algorithm_info.get('algorithm_type', '?')}")
            print(f"   Complexity: {algorithm_info.get('time_complexity', '?')}")
            invariants = algorithm_info.get("invariants", [])
            print(f"   Invariants found: {len(invariants)}")
            for inv in invariants:
                print(f"     • {inv.get('label', '?')}: {inv.get('expression', '?')}")
    else:
        algorithm_info = llm._fallback_analysis(source_code)
        if verbose:
            print(f"   Algorithm (fallback): {algorithm_info.get('algorithm_name', '?')}")

    timings["analysis"] = time.time() - t1

    # ── Step 3: Generate invariant expressions ───────────
    invariant_expressions = {}
    if llm_available and algorithm_info.get("invariants"):
        if verbose:
            print("\n🔍 Step 2: Generating invariant check expressions...")
        t2 = time.time()
        invariant_expressions = llm.generate_invariants_code(
            source_code,
            algorithm_info["invariants"],
            "cpp",
        )
        if verbose and invariant_expressions:
            for inv_id, expr in invariant_expressions.items():
                print(f"   {inv_id}: {expr}")
        timings["invariant_gen"] = time.time() - t2

    # ── Step 4: Instrument the code ──────────────────────
    if verbose:
        print("\n🌳 Step 3: Parsing AST with tree-sitter...")
    t3 = time.time()

    # Show AST analysis results
    tree = parse(source_code)
    functions = find_functions(tree)
    tracking_points = find_tracking_points(tree, source_code)
    structures = detect_structures(tree, source_code)

    if verbose:
        print(f"   Functions: {[f.name for f in functions]}")
        print(f"   Tracking points: {len(tracking_points)}")
        for tp in tracking_points:
            print(f"     L{tp.line} [{tp.type}] {tp.code_text.strip()[:60]}")
        print(f"   Data structures: {[(s.name, s.kind) for s in structures]}")

    if verbose:
        print("\n🔧 Step 4: Instrumenting code...")

    instrumented_code = instrument_cpp(
        source_code,
        algorithm_info=algorithm_info,
        invariant_expressions=invariant_expressions,
    )

    timings["instrumentation"] = time.time() - t3
    if verbose:
        lines = instrumented_code.count("\n") + 1
        print(f"   Instrumented code: {lines} lines")

    # ── Step 5: Compile & execute ────────────────────────
    if verbose:
        print("\n⚡ Step 4: Compiling and executing...")
    t4 = time.time()

    executor = Executor()

    # First try compiling
    ok, err = executor.compile_only(instrumented_code)
    if not ok:
        if verbose:
            print(f"   ❌ Compilation failed. Trying without invariants...")
            print(f"   Error: {err[:300]}")

        # Retry without invariant expressions (they might have bad syntax)
        instrumented_code = instrument_cpp(
            source_code,
            algorithm_info=algorithm_info,
            invariant_expressions={},  # no invariants
        )
        ok, err = executor.compile_only(instrumented_code)
        if not ok:
            print(f"\n❌ Compilation still failed:\n{err}")
            # Save the problematic code for debugging
            debug_path = OUTPUT_DIR / "debug_instrumented.cpp"
            debug_path.write_text(instrumented_code)
            print(f"   Instrumented code saved to: {debug_path}")
            return {"error": "compilation_failed", "details": err}

    raw_output = executor.compile_and_run(instrumented_code)
    timings["execution"] = time.time() - t4
    if verbose:
        print(f"   ✅ Execution complete ({timings['execution']:.2f}s)")

    # ── Step 6: Collect frames ───────────────────────────
    if verbose:
        print("\n📦 Step 5: Collecting frames...")
    t5 = time.time()

    collector = FrameCollector()
    frames = collector.collect(raw_output)
    timings["collection"] = time.time() - t5

    if verbose:
        print(f"   Collected {len(frames)} frames")

    if not frames:
        print("\n⚠️  No frames collected! The instrumentation may have failed.")
        debug_path = OUTPUT_DIR / "debug_output.txt"
        debug_path.write_text(raw_output)
        print(f"   Raw output saved to: {debug_path}")
        debug_path2 = OUTPUT_DIR / "debug_instrumented.cpp"
        debug_path2.write_text(instrumented_code)
        print(f"   Instrumented code saved to: {debug_path2}")
        return {"error": "no_frames", "raw_output": raw_output[:1000]}

    # ── Step 7: Enrich with LLM ──────────────────────────
    if verbose:
        print("\n💬 Step 6: Enriching frames with explanations...")
    t6 = time.time()

    enricher = FrameEnricher(llm)
    frames = enricher.enrich(frames, source_code, algorithm_info)
    timings["enrichment"] = time.time() - t6

    # ── Step 8: Build final output ───────────────────────
    total_time = time.time() - t0
    timings["total"] = total_time

    output = {
        "metadata": {
            "algorithm": algorithm_info,
            "total_steps": len(frames),
            "execution_time_ms": round(total_time * 1000),
            "timings_ms": {k: round(v * 1000) for k, v in timings.items()},
            "llm_used": llm_available,
            "llm_model": OLLAMA_MODEL if llm_available else None,
            "source_language": "cpp",
        },
        "source_code": source_code,
        "frames": [f.model_dump() for f in frames],
    }

    # Save output
    if output_path is None:
        output_path = str(OUTPUT_DIR / "visualization.json")

    Path(output_path).write_text(json.dumps(output, indent=2, default=str))

    if verbose:
        print(f"\n✅ Done! {len(frames)} frames in {total_time:.2f}s")
        print(f"📄 Output: {output_path}")
        print(f"\n⏱  Timings:")
        for k, v in timings.items():
            print(f"   {k}: {v*1000:.0f}ms")

    return output


def main():
    parser = argparse.ArgumentParser(description="BooleanStack Engine")
    parser.add_argument("--file", "-f", type=str, help="Path to C++ source file")
    parser.add_argument("--code", "-c", type=str, help="Inline C++ code")
    parser.add_argument("--output", "-o", type=str, help="Output JSON path")
    parser.add_argument("--skip-llm", action="store_true", help="Skip LLM analysis")
    parser.add_argument("--quiet", "-q", action="store_true", help="Quiet mode")
    args = parser.parse_args()

    # Determine source code
    if args.code:
        source_code = args.code
    elif args.file:
        source_code = Path(args.file).read_text()
    else:
        # Use the default sample
        sample_path = SAMPLES_DIR / "bubble_sort.cpp"
        if not sample_path.exists():
            print(f"No input specified and sample not found at {sample_path}")
            sys.exit(1)
        source_code = sample_path.read_text()
        if not args.quiet:
            print(f"📂 Using sample: {sample_path}")

    result = run_pipeline(
        source_code=source_code,
        output_path=args.output,
        skip_llm=args.skip_llm,
        verbose=not args.quiet,
    )

    if "error" in result:
        sys.exit(1)


if __name__ == "__main__":
    main()
