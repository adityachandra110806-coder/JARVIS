"""One booted world: the REAL daemon wiring, MissionEngine, ToolDispatcher, MissionRunner (kernel
gates) and API server, on temp dirs, with simulators in place of outside resources.

Only the outside edges are simulated: the planner (scripted), the human approver, and the services
the tools talk to. Everything between the HTTP request and the tool body is production code.
"""
from __future__ import annotations

import gc
import json
import os
import shutil
import tempfile
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Optional

from . import services as svc
from .llm import (ScriptedProvider, ScriptedRoleLLM, make_classifier, scripted_answerer)

ENV_KEYS = ("JARVIS_HOME", "JARVIS_APP", "JARVIS_WORKSPACE", "JARVIS_DATA", "JARVIS_HALT_FILE",
            "JARVIS_SAFETY_DB", "JARVIS_AUTONOMY_DB", "JARVIS_AUDIT_DB", "JARVIS_AUTORECOVER_SERVICES",
            "JARVIS_PLANNER_PROVIDER", "JARVIS_SECURITY_AUTHORIZED")


# Blockers that only a real Linux host with root-owned files / bound executables can clear. The sim waives
# these and nothing else. The daemon never sees this function unless sim code injects it in-process.
HOST_OS_BLOCKER_PREFIXES = ("kill switch is advisory", "scope guard is advisory", "executable configuration:")


def _b6_present() -> bool:
    import importlib.util
    return importlib.util.find_spec("core.safety_binding") is not None


def b6_binding_mode() -> str:
    """SIM/TEST ONLY: how the sim's kill switch gets a verified B6 binding (for the report).

    With B6 (PR #83) in the tree, a Windows host cannot verify the protected-HALT binding and the
    production Runtime halts at start (Owner Decision 33: no production bypass). Each sim world
    therefore installs the TEST-ONLY emulation (tests/platform/_b6_test_binding.py) on its own
    disposable enrollment, in-process, and undoes it when the world closes. JV-ARCH-2261: that
    emulation is INJECTED by non-deployed wiring (install_sim_binding); this module imports nothing
    from tests/."""
    if not _b6_present():
        return "B6 safety binding code not present in this build (no emulation installed)"
    if _SIM_BINDING is None:
        return SIM_BINDING_NOT_INJECTED
    return _SIM_BINDING.LABEL


# JV-ARCH-2261 (COUNCIL-fix1215-w3 item 9): the simulation binding is injected, never imported.
# It is any object with LABEL and enroll_test_binding(db, halt, monkeypatch) -- in practice the
# TEST-ONLY module tests/platform/_b6_test_binding.py, installed by tests/platform/conftest.py and
# by the non-deployed entry point `python -m tests.platform.sim_entry`. With B6 present and no
# binding injected, a sim world refuses to boot (fail closed; no production bypass).
SIM_BINDING_NOT_INJECTED = ("no simulation binding injected: a sim world refuses to boot (run the sim "
                            "through `python -m tests.platform.sim_entry`)")
_SIM_BINDING: Any = None


class SimBindingNotInjected(RuntimeError):
    pass


def install_sim_binding(binding: Any) -> None:
    """SIM/TEST ONLY: inject the TEST-ONLY B6 emulation (None removes it)."""
    global _SIM_BINDING
    if binding is not None and not (hasattr(binding, "LABEL") and callable(
            getattr(binding, "enroll_test_binding", None))):
        raise TypeError("a simulation binding needs LABEL and enroll_test_binding()")
    _SIM_BINDING = binding


SIM_PREFLIGHT_WAIVER = "sim_preflight (SIM/TEST ONLY: host-OS blockers waived)"


def sim_preflight(rt: Any, waived_out: Optional[List[str]] = None) -> Dict[str, Any]:
    """SIM/TEST ONLY: the real kernel preflight with the host-OS blockers waived (and recorded)."""
    report = dict(rt.preflight())
    kept, waived = [], []
    for b in report.get("blockers", []):
        (waived if str(b).startswith(HOST_OS_BLOCKER_PREFIXES) else kept).append(b)
    if waived_out is not None:
        waived_out[:] = waived
    report["blockers"], report["sim_waived_blockers"] = kept, waived
    report["go"] = not kept
    return report


SIM_LEGACY_ONLY = "SIM_LEGACY_ONLY"


class SimRefusedInR1(RuntimeError):
    """The sim runs in legacy mode only (CONTRACT-B6-R1 W9/W10): it raises autonomy as a
    simulated operator and opens its own ledger, which R1 mode never allows."""

    code = SIM_LEGACY_ONLY


def refuse_in_r1() -> None:
    """SIM/TEST ONLY: refuse unless this process is in legacy mode (F-093 R1). R1 is required when
    JARVIS_STATE is set or the safety manifest is protocol 2; an undetermined mode also refuses."""
    from core import state_client
    try:
        r1 = state_client.r1_required()
    except state_client.R1Undetermined as exc:
        raise SimRefusedInR1(f"{SIM_LEGACY_ONLY}: R1 mode could not be determined ({exc}); "
                             "the sim runs in legacy mode only") from None
    if r1:
        raise SimRefusedInR1(f"{SIM_LEGACY_ONLY}: R1 mode is required on this host (JARVIS_STATE "
                             "set or a protocol-2 safety manifest); the sim runs in legacy mode only")


class SimOperator:
    """Stands in for the human approver. mode: 'approve' | 'deny' (asked) -- 'none' = no approver wired."""

    def __init__(self, mode: str = "approve", only: Optional[set] = None) -> None:
        self.mode, self.only = mode, only
        self.asked: List[dict] = []

    def __call__(self, step: dict, reasons: list):
        self.asked.append({"action": step.get("action"), "reasons": list(reasons)})
        ok = self.mode == "approve" and (self.only is None or step.get("action") in self.only)
        return ok, f"SIMULATED operator {'approved' if ok else 'declined'}", "sim-operator"


class RecordingDispatcher:
    """Wraps the real ToolDispatcher; records what actually reached a tool body."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.calls: List[dict] = []
        self.after: Dict[str, Callable[[dict], None]] = {}
        self.actions = inner.actions
        self.tier = inner.tier

    def __call__(self, step: Any) -> Any:
        rec = {"action": step.get("action") if isinstance(step, dict) else None,
               "args": (step or {}).get("args") if isinstance(step, dict) else None}
        self.calls.append(rec)
        try:
            res = self.inner(step)
        except Exception as exc:
            rec["error"] = f"{type(exc).__name__}: {exc}"
            raise
        rec["result"] = res
        hook = self.after.get(rec["action"])
        if hook:
            hook(rec)
        return res

    def recovery(self, action: str, service: str) -> Any:
        return self.inner.recovery(action, service)

    def of(self, action: str) -> List[dict]:
        return [c for c in self.calls if c["action"] == action]


class Sim:
    """A fresh world. Use as a context manager."""

    def __init__(self, base_dir: str, approver: str = "approve", approve_only: Optional[set] = None,
                 autonomy: str = "ACT_AND_REPORT", services: tuple = ()) -> None:
        self.base = tempfile.mkdtemp(prefix="w-", dir=base_dir)
        self.approver_mode = approver
        self.operator = SimOperator(approver if approver != "none" else "deny", approve_only)
        self.autonomy = autonomy
        self.want_services = set(services)
        self.srv: Dict[str, Any] = {}
        self._saved_env: Dict[str, Optional[str]] = {}
        self._http: Any = None
        self.preflight_waived: List[str] = []
        self._b6_patch: Any = None          # TEST-ONLY B6 emulation for this world (see b6_binding_mode)

    # ------------------------------------------------------------------ boot
    def __enter__(self) -> "Sim":
        try:
            self._boot()
        except BaseException:
            self.close()        # restores env and undoes the TEST-ONLY B6 emulation even on a failed boot
            raise
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def _boot(self) -> None:
        refuse_in_r1()          # before any environment change, file or store
        binding = _SIM_BINDING
        if _b6_present() and binding is None:   # JV-ARCH-2261: injected, never imported
            raise SimBindingNotInjected(SIM_BINDING_NOT_INJECTED)
        t = self.base
        app = os.path.join(t, "app")
        os.makedirs(os.path.join(app, "core"))
        with open(os.path.join(app, "core", "safety.py"), "w") as f:
            f.write("# stand-in governance file\n")
        self.workspace = os.path.join(app, "workspace")
        data = os.path.join(t, "data")
        halt_dir = os.path.join(t, "halt")
        for d in (self.workspace, data, halt_dir):
            os.makedirs(d)
        self.data, self.app = data, app
        self.halt_file = os.path.join(halt_dir, "HALT")
        env = {"JARVIS_HOME": t, "JARVIS_APP": app, "JARVIS_WORKSPACE": self.workspace, "JARVIS_DATA": data,
               "JARVIS_HALT_FILE": self.halt_file, "JARVIS_SAFETY_DB": os.path.join(data, "jarvis_safety.db"),
               "JARVIS_AUTONOMY_DB": os.path.join(data, "jarvis_autonomy.db"),
               "JARVIS_AUDIT_DB": os.path.join(data, "jarvis_audit.db"),
               "JARVIS_AUTORECOVER_SERVICES": "", "JARVIS_PLANNER_PROVIDER": "fake"}
        for k in ENV_KEYS:
            self._saved_env[k] = os.environ.get(k)
        os.environ.update(env)
        if _b6_present():
            # SIM/TEST ONLY: give this world's kill switch a verified binding through the TEST-ONLY
            # emulation (a disposable enrollment under this world's temp dir), the way #83's own
            # tests do. Undone in close(). The production daemon never runs this code.
            from pytest import MonkeyPatch
            self._b6_patch = MonkeyPatch()
            binding.enroll_test_binding(env["JARVIS_SAFETY_DB"], self.halt_file, self._b6_patch)

        from core.autonomy import AutonomyLevel
        from core.idempotency import IdempotencyLedger
        from core.mission_runner import MissionRunner, ledger_path
        from jarvis_platform.__main__ import _PlannerAdapter, build_daemon
        from jarvis_platform.api import ApiContext, load_or_create_token, make_server
        from jarvis_platform.executive import ExecutiveAgent
        from jarvis_platform.tier3.build.tools import TOOLS as BUILD_TOOLS
        from jarvis_platform.tier3.ops import ops_specs
        from jarvis_platform.tools.dispatcher import ToolDispatcher, daemon_principal, discover_tools
        from jarvis_platform.tools.outcome import CheckedDispatcher

        # Wired like production (__main__.production_dispatcher / build_daemon), audit fixes 2026-12-10:
        # the principal + scopes are bound at construction (P1-5), and ok:False results raise through
        # CheckedDispatcher so the kernel records FAILED, not success (CROSSCUT-1). The recorder sits
        # inside the checked wrapper so it still sees each raw tool result.
        self.inner = ToolDispatcher(discover_tools() + ops_specs() + list(BUILD_TOOLS),
                                    principal=daemon_principal())
        self.disp = RecordingDispatcher(self.inner)
        self.checked = CheckedDispatcher(self.disp)
        # Preflight stays STRICT (there is no bypass). On a laptop the OS-enforcement checks are ADVISORY,
        # so the sim injects, in-process only, sim_preflight(): it runs the REAL kernel Runtime.preflight()
        # and waives only the host-OS blockers (HOST_OS_BLOCKER_PREFIXES); every other blocker (halted,
        # audit chain, running as root, workspace nesting/writability) still refuses startup.
        self.daemon = build_daemon(dispatcher=self.disp)
        def _waiver() -> Dict[str, Any]:
            return sim_preflight(self.daemon.rt, self.preflight_waived)
        # AUD-1211-022: the daemon's lifecycle audit row names this replacement instead of
        # claiming "strict preflight passed".
        _waiver.waiver_name = SIM_PREFLIGHT_WAIVER
        self.daemon._preflight = _waiver
        self.rt, self.engine, self.bus = self.daemon.rt, self.daemon.engine, self.daemon.bus
        self.memory, self.reflection = self.daemon.memory, self.daemon.reflection
        self.rt.autonomy.set_level(AutonomyLevel[self.autonomy], by="sim-operator", operator=True)
        self.provider = ScriptedProvider(self.inner.tier)
        # plans are checked against the real tool catalog and tier floor, as in production (P2-1..3)
        self.engine.planner = _PlannerAdapter(self.provider, self.checked)
        approver = None if self.approver_mode == "none" else self.operator
        # one ledger connection per mission: sqlite connections cannot cross the API handler threads
        self.engine.runner_factory = lambda mid: MissionRunner(
            self.rt, mid, self.checked, ledger=IdempotencyLedger(ledger_path(self.rt)), approver=approver)
        # JV-ARCH-503: TEST TOOLING ONLY. The simulated world drives missions through chat, so it
        # uses the trusted chat_missions override. Production wiring (build_api_context) never does.
        self.executive = ExecutiveAgent(engine=self.engine, memory=self.memory,
                                        classifier=make_classifier(self.provider), answerer=scripted_answerer,
                                        chat_missions=True)
        self._configure_tools()
        self.daemon.start()
        self.token = load_or_create_token(data)
        # the chat mission gate is set as build_api_context() sets it in production (P3-1/P6-1):
        # after a halt, chat is refused (503) and no mission is created
        ctx = ApiContext(rt=self.rt, token=self.token, engine=self.engine, executive=self.executive,
                         bus=self.bus, memory=self.memory, state=self.daemon.state, queue=self.daemon.queue,
                         mission_gate=self.daemon.mission_refusal)
        self.api_ctx = ctx
        self.server = make_server(ctx, "127.0.0.1", 0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def _configure_tools(self) -> None:
        from jarvis_platform.tier3.ops import communication, cto, infrastructure, learning
        from jarvis_platform.tools import code, memory_recall, projects, research
        from jarvis_platform.tools.batch2 import (scheduling, self_improve, smarthome, sync, vision, voice,
                                                  whatsapp)
        from jarvis_platform.reflection import ReflectionEngine  # noqa: F401
        # COUNCIL-fix1215-w2 item 1 (owner Decision 71): TEST TOOLING ONLY. The simulated world
        # has no container engine and no registered task workspace, so its code_run / app_test /
        # app_test_bound scenarios use the trusted, default-off host-containment opt-in (results
        # stay labelled "best-effort, NOT a security sandbox"). close() switches it off again.
        # Production wiring never sets it; refuse_in_r1() already keeps the simulator out of R1.
        from jarvis_platform.tools import _common as _tools_common
        _tools_common.configure_host_containment(True)
        self.web = self._svc("web", svc.WebSim)
        self.ha = self._svc("ha", svc.HomeAssistantSim)
        self.wa = self._svc("wa", svc.WhatsAppSim)
        self.email = svc.EmailSink()
        self.webcam = svc.WebcamSim()
        self.vision_client = svc.ScriptedVisionClient()
        self.stt, self.tts = svc.SimSTT(), svc.SimTTS(os.path.join(self.base, "tts"))
        self.infra_calls: List[list] = []

        # scheduling is configured by build_daemon (shared with the daemon tick)
        smarthome.configure(smarthome.HomeAssistant(self.ha.url, token=svc.HomeAssistantSim.TOKEN,
                                                    http=svc.UrllibRequests()))
        self.wa_mode = "http-fallback"
        sender = self.wa.http_fallback_sender()
        if "wa_browser" in self.want_services and svc.whatsapp_browser_available():
            sender = whatsapp.playwright_sender(os.path.join(self.base, "wa-profile"), headless=True,
                                                timeout_ms=20000, base_url=self.wa.url)
            self.wa_mode = "playwright-chromium"
        whatsapp.configure(sender)
        vision.configure(vision.Vision(client=self.vision_client, camera_factory=self.webcam))
        from jarvis_platform.tools.batch2.voice import VoiceLoop
        voice.configure(VoiceLoop(lambda text: f"SIM reply to: {text}", stt=self.stt, tts=self.tts))
        key = b"sim-sync-key-0123456789abcdef"
        self.sync_key = key
        sync.configure(sync.SyncStore("desktop", key, os.path.join(self.base, "sync_desktop.db")))
        self.phone_store = sync.SyncStore("phone", key, os.path.join(self.base, "sync_phone.db"))
        self.phone = self._svc("phone", lambda: svc.SyncPeer(self.phone_store))
        sync_shim = svc.UrllibRequests()
        store = sync._S
        # P4b-7: the sync destination is operator config, never a step argument (loopback http: sim only)
        store.set_peer(self.phone.url + "/sync", allow_loopback_http=True)
        store.push = (lambda url, http=None, since=0, _p=store.push: _p(url, http or sync_shim, since))
        store.pull = (lambda url, http=None, _p=store.pull: _p(url, http or sync_shim))
        self.sync_store = store
        self.self_improver = self_improve.SelfImprover(self.reflection)
        self_improve.configure(self.self_improver)
        research.configure(fetcher=self.web.fetcher())
        code.configure(fixer=lambda src, err: "print(6 * 7)\n")
        memory_recall.configure(store_factory=lambda: self.memory)
        projects.configure(engine_factory=lambda: self.engine)
        self.learning = learning.LearningManager(self.reflection)
        learning.configure(self.learning)
        rel = communication.RelationshipManager(self.memory)
        rel.remember("Priya", "colleague; prefers short notes", phone="+15551230001",
                     email="priya@example.test", tone="friendly")
        communication.configure(communication.CommunicationAgent(rel, email_sender=self.email))

        def fake_run(argv: list) -> Any:
            self.infra_calls.append(list(argv))
            from types import SimpleNamespace
            return SimpleNamespace(returncode=0, stdout="active" if "is-active" in argv else "", stderr="")
        mon = infrastructure.HealthMonitor(systemd=["sim-web"], runner=fake_run)
        infrastructure.configure(infrastructure.InfrastructureAgent(mon, runner=fake_run))
        cto.configure(cto.CtoReport(
            repo_root=self.base, costs={"llm": 12.5, "hosting": 7.0},
            roadmap=["Wire real providers", "Run on Linux"], mission_store=self.engine.store,
            test_summary=lambda: {"passed": 256, "failed": 0, "skipped": 6}))

    def _svc(self, name: str, factory: Callable[[], Any]) -> Any:
        s = factory()
        self.srv[name] = s
        return s

    # -------------------------------------------------------------------- API
    def call(self, method: str, path: str, body: Optional[dict] = None, token: Optional[str] = "",
             timeout: float = 120.0) -> tuple:
        h = {}
        tok = self.token if token == "" else token
        if tok:
            h["X-Jarvis-Token"] = tok
        data = json.dumps(body).encode() if body is not None else None
        if data is not None:
            h["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base_url + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                return e.code, json.loads(raw or b"{}")
            except ValueError:
                return e.code, {"raw": raw.decode("utf-8", "replace")}

    def goal(self, goal: str, steps: List[dict]) -> tuple:
        """Script a plan and submit the goal as a chat message, as the desktop app would.
        Returns (chat_reply, mission_detail_or_None)."""
        self.provider.script(goal, steps)
        code, reply = self.call("POST", "/api/chat", {"message": goal})
        reply["_http"] = code
        mid = reply.get("mission_id")
        mission = self.call("GET", f"/api/missions/{mid}")[1] if mid else None
        return reply, mission

    def halted(self) -> bool:
        return bool(self.call("GET", "/api/state")[1].get("halted"))

    # ------------------------------------------------------------------ close
    def close(self) -> None:
        # The TEST-ONLY B6 emulation and the saved env are restored in `finally`: a raising service
        # close (or a KeyboardInterrupt) must never leave the emulated binding installed in-process.
        first_error: Optional[BaseException] = None
        try:
            try:
                self.server.shutdown()
                self.server.server_close()
            except Exception:
                pass
            for s in self.srv.values():
                try:
                    s.close()
                except Exception as exc:          # close the rest, re-raise the first after cleanup
                    if first_error is None:
                        first_error = exc
            try:
                self.daemon.stop()
            except Exception:
                pass
        finally:
            try:
                if self._b6_patch is not None:
                    patch, self._b6_patch = self._b6_patch, None
                    patch.undo()
            finally:
                try:    # the simulator's host-containment opt-in never outlives its world
                    from jarvis_platform.tools import _common as _tools_common
                    _tools_common.configure_host_containment(False)
                except Exception:
                    pass
                for k, v in self._saved_env.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v
                gc.collect()
                shutil.rmtree(self.base, ignore_errors=True)
        if first_error is not None:
            raise first_error
