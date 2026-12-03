import runpy
import subprocess
import tempfile
from unittest.mock import Mock

import pytest

from capabilities import scheduling


def test_direct_demo_simulates_lifecycle_without_scheduler_calls(monkeypatch, tmp_path, capsys):
    unexpected_call = Mock(side_effect=AssertionError("Demo called the real scheduler"))
    monkeypatch.setattr(scheduling, "create_one_shot_task", unexpected_call)
    monkeypatch.setattr(scheduling, "task_exists", unexpected_call)
    monkeypatch.setattr(scheduling, "delete_task", unexpected_call)
    monkeypatch.setattr(subprocess, "Popen", unexpected_call)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))

    marker = tmp_path / "jarvis_schedule_demo_marker.txt"
    trigger = tmp_path / "jarvis_schedule_trigger.py"
    marker.write_text("existing marker", encoding="utf-8")
    trigger.write_text("existing trigger", encoding="utf-8")

    with pytest.raises(SystemExit) as exit_info:
        runpy.run_module("capabilities.scheduling_demo", run_name="__main__")

    assert exit_info.value.code == 0
    unexpected_call.assert_not_called()
    assert marker.read_text(encoding="utf-8") == "existing marker"
    assert trigger.read_text(encoding="utf-8") == "existing trigger"
    assert set(tmp_path.iterdir()) == {marker, trigger}

    output = capsys.readouterr().out.splitlines()
    assert [line.split(":", 1)[0] for line in output] == [
        "[simulation] Scheduled",
        "[simulation] Confirmed",
        "[simulation] Fired",
        "[simulation] Removed",
    ]
