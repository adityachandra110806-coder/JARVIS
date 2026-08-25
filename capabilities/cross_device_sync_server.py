"""Standalone entry point: python -m capabilities.cross_device_sync_server [port]"""
import sys

from capabilities.cross_device_sync import serve

if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    print(f"serving on 0.0.0.0:{port}", flush=True)
    serve("0.0.0.0", port, {"origin": "windows-host", "counter": 0})
