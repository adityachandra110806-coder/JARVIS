"""Explicit test-only executable binding; never used by production code."""
import subprocess


class TestExecutableBinding:
    __test__ = False

    def __init__(self, path):
        self.path = path

    def verify(self):
        return None

    def run(self, tail, **kwargs):
        return subprocess.run([self.path, *tail], **kwargs)
