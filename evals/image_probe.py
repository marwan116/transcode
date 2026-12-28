"""Rules every service image must meet, checked from inside the image.

Usage: docker run --rm -i --entrypoint python IMAGE -I - SERVICE TARGET < evals/image_probe.py
Exits non-zero and names each broken rule on stderr. Runs on the image's Python, so stdlib only.
"""

import importlib
import os
import shutil
import sys

SITE_PACKAGES = "/app/.venv/lib/python3.12/site-packages/"
ABSENT_PATHS = ("/app/libs", "/app/services", "/app/uv.lock")


def problems(service: str, target: str) -> list[str]:
    """Return one line per broken rule; empty when the image is fine."""
    found = []
    module = importlib.import_module(f"{service}.app")
    if not (module.__file__ or "").startswith(SITE_PACKAGES):
        found.append(f"{service} loads from {module.__file__}, not site-packages")
    found += [f"{path} is in the runtime image" for path in ABSENT_PATHS if os.path.exists(path)]
    if shutil.which("uv"):
        found.append("uv is in the runtime image")
    has_ffmpeg = shutil.which("ffmpeg") is not None
    if has_ffmpeg != (target == "media-final"):
        found.append(f"ffmpeg present={has_ffmpeg} in a {target} image")
    if os.getuid() != 1000:
        found.append(f"runs as uid {os.getuid()}, not 1000")
    if os.environ.get("APP") != service:
        found.append(f"APP={os.environ.get('APP')!r}, not {service!r}")
    return found


if __name__ == "__main__":
    service, target = sys.argv[1], sys.argv[2]
    broken = problems(service, target)
    for line in broken:
        print(f"image rule broken: {line}", file=sys.stderr)
    print(f"{service} ({target}): {'FAIL' if broken else 'ok'}")
    sys.exit(1 if broken else 0)
