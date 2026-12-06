"""Visual Studio Code integration: find projects, scaffold new ones, open them in VS Code.

New projects are created only in a folder that does not exist yet, so existing code is never
overwritten. Every generated Python file is syntax-checked after it is written.
"""
import os
import py_compile
import re
import shutil
import subprocess
from pathlib import Path

from core.logger import get_logger
from tools.file_tools import resolve_path
from tools.registry import Param, ToolError, require_windows, tool

log = get_logger("jarvis.tools.vscode")

PROJECT_KINDS = ("python", "website", "portfolio", "c", "cpp", "java", "sql")


def find_vscode() -> str | None:
    """Locate VS Code without assuming a fixed install folder."""
    custom = os.getenv("JARVIS_VSCODE_PATH", "").strip()
    if custom and Path(custom).is_file():
        return custom
    for name in ("code.cmd", "code"):
        found = shutil.which(name)
        if found:
            return found
    for var, rel in (("LOCALAPPDATA", r"Programs\Microsoft VS Code\Code.exe"),
                     ("ProgramFiles", r"Microsoft VS Code\Code.exe"),
                     ("ProgramFiles(x86)", r"Microsoft VS Code\Code.exe")):
        base = os.environ.get(var)
        if base and (Path(base) / rel).is_file():
            return str(Path(base) / rel)
    return None


def safe_project_name(name: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9 _-]", "", name).strip()
    clean = re.sub(r"\s+", "_", clean)
    if not clean:
        raise ToolError("Please give the project a name using letters or numbers.")
    return clean[:60]


# --------------------------------------------------------------------------- templates
def _python(name: str, title: str) -> dict[str, str]:
    return {
        "main.py": f'"""{title}"""\n\n\ndef main() -> None:\n    print("Hello from {title}")\n\n\n'
                   'if __name__ == "__main__":\n    main()\n',
        "requirements.txt": "# add your dependencies here, one per line\n",
        "README.md": f"# {title}\n\nA Python project created by JARVIS.\n\n## Run\n\n```\npython main.py\n```\n",
        "src/__init__.py": "",
        "tests/__init__.py": "",
        "tests/test_basic.py": "import unittest\n\n\nclass BasicTest(unittest.TestCase):\n"
                              "    def test_truth(self):\n        self.assertTrue(True)\n\n\n"
                              'if __name__ == "__main__":\n    unittest.main()\n',
        "data/.gitkeep": "",
        ".gitignore": "__pycache__/\n.venv/\n.env\n",
    }


def _website(name: str, title: str) -> dict[str, str]:
    return {
        "index.html": f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{title}</title>
  <link rel="stylesheet" href="style.css">
</head>
<body>
  <header><nav><a href="#about">About</a><a href="#projects">Projects</a><a href="#contact">Contact</a></nav></header>
  <main>
    <section class="hero"><h1>{title}</h1><p>Welcome to my website.</p></section>
    <section id="about"><h2>About</h2><p>Write something about yourself here.</p></section>
    <section id="projects"><h2>Projects</h2><div class="cards"><article class="card">Project one</article>
      <article class="card">Project two</article></div></section>
    <section id="contact"><h2>Contact</h2><p>your.email@example.com</p></section>
  </main>
  <script src="script.js"></script>
</body>
</html>
""",
        "style.css": ":root { --bg:#0b1020; --fg:#e8f1ff; --accent:#22d3ee; }\n"
                     "* { box-sizing:border-box; }\nbody { margin:0; font-family:system-ui,sans-serif; background:var(--bg); color:var(--fg); }\n"
                     "nav { display:flex; gap:1.5rem; padding:1rem 2rem; }\nnav a { color:var(--accent); text-decoration:none; }\n"
                     "section { padding:3rem 2rem; max-width:960px; margin:auto; }\n"
                     ".hero { text-align:center; padding:6rem 2rem; }\n.cards { display:grid; gap:1rem; grid-template-columns:repeat(auto-fit,minmax(220px,1fr)); }\n"
                     ".card { border:1px solid var(--accent); border-radius:10px; padding:1.5rem; }\n",
        "script.js": "document.querySelectorAll('nav a').forEach(a => {\n  a.addEventListener('click', e => {\n"
                     "    e.preventDefault();\n    document.querySelector(a.getAttribute('href')).scrollIntoView({ behavior: 'smooth' });\n  });\n});\n",
        "README.md": f"# {title}\n\nOpen `index.html` in a browser.\n",
    }


def _c_family(name: str, title: str, ext: str) -> dict[str, str]:
    if ext == "c":
        src = '#include <stdio.h>\n\nint main(void) {\n    printf("Hello from ' + title + '\\n");\n    return 0;\n}\n'
        build = f"gcc main.c -o {name}.exe"
    else:
        src = '#include <iostream>\n\nint main() {\n    std::cout << "Hello from ' + title + '" << std::endl;\n    return 0;\n}\n'
        build = f"g++ main.cpp -o {name}.exe"
    return {f"main.{ext}": src, "README.md": f"# {title}\n\nBuild: `{build}`\n"}


def _java(name: str, title: str) -> dict[str, str]:
    return {"Main.java": 'public class Main {\n    public static void main(String[] args) {\n'
                         f'        System.out.println("Hello from {title}");\n    }}\n}}\n',
            "README.md": f"# {title}\n\nBuild: `javac Main.java` then `java Main`\n"}


def _sql(name: str, title: str) -> dict[str, str]:
    return {"schema.sql": "CREATE TABLE students (\n  id INTEGER PRIMARY KEY,\n  name TEXT NOT NULL,\n  marks INTEGER\n);\n",
            "queries.sql": "SELECT name, marks FROM students ORDER BY marks DESC;\n",
            "README.md": f"# {title}\n\nSQL scripts created by JARVIS.\n"}


def build_template(kind: str, name: str) -> dict[str, str]:
    title = name.replace("_", " ")
    kind = kind.lower().strip()
    if kind in ("website", "portfolio", "html", "web"):
        return _website(name, title)
    if kind == "python":
        return _python(name, title)
    if kind in ("c", "cpp", "c++"):
        return _c_family(name, title, "c" if kind == "c" else "cpp")
    if kind == "java":
        return _java(name, title)
    if kind == "sql":
        return _sql(name, title)
    raise ToolError(f"I can create these project types: {', '.join(PROJECT_KINDS)}.")


def create_project_files(kind: str, name: str, parent: Path) -> tuple[Path, list[str]]:
    folder_name = safe_project_name(name)
    folder = parent / folder_name
    if folder.exists():
        raise ToolError(f"{folder} already exists, so I did not touch it. Pick another name.")
    files = build_template(kind, folder_name)
    parent.mkdir(parents=True, exist_ok=True)
    folder.mkdir()
    written = []
    for rel, content in files.items():
        target = folder / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        written.append(rel)
        if target.suffix == ".py":
            try:
                py_compile.compile(str(target), doraise=True)
            except py_compile.PyCompileError as exc:           # our own template must always compile
                raise ToolError(f"Generated file failed its syntax check: {exc}") from None
    shutil.rmtree(folder / "__pycache__", ignore_errors=True)
    for cache in folder.rglob("__pycache__"):
        shutil.rmtree(cache, ignore_errors=True)
    return folder, written


def launch_vscode(folder: Path) -> str:
    require_windows("Opening Visual Studio Code")
    exe = find_vscode()
    if not exe:
        raise ToolError("I could not find Visual Studio Code. Install it or set JARVIS_VSCODE_PATH in .env.")
    try:
        subprocess.Popen([exe, str(folder)], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError as exc:
        raise ToolError(f"VS Code would not start: {exc}") from None
    return exe


@tool("create_project", "Create a new coding project (python, website, portfolio, c, cpp, java, sql) "
                        "in a NEW folder and open it in VS Code. Never touches existing folders.",
      {"kind": Param(str, True, "python, website, portfolio, c, cpp, java or sql"),
       "name": Param(str, True, "project name"),
       "folder": Param(str, False, "parent folder, default workspace"),
       "open_in_vscode": Param(bool, False, "open VS Code afterwards, default true")},
      risk="confirm")
def create_project(kind: str, name: str, folder: str = "workspace", open_in_vscode: bool = True) -> str:
    project, written = create_project_files(kind, name, resolve_path(folder))
    missing = [w for w in written if not (project / w).exists()]
    if missing:
        raise ToolError(f"Some files were not created: {', '.join(missing)}")
    msg = f"Created {kind} project at {project} with {len(written)} files."
    if open_in_vscode:
        try:
            launch_vscode(project)
            msg += " Opened in VS Code."
        except ToolError as exc:
            msg += f" (Project is ready, but: {exc})"
    return msg


def find_project_folders(query: str, roots: list[Path], max_depth: int = 2) -> list[Path]:
    """Folders (up to max_depth levels below each root) whose name contains every word of the query."""
    words = [w for w in re.split(r"\W+", query.lower()) if w]
    hits: set[Path] = set()

    def walk(folder: Path, depth: int) -> None:
        try:
            children = [c for c in folder.iterdir() if c.is_dir() and not c.name.startswith(".")]
        except OSError:
            return
        for child in children:
            if words and all(w in re.sub(r"[_\-]", " ", child.name.lower()) for w in words):
                hits.add(child)
            if depth < max_depth:
                walk(child, depth + 1)

    for root in roots:
        if root.is_dir():
            walk(root, 1)
    return sorted(hits)


@tool("find_project", "Find a project folder by name in the workspace, documents, desktop and extra roots.",
      {"name": Param(str, True, "project name or some words from it")})
def find_project(name: str) -> str:
    from config import settings
    roots = [settings.WORKSPACE_DIR, Path.home() / "Documents", Path.home() / "Desktop", *settings.EXTRA_ROOTS]
    hits = find_project_folders(name, roots)
    if not hits:
        return f"I could not find a project folder matching '{name}'."
    return "Found:\n" + "\n".join(f"  {h}" for h in hits[:10])


@tool("open_in_vscode", "Open an existing project folder or file in Visual Studio Code.",
      {"path": Param(str, True, "project folder or file")})
def open_in_vscode(path: str) -> str:
    target = resolve_path(path)
    if not target.exists():
        raise ToolError(f"{target} does not exist, so I did not open anything.")
    launch_vscode(target)
    return f"Opened {target} in VS Code."
