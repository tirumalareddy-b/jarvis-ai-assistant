"""Safe file chores. JARVIS can only touch your user folder, D:\\Jarvis and extra roots."""
import json
import os
import shutil
from collections import Counter
from datetime import datetime
from pathlib import Path

from config import settings
from core.logger import get_logger
from tools.registry import Param, ToolError, tool

log = get_logger("jarvis.tools.files")

CATEGORIES = {
    "Images": {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg"},
    "Documents": {".pdf", ".doc", ".docx", ".txt", ".ppt", ".pptx", ".xls", ".xlsx", ".csv", ".md"},
    "Videos": {".mp4", ".mkv", ".avi", ".mov", ".webm"},
    "Audio": {".mp3", ".wav", ".flac", ".m4a", ".ogg"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz"},
    "Programs": {".exe", ".msi"},
    "Code": {".py", ".js", ".html", ".css", ".java", ".c", ".cpp", ".json", ".ipynb"},
}
SKIP_SUFFIXES = {".crdownload", ".tmp", ".part", ".download"}
READABLE_SUFFIXES = {".txt", ".md", ".py", ".csv", ".json", ".log", ".html", ".css", ".js"}
ORGANIZE_LOG = settings.DATA_DIR / "organize_log.json"


def _aliases() -> dict[str, Path]:
    home = Path.home()
    return {
        "home": home,
        "downloads": home / "Downloads",
        "documents": home / "Documents",
        "desktop": home / "Desktop",
        "pictures": home / "Pictures",
        "jarvis": settings.BASE_DIR,
        "workspace": settings.WORKSPACE_DIR,
    }


def _allowed_roots() -> list[Path]:
    roots = [Path.home(), settings.BASE_DIR, *settings.EXTRA_ROOTS]
    return [r.resolve() for r in roots]


def resolve_path(raw: str) -> Path:
    """Turn user text like 'downloads', 'downloads/old' or 'notes.txt' into a safe path."""
    text = raw.strip().strip('"').strip("'")
    if not text:
        raise ToolError("No path given.")
    first, _, rest = text.replace("\\", "/").partition("/")
    aliases = _aliases()
    if first.lower() in aliases:
        path = aliases[first.lower()] / rest if rest else aliases[first.lower()]
    else:
        path = Path(text).expanduser()
        if not path.is_absolute():
            path = settings.WORKSPACE_DIR / path     # relative names go to the workspace
    path = path.resolve()
    if not any(path == root or path.is_relative_to(root) for root in _allowed_roots()):
        raise ToolError(f"I am not allowed to access {path}")
    return path


def _unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    for i in range(1, 1000):
        candidate = path.with_name(f"{path.stem}_{i}{path.suffix}")
        if not candidate.exists():
            return candidate
    raise ToolError("Too many files with the same name.")


@tool("list_folder", "List files and folders inside a folder (downloads, documents, desktop...).",
      {"path": Param(str, True, "folder name or path")})
def list_folder(path: str) -> str:
    folder = resolve_path(path)
    if not folder.is_dir():
        raise ToolError(f"{folder} is not a folder.")
    entries = sorted(folder.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    if not entries:
        return f"{folder} is empty."
    lines = [f"{folder} ({len(entries)} items):"]
    for item in entries[:40]:
        lines.append(f"  [DIR]  {item.name}" if item.is_dir()
                     else f"  {item.name}  ({item.stat().st_size / 1024:.0f} KB)")
    if len(entries) > 40:
        lines.append(f"  ... and {len(entries) - 40} more")
    return "\n".join(lines)


@tool("create_folder", "Create a new folder.", {"path": Param(str, True, "folder path")})
def create_folder(path: str) -> str:
    folder = resolve_path(path)
    folder.mkdir(parents=True, exist_ok=True)
    log.info("Created folder %s", folder)
    return f"Folder ready: {folder}"


@tool("write_text_file",
      "Create a new text file with the given content. Never overwrites existing files.",
      {"path": Param(str, True, "file name or path"), "content": Param(str, True, "text to save")},
      risk="confirm")
def write_text_file(path: str, content: str) -> str:
    target = resolve_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target = _unique_path(target)
    target.write_text(content, encoding="utf-8")
    log.info("Wrote file %s (%d chars)", target, len(content))
    return f"Saved {target}"


@tool("read_text_file", "Read a text file (txt, md, py, csv, json, log) and show its start.",
      {"path": Param(str, True, "file path")})
def read_text_file(path: str) -> str:
    target = resolve_path(path)
    if not target.is_file():
        raise ToolError(f"{target} is not a file.")
    if target.suffix.lower() not in READABLE_SUFFIXES:
        raise ToolError(f"I can only read these file types: {', '.join(sorted(READABLE_SUFFIXES))}")
    text = target.read_text(encoding="utf-8", errors="replace")
    return text[:4000] + ("\n... (shortened)" if len(text) > 4000 else "")


@tool("find_files", "Find files whose name contains the given words.",
      {"query": Param(str, True, "words in the file name"),
       "folder": Param(str, False, "where to search, default downloads")})
def find_files(query: str, folder: str = "downloads") -> str:
    root = resolve_path(folder)
    if not root.is_dir():
        raise ToolError(f"{root} is not a folder.")
    words = [w for w in query.lower().split() if w]
    matches, scanned = [], 0
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            scanned += 1
            if scanned > 20000:
                break
            if all(w in name.lower() for w in words):
                full = Path(dirpath) / name
                matches.append((full.stat().st_mtime, full))
        if scanned > 20000:
            break
    if not matches:
        return f"No files matching '{query}' in {root}."
    matches.sort(reverse=True)
    lines = [f"Newest matches for '{query}':"]
    for mtime, full in matches[:10]:
        lines.append(f"  {full}  ({datetime.fromtimestamp(mtime):%d %b %Y})")
    return "\n".join(lines)


def _category(suffix: str) -> str:
    suffix = suffix.lower()
    for name, suffixes in CATEGORIES.items():
        if suffix in suffixes:
            return name
    return "Other"


def _load_log() -> list:
    try:
        return json.loads(ORGANIZE_LOG.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []


@tool("organize_downloads", "Sort files in the Downloads folder into folders by type.",
      risk="confirm")
def organize_downloads() -> str:
    folder = resolve_path("downloads")
    if not folder.is_dir():
        raise ToolError(f"{folder} does not exist.")
    moves, counts = [], Counter()
    for item in folder.iterdir():
        if item.is_dir() or item.name.startswith(".") or item.suffix.lower() in SKIP_SUFFIXES:
            continue
        category = _category(item.suffix)
        dest_dir = folder / category
        dest_dir.mkdir(exist_ok=True)
        dest = _unique_path(dest_dir / item.name)
        shutil.move(str(item), str(dest))
        moves.append({"from": str(item), "to": str(dest)})
        counts[category] += 1
    if not moves:
        return "Downloads is already tidy. Nothing to move."
    history = _load_log()
    history.append({"time": datetime.now().isoformat(timespec="seconds"), "moves": moves})
    ORGANIZE_LOG.write_text(json.dumps(history, indent=2), encoding="utf-8")
    log.info("Organized %d files in %s", len(moves), folder)
    summary = ", ".join(f"{n} to {c}" for c, n in counts.most_common())
    return f"Moved {len(moves)} files: {summary}. Say 'undo organize' to put them back."


@tool("undo_organize", "Undo the last Downloads organization and move files back.",
      risk="confirm")
def undo_organize() -> str:
    history = _load_log()
    if not history:
        return "There is nothing to undo."
    last = history.pop()
    restored = 0
    for move in reversed(last["moves"]):
        src, dst = Path(move["to"]), Path(move["from"])
        if src.exists():
            shutil.move(str(src), str(_unique_path(dst)))
            restored += 1
    ORGANIZE_LOG.write_text(json.dumps(history, indent=2), encoding="utf-8")
    log.info("Undid organize: %d files restored", restored)
    return f"Moved {restored} files back."


@tool("open_folder", "Open a folder in File Explorer (downloads, documents, desktop, pictures...).",
      {"path": Param(str, True, "folder name or path")})
def open_folder(path: str) -> str:
    from tools.registry import require_windows
    require_windows("Opening folders")
    folder = resolve_path(path)
    if not folder.is_dir():
        raise ToolError(f"{folder} is not a folder.")
    os.startfile(str(folder))                       # noqa: S606 (path already validated)
    return f"Opened {folder}"


# ---------------------------------------------------------------- Stage 3: more file operations
TRASH_DIR = settings.DATA_DIR / "trash"


def _fmt_size(n: int) -> str:
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{int(size)} B" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024


def _plain_name(name: str) -> str:
    if not name or any(c in name for c in '\\/:*?"<>|') or name in (".", ".."):
        raise ToolError("A new name cannot contain \\ / : * ? \" < > | characters.")
    return name


@tool("rename_path", "Rename a file or folder (same location, new name). Never overwrites.",
      {"path": Param(str, True, "file or folder"), "new_name": Param(str, True, "new name only, not a path")},
      risk="confirm")
def rename_path(path: str, new_name: str) -> str:
    src = resolve_path(path)
    if not src.exists():
        raise ToolError(f"{src} does not exist.")
    dest = src.with_name(_plain_name(new_name.strip()))
    if dest.exists():
        raise ToolError(f"{dest.name} already exists there, so I did not rename anything.")
    src.rename(dest)
    if not dest.exists():
        raise ToolError("The rename did not take effect.")
    log.info("Renamed %s -> %s", src, dest)
    return f"Renamed to {dest}"


def _transfer(path: str, destination: str, move: bool) -> str:
    src = resolve_path(path)
    if not src.exists():
        raise ToolError(f"{src} does not exist.")
    dest_dir = resolve_path(destination)
    dest_dir.mkdir(parents=True, exist_ok=True)
    if src.is_dir() and (dest_dir == src or dest_dir.is_relative_to(src)):
        raise ToolError("A folder cannot be placed inside itself.")
    target = _unique_path(dest_dir / src.name)
    if move:
        shutil.move(str(src), str(target))
    elif src.is_dir():
        shutil.copytree(src, target)
    else:
        shutil.copy2(src, target)
    if not target.exists():
        raise ToolError("The operation did not complete.")
    log.info("%s %s -> %s", "Moved" if move else "Copied", src, target)
    return f"{'Moved' if move else 'Copied'} to {target}"


@tool("move_path", "Move a file or folder into another folder. Never overwrites (adds _1 if the name exists).",
      {"path": Param(str, True, "what to move"), "destination": Param(str, True, "destination folder")},
      risk="confirm")
def move_path(path: str, destination: str) -> str:
    return _transfer(path, destination, move=True)


@tool("copy_path", "Copy a file or folder into another folder. Never overwrites.",
      {"path": Param(str, True, "what to copy"), "destination": Param(str, True, "destination folder")})
def copy_path(path: str, destination: str) -> str:
    return _transfer(path, destination, move=False)


@tool("delete_path", "Delete a file or folder. It is moved to JARVIS's recoverable trash folder, not erased.",
      {"path": Param(str, True, "what to delete")}, risk="confirm")
def delete_path(path: str) -> str:
    src = resolve_path(path)
    if not src.exists():
        raise ToolError(f"{src} does not exist.")
    if any(src == r for r in _allowed_roots()) or src == Path(src.anchor):
        raise ToolError("I will not delete a top-level folder.")
    if src == TRASH_DIR.resolve() or src.is_relative_to(TRASH_DIR.resolve()):
        raise ToolError("That is already in the trash.")
    TRASH_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = _unique_path(TRASH_DIR / f"{stamp}_{src.name}")
    shutil.move(str(src), str(target))
    if src.exists() or not target.exists():
        raise ToolError("The delete did not complete.")
    log.info("Trashed %s -> %s", src, target)
    return f"Deleted {src.name}. It can be recovered from {target}"


@tool("file_info", "Show size, type and dates of a file or folder.",
      {"path": Param(str, True, "file or folder")})
def file_info(path: str) -> str:
    p = resolve_path(path)
    if not p.exists():
        raise ToolError(f"{p} does not exist.")
    st = p.stat()
    when = lambda t: datetime.fromtimestamp(t).strftime("%d %b %Y %H:%M")   # noqa: E731
    if p.is_dir():
        files = [f for f in p.rglob("*") if f.is_file()]
        size = sum(f.stat().st_size for f in files)
        kind = f"folder, {len(files)} files"
    else:
        size, kind = st.st_size, (p.suffix.lstrip(".").upper() + " file") if p.suffix else "file"
    return (f"{p.name}: {kind}, {_fmt_size(size)}\nLocation: {p.parent}\n"
            f"Modified: {when(st.st_mtime)}   Created: {when(st.st_ctime)}")


@tool("find_duplicates", "Find duplicate files (identical content) inside a folder.",
      {"folder": Param(str, False, "folder to scan, default downloads")})
def find_duplicates(folder: str = "downloads") -> str:
    import hashlib
    root = resolve_path(folder)
    if not root.is_dir():
        raise ToolError(f"{root} is not a folder.")
    by_size: dict[int, list[Path]] = {}
    for f in root.rglob("*"):
        if f.is_file() and not f.is_symlink():
            by_size.setdefault(f.stat().st_size, []).append(f)
    groups: dict[str, list[Path]] = {}
    for size, paths in by_size.items():
        if len(paths) < 2 or size == 0:
            continue
        for f in paths:
            h = hashlib.sha256()
            with open(f, "rb") as fh:
                while chunk := fh.read(1 << 20):
                    h.update(chunk)
            groups.setdefault(h.hexdigest(), []).append(f)
    dupes = [g for g in groups.values() if len(g) > 1]
    if not dupes:
        return f"No duplicate files found in {root}."
    lines = [f"Found {len(dupes)} sets of duplicates in {root}:"]
    for g in dupes[:15]:
        lines.append("  " + "  =  ".join(str(p.relative_to(root)) for p in g))
    return "\n".join(lines)
