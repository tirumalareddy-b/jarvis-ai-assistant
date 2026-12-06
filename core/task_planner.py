"""Turns a natural-language request into a validated list of tool steps (strict JSON)."""
import json
from dataclasses import dataclass, field

from config import settings
from core.logger import get_logger
from tools.registry import ToolArgError, all_tools, describe_for_prompt, get_tool, validate_args

log = get_logger("jarvis.planner")

PROMPT = """You are the task planner of a Windows assistant. Convert the user's request into JSON.
Reply with JSON only, in exactly this shape:
{{"steps": [{{"tool": "<tool name>", "args": {{...}}}}]}}

Rules:
- Use ONLY these tools:
{tools}
- If the request is a question, explanation, coding help or normal conversation, return {{"steps": []}}.
- Use the fewest steps needed. Never invent tools or arguments.
- Websites (gmail, whatsapp web, youtube, github...) are opened with open_website, never open_app.
- If the user names a Chrome profile or Google account/email, use open_in_chrome_profile with args "profile" and optional "url".
- To search inside a site (youtube, google, github, maps, amazon...) use search_site, optionally with "profile".
- Do not add any text outside the JSON.

Examples:
User: open notepad
{{"steps": [{{"tool": "open_app", "args": {{"name": "notepad"}}}}]}}
User: search youtube for lo-fi music
{{"steps": [{{"tool": "search_youtube", "args": {{"query": "lo-fi music"}}}}]}}
User: shut down my pc in 30 minutes
{{"steps": [{{"tool": "shutdown_pc", "args": {{"minutes": 30}}}}]}}
User: organize my downloads folder
{{"steps": [{{"tool": "organize_downloads", "args": {{}}}}]}}
User: open gmail
{{"steps": [{{"tool": "open_website", "args": {{"url": "gmail"}}}}]}}
User: in my personal mail me@gmail.com open whatsapp in a new tab
{{"steps": [{{"tool": "open_in_chrome_profile", "args": {{"profile": "me@gmail.com", "url": "whatsapp web"}}}}]}}
User: open my study profile
{{"steps": [{{"tool": "open_in_chrome_profile", "args": {{"profile": "study"}}}}]}}
User: open youtube and search mrbeast
{{"steps": [{{"tool": "search_site", "args": {{"site": "youtube", "query": "mrbeast"}}}}]}}
User: show my chrome profiles
{{"steps": [{{"tool": "list_chrome_profiles", "args": {{}}}}]}}
User: what is a linked list?
{{"steps": []}}
"""


class PlanError(Exception):
    pass


@dataclass
class Plan:
    steps: list[dict] = field(default_factory=list)
    error: str = ""


def parse_json(raw: str) -> dict:
    text = raw.strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise PlanError("reply was not valid JSON") from None
        try:
            data = json.loads(text[start:end + 1])
        except json.JSONDecodeError:
            raise PlanError("reply was not valid JSON") from None
    if isinstance(data, list):
        data = {"steps": data}
    if not isinstance(data, dict):
        raise PlanError("reply must be a JSON object")
    return data


def validate_plan(data: dict) -> list[dict]:
    steps = data.get("steps")
    if not isinstance(steps, list):
        raise PlanError("missing 'steps' list")
    if len(steps) > settings.MAX_PLAN_STEPS:
        raise PlanError(f"too many steps (max {settings.MAX_PLAN_STEPS})")
    clean = []
    for step in steps:
        if not isinstance(step, dict) or not isinstance(step.get("tool"), str):
            raise PlanError("every step needs a 'tool' name")
        tool_obj = get_tool(step["tool"])
        if tool_obj is None:
            raise PlanError(f"unknown tool '{step['tool']}'. Allowed: {', '.join(all_tools())}")
        try:
            args = validate_args(tool_obj, step.get("args", {}))
        except ToolArgError as exc:
            raise PlanError(str(exc)) from None
        clean.append({"tool": tool_obj.name, "args": args})
    return clean


_SKIP_ARGS = {"action", "amount", "minutes", "path", "title"}


def plan_is_grounded(text: str, steps: list[dict]) -> bool:
    """A small model sometimes invents a request ('search youtube for linked list' out of thin air).
    Every text argument of every step must really appear (roughly) in what the user said."""
    import difflib
    import re
    said = re.sub(r"[^a-z0-9@. ]", " ", text.lower())
    squashed = said.replace(" ", "")
    tokens = [w for w in said.split() if w]
    for step in steps:
        for name, value in step["args"].items():
            if name in _SKIP_ARGS or not isinstance(value, str) or not value.strip():
                continue
            wanted = re.sub(r"[^a-z0-9@. ]", " ", value.lower()).split()
            for word in wanted:
                if word in squashed or any(difflib.SequenceMatcher(None, word, t).ratio() >= 0.7 for t in tokens):
                    break
            else:
                return False             # not one word of this argument was ever said
    return True


class TaskPlanner:
    def __init__(self, service) -> None:
        self.service = service

    def make_plan(self, text: str) -> Plan:
        messages = [
            {"role": "system", "content": PROMPT.format(tools=describe_for_prompt())},
            {"role": "user", "content": text},
        ]
        last_error = ""
        for attempt in range(1 + settings.PLANNER_RETRIES):
            raw = self.service.chat(messages, json_mode=True, temperature=0.0)
            try:
                steps = validate_plan(parse_json(raw))
                log.info("Plan accepted (attempt %d): %s", attempt + 1, steps)
                return Plan(steps)
            except PlanError as exc:
                last_error = str(exc)
                log.warning("Plan rejected (attempt %d): %s | raw=%s", attempt + 1, exc, raw[:200])
                messages += [
                    {"role": "assistant", "content": raw},
                    {"role": "user", "content": f"That JSON was invalid: {exc}. "
                                                "Return corrected JSON only."},
                ]
        return Plan([], error=last_error)
