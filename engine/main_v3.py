"""
BooleanStack Engine — Main Entry Point (v3 — Multi-Language LLM)

Pipeline:
  1. Detect language (C++, Python, Java)
  2. Instrument with LLM (send code + tracker API → get instrumented code)
  3. Execute instrumented code
  4. Collect frames from stdout
  5. Output final JSON

Usage:
  python -m engine.main_v3 --file engine/samples/bubble_sort.py
  python -m engine.main_v3 --file engine/samples/bubble_sort.cpp
  python -m engine.main_v3 --file engine/samples/BubbleSort.java
  python -m engine.main_v3 --skip-llm   # C++ only, old AST instrumentor
"""
import json
import sys
import argparse
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from engine.config import OUTPUT_DIR, SAMPLES_DIR, OLLAMA_MODEL
from engine.llm.ollama_client import OllamaClient
from engine.pipeline.llm_instrumentor import LLMInstrumentor, InstrumentationError, instrument_code
from engine.pipeline.multi_executor import MultiExecutor, ExecutionError, detect_language
from engine.pipeline.frame_collector import FrameCollector
from engine.models.frame import Frame


def run_pipeline(
    source_code: str,
    language: str | None = None,
    file_path: str | None = None,
    output_path: str | None = None,
    skip_llm: bool = False,
    verbose: bool = True,
) -> dict:
    """
    Execute the full BooleanStack pipeline.
    Skips analysis and enrichment — focuses on thorough instrumentation + execution.
    """
    timings = {}
    t0 = time.time()

    # ── Detect language ──────────────────────────────────
    if not language:
        language = detect_language(source_code, file_path)
    lang_label = {"cpp": "C++", "python": "Python", "java": "Java"}.get(language, language)

    if verbose:
        print(f"🔤 Language: {lang_label}")
        print(f"   Lines: {source_code.count(chr(10)) + 1}")

    # ── Initialize LLM ──────────────────────────────────
    llm = OllamaClient()
    llm_available = False

    if not skip_llm:
        if verbose:
            print(f"\n🤖 Checking Ollama ({OLLAMA_MODEL})...")
        llm_available = llm.is_available()
        if llm_available:
            if verbose:
                print(f"   ✅ Ollama ready")
        else:
            print(f"   ⚠️  Ollama not available")
            if language != "cpp":
                print(f"   ❌ LLM required for {lang_label}")
                return {"error": "llm_required"}

    # ── Instrument the code ──────────────────────────────
    if verbose:
        print(f"\n🔧 Instrumenting {lang_label} code with LLM...")
    t_inst = time.time()

    if llm_available:
        try:
            instrumented_code = instrument_code(source_code, language, llm=llm)
        except InstrumentationError as e:
            print(f"\n❌ Instrumentation failed: {e}")
            return {"error": "instrumentation_failed", "details": str(e)}
    else:
        if language != "cpp":
            return {"error": "llm_required"}
        if verbose:
            print(f"   Using AST-based instrumentor (C++ fallback)...")
        from engine.pipeline.instrumentor import instrument_cpp
        instrumented_code = instrument_cpp(source_code, algorithm_info={}, invariant_expressions={})

    timings["instrumentation"] = time.time() - t_inst
    if verbose:
        lines = instrumented_code.count("\n") + 1
        print(f"   ✅ Instrumented: {lines} lines ({timings['instrumentation']:.1f}s)")

    # Save instrumented code
    ext_map = {"cpp": ".cpp", "python": ".py", "java": ".java"}
    debug_path = OUTPUT_DIR / f"debug_instrumented{ext_map.get(language, '.txt')}"
    debug_path.write_text(instrumented_code)
    if verbose:
        print(f"   📝 Saved: {debug_path}")

    # ── Validate & Execute ───────────────────────────────
    if verbose:
        print(f"\n⚡ Executing instrumented {lang_label} code...")
    t_exec = time.time()

    executor = MultiExecutor()

    # Validate first
    ok, err = executor.validate(instrumented_code, language)
    if not ok:
        if verbose:
            print(f"   ❌ Validation failed: {err[:300]}")

        if llm_available:
            if verbose:
                print(f"   🔄 Asking LLM to fix...")
            try:
                instrumentor = LLMInstrumentor(llm)
                instrumented_code = instrumentor.instrument(
                    source_code, language, max_retries=2,
                )
                debug_path.write_text(instrumented_code)
                ok, err = executor.validate(instrumented_code, language)
            except InstrumentationError:
                pass

        if not ok:
            print(f"\n❌ Validation failed:\n{err[:500]}")
            return {"error": "validation_failed", "details": err}

    try:
        raw_output = executor.execute(instrumented_code, language)
    except ExecutionError as e:
        print(f"\n❌ Execution failed: {e}")
        debug_out = OUTPUT_DIR / "debug_output.txt"
        debug_out.write_text(str(e))
        return {"error": "execution_failed", "details": str(e)}

    timings["execution"] = time.time() - t_exec
    if verbose:
        print(f"   ✅ Executed ({timings['execution']:.2f}s)")

    # ── Collect frames ───────────────────────────────────
    if verbose:
        print(f"\n📦 Collecting frames...")
    t_coll = time.time()

    collector = FrameCollector()
    frames = collector.collect(raw_output)
    timings["collection"] = time.time() - t_coll

    if verbose:
        print(f"   Collected {len(frames)} frames")

    if not frames:
        print(f"\n⚠️  No frames collected!")
        debug_out = OUTPUT_DIR / "debug_output.txt"
        debug_out.write_text(raw_output)
        print(f"   Raw output: {debug_out}")
        print(f"   Instrumented code: {debug_path}")
        return {"error": "no_frames", "raw_output": raw_output[:2000]}

    # ── Print frame summary ──────────────────────────────
    if verbose:
        print(f"\n📋 Frame Summary:")
        for f in frames[:10]:
            action_info = ""
            if f.action.comparing:
                action_info = f" cmp[{f.action.comparing}]={f.action.values} → {f.action.result}"
            elif f.action.swapped:
                action_info = f" swap[{f.action.swapped}] {f.action.before}→{f.action.after}"
            viz_info = ""
            if f.visualization and f.visualization.data:
                viz_info = f" arr={f.visualization.data}"
            print(f"   #{f.stepId:2d} L{f.line:2d} [{f.type:10s}] {f.code[:40]:40s}{action_info}{viz_info}")
        if len(frames) > 10:
            print(f"   ... and {len(frames) - 10} more frames")

    # ── Build output ─────────────────────────────────────
    total_time = time.time() - t0
    timings["total"] = total_time

    output = {
        "metadata": {
            "total_steps": len(frames),
            "execution_time_ms": round(total_time * 1000),
            "timings_ms": {k: round(v * 1000) for k, v in timings.items()},
            "llm_used": llm_available,
            "llm_model": OLLAMA_MODEL if llm_available else None,
            "source_language": language,
            "instrumentor": "llm" if llm_available else "ast",
        },
        "source_code": source_code,
        "frames": [f.model_dump() for f in frames],
    }

    if output_path is None:
        output_path = str(OUTPUT_DIR / "visualization.json")

    Path(output_path).write_text(json.dumps(output, indent=2, default=str))

    if verbose:
        print(f"\n✅ Done! {len(frames)} frames in {total_time:.1f}s")
        print(f"📄 Output: {output_path}")

    return output


def main():
    parser = argparse.ArgumentParser(description="BooleanStack Engine v3")
    parser.add_argument("--file", "-f", type=str, help="Source file (C++/Python/Java)")
    parser.add_argument("--code", "-c", type=str, help="Inline source code")
    parser.add_argument("--lang", "-l", choices=["cpp", "python", "java"],
                        help="Language (auto-detected if omitted)")
    parser.add_argument("--output", "-o", type=str, help="Output JSON path")
    parser.add_argument("--skip-llm", action="store_true",
                        help="Skip LLM (C++ only, AST fallback)")
    parser.add_argument("--quiet", "-q", action="store_true")
    args = parser.parse_args()

    file_path = None
    if args.code:
        source_code = args.code
    elif args.file:
        fp = Path(args.file)
        if not fp.is_absolute():
            if (SAMPLES_DIR / fp).exists():
                fp = SAMPLES_DIR / fp
            elif (Path.cwd() / fp).exists():
                fp = Path.cwd() / fp
        if not fp.exists():
            print(f"❌ File not found: {fp}")
            sys.exit(1)
        source_code = fp.read_text()
        file_path = str(fp)
        if not args.quiet:
            print(f"📂 Source: {fp}")
    else:
        sample = SAMPLES_DIR / "bubble_sort.cpp"
        if not sample.exists():
            print(f"No input and sample not found: {sample}")
            sys.exit(1)
        source_code = sample.read_text()
        file_path = str(sample)
        if not args.quiet:
            print(f"📂 Default: {sample}")

    result = run_pipeline(
        source_code=source_code,
        language=args.lang,
        file_path=file_path if not args.code else None,
        output_path=args.output,
        skip_llm=args.skip_llm,
        verbose=not args.quiet,
    )

    if "error" in result:
        sys.exit(1)


if __name__ == "__main__":
    main()
