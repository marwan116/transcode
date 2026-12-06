"""Build the visual artifact pages: one overview and one page per component.

Diagrams are inline SVG drawn here. The state machine is drawn from
contracts.status.TRANSITIONS, so it cannot drift from the code. Eval status
comes from a live pytest run. Component links come from docs/visuals/urls.json,
which holds the published artifact URLs.

Usage: python docs/visuals/build.py   (writes docs/visuals/out/*.html)
"""

import html
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs/visuals/out"
URLS_FILE = ROOT / "docs/visuals/urls.json"

sys.path.insert(0, str(ROOT / "libs/contracts/src"))
from contracts.presets import RENDITIONS  # noqa: E402
from contracts.status import TRANSITIONS, JobStatus  # noqa: E402

esc = html.escape

# ---------------------------------------------------------------- page chrome

CSS = """
:root { color-scheme: light dark; --fg:#1d1d1f; --muted:#6e6e73; --line:#d2d2d7; --card:#f5f5f7;
        --ok:#1a7f37; --bad:#cf222e; --warn:#9a6700; --accent:#0969da; --plan:#8c959f; }
@media (prefers-color-scheme: dark) {
  :root { --fg:#f5f5f7; --muted:#a1a1a6; --line:#3a3a3c; --card:#1c1c1e; --ok:#3fb950; --bad:#f85149;
          --warn:#d29922; --accent:#58a6ff; --plan:#8b949e; }
}
* { box-sizing: border-box; }
body { margin:0; font: 15px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; color:var(--fg); }
main { max-width: 960px; margin: 0 auto; padding: 28px 20px 64px; }
h1 { font-size: 28px; margin: 0 0 4px; }
h2 { font-size: 18px; margin: 34px 0 10px; }
p.lede { color: var(--muted); margin: 0 0 14px; font-size: 16px; }
a { color: var(--accent); text-decoration: none; } a:hover { text-decoration: underline; }
code { font: 12.5px ui-monospace, SFMono-Regular, Menlo, monospace; background: var(--card); padding: 1px 5px; border-radius: 4px; }
.nav { font-size: 13px; color: var(--muted); margin-bottom: 14px; }
.chip { display:inline-block; font-size: 11.5px; font-weight: 600; padding: 2px 9px; border-radius: 999px;
        border: 1px solid currentColor; white-space: nowrap; margin-right: 4px; }
.c-ok { color: var(--ok); } .c-bad { color: var(--bad); } .c-warn { color: var(--warn); } .c-plan { color: var(--plan); }
.c-info { color: var(--accent); }
figure { margin: 14px 0 22px; }
figure svg { width: 100%; height: auto; display: block; color: var(--fg); }
figcaption { color: var(--muted); font-size: 13.5px; margin-top: 8px; }
.box { fill: var(--card); stroke: currentColor; stroke-width: 1.2; }
.box.hl { stroke: var(--accent); stroke-width: 2.4; fill: color-mix(in srgb, var(--accent) 16%, var(--card)); }
.box.infra { stroke: var(--muted); stroke-dasharray: 4 3; }
.box.term { stroke-width: 3; }
.box.bad { stroke: var(--bad); }
.edge { stroke: currentColor; stroke-width: 1.4; fill: none; }
.edge.hl { stroke: var(--accent); stroke-width: 2.4; }
.edge.dash { stroke-dasharray: 5 4; }
.dim { opacity: .28; }
.life { stroke: var(--muted); stroke-dasharray: 3 4; stroke-width: 1; }
.msg { stroke: currentColor; stroke-width: 1.4; fill: none; }
.msg.resp { stroke-dasharray: 5 4; stroke: var(--muted); }
.t1 { font: 600 13px -apple-system, Segoe UI, Helvetica, Arial, sans-serif; fill: currentColor; }
.t2 { font: 11px -apple-system, Segoe UI, Helvetica, Arial, sans-serif; fill: var(--muted); }
.tl { font: 11.5px -apple-system, Segoe UI, Helvetica, Arial, sans-serif; fill: currentColor; }
.tm { font: 11px -apple-system, Segoe UI, Helvetica, Arial, sans-serif; fill: var(--muted); }
.step { fill: var(--card); stroke: currentColor; stroke-width: 1.2; }
.step.on { fill: var(--accent); stroke: var(--accent); }
.step.done { stroke: var(--ok); }
.bar { fill: var(--line); } .bar-fill { fill: var(--accent); }
.grid { display:grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 12px; margin: 10px 0 4px; }
.card { border: 1px solid var(--line); border-radius: 10px; padding: 12px 14px; text-decoration: none; color: var(--fg); display:block; }
.card:hover { border-color: var(--accent); text-decoration: none; }
.card b { display:block; font-size: 15px; margin-bottom: 2px; }
.card p { margin: 6px 0 0; color: var(--muted); font-size: 13.5px; }
table { border-collapse: collapse; width: 100%; font-size: 13.5px; margin: 6px 0 14px; }
th, td { border-bottom: 1px solid var(--line); padding: 7px 9px; text-align: left; vertical-align: top; }
th { color: var(--muted); font-weight: 600; font-size: 12px; text-transform: uppercase; letter-spacing: .03em; }
.iface { border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; margin-bottom: 8px; }
.iface .kind { font-size: 11px; color: var(--muted); text-transform: uppercase; letter-spacing: .05em; }
.iface .name { font: 600 13.5px ui-monospace, SFMono-Regular, Menlo, monospace; margin: 2px 0; }
.iface .desc { font-size: 13.5px; color: var(--muted); }
h2.sub { font-size: 15px; margin: 22px 0 6px; color: var(--muted); text-transform: uppercase; letter-spacing: .04em; }
.foot { margin-top: 36px; color: var(--muted); font-size: 12.5px; border-top: 1px solid var(--line); padding-top: 10px; }
"""

STATUS_CLASS = {
    "implemented": "c-ok", "logic implemented": "c-ok", "config draft": "c-warn",
    "scaffold": "c-warn", "spec only": "c-plan", "planned": "c-plan", "passed": "c-ok",
    "failed": "c-bad", "error": "c-bad", "skipped": "c-warn", "design": "c-warn", "done": "c-ok",
}


def chip(label: str) -> str:
    return f'<span class="chip {STATUS_CLASS.get(label, "c-info")}">{esc(label)}</span>'


def page(title: str, lede: str, nav: str, body: str, source: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<style>{CSS}</style></head>
<body><main>
<div class="nav">{nav}</div>
<h1>{esc(title)}</h1>
<p class="lede">{esc(lede)}</p>
{body}
<p class="foot">Generated from <code>{esc(source)}</code> by <code>docs/visuals/build.py</code>. Eval results come from a live pytest run.</p>
</main></body></html>"""


# ---------------------------------------------------------------- SVG helpers

_uid = 0


def _next_id(prefix: str) -> str:
    global _uid
    _uid += 1
    return f"{prefix}{_uid}"


def _arrow_defs(marker_id: str) -> str:
    return (
        f'<defs><marker id="{marker_id}" viewBox="0 0 10 10" refX="9" refY="5" '
        'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
        '<path d="M0,0 L10,5 L0,10 z" fill="currentColor"/></marker></defs>'
    )


def _figure(svg: str, caption: str) -> str:
    return f"<figure>{svg}<figcaption>{esc(caption)}</figcaption></figure>"


# ---------------------------------------------------------------- system map

NODE_W, NODE_H = 150, 56
NODES = {
    "auth":         dict(t="Firebase Auth", s="Google sign-in", x=30,  y=30,  comp="infra"),
    "ui":           dict(t="UI",            s="Firebase Hosting", x=30,  y=140, comp="ui"),
    "gateway":      dict(t="Gateway",       s="API Gateway · JWT", x=230, y=140, comp="gateway"),
    "api":          dict(t="API",           s="Cloud Run · private", x=430, y=140, comp="api"),
    "firestore":    dict(t="Firestore",     s="jobs · limits", x=630, y=140, comp="infra"),
    "gcs_raw":      dict(t="GCS raw",       s="source.mp4", x=30,  y=270, comp="infra"),
    "splitter":     dict(t="Splitter",      s="Cloud Run", x=230, y=270, comp="splitter"),
    "pubsub_tasks": dict(t="Pub/Sub",       s="transcode-tasks", x=430, y=270, comp="infra"),
    "worker":       dict(t="Worker × N",    s="Cloud Run", x=630, y=270, comp="worker"),
    "gcs_work":     dict(t="GCS work",      s="segments · outputs", x=830, y=270, comp="infra"),
    "finalizer":    dict(t="Finalizer",     s="Cloud Run", x=430, y=400, comp="finalizer"),
    "pubsub_final": dict(t="Pub/Sub",       s="finalize-jobs", x=630, y=400, comp="infra"),
    "gcs_out":      dict(t="GCS outputs",   s="final MP4s", x=230, y=400, comp="infra"),
}
# (from, to, label, dashed)
EDGES = [
    ("auth", "ui", "sign in", False),
    ("ui", "gateway", "API", False),
    ("ui", "gcs_raw", "upload via signed policy", True),
    ("gateway", "api", "uid", False),
    ("api", "firestore", "limits", False),
    ("gcs_raw", "splitter", "event", False),
    ("splitter", "pubsub_tasks", "tasks", False),
    ("pubsub_tasks", "worker", "push", False),
    ("worker", "gcs_work", "write", False),
    ("worker", "firestore", "done counter", False),
    ("worker", "pubsub_final", "last task", False),
    ("pubsub_final", "finalizer", "push", False),
    ("finalizer", "gcs_out", "concat", False),
]
MAP_COMPONENTS = {"ui", "gateway", "api", "splitter", "worker", "finalizer"}


def _edge_points(a: dict, b: dict) -> tuple[float, float, float, float]:
    if a["y"] == b["y"]:
        cy = a["y"] + NODE_H / 2
        if b["x"] > a["x"]:
            return a["x"] + NODE_W, cy, b["x"], cy
        return a["x"], cy, b["x"] + NODE_W, cy
    cx = a["x"] + NODE_W / 2
    if b["y"] > a["y"]:
        return cx, a["y"] + NODE_H, cx, b["y"]
    return cx, a["y"], cx, b["y"] + NODE_H


def system_map(highlight: frozenset = frozenset(), links: dict | None = None, caption: str = "") -> str:
    """Draw the whole system; nodes of the highlighted components stay bright and their neighbours stay readable."""
    links = links or {}
    related = set(highlight)
    for a, b, _, _ in EDGES:
        if NODES[a]["comp"] in highlight or NODES[b]["comp"] in highlight:
            related.update({a, b})
    marker = _next_id("arrM")
    parts = [_arrow_defs(marker)]
    for a, b, label, dashed in EDGES:
        na, nb = NODES[a], NODES[b]
        x1, y1, x2, y2 = _edge_points(na, nb)
        hot = na["comp"] in highlight or nb["comp"] in highlight
        cls = "edge" + (" hl" if hot else "") + (" dash" if dashed else "")
        dim = "" if (a in related and b in related) or not highlight else " dim"
        parts.append(
            f'<g class="{dim.strip()}"><line class="{cls}" x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" '
            f'marker-end="url(#{marker})"/>'
        )
        if y1 == y2:
            parts.append(f'<text class="tm" x="{(x1 + x2) / 2}" y="{y1 - 30}" text-anchor="middle">{esc(label)}</text>')
        else:
            parts.append(f'<text class="tm" x="{x1 + 8}" y="{(y1 + y2) / 2 + 4}">{esc(label)}</text>')
        parts.append("</g>")
    for key, n in NODES.items():
        hot = key in highlight or n["comp"] in highlight
        cls = "box" + (" hl" if hot else "") + (" infra" if n["comp"] == "infra" else "")
        dim = "" if (key in related or not highlight) else " dim"
        body = (
            f'<rect class="{cls}" x="{n["x"]}" y="{n["y"]}" width="{NODE_W}" height="{NODE_H}" rx="8"/>'
            f'<text class="t1" x="{n["x"] + NODE_W / 2}" y="{n["y"] + 24}" text-anchor="middle">{esc(n["t"])}</text>'
            f'<text class="t2" x="{n["x"] + NODE_W / 2}" y="{n["y"] + 41}" text-anchor="middle">{esc(n["s"])}</text>'
        )
        href = links.get(n["comp"]) if n["comp"] in MAP_COMPONENTS else None
        if href:
            body = f'<a href="{esc(href)}">{body}</a>'
        parts.append(f'<g class="{dim.strip()}">{body}</g>')
    label = esc(caption or "System map")
    svg = (
        f'<svg viewBox="0 0 1000 480" role="img" aria-label="{label}">' + "".join(parts) + "</svg>"
    )
    return svg


# ---------------------------------------------------------------- sequences

def sequence(participants: list[str], steps: list[tuple[str, str, str, str]], caption: str) -> str:
    """Draw lifelines and messages. A step is (from, to, label, kind); kind is req, resp or self."""
    n = len(participants)
    width = 1000
    gap = (width - 180) / (n - 1)
    xs = {p: 90 + i * gap for i, p in enumerate(participants)}
    top = 52
    row = 44
    height = top + 30 + row * len(steps) + 20
    marker = _next_id("arrS")
    parts = [_arrow_defs(marker)]
    for p in participants:
        x = xs[p]
        parts.append(f'<rect class="box" x="{x - 78}" y="8" width="156" height="34" rx="7"/>')
        parts.append(f'<text class="t1" x="{x}" y="30" text-anchor="middle">{esc(p)}</text>')
        parts.append(f'<line class="life" x1="{x}" y1="42" x2="{x}" y2="{height - 8}"/>')
    for k, (src, dst, label, kind) in enumerate(steps):
        y = top + 30 + row * k
        if src == dst:
            box_w = min(170, 8 * len(label) + 14)
            # A self-step on the last lifeline is drawn to its left, so it stays inside the viewBox.
            bx = xs[src] + 6 if xs[src] + 6 + box_w <= width else xs[src] - 6 - box_w
            parts.append(
                f'<rect class="step" x="{bx}" y="{y - 12}" width="{box_w}" height="22" rx="5"/>'
                f'<text class="tl" x="{bx + 7}" y="{y + 3}">{esc(label)}</text>'
            )
            continue
        cls = "msg resp" if kind == "resp" else "msg"
        x1, x2 = xs[src], xs[dst]
        parts.append(
            f'<line class="{cls}" x1="{x1}" y1="{y}" x2="{x2}" y2="{y}" marker-end="url(#{marker})"/>'
            f'<text class="tl" x="{(x1 + x2) / 2}" y="{y - 7}" text-anchor="middle">{esc(label)}</text>'
        )
    return f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="{esc(caption)}">' + "".join(parts) + "</svg>"


# ---------------------------------------------------------------- state machine

def state_machine() -> str:
    """Draw job statuses and transitions straight from contracts.status.TRANSITIONS."""
    forward = [JobStatus.AWAITING_UPLOAD, JobStatus.SPLITTING, JobStatus.TRANSCODING,
               JobStatus.FINALIZING, JobStatus.DONE]
    box_w, box_h, y = 160, 46, 70
    pos = {s: (20 + i * 200, y) for i, s in enumerate(forward)}
    pos[JobStatus.FAILED] = (420, 230)
    terminal = {JobStatus.DONE, JobStatus.FAILED}
    marker = _next_id("arrT")
    parts = [_arrow_defs(marker)]
    for src, dsts in TRANSITIONS.items():
        for dst in sorted(dsts, key=lambda s: list(JobStatus).index(s)):
            sx, sy = pos[src]
            dx, dy = pos[dst]
            if dst == JobStatus.FAILED:
                x1, y1 = sx + box_w / 2, sy + box_h
                x2, y2 = dx + box_w / 2, dy
                parts.append(
                    f'<line class="edge dash" x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" marker-end="url(#{marker})"/>'
                )
            else:
                parts.append(
                    f'<line class="edge" x1="{sx + box_w}" y1="{sy + box_h / 2}" x2="{dx}" y2="{dy + box_h / 2}" '
                    f'marker-end="url(#{marker})"/>'
                )
    for s, (x, yy) in pos.items():
        cls = "box term" if s in terminal else "box"
        if s == JobStatus.FAILED:
            cls += " bad"
        parts.append(f'<rect class="{cls}" x="{x}" y="{yy}" width="{box_w}" height="{box_h}" rx="8"/>')
        parts.append(f'<text class="t1" x="{x + box_w / 2}" y="{yy + 28}" text-anchor="middle">{esc(s.value)}</text>')
    svg = f'<svg viewBox="0 0 1000 300" role="img" aria-label="Job state machine">' + "".join(parts) + "</svg>"
    return _figure(
        svg,
        "Job status moves one stage at a time, and any running stage can fail. DONE and FAILED are terminal, "
        "so a job can't change after either.",
    )


# ---------------------------------------------------------------- UI stepper


# ---------------------------------------------------------------- ladder

def rendition_ladder() -> str:
    """Draw each rendition as a bar scaled to its width."""
    parts = []
    for i, r in enumerate(RENDITIONS):
        y = 30 + i * 62
        bar_w = 620 * r.width / 1920
        parts.append(f'<text class="t1" x="20" y="{y + 16}">{r.name}</text>')
        parts.append(f'<rect class="box" x="110" y="{y}" width="{bar_w:.0f}" height="30" rx="5"/>')
        parts.append(
            f'<text class="tl" x="{110 + bar_w + 10:.0f}" y="{y + 19}">'
            f'{r.width}×{r.height} · {esc(r.video_bitrate)} video · {esc(r.audio_bitrate)} audio</text>'
        )
    svg = f'<svg viewBox="0 0 1000 {30 + len(RENDITIONS) * 62}" role="img" aria-label="Rendition ladder">' + "".join(parts) + "</svg>"
    return _figure(svg, "Each rendition is one output. Bars are drawn to scale by width, so the 1080p row is the widest.")


# ---------------------------------------------------------------- content

def card_list(items: list[tuple[str, str, str]]) -> str:
    out = []
    for kind, name, desc in items:
        out.append(
            f'<div class="iface"><div class="kind">{esc(kind)}</div>'
            f'<div class="name">{esc(name)}</div><div class="desc">{esc(desc)}</div></div>'
        )
    return "".join(out)


def failure_table(rows: list[tuple[str, str]]) -> str:
    trs = "".join(f"<tr><td>{esc(a)}</td><td>{esc(b)}</td></tr>" for a, b in rows)
    return f"<table><thead><tr><th>Case</th><th>Behaviour</th></tr></thead><tbody>{trs}</tbody></table>"


LAYER_STATUS = {
    "L1": "implemented", "L2": "implemented", "L3": "implemented",
    "L4": "planned", "L5": "planned", "L6": "planned", "L7": "planned",
}


def load_junit() -> list[dict]:
    """Run the eval suite and return one record per test."""
    junit = OUT / "junit.xml"
    OUT.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [str(ROOT / ".venv/bin/python"), "-m", "pytest", "-q", f"--junitxml={junit}"],
        cwd=ROOT, check=False, capture_output=True,
    )
    layers = {"test_contracts": "L1", "test_status": "L1", "test_split": "L2",
              "test_renditions": "L2", "test_pipeline": "L3",
              "test_worker_app": "L2", "test_mvp_cloud": "cloud"}
    rows = []
    for case in ET.parse(junit).iter("testcase"):
        status = "passed"
        for child in case:
            if child.tag in ("failure", "error", "skipped"):
                status = child.tag
        file = case.get("classname").split(".")[-1]
        rows.append({
            "file": file, "layer": layers.get(file, "?"), "name": case.get("name"),
            "status": status, "time": float(case.get("time") or 0),
            "doc": _docstring(file, case.get("name").split("[")[0]),
        })
    return rows


def _docstring(file: str, func: str) -> str:
    import ast
    tree = ast.parse((ROOT / "evals" / f"{file}.py").read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == func:
            return (ast.get_docstring(node) or "").strip()
    return ""


def test_chips(rows: list[dict], files: list[str]) -> str:
    picked = [r for r in rows if r["file"] in files]
    if not picked:
        return "<p>" + chip("planned") + " No tests run yet; see the eval plan.</p>"
    trs = "".join(
        f'<tr><td><code>{esc(r["name"])}</code></td><td>{esc(r["doc"])}</td>'
        f'<td>{chip(r["status"])}</td></tr>'
        for r in picked
    )
    return (
        "<table><thead><tr><th>Test</th><th>Checks</th><th>Result</th></tr></thead>"
        f"<tbody>{trs}</tbody></table>"
    )


def planned_block(items: list[tuple[str, str]]) -> str:
    rows = "".join(f"<tr><td>{esc(a)}</td><td>{esc(b)}</td><td>{chip('planned')}</td></tr>" for a, b in items)
    return (
        "<table><thead><tr><th>Layer</th><th>Checks</th><th>Status</th></tr></thead>"
        f"<tbody>{rows}</tbody></table>"
    )


def component_pages(urls: dict, overview_url: str, rows: list[dict]) -> dict[str, str]:
    """Return the HTML for each component page, keyed by component."""
    nav = f'<a href="{esc(overview_url)}">← Architecture overview</a>'
    src = "docs/stages/target/architecture.md, services/*/SPEC.md"

    def nav_links(exclude: str) -> str:
        return " · ".join(
            f'<a href="{esc(urls[k])}">{esc(title)}</a>'
            for k, title in TITLES.items() if k != exclude and k in urls
        )

    pages = {}
    for key, spec in SPECS.items():
        body = [
            f'<p>{chip(spec["status"])} {spec["status_note"]}</p>',
            _figure(system_map(frozenset({key}), urls, f"System map with {spec['title']} highlighted"),
                    spec["map_caption"]),
        ]
        body.extend(spec.get("figures", []))
        body.append('<h2 class="sub">Interfaces</h2>' + card_list(spec["interfaces"]))
        body.append('<h2 class="sub">Failure modes</h2>' + failure_table(spec["failures"]))
        if spec.get("planned"):
            body.append('<h2 class="sub">Planned evals</h2>' + planned_block(spec["planned"]))
        body.append('<h2 class="sub">Tests in this repo</h2>' + test_chips(rows, spec["test_files"]))
        body.append(f'<p class="tm">Other components: {nav_links(key)}</p>')
        pages[key] = page(TITLES[key], spec["lede"], nav, "".join(body), spec["spec_path"] + " (spec text)")
    pages["_src"] = src
    return pages


TITLES = {
    "splitter": "Splitter",
    "worker": "Worker",
    "finalizer": "Finalizer",
    "contracts": "Contracts",
}

SPECS = {
    "splitter": dict(
        title="Splitter", status="logic implemented", status_note="Cut logic is implemented and tested. The Cloud Run wrapper is not written.",
        lede="Cuts an uploaded video into segments and fans out one task per rendition and segment.",
        spec_path="services/splitter/SPEC.md",
        map_caption="Eventarc starts the splitter when the upload lands. It writes segments to work storage and publishes tasks.",
        figures=[_figure(
            sequence(["Eventarc", "Splitter", "GCS raw", "GCS work", "Pub/Sub", "Firestore"], [
                ("Eventarc", "Splitter", "object finalized", "req"),
                ("Splitter", "Firestore", "status → SPLITTING", "req"),
                ("Splitter", "GCS raw", "download source", "req"),
                ("Splitter", "Splitter", "probe: video? ≤ 60 min?", "self"),
                ("Splitter", "GCS work", "upload segments", "req"),
                ("Splitter", "Firestore", "tasks_total set, TRANSCODING", "req"),
                ("Splitter", "Pub/Sub", "one message per (rendition, segment)", "req"),
            ], "Splitting: check the source before downloading it, then cut, then fan out."),
            "Splitter sequence. A rejected file costs one probe and nothing else.")],
        interfaces=[
            ("Eventarc in", "GCS object finalized", "Filter: raw/*/source.mp4"),
            ("Storage out", "work/{job}/segments/{i}.ts", "Stream copy, cut on keyframes, 10 s target."),
            ("Pub/Sub out", "transcode-tasks", "TranscodeTask{job_id, rendition, segment_index}"),
        ],
        failures=[
            ("No video stream", "FAILED with not_video. No retry."),
            ("Longer than 60 min", "FAILED with too_long, rejected before download."),
            ("Transient GCS or Pub/Sub error", "500. Eventarc retries."),
            ("Crash between writes", "Task IDs are deterministic, so a retry publishes the same messages again."),
        ],
        planned=[("L5", "Duplicate Eventarc delivery leaves one set of tasks")],
        test_files=["test_split"],
    ),
    "worker": dict(
        title="Worker", status="logic implemented", status_note="Transcode logic and the HTTP push handler are implemented and tested. Firestore writes are not yet.",
        lede="Transcodes one segment to one rendition, then records progress. Stateless, one task per instance.",
        spec_path="services/worker/SPEC.md",
        map_caption="The worker is pushed one task at a time. It records progress in Firestore, and the last task triggers finalization.",
        figures=[_figure(
            sequence(["Pub/Sub push", "Worker", "Firestore", "GCS work", "Pub/Sub final"], [
                ("Pub/Sub push", "Worker", "TranscodeTask", "req"),
                ("Worker", "Firestore", "txn: skip if DONE, else RUNNING", "req"),
                ("Worker", "GCS work", "download segment", "req"),
                ("Worker", "Worker", "ffmpeg, 8 min timeout", "self"),
                ("Worker", "GCS work", "upload output", "req"),
                ("Worker", "Firestore", "txn: DONE, tasks_done + 1", "req"),
                ("Worker", "Pub/Sub final", "FinalizeJob if this was the last task", "req"),
                ("Worker", "Pub/Sub push", "200 acks the task", "resp"),
            ], "Each task is idempotent: a duplicate delivery sees DONE and returns without re-running ffmpeg."),
            "Worker sequence. The transaction on DONE makes redelivery safe.")],
        interfaces=[
            ("Push in", "POST /tasks", "Pub/Sub envelope around a TranscodeTask."),
            ("Storage", "segments → rendition output", "work/{job}/{rendition}/{i}.ts, MPEG-TS, H.264 and AAC."),
            ("Pub/Sub out", "finalize-jobs", "FinalizeJob{job_id}, published once, by the last task."),
        ],
        failures=[
            ("ffmpeg fails on a valid segment", "500. Retried; after 5 attempts, the dead-letter topic."),
            ("Segment missing", "200 and the job is marked FAILED. Retrying can't help."),
            ("Killed mid-task", "No response, so Pub/Sub redelivers and the task runs again from scratch."),
            ("ffmpeg runs over 8 min", "Killed, counted as a retryable failure."),
        ],
        planned=[("L5", "Duplicate delivery produces one output and one counter increment"),
                 ("L5", "Killed worker is redelivered"),
                 ("L7", "Tasks per second per instance, scale-out time")],
        test_files=["test_renditions", "test_worker_app"],
    ),
    "finalizer": dict(
        title="Finalizer", status="logic implemented", status_note="Concat logic is implemented and tested. The HTTP handler and storage wiring are not.",
        lede="Joins each rendition's segments into one MP4 and marks the job done.",
        spec_path="services/finalizer/SPEC.md",
        map_caption="The finalizer runs once per job, after the last task. It writes one MP4 per rendition to the outputs bucket.",
        figures=[_figure(
            sequence(["Pub/Sub push", "Finalizer", "Firestore", "GCS work", "GCS outputs"], [
                ("Pub/Sub push", "Finalizer", "FinalizeJob", "req"),
                ("Finalizer", "Firestore", "skip if DONE, else FINALIZING", "req"),
                ("Finalizer", "GCS work", "download segments, per rendition", "req"),
                ("Finalizer", "Finalizer", "concat, stream copy", "self"),
                ("Finalizer", "GCS outputs", "upload final MP4", "req"),
                ("Finalizer", "Firestore", "DONE, output keys", "req"),
            ], "One rendition at a time, so memory stays flat no matter how many renditions a job has."),
            "Finalizer sequence. A duplicate message exits at the first check.")],
        interfaces=[
            ("Push in", "POST /finalize", "Pub/Sub envelope around a FinalizeJob."),
            ("Storage out", "outputs/{job}/final/{rendition}.mp4", "Signed GET links are issued by the API."),
        ],
        failures=[
            ("Segment missing", "500 for retry; FAILED once the retry limit is reached."),
            ("Concat fails (timestamps don't join)", "FAILED with the ffmpeg error."),
            ("Crash after upload, before status write", "Rerun overwrites the same fixed key."),
        ],
        planned=[("L5", "Duplicate FinalizeJob doesn't re-upload or double-mark the job")],
        test_files=["test_pipeline"],
    ),
    "contracts": dict(
        title="Contracts", status="implemented", status_note="Presets, statuses, messages and keys are implemented and tested.",
        lede="The shared vocabulary every service imports: rendition presets, job statuses, message bodies and object keys.",
        spec_path="libs/contracts/SPEC.md",
        map_caption="Every service imports the contracts. The contracts are a library, not a deployed service, so no node is highlighted.",
        figures=[state_machine(), rendition_ladder()],
        interfaces=[
            ("Python", "contracts.status", "JobStatus, TRANSITIONS, check_transition, percent"),
            ("Python", "contracts.presets", "RENDITIONS: 1080p, 720p, 480p"),
            ("Python", "contracts.messages", "TranscodeTask, FinalizeJob, JSON with sorted keys"),
            ("Python", "contracts.paths", "segment_key, rendition_segment_key, final_key"),
        ],
        failures=[
            ("Illegal status transition", "ValueError from check_transition, before any write."),
            ("Unknown rendition name", "KeyError from by_name."),
            ("percent for an unfinished job", "Capped at 99, so 100 means DONE."),
        ],
        planned=[],
        test_files=["test_contracts", "test_status"],
    ),
}


# ---------------------------------------------------------------- stage 1 (MVP)

MVP_NODES = {
    "script": dict(t="Publish script", s="mvp_publish.py", x=30, y=60, kind="actor"),
    "topic": dict(t="Pub/Sub", s="transcode-tasks", x=290, y=60, kind="svc"),
    "sub": dict(t="Push subscription", s="OIDC · 5 tries", x=550, y=60, kind="svc"),
    "worker": dict(t="Worker", s="Cloud Run · POST /tasks", x=810, y=60, kind="comp"),
    "gcs": dict(t="GCS work bucket", s="segments · outputs", x=550, y=260, kind="svc"),
    "dlq": dict(t="Dead-letter topic", s="transcode-tasks-dlq", x=290, y=260, kind="svc"),
    "registry": dict(t="Artifact Registry", s="worker image", x=810, y=260, kind="svc"),
}
MVP_EDGES = [
    ("script", "topic", "tasks", False),
    ("topic", "sub", "push", False),
    ("sub", "worker", "POST /tasks", False),
    ("script", "gcs", "segments", False),
    ("worker", "gcs", "outputs", False),
    ("sub", "dlq", "after 5 tries", True),
    ("registry", "worker", "image", False),
]

# Label positions for the diagonal edges, in viewBox units. Set by hand: each sits
# beside its line, away from the arrowhead.
DIAGONAL_LABEL_AT = {
    ("script", "gcs"): (420, 185),
    ("sub", "dlq"): (520, 212),
    ("worker", "gcs"): (790, 185),
}

RUNBOOK = [
    ("make test", "Local evals, no cloud spend"),
    ("make infra-init", "Download providers"),
    ("make infra-plan", "Read the plan first"),
    ("make infra-apply", "Create the stack"),
    ("make deploy", "Build image, then redeploy"),
    ("make publish", "Publish a test job"),
    ("make verify", "Check outputs match presets"),
    ("make teardown", "Destroy everything"),
]


def _clip(cx: float, cy: float, hw: float, hh: float, tx: float, ty: float) -> tuple[float, float]:
    """Point where the line from a box centre towards (tx, ty) leaves the box."""
    dx, dy = tx - cx, ty - cy
    scale = min(hw / abs(dx) if dx else float("inf"), hh / abs(dy) if dy else float("inf"))
    return cx + dx * scale, cy + dy * scale


def stage1_map() -> str:
    """Draw the MVP: a publish script stands in for the splitter, and tasks flow through Pub/Sub to one worker."""
    hw, hh = NODE_W / 2, NODE_H / 2
    marker = _next_id("arrS1")
    parts = [_arrow_defs(marker)]
    for a, b, label, dashed in MVP_EDGES:
        na, nb = MVP_NODES[a], MVP_NODES[b]
        ca = (na["x"] + hw, na["y"] + hh)
        cb = (nb["x"] + hw, nb["y"] + hh)
        x1, y1 = _clip(*ca, hw, hh, *cb)
        x2, y2 = _clip(*cb, hw, hh, *ca)
        cls = "edge" + (" dash" if dashed else "")
        parts.append(
            f'<line class="{cls}" x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" marker-end="url(#{marker})"/>'
        )
        if (a, b) in DIAGONAL_LABEL_AT:
            lx, ly = DIAGONAL_LABEL_AT[(a, b)]
            parts.append(f'<text class="tm" x="{lx}" y="{ly}" text-anchor="middle">{esc(label)}</text>')
        elif abs(x2 - x1) >= abs(y2 - y1):
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            parts.append(f'<text class="tm" x="{mx:.0f}" y="{my - 8:.0f}" text-anchor="middle">{esc(label)}</text>')
        else:
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            parts.append(f'<text class="tm" x="{mx + 8:.0f}" y="{my:.0f}">{esc(label)}</text>')
    for key, n in MVP_NODES.items():
        cls = {"comp": "box hl", "actor": "box infra", "svc": "box"}[n["kind"]]
        parts.append(
            f'<rect class="{cls}" x="{n["x"]}" y="{n["y"]}" width="{NODE_W}" height="{NODE_H}" rx="8"/>'
            f'<text class="t1" x="{n["x"] + hw}" y="{n["y"] + 24}" text-anchor="middle">{esc(n["t"])}</text>'
            f'<text class="t2" x="{n["x"] + hw}" y="{n["y"] + 41}" text-anchor="middle">{esc(n["s"])}</text>'
        )
    return f'<svg viewBox="0 0 1000 340" role="img" aria-label="MVP flow">' + "".join(parts) + "</svg>"


def runbook_map(steps: list[tuple[str, str]] = RUNBOOK, label: str = "Runbook steps") -> str:
    """Draw up to eight runbook steps as a snake: left to right, then right to left."""
    box_w, box_h = 220, 74
    parts = []
    positions = []
    for i in range(len(steps)):
        row, col = divmod(i, 4)
        col = col if row == 0 else 3 - col
        positions.append((30 + col * 245, 20 + row * 120))
    marker = _next_id("arrRB")
    parts.append(_arrow_defs(marker))
    for i in range(len(steps) - 1):
        (x1, y1), (x2, y2) = positions[i], positions[i + 1]
        if y1 == y2:
            sx = x1 + box_w if x2 > x1 else x1
            ex = x2 if x2 > x1 else x2 + box_w
            yy = y1 + box_h / 2
            parts.append(f'<line class="edge" x1="{sx}" y1="{yy}" x2="{ex}" y2="{yy}" marker-end="url(#{marker})"/>')
        else:
            xx = x1 + box_w / 2
            parts.append(
                f'<line class="edge" x1="{xx}" y1="{y1 + box_h}" x2="{xx}" y2="{y2}" marker-end="url(#{marker})"/>'
            )
    for (x, y), (cmd, desc) in zip(positions, steps):
        parts.append(f'<rect class="box" x="{x}" y="{y}" width="{box_w}" height="{box_h}" rx="8"/>')
        parts.append(
            f'<text class="t1" x="{x + 14}" y="{y + 30}" style="font-family:ui-monospace,Menlo,monospace">{esc(cmd)}</text>'
        )
        parts.append(f'<text class="t2" x="{x + 14}" y="{y + 52}">{esc(desc)}</text>')
    return f'<svg viewBox="0 0 1000 280" role="img" aria-label="{esc(label)}">' + "".join(parts) + "</svg>"


def terraform_validate() -> str:
    """Run terraform validate on the MVP stack and report valid, invalid or not run."""
    env = {**os.environ, "PATH": f"{Path.home() / '.local/bin'}:{os.environ.get('PATH', '')}"}
    try:
        result = subprocess.run(
            ["terraform", f"-chdir={ROOT / 'infra'}", "validate", "-json"],
            capture_output=True, text=True, timeout=120, env=env,
        )
        data = json.loads(result.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return "not run"
    return "valid" if data.get("valid") else "invalid"


def terraform_inventory() -> list[tuple[str, str, str]]:
    """List the resources and data sources declared in infra/*.tf."""
    text = "".join(p.read_text() for p in sorted((ROOT / "infra").glob("*.tf")))
    return re.findall(r'^(resource|data) "([^"]+)" "([^"]+)"', text, re.M)


def stage1_page(urls: dict, overview_url: str, rows: list[dict]) -> str:
    validate = terraform_validate()
    inventory = terraform_inventory()
    inv_rows = "".join(
        f"<tr><td>{kind}</td><td><code>{esc(rtype)}</code></td><td><code>{esc(name)}</code></td></tr>"
        for kind, rtype, name in inventory
    )
    body = (
        f'<p>{chip("code done")} {chip("deploy pending")} '
        f'The code, Terraform and eval gate are ready. A deploy needs a GCP project with billing linked.</p>'
        + _figure(stage1_map(), "The MVP. A script stands in for the splitter. Tasks flow through Pub/Sub into one "
                  "Cloud Run worker, and tasks that keep failing go to a dead-letter topic.")
        + '<h2 class="sub">Runbook</h2>'
        + _figure(runbook_map(), "Eight steps from a clean checkout to a verified job, then teardown. "
                  "Each step is one make target.")
        + '<h2 class="sub">Infrastructure as code</h2>'
        + f'<p>{chip("implemented")} <code>terraform validate</code>: {chip("passed" if validate == "valid" else "failed" if validate == "invalid" else "skipped")} '
        + f'{len(inventory)} resources and data sources in <code>infra/*.tf</code> (the current stack, which grew in Stage 2). Plan and apply need your project.</p>'
        + f"<table><thead><tr><th>Kind</th><th>Type</th><th>Name</th></tr></thead><tbody>{inv_rows}</tbody></table>"
        + '<h2 class="sub">Interfaces</h2>'
        + card_list([
            ("HTTP", "POST /tasks", "Pub/Sub push envelope. 204 on success, 200 to drop bad input, 500 to retry."),
            ("Pub/Sub", "transcode-tasks", "TranscodeTask JSON, one message per (rendition, segment)."),
            ("Storage", "work/{job}/segments/ → {rendition}/", "Reads source segments, writes transcoded ones."),
        ])
        + '<h2 class="sub">Failure modes</h2>'
        + failure_table([
            ("Malformed body or unknown rendition", "Acked with 200 and dropped. A retry cannot fix it."),
            ("Segment missing", "Acked with 200 and logged."),
            ("ffmpeg fails or times out (480 s)", "500. Pub/Sub retries; after 5 tries the task goes to the dead-letter topic."),
            ("Instance killed mid-task", "Pub/Sub redelivers; the output key is fixed, so the rerun overwrites it."),
        ])
        + '<h2 class="sub">Tests in this repo</h2>'
        + test_chips(rows, ["test_worker_app", "test_mvp_cloud"])
        + '<p class="tm">The cloud eval is skipped until a deployed stack and a job ID are provided. '
        + "Run <code>make verify JOB=…</code> after <code>make publish</code>.</p>"
        + '<h2 class="sub">Cost</h2>'
        + "<p>Idle cost is near zero, since Cloud Run scales to zero and outputs expire after 7 days. "
        + "Set <code>billing_account_id</code> to get budget alerts at 50%, 90% and 100%.</p>"
    )
    nav = f'<a href="{esc(overview_url)}">← Architecture overview</a>'
    return page(
        "Stage 1: MVP",
        "Worker on Cloud Run, fed by Pub/Sub push. No splitter, API, gateway or UI yet.",
        nav,
        body,
        "docs/stages/01-mvp.md, infra/mvp/, services/worker/",
    )


# Stage 2 map. kind: "new" is added in Stage 2, "svc" already exists, "actor" is outside the system.
PIPE_NODES = {
    "upload":    dict(t="make upload", s="fixture → raw bucket", x=20, y=30, kind="actor"),
    "raw":       dict(t="GCS raw bucket", s="{job}/source.mp4", x=230, y=30, kind="new"),
    "splitter":  dict(t="Splitter", s="Cloud Run · POST /upload", x=440, y=30, kind="new"),
    "tasks":     dict(t="Pub/Sub", s="transcode-tasks", x=650, y=30, kind="svc"),
    "worker":    dict(t="Worker × N", s="+ fan-in check", x=830, y=150, kind="svc"),
    "work":      dict(t="GCS work bucket", s="segments · outputs", x=440, y=270, kind="svc"),
    "final_t":   dict(t="Pub/Sub", s="finalize-jobs", x=830, y=270, kind="new"),
    "finalizer": dict(t="Finalizer", s="Cloud Run · POST /finalize", x=650, y=390, kind="new"),
    "out":       dict(t="final MP4s", s="{job}/final/{r}.mp4", x=440, y=390, kind="new"),
}
PIPE_EDGES = [
    ("upload", "raw", "upload", False),
    ("raw", "splitter", "Eventarc", False),
    ("splitter", "tasks", "tasks", False),
    ("tasks", "worker", "push", False),
    ("splitter", "work", "segments · manifest", False),
    ("worker", "work", "output · list", False),
    ("worker", "final_t", "set complete", False),
    ("final_t", "finalizer", "push", False),
    ("finalizer", "out", "concat", False),
]
PIPE_LABEL_AT = {
    ("tasks", "worker"): (850, 105),
    ("splitter", "work"): (440, 170),
    ("worker", "work"): (700, 225),
    ("worker", "final_t"): (950, 245),
    ("final_t", "finalizer"): (880, 375),
}

PIPE_RUNBOOK = [
    ("make test", "Local evals"),
    ("make infra-init", "Providers, new path"),
    ("make infra-plan", "Read the plan"),
    ("make infra-apply", "Placeholder image"),
    ("make deploy", "One image, three services"),
    ("make upload", "Fixture → raw; job ID"),
    ("make verify", "Check each MP4"),
    ("make teardown", "When done"),
]


def stage2_map() -> str:
    """Draw the Stage 2 flow. Boxes added in Stage 2 are highlighted; existing ones are plain."""
    hw, hh = NODE_W / 2, NODE_H / 2
    marker = _next_id("arrS2")
    parts = [_arrow_defs(marker)]
    for a, b, label, dashed in PIPE_EDGES:
        na, nb = PIPE_NODES[a], PIPE_NODES[b]
        ca, cb = (na["x"] + hw, na["y"] + hh), (nb["x"] + hw, nb["y"] + hh)
        x1, y1 = _clip(*ca, hw, hh, *cb)
        x2, y2 = _clip(*cb, hw, hh, *ca)
        hot = "new" in (na["kind"], nb["kind"]) or (a, b) == ("worker", "final_t")
        cls = "edge" + (" hl" if hot else "") + (" dash" if dashed else "")
        parts.append(
            f'<line class="{cls}" x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" marker-end="url(#{marker})"/>'
        )
        if (a, b) in PIPE_LABEL_AT:
            lx, ly = PIPE_LABEL_AT[(a, b)]
            parts.append(f'<text class="tm" x="{lx}" y="{ly}" text-anchor="middle">{esc(label)}</text>')
        else:
            parts.append(f'<text class="tm" x="{(x1 + x2) / 2:.0f}" y="{(y1 + y2) / 2 - 14:.0f}" text-anchor="middle">{esc(label)}</text>')
    for n in PIPE_NODES.values():
        cls = {"new": "box hl", "actor": "box infra", "svc": "box"}[n["kind"]]
        parts.append(
            f'<rect class="{cls}" x="{n["x"]}" y="{n["y"]}" width="{NODE_W}" height="{NODE_H}" rx="8"/>'
            f'<text class="t1" x="{n["x"] + hw}" y="{n["y"] + 24}" text-anchor="middle">{esc(n["t"])}</text>'
            f'<text class="t2" x="{n["x"] + hw}" y="{n["y"] + 41}" text-anchor="middle">{esc(n["s"])}</text>'
        )
    return '<svg viewBox="0 0 1000 460" role="img" aria-label="Stage 2 flow">' + "".join(parts) + "</svg>"


# Push identities. Columns: what holds the push config, who sends, the identity in the
# token, the service it may call. Boxes are (x, y, w, h, title, subtitle lines, class).
ID_COLS = {"sub": 20, "agent": 240, "id": 560, "svc": 810}
ID_W, ID_H = 170, 56
ID_BOXES = {
    "tasks_sub":  (ID_COLS["sub"], 40, ID_W, ID_H, "transcode-tasks-push", ["subscription → /tasks"], "box"),
    "final_sub":  (ID_COLS["sub"], 140, ID_W, ID_H, "finalize-jobs-push", ["subscription → /finalize"], "box"),
    "trigger":    (ID_COLS["sub"], 280, ID_W, ID_H, "transcode-uploads", ["Eventarc trigger"], "box"),
    "gcs_agent":  (ID_COLS["sub"], 390, ID_W, ID_H, "Cloud Storage agent", ["Google-managed"], "box infra"),
    "agent":      (ID_COLS["agent"], 40, ID_W, 296, "Pub/Sub service agent",
                   ["Google-managed,", "one per project.", "Sends every push in", "the project, including", "Eventarc's."],
                   "box infra"),
    "push":       (ID_COLS["id"], 90, ID_W, ID_H, "transcode-push", ["service account you made"], "box hl"),
    "eventarc":   (ID_COLS["id"], 280, ID_W, ID_H, "transcode-eventarc", ["service account you made"], "box hl"),
    "worker":     (ID_COLS["svc"], 40, ID_W, ID_H, "transcode-worker", ["Cloud Run"], "box"),
    "finalizer":  (ID_COLS["svc"], 140, ID_W, ID_H, "transcode-finalizer", ["Cloud Run"], "box"),
    "splitter":   (ID_COLS["svc"], 280, ID_W, ID_H, "transcode-splitter", ["Cloud Run"], "box"),
}


def identity_map() -> str:
    """Draw the two push chains: the Pub/Sub agent signs a token as a caller SA, and Cloud Run checks that SA."""
    marker = _next_id("arrID")
    parts = [_arrow_defs(marker)]

    def line(x1: float, y1: float, x2: float, y2: float, dash: bool = False) -> None:
        cls = "edge dash" if dash else "edge"
        parts.append(f'<line class="{cls}" x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" marker-end="url(#{marker})"/>')

    def text(x: float, y: float, s: str, cls: str = "tm") -> None:
        parts.append(f'<text class="{cls}" x="{x}" y="{y}" text-anchor="middle">{esc(s)}</text>')

    for x, head in [(ID_COLS["sub"], "Push config lives in"), (ID_COLS["agent"], "Sends the request"),
                    (ID_COLS["id"], "Identity in the token"), (ID_COLS["svc"], "Service it may call")]:
        text(x + ID_W / 2, 22, head, "t2")

    # Each push config hands its message to the one Pub/Sub agent.
    agent_x = ID_COLS["agent"]
    for key in ("tasks_sub", "final_sub", "trigger"):
        x, y, w, h, *_ = ID_BOXES[key]
        line(x + w, y + h / 2, agent_x, y + h / 2)
    gx, gy, gw, _, *_ = ID_BOXES["gcs_agent"]
    line(gx + gw / 2, gy, gx + gw / 2, 336)
    parts.append(f'<text class="tm" x="{gx + gw / 2 + 8}" y="{gy - 20}">publishes events</text>')
    parts.append(f'<text class="tm" x="{gx + gw / 2 + 8}" y="{gy - 6}">(pubsub.publisher)</text>')

    # The agent signs a token as each caller SA.
    for key, below in (("push", "tokenCreator on this SA"), ("eventarc", "agent's default role")):
        x, y, w, h, *_ = ID_BOXES[key]
        cy = y + h / 2
        line(agent_x + ID_W, cy, x, cy)
        mid = (agent_x + ID_W + x) / 2
        text(mid, cy - 8, "signs token as")
        text(mid, cy + 18, below)

    # Cloud Run lets a request in only if the token's SA holds run.invoker on that service.
    px, py, pw, ph, *_ = ID_BOXES["push"]
    for key in ("worker", "finalizer"):
        x, y, w, h, *_ = ID_BOXES[key]
        line(px + pw, py + ph / 2, x, y + h / 2)
    text((px + pw + ID_COLS["svc"]) / 2, py + ph / 2 + 4, "run.invoker")
    ex, ey, ew, eh, *_ = ID_BOXES["eventarc"]
    line(ex + ew, ey + eh / 2, ID_COLS["svc"], ey + eh / 2)
    text((ex + ew + ID_COLS["svc"]) / 2, ey + eh / 2 - 8, "run.invoker")

    for x, y, w, h, title, subs, cls in ID_BOXES.values():
        top = y + 24 if h == ID_H else y + h / 2 - 8 * len(subs)
        parts.append(f'<rect class="{cls}" x="{x}" y="{y}" width="{w}" height="{h}" rx="8"/>')
        parts.append(f'<text class="t1" x="{x + w / 2}" y="{top}" text-anchor="middle">{esc(title)}</text>')
        for i, s in enumerate(subs):
            parts.append(f'<text class="t2" x="{x + w / 2}" y="{top + 17 + 15 * i}" text-anchor="middle">{esc(s)}</text>')
    return '<svg viewBox="0 0 1000 460" role="img" aria-label="Push identities">' + "".join(parts) + "</svg>"


def file_status(rows: list[dict], file: str) -> str:
    """One status for a test file from the live run: failed if any fail, skipped if all skip."""
    statuses = {r["status"] for r in rows if r["file"] == file}
    if not statuses:
        return "planned"
    if statuses & {"failure", "error"}:
        return "failed"
    return "skipped" if statuses == {"skipped"} else "passed"


def identities_section() -> str:
    """Explain why a push carries a token for a separate caller SA, and which grants make it work."""
    c = lambda s: f"<code>{esc(s)}</code>"  # noqa: E731

    def table(head: list[str], rows: list[tuple]) -> str:
        ths = "".join(f"<th>{esc(h)}</th>" for h in head)
        trs = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in r) + "</tr>" for r in rows)
        return f"<table><thead><tr>{ths}</tr></thead><tbody>{trs}</tbody></table>"

    accounts = table(["Account", "Email", "Made by", "Role in a push"], [
        ("Pub/Sub service agent", c("service-{project number}@gcp-sa-pubsub.iam.gserviceaccount.com"),
         "Google, per project", "Sends the HTTP request and signs its token. Serves every subscription in the project."),
        ("Push caller", c("transcode-push@{project}.iam.gserviceaccount.com"),
         c("apis.tf"), "Named in the token on pushes to the worker and the finalizer."),
        ("Eventarc caller", c("transcode-eventarc@{project}.iam.gserviceaccount.com"),
         c("splitter.tf"), "Named in the token on pushes to the splitter."),
        ("Service runtime", c("transcode-worker@…") + ", " + c("transcode-splitter@…") + ", " + c("transcode-finalizer@…"),
         "the service's file", "What each service runs as, for its bucket and topic access. Never named in a push token."),
    ])
    checks = table(["Check", "When", "Who needs what", "In infra/", "If missing"], [
        ("1. Choose the identity", "terraform apply", "You need " + c("iam.serviceAccounts.actAs") + " on the SA to name it in a subscription or trigger.",
         "Your Owner role has it.", "Creating the subscription or trigger fails."),
        ("2. Sign the token", "each delivery", "The Pub/Sub agent needs " + c("iam.serviceAccountTokenCreator") + " on the SA.",
         c("pubsub_mints_push_token") + " on " + c("transcode-push") + ". For " + c("transcode-eventarc") +
         ", the agent's default role, which covers this in projects created after April 8, 2021.",
         "Pub/Sub can't make the token; pushes fail and retry."),
        ("3. Let the request in", "each request", "The SA in the token needs " + c("roles/run.invoker") + " on the service, "
         "and the token's audience must match the service URL.",
         c("push_invokes_worker") + ", " + c("push_invokes_finalizer") + ", " + c("eventarc_invokes_splitter"),
         "Cloud Run rejects the push; Pub/Sub retries, then dead-letters."),
    ])
    reading = table(["Terraform resource", "The SA is", "Example", "Reads as"], [
        (c("google_service_account_iam_member"), "the resource", c("pubsub_mints_push_token"),
         "The Pub/Sub agent may sign tokens as " + c("transcode-push") + "."),
        (c("google_cloud_run_v2_service_iam_member"), "the member", c("push_invokes_worker"),
         c("transcode-push") + " may call " + c("transcode-worker") + "."),
        (c("google_project_iam_member"), "the member", c("eventarc_receives_events"),
         c("transcode-eventarc") + " may receive events, anywhere in the project."),
    ])
    alternatives = table(["Simpler option", "Why not"], [
        ("Give the Pub/Sub agent " + c("run.invoker") + " directly",
         "A push must name a service account you own, and the agent serves every subscription in the project. "
         "Any of them could then reach these services."),
        ("Give the agent " + c("tokenCreator") + " on the whole project",
         "It could sign as every SA in the project, including the runtime accounts that hold bucket and topic roles. "
         "The grant on one SA keeps it to the identity it needs."),
        ("Use " + c("transcode-worker") + " as the push identity too",
         "The caller and the runtime would be the same account. Calling a service and running it are separate rights, "
         "so each gets its own SA."),
    ])
    return (
        '<h2 class="sub">Who may call whom</h2>'
        "<p>Every push to a service carries an OIDC token, and Cloud Run checks the service account named in it. "
        "Google's Pub/Sub agent sends the request, but the token names a service account you made, which holds "
        f"{c('run.invoker')} on just the services it should reach.</p>"
        + _figure(identity_map(), "Two chains, one sender. Each subscription or trigger names a caller SA in its push "
                  "config. The Pub/Sub agent signs the token as that SA, and Cloud Run lets the request in only if "
                  "that SA holds run.invoker. Eventarc runs its own Pub/Sub subscription, so the same agent sends "
                  "the splitter's pushes too. Highlighted boxes are the caller SAs.")
        + accounts
        + "<p>Three checks guard a push, at three different times:</p>" + checks
        + "<p>Reading the bindings: every IAM binding is <i>member</i> gets <i>role</i> on <i>resource</i>. "
        "The Terraform resource type names the resource. A service account can be either side.</p>" + reading
        + "<p>Why a separate caller SA:</p>" + alternatives
    )


# Life of one FinalizeJob message: an SVG plus a stepper. Node boxes are (x, y, title, subtitle).
LIFE_W, LIFE_H = 170, 60
LIFE_NODES = {
    "worker": (20, 40, "transcode-worker", "Cloud Run · publishes"),
    "topic":  (250, 40, "finalize-jobs", "topic"),
    "sub":    (480, 40, "finalize-jobs-push", "subscription"),
    "agent":  (480, 200, "Pub/Sub agent", "Google-managed"),
    "fin":    (810, 200, "transcode-finalizer", "Cloud Run · /finalize"),
    "dlq":    (480, 340, "finalize-jobs-dlq", "topic → dlq-hold sub"),
}
# Edge id: (x1, y1, x2, y2, label, label x, label y, anchor)
LIFE_EDGES = {
    "pub":    (190, 70, 250, 70, "publish", 220, 60, "middle"),
    "copy":   (420, 70, 480, 70, "copy", 450, 60, "middle"),
    "take":   (545, 100, 545, 200, "deliver", 537, 155, "end"),
    "remove": (605, 200, 605, 100, "remove", 613, 155, "start"),
    "push":   (650, 220, 810, 220, "POST /finalize", 730, 212, "middle"),
    "resp":   (810, 245, 650, 245, "reply", 730, 263, "middle"),
    "dlq":    (565, 260, 565, 340, "forward", 573, 305, "start"),
}

LIFE_JS = r"""
(() => {
  const G = {
    pub:  {tf: 'worker_publishes_finalize', who: 'transcode-worker', role: 'pubsub.publisher', on: 'topic finalize-jobs', toggle: true},
    tok:  {tf: 'pubsub_mints_push_token', who: 'Pub/Sub agent', role: 'iam.serviceAccountTokenCreator', on: 'service account transcode-push', toggle: false},
    inv:  {tf: 'push_invokes_finalizer', who: 'transcode-push', role: 'run.invoker', on: 'service transcode-finalizer', toggle: true},
    dsub: {tf: 'pubsub_acks_dead_lettered_finalize', who: 'Pub/Sub agent', role: 'pubsub.subscriber', on: 'subscription finalize-jobs-push', toggle: true},
    dpub: {tf: 'pubsub_forwards_to_finalize_dlq', who: 'Pub/Sub agent', role: 'pubsub.publisher', on: 'topic finalize-jobs-dlq', toggle: true},
  };
  const AT = {worker: [105, 70], topic: [335, 70], sub: [565, 70], agent: [565, 230], fin: [895, 230], dlq: [565, 370]};
  const root = document.getElementById('life');
  const on = k => root.querySelector(`input[data-g="${k}"]`).checked;
  let scenario = 'ok', steps = [], i = 0;

  function build() {
    const s = [];
    const add = (at, edges, text, grants = [], state = 'ok', attempts = null) =>
      s.push({at, edges, text, grants, state, attempts});
    add('worker', [], 'A worker uploads the last missing segment, lists the outputs and sees the full set.');
    if (!on('pub')) {
      add('worker', ['pub'], 'Pub/Sub refuses the publish with 403. The worker returns 500 for its own task, so that task is redelivered and the worker tries the publish again.', ['pub'], 'fail');
      return s;
    }
    add('topic', ['pub'], 'The worker publishes FinalizeJob to the topic, as its runtime account transcode-worker.', ['pub']);
    add('sub', ['copy'], 'A topic stores nothing itself. It copies the message into each of its subscriptions; finalize-jobs has one.');
    const fails = scenario === 'fail' || !on('inv');
    const code = on('inv') ? 500 : 403;
    for (const n of [1, 5]) {
      if (n === 1) {
        add('agent', ['take'], 'The Pub/Sub agent takes the message to deliver it. This needs no IAM role: running the subscription is its own job.', [], 'ok', 0);
      } else {
        add('agent', ['take'], 'Attempts 2, 3 and 4 go the same way. Pub/Sub waits between them, from 10 s doubling to 600 s. Attempt 5 starts.', [], 'ok', 4);
      }
      add('fin', ['push'], 'The agent signs an OIDC token as transcode-push and POSTs to /finalize. Cloud Run lets it in only if transcode-push holds run.invoker.', ['tok', 'inv'], on('inv') ? 'ok' : 'fail', n - 1);
      if (!fails) {
        add('agent', ['resp'], 'The finalizer joins the MP4s, writes done.json and returns 204.', [], 'ok', 0);
        add('sub', ['remove'], 'A 2xx is an ack. Pub/Sub deletes the message from finalize-jobs-push. Done.', [], 'done', 0);
        return s;
      }
      const why = code === 403 ? 'Cloud Run rejects the push with 403' : 'The finalizer fails and returns 500';
      add('agent', ['resp'], `${why}. Any non-2xx counts as failed attempt ${n} of 5.`, [], 'fail', n);
    }
    if (!on('dsub') || !on('dpub')) {
      add('agent', ['remove', 'dlq'], 'Dead-lettering needs both grants, and one is off. The message stays in finalize-jobs-push and keeps being redelivered until it expires after 7 days.', ['dsub', 'dpub'], 'fail', 5);
      return s;
    }
    add('dlq', ['remove', 'dlq'], 'After 5 failed attempts the agent moves the message: it takes it off finalize-jobs-push (subscriber there) and publishes it to finalize-jobs-dlq (publisher there).', ['dsub', 'dpub'], 'ok', 5);
    add('dlq', [], 'A topic stores nothing, so the pull subscription finalize-jobs-dlq-hold keeps the message for 7 days. Inspect it with: gcloud pubsub subscriptions pull finalize-jobs-dlq-hold', [], 'done', 5);
    return s;
  }

  function grantCard(k) {
    const g = G[k], off = g.toggle && !on(k);
    return `<div class="lg ${off ? 'off' : ''}"><b>${g.who}</b> needs <code>${g.role}</code> on ${g.on}` +
      `<span class="tf">${off ? 'switched off: ' : 'infra/: '}<code>${g.tf}</code></span></div>`;
  }

  function render() {
    const st = steps[i];
    root.querySelectorAll('.le').forEach(e => {
      const hot = st.edges.includes(e.dataset.e);
      e.classList.toggle('hot', hot && st.state !== 'fail');
      e.classList.toggle('bad', hot && st.state === 'fail');
      e.setAttribute('marker-end', `url(#lifeHead-${!hot ? 'idle' : st.state === 'fail' ? 'bad' : 'hot'})`);
    });
    root.querySelectorAll('.ln').forEach(n => n.classList.toggle('hot', n.dataset.n === st.at));
    const [x, y] = AT[st.at];
    const dot = root.querySelector('#life-dot');
    dot.setAttribute('transform', `translate(${x} ${y + 34})`);
    dot.classList.toggle('bad', st.state === 'fail');
    root.querySelectorAll('.pip').forEach((p, k) => p.classList.toggle('used', st.attempts !== null && k < st.attempts));
    root.querySelector('#life-n').textContent = `Step ${i + 1} of ${steps.length}`;
    root.querySelector('#life-text').textContent = st.text;
    root.querySelector('#life-text').className = 'lt ' + st.state;
    root.querySelector('#life-grants').innerHTML = st.grants.length
      ? st.grants.map(grantCard).join('') : '<div class="lg none">No IAM role used in this step.</div>';
    root.querySelector('#life-prev').disabled = i === 0;
    root.querySelector('#life-next').disabled = i === steps.length - 1;
  }

  function reset() { steps = build(); i = 0; render(); }
  root.querySelector('#life-prev').onclick = () => { i = Math.max(0, i - 1); render(); };
  root.querySelector('#life-next').onclick = () => { i = Math.min(steps.length - 1, i + 1); render(); };
  root.querySelectorAll('button[data-s]').forEach(b => b.onclick = () => {
    scenario = b.dataset.s;
    root.querySelectorAll('button[data-s]').forEach(x => x.classList.toggle('sel', x === b));
    reset();
  });
  root.querySelectorAll('input[data-g]').forEach(c => c.onchange = reset);
  document.addEventListener('keydown', e => {
    if (e.key === 'ArrowRight') root.querySelector('#life-next').click();
    if (e.key === 'ArrowLeft') root.querySelector('#life-prev').click();
  });
  reset();
})();
"""

LIFE_CSS = """
#life .ctl { display:flex; flex-wrap:wrap; gap:8px; align-items:center; margin: 6px 0 4px; }
#life button { font: inherit; font-size: 13px; padding: 5px 12px; border-radius: 8px; border: 1px solid var(--line);
  background: var(--card); color: var(--fg); cursor: pointer; }
#life button.sel { border-color: var(--accent); color: var(--accent); font-weight: 600; }
#life button:disabled { opacity: .4; cursor: default; }
#life .toggles { display:flex; flex-wrap:wrap; gap: 4px 16px; font-size: 13px; color: var(--muted); margin: 4px 0 8px; }
#life .toggles label { cursor: pointer; }
#life .le { stroke: var(--muted); stroke-width: 1.3; fill: none; opacity: .45; transition: all .3s; }
#life .le.hot { stroke: var(--accent); stroke-width: 3; opacity: 1; }
#life .le.bad { stroke: var(--bad); stroke-width: 3; opacity: 1; }
#life .ln rect { transition: all .3s; }
#life .ln.hot rect { stroke: var(--accent); stroke-width: 2.6; }
#life-dot { transition: transform .5s ease; } #life-dot circle { fill: var(--accent); }
#life-dot.bad circle { fill: var(--bad); }
#life .pip { fill: var(--card); stroke: var(--muted); } #life .pip.used { fill: var(--bad); stroke: var(--bad); }
#life .panel { border: 1px solid var(--line); border-radius: 10px; padding: 12px 14px; min-height: 120px; }
#life .lt { font-size: 15px; margin: 2px 0 10px; } #life .lt.fail { color: var(--bad); } #life .lt.done { color: var(--ok); }
#life .lg { font-size: 13.5px; border-left: 3px solid var(--accent); padding: 4px 10px; margin: 6px 0; }
#life .lg.off { border-color: var(--bad); color: var(--bad); } #life .lg.none { border-color: var(--line); color: var(--muted); }
#life .lg .tf { display:block; font-size: 12px; color: var(--muted); }
"""


def life_of_finalize_job() -> str:
    """An interactive walk through one FinalizeJob: publish, push, retries, dead-letter, with grants to switch off."""
    # One fixed-size arrowhead per edge state; the script swaps them with the line's colour.
    heads = "".join(
        f'<marker id="lifeHead-{state}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="9" markerHeight="9" '
        f'markerUnits="userSpaceOnUse" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="var(--{colour})"/></marker>'
        for state, colour in (("idle", "muted"), ("hot", "accent"), ("bad", "bad"))
    )
    parts = [f"<defs>{heads}</defs>"]
    for eid, (x1, y1, x2, y2, label, lx, ly, anchor) in LIFE_EDGES.items():
        parts.append(
            f'<line class="le" data-e="{eid}" x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" marker-end="url(#lifeHead-idle)"/>'
            f'<text class="tm" x="{lx}" y="{ly}" text-anchor="{anchor}">{esc(label)}</text>'
        )
    for nid, (x, y, title, sub) in LIFE_NODES.items():
        cls = "box infra" if nid == "agent" else "box"
        parts.append(
            f'<g class="ln" data-n="{nid}"><rect class="{cls}" x="{x}" y="{y}" width="{LIFE_W}" height="{LIFE_H}" rx="8"/>'
            f'<text class="t1" x="{x + LIFE_W / 2}" y="{y + 26}" text-anchor="middle">{esc(title)}</text>'
            f'<text class="t2" x="{x + LIFE_W / 2}" y="{y + 44}" text-anchor="middle">{esc(sub)}</text></g>'
        )
    parts.append('<text class="tm" x="665" y="58">failed attempts</text>')
    parts += [f'<circle class="pip" cx="{671 + 18 * k}" cy="74" r="6"/>' for k in range(5)]
    parts.append('<g id="life-dot"><circle r="7"/></g>')
    svg = '<svg viewBox="0 0 1000 410" role="img" aria-label="Life of a FinalizeJob">' + "".join(parts) + "</svg>"
    toggles = "".join(
        f'<label><input type="checkbox" data-g="{k}" checked> {esc(label)}</label>'
        for k, label in [("pub", "worker may publish"), ("inv", "transcode-push may invoke"),
                         ("dsub", "agent: subscriber on finalize-jobs-push"), ("dpub", "agent: publisher on finalize-jobs-dlq")]
    )
    return (
        f"<style>{LIFE_CSS}</style>"
        '<h2 class="sub">Life of a FinalizeJob</h2>'
        "<p>Step through one message. Pick an outcome, then switch a grant off to see where it breaks. "
        "Arrow keys work too.</p>"
        '<div id="life">'
        '<div class="ctl"><button data-s="ok" class="sel">Finalizer succeeds</button>'
        '<button data-s="fail">Finalizer keeps failing</button></div>'
        f'<div class="toggles">Grants: {toggles}</div>'
        f"<figure>{svg}</figure>"
        '<div class="panel"><div class="ctl"><button id="life-prev">← Back</button><button id="life-next">Next →</button>'
        '<span class="tm" id="life-n"></span></div>'
        '<p class="lt" id="life-text"></p><div id="life-grants"></div></div>'
        "</div>"
        f"<script>{LIFE_JS}</script>"
    )


def stage2_page(urls: dict, overview_url: str, rows: list[dict]) -> str:
    def table(head: list[str], rows: list[tuple]) -> str:
        ths = "".join(f"<th>{esc(h)}</th>" for h in head)
        trs = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
        return f"<table><thead><tr>{ths}</tr></thead><tbody>{trs}</tbody></table>"

    c = lambda s: f"<code>{esc(s)}</code>"  # noqa: E731
    markers = table(["Object in the work bucket", "Written by", "Means"], [
        (c("{job}/segments/{i}.ts"), "splitter", "source segment"),
        (c("{job}/manifest.json"), "splitter, before publishing", "segment count and renditions: the fan-in target"),
        (c("{job}/tasks.published"), "splitter, last", "split complete; a repeated upload event skips"),
        (c("{job}/{r}/{i}.ts"), "worker", "transcoded segment; the worker counts these"),
        (c("{job}/final/{r}.mp4"), "finalizer", "joined output"),
        (c("{job}/final/done.json"), "finalizer, last", "job finished; a repeated FinalizeJob skips"),
    ])
    fan_in = sequence(
        ["Worker A", "Worker B", "GCS work", "finalize-jobs", "Finalizer"],
        [
            ("Worker A", "GCS work", "upload 720p/00002.ts", "req"),
            ("Worker A", "GCS work", "list outputs", "req"),
            ("GCS work", "Worker A", "8 of 9: stop", "resp"),
            ("Worker B", "GCS work", "upload 480p/00001.ts", "req"),
            ("Worker B", "GCS work", "list outputs", "req"),
            ("GCS work", "Worker B", "9 of 9", "resp"),
            ("Worker B", "finalize-jobs", "FinalizeJob", "req"),
            ("finalize-jobs", "Finalizer", "push", "req"),
            ("Finalizer", "Finalizer", "concat ×3", "self"),
            ("Finalizer", "GCS work", "final/*.mp4, then done.json", "req"),
        ],
        "Fan-in sequence",
    )
    decisions = table(["Decision", "Why"], [
        ("At-least-once FinalizeJob, idempotent finalizer",
         "An exactly-once claim can be lost if a worker dies between claim and publish, which strands the job. "
         "A duplicate only costs one extra concat."),
        ("Fan-in by listing outputs", "No counter to keep in sync. Lists are strongly consistent. Stage 3 swaps in a Firestore counter."),
        ("Separate raw bucket", "Eventarc filters Cloud Storage events by bucket only, so the splitter's own writes can't trigger it."),
        ("One image, three commands", "One build per deploy; every service runs the same ffmpeg."),
        ("One Terraform stack that grows", "infra/ with a file per component: one plan, one teardown."),
    ])
    resources = table(["Resource", "Name", "Notes"], [
        ("API", c("eventarc"), ""),
        ("Bucket", c("{project}-transcode-raw"), "7-day lifecycle"),
        ("Service accounts", c("transcode-splitter") + ", " + c("transcode-finalizer") + ", " + c("transcode-eventarc"), "one per caller"),
        ("Topics", c("finalize-jobs") + ", " + c("finalize-jobs-dlq"), ""),
        ("Subscription", c("finalize-jobs-push"), "OIDC, 5 attempts"),
        ("Subscriptions", c("transcode-tasks-dlq-hold") + ", " + c("finalize-jobs-dlq-hold"), "pull; keep dead-lettered messages 7 days"),
        ("Eventarc trigger", c("transcode-uploads"), "object finalized on raw → splitter /upload"),
        ("Cloud Run", c("transcode-splitter"), "2 vCPU, 4 GiB"),
        ("Cloud Run", c("transcode-finalizer"), "2 vCPU, 2 GiB"),
        ("IAM", "Cloud Storage service agent", "pubsub.publisher, needed for Cloud Storage triggers"),
        ("IAM", c("transcode-worker"), "+ publish to finalize-jobs"),
    ])
    st = lambda f: chip(file_status(rows, f))  # noqa: E731
    evals = table(["Eval", "File", "Status"], [
        ("Splitter: an upload writes segments and the manifest, publishes 9 tasks, then the marker", c("test_splitter_app.py"), st("test_splitter_app")),
        ("Splitter: other names, repeats and non-video publish nothing", c("test_splitter_app.py"), st("test_splitter_app")),
        ("Worker: only the task that completes the set publishes FinalizeJob", c("test_worker_app.py"), st("test_worker_app")),
        ("Finalizer: one MP4 per rendition, then done.json; repeats do no work", c("test_finalizer_app.py"), st("test_finalizer_app")),
        ("Cloud: upload → one MP4 per rendition at source length and preset size", c("test_pipeline_cloud.py"), st("test_pipeline_cloud")),
    ])
    body = (
        f'<p>{chip("code done")} {chip("deploy pending")} The splitter and finalizer become Cloud Run services. An upload starts the job, '
        "and the worker that finishes the last task starts the finalizer. Highlighted boxes and arrows are new.</p>"
        + _figure(stage2_map(), "Stage 2. The publish script is gone: Eventarc starts the splitter, and the last "
                  "worker sends FinalizeJob. There's no database yet, so the job's state is in object names.")
        + '<h2 class="sub">Job state without a database</h2>' + markers
        + '<h2 class="sub">Fan-in</h2>'
        + _figure(fan_in, "Each worker counts outputs after its own upload. Only a worker that sees the full set "
                  "publishes. Two workers can both see it and both publish; the finalizer's done.json check absorbs the repeat.")
        + '<h2 class="sub">Decisions</h2>' + decisions
        + '<h2 class="sub">Infrastructure added</h2>' + resources
        + identities_section()
        + life_of_finalize_job()
        + '<h2 class="sub">Runbook</h2>'
        + _figure(runbook_map(PIPE_RUNBOOK, "Stage 2 runbook"), "A fresh apply: Stage 1 is torn down, and the stack "
                  "now lives in infra/, one file per component.")
        + '<h2 class="sub">Evals (gate)</h2>' + evals
        + "<p>Out of scope: Firestore, job status and progress, API, gateway, UI, a separate outputs bucket, signed URLs.</p>"
    )
    nav = f'<a href="{esc(overview_url)}">← Architecture overview</a>'
    if "stage1" in urls:
        nav += f' · <a href="{esc(urls["stage1"])}">Stage 1: MVP</a>'
    return page(
        "Stage 2: Pipeline",
        "Upload in, one MP4 per rendition out. Splitter on Eventarc, worker fan-in, finalizer.",
        nav,
        body,
        "docs/stages/02-pipeline.md",
    )


def roadmap_html() -> str:
    stages = [
        ("0. Local", "Transcode logic, splitter, finalizer and a local runner", "done"),
        ("1. MVP", "Worker on Cloud Run, fed by Pub/Sub push, with Terraform", "done"),
        ("2. Pipeline", "Splitter on Eventarc, finalizer, outputs in GCS", "code done"),
        ("3. Jobs", "API and Firestore state, progress counter", "planned"),
        ("4. Public", "Gateway with Firebase auth, UI, per-user limits", "planned"),
        ("5. Scale", "Load tests and failure injection", "planned"),
    ]
    trs = "".join(
        f"<tr><td>{esc(name)}</td><td>{esc(desc)}</td><td>{chip(status)}</td></tr>"
        for name, desc, status in stages
    )
    return (
        "<table><thead><tr><th>Stage</th><th>Adds</th><th>Status</th></tr></thead>"
        f"<tbody>{trs}</tbody></table>"
    )


def overview(urls: dict, rows: list[dict]) -> str:
    nav = '<span class="tm">Architecture overview</span>'
    cards = []
    for key, title in TITLES.items():
        spec = SPECS[key]
        href = urls.get(key, "#")
        cards.append(
            f'<a class="card" href="{esc(href)}"><b>{esc(title)}</b>{chip(spec["status"])}'
            f'<p>{esc(spec["lede"])}</p></a>'
        )
    counts = {s: sum(r["status"] == s for r in rows) for s in ("passed", "failed", "error", "skipped")}
    stats = (
        f'<p>Live run: {len(rows)} tests, {counts["passed"]} passed, '
        f'{counts["failed"] + counts["error"]} failed, {counts["skipped"]} skipped.</p>'
    )
    layers = [
        ("L1", "Contracts: keys, presets, messages, job statuses, percent"),
        ("L2", "Media: segments cover the source; renditions match presets"),
        ("L3", "Pipeline: one MP4 per rendition, at source length"),
        ("L4", "API and security: auth, ownership, rate limits, signed policy"),
        ("L5", "Failure injection: duplicates, killed workers, poison input"),
        ("L6", "UI end to end: sign in, upload, poll to DONE"),
        ("L7", "Load: p95 completion, tasks per second, gateway latency"),
    ]
    layer_rows = "".join(
        f"<tr><td>{lid}</td><td>{esc(desc)}</td><td>{chip(LAYER_STATUS[lid])}</td></tr>"
        for lid, desc in layers
    )
    body = (
        _figure(system_map(frozenset(), urls, "System map. Each component links to its own page."),
                "The whole system. Each component links to its own page. Dashed lines are the user's direct uploads; "
                "everything else is service to service.")
        + '<h2>Components</h2><div class="grid">' + "".join(cards) + "</div>"
        + '<h2>Roadmap</h2>' + roadmap_html()
        + (f'<p>Stage pages: <a href="{esc(urls["stage1"])}">Stage 1: MVP</a></p>' if "stage1" in urls else "")
        + '<h2>Job lifecycle</h2>' + state_machine()
        + '<h2>How it is tested</h2>'
        + "<table><thead><tr><th>Layer</th><th>What it proves</th><th>Status</th></tr></thead>"
        + f"<tbody>{layer_rows}</tbody></table>" + stats
        + '<h2>Decisions</h2><table><tbody>'
        + "<tr><td>Identity</td><td>Firebase Auth, Google sign-in only. Outside users need no GCP role.</td></tr>"
        + "<tr><td>Gateway</td><td>Verifies the token. Per-user limits live in the API, using Firestore counters, so the project still scales to zero.</td></tr>"
        + "<tr><td>Uploads</td><td>The browser posts straight to storage with a signed policy. No video bytes pass through Cloud Run.</td></tr>"
        + "<tr><td>Progress</td><td>Polling with ETags. Most polls return 304.</td></tr>"
        + "</tbody></table>"
    )
    return page(
        "Transcode: architecture",
        "Async video transcoding on Cloud Run and Pub/Sub, open to any user with a Google account. Start here.",
        nav,
        body,
        "docs/stages/target/architecture.md, docs/stages/target/evals.md, services/*/SPEC.md",
    )


def main() -> None:
    urls = json.loads(URLS_FILE.read_text()) if URLS_FILE.exists() else {}
    overview_url = urls.get("overview", "#")
    rows = load_junit()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "overview.html").write_text(overview(urls, rows))
    pages = component_pages(urls, overview_url, rows)
    for key in SPECS:
        (OUT / f"{key}.html").write_text(pages[key])
    (OUT / "stage1.html").write_text(stage1_page(urls, overview_url, rows))
    (OUT / "stage2.html").write_text(stage2_page(urls, overview_url, rows))
    print(f"wrote {len(SPECS) + 3} pages to {OUT}")


if __name__ == "__main__":
    main()
