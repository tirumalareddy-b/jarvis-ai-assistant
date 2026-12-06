"""Text interface: reads from the keyboard, prints the assistant's reply."""
from core.assistant import Assistant


def ask_confirmation(question: str) -> bool:
    """Shown before any risky action. Only 'y' or 'yes' allows it."""
    try:
        answer = input(f"  [CONFIRM] {question}\n  Allow? (y/n) > ")
    except (KeyboardInterrupt, EOFError):
        return False
    return answer.strip().lower() in ("y", "yes")


def run() -> None:
    assistant = Assistant(confirm=ask_confirmation)
    print(assistant.greet())

    while assistant.running:
        try:
            text = input("You > ")
        except (KeyboardInterrupt, EOFError):   # Ctrl+C or Ctrl+Z
            print("\nGoodbye!")
            break

        print("  thinking...", end="", flush=True)
        reply = assistant.handle(text)
        print("\r" + " " * 14 + "\r", end="", flush=True)   # erase 'thinking...'
        if reply:
            print(f"{assistant.name} > {reply}")
