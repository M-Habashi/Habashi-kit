#!/usr/bin/env python3
"""Render Habashi-kit/job reports as themed HTML cards or plain text.

Subcommands:
  card <payload.json | ->   Render any report payload (checklist, kv, table, list, note, job blocks).
  job --status S --title T  One job's row: ID, status, company, position, date and time.
  preflight --workspace W   Inspect a workspace + tools and render the Step 1 preflight checklist.
  tools                     Check the three required tools: BrowserOS Neo, the Cua Driver, helper tools.
  next --workspace W        Show the single next step ("start" / "what's next"); --json adds `action`.
  ledger --workspace W      Render the application ledger (latest state per role).

Exit codes: 0 = rendered and ready, 2 = preflight/tools found a blocker (missing required
documents, or a required tool not usable), 1 = usage or input error.
"""

from __future__ import annotations

import argparse
import html
import importlib.util
import json
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import toolcheck  # noqa: E402

JOB_ROOT = Path(__file__).resolve().parents[2]
LEDGER_PATH = JOB_ROOT / "scripts" / "ledger" / "ledger.py"
NEO_DIR = JOB_ROOT / "scripts" / "neo"

# status -> (tone, text-mode label)
STATUS = {
    "ok": ("success", "OK"),
    "missing": ("danger", "MISSING"),
    "blocked": ("danger", "BLOCKED"),
    "warn": ("warning", "CHECK"),
    "pending": ("info", "PENDING"),
    "optional": ("muted", "OPTIONAL"),
    "skipped": ("muted", "SKIPPED"),
    # ledger statuses
    "verified": ("success", "VERIFIED"),
    "submitted": ("success", "SUBMITTED"),
    "submitted_reported": ("success", "REPORTED"),
    "submission_attempted": ("info", "ATTEMPTED"),
    "reserved": ("info", "RESERVED"),
    "outcome_unknown": ("warning", "UNKNOWN"),
    "filled": ("warning", "FILLED"),
}
# The job card's single indicator: filled (orange), blocked (red), submitted (green).
JOB_STATUSES = ("filled", "blocked", "submitted")
TONES = {
    "success": "var(--hk-ok)",
    "danger": "var(--hk-bad)",
    "warning": "var(--hk-warn)",
    "info": "var(--hk-info)",
    "muted": "var(--hk-muted)",
}
ICONS = {
    "success": '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    "danger": '<path d="M7 7l10 10M17 7L7 17"/>',
    "warning": '<path d="M12 6v7"/><path d="M12 17.5h.01"/>',
    "info": '<path d="M12 7v5l3 2"/>',
    "muted": '<path d="M7 12h10"/>',
}
BLOCK_TYPES = {"checklist", "kv", "table", "list", "note", "job", "progress"}

CSS = """
:where(:root){color-scheme:light dark}
:root{--hk-fb-fg:#1f2328;--hk-fb-muted:#59636e;--hk-fb-ok:#116329;--hk-fb-bad:#a40e26;--hk-fb-warn:#7d4e00;--hk-fb-info:#0550ae}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]):not(.light){--hk-fb-fg:#e6edf3;--hk-fb-muted:#9198a1;--hk-fb-ok:#3fb950;--hk-fb-bad:#ff7b72;--hk-fb-warn:#d29922;--hk-fb-info:#58a6ff}}
:root[data-theme="dark"],:root.dark{--hk-fb-fg:#e6edf3;--hk-fb-muted:#9198a1;--hk-fb-ok:#3fb950;--hk-fb-bad:#ff7b72;--hk-fb-warn:#d29922;--hk-fb-info:#58a6ff}
.hk{--hk-fg:var(--foreground,var(--hk-fb-fg));--hk-muted:var(--muted-foreground,var(--hk-fb-muted));--hk-line:var(--border,rgba(127,127,127,.3));--hk-card:var(--card,transparent);--hk-ok:var(--success,var(--hk-fb-ok));--hk-bad:var(--destructive,var(--hk-fb-bad));--hk-warn:var(--warning,var(--hk-fb-warn));--hk-info:var(--info,var(--hk-fb-info))}
.hk{font-family:var(--font-sans,system-ui,-apple-system,"Segoe UI",sans-serif);color:var(--hk-fg);display:flex;flex-direction:column;gap:14px;font-size:14px;line-height:1.45}
.hk *{box-sizing:border-box}
.hd{display:flex;flex-wrap:wrap;align-items:center;gap:8px 10px}
.hd h1{font-size:16px;font-weight:600;margin:0}
.sub{color:var(--hk-muted);font-size:13px;margin-top:-8px}
.pill{display:inline-flex;align-items:center;font-size:12px;font-weight:600;padding:2px 8px;border-radius:999px;white-space:nowrap;color:var(--t);background:color-mix(in srgb,var(--t) 14%,transparent);border:1px solid color-mix(in srgb,var(--t) 28%,transparent)}
.sec h2{font-size:12px;font-weight:600;letter-spacing:.04em;text-transform:uppercase;color:var(--hk-muted);margin:0 0 6px}
.box{background:var(--hk-card);border:1px solid var(--hk-line);border-radius:var(--radius,10px);padding:6px 16px}
.row{display:flex;align-items:flex-start;gap:10px;padding:9px 0;border-top:1px solid var(--hk-line)}
.row:first-child{border-top:0}
.ic{flex:none;width:20px;height:20px;border-radius:50%;display:grid;place-items:center;color:var(--t);background:color-mix(in srgb,var(--t) 15%,transparent);margin-top:1px}
.ic svg{width:13px;height:13px}
.tx{flex:1;min-width:0}
.lb{font-weight:500;overflow-wrap:anywhere}
.dt{color:var(--hk-muted);font-size:13px;overflow-wrap:anywhere}
.kv{display:grid;grid-template-columns:minmax(90px,max-content) 1fr;gap:6px 16px;padding:10px 0;margin:0}
.kv dt{color:var(--hk-muted)}
.kv dd{margin:0;overflow-wrap:anywhere}
.tw{overflow-x:auto;padding:4px 0}
table{border-collapse:collapse;width:100%;font-size:13px}
th{text-align:left;font-weight:600;color:var(--hk-muted);padding:6px 10px 6px 0;white-space:nowrap}
td{padding:7px 10px 7px 0;border-top:1px solid var(--hk-line);vertical-align:top}
ul.ls{margin:0;padding:10px 0 10px 18px;display:flex;flex-direction:column;gap:4px}
.jobs{border:1px solid var(--hk-line);border-radius:var(--radius,10px);background:var(--hk-card);overflow-x:auto}
.jb{width:100%;border-collapse:collapse;font-size:13.5px}
.jb td{padding:9px 14px;border-top:1px solid var(--hk-line);white-space:nowrap;vertical-align:middle}
.jb tr:first-child td{border-top:0}
.jb td.n{width:1%;padding-right:0;color:var(--hk-muted);text-align:right;font-variant-numeric:tabular-nums}
.jb td.i{font-family:var(--font-mono,ui-monospace,"Cascadia Mono",Consolas,monospace);font-size:12px;color:var(--hk-muted)}
.jb td.s{color:var(--t);font-weight:600}
.jb td.c{font-weight:500}
.jb td.j{width:100%}
.jb td.j a{color:inherit;text-decoration:none}
.jb td.j a:hover{text-decoration:underline}
.jb .w{color:var(--hk-muted)}
.jb td.d{text-align:right;color:var(--hk-muted);font-variant-numeric:tabular-nums}
.jb td.d span{white-space:nowrap}
.jb td.br{display:none}
@media (max-width:560px){
.jb,.jb tbody{display:block}
.jb tr{display:flex;flex-wrap:wrap;align-items:baseline;column-gap:10px;padding:9px 12px;border-top:1px solid var(--hk-line)}
.jb tr:first-child{border-top:0}
.jb td{display:block;padding:0;border:0;width:auto}
.jb td.n{width:auto;min-width:16px}
.jb td.d{margin-left:auto}
.jb td.br{display:block;order:1;flex-basis:100%;height:3px}
.jb td.c,.jb td.j{order:2;white-space:normal}
.jb td.c{padding-left:26px}
.jb td.j{flex:1;min-width:0}
.jb td.j::before{content:"· ";color:var(--hk-muted)}
.jb td.c+td.j{margin-left:-6px}
.jb .w{display:none}}
.pg{display:flex;flex-direction:column;gap:8px}
.pg-h{display:flex;justify-content:space-between;align-items:baseline;gap:12px}
.pg-h b{font-weight:600}
.pg-h span{color:var(--hk-muted);font-size:13px;font-variant-numeric:tabular-nums;white-space:nowrap}
.pg-s{display:flex;gap:10px}
.st{flex:1;min-width:0;display:flex;flex-direction:column;gap:6px}
.bar{display:flex;gap:2px;height:6px;border-radius:3px;overflow:hidden}
.bar i{flex:1;background:var(--hk-line)}
.bar i.on{background:var(--hk-ok)}
.cap{font-size:12px;color:var(--hk-muted);font-variant-numeric:tabular-nums}
.cap span{opacity:.8;white-space:nowrap}
.st.now .cap{color:var(--hk-fg);font-weight:600}
.note{border-left:3px solid var(--t);background:color-mix(in srgb,var(--t) 10%,transparent);border-radius:var(--radius,10px);padding:10px 14px}
"""


# --------------------------------------------------------------------------- payload helpers

def tone_of(status: str) -> str:
    return STATUS.get(str(status).lower(), ("muted", ""))[0]


def label_of(status: str) -> str:
    key = str(status).lower()
    return STATUS.get(key, ("muted", key.upper() or "-"))[1]


def validate(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict) or not str(payload.get("title", "")).strip():
        raise ValueError("Payload must be a JSON object with a non-empty 'title'.")
    blocks = payload.get("blocks", [])
    if not isinstance(blocks, list):
        raise ValueError("'blocks' must be a list.")
    for i, block in enumerate(blocks):
        if not isinstance(block, dict) or block.get("type") not in BLOCK_TYPES:
            raise ValueError(f"Block {i} needs a 'type' in {sorted(BLOCK_TYPES)}.")
        if block["type"] == "job" and str(block.get("status", "")).lower() not in JOB_STATUSES:
            raise ValueError(f"Job block {i} needs 'status' in {list(JOB_STATUSES)}.")
    return payload


def summary_badge(payload: dict[str, Any]) -> tuple[str, str] | None:
    """Return (text, tone) for the header pill; explicit 'badge'/'tone' win."""
    if payload.get("badge"):
        return str(payload["badge"]), str(payload.get("tone", "info"))
    if any(b.get("type") == "progress" for b in payload.get("blocks", [])):
        return None  # the progress bar already says how far along it is
    statuses = [
        str(item.get("status", "")).lower()
        for block in payload.get("blocks", [])
        if block.get("type") == "checklist"
        for item in block.get("items", [])
    ]
    if not statuses:
        return None
    bad = sum(s in ("missing", "blocked") for s in statuses)
    warn = sum(s == "warn" for s in statuses)
    if bad:
        return f"{bad} missing" if all(s != "blocked" for s in statuses) else f"{bad} blocking", "danger"
    if warn:
        return f"{warn} to check", "warning"
    return "Ready", "success"


# --------------------------------------------------------------------------- HTML

def esc(value: Any) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def pill(text: str, tone: str) -> str:
    return f'<span class="pill" style="--t:{TONES.get(tone, TONES["muted"])}">{esc(text)}</span>'


def job_where(block: dict[str, Any]) -> str:
    return " · ".join(str(block[k]) for k in ("employer", "location") if block.get(k))


def when(value: Any) -> str:
    """'2026-11-26 23:58' (or ISO, UTC converted to local time) -> 'Nov, 26 - 23:58'; a bare date -> 'Nov, 26'."""
    raw = str(value or "").strip()
    try:
        moment = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return raw
    if moment.tzinfo:
        moment = moment.astimezone()
    day = f"{moment:%b}, {moment.day}"
    return day if len(raw) <= 10 else f"{day} - {moment:%H:%M}"


def job_cells(block: dict[str, Any]) -> list[str]:
    """ID, status, company, position, date and time: the column order of every job row."""
    position = " - ".join(str(block[k]) for k in ("title", "location") if block.get(k))
    return [str(block.get("id") or "-"), label_of(block.get("status", "")).title(),
            str(block.get("employer") or "-"), position, when(block.get("date"))]


def render_jobs_html(blocks: list[dict[str, Any]]) -> str:
    """Jobs as one-line rows of a single table; on a phone the text wraps so the date stays in view."""
    rows = []
    for number, block in enumerate(blocks, 1):
        ident, status, company, _, moment = job_cells(block)
        stamp = " ".join(f"<span>{esc(part)}</span>" for part in moment.split(" - ", 1))
        stamp = stamp.replace("</span> <span>", "</span> <span>- ", 1)
        title = esc(block.get("title", ""))
        if block.get("url"):
            title = f'<a href="{esc(block["url"])}" target="_blank" rel="noopener">{title}</a>'
        place = f'<span class="w"> · {esc(block["location"])}</span>' if block.get("location") else ""
        rows.append(
            f'<tr><td class="n">{number}.</td><td class="i">{esc(ident)}</td>'
            f'<td class="s" style="--t:{TONES[tone_of(block.get("status", ""))]}">{esc(status)}</td>'
            f'<td class="c">{esc(company)}</td><td class="j">{title}{place}</td><td class="d">{stamp}</td><td class="br"></td></tr>')
    return f'<div class="jobs"><table class="jb"><tbody>{"".join(rows)}</tbody></table></div>'


def progress_counts(block: dict[str, Any]) -> tuple[int, int]:
    steps = block.get("steps", [])
    return sum(int(s.get("done", 0)) for s in steps), sum(int(s.get("total", 0)) for s in steps)


def render_progress_html(block: dict[str, Any]) -> str:
    """A segmented bar: one segment per item, grouped by step; the first unfinished step is bold."""
    done, total = progress_counts(block)
    current = next((i for i, s in enumerate(block.get("steps", [])) if s.get("done", 0) < s.get("total", 0)), None)
    groups = []
    for i, step in enumerate(block.get("steps", [])):
        n, of = int(step.get("done", 0)), int(step.get("total", 0))
        segs = "".join(f'<i class="on"></i>' if j < n else "<i></i>" for j in range(of))
        groups.append(f'<div class="st{" now" if i == current else ""}"><div class="bar">{segs}</div>'
                      f'<div class="cap">{i + 1}. {esc(step.get("label", ""))} <span>{n}/{of}</span></div></div>')
    return (f'<div class="pg"><div class="pg-h"><b>{esc(block.get("label", "Getting started"))}</b>'
            f'<span>{done} of {total} done</span></div><div class="pg-s">{"".join(groups)}</div></div>')


def render_block_html(block: dict[str, Any]) -> str:
    kind = block["type"]
    if kind == "job":
        return render_jobs_html([block])
    if kind == "progress":
        return render_progress_html(block)
    heading = f'<h2>{esc(block["heading"])}</h2>' if block.get("heading") else ""
    if kind == "note":
        tone = block.get("tone", "info")
        return f'<div class="sec">{heading}<div class="note" style="--t:{TONES.get(tone, TONES["info"])}">{esc(block.get("text", ""))}</div></div>'
    if kind == "checklist":
        rows = []
        for item in block.get("items", []):
            tone = tone_of(item.get("status", ""))
            color = TONES[tone]
            detail = f'<div class="dt">{esc(item["detail"])}</div>' if item.get("detail") else ""
            rows.append(
                f'<div class="row"><span class="ic" style="--t:{color}"><svg viewBox="0 0 24 24" fill="none" '
                f'stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round">{ICONS[tone]}</svg></span>'
                f'<div class="tx"><div class="lb">{esc(item.get("label", ""))}</div>{detail}</div>'
                f'{pill(label_of(item.get("status", "")).title(), tone)}</div>'
            )
        body = "".join(rows) or '<div class="row"><div class="dt">Nothing to show.</div></div>'
    elif kind == "kv":
        pairs = "".join(f"<dt>{esc(k)}</dt><dd>{esc(v)}</dd>" for k, v in block.get("rows", []))
        body = f'<dl class="kv">{pairs}</dl>'
    elif kind == "table":
        cols = [str(c) for c in block.get("columns", [])]
        status_idx = {i for i, c in enumerate(cols) if c.strip().lower() == "status"}
        head = "".join(f"<th>{esc(c)}</th>" for c in cols)
        rows = []
        for row in block.get("rows", []):
            cells = []
            for i, cell in enumerate(row):
                if i in status_idx and str(cell).lower() in STATUS:
                    cells.append(f"<td>{pill(label_of(cell).title(), tone_of(cell))}</td>")
                else:
                    cells.append(f"<td>{esc(cell)}</td>")
            rows.append("<tr>" + "".join(cells) + "</tr>")
        if not rows:
            rows.append(f'<tr><td colspan="{max(len(cols), 1)}" class="dt">Nothing recorded yet.</td></tr>')
        body = f'<div class="tw"><table><thead><tr>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'
    else:  # list
        items = "".join(f"<li>{esc(x)}</li>" for x in block.get("items", []))
        body = f'<ul class="ls">{items}</ul>'
    return f'<div class="sec">{heading}<div class="box">{body}</div></div>'


def render_html(payload: dict[str, Any]) -> str:
    payload = validate(payload)
    badge = summary_badge(payload)
    jobs_only = all(b["type"] == "job" for b in payload.get("blocks", [])) and payload.get("blocks")
    header = "" if jobs_only else f'<div class="hd"><h1>{esc(payload["title"])}</h1>{pill(*badge) if badge else ""}</div>'
    sub = f'<div class="sub">{esc(payload["subtitle"])}</div>' if payload.get("subtitle") and not jobs_only else ""
    parts, run = [], []
    for block in payload.get("blocks", []) + [{"type": "end"}]:
        if block["type"] == "job":
            run.append(block)
            continue
        if run:
            parts.append(render_jobs_html(run))
            run = []
        if block["type"] != "end":
            parts.append(render_block_html(block))
    blocks = "".join(parts)
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{esc(payload['title'])}</title><style>{CSS}</style></head>"
        f'<body><div class="hk">{header}{sub}{blocks}</div></body></html>'
    )


# --------------------------------------------------------------------------- plain text

def render_text(payload: dict[str, Any]) -> str:
    payload = validate(payload)
    badge = summary_badge(payload)
    jobs = [b for b in payload.get("blocks", []) if b["type"] == "job"]
    if jobs and len(jobs) == len(payload["blocks"]):
        rows = [[f"{n}."] + job_cells(b) for n, b in enumerate(jobs, 1)]
        widths = [max(len(r[i]) for r in rows) for i in range(6)]
        return "".join("  ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip() + "\n" for r in rows)
    lines = [payload["title"] + (f"  [{badge[0]}]" if badge else "")]
    if payload.get("subtitle"):
        lines.append(str(payload["subtitle"]))
    for block in payload.get("blocks", []):
        lines.append("")
        if block.get("heading"):
            lines.append(str(block["heading"]))
        kind = block["type"]
        if kind == "checklist":
            width = max((len(label_of(i.get("status", ""))) for i in block.get("items", [])), default=2)
            for item in block.get("items", []):
                line = f"  {label_of(item.get('status', '')).ljust(width)}  {item.get('label', '')}"
                if item.get("detail"):
                    line += f" - {item['detail']}"
                lines.append(line)
        elif kind == "kv":
            rows = block.get("rows", [])
            width = max((len(str(k)) for k, _ in rows), default=0)
            lines.extend(f"  {str(k).ljust(width)}  {v}" for k, v in rows)
        elif kind == "table":
            cols = [str(c) for c in block.get("columns", [])]
            rows = [[str(c) for c in r] for r in block.get("rows", [])]
            if not rows:
                lines.append("  Nothing recorded yet.")
                continue
            widths = [max(len(cols[i]), *(len(r[i]) for r in rows if i < len(r))) for i in range(len(cols))]
            lines.append("  " + "  ".join(c.ljust(w) for c, w in zip(cols, widths)).rstrip())
            for r in rows:
                lines.append("  " + "  ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip())
        elif kind == "list":
            lines.extend(f"  - {x}" for x in block.get("items", []))
        elif kind == "progress":
            done, total = progress_counts(block)
            lines.append(f"{block.get('label', 'Getting started')}  {'▰' * done}{'▱' * (total - done)}  {done} of {total} done")
            lines.append("  " + "   ".join(f"{i}. {s.get('label', '')} {s.get('done', 0)}/{s.get('total', 0)}"
                                           for i, s in enumerate(block.get("steps", []), 1)))
        else:  # note
            lines.append(f"  NOTE: {block.get('text', '')}")
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- preflight

PLACEHOLDER = re.compile(r"<[^<>\n]{2,}>")
PROFILE_REQUIRED = ("Full Name", "Email", "Phone", "Location", "LinkedIn")
ANSWERS_REQUIRED = (
    "Authorized to Work in Target Country Today?",
    "Will You Now or in the Future Require Visa Sponsorship?",
    "Earliest Available Start Date",
    "Salary Expectation Rule",
    "Target Roles",
    "Target Locations / Work Mode",
)


def field_value(text: str, label: str) -> str | None:
    match = re.search(rf"^\s*-\s*\*\*{re.escape(label)}\*\*\s*:\s*(.*)$", text, flags=re.MULTILINE)
    return match.group(1).strip() if match else None


def unfilled(text: str, labels: tuple[str, ...]) -> list[str]:
    out = []
    for label in labels:
        value = field_value(text, label)
        if value is None or not value.strip("` ") or PLACEHOLDER.search(value):
            out.append(label)
    return out


PLAIN_NAMES = {
    "Full Name": "full name", "Email": "email", "Phone": "phone", "Location": "city/location",
    "LinkedIn": "LinkedIn link",
    "Authorized to Work in Target Country Today?": "work authorization",
    "Will You Now or in the Future Require Visa Sponsorship?": "visa sponsorship",
    "Earliest Available Start Date": "start date", "Salary Expectation Rule": "salary preference",
    "Target Roles": "jobs you want", "Target Locations / Work Mode": "where you want to work",
    "Companies to Prefer": "companies to look at first", "Companies to Avoid": "companies to skip",
}


def check_md(path: Path, labels: tuple[str, ...], name: str, purpose: str) -> dict[str, str]:
    if not path.is_file():
        return {"label": name, "status": "missing", "detail": "Not set up yet. I'll create it."}
    text = path.read_text(encoding="utf-8")
    missing = unfilled(text, labels)
    if missing:
        return {"label": name, "status": "missing",
                "detail": "Still needed: " + ", ".join(PLAIN_NAMES.get(m, m) for m in missing)}
    if PLACEHOLDER.findall(text):
        return {"label": name, "status": "warn", "detail": "A few optional details are still blank."}
    return {"label": name, "status": "ok", "detail": ""}


def module_ok(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def parse_tool(spec: str) -> dict[str, str]:
    """NAME=STATUS[:DETAIL] -> checklist item."""
    name, sep, rest = spec.partition("=")
    status, _, detail = rest.partition(":")
    status = status.strip().lower()
    if not sep or not name.strip() or status not in STATUS:
        raise ValueError(f"--tool expects NAME=STATUS[:DETAIL] with STATUS in {sorted(STATUS)}; got {spec!r}")
    return {"label": name.strip(), "status": status, "detail": detail.strip()}


def preflight_payload(workspace: Path, tools: list[str] | None = None, system: bool = True,
                      live: bool = False, neo_url: str = toolcheck.NEO_URL_DEFAULT,
                      neo_agent: str | None = None, fix: bool = False) -> dict[str, Any]:
    """Getting started, in order: 1. Tools, 2. Documents, 3. Your information."""
    sections = setup_sections(workspace, tools_block(tools, system, live, neo_url, neo_agent, fix))
    blocks: list[dict[str, Any]] = [progress_block(sections), *sections]
    todo = user_todo(sections[0])
    if todo:
        blocks.append(todo)
    if blocking(blocks):
        blocks.append({"type": "note", "tone": "danger", "text": TOOLS_BLOCKED})
    return {"title": "Setup check", "blocks": blocks}


def setup_unfinished(blocks: list[dict[str, Any]]) -> bool:
    """True while a document or information item (steps 2-3) isn't done."""
    return any(i["status"] not in DONE + ("optional",) for b in blocks
               if b.get("heading") in ("2. Documents", "3. Your information") for i in b["items"])


def pdfs_in(workspace: Path) -> list[Path]:
    docs = workspace / "docs"
    return sorted(docs.glob("*.pdf")) if docs.is_dir() else []


def converted(pdf: Path) -> bool:
    md = pdf.with_suffix(".md")
    return md.is_file() and md.stat().st_mtime >= pdf.stat().st_mtime


def document_items(workspace: Path) -> list[dict[str, str]]:
    """Step 2. Only the resume needs the user (red); the agent reads it and fills the profile
    (and, silently, the cover-letter settings) itself, so that line just says so (pending)."""
    pdfs = pdfs_in(workspace)
    profile = check_md(workspace / "profile.md", PROFILE_REQUIRED, "", "")["status"]
    if not pdfs:
        mine = {"status": "pending", "detail": "After you share your resume."}
    elif profile in DONE and all(converted(p) for p in pdfs):
        mine = {"status": "ok", "detail": ""}
    else:
        mine = {"status": "pending", "detail": "I'll fill this in from your resume."}
    return [
        {"label": "Your resume", "status": "ok" if pdfs else "missing",
         "detail": "" if pdfs else "Please share it as a PDF, with any extras below."},
        {"label": "Your profile", **mine},
        {"label": "Extras (if you have them)", "status": "optional",
         "detail": "Certificates or licenses, transcripts, a cover-letter template, portfolio"},
    ]


def info_items(workspace: Path) -> list[dict[str, str]]:
    """Step 3: what only the user can tell, asked in one message (the `ask_info` card)."""
    answers_path = workspace / "answers.md"
    answers = answers_path.read_text(encoding="utf-8") if answers_path.is_file() else ""
    answered = answers_path.is_file() and not unfilled(answers, ANSWERS_REQUIRED)
    plan_ok = bool(answer_value(answers, SEARCH_CONFIRMED))
    return [
        {"label": "Your answers", "status": "ok" if answered else "pending",
         "detail": "" if answered else "Work authorization, start date, salary. I'll ask in one message."},
        {"label": "Your search plan", "status": "ok" if plan_ok else "pending",
         "detail": "" if plan_ok else "Jobs, places and companies, in the same message."},
    ]


def setup_sections(workspace: Path, tools: dict[str, Any]) -> list[dict[str, Any]]:
    return [dict(tools, heading="1. Tools"),
            {"type": "checklist", "heading": "2. Documents", "items": document_items(workspace)},
            {"type": "checklist", "heading": "3. Your information", "items": info_items(workspace)}]


DONE = ("ok", "warn")  # "warn" = only optional details are blank
STEP_LABELS = ("Tools", "Documents", "Your info")  # short, so the bar fits a phone


def progress_block(sections: list[dict[str, Any]]) -> dict[str, Any]:
    steps = []
    for section in sections:
        counted = [i for i in section["items"] if i["status"] != "optional"]
        steps.append({"label": STEP_LABELS[len(steps)] if len(steps) < len(STEP_LABELS) else section["heading"],
                      "done": sum(i["status"] in DONE for i in counted), "total": len(counted)})
    return {"type": "progress", "label": "Getting started", "steps": steps}


def user_todo(tools: dict[str, Any]) -> dict[str, Any] | None:
    """Every step only the user can do for the tools, in one list, so they are asked once."""
    steps = [i["todo"] for i in tools["items"] if i.get("todo")]
    if not steps:
        return None
    return {"type": "list", "heading": 'Please do these, then say "done"', "items": steps}


# --------------------------------------------------------------------------- what's next

OPEN_STATUSES = ("reserved", "submission_attempted", "outcome_unknown")


def plural(n: int, word: str = "application") -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def next_payload(workspace: Path, system: bool = True, neo_url: str = toolcheck.NEO_URL_DEFAULT,
                 neo_agent: str | None = None) -> dict[str, Any]:
    """Pick the single next step from the current state. `action` tells the agent what to do;
    the card tells the user in plain words. Setup runs in order: tools, documents, information."""
    sections = setup_sections(workspace, tools_block(None, system, False, neo_url, neo_agent))
    progress = progress_block(sections)
    done, total = progress_counts(progress)

    def step(action: str, text: str, rows: list[list[str]] | None = None,
             extra: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        blocks: list[dict[str, Any]] = [progress] if done < total else []
        if rows:
            blocks.append({"type": "kv", "rows": rows})
        blocks += extra or []
        blocks.append({"type": "note", "tone": "info", "text": text})
        return {"title": "What's next", "action": action, "blocks": blocks}

    tools = sections[0]
    if blocking([tools]):
        todo = user_todo(tools)
        if todo:
            return step("fix_tools", "I need these before I can apply. Do them all, then say \"done\".", extra=[todo])
        return step("fix_tools", "I'll set up the missing tools myself first.")

    docs = {i["label"]: i for i in sections[1]["items"]}
    if docs["Your resume"]["status"] == "missing":
        return step("share_resume", "Please share your resume as a PDF, plus any of these if you have them: "
                                    "certificates or licenses, transcripts, references, portfolio. All at once is best.")
    if docs["Your profile"]["status"] not in DONE:
        return step("fill_from_resume", "I'll read your documents and fill in your profile myself. "
                                        "Then I'll ask my few questions in one message.")

    answers = (workspace / "answers.md").read_text(encoding="utf-8") if (workspace / "answers.md").is_file() else ""
    if any(i["status"] not in DONE for i in sections[2]["items"]):
        return step("ask_info", "Please fill in anything marked \"Not set yet\" and correct anything wrong, "
                                "all in one reply. Then I'll start searching.",
                    [[PLAIN_NAMES.get(label, label).capitalize(), answer_value(answers, label) or "Not set yet"]
                     for label in INFO_QUESTIONS])

    lg = load_ledger_module()
    ledger_path, rules_path = lg.resolve_paths(workspace, None)
    latest = lg.collapse_latest(lg.read_records(ledger_path), lg.load_alias_map(rules_path))
    status = lambda e: str(e.get("status", "")).lower()
    verified = sum(status(e) == "verified" for e in latest)
    waiting = [e for e in latest if status(e) == "blocked"]
    open_apps = [e for e in latest if status(e) in OPEN_STATUSES]
    rows = [["Applications sent", str(verified)], ["Waiting on you", str(len(waiting))]] if latest else None
    names = lambda entries: ", ".join(str(e.get("employer", "")) for e in entries[:3]) + ("..." if len(entries) > 3 else "")
    if waiting:
        return step("answer_waiting", f"{plural(len(waiting))} {'needs' if len(waiting) == 1 else 'need'} an answer from you ({names(waiting)}). "
                                      "I'll ask all the questions in one message.", rows)
    if open_apps:
        return step("finish_open", f"I'll finish or confirm {plural(len(open_apps), 'open application')}: {names(open_apps)}.", rows)
    roles = answer_value(answers, "Target Roles") or "matching"
    return step("find_jobs", f"I'll look for new {roles} jobs and show you a short list to approve.", rows)


SEARCH_CONFIRMED = "Search Plan Confirmed On"
# Step 3, asked in one message: the search plan first, then the standard answers.
INFO_QUESTIONS = ("Target Roles", "Target Locations / Work Mode", "Companies to Prefer", "Companies to Avoid",
                  "Authorized to Work in Target Country Today?", "Will You Now or in the Future Require Visa Sponsorship?",
                  "Earliest Available Start Date", "Salary Expectation Rule")


def answer_value(text: str, label: str) -> str:
    """A filled answers.md value, or "" when the field is missing or still a placeholder."""
    value = (field_value(text, label) or "").strip("` ")
    return "" if not value or PLACEHOLDER.search(value) else value


TOOLS_BLOCKED = "All three tools must work before I can apply for you."


def local_problems() -> list[str]:
    problems = []
    if not (module_ok("reportlab") and module_ok("fitz")):
        problems.append("python")
    if not shutil.which("node"):
        problems.append("node")
    elif not (NEO_DIR / "node_modules" / "jsdom").is_dir():
        problems.append("neo")
    return problems


def fix_local(problems: list[str]) -> None:
    """Agent-side setup of the helper tools; the user never runs these."""
    if "python" in problems:
        toolcheck.run_cmd([sys.executable, "-m", "pip", "install", "--quiet", "reportlab", "pymupdf"], timeout=300)
        importlib.invalidate_caches()
    if "neo" in problems:
        pnpm = shutil.which("pnpm")
        if pnpm:
            toolcheck.run_cmd([pnpm, "--dir", str(NEO_DIR), "install"], timeout=300)


HELPERS = "Helper tools"


def local_item(fix: bool = False) -> dict[str, str]:
    problems = local_problems()
    if problems and fix:
        fix_local(problems)
        problems = local_problems()
    if not problems:
        return toolcheck.item(HELPERS, "ok", "")
    if "node" in problems:
        return toolcheck.item(HELPERS, "missing", "Node.js is missing.", "Install Node.js from nodejs.org")
    return toolcheck.item(HELPERS, "pending", "Some are missing. I'll set them up.")


def tools_block(tools: list[str] | None, system: bool, live: bool, neo_url: str,
                neo_agent: str | None = None, fix: bool = False) -> dict[str, Any]:
    """All three tools are required: browser, desktop helper, helper tools."""
    if system:
        neo, cua = toolcheck.system_items(neo_url, live, neo_agent, fix)
        local = local_item(fix)
    else:
        skipped = {"label": "", "status": "skipped", "detail": "--offline"}
        neo = dict(skipped, label=toolcheck.BROWSER)
        if neo_agent and neo_agent.lower().startswith("error"):
            neo = toolcheck.item(neo["label"], "missing", "I can't connect to it.", "Close BrowserOS and open it again")
        cua = dict(skipped, label=toolcheck.CUA)
        local = dict(skipped, label=HELPERS)
    items = [neo, cua, local] + [parse_tool(t) for t in (tools or [])]
    return {"type": "checklist", "heading": "Tools", "items": items}


REQUIRED_TOOLS = (toolcheck.BROWSER, toolcheck.CUA, HELPERS)


def blocking(blocks: list[dict[str, Any]]) -> bool:
    """True when a required tool isn't ready yet (red = the user must act, pending = the agent will)."""
    return any(i["label"] in REQUIRED_TOOLS and i["status"] in ("missing", "blocked", "pending")
               for b in blocks for i in b.get("items", []))


def tools_payload(tools: list[str] | None, system: bool, live: bool, neo_url: str,
                  neo_agent: str | None = None, fix: bool = False) -> dict[str, Any]:
    block = tools_block(tools, system, live, neo_url, neo_agent, fix)
    blocks = [block]
    todo = user_todo(block)
    if todo:
        blocks.append(todo)
    if blocking(blocks):
        blocks.append({"type": "note", "tone": "danger", "text": TOOLS_BLOCKED})
    return {"title": "Tool check", "blocks": blocks}


# --------------------------------------------------------------------------- ledger

def load_ledger_module():
    spec = importlib.util.spec_from_file_location("hk_ledger", LEDGER_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("hk_ledger", module)
    spec.loader.exec_module(module)
    return module


def ledger_payload(workspace: Path, rules: Path | None = None) -> dict[str, Any]:
    lg = load_ledger_module()
    ledger_path, rules_path = lg.resolve_paths(workspace, rules)
    latest = lg.collapse_latest(lg.read_records(ledger_path), lg.load_alias_map(rules_path))
    rank = {s: i for i, s in enumerate(lg.STATUS_ORDER)}
    latest.sort(key=lambda e: (rank.get(str(e.get("status", "")).lower(), 99), str(e.get("timestamp", ""))))
    counts: dict[str, int] = {}
    for entry in latest:
        status = str(entry.get("status", "unknown")).lower()
        counts[status] = counts.get(status, 0) + 1
    kv = [["Tracked roles", str(len(latest))]] + [
        [s.replace("_", " ").capitalize(), str(counts[s])] for s in lg.STATUS_ORDER if counts.get(s)
    ]
    rows = [
        [e.get("employer", ""), e.get("role", ""), e.get("req", "") or "-", str(e.get("status", "")).lower(),
         str(e.get("timestamp", ""))[:10], lg.agents(e) or "-", e.get("receipt") or e.get("notes") or ""]
        for e in latest
    ]
    verified = counts.get("verified", 0)
    return {
        "title": "Application log",
        "badge": f"{verified} verified",
        "tone": "success" if verified else "muted",
        "blocks": [
            {"type": "kv", "heading": "Summary", "rows": kv},
            {"type": "table", "heading": "Applications",
             "columns": ["Employer", "Role", "Req", "Status", "Updated", "Done by", "Receipt / notes"], "rows": rows},
        ],
    }


def job_payload(status: str, title: str, employer: str = "", location: str = "", ident: str = "",
                day: str = "", url: str = "") -> dict[str, Any]:
    block = {"type": "job", "status": status, "title": title, "employer": employer,
             "location": location, "id": ident, "date": day, "url": url}
    return {"title": f"{title} - {label_of(status).title()}", "blocks": [block]}


# --------------------------------------------------------------------------- CLI

def emit(payload: dict[str, Any], fmt: str, out: Path | None) -> None:
    content = render_html(payload) if fmt == "html" else render_text(payload)
    if out is None:
        sys.stdout.write(content)
        return
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(content, encoding="utf-8")
    print(out.resolve())


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Render Habashi-kit/job reports as HTML cards or plain text.")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--format", choices=("html", "text"), default="html", help="Output format (default html).")
    common.add_argument("--out", type=Path, default=None, help="Write to this file and print its absolute path.")
    common.add_argument("--json", action="store_true", dest="as_json", help="Print the payload JSON instead of rendering.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_card = sub.add_parser("card", parents=[common], help="Render a payload JSON file ('-' for stdin).")
    p_card.add_argument("payload", help="Path to payload JSON, or '-' for stdin.")

    checks = argparse.ArgumentParser(add_help=False)
    checks.add_argument("--tool", action="append", default=[], metavar="NAME=STATUS[:DETAIL]",
                        help="Agent-detected item for the browser block, e.g. 'Neo reachable from this agent=ok'. Repeatable.")
    checks.add_argument("--live", action="store_true", help="Also run a read-only Cua Driver window test.")
    checks.add_argument("--neo-url", default=toolcheck.NEO_URL_DEFAULT, help="BrowserOS Neo MCP URL.")
    checks.add_argument("--offline", action="store_true", help="Skip process, network and desktop-helper checks.")
    checks.add_argument("--fix", action="store_true",
                        help="Fix agent-side problems first: open BrowserOS, start the Cua Driver, set up helper tools.")
    checks.add_argument("--neo-agent", default=None, metavar="ok|error:<message>",
                        help="Result of this agent's own Neo `tabs list` call.")

    p_tools = sub.add_parser("tools", parents=[common, checks], help="Check BrowserOS Neo, the Cua Driver and local scripts.")
    p_tools.set_defaults(workspace=None)

    p_pre = sub.add_parser("preflight", parents=[common, checks], help="Inspect a workspace + tools and render the preflight checklist.")
    p_pre.add_argument("--workspace", type=Path, default=Path("workspace"))

    p_next = sub.add_parser("next", parents=[common], help="Show the single next step (fast; no fixes, no live test).")
    p_next.add_argument("--workspace", type=Path, default=Path("workspace"))
    p_next.add_argument("--neo-agent", default=None, metavar="ok|error:<message>")
    p_next.add_argument("--neo-url", default=toolcheck.NEO_URL_DEFAULT)
    p_next.add_argument("--offline", action="store_true", help="Skip process and network checks.")

    p_job = sub.add_parser("job", parents=[common], help="One job's report card: id, job, date and one status.")
    p_job.add_argument("--status", choices=JOB_STATUSES, required=True)
    p_job.add_argument("--title", required=True, help="Job title.")
    p_job.add_argument("--employer", default="")
    p_job.add_argument("--location", default="")
    p_job.add_argument("--id", default="", help="Listing / requisition ID.")
    p_job.add_argument("--date", default=None, help="YYYY-MM-DD HH:MM (default now); shown as 'Nov, 26 - 23:58'.")
    p_job.add_argument("--url", default="", help="Posting URL; the title links to it.")

    p_led = sub.add_parser("ledger", parents=[common], help="Render the application ledger.")
    p_led.add_argument("--workspace", type=Path, default=Path("workspace"))
    p_led.add_argument("--rules", type=Path, default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "card":
            raw = sys.stdin.read() if args.payload == "-" else Path(args.payload).read_text(encoding="utf-8")
            payload = validate(json.loads(raw))
        elif args.command == "preflight":
            payload = preflight_payload(args.workspace, args.tool, not args.offline, args.live, args.neo_url,
                                        args.neo_agent, args.fix)
        elif args.command == "next":
            payload = next_payload(args.workspace, not args.offline, args.neo_url, args.neo_agent)
        elif args.command == "job":
            payload = job_payload(args.status, args.title, args.employer, args.location, args.id,
                                  args.date or datetime.now().strftime("%Y-%m-%d %H:%M"), args.url)
        elif args.command == "tools":
            payload = tools_payload(args.tool, not args.offline, args.live, args.neo_url,
                                    args.neo_agent, args.fix)
        else:
            payload = ledger_payload(args.workspace, args.rules)
        if args.as_json:
            print(json.dumps(payload, indent=2, ensure_ascii=False))
        else:
            emit(payload, args.format, args.out)
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    if args.command == "preflight":
        return 2 if setup_unfinished(payload["blocks"]) or blocking(payload["blocks"]) else 0
    if args.command == "tools":
        return 2 if blocking(payload["blocks"]) else 0
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
