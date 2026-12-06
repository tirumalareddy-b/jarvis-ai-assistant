"""Start JARVIS. Default: desktop HUD. `python main.py --console` = text version, `python main.py --api` = REST API."""
import sys


def main() -> None:
    if "--api" in sys.argv:
        from api.server import run
        run()
        return
    if "--console" in sys.argv:
        from interfaces.console import run
        run()
        return
    try:
        from interfaces.desktop_ui import run
    except ImportError as exc:
        print(f"Desktop UI needs PyQt6 ({exc}).\nRun: pip install -r requirements.txt\n"
              "Starting the console version instead.\n")
        from interfaces.console import run
    run()


if __name__ == "__main__":
    main()
