"""Time, system stats, screenshots, lock and shutdown."""
import subprocess
from datetime import datetime

from config import settings
from core.logger import get_logger
from tools.registry import Param, ToolError, require_windows, tool

log = get_logger("jarvis.tools.system")


@tool("get_time", "Tell the current date and time.")
def get_time() -> str:
    return datetime.now().strftime("It is %I:%M %p on %A, %d %B %Y.")


@tool("get_system_stats", "Show battery, CPU, RAM and disk usage of this computer.")
def get_system_stats() -> str:
    try:
        import psutil
    except ImportError as exc:
        raise ToolError("psutil is not installed. Run: pip install -r requirements.txt") from exc
    cpu = psutil.cpu_percent(interval=0.5)
    ram = psutil.virtual_memory()
    disk = psutil.disk_usage(settings.BASE_DIR.anchor or "/")
    lines = [
        f"CPU: {cpu:.0f}% used",
        f"RAM: {ram.percent:.0f}% used ({ram.used / 1e9:.1f} of {ram.total / 1e9:.1f} GB)",
        f"Disk: {disk.percent:.0f}% used ({disk.free / 1e9:.0f} GB free)",
    ]
    battery = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
    if battery is not None:
        state = "charging" if battery.power_plugged else "on battery"
        lines.append(f"Battery: {battery.percent:.0f}% ({state})")
    return "\n".join(lines)


@tool("take_screenshot", "Take a screenshot and save it in the JARVIS data folder.")
def take_screenshot() -> str:
    require_windows("Screenshots")
    try:
        from PIL import ImageGrab
    except ImportError as exc:
        raise ToolError("Pillow is not installed. Run: pip install -r requirements.txt") from exc
    folder = settings.DATA_DIR / "screenshots"
    folder.mkdir(exist_ok=True)
    path = folder / f"screenshot_{datetime.now():%Y%m%d_%H%M%S}.png"
    ImageGrab.grab().save(path)
    log.info("Screenshot saved %s", path)
    return f"Screenshot saved to {path}"


@tool("lock_pc", "Lock the computer screen.", risk="confirm")
def lock_pc() -> str:
    require_windows("Locking the PC")
    import ctypes
    ctypes.windll.user32.LockWorkStation()
    log.info("PC locked")
    return "Locking the PC."


@tool("shutdown_pc", "Shut the computer down, optionally after some minutes.",
      {"minutes": Param(int, False, "delay in minutes, 0 for almost immediately")},
      risk="confirm")
def shutdown_pc(minutes: int = 0) -> str:
    require_windows("Shutdown")
    if minutes < 0 or minutes > 1440:
        raise ToolError("Minutes must be between 0 and 1440.")
    seconds = minutes * 60 if minutes > 0 else 10   # 10 s grace period so it can be cancelled
    subprocess.run(["shutdown", "/s", "/t", str(seconds)], check=False)
    log.warning("Shutdown scheduled in %d seconds", seconds)
    when = f"{minutes} minute(s)" if minutes > 0 else "10 seconds"
    return f"Shutting down in {when}. Say 'cancel shutdown' to stop it."


@tool("cancel_shutdown", "Cancel a scheduled shutdown.")
def cancel_shutdown() -> str:
    require_windows("Cancelling shutdown")
    result = subprocess.run(["shutdown", "/a"], capture_output=True, text=True)
    log.info("Shutdown cancel requested (code %s)", result.returncode)
    return "Shutdown cancelled." if result.returncode == 0 else "No shutdown was scheduled."


# ---------------- volume, media keys, brightness, show desktop, restart, sleep ----------------
VK_VOLUME = {"mute": 0xAD, "down": 0xAE, "up": 0xAF}
VK_MEDIA = {"next": 0xB0, "previous": 0xB1, "stop": 0xB2, "play_pause": 0xB3}


def _press(*keys: int) -> None:
    import ctypes
    user32 = ctypes.windll.user32
    for vk in keys:
        user32.keybd_event(vk, 0, 0, 0)
    for vk in reversed(keys):
        user32.keybd_event(vk, 0, 2, 0)


def _powershell(script: str):
    return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                          capture_output=True, text=True, timeout=20,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


@tool("volume", "Change speaker volume. action: up, down, mute (toggle) or set. amount is a percent.",
      {"action": Param(str, True, "up, down, mute or set"),
       "amount": Param(int, False, "percent, default 10; required for set")})
def volume(action: str, amount: int = -1) -> str:
    require_windows("Volume control")
    action = action.strip().lower()
    if action not in ("up", "down", "mute", "set"):
        raise ToolError("Volume action must be up, down, mute or set.")
    if action == "mute":
        _press(VK_VOLUME["mute"])
        return "Toggled mute."
    if action == "set":
        if amount < 0:
            raise ToolError("Tell me the volume level, for example 'set volume to 40'.")
        level = min(100, amount)
        for _ in range(50):
            _press(VK_VOLUME["down"])
        for _ in range(round(level / 2)):
            _press(VK_VOLUME["up"])
        return f"Volume set to about {level}%."
    steps = max(1, round((amount if amount > 0 else 10) / 2))     # one key press is about 2%
    for _ in range(min(steps, 50)):
        _press(VK_VOLUME[action])
    return f"Volume {action}."


@tool("media", "Control music/video playback. action: play_pause, play, pause, next, previous, stop.",
      {"action": Param(str, True, "play_pause, play, pause, next, previous or stop")})
def media(action: str) -> str:
    require_windows("Media control")
    action = action.strip().lower()
    if action in ("play", "pause", "resume"):
        action = "play_pause"
    if action not in VK_MEDIA:
        raise ToolError("Media action must be play_pause, next, previous or stop.")
    _press(VK_MEDIA[action])
    return f"Media: {action.replace('_', '/')}."


def _get_brightness() -> int:
    result = _powershell("(Get-CimInstance -Namespace root/WMI "
                         "-ClassName WmiMonitorBrightness).CurrentBrightness")
    digits = "".join(ch for ch in result.stdout.split()[0] if ch.isdigit()) if result.stdout.split() else ""
    if not digits:
        raise ToolError("I can't read the screen brightness on this display.")
    return int(digits)


@tool("brightness", "Change laptop screen brightness. action: up, down or set. amount is a percent.",
      {"action": Param(str, True, "up, down or set"),
       "amount": Param(int, False, "percent, default 20; required for set")})
def brightness(action: str, amount: int = -1) -> str:
    require_windows("Brightness control")
    action = action.strip().lower()
    if action not in ("up", "down", "set"):
        raise ToolError("Brightness action must be up, down or set.")
    if action == "set":
        if amount < 0:
            raise ToolError("Tell me the brightness level, for example 'set brightness to 60'.")
        level = min(100, amount)
    else:
        step = amount if amount > 0 else 20
        level = _get_brightness() + (step if action == "up" else -step)
        level = max(0, min(100, level))
    result = _powershell("Invoke-CimMethod -InputObject (Get-CimInstance -Namespace root/WMI "
                         "-ClassName WmiMonitorBrightnessMethods) -MethodName WmiSetBrightness "
                         f"-Arguments @{{Timeout=1;Brightness={int(level)}}}")
    if result.returncode != 0:
        raise ToolError("This display does not allow brightness control "
                        "(external monitors usually don't).")
    return f"Brightness set to {level}%."


@tool("show_desktop", "Minimise all windows and show the desktop.")
def show_desktop() -> str:
    require_windows("Show desktop")
    _press(0x5B, 0x44)         # Windows key + D
    return "Showing the desktop."


@tool("restart_pc", "Restart the computer, optionally after some minutes.",
      {"minutes": Param(int, False, "delay in minutes, 0 for almost immediately")}, risk="confirm")
def restart_pc(minutes: int = 0) -> str:
    require_windows("Restart")
    if minutes < 0 or minutes > 1440:
        raise ToolError("Minutes must be between 0 and 1440.")
    seconds = minutes * 60 if minutes > 0 else 10
    subprocess.run(["shutdown", "/r", "/t", str(seconds)], check=False)
    log.warning("Restart scheduled in %d seconds", seconds)
    return "Restarting in " + (f"{minutes} minute(s)." if minutes else "10 seconds.") + \
           " Say 'cancel shutdown' to stop it."


@tool("sleep_pc", "Put the computer to sleep.", risk="confirm")
def sleep_pc() -> str:
    require_windows("Sleep")
    subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])
    log.info("Sleep requested")
    return "Going to sleep."
