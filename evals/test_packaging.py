"""L8: each service imports when only its own package and its dependencies are installed."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SERVICES = ["api", "ui", "splitter", "worker", "finalizer"]


@pytest.mark.skipif(shutil.which("uv") is None, reason="needs uv on PATH")
@pytest.mark.parametrize("service", SERVICES)
def test_service_imports_with_only_its_package(service: str, tmp_path: Path):
    """A fresh venv synced for one service, without dev tools, imports that service's app.

    It fails when a member imports a package it does not declare.
    """
    # A separate venv, so the shared .venv used by this test run is left alone.
    env = {**os.environ, "UV_PROJECT_ENVIRONMENT": str(tmp_path / "venv")}
    sync = ["uv", "sync", "--locked", "--no-dev", "--no-editable", "--package", f"transcode-{service}"]

    subprocess.run(sync, cwd=ROOT, env=env, check=True, capture_output=True)
    result = subprocess.run(
        [str(tmp_path / "venv/bin/python"), "-I", "-c", f"import {service}.app"],
        cwd=tmp_path, capture_output=True, text=True,
    )

    assert result.returncode == 0, result.stderr
