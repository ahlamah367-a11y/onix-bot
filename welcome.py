"""Entry point for the existing Render web service."""
from pathlib import Path
import runpy

if __name__ == "__main__":
    runpy.run_path(str(Path(__file__).with_name("mega_bot_upgraded-1.py")), run_name="__main__")
