"""Type commands in a terminal: python -m home_automation.cli"""
from .dispatcher import build_dispatcher


def main():
    d = build_dispatcher()
    print("Type a command (Yoruba, Hausa, Igbo or English). Blank line to quit.")
    while (line := input("> ").strip()):
        r = d.handle_text(line)
        print(f"[{r['status']}] {r['message']}\n    parsed: {r['command']}")


if __name__ == "__main__":
    main()
