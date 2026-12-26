"""BT Remote Server launcher (also the PyInstaller entry script)."""
from btremote.app import main

if __name__ == "__main__":
    raise SystemExit(main())
