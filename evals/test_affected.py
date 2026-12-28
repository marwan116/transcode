"""L8: changed paths map to the services whose images must be rebuilt."""

import pytest

from affected import SERVICES, affected, member_dependencies

ALL = list(SERVICES)
ALL_BUT_UI = [s for s in SERVICES if s != "ui"]


@pytest.fixture(scope="module")
def graph() -> dict[str, set[str]]:
    """The real workspace graph, read from the member pyproject.toml files.

    contracts ◄── adapters ◄── ui
        ▲            ▲
        └────────────┴──── api, splitter, worker, finalizer
    """
    return member_dependencies()


@pytest.mark.parametrize(
    ("paths", "expected"),
    [
        (["services/ui/src/ui/static/app.js"], ["ui"]),
        (["services/worker/src/worker/transcode.py"], ["worker"]),
        (["services/api/pyproject.toml", "services/ui/SPEC.md"], ["api", "ui"]),
        (["libs/adapters/src/adapters/store.py"], ALL),
        # ui reaches contracts only through adapters, which is enough to rebuild it.
        (["libs/contracts/src/contracts/messages.py"], ALL),
        (["uv.lock"], ALL),
        (["pyproject.toml"], ALL),
        (["Dockerfile"], ALL),
        (["cloudbuild.yaml"], ALL),
        (["docs/stages/05-delivery.md", "evals/test_split.py", "infra/api.tf", "scripts/upload.py"], []),
    ],
)
def test_changed_paths_map_to_services(paths: list[str], expected: list[str], graph):
    """Each changed path rebuilds exactly the services that ship it, in deploy order."""
    assert affected(paths, graph) == expected


def test_contracts_change_skips_a_service_that_does_not_depend_on_it():
    """A lib change leaves out a service whose dependency closure doesn't contain the lib."""
    graph = {"contracts": set(), "adapters": set(), "api": {"adapters", "contracts"}, "ui": {"adapters"}}

    assert affected(["libs/contracts/src/contracts/job.py"], graph) == ["api"]


def test_graph_matches_declared_dependencies(graph):
    """The graph holds the workspace members each package lists, and nothing third-party."""
    assert graph["contracts"] == set()
    assert graph["adapters"] == {"contracts"}
    assert graph["ui"] == {"adapters"}
    for service in ALL_BUT_UI:
        assert graph[service] == {"adapters", "contracts"}
