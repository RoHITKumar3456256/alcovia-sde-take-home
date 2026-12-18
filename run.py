"""One-command start for Alcovia SDE.

Installs nothing silently. Starts uvicorn on 127.0.0.1:8000.

Usage:
    python run.py      # starts the server (requires dependencies installed)
    pip install -r requirements.txt  # install dependencies first
"""
import subprocess
import sys


if __name__ == "__main__":
    subprocess.run(
        [sys.executable, "-m", "uvicorn", "app.main:app",
         "--host", "127.0.0.1", "--port", "8000"]
    )