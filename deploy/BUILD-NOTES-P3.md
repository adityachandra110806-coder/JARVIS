# P3-b build notes (ambient + run-anywhere deploy)

Built fast, unverified by the verify stage. Nothing installed or started.

- deploy/systemd: platform unit (hardened, halt-refusing ExecStartPre), compose unit, README.
- deploy/wsl: setup-wsl.ps1 (confirm-before-run), bootstrap-in-wsl.sh (runbook Stages 1-5 layout).
- deploy/check: enforcement-check.sh + enforcement_check.py (ENFORCED/ADVISORY verdict, blockers).
- jarvis_platform/ambient: TTS, Home Assistant light, ntfy, console, fake backends + AmbientPresence.

Gaps: scripts and units never run (no WSL/VM/systemd); `python -m jarvis_platform daemon` comes
from the parallel P3-a builder; enforcement_check output parsing assumes core.bootstrap prints the
words ENFORCED/ADVISORY (fail-closed to ADVISORY otherwise); bootstrap script copies no app
(runbook Stage 6 is manual); pyttsx3 not in requirements; F-093/F-094 still block deployment.