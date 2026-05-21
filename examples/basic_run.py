"""Minimal Razor Agent local usage example."""

from razor.runtime.engine import ExecutionEngine


def main() -> None:
    engine = ExecutionEngine()
    result = engine.run(user_input="summarize this note")
    print(result)


if __name__ == "__main__":
    main()
