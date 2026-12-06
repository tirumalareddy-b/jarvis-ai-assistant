"""Tool registry: every action JARVIS can perform is registered here.

A tool is a normal Python function decorated with @tool(...). The planner only
sees names, descriptions and parameters; it can never call anything unregistered.
"""
import sys
from dataclasses import dataclass
from typing import Callable


class ToolError(Exception):
    """A tool failed in a way the user should be told about."""


class ToolArgError(ValueError):
    """The planner supplied missing or invalid arguments."""


@dataclass(frozen=True)
class Param:
    kind: type = str
    required: bool = True
    desc: str = ""


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    params: dict
    risk: str                    # "safe" runs directly, "confirm" asks the user first
    func: Callable[..., str]


_TOOLS: dict[str, Tool] = {}


def is_windows() -> bool:
    return sys.platform == "win32"


def require_windows(feature: str) -> None:
    if not is_windows():
        raise ToolError(f"{feature} only works on Windows.")


def tool(name: str, description: str, params: dict | None = None, risk: str = "safe"):
    if risk not in ("safe", "confirm"):
        raise ValueError("risk must be 'safe' or 'confirm'")

    def decorator(func):
        _TOOLS[name] = Tool(name, description, params or {}, risk, func)
        return func
    return decorator


def get_tool(name: str) -> Tool | None:
    return _TOOLS.get(name)


def all_tools() -> dict[str, Tool]:
    return dict(_TOOLS)


def _coerce(name: str, value, kind: type):
    if isinstance(value, (dict, list)):
        raise ToolArgError(f"argument '{name}' has the wrong type")
    if kind is bool:
        if isinstance(value, bool):
            return value
        text = str(value).strip().lower()
        if text in ("true", "yes", "1"):
            return True
        if text in ("false", "no", "0"):
            return False
        raise ToolArgError(f"argument '{name}' must be true or false")
    if kind is int:
        if isinstance(value, bool):
            raise ToolArgError(f"argument '{name}' must be a number")
        try:
            return int(float(value))
        except (TypeError, ValueError):
            raise ToolArgError(f"argument '{name}' must be a number") from None
    return str(value).strip()


def validate_args(tool_obj: Tool, args) -> dict:
    """Return cleaned arguments or raise ToolArgError. Unknown arguments are dropped."""
    if not isinstance(args, dict):
        raise ToolArgError("'args' must be an object")
    clean = {}
    for name, param in tool_obj.params.items():
        if name in args and args[name] not in (None, ""):
            clean[name] = _coerce(name, args[name], param.kind)
        elif param.required:
            raise ToolArgError(f"tool '{tool_obj.name}' needs argument '{name}'")
    return clean


def signature(tool_obj: Tool) -> str:
    parts = []
    for name, p in tool_obj.params.items():
        suffix = "" if p.required else " optional"
        parts.append(f"{name}: {p.kind.__name__}{suffix}")
    return f"{tool_obj.name}({', '.join(parts)})"


def describe_for_prompt() -> str:
    return "\n".join(f"- {signature(t)} : {t.description}" for t in _TOOLS.values())
