"""Open ANY installed app, close apps. Fast built-in shortcuts first, then the Start menu list."""
import difflib
import json
import os
import re
import subprocess
import webbrowser
from dataclasses import dataclass
from pathlib import Path

from core.logger import get_logger
from tools.registry import Param, ToolError, require_windows, tool

log = get_logger("jarvis.tools.apps")


@dataclass(frozen=True)
class AppInfo:
    start: str            # what Windows 'start' should launch
    process: str | None   # process name used to close it (None = cannot be closed)


APPS = {
    "chrome": AppInfo("chrome", "chrome.exe"),
    "edge": AppInfo("msedge", "msedge.exe"),
    "vscode": AppInfo("code", "Code.exe"),
    "notepad": AppInfo("notepad", "notepad.exe"),
    "calculator": AppInfo("calc", "CalculatorApp.exe"),
    "paint": AppInfo("mspaint", "mspaint.exe"),
    "explorer": AppInfo("explorer", None),
    "settings": AppInfo("ms-settings:", None),
    "task manager": AppInfo("taskmgr", "Taskmgr.exe"),
    "word": AppInfo("winword", "WINWORD.EXE"),
    "excel": AppInfo("excel", "EXCEL.EXE"),
    "powerpoint": AppInfo("powerpnt", "POWERPNT.EXE"),
}

ALIASES = {
    "google chrome": "chrome", "browser": "chrome", "microsoft edge": "edge",
    "vs code": "vscode", "visual studio code": "vscode", "code": "vscode",
    "calc": "calculator", "file explorer": "explorer", "files": "explorer",
    "taskmanager": "task manager", "ms word": "word", "microsoft word": "word",
    "ms excel": "excel", "microsoft excel": "excel", "ms powerpoint": "powerpoint",
    "microsoft powerpoint": "powerpoint", "ppt": "powerpoint", "mspaint": "paint",
}

# Never closed by JARVIS: Windows itself, the shell, this program and the AI brain.
PROTECTED = {
    "system", "registry", "smss.exe", "csrss.exe", "wininit.exe", "winlogon.exe", "services.exe",
    "lsass.exe", "svchost.exe", "explorer.exe", "dwm.exe", "fontdrvhost.exe", "python.exe",
    "pythonw.exe", "ollama.exe", "ollama app.exe", "ollama_llama_server.exe", "powershell.exe",
    "cmd.exe", "conhost.exe", "windowsterminal.exe", "searchhost.exe", "startmenuexperiencehost.exe",
}

STOP_WORDS = {"app", "application", "the"}


@dataclass(frozen=True)
class InstalledApp:
    name: str
    target: str
    kind: str       # "appid" (launched through shell:AppsFolder) or "file" (a .lnk shortcut)


_cache: list[InstalledApp] | None = None


def _no_window() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def parse_start_apps(raw: str) -> list[InstalledApp]:
    raw = raw.strip()
    if not raw:
        return []
    data = json.loads(raw)
    if isinstance(data, dict):
        data = [data]
    apps = []
    for item in data:
        name, app_id = str(item.get("Name", "")).strip(), str(item.get("AppID", "")).strip()
        if name and app_id:
            apps.append(InstalledApp(name, app_id, "appid"))
    return apps


def _scan_powershell() -> list[InstalledApp]:
    script = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress"
    result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                            capture_output=True, text=True, encoding="utf-8", timeout=40,
                            creationflags=_no_window())
    return parse_start_apps(result.stdout)


def _scan_start_menu() -> list[InstalledApp]:
    roots = [Path(os.environ.get("ProgramData", "")) / "Microsoft/Windows/Start Menu/Programs",
             Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs"]
    found: dict[str, InstalledApp] = {}
    for root in roots:
        if root.is_dir():
            for lnk in root.rglob("*.lnk"):
                found.setdefault(lnk.stem.lower(), InstalledApp(lnk.stem, str(lnk), "file"))
    return list(found.values())


def installed_apps(refresh: bool = False) -> list[InstalledApp]:
    """Every app in the Start menu (desktop apps and Store apps). Cached after the first call."""
    global _cache
    if _cache is None or refresh:
        apps: list[InstalledApp] = []
        try:
            apps = _scan_powershell()
        except (OSError, subprocess.SubprocessError, ValueError):
            log.warning("Get-StartApps failed, scanning Start menu shortcuts instead")
        if not apps:
            apps = _scan_start_menu()
        _cache = apps
        log.info("Found %d installed apps", len(apps))
    return _cache


def _norm(text: str) -> str:
    words = re.sub(r"[^a-z0-9]+", " ", text.lower()).split()
    return " ".join(w for w in words if w not in STOP_WORDS)


def rank_apps(query: str, apps: list[InstalledApp]) -> list[tuple[float, InstalledApp]]:
    """Best matches first. Handles partial names, word order and small typos."""
    q = _norm(query)
    if not q:
        return []
    scored = []
    for app in apps:
        n = _norm(app.name)
        if "uninstall" in n and "uninstall" not in q:
            continue
        if n == q:
            s = 1.0
        elif n.startswith(q + " "):
            s = 0.95
        elif q in n.split():
            s = 0.93
        elif n.startswith(q):
            s = 0.9
        elif all(w in n.split() for w in q.split()):
            s = 0.82
        elif q in n:
            s = 0.8
        else:
            ratio = difflib.SequenceMatcher(None, q, n).ratio()
            if ratio < 0.75:
                continue
            s = ratio * 0.8
        scored.append((s, len(n), app))
    scored.sort(key=lambda item: (-item[0], item[1]))     # best score, then shortest name
    return [(s, app) for s, _length, app in scored]


def launch_installed(app: InstalledApp) -> None:
    if app.kind == "file":
        os.startfile(app.target)                                    # noqa: S606 (our own scan)
    else:
        subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + app.target])


def resolve_app(name: str) -> tuple[str, AppInfo]:
    """Built-in shortcut apps only (used for closing)."""
    key = name.strip().lower()
    key = ALIASES.get(key, key)
    if key not in APPS:
        raise ToolError(f"'{name}' is not one of my built-in apps: {', '.join(sorted(APPS))}")
    return key, APPS[key]


@tool("open_app", "Open ANY installed application by name (chrome, spotify, whatsapp, vscode, word...).",
      {"name": Param(str, True, "application name")})
def open_app(name: str) -> str:
    require_windows("Opening applications")
    key = ALIASES.get(name.strip().lower(), name.strip().lower())
    if key in APPS:
        subprocess.Popen(["cmd", "/c", "start", "", APPS[key].start], creationflags=_no_window())
        log.info("Opened built-in app %s", key)
        return f"Opened {key}."

    for attempt in range(2):                      # second try re-scans (app installed recently)
        ranked = rank_apps(name, installed_apps(refresh=attempt == 1))
        if ranked:
            app = ranked[0][1]
            launch_installed(app)
            log.info("Opened installed app %s", app.name)
            return f"Opened {app.name}."

    from tools.browser_tools import SITES
    if key in SITES:
        webbrowser.open(SITES[key])
        return f"{name} is not installed as an app, so I opened it in your browser."

    names = [a.name for a in installed_apps()]
    close = difflib.get_close_matches(name, names, n=5, cutoff=0.4)
    hint = f" Did you mean: {', '.join(close)}?" if close else ""
    raise ToolError(f"I could not find an app called '{name}'.{hint}")


def matching_processes(query: str, process_names: list[str]) -> list[str]:
    """Which running programs does 'close <query>' mean? Protected ones are never included."""
    q = _norm(query).replace(" ", "")
    if not q:
        return []
    found = {}
    for proc in process_names:
        low = proc.lower()
        if low in PROTECTED:
            continue
        stem = re.sub(r"[^a-z0-9]", "", low.rsplit(".", 1)[0])
        if stem and (q in stem or stem in q and len(stem) >= 4
                     or difflib.SequenceMatcher(None, q, stem).ratio() >= 0.85):
            found[low] = proc
    return sorted(found.values())


@tool("close_app", "Close an application by name (asks it to exit normally).",
      {"name": Param(str, True, "application name")}, risk="confirm")
def close_app(name: str) -> str:
    require_windows("Closing applications")
    key = ALIASES.get(name.strip().lower(), name.strip().lower())
    if key in APPS:
        if not APPS[key].process:
            raise ToolError(f"I can't close {key} safely.")
        targets = [APPS[key].process]
    else:
        try:
            import psutil
        except ImportError as exc:
            raise ToolError("psutil is not installed. Run: pip install -r requirements.txt") from exc
        targets = matching_processes(name, [p.info["name"] or "" for p in psutil.process_iter(["name"])])
    if not targets:
        return f"I don't see '{name}' running."
    closed = 0
    for exe in targets:
        result = subprocess.run(["taskkill", "/IM", exe], capture_output=True, text=True,
                                creationflags=_no_window())
        closed += result.returncode == 0
    log.info("Close %s -> %s (%d ok)", name, targets, closed)
    return f"Asked {', '.join(targets)} to close." if closed else f"'{name}' did not close."


@tool("list_apps", "List installed applications, optionally only those containing some text.",
      {"contains": Param(str, False, "part of an app name")})
def list_apps(contains: str = "") -> str:
    require_windows("Listing applications")
    names = sorted({a.name for a in installed_apps()}, key=str.lower)
    if contains:
        names = [n for n in names if contains.lower() in n.lower()]
    if not names:
        return "No matching apps found."
    shown = names[:40]
    more = f"\n... and {len(names) - 40} more" if len(names) > 40 else ""
    return f"{len(names)} apps:\n  " + "\n  ".join(shown) + more
