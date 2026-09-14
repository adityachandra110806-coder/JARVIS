"""Standalone entry point: python -m capabilities.cross_device_sync_server [port]"""
import sys
import os

from capabilities.cross_device_sync import serve

if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    host = os.environ.get("JARVIS_SYNC_HOST", "127.0.0.1")
    print(f"serving on {host}:{port}", flush=True)
    serve(host, port, {"origin": "windows-host", "counter": 0})
