from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

JOB_ROOT = Path(__file__).resolve().parent.parent
RENDER = JOB_ROOT / "scripts" / "render" / "render.py"
INIT = JOB_ROOT / "scripts" / "init_workspace.py"
LEDGER = JOB_ROOT / "scripts" / "ledger" / "ledger.py"
EXAMPLES = sorted((JOB_ROOT / "scripts" / "render" / "examples").glob("*.json"))


def run(script: Path, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script), *args],
        capture_output=True, text=True, encoding="utf-8", input=stdin, check=False,
    )


def fill_workspace(ws: Path) -> None:
    (ws / "docs" / "Sample_Resume.pdf").write_bytes(b"%PDF-1.4 sample")
    (ws / "docs" / "Sample_Resume.md").write_text("# Sample_Resume", encoding="utf-8")
    profile = (ws / "profile.md").read_text(encoding="utf-8")
    for label, value in {
        "Full Name": "Sample Candidate", "Email": "candidate@example.com", "Phone": "+1-555-010-2020",
        "Location": "Denver, CO", "LinkedIn": "https://www.linkedin.com/in/sample",
    }.items():
        profile = "\n".join(
            f"- **{label}**: `{value}`" if line.startswith(f"- **{label}**:") else line
            for line in profile.splitlines()
        )
    (ws / "profile.md").write_text(profile, encoding="utf-8")
    answers = (ws / "answers.md").read_text(encoding="utf-8")
    for label in (
        "Authorized to Work in Target Country Today?",
        "Will You Now or in the Future Require Visa Sponsorship?",
        "Earliest Available Start Date", "Salary Expectation Rule", "Target Roles",
        "Target Locations / Work Mode",
    ):
        answers = "\n".join(
            f"- **{label}**: `Filled`" if line.startswith(f"- **{label}**:") else line
            for line in answers.splitlines()
        )
    (ws / "answers.md").write_text(answers, encoding="utf-8")
    rules = json.loads((ws / "rules.json").read_text(encoding="utf-8"))
    rules.update(author_name="Sample Candidate", file_prefix="Sample_Candidate_Cover_Letter",
                 employer_order=["Example Employer"])
    (ws / "rules.json").write_text(json.dumps(rules), encoding="utf-8")


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda p: p.stem)
def test_examples_render_in_both_formats(example: Path) -> None:
    html_res = run(RENDER, "card", str(example))
    assert html_res.returncode == 0, html_res.stderr
    assert html_res.stdout.startswith("<!doctype html>") and "var(--" in html_res.stdout
    text_res = run(RENDER, "card", str(example), "--format", "text")
    assert text_res.returncode == 0, text_res.stderr
    assert "<" not in text_res.stdout.split("\n", 1)[0]


def test_card_escapes_html_and_computes_badge() -> None:
    payload = {"title": "<script>x</script>", "blocks": [
        {"type": "checklist", "items": [{"label": "A & B", "status": "missing"}, {"label": "C", "status": "ok"}]}]}
    res = run(RENDER, "card", "-", stdin=json.dumps(payload))
    assert res.returncode == 0
    assert "<script>x" not in res.stdout and "&lt;script&gt;" in res.stdout
    assert "A &amp; B" in res.stdout and "1 missing" in res.stdout
    text = run(RENDER, "card", "-", "--format", "text", stdin=json.dumps(payload)).stdout
    assert "MISSING  A & B" in text and "[1 missing]" in text


def test_card_rejects_bad_payload() -> None:
    res = run(RENDER, "card", "-", stdin=json.dumps({"title": "x", "blocks": [{"type": "chart"}]}))
    assert res.returncode == 1 and "type" in res.stderr


def test_preflight_fresh_workspace_pauses(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    assert run(INIT, str(ws)).returncode == 0
    res = run(RENDER, "preflight", "--workspace", str(ws), "--format", "text", "--offline",
              "--tool", "BrowserOS Neo MCP=warn:Not connected")
    assert res.returncode == 2
    assert "MISSING   Your resume" in res.stdout
    # only the resume is asked for; what the agent fills itself is never asked
    assert res.stdout.count("MISSING") == 1 and "file name" not in res.stdout and "Cover-letter" not in res.stdout
    assert ".md" not in res.stdout and "json" not in res.stdout.lower()  # no file names for non-technical users
    assert "BrowserOS Neo MCP - Not connected" in res.stdout
    assert "1. Tools" in res.stdout and "2. Documents" in res.stdout and "3. Your information" in res.stdout
    assert "Getting started  " in res.stdout and "of 8 done" in res.stdout


def test_preflight_filled_workspace_passes_and_writes_file(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    run(INIT, str(ws))
    fill_workspace(ws)
    answers = (ws / "answers.md").read_text(encoding="utf-8").replace(
        "`<Date the user approved the roles, places and companies to search>`", "`2026-11-23`")
    (ws / "answers.md").write_text(answers, encoding="utf-8")
    out = ws / "output" / "render" / "preflight.html"
    res = run(RENDER, "preflight", "--workspace", str(ws), "--offline", "--out", str(out))
    assert res.returncode == 0, res.stdout + res.stderr
    html = out.read_text(encoding="utf-8")
    assert "Your resume" in html and "pause applications" not in html


def test_preflight_rejects_bad_tool_flag(tmp_path: Path) -> None:
    res = run(RENDER, "preflight", "--workspace", str(tmp_path), "--offline", "--tool", "Neo=great")
    assert res.returncode == 1 and "NAME=STATUS" in res.stderr


def test_ledger_render(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    run(INIT, str(ws))
    run(LEDGER, "record", "--employer", "Northstar", "--role", "Analyst", "--status", "reserved",
        "--req", "R1", "--workspace", str(ws))
    run(LEDGER, "record", "--employer", "Northstar", "--role", "Analyst", "--status", "verified",
        "--req", "R1", "--receipt", "NS-1", "--workspace", str(ws))
    res = run(RENDER, "ledger", "--workspace", str(ws), "--format", "text")
    assert res.returncode == 0, res.stderr
    assert "[1 verified]" in res.stdout and "NS-1" in res.stdout and "reserved" not in res.stdout.lower().split("applications", 1)[1]
    payload = json.loads(run(RENDER, "ledger", "--workspace", str(ws), "--json").stdout)
    assert payload["blocks"][1]["rows"][0][3] == "verified"


def test_tools_offline_and_blocking_neo(tmp_path: Path) -> None:
    res = run(RENDER, "tools", "--offline", "--format", "text")
    assert res.returncode == 0 and "Browser (BrowserOS)" in res.stdout and "SKIPPED" in res.stdout
    tools_lines = [l for l in res.stdout.splitlines() if l.startswith("  ")]
    assert len(tools_lines) == 3  # one line per required tool: Neo, Cua Driver, helper tools
    blocked = run(RENDER, "tools", "--offline", "--format", "text", "--neo-agent", "error:refused")
    assert blocked.returncode == 2 and "tools must work" in blocked.stdout and "MCP" not in blocked.stdout
    assert 'then say "done"' in blocked.stdout and "- Close BrowserOS and open it again" in blocked.stdout


def test_preflight_blocks_on_unusable_neo(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    run(INIT, str(ws))
    fill_workspace(ws)
    res = run(RENDER, "preflight", "--workspace", str(ws), "--offline", "--format", "text",
              "--neo-agent", "error:refused")
    assert res.returncode == 2 and "tools must work" in res.stdout


def test_missing_tools_become_one_todo_list() -> None:
    sys.path.insert(0, str(RENDER.parent))
    import render  # noqa: E402

    tools = {"type": "checklist", "items": [
        {"label": render.toolcheck.BROWSER, "status": "missing", "detail": "Not installed.", "todo": "Install BrowserOS"},
        {"label": render.toolcheck.CUA, "status": "pending", "detail": "Not installed yet. I will install it."},
        {"label": render.HELPERS, "status": "missing", "detail": "Node.js is missing.", "todo": "Install Node.js"}]}
    assert render.user_todo(tools)["items"] == ["Install BrowserOS", "Install Node.js"]
    assert render.blocking([tools])
    assert render.blocking([{"items": [dict(tools["items"][1])]}])  # the desktop helper alone also blocks


def next_action(ws: Path, *extra: str) -> str:
    res = run(RENDER, "next", "--workspace", str(ws), "--offline", "--json", *extra)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)["action"]


def test_next_walks_the_user_through_setup_and_applications(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    run(INIT, str(ws))
    assert next_action(ws, "--neo-agent", "error:refused") == "fix_tools"
    assert next_action(ws) == "share_resume"
    (ws / "docs" / "Sample_Resume.pdf").write_bytes(b"%PDF-1.4 sample")
    assert next_action(ws) == "fill_from_resume"
    fill_workspace(ws)
    assert next_action(ws) == "ask_info"
    card = json.loads(run(RENDER, "next", "--workspace", str(ws), "--offline", "--json").stdout)
    assert card["blocks"][0]["type"] == "progress"
    rows = next(b["rows"] for b in card["blocks"] if b["type"] == "kv")
    assert ["Jobs you want", "Filled"] in rows and ["Companies to skip", "Not set yet"] in rows
    assert len(rows) == 8  # every step-3 question in one card
    answers = (ws / "answers.md").read_text(encoding="utf-8").replace(
        "`<Date the user approved the roles, places and companies to search>`", "`2026-11-23`")
    (ws / "answers.md").write_text(answers, encoding="utf-8")
    assert next_action(ws) == "find_jobs"
    run(LEDGER, "record", "--employer", "Northstar", "--role", "Analyst", "--status", "blocked",
        "--notes", "Question: rotating shifts?", "--workspace", str(ws))
    assert next_action(ws) == "answer_waiting"
    text = run(RENDER, "next", "--workspace", str(ws), "--offline", "--format", "text").stdout
    assert "Northstar" in text and re.search(r"Waiting on you\s+1", text) and "1 application needs" in text


def test_html_cards_theme_for_light_and_dark() -> None:
    sys.path.insert(0, str(RENDER.parent))
    import render  # noqa: E402

    css = render.CSS
    assert "color-scheme:light dark" in css and "prefers-color-scheme:dark" in css
    assert ':root[data-theme="dark"]' in css and ':root:not([data-theme="light"])' in css
    # every color in the component rules comes from a token, never a fixed hex value
    rules = css.split(".hk{font-family", 1)[1]
    assert not re.search(r"#[0-9a-fA-F]{3,6}\b", rules)
    assert all(v.startswith("var(--hk-") for v in render.TONES.values())
    # both fallback palettes define every token
    for name in ("fg", "muted", "ok", "bad", "warn", "info"):
        assert css.count(f"--hk-fb-{name}:") == 3, name


def test_progress_bar_counts_steps() -> None:
    payload = {"title": "x", "blocks": [{"type": "progress", "label": "Getting started", "steps": [
        {"label": "Tools", "done": 3, "total": 3}, {"label": "Documents", "done": 1, "total": 4},
        {"label": "Your information", "done": 0, "total": 2}]}]}
    page = run(RENDER, "card", "-", stdin=json.dumps(payload)).stdout
    assert "4 of 9 done" in page and page.count('<i class="on">') == 4 and 'class="st now"' in page
    text = run(RENDER, "card", "-", "--format", "text", stdin=json.dumps(payload)).stdout
    assert "▰▰▰▰▱▱▱▱▱  4 of 9 done" in text and "2. Documents 1/4" in text


def test_docs_to_md_saves_text(tmp_path: Path) -> None:
    fitz = pytest.importorskip("fitz")
    (tmp_path / "docs").mkdir()
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "Sample Candidate - Analyst")
    doc.save(tmp_path / "docs" / "Resume.pdf")
    res = run(JOB_ROOT / "scripts" / "docs_to_md.py", str(tmp_path))
    assert res.returncode == 0, res.stderr
    assert "Sample Candidate - Analyst" in (tmp_path / "docs" / "Resume.md").read_text(encoding="utf-8")
    assert "up to date" in run(JOB_ROOT / "scripts" / "docs_to_md.py", str(tmp_path)).stdout


def test_job_card_has_one_status_and_the_basics(tmp_path: Path) -> None:
    out = tmp_path / "job.html"
    res = run(RENDER, "job", "--status", "filled", "--id", "REQ-1042", "--title", "Project Analyst",
              "--employer", "Northstar", "--location", "Denver, CO", "--date", "2026-11-26 09:05",
              "--url", "https://example.com/jobs/1", "--out", str(out))
    assert res.returncode == 0, res.stderr
    page = out.read_text(encoding="utf-8")
    assert "Filled" in page and "REQ-1042" in page and "Nov, 26</span> <span>- 09:05" in page and "Project Analyst" in page
    assert 'href="https://example.com/jobs/1"' in page and "var(--hk-warn)" in page and "<h1>" not in page and page.count("<tr") == 1
    text = run(RENDER, "job", "--status", "blocked", "--title", "Bridge Engineer", "--id", "R-1",
               "--date", "2026-11-26", "--format", "text").stdout
    assert text.strip() == "1.  R-1  Blocked  -  Bridge Engineer  Nov, 26"
    assert run(RENDER, "job", "--status", "reserved", "--title", "X").returncode != 0
