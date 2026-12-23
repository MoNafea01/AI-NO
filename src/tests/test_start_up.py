"""The window waits for the server to start, so it must not load what only some requests need."""

import subprocess
import sys

HEAVY = {"joblib", "numpy", "pandas", "scipy", "sklearn", "torch"}


def test_the_api_starts_without_the_heavy_libraries():
    code = f"import sys, app.main; print(sorted({HEAVY} & sys.modules.keys()))"
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert run.stdout.splitlines()[-1] == "[]"
