"""Compact tool-readiness checks for Habashi-kit/job, written for non-technical users.

Three required tools, one checklist line each: the browser (BrowserOS Neo), the desktop helper
(Cua Driver, https://github.com/trycua/cua/tree/main/libs/cua-driver) that handles windows outside
the browser such as sign-in pop-ups and native dialogs, and the local helper tools. A line's
`detail` says in a few words what is wrong; `todo` (only when the user must act) is that one step
in plain words, so the card can gather every user step into one to-do list.

With fix=True the agent-side fixes run first (open BrowserOS, install and start the Cua Driver
with its official installer), so only steps that truly need the user remain.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from typing import Any
from pathlib import Path

NEO_URL_DEFAULT = "http://127.0.0.1:9010/mcp"
BROWSER = "Browser (BrowserOS)"
CUA = "Desktop helper (Cua Driver)"
CUA_REPO = "https://github.com/trycua/cua/tree/main/libs/cua-driver"
CUA_DOCS = "https://cua.ai/docs/cua-driver/quickstart"
# Official installers from the Cua Driver quickstart.
CUA_INSTALL = {
    "nt": ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
           "irm https://cua.ai/driver/install.ps1 | iex"],
    "posix": ["/bin/bash", "-c", '/bin/bash -c "$(curl -fsSL https://cua.ai/driver/install.sh)"'],
}
MAC = sys.platform == "darwin"
# (detail, todo): what is wrong, and the user's one step ("" = the agent handles it).
CUA_TEXT = {
    "missing": ("Not installed yet. I'll install it.", ""),
    "install_failed": ("I couldn't install it.", "Install the desktop helper from cua.ai/docs/cua-driver/quickstart"),
    "stopped": ("Not running.", "Allow CuaDriver under Accessibility and Screen Recording in System Settings"
                if MAC else "Restart your computer"),
    "live": ("It can't see your windows.", "Allow CuaDriver under Accessibility and Screen Recording in System Settings"
             if MAC else "Restart your computer"),
}


def item(label: str, status: str, detail: str, todo: str = "") -> dict[str, str]:
    entry = {"label": label, "status": status, "detail": detail}
    if todo:
        entry["todo"] = todo
    return entry


# --------------------------------------------------------------------------- process helpers

def kill_tree(proc: subprocess.Popen) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, check=False)
    else:
        proc.kill()


def run_cmd(args: list[str], timeout: int = 30, stdin_text: str | None = None) -> tuple[int, str]:
    """Run a command with stdin closed (or fed from `stdin_text` via a temp file) and output in a
    temp file, so neither a CLI waiting for stdin nor a grandchild holding a pipe can hang the
    check. Kills the tree on timeout."""
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as inp:
        stdin: Any = subprocess.DEVNULL
        if stdin_text is not None:
            inp.write(stdin_text.encode("utf-8"))
            inp.seek(0)
            stdin = inp
        try:
            proc = subprocess.Popen(args, stdin=stdin, stdout=out, stderr=subprocess.STDOUT)
        except OSError as exc:
            return -1, str(exc)
        try:
            code = proc.wait(timeout=timeout)
            suffix = ""
        except subprocess.TimeoutExpired:
            kill_tree(proc)
            proc.wait(timeout=10)
            code, suffix = -1, f"\n[timed out after {timeout}s]"
        out.seek(0)
        return code, out.read().decode("utf-8", "replace").strip() + suffix


def launch(args: list[str]) -> bool:
    """Start an app without waiting for it."""
    try:
        flags = 0
        if os.name == "nt":
            flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, creationflags=flags)
        return True
    except OSError:
        return False


def wait_until(predicate, seconds: int) -> bool:
    for _ in range(seconds):
        if predicate():
            return True
        time.sleep(1)
    return bool(predicate())


def process_paths() -> list[str]:
    """Executable paths (Windows) or command names (macOS/Linux) of running processes."""
    if os.name == "nt":
        code, out = run_cmd(["powershell", "-NoProfile", "-Command",
                             "Get-Process | ForEach-Object { $_.Path } | Where-Object { $_ }"])
    else:
        code, out = run_cmd(["ps", "-axo", "comm="])
    return [line.strip() for line in out.splitlines() if line.strip()] if code == 0 else []


# --------------------------------------------------------------------------- browser (BrowserOS Neo)

def browseros_install_paths() -> list[Path]:
    candidates = [Path("/Applications/BrowserOS.app"), Path("/opt/browseros")]
    if os.environ.get("LOCALAPPDATA"):
        local = Path(os.environ["LOCALAPPDATA"])
        candidates[:0] = [local / "BrowserOS" / "Application", local / "BrowserClaw" / "Application"]
    return [p for p in candidates if p.exists()]


def browseros_running(procs: list[str]) -> bool:
    for proc in procs:
        low = proc.replace("\\", "/").lower()
        is_app = ("/browseros/application/" in low or "/browserclaw/application/" in low
                  or "browseros.app/" in low or low.endswith("/browseros"))
        if is_app and "server" not in low.rsplit("/", 1)[-1]:
            return True
    return False


def browseros_command(installs: list[Path]) -> list[str] | None:
    for base in installs:
        if base.suffix == ".app":
            return ["open", "-a", str(base)]
        exe = base / "chrome.exe"
        if exe.is_file():
            return [str(exe)]
    return None


def mcp_answers(url: str, timeout: float = 3.0) -> tuple[bool, str]:
    """Any HTTP response (even 4xx such as 406) means the MCP server is listening."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return True, f"HTTP {resp.status}"
    except urllib.error.HTTPError as exc:
        return True, f"HTTP {exc.code}"
    except (urllib.error.URLError, OSError) as exc:
        return False, str(getattr(exc, "reason", exc))


def neo_item(procs: list[str], neo_url: str, agent: str | None = None, fix: bool = False) -> dict[str, str]:
    """One line: installed + open + responding (+ this agent can reach it)."""
    installs, running = browseros_install_paths(), browseros_running(procs)
    if not installs and not running:
        return item(BROWSER, "missing", "Not installed.", "Install BrowserOS from browseros.com")
    if not running and fix:
        command = browseros_command(installs)
        if command and launch(command):
            running = wait_until(lambda: mcp_answers(neo_url, 2)[0], 30)
    if not running:
        return item(BROWSER, "missing", "Closed.", "Open BrowserOS")
    if not mcp_answers(neo_url)[0]:
        return item(BROWSER, "missing", "Open but not responding.", "Close BrowserOS and open it again")
    if agent and agent.lower().startswith("error"):
        return item(BROWSER, "missing", "I can't connect to it.", "Close BrowserOS and open it again")
    return item(BROWSER, "ok", "")


# --------------------------------------------------------------------------- desktop helper (Cua Driver)

def cua_path() -> str | None:
    """The cua-driver executable: on PATH, or in its default install folder."""
    found = shutil.which("cua-driver")
    if found:
        return found
    candidates = [Path.home() / ".local" / "bin" / "cua-driver", Path("/usr/local/bin/cua-driver")]
    if os.environ.get("LOCALAPPDATA"):
        candidates.insert(0, Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Cua" / "cua-driver" / "bin" / "cua-driver.exe")
    return next((str(p) for p in candidates if p.is_file()), None)


def cua_running(exe: str) -> bool:
    code, out = run_cmd([exe, "status"], timeout=15)
    return code == 0 and "daemon is running" in out.lower()


def cua_live_test(exe: str) -> bool:
    """Read-only: list on-screen windows."""
    code, out = run_cmd([exe, "call", "list_windows", '{"on_screen_only":true}'], timeout=30)
    return code == 0 and '"window_id"' in out


def cua_install() -> str | None:
    """Run the official installer; return the new executable, or None."""
    run_cmd(CUA_INSTALL["nt" if os.name == "nt" else "posix"], timeout=600)
    return cua_path()


def cua_start(exe: str) -> None:
    if MAC:  # opens CuaDriver.app so macOS asks the user for its permissions
        launch([exe, "permissions", "grant"])
    else:
        if os.name == "nt":
            run_cmd([exe, "autostart", "kick"], timeout=30)
        if not cua_running(exe):
            launch([exe, "serve"])
    wait_until(lambda: cua_running(exe), 20)


def cua_item(live: bool = False, fix: bool = False) -> dict[str, str]:
    """One line: installed + daemon running (+ can list windows). fix=True installs and starts it."""
    exe = cua_path()
    if not exe and fix:
        exe = cua_install()
        if not exe:
            return item(CUA, "missing", *CUA_TEXT["install_failed"])
    if not exe:
        return item(CUA, "pending", *CUA_TEXT["missing"])  # the agent installs it: not the user's job
    if fix and not cua_running(exe):
        cua_start(exe)
    if not cua_running(exe):
        return item(CUA, "missing", *CUA_TEXT["stopped"])
    if live and not cua_live_test(exe):
        return item(CUA, "missing", *CUA_TEXT["live"])
    return item(CUA, "ok", "")


def system_items(neo_url: str = NEO_URL_DEFAULT, live: bool = False, neo_agent: str | None = None,
                 fix: bool = False) -> list[dict[str, str]]:
    procs = process_paths()
    return [neo_item(procs, neo_url, neo_agent, fix), cua_item(live, fix)]


if __name__ == "__main__":  # quick manual check
    for entry in system_items(live="--live" in sys.argv, fix="--fix" in sys.argv):
        print(f"{entry['status']:8} {entry['label']}  {entry['detail']}")
