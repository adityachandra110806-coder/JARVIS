"""DEPRECATED (owner decision 8, Aditya 2026-12-10): use jarvis_platform.tools.batch2.sync instead.

This old capabilities/ module is kept only for reference and its existing tests;
production code (jarvis_platform) must not import it. Importing it emits a
DeprecationWarning. Deletion is a separate, later owner decision.

Standalone entry point: python -m capabilities.cross_device_sync_server [port]"""

import warnings as _warnings

_warnings.warn(
    "capabilities.cross_device_sync_server is DEPRECATED (owner decision 8, 2026-12-10); "
    "use jarvis_platform.tools.batch2.sync instead",
    DeprecationWarning, stacklevel=2)

import sys
import os

from capabilities.cross_device_sync import serve

if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    host = os.environ.get("JARVIS_SYNC_HOST", "127.0.0.1")
    print(f"serving on {host}:{port}", flush=True)
    serve(host, port, {"origin": "windows-host", "counter": 0})
