"""Run the JavaScript unit tests in tests/js/ with Node's built-in test runner.

They cover the code that can be loaded without a browser: the paper-side relay
(_extensions/4dpaper/assets/relay.js) and the dashboard's pure modules.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

JS_TESTS = Path(__file__).resolve().parent / "js"


def test_node_unit_tests_pass():
    node = shutil.which("node")
    assert node, "node (18 or newer) is required to run the JavaScript unit tests in tests/js/"
    test_files = sorted(str(path) for path in JS_TESTS.glob("*.test.js"))
    assert test_files, f"no *.test.js files in {JS_TESTS}"

    result = subprocess.run(
        [node, "--test", *test_files], capture_output=True, text=True, timeout=120,
    )

    assert result.returncode == 0, f"{result.stdout}\n{result.stderr}"
    # A run that executed nothing also exits 0.
    assert "\n# pass 0\n" not in result.stdout and "ℹ pass 0\n" not in result.stdout, result.stdout
