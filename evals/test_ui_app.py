"""UI server: the static app plus /config.js built from its environment.

The browser logic itself is tested with node (evals/ui/*.test.mjs); the last test
here checks, through node, that the UI has a label for every job status.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from contracts.status import JobStatus
from ui.app import UiConfig, create_app

CONFIG = UiConfig(
    gateway_url="https://transcode-gw.example.gateway.dev",
    firebase_api_key="AIza-test",
    firebase_auth_domain="p.firebaseapp.com",
    firebase_project_id="p",
)
LOGIC = Path(__file__).resolve().parents[1] / "services/ui/src/ui/static/logic.js"


@pytest.fixture
def client():
    return TestClient(create_app(CONFIG))


def test_root_serves_the_app_page(client):
    """The page loads the config before the app script, so the app can read it."""
    response = client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    page = response.text
    assert page.index('src="/config.js"') < page.index('src="/app.js"')


def test_config_js_holds_the_environment(client):
    """/config.js sets window.TRANSCODE_CONFIG to the gateway URL and the Firebase web config."""
    response = client.get("/config.js")

    assert response.headers["content-type"].startswith("text/javascript")
    prefix = "window.TRANSCODE_CONFIG = "
    assert response.text.startswith(prefix)
    config = json.loads(response.text.removeprefix(prefix).rstrip().rstrip(";"))
    assert config == {
        "gatewayUrl": CONFIG.gateway_url,
        "firebase": {"apiKey": "AIza-test", "authDomain": "p.firebaseapp.com", "projectId": "p"},
    }


def test_static_files_are_served(client):
    for name in ("app.js", "logic.js", "style.css"):
        assert client.get(f"/{name}").status_code == 200, name


def test_config_is_not_cached(client):
    """A redeploy can change the config, so browsers must not keep an old one."""
    assert client.get("/config.js").headers["cache-control"] == "no-store"


def test_app_files_are_revalidated_on_every_load(client):
    """A browser must check each app file before reusing it, so a redeploy can't mix a new
    page with an old script. An unchanged file then costs only a 304."""
    for name in ("", "index.html", "app.js", "logic.js", "style.css"):
        response = client.get(f"/{name}")

        again = client.get(f"/{name}", headers={"If-None-Match": response.headers["etag"]})

        assert response.headers["cache-control"] == "no-cache", name
        assert again.status_code == 304, name


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_every_job_status_has_a_label():
    """The UI's label table covers exactly the statuses in contracts.status."""
    script = f"import('{LOGIC.as_uri()}').then(m => console.log(JSON.stringify(Object.keys(m.STATUS_LABELS))))"
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout

    assert set(json.loads(out)) == {s.value for s in JobStatus}
