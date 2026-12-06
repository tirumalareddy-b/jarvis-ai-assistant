"""ZIP tools: create, list and safely extract archives.

Safety rules (all enforced in code, all tested):
  * every member path is validated, so '../evil' (ZIP slip), absolute paths and drive letters are rejected
  * symlink members are rejected
  * extraction always goes into a NEW folder, so nothing is ever silently overwritten
  * a size and ratio limit stops zip bombs
  * corrupted or encrypted archives give a clear message instead of a crash
"""
import stat
import zipfile
from pathlib import PurePosixPath
from typing import Callable

from core.logger import get_logger
from tools.file_tools import _unique_path, resolve_path
from tools.registry import Param, ToolError, tool

log = get_logger("jarvis.tools.archive")

MAX_TOTAL_BYTES = 4 * 1024 ** 3        # refuse to extract more than 4 GB
MAX_RATIO = 1000                        # refuse absurd compression ratios (zip bombs)
MAX_MEMBERS = 100_000


def safe_member_name(name: str) -> PurePosixPath:
    """Return the cleaned relative path of an archive member, or raise ToolError if it escapes."""
    text = name.replace("\\", "/")
    if text.startswith("/") or (len(text) > 1 and text[1] == ":"):
        raise ToolError(f"Unsafe path in archive (absolute path): {name}")
    parts = PurePosixPath(text).parts
    if any(p == ".." for p in parts):
        raise ToolError(f"Unsafe path in archive (tries to leave the folder): {name}")
    if not parts:
        raise ToolError("Archive contains an empty file name.")
    return PurePosixPath(*parts)


def _open_zip(path) -> zipfile.ZipFile:
    if not path.is_file():
        raise ToolError(f"{path} is not a file.")
    try:
        return zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise ToolError(f"{path.name} is corrupted or not a ZIP file.") from None


def create_zip(source, output=None, progress: Callable[[int, int], None] | None = None):
    """Zip a file or folder. Returns the path of the new archive (never overwrites)."""
    if not source.exists():
        raise ToolError(f"{source} does not exist.")
    default = source.with_suffix(".zip") if source.is_file() else source.parent / f"{source.name}.zip"
    target = _unique_path(output or default)
    if source.is_file():
        files = [(source, source.name)]
        dirs = []
    else:
        files, dirs = [], []
        for item in sorted(source.rglob("*")):
            if item == target or item.is_symlink():
                continue
            rel = f"{source.name}/{item.relative_to(source).as_posix()}"
            (dirs if item.is_dir() else files).append((item, rel))
        dirs.append((source, source.name))
    try:
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
            for d, rel in dirs:
                zf.writestr(rel.rstrip("/") + "/", "")
            for i, (f, rel) in enumerate(files, 1):
                zf.write(f, rel)
                if progress:
                    progress(i, len(files))
    except OSError as exc:
        target.unlink(missing_ok=True)
        raise ToolError(f"Could not create the archive: {exc}") from None
    log.info("Created archive %s (%d files)", target, len(files))
    return target, len(files)


def extract_zip(archive, dest_parent=None, progress: Callable[[int, int], None] | None = None):
    """Extract into a brand-new folder next to the archive. Returns (folder, file_count)."""
    with _open_zip(archive) as zf:
        infos = zf.infolist()
        if len(infos) > MAX_MEMBERS:
            raise ToolError("This archive has too many files to extract safely.")
        total = sum(i.file_size for i in infos)
        packed = max(1, sum(i.compress_size for i in infos))
        if total > MAX_TOTAL_BYTES or (total > 50 * 1024 ** 2 and total / packed > MAX_RATIO):
            raise ToolError("This archive expands to an unsafe size, so I refused to extract it.")
        # validate EVERYTHING before writing anything
        plan = []
        for info in infos:
            rel = safe_member_name(info.filename)
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise ToolError(f"Archive contains a symbolic link ({info.filename}); refusing to extract.")
            if info.flag_bits & 0x1:
                raise ToolError("This archive is password protected; I cannot extract it.")
            plan.append((info, rel))
        parent = dest_parent or archive.parent
        parent.mkdir(parents=True, exist_ok=True)
        out_dir = _unique_path(parent / archive.stem)
        out_dir.mkdir()
        root = out_dir.resolve()
        count = 0
        try:
            files = [p for p in plan if not p[0].is_dir()]
            for info, rel in plan:
                dest = (out_dir / rel).resolve()
                if not dest.is_relative_to(root):            # belt and braces after validation
                    raise ToolError(f"Unsafe path in archive: {info.filename}")
                if info.is_dir():
                    dest.mkdir(parents=True, exist_ok=True)
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, open(dest, "wb") as out:
                    while chunk := src.read(1024 * 1024):
                        out.write(chunk)
                count += 1
                if progress:
                    progress(count, len(files))
        except (zipfile.BadZipFile, OSError, RuntimeError) as exc:
            raise ToolError(f"Extraction stopped: {exc}. Partial files are in {out_dir}") from None
    log.info("Extracted %s -> %s (%d files)", archive, out_dir, count)
    return out_dir, count


def _fmt(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


@tool("zip_path", "Compress a file or folder into a new .zip archive next to it.",
      {"path": Param(str, True, "file or folder to compress")})
def zip_path(path: str) -> str:
    archive, n = create_zip(resolve_path(path))
    if not archive.is_file():
        raise ToolError("The archive was not created.")
    return f"Created {archive} with {n} files ({_fmt(archive.stat().st_size)})."


@tool("extract_zip", "Extract a .zip archive into a new folder next to it. Never overwrites anything.",
      {"path": Param(str, True, "the .zip file")})
def extract_zip_tool(path: str) -> str:
    folder, n = extract_zip(resolve_path(path))
    if not folder.is_dir():
        raise ToolError("Extraction folder was not created.")
    return f"Extracted {n} files into {folder}"


@tool("list_archive", "Show what is inside a .zip archive without extracting it.",
      {"path": Param(str, True, "the .zip file")})
def list_archive(path: str) -> str:
    archive = resolve_path(path)
    with _open_zip(archive) as zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        lines = [f"{archive.name}: {len(infos)} files, {_fmt(sum(i.file_size for i in infos))} unpacked"]
        lines += [f"  {i.filename}  ({_fmt(i.file_size)})" for i in infos[:40]]
        if len(infos) > 40:
            lines.append(f"  ... and {len(infos) - 40} more")
    return "\n".join(lines)
