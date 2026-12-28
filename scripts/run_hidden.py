"""Task Scheduler entry point: run run_scheduled.ps1 with no visible window.

Started through pythonw.exe (no console). With Windows Terminal as the default
terminal, `powershell.exe -WindowStyle Hidden` still opens a window, and
`conhost.exe --headless` drops the exit code that RestartOnFailure relies on.
Usage: pythonw.exe run_hidden.py -Trigger evening
"""
import os
import subprocess
import sys
from pathlib import Path

powershell = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32' / 'WindowsPowerShell' / 'v1.0' / 'powershell.exe'
script = Path(__file__).with_name('run_scheduled.ps1')
command = [str(powershell), '-NoProfile', '-NonInteractive', '-File', str(script), *sys.argv[1:]]
sys.exit(subprocess.run(command, creationflags=subprocess.CREATE_NO_WINDOW).returncode)
