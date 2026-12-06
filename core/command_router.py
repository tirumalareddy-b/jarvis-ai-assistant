"""Runs validated plan steps: permission check, execution, error handling, logging."""
from dataclasses import dataclass

from core.logger import get_logger
from tools.registry import ToolError, get_tool

log = get_logger("jarvis.router")


@dataclass
class StepResult:
    tool: str
    ok: bool
    message: str
    options: list | None = None      # profiles to choose from when the request was ambiguous


class CommandRouter:
    def __init__(self, permission) -> None:
        self.permission = permission

    def run_step(self, step: dict) -> StepResult:
        tool_obj = get_tool(step["tool"])
        args = step["args"]
        if tool_obj is None:
            return StepResult(step["tool"], False, "Unknown tool.")
        if not self.permission.check(tool_obj, args):
            return StepResult(tool_obj.name, False, "Cancelled, nothing was changed.")
        try:
            message = tool_obj.func(**args)
            log.info("Tool %s ok", tool_obj.name)
            return StepResult(tool_obj.name, True, message)
        except ToolError as exc:
            log.warning("Tool %s failed: %s", tool_obj.name, exc)
            return StepResult(tool_obj.name, False, str(exc), getattr(exc, "options", None))
        except Exception as exc:  # last safety net so one bad tool never crashes JARVIS
            log.exception("Tool %s crashed", tool_obj.name)
            return StepResult(tool_obj.name, False, f"Unexpected error: {exc}")

    def run_plan(self, steps: list[dict]) -> list[StepResult]:
        results = []
        for step in steps:
            result = self.run_step(step)
            results.append(result)
            if not result.ok:        # later steps may depend on this one, so stop
                break
        return results
