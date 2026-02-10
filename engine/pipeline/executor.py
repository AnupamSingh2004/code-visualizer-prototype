"""
C++ Executor

Compiles instrumented C++ code, runs it in a subprocess,
and captures stdout (which contains JSON frames wrapped in markers).
"""
import subprocess
import tempfile
import os
from pathlib import Path
from typing import Tuple

from engine.config import (
    CXX, CXX_FLAGS, COMPILE_TIMEOUT, EXECUTE_TIMEOUT,
    BUILD_DIR, TRACKING_DIR,
)


class ExecutionError(Exception):
    """Raised when compilation or execution fails."""
    pass


class Executor:
    def __init__(self):
        self.build_dir = BUILD_DIR
        self.build_dir.mkdir(exist_ok=True)

    def compile_and_run(self, instrumented_code: str) -> str:
        """
        Write instrumented code to a temp file, compile, run, return stdout.

        Returns:
            Raw stdout string containing JSON frames between markers.

        Raises:
            ExecutionError: on compile or runtime failure.
        """
        source_path = self.build_dir / "instrumented.cpp"
        binary_path = self.build_dir / "instrumented"

        # Write source
        source_path.write_text(instrumented_code)

        # Compile
        compile_cmd = [
            CXX,
            *CXX_FLAGS,
            f"-I{TRACKING_DIR.parent}",  # so #include "tracking/tracker.h" works
            str(source_path),
            "-o", str(binary_path),
        ]

        try:
            result = subprocess.run(
                compile_cmd,
                capture_output=True,
                text=True,
                timeout=COMPILE_TIMEOUT,
                cwd=str(self.build_dir),
            )
        except subprocess.TimeoutExpired:
            raise ExecutionError(f"Compilation timed out after {COMPILE_TIMEOUT}s")

        if result.returncode != 0:
            raise ExecutionError(
                f"Compilation failed:\n{result.stderr}\n\n"
                f"Command: {' '.join(compile_cmd)}"
            )

        # Run
        try:
            result = subprocess.run(
                [str(binary_path)],
                capture_output=True,
                text=True,
                timeout=EXECUTE_TIMEOUT,
                cwd=str(self.build_dir),
            )
        except subprocess.TimeoutExpired:
            raise ExecutionError(
                f"Execution timed out after {EXECUTE_TIMEOUT}s "
                f"(possible infinite loop)"
            )

        if result.returncode != 0:
            raise ExecutionError(
                f"Runtime error (exit code {result.returncode}):\n"
                f"stderr: {result.stderr}\n"
                f"stdout: {result.stdout[:500]}"
            )

        return result.stdout

    def compile_only(self, instrumented_code: str) -> Tuple[bool, str]:
        """
        Compile without running. Returns (success, error_message).
        Useful for validation before execution.
        """
        source_path = self.build_dir / "check.cpp"
        binary_path = self.build_dir / "check"

        source_path.write_text(instrumented_code)

        compile_cmd = [
            CXX,
            *CXX_FLAGS,
            f"-I{TRACKING_DIR.parent}",
            str(source_path),
            "-o", str(binary_path),
        ]

        try:
            result = subprocess.run(
                compile_cmd,
                capture_output=True,
                text=True,
                timeout=COMPILE_TIMEOUT,
            )
            if result.returncode == 0:
                return True, ""
            return False, result.stderr
        except Exception as e:
            return False, str(e)
