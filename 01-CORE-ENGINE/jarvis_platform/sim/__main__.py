"""python -m jarvis_platform.sim run-all [--report out.md]"""
import sys

from .runner import main

sys.exit(main())
