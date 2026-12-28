"""Services whose image a change affects, read from the workspace's own dependency graph.

Usage: uv run python scripts/affected.py BASE_SHA HEAD_SHA [--json]
Prints the affected services in deploy order (consumers first): space-separated, or as a JSON
list for a GitHub Actions matrix. A BASE_SHA of all zeros (a new branch) means every service.

Rules (docs/stages/05-delivery/images.md):
  services/<s>/**                              -> s
  libs/<lib>/**                                -> every service that depends on <lib>, directly or not
  uv.lock, pyproject.toml, Dockerfile,
  .dockerignore, cloudbuild.yaml               -> every service
  anything else (docs, evals, infra, scripts)  -> none
"""

import json
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Consumers before producers, so a new message is only sent once its readers can parse it.
SERVICES = ("finalizer", "worker", "splitter", "api", "ui")
PREFIX = "transcode-"
BUILD_INPUTS = {"uv.lock", "pyproject.toml", "Dockerfile", ".dockerignore", "cloudbuild.yaml"}


def member_dependencies(root: Path = ROOT) -> dict[str, set[str]]:
    """Map each member's short name (api, adapters, …) to the members it lists directly."""
    graph = {}
    for pyproject in [*root.glob("libs/*/pyproject.toml"), *root.glob("services/*/pyproject.toml")]:
        project = tomllib.loads(pyproject.read_text())["project"]
        names = (requirement_name(dep) for dep in project.get("dependencies", []))
        graph[project["name"].removeprefix(PREFIX)] = {
            name.removeprefix(PREFIX) for name in names if name.startswith(PREFIX)
        }
    return graph


def requirement_name(requirement: str) -> str:
    """The distribution name of a requirement such as 'fastapi>=0.115' or 'pkg[extra]'."""
    for i, char in enumerate(requirement):
        if not (char.isalnum() or char in "-_."):
            return requirement[:i]
    return requirement


def closure(member: str, graph: dict[str, set[str]]) -> set[str]:
    """The member and everything it depends on, directly or not."""
    seen, todo = set(), [member]
    while todo:
        name = todo.pop()
        if name not in seen:
            seen.add(name)
            todo.extend(graph.get(name, ()))
    return seen


def affected(paths: list[str], graph: dict[str, set[str]]) -> list[str]:
    """Services to rebuild for these changed paths, in deploy order."""
    touched = set()
    for path in paths:
        parts = path.split("/")
        if path in BUILD_INPUTS:
            return list(SERVICES)
        if len(parts) > 2 and parts[0] in ("libs", "services"):
            touched.add(parts[1])
    return [s for s in SERVICES if closure(s, graph) & touched]


def changed_paths(base: str, head: str) -> list[str]:
    """Paths that differ between two commits; a root build input when there is no base."""
    if set(base) == {"0"}:
        return ["uv.lock"]
    out = subprocess.run(
        ["git", "diff", "--name-only", base, head], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout
    return out.split()


if __name__ == "__main__":
    services = affected(changed_paths(sys.argv[1], sys.argv[2]), member_dependencies())
    print(json.dumps(services) if "--json" in sys.argv[3:] else " ".join(services))
