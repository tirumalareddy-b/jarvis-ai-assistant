"""Permission layer: risky tools never run without an explicit yes from the user."""
from core.logger import get_logger

log = get_logger("jarvis.permission")


class PermissionManager:
    def __init__(self, confirm=None) -> None:
        # confirm(question: str) -> bool. Without one, risky actions are always refused.
        self.confirm = confirm

    def check(self, tool, args: dict) -> bool:
        if tool.risk == "safe":
            return True
        if self.confirm is None:
            log.warning("Denied %s %s (no confirmation handler)", tool.name, args)
            return False
        question = f"{tool.description} -> {tool.name} {args if args else ''}".strip()
        allowed = bool(self.confirm(question))
        log.info("User %s %s %s", "allowed" if allowed else "denied", tool.name, args)
        return allowed
