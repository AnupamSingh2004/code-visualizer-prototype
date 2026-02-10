"""
Multi-Language Executor

Compiles/runs instrumented code in C++, Python, or Java.
Captures stdout containing JSON frames between markers.
"""
import subprocess
import shutil
from pathlib import Path
from typing import Tuple

from engine.config import (
    CXX, CXX_FLAGS, COMPILE_TIMEOUT, EXECUTE_TIMEOUT,
    BUILD_DIR, TRACKING_DIR,
)


class ExecutionError(Exception):
    """Raised when compilation or execution fails."""
    pass


def detect_language(source_code: str, file_path: str | None = None) -> str:
    """
    Detect the programming language from file extension or code content.

    Returns: "cpp", "python", or "java"
    """
    if file_path:
        ext = Path(file_path).suffix.lower()
        ext_map = {
            ".cpp": "cpp", ".cc": "cpp", ".cxx": "cpp", ".c": "cpp", ".h": "cpp",
            ".py": "python",
            ".java": "java",
        }
        if ext in ext_map:
            return ext_map[ext]

    # Content-based detection
    if "#include" in source_code or "int main(" in source_code:
        return "cpp"
    if "public static void main" in source_code or "class " in source_code and ";" in source_code:
        return "java"
    if "def " in source_code or "import " in source_code or "print(" in source_code:
        return "python"

    return "cpp"  # default


class MultiExecutor:
    """Execute instrumented code in any supported language."""

    def __init__(self):
        self.build_dir = BUILD_DIR
        self.build_dir.mkdir(exist_ok=True)
        self.tracking_dir = TRACKING_DIR

    def execute(self, instrumented_code: str, language: str) -> str:
        """
        Execute instrumented code and return stdout.

        Args:
            instrumented_code: The instrumented source code
            language: "cpp", "python", or "java"

        Returns:
            Raw stdout string containing JSON frames between markers.

        Raises:
            ExecutionError: on compile or runtime failure.
        """
        if language == "cpp":
            return self._execute_cpp(instrumented_code)
        elif language == "python":
            return self._execute_python(instrumented_code)
        elif language == "java":
            return self._execute_java(instrumented_code)
        else:
            raise ExecutionError(f"Unsupported language: {language}")

    def validate(self, instrumented_code: str, language: str) -> Tuple[bool, str]:
        """
        Validate instrumented code (compile check for compiled languages,
        syntax check for interpreted). Returns (success, error_message).
        """
        if language == "cpp":
            return self._validate_cpp(instrumented_code)
        elif language == "python":
            return self._validate_python(instrumented_code)
        elif language == "java":
            return self._validate_java(instrumented_code)
        return True, ""

    # ─── C++ ────────────────────────────────────────────

    def _execute_cpp(self, code: str) -> str:
        source_path = self.build_dir / "instrumented.cpp"
        binary_path = self.build_dir / "instrumented"

        source_path.write_text(code)

        # Compile
        compile_cmd = [
            CXX, *CXX_FLAGS,
            f"-I{TRACKING_DIR.parent}",
            str(source_path),
            "-o", str(binary_path),
        ]

        try:
            result = subprocess.run(
                compile_cmd, capture_output=True, text=True,
                timeout=COMPILE_TIMEOUT, cwd=str(self.build_dir),
            )
        except subprocess.TimeoutExpired:
            raise ExecutionError(f"C++ compilation timed out after {COMPILE_TIMEOUT}s")

        if result.returncode != 0:
            raise ExecutionError(f"C++ compilation failed:\n{result.stderr}")

        # Run
        try:
            result = subprocess.run(
                [str(binary_path)], capture_output=True, text=True,
                timeout=EXECUTE_TIMEOUT, cwd=str(self.build_dir),
            )
        except subprocess.TimeoutExpired:
            raise ExecutionError(f"C++ execution timed out after {EXECUTE_TIMEOUT}s")

        if result.returncode != 0:
            raise ExecutionError(
                f"C++ runtime error (exit {result.returncode}):\n"
                f"stderr: {result.stderr}\nstdout: {result.stdout[:500]}"
            )
        return result.stdout

    def _validate_cpp(self, code: str) -> Tuple[bool, str]:
        source_path = self.build_dir / "check.cpp"
        binary_path = self.build_dir / "check"

        source_path.write_text(code)

        compile_cmd = [
            CXX, *CXX_FLAGS,
            f"-I{TRACKING_DIR.parent}",
            str(source_path),
            "-o", str(binary_path),
        ]

        try:
            result = subprocess.run(
                compile_cmd, capture_output=True, text=True,
                timeout=COMPILE_TIMEOUT,
            )
            return (result.returncode == 0, result.stderr)
        except Exception as e:
            return (False, str(e))

    # ─── Python ─────────────────────────────────────────

    def _execute_python(self, code: str) -> str:
        script_path = self.build_dir / "instrumented.py"
        script_path.write_text(code)

        # Use the Python executable from the current environment
        import sys
        python_exe = sys.executable

        try:
            result = subprocess.run(
                [python_exe, str(script_path)],
                capture_output=True, text=True,
                timeout=EXECUTE_TIMEOUT,
                cwd=str(self.build_dir),
                env=self._python_env(),
            )
        except subprocess.TimeoutExpired:
            raise ExecutionError(f"Python execution timed out after {EXECUTE_TIMEOUT}s")

        if result.returncode != 0:
            raise ExecutionError(
                f"Python runtime error (exit {result.returncode}):\n"
                f"stderr: {result.stderr}\nstdout: {result.stdout[:500]}"
            )
        return result.stdout

    def _validate_python(self, code: str) -> Tuple[bool, str]:
        """Check Python syntax using py_compile."""
        script_path = self.build_dir / "check.py"
        script_path.write_text(code)

        import sys
        python_exe = sys.executable

        try:
            result = subprocess.run(
                [python_exe, "-m", "py_compile", str(script_path)],
                capture_output=True, text=True,
                timeout=COMPILE_TIMEOUT,
            )
            return (result.returncode == 0, result.stderr)
        except Exception as e:
            return (False, str(e))

    def _python_env(self) -> dict:
        """Build environment for Python subprocess with tracker on path."""
        import os
        env = os.environ.copy()
        # Add tracking dir to PYTHONPATH so `from tracker import *` works
        python_path = str(self.tracking_dir)
        if "PYTHONPATH" in env:
            env["PYTHONPATH"] = python_path + ":" + env["PYTHONPATH"]
        else:
            env["PYTHONPATH"] = python_path
        return env

    # ─── Java ───────────────────────────────────────────

    def _execute_java(self, code: str) -> str:
        # Extract the public class name from the code
        class_name = self._extract_java_class(code)
        source_path = self.build_dir / f"{class_name}.java"
        source_path.write_text(code)

        # Copy Tracker.java to build dir
        tracker_src = self.tracking_dir / "Tracker.java"
        tracker_dest = self.build_dir / "Tracker.java"
        if tracker_src.exists():
            shutil.copy2(tracker_src, tracker_dest)

        # Find javac and java
        javac = shutil.which("javac")
        java = shutil.which("java")
        if not javac or not java:
            raise ExecutionError("Java not found. Install JDK to run Java code.")

        # Compile (both Tracker and user code)
        java_files = [str(tracker_dest), str(source_path)]
        compile_cmd = [javac, *java_files]

        try:
            result = subprocess.run(
                compile_cmd, capture_output=True, text=True,
                timeout=COMPILE_TIMEOUT, cwd=str(self.build_dir),
            )
        except subprocess.TimeoutExpired:
            raise ExecutionError(f"Java compilation timed out after {COMPILE_TIMEOUT}s")

        if result.returncode != 0:
            raise ExecutionError(f"Java compilation failed:\n{result.stderr}")

        # Run
        try:
            result = subprocess.run(
                [java, "-cp", str(self.build_dir), class_name],
                capture_output=True, text=True,
                timeout=EXECUTE_TIMEOUT, cwd=str(self.build_dir),
            )
        except subprocess.TimeoutExpired:
            raise ExecutionError(f"Java execution timed out after {EXECUTE_TIMEOUT}s")

        if result.returncode != 0:
            raise ExecutionError(
                f"Java runtime error (exit {result.returncode}):\n"
                f"stderr: {result.stderr}\nstdout: {result.stdout[:500]}"
            )
        return result.stdout

    def _validate_java(self, code: str) -> Tuple[bool, str]:
        class_name = self._extract_java_class(code)
        source_path = self.build_dir / f"{class_name}.java"
        source_path.write_text(code)

        tracker_src = self.tracking_dir / "Tracker.java"
        tracker_dest = self.build_dir / "Tracker.java"
        if tracker_src.exists():
            shutil.copy2(tracker_src, tracker_dest)

        javac = shutil.which("javac")
        if not javac:
            return (False, "javac not found")

        java_files = [str(tracker_dest), str(source_path)]
        try:
            result = subprocess.run(
                [javac, *java_files],
                capture_output=True, text=True,
                timeout=COMPILE_TIMEOUT, cwd=str(self.build_dir),
            )
            return (result.returncode == 0, result.stderr)
        except Exception as e:
            return (False, str(e))

    def _extract_java_class(self, code: str) -> str:
        """Extract the public class name from Java source."""
        import re
        match = re.search(r'public\s+class\s+(\w+)', code)
        if match:
            return match.group(1)
        # Fallback: look for any class
        match = re.search(r'class\s+(\w+)', code)
        if match and match.group(1) != "Tracker":
            return match.group(1)
        return "Main"
