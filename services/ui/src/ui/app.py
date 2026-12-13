"""Serves the web UI: the static files in static/, and /config.js built from the environment.

The config is public by design: the gateway URL and the Firebase web config
(API key, auth domain, project ID). No secrets reach the browser.

Run with: uvicorn ui.app:create_app --factory
          (needs GATEWAY_URL, FIREBASE_API_KEY, FIREBASE_AUTH_DOMAIN, FIREBASE_PROJECT_ID).
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Self

from fastapi import FastAPI, Response
from fastapi.staticfiles import StaticFiles

from adapters.env import required_env

STATIC = Path(__file__).parent / "static"


class RevalidatedFiles(StaticFiles):
    """Static files the browser checks before each reuse, so a redeploy never mixes a new
    page with an old script. The ETag keeps an unchanged file to a 304."""

    def file_response(self, *args, **kwargs) -> Response:
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


@dataclass(frozen=True)
class UiConfig:
    gateway_url: str
    firebase_api_key: str
    firebase_auth_domain: str
    firebase_project_id: str

    @classmethod
    def from_env(cls) -> Self:
        return cls(
            gateway_url=required_env("GATEWAY_URL"),
            firebase_api_key=required_env("FIREBASE_API_KEY"),
            firebase_auth_domain=required_env("FIREBASE_AUTH_DOMAIN"),
            firebase_project_id=required_env("FIREBASE_PROJECT_ID"),
        )

    def to_js(self) -> str:
        """The body of /config.js."""
        config = {
            "gatewayUrl": self.gateway_url,
            "firebase": {
                "apiKey": self.firebase_api_key,
                "authDomain": self.firebase_auth_domain,
                "projectId": self.firebase_project_id,
            },
        }
        return f"window.TRANSCODE_CONFIG = {json.dumps(config)};\n"


def create_app(config: UiConfig | None = None) -> FastAPI:
    """Build the app. Without a config, read it from the environment."""
    script = (config or UiConfig.from_env()).to_js()
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/config.js")
    def config_js() -> Response:
        # A redeploy can change the config, so browsers must not keep an old copy.
        return Response(script, media_type="text/javascript", headers={"Cache-Control": "no-store"})

    app.mount("/", RevalidatedFiles(directory=STATIC, html=True), name="static")
    return app
