"""Start the window, or run once without it: --headless INPUT OUTPUT (default settings)."""

import sys
from pathlib import Path


def main() -> int:
    if len(sys.argv) == 4 and sys.argv[1] == "--headless":
        from image_orchestrator.run import Options, run

        run(Options(Path(sys.argv[2]).absolute(), Path(sys.argv[3]).absolute()))
        return 0
    from image_orchestrator.ui import main as window

    window()
    return 0


if __name__ == "__main__":
    sys.exit(main())
