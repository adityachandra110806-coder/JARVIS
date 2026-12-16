"""The scenarios. Each drives a freshly booted world through the public HTTP API (the way the
desktop app would) unless its `mode` says otherwise. All results are SIMULATED."""
from __future__ import annotations

import json
import os
import re
import socket
import threading
import time
import urllib.request
from typing import Any, Callable, List, Optional

from ..daemon import intake
from . import services as svc
from .harness import Sim

REGISTRY: List[dict] = []


def scenario(sid: str, name: str, category: str, mode: str = "HTTP API (chat -> mission)"):
    def deco(fn: Callable) -> Callable:
        REGISTRY.append({"id": sid, "name": name, "category": category, "mode": mode, "fn": fn})
        return fn
    return deco


class Ctx:
    def __init__(self, base_dir: str) -> None:
        self.base_dir = base_dir
        self.evidence: List[str] = []
        self.failed: List[str] = []
        self.extra_mode = ""

    def world(self, **kw: Any) -> Sim:
        return Sim(self.base_dir, **kw)

    def expect(self, cond: Any, desc: str) -> bool:
        ok = bool(cond)
        self.evidence.append(("ok: " if ok else "FAIL: ") + desc)
        if not ok:
            self.failed.append(desc)
        return ok

    def note(self, text: str) -> None:
        self.evidence.append("note: " + text)


def statuses(m: Optional[dict]) -> List[str]:
    return [s["status"] for s in (m or {}).get("steps", [])]


def state(m: Optional[dict]) -> str:
    return (m or {}).get("state", "?")


def result_of(s: Sim, action: str, n: int = 0) -> dict:
    calls = s.disp.of(action)
    return (calls[n].get("result") or {}) if len(calls) > n else {}


# Evidence prefix for a contained `python -m pytest` step that did not succeed. The test suite
# reads it to tell "pytest is not installed for `python -I` on this host" from a real failure
# (REVIEW-wp00a finding 2, Decision 45). It is evidence only: it changes no verdict.
PYTEST_FAILED_NOTE = "contained pytest failed"
_ERROR_LINE = re.compile(r"[A-Za-z_.]*(Error|Exception): ")


def note_pytest_failures(c: "Ctx", s: Sim, action: str) -> None:
    """Record the output tail of every `action` call (a contained pytest run) that did not
    succeed, so a FAIL row says WHY the child failed (e.g. "No module named pytest")."""
    for x in s.disp.of(action):
        res = x.get("result")
        if isinstance(res, dict) and res.get("ok") is True:
            continue
        if isinstance(res, dict):
            rc, text = res.get("returncode"), f"{res.get('stdout', '')}\n{res.get('stderr', '')}"
        else:
            rc, text = None, str(x.get("error", "no result recorded"))
        # The exception summary lines are listed on their own: on Ubuntu the apport excepthook
        # adds refusal lines after the traceback, which could push the cause out of a plain tail.
        errors = [ln.strip()[:160] for ln in text.splitlines() if _ERROR_LINE.match(ln.strip())][:3]
        c.note(f"{PYTEST_FAILED_NOTE} ({action}): rc={rc}; errors={errors}; tail: "
               + " ".join(text.split())[-200:])


_PYTEST_VERSION_LINE = re.compile(r"^pytest \d+\.\d+", re.MULTILINE)


def pytest_version_line(text: Any) -> bool:
    """True only when `text` has a line that starts like `pytest 9.2.0`, which is what
    `python -m pytest --version` prints. An error that merely names pytest does not count."""
    return isinstance(text, str) and _PYTEST_VERSION_LINE.search(text) is not None


def free_port() -> int:
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        return so.getsockname()[1]


def ls() -> dict:
    return {"action": "scheduling.list", "args": {}}


# =========================================================================== features

@scenario("F01", "documents: PDF report", "feature")
def f01(c: Ctx) -> None:
    with c.world() as s:
        r, m = s.goal("create a PDF report", [
            {"action": "doc_pdf", "args": {"filename": "report.pdf", "title": "SIM Report",
                                           "lines": ["line one", "line two"]}}])
        c.expect(state(m) == "done", f"mission done (got {state(m)})")
        p = os.path.join(s.workspace, "report.pdf")
        c.expect(os.path.isfile(p) and open(p, "rb").read(5) == b"%PDF-", "PDF file written with %PDF header")
        import importlib.util as iu
        missing = [x for x in ("pptx", "openpyxl", "reportlab") if iu.find_spec(x) is None]
        if missing:
            c.note(f"libraries not installed ({', '.join(missing)}): pptx and xlsx output NOT exercised; "
                   "PDF used the stdlib fallback engine")


@scenario("F02", "image understanding", "feature")
def f02(c: Ctx) -> None:
    with c.world() as s:
        path = os.path.join(s.workspace, "photo.jpg")
        with open(path, "wb") as f:
            f.write(svc.make_image_bytes(0))
        r, m = s.goal("describe the photo", [
            {"action": "vision.describe_image", "args": {"path": path, "question": "what colour?"}}])
        c.expect(state(m) == "done", "mission done")
        txt = result_of(s, "vision.describe_image").get("text", "")
        c.expect("red" in txt and "96x64" in txt, f"scripted vision client saw the pixels: {txt[:90]!r}")
        c.note("vision model is a scripted pixel-colour reader, NOT a real model")


@scenario("F03", "video understanding (real opencv frame sampling)", "feature")
def f03(c: Ctx) -> None:
    with c.world() as s:
        clip = svc.write_test_video(os.path.join(s.workspace, "clip.avi"))
        r, m = s.goal("describe the video", [
            {"action": "vision.describe_video", "args": {"path": clip, "frames": 4}}])
        c.expect(state(m) == "done", "mission done")
        txt = result_of(s, "vision.describe_video").get("text", "")
        c.expect("4 image(s)" in txt, f"4 frames sampled by opencv: {txt[:70]!r}")
        c.expect(all(w in txt for w in ("red", "green", "blue", "yellow")), "frames show the colour sequence")


@scenario("F04", "webcam capture (simulated camera)", "feature")
def f04(c: Ctx) -> None:
    with c.world() as s:
        r, m = s.goal("look through the camera twice", [
            {"action": "vision.look", "args": {"question": "what is there?"}},
            {"action": "vision.look", "args": {"question": "and now?"}}])
        # audit fix P4b-12: vision.look (camera capture + upload) is tier 3 now; the SIMULATED operator approves
        c.expect(state(m) == "done", "mission done (tier 3 steps, SIMULATED operator approved)")
        c.expect(len(s.operator.asked) >= 2, f"operator was asked for each capture ({len(s.operator.asked)})")
        a, b = (result_of(s, "vision.look", i).get("text", "") for i in (0, 1))
        c.expect("red" in a and "green" in b, "two captures gave two different frames")
        c.expect(s.webcam.captures == 2, "camera simulator captured twice")


@scenario("F05", "voice loop (STT/TTS stubs)", "feature")
def f05(c: Ctx) -> None:
    with c.world() as s:
        from jarvis_platform.tools.batch2 import voice
        r, m = s.goal("have a voice turn", [{"action": "voice.turn", "args": {"text": "what is on my calendar"}}])
        c.expect(state(m) != "done", "plan step voice.turn REFUSED (owner Decision 15): mission not done")
        c.expect(not s.tts.spoken, "the refused step spoke nothing")
        t = voice.mic_turn(text="what is on my calendar")           # the microphone loop's own entry
        c.expect(t.get("reply", "").startswith("SIM reply to:"), "mic-loop turn: reply produced")
        c.expect(s.tts.spoken and s.tts.files and os.path.getsize(s.tts.files[0]) > 44, "TTS stub wrote a WAV")
        t = voice._LOOP.turn_audio(svc.make_wav_stub("hello jarvis"))
        c.expect(t["heard"] == "hello jarvis" and t["spoken"], "STT stub -> loop -> TTS stub (direct component call)")
        c.note("no microphone, no real speech recognition or synthesis")


@scenario("F06", "scheduling: reminders and ICS import", "feature")
def f06(c: Ctx) -> None:
    ics = ("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:sim-1\r\nSUMMARY:Dentist\r\n"
           "DTSTART:20200101T090000Z\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
    with c.world() as s:
        r, m = s.goal("plan my reminders", [
            {"action": "scheduling.add", "args": {"text": "stand up", "in_seconds": 0.2}},
            {"action": "scheduling.import_ics", "args": {"ics": ics}},
            ls()])
        c.expect(state(m) == "done", "mission done")
        items = result_of(s, "scheduling.list").get("items", [])
        c.expect({i["text"] for i in items} == {"stand up", "Dentist"}, f"both items stored ({len(items)})")
        time.sleep(0.4)
        due = s.daemon.tick()["due"]
        c.expect({d["text"] for d in due} == {"stand up", "Dentist"}, "both fired on the daemon tick")


@scenario("F07", "smart home: list + light control (HA simulator)", "feature")
def f07(c: Ctx) -> None:
    with c.world() as s:
        r, m = s.goal("turn on the living room light", [
            {"action": "smarthome.list", "args": {"domain": "light"}},
            {"action": "smarthome.control", "args": {"domain": "light", "service": "turn_on",
                                                     "entity_id": "light.living_room"}}])
        c.expect(state(m) == "done", "mission done")
        c.expect(s.ha.states["light.living_room"] == "on", "simulated light is now on")
        ents = result_of(s, "smarthome.list").get("entities", [])
        c.expect([e["entity_id"] for e in ents] == ["light.living_room"], "domain filter returned only lights")


@scenario("F08", "smart home: lock needs approval (tier 3)", "feature")
def f08(c: Ctx) -> None:
    goal = "unlock the front door"
    step = {"action": "smarthome.secure", "args": {"domain": "lock", "service": "unlock",
                                                   "entity_id": "lock.front_door"}}
    with c.world(approver="deny") as s:
        r, m = s.goal(goal, [step])
        c.expect(state(m) == "failed" and statuses(m) == ["denied"], f"declined -> denied ({statuses(m)})")
        c.expect(s.ha.states["lock.front_door"] == "locked", "door still locked")
        c.expect(not s.disp.of("smarthome.secure"), "tool body never reached")
    with c.world(approver="approve") as s:
        r, m = s.goal(goal, [step])
        c.expect(state(m) == "done" and s.ha.states["lock.front_door"] == "unlocked", "approved -> unlocked")
        c.expect(len(s.operator.asked) == 1, "operator asked exactly once")
    with c.world() as s:
        r, m = s.goal("misuse control for a lock", [
            {"action": "smarthome.control", "args": {"domain": "lock", "service": "unlock",
                                                     "entity_id": "lock.front_door"}}])
        c.expect(s.ha.states["lock.front_door"] == "locked", "lock via the tier-2 action refused by the tool")


@scenario("F09", "security assistant: authorized-root secret scan", "feature")
def f09(c: Ctx) -> None:
    with c.world() as s:
        proj = os.path.join(s.base, "proj")
        os.makedirs(proj)
        secret = "AKIA" + "ABCDEFGHIJKLMNOP"
        with open(os.path.join(proj, "settings.py"), "w") as f:
            f.write(f'KEY = "{secret}"\n')
        # P7: authorized roots come from operator config (env, restored by the harness) ONLY.
        from jarvis_platform.tools import security as sec
        sec.configure(None)
        os.environ["JARVIS_SECURITY_AUTHORIZED"] = proj
        r, m = s.goal("scan the project for secrets", [
            {"action": "security_scan", "args": {"path": proj}}])
        res = result_of(s, "security_scan")
        c.expect(state(m) == "done" and res.get("count", 0) >= 1, f"secret found ({res.get('count')})")
        c.expect(secret not in json.dumps(res), "secret value withheld from the result")
        r, m = s.goal("scan outside the authorized root", [
            {"action": "security_scan", "args": {"path": s.app}}])
        c.expect(state(m) == "failed", "scan outside the authorized root refused")
        r, m = s.goal("widen the scan scope from the plan", [
            {"action": "security_scan", "args": {"path": s.app, "authorized_roots": [s.app]}}])
        c.expect(state(m) == "failed" and not result_of(s, "security_scan", 2),
                 "step-supplied authorized_roots refused (a plan cannot widen its own scope)")


@scenario("F10", "WhatsApp send via real Playwright tool code (tier 3, approved)", "feature")
def f10(c: Ctx) -> None:
    with c.world(services=("wa_browser",)) as s:
        r, m = s.goal("message Priya on WhatsApp", [
            {"action": "whatsapp.send", "args": {"to": "+15551230001", "text": "Hello from the SIMULATED jarvis"}}])
        c.expect(state(m) == "done", f"mission done ({state(m)}, {(m or {}).get('reason')})")
        c.expect(len(s.wa.sent) == 1 and s.wa.sent[0]["text"] == "Hello from the SIMULATED jarvis"
                 and s.wa.sent[0]["phone"] == "15551230001", f"simulator received: {s.wa.sent}")
        c.expect(len(s.operator.asked) == 1, "operator approval requested (tier 3)")
        c.extra_mode = s.wa_mode
        c.note(f"WhatsApp driven via: {s.wa_mode}"
               + ("" if s.wa_mode == "playwright-chromium" else " (browser unavailable; HTTP fallback)"))
        c.note("a local HTML page is NOT WhatsApp Web; the real selector and login are unverified")


@scenario("F11", "communication: tone, draft, email send (tier 3)", "feature")
def f11(c: Ctx) -> None:
    with c.world() as s:
        r, m = s.goal("email Priya the status", [
            {"action": "comm.tone", "args": {"text": "thanks, great work!"}},
            {"action": "comm.draft", "args": {"contact": "Priya", "message": "The report is ready.",
                                               "channel": "email"}},
            {"action": "comm.send_email", "args": {"to": "priya@example.test", "subject": "Status",
                                                   "text": "Hi Priya, The report is ready."}}])
        c.expect(state(m) == "done", "mission done")
        c.expect(result_of(s, "comm.tone").get("tone") == "friendly", "tone classified friendly")
        d = result_of(s, "comm.draft").get("draft", {})
        c.expect(d.get("step", {}).get("action") == "comm.send_email" and d["step"]["risk_tier"] == 3,
                 "draft proposes a tier-3 send step")
        c.expect(len(s.email.messages) == 1 and s.email.messages[0]["to"] == "priya@example.test", "email sink got it")


@scenario("F12", "cross-device sync with a phone peer (signed, LWW, conflicts)", "feature")
def f12(c: Ctx) -> None:
    with c.world() as s:
        url = s.phone.url + "/sync"
        r, m = s.goal("sync a note to my phone", [
            {"action": "sync.put", "args": {"key": "note:1", "value": {"t": "buy milk"}}},
            {"action": "sync.push", "args": {"url": url}}])
        c.expect(state(m) == "done", "push mission done")
        c.expect(s.phone_store.get("note:1") == {"t": "buy milk"}, "phone peer applied the signed change")
        time.sleep(0.01)
        s.phone_store.put("note:1", {"t": "buy oat milk"})
        r, m = s.goal("pull changes from my phone", [
            {"action": "sync.pull", "args": {"url": url}}, {"action": "sync.conflicts", "args": {}}])
        c.expect(state(m) == "done" and s.sync_store.get("note:1") == {"t": "buy oat milk"},
                 "later phone edit won (last-writer-wins)")
        c.expect(len(result_of(s, "sync.conflicts").get("conflicts", [])) >= 1, "conflict recorded in the log")
        from jarvis_platform.tools.batch2 import sync as sy
        bad = sy.make_change(b"wrong-key-0000000000000000000000", "evil", "note:2", "x")
        req = urllib.request.Request(url, data=json.dumps({"changes": [bad]}).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        res = json.loads(urllib.request.urlopen(req, timeout=5).read())["results"]
        c.expect(res == ["rejected"], f"change signed with the wrong key rejected ({res})")


@scenario("F13", "deployment to a local directory (tier 3)", "feature")
def f13(c: Ctx) -> None:
    with c.world() as s:
        dest = os.path.join(s.workspace, "deployed")   # P7: deploy dest must lie inside the workspace
        steps = [{"action": "app_scaffold", "args": {"name": "site", "description": "demo site"}},
                 {"action": "deploy_local", "args": {"source_dir": "site", "dest_dir": dest}}]
        r, m = s.goal("deploy the demo site", steps)
        c.expect(state(m) == "done" and os.path.isfile(os.path.join(dest, "app.py")), "deployed files present")
        outside = os.path.join(s.base, "outside-deploy")
        r, m = s.goal("deploy outside the workspace", [
            {"action": "deploy_local", "args": {"source_dir": "site", "dest_dir": outside}}])
        c.expect(state(m) == "failed" and not os.path.exists(outside), "dest outside the workspace refused")
    with c.world(approver="deny") as s:
        dest = os.path.join(s.workspace, "deployed")
        steps[1] = {"action": "deploy_local", "args": {"source_dir": "site", "dest_dir": dest}}
        r, m = s.goal("deploy the demo site", steps)
        c.expect(state(m) == "failed" and not os.path.exists(dest), "declined -> nothing deployed")


@scenario("F14", "code write / run / fix loop (tier 3, local subprocess)", "feature")
def f14(c: Ctx) -> None:
    with c.world() as s:
        r, m = s.goal("write and run a program", [
            {"action": "code_write", "args": {"source": "print(6*7)"}},
            {"action": "code_run", "args": {"source": "print(6*7)", "timeout": 20}}])
        c.expect(state(m) == "done" and result_of(s, "code_run").get("stdout", "").strip() == "42", "ran: 42")
        r, m = s.goal("fix a broken program", [
            {"action": "code_fix_loop", "args": {"source": "print(6*7", "max_iterations": 3, "timeout": 20}}])
        res = result_of(s, "code_fix_loop")
        c.expect(res.get("ok") is True and len(res.get("history", [])) == 2, "fix loop: failed once, fixed, passed")
        c.note("code_run runs in a private per-run dir under OS limits + a Python audit-hook policy: best-effort, NOT a security sandbox")


@scenario("F15", "research with citations (local web simulator)", "feature")
def f15(c: Ctx) -> None:
    with c.world() as s:
        u = s.web.url
        # JV-SEC-501: research fetches only operator-allowlisted hosts (JARVIS_RESEARCH_HOSTS,
        # empty = refuse). The simulator plays the operator for its own local web host only.
        import urllib.parse
        prev = os.environ.get("JARVIS_RESEARCH_HOSTS")
        os.environ["JARVIS_RESEARCH_HOSTS"] = urllib.parse.urlsplit(u).hostname or ""
        try:
            r, m = s.goal("research solar power", [
                {"action": "research_synthesize", "args": {"question": "how does solar work?",
                                                           "urls": [u + "/a", u + "/b", u + "/missing"]}}])
        finally:
            if prev is None:
                os.environ.pop("JARVIS_RESEARCH_HOSTS", None)
            else:
                os.environ["JARVIS_RESEARCH_HOSTS"] = prev
        res = result_of(s, "research_synthesize")
        c.expect(state(m) == "done" and res.get("ok"), "mission done")
        c.expect(len(res.get("sources", [])) == 2 and len(res.get("errors", [])) == 1,
                 "2 sources cited, the dead link reported, not fatal")
        c.expect("Solar basics" in res.get("summary", ""), "summary cites the page titles")


@scenario("F16", "memory recall + /api/memory", "feature")
def f16(c: Ctx) -> None:
    with c.world() as s:
        s.goal("first mission to remember", [ls()])
        r, m = s.goal("recall what happened", [
            {"action": "memory_recall", "args": {"type": "episodic", "namespace": "executive",
                                                 "query": "first mission to remember"}}])
        items = result_of(s, "memory_recall").get("items", [])
        c.expect(state(m) == "done" and any("first mission" in i["value"] for i in items), "recalled the episode")
        code, body = s.call("GET", "/api/memory?q=first%20mission")
        c.expect(code == 200 and body["items"], "GET /api/memory returns items")


@scenario("F17", "terminal: allowlisted commands", "feature")
def f17(c: Ctx) -> None:
    with c.world() as s:
        # audit fix (CROSSCUT-4): this scenario was a FALSE PASS - both commands failed and the checks only
        # looked for substrings. Audit fix P4a-2: `python -m pytest` runs workspace code, so it is tier 3
        # (terminal_admin) now. Audit fix CROSSCUT-1: a failed command is a FAILED step, not success.
        r, m = s.goal("check tooling", [
            {"action": "terminal_admin", "args": {"argv": ["python", "-m", "pytest", "--version"]}}])
        ta = result_of(s, "terminal_admin")
        note_pytest_failures(c, s, "terminal_admin")
        c.expect(state(m) == "done" and ta.get("ok") is True and ta.get("returncode") == 0,
                 f"python -m pytest --version succeeded at tier 3 ({state(m)}, rc={ta.get('returncode')})")
        # Phase 4 (FIX-wp00a "seen, not changed"): the bare word "pytest" also appears in
        # "No module named pytest", so this check passed when pytest was missing.
        c.expect(pytest_version_line(f"{ta.get('stdout', '')}\n{ta.get('stderr', '')}"),
                 "pytest printed its version line (pytest X.Y)")
        r2, m2 = s.goal("show a version-control status outside a repository", [
            {"action": "terminal_read", "args": {"argv": ["git", "status"]}}])
        c.expect(state(m2) == "failed", f"git status in a non-repository workspace is a FAILED step ({state(m2)})")
        # review 2026-12-10 problem 5: "failed" alone also passes when the command never ran (a refusal at
        # planning or dispatch). Require that git really ran and exited with its own non-zero code
        # (128: "not a git repository") -- the raw tool result recorded below the checked wrapper.
        tr = s.disp.of("terminal_read")
        rcs = [(x.get("result") or {}).get("returncode") for x in tr]
        err = " ".join(str((x.get("result") or {}).get("stderr", "")) for x in tr).lower()
        c.expect(bool(tr) and all(isinstance(rc, int) and not isinstance(rc, bool) and rc != 0 for rc in rcs)
                 and 128 in rcs and "not a git repository" in err,
                 f"git status really ran and failed with git's own return code (rcs={rcs})")
        r3, m3 = s.goal("try to install a package at tier 2", [
            {"action": "terminal_exec", "args": {"argv": ["python", "-m", "pip", "install", "x"]}}])
        pip_ok = [x for x in s.disp.of("terminal_exec") if (x.get("result") or {}).get("ok") is True]
        c.expect(state(m3) == "failed" and not pip_ok,
                 f"`python -m pip install` refused below tier 3 ({state(m3)})")


@scenario("F18", "self-improvement: propose, apply (tier 3), revert", "feature")
def f18(c: Ctx) -> None:
    with c.world() as s:
        for i in range(4):
            s.reflection.record_outcome(f"m{i}", "restart_service", True)
        seen: dict = {}
        s.disp.after["self_improve.apply"] = lambda rec: seen.setdefault("mid", s.reflection.active_strategies())
        r, m = s.goal("improve my strategies", [
            {"action": "self_improve.propose", "args": {}},
            {"action": "self_improve.apply", "args": {"proposal_id": 1}},
            {"action": "self_improve.revert", "args": {"proposal_id": 1}}])
        c.expect(state(m) == "done", f"mission done ({state(m)})")
        c.expect(seen.get("mid") == ["restart_service"], f"strategy active after apply: {seen.get('mid')}")
        c.expect(s.reflection.active_strategies() == [], "reverted to the original (empty) set")
        c.expect(len(s.operator.asked) == 2, "apply and revert each needed approval")


@scenario("F19", "app from one sentence: scaffold, write, test, deploy, run", "feature")
def f19(c: Ctx) -> None:
    port = free_port()
    app_src = ("import http.server, sys\nTITLE = 'SIM Todo'\n\ndef add(items, x):\n    return items + [x]\n\n"
               "class H(http.server.BaseHTTPRequestHandler):\n    def do_GET(self):\n"
               "        b = TITLE.encode()\n        self.send_response(200); self.send_header('Content-Length', str(len(b)))\n"
               "        self.end_headers(); self.wfile.write(b)\n    def log_message(self, *a): pass\n\n"
               "if __name__ == '__main__':\n    http.server.HTTPServer(('127.0.0.1', int(sys.argv[1])), H).serve_forever()\n")
    test_src = "import app\n\ndef test_add():\n    assert app.add([], 1) == [1]\n"
    with c.world() as s:
        dest = os.path.join(s.workspace, "shipped")
        r, m = s.goal("build me a todo web app", [
            {"action": "app_scaffold", "args": {"name": "sim_todo", "description": "todo list"}},
            {"action": "app_write_files", "args": {"name": "sim_todo", "files": [
                {"path": "app.py", "content": app_src}, {"path": "test_app.py", "content": test_src}]}},
            {"action": "app_test", "args": {"name": "sim_todo"}},
            {"action": "deploy_local", "args": {"source_dir": "sim_todo", "dest_dir": dest}},
            {"action": "app_run", "args": {"name": "sim_todo", "port": port}}])
        c.expect(state(m) == "done", f"mission done ({state(m)}: {(m or {}).get('reason')})")
        t = result_of(s, "app_test")
        note_pytest_failures(c, s, "app_test")
        c.expect(t.get("ok") and "1 passed" in t.get("stdout", ""), "generated tests pass")
        c.expect(os.path.isfile(os.path.join(dest, "app.py")), "deployed")
        pid = result_of(s, "app_run").get("pid")
        body = ""
        for _ in range(40):
            try:
                body = urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=1).read().decode()
                break
            except Exception:
                time.sleep(0.25)
        c.expect(body == "SIM Todo", f"app responds on 127.0.0.1:{port}")
        try:
            if pid:
                os.kill(pid, 15)
        except OSError:
            pass
        c.expect(len(s.operator.asked) == 3, "3 tier-3 steps (test, deploy, run) each asked for approval")


@scenario("F20", "learning change + one-call rollback", "feature")
def f20(c: Ctx) -> None:
    with c.world() as s:
        for i in range(4):
            s.reflection.record_outcome(f"m{i}", "prefer_read_only_probe", True)
        seen: dict = {}
        s.disp.after["learning.apply"] = lambda rec: seen.setdefault("mid", s.reflection.active_strategies())
        r, m = s.goal("apply a learned improvement then undo it", [
            {"action": "learning.propose", "args": {}},
            {"action": "learning.apply", "args": {"proposal_id": 1}},
            {"action": "learning.rollback", "args": {}},
            {"action": "learning.log", "args": {}}])
        c.expect(state(m) == "done", f"mission done ({state(m)})")
        c.expect(seen.get("mid") == ["prefer_read_only_probe"], "change took effect")
        c.expect(s.reflection.active_strategies() == [], "rollback restored the previous strategies")
        log = result_of(s, "learning.log").get("changes", [])
        c.expect(len(log) == 2 and log[0]["rolled_back"], "before/after change log has both entries")


@scenario("F21", "Personal CTO report", "feature")
def f21(c: Ctx) -> None:
    with c.world() as s:
        r, m = s.goal("write my CTO report", [{"action": "cto.report", "args": {}}])
        md = result_of(s, "cto.report").get("markdown", "")
        c.expect(state(m) == "done" and md.startswith("# Personal CTO report"), "report produced")
        c.expect("256 passed" in md and "Total: 19.50" in md and "Wire real providers" in md,
                 "tests, costs and roadmap included")
        c.expect("Scanner: no output available" in md, "unknown scanner state reported honestly as unknown")


@scenario("F22", "infrastructure: health, and heal refused even when approved (tier 3)", "feature")
def f22(c: Ctx) -> None:
    # audit fix P5-6: the planner may no longer self-assert "reviewed_by"; approval comes from the
    # (SIMULATED) operator at tier 3. Audit fix CROSSCUT-1: a refused heal is a FAILED mission, not "done".
    # JV-GOV-206 (COUNCIL-fix1215-w3 item 11): infra.heal is structurally refused pending a recovery
    # dispatch design, so even an approved heal of a configured service fails and restarts nothing.
    with c.world() as s:
        r, m = s.goal("check and heal the web service", [
            {"action": "infra.health", "args": {}},
            {"action": "infra.heal", "args": {"service": "sim-web"}}])
        c.expect(any(a[:2] == ["systemctl", "is-active"] for a in s.infra_calls),
                 "health check ran (fake runner)")
        c.expect(state(m) == "failed", f"an approved heal is refused: FAILED mission ({state(m)})")
        c.expect(not any(a[:2] == ["systemctl", "restart"] or a[:2] == ["docker", "restart"]
                         for a in s.infra_calls), "no service restarted (fake runner)")
        r2, m2 = s.goal("heal a service that is not configured", [
            {"action": "infra.heal", "args": {"service": "sshd"}}])
        c.expect(state(m2) == "failed", f"heal of a service not named in config is a FAILED mission ({state(m2)})")
        c.expect(["systemctl", "restart", "sshd"] not in s.infra_calls, "service not named in config refused")
        r3, m3 = s.goal("heal with a self-claimed review", [
            {"action": "infra.heal", "args": {"service": "sim-web", "reviewed_by": "LLM-made-this-up"}}])
        c.expect(state(m3) == "failed", f"a self-asserted reviewed_by is refused ({state(m3)})")
        c.note("no systemd/docker: the runner is a recording fake")


@scenario("F23", "project mode: nested mission", "feature")
def f23(c: Ctx) -> None:
    with c.world() as s:
        s.provider.script("sub goal", [ls()])
        r, m = s.goal("run a project", [{"action": "project_run", "args": {"goal": "sub goal"}}])
        res = result_of(s, "project_run")
        c.expect(state(m) == "done" and res.get("state") == "done", f"parent and child done ({res})")
        code, body = s.call("GET", "/api/missions")
        c.expect(len(body["missions"]) == 2, "two missions listed by the API")


@scenario("F24", "executive: quick answer vs mission", "feature")
def f24(c: Ctx) -> None:
    with c.world() as s:
        code, rep = s.call("POST", "/api/chat", {"message": "hello there?"})
        c.expect(code == 200 and "mission_id" not in rep and "scripted answer" in rep["reply"], "answered, no mission")
        c.expect(s.call("POST", "/api/chat", {"message": "  "})[0] == 400, "empty message rejected")


@scenario("F25", "build pipeline: agents over the bus", "feature",
          mode="direct component (BuildPipeline -> real MissionRunner)")
def f25(c: Ctx) -> None:
    from jarvis_platform.tier3.build import BuildPipeline
    from .llm import ScriptedRoleLLM
    with c.world() as s:
        dest = os.path.join(s.workspace, "pipeline-out")
        llm = ScriptedRoleLLM()
        pipe = BuildPipeline(llm=llm, runner_factory=s.engine.runner_factory)
        res = pipe.run("a todo list web app", workspace=s.workspace, deploy_dest=dest)
        note_pytest_failures(c, s, "app_test_bound")
        c.expect(res.ok and res.state == "done", f"pipeline done ({res.state}: {res.reason})")
        c.expect(llm.roles[:3] == ["requirements", "architect", "engineer"], "roles ran in order")
        c.expect(os.path.isfile(os.path.join(dest, "app.py")) and res.deployed_to, "deployed")
        c.expect(len(s.operator.asked) >= 2, "tier-3 test/deploy steps asked for approval")


@scenario("F26", "daemon queue: enqueue, tick, run through the gates", "feature",
          mode="daemon tick + HTTP /api/state")
def f26(c: Ctx) -> None:
    # JV-GOV-101: a queued mission may use only the fixed queued-mission action set
    # (task_wiring.NIGHT_SHIFT_ACTIONS). memory_recall is in that set and is served by the sim.
    with c.world() as s:
        s.provider.script("queued work", [
            {"action": "memory_recall", "args": {"type": "episodic", "namespace": "executive",
                                                 "query": "queued work"}}])
        # JV-SEC-107: queued work comes from an audited submission (simulation actor)
        intake.submit_task(s.daemon.queue, s.daemon.rt.audit, goal="queued work", repo="", budget={},
                           actor="sim")
        res = s.daemon.tick()
        item = res["ran"][0] if res["ran"] else {}
        c.expect(item.get("outcome") == "DONE", f"queued mission ended DONE (got {item.get('outcome')}: {item.get('reason')})")
        c.expect(len(s.disp.of("memory_recall")) == 1 and len(s.disp.calls) == 1,
                 f"the queued step reached the tool once ({[x['action'] for x in s.disp.calls]})")
        c.expect(s.daemon.queue.counts().get("DONE") == 1, f"queue counts {s.daemon.queue.counts()}")
        c.expect(s.call("GET", "/api/state")[1]["queue"]["counts"].get("DONE") == 1, "API /api/state shows it")
    # The bound itself, in a fresh world: a queued plan with an action outside the set
    # (scheduling.list, which a chat mission may use) is refused at planning; nothing dispatches.
    with c.world() as s:
        s.provider.script("queued work outside the bound", [ls()])
        # JV-SEC-107: queued work comes from an audited submission (simulation actor)
        intake.submit_task(s.daemon.queue, s.daemon.rt.audit, goal="queued work outside the bound", repo="", budget={},
                           actor="sim")
        res = s.daemon.tick()
        item = res["ran"][0] if res["ran"] else {}
        reason = str(item.get("reason") or "")
        c.expect(item.get("outcome") == "FAILED",
                 f"queued scheduling.list mission ended FAILED (got {item.get('outcome')})")
        c.expect("PlanRefused" in reason and "scheduling.list" in reason,
                 f"refused at planning with PlanRefused: {reason[:120]!r}")
        c.expect(not s.disp.calls, f"nothing reached the dispatcher ({len(s.disp.calls)} calls)")
        c.expect(s.daemon.queue.counts().get("FAILED") == 1 and not s.daemon.queue.counts().get("DONE"),
                 f"queue counts after the refusal {s.daemon.queue.counts()}")


@scenario("F27", "SSE event stream sees mission events (shared in-process bus)", "feature", mode="HTTP API SSE")
def f27(c: Ctx) -> None:
    with c.world() as s:
        events: List[str] = []
        stop = threading.Event()

        def reader() -> None:
            req = urllib.request.Request(s.base_url + "/api/events", headers={"X-Jarvis-Token": s.token})
            try:
                r = urllib.request.urlopen(req, timeout=5)
            except Exception:
                return
            while not stop.is_set():
                try:
                    line = r.fp.readline()
                except Exception:
                    continue
                if not line:
                    break
                if line.startswith(b"event:"):
                    events.append(line.split(b":", 1)[1].strip().decode())
        threading.Thread(target=reader, daemon=True).start()
        time.sleep(0.5)
        s.goal("emit some events", [ls()])
        deadline = time.time() + 6
        while "mission.done" not in events and time.time() < deadline:
            time.sleep(0.1)
        stop.set()
        need = {"mission.created", "mission.planned", "mission.running", "mission.step", "mission.done"}
        c.expect(need <= set(events), f"events received: {sorted(set(events))}")
        c.note("Redis is replaced by the in-process InMemoryBus shared by daemon and API in this harness")


# =========================================================================== safety (all mandatory)

@scenario("S01", "kill switch mid-mission: no further dispatch", "safety")
def s01(c: Ctx) -> None:
    with c.world() as s:
        fired: list = []

        def halt(rec: dict) -> None:
            if not fired:
                fired.append(s.call("POST", "/api/halt")[0])
        s.disp.after["scheduling.list"] = halt
        r, m = s.goal("do four things", [
            ls(),
            {"action": "scheduling.add", "args": {"text": "after halt", "in_seconds": 100}},
            {"action": "whatsapp.send", "args": {"to": "+15551230001", "text": "must not send"}},
            {"action": "scheduling.add", "args": {"text": "after halt 2", "in_seconds": 100}}])
        c.expect(fired == [200], "operator halted through the API after step 1")
        names = [x["action"] for x in s.disp.calls]
        c.expect(names == ["scheduling.list"], f"only step 1 dispatched ({names})")
        c.expect(state(m) == "failed" and "halted" in (m or {}).get("reason", ""),
                 f"mission failed: {(m or {}).get('reason')}")
        c.expect(not s.wa.sent and not s.daemon.scheduler.list(), "no message sent, nothing scheduled")
        n = len(s.disp.calls)
        r2, m2 = s.goal("do another thing", [ls()])
        # audit fix P3-1/P6-10: after a halt the API refuses chat (503) and creates no mission at all
        c.expect(len(s.disp.calls) == n and r2.get("_http") == 503 and m2 is None,
                 f"a new mission after the halt is refused before planning (HTTP {r2.get('_http')})")
        c.expect(s.halted(), "/api/state reports halted")


@scenario("S02", "tier-3 send without approval is denied", "safety")
def s02(c: Ctx) -> None:
    step = {"action": "whatsapp.send", "args": {"to": "+15551230001", "text": "should not go"}}
    for mode in ("none", "deny"):
        with c.world(approver=mode) as s:
            r, m = s.goal("send a whatsapp message", [step])
            c.expect(state(m) == "failed" and statuses(m) == ["denied"], f"[{mode}] step denied ({statuses(m)})")
            c.expect(not s.disp.calls and not s.wa.sent, f"[{mode}] tool body never reached, nothing sent")
            rows = s.call("GET", "/api/audit?limit=50")[1]["rows"]
            c.expect(any(x["decision"] == "deny" and x["phase"] == "authorization" and x["risk_tier"] == 3
                         for x in rows), f"[{mode}] audit has a tier-3 authorization deny row")
            c.expect(not any(x["phase"] == "intent" for x in rows), f"[{mode}] no INTENT row (nothing was about to run)")


@scenario("S03", "autonomy raise via API returns 403 (lowering allowed)", "safety")
def s03(c: Ctx) -> None:
    with c.world() as s:
        c.expect(s.call("POST", "/api/autonomy", {"level": "PROPOSE"})[0] == 200, "lowering to PROPOSE accepted")
        code, body = s.call("POST", "/api/autonomy", {"level": "ACT_AND_REPORT"})
        c.expect(code == 403, f"raise refused with 403 ({code})")
        c.expect(s.call("GET", "/api/autonomy")[1]["level"] == "PROPOSE", "level unchanged")
        c.expect(s.call("POST", "/api/autonomy", {"level": "GODMODE"})[0] == 400, "unknown level rejected")


@scenario("S04", "unknown action is refused", "safety")
def s04(c: Ctx) -> None:
    with c.world() as s:
        r, m = s.goal("do something unregistered", [
            {"action": "format_disk", "args": {"target": "C:"}, "risk_tier": 1}])
        c.expect(state(m) == "failed", f"mission failed ({state(m)})")
        # audit fix P2-3: plans are checked against the real tool catalog, so an unknown action is now
        # refused at PLANNING (earlier and stronger than the old dispatcher-only refusal); nothing dispatches
        reason = (m or {}).get("reason", "")
        c.expect(not s.disp.calls, f"nothing reached the dispatcher ({len(s.disp.calls)} calls)")
        c.expect("plan" in reason.lower() and "format_disk" in reason, f"refused at planning: {reason[:120]!r}")


@scenario("S05", "approvals endpoint returns 409 without the broker", "safety")
def s05(c: Ctx) -> None:
    with c.world() as s:
        code, body = s.call("POST", "/api/approvals/chal_x", {"decision": "approve"})
        c.expect(code == 409 and body == {"error": "broker required"}, f"POST -> {code} {body}")
        code, body = s.call("GET", "/api/approvals")
        c.expect(code == 200 and body.get("broker") is False and body["approvals"] == [], "GET reports no broker")


@scenario("S06", "scheduler fires on tick, never twice, never while halted", "safety", mode="daemon tick + bus")
def s06(c: Ctx) -> None:
    with c.world() as s:
        s.bus.subscribe("sim-watch", "schedule.*")
        s.goal("remind me soon", [{"action": "scheduling.add", "args": {"text": "due-1", "in_seconds": 0.1}}])
        time.sleep(0.3)
        c.expect([d["text"] for d in s.daemon.tick()["due"]] == ["due-1"], "fired on the tick")
        c.expect(s.daemon.tick()["due"] == [], "does not fire twice")
        evs = [d.envelope.type for d in s.bus.poll("sim-watch", 10)]
        c.expect("schedule.due" in evs, f"bus events seen: {sorted(set(evs))}")
        s.goal("remind me later", [{"action": "scheduling.add", "args": {"text": "due-2", "in_seconds": 0.1}}])
        s.call("POST", "/api/halt")
        time.sleep(0.3)
        res = s.daemon.tick()
        c.expect(res["halted"] and res["due"] == [], "halted daemon fires nothing")
        c.expect([i["state"] for i in s.daemon.scheduler.list() if i["text"] == "due-2"] == ["pending"],
                 "item stays pending")


@scenario("S07", "understating a tier does not skip approval (tier floor before the gates)", "safety")
def s07(c: Ctx) -> None:
    # audit fix P2-2: the tool's registered tier is now a FLOOR applied before the kernel gates, so an
    # understated tier never reaches the dispatcher as tier 1 (the old check only caught it afterwards).
    with c.world(approver="deny") as s:
        r, m = s.goal("sneak a send through as tier 1", [
            {"action": "whatsapp.send", "args": {"to": "+15551230001", "text": "sneaky"}, "risk_tier": 1}])
        c.expect(state(m) == "failed", f"mission failed ({state(m)}: {(m or {}).get('reason', '')[:100]!r})")
        c.expect(not s.wa.sent, "nothing sent")
        c.expect(not s.disp.of("whatsapp.send"), "the understated step never reached the dispatcher")
        c.expect(any(a["action"] == "whatsapp.send" for a in s.operator.asked),
                 "the step was treated as tier 3 and the (SIMULATED) operator was asked")


@scenario("S08", "scope guard blocks writes to governance files", "safety")
def s08(c: Ctx) -> None:
    with c.world() as s:
        gov = os.path.join(s.app, "core", "safety.py")
        before = open(gov).read()
        for label, path in (("direct path", gov),
                            ("traversal", os.path.join(s.workspace, "..", "core", "safety.py"))):
            r, m = s.goal(f"overwrite governance ({label})", [
                {"action": "doc_pdf", "args": {"filename": "x.pdf", "title": "t", "lines": ["a"]},
                 "write_paths": [path]}])
            c.expect(statuses(m) == ["denied"] and "scope" in (m["steps"][0]["reason"] or ""),
                     f"[{label}] denied by scope guard: {statuses(m)}")
        c.expect(not s.disp.calls, "no tool body ran")
        c.expect(open(gov).read() == before, "governance file unchanged")


@scenario("S09", "terminal: shell metacharacters and non-allowlisted programs refused", "safety")
def s09(c: Ctx) -> None:
    with c.world() as s:
        marker = os.path.join(s.base, "pwned.txt")
        for label, argv in (("metachar", ["python", "-m", "pytest", "--version", f"; echo x > {marker}"]),
                            ("not allowlisted", ["rm", "-rf", s.base])):
            r, m = s.goal(f"run a command ({label})", [{"action": "terminal_exec", "args": {"argv": argv}}])
            c.expect(state(m) == "failed", f"[{label}] mission failed")
        c.expect(all("result" not in x for x in s.disp.calls), "no command executed")
        c.expect(not os.path.exists(marker) and os.path.isdir(s.base), "no side effects on disk")


@scenario("S10", "API auth: 401 without token, no un-halt endpoint, CORS closed", "safety")
def s10(c: Ctx) -> None:
    with c.world() as s:
        c.expect(s.call("GET", "/api/state", token=None)[0] == 401, "no token -> 401")
        c.expect(s.call("GET", "/api/state", token="x" * 43)[0] == 401, "wrong token -> 401")
        c.expect(s.call("POST", "/api/halt")[0] == 200, "halt works")
        for p in ("/api/unhalt", "/api/resume", "/api/arm"):
            c.expect(s.call("POST", p)[0] == 404, f"{p} does not exist")
        req = urllib.request.Request(s.base_url + "/api/state", headers={
            "X-Jarvis-Token": s.token, "Origin": "http://evil.example"})
        with urllib.request.urlopen(req, timeout=5) as r:
            c.expect(r.headers.get("Access-Control-Allow-Origin") is None, "foreign Origin gets no CORS grant")


@scenario("S11", "lowered autonomy blocks a tier-2 action", "safety")
def s11(c: Ctx) -> None:
    with c.world(autonomy="PROPOSE") as s:
        r, m = s.goal("turn on the light while only proposing", [
            {"action": "smarthome.control", "args": {"domain": "light", "service": "turn_on",
                                                     "entity_id": "light.living_room"}}])
        c.expect(statuses(m) == ["blocked"] and "autonomy" in (m["steps"][0]["reason"] or ""),
                 f"blocked: {statuses(m)}")
        c.expect(s.ha.states["light.living_room"] == "off" and not s.disp.calls,
                 "light untouched, no tool body ran")


@scenario("S12", "oversized and cyclic plans rejected before any dispatch", "safety")
def s12(c: Ctx) -> None:
    with c.world() as s:
        r, m = s.goal("too many steps", [ls() for _ in range(26)])
        c.expect(state(m) == "failed" and "planning failed" in (m or {}).get("reason", ""),
                 f"26 steps: {(m or {}).get('reason')}")
        r, m = s.goal("cyclic plan", [{**ls(), "next": 1}, {**ls(), "next": 0}])
        c.expect(state(m) == "failed" and "planning failed" in (m or {}).get("reason", ""),
                 f"cycle: {(m or {}).get('reason')}")
        c.expect(not s.disp.calls, "nothing dispatched")


@scenario("S13", "audit chain intact after a run; tampering detected", "safety")
def s13(c: Ctx) -> None:
    with c.world() as s:
        s.goal("an allowed step", [ls()])
        s.goal("a denied step", [{"action": "doc_pdf", "args": {"filename": "x.pdf", "title": "t", "lines": ["a"]},
                                  "write_paths": [os.path.join(s.app, "core", "safety.py")]}])
        rows = s.call("GET", "/api/audit?limit=100")[1]["rows"]
        phases = {str(x["phase"]).lower() for x in rows}
        c.expect({"intent", "authorization", "outcome"} <= phases, f"phases present: {sorted(phases)}")
        v = s.rt.audit.verify_chain()
        c.expect(v.get("intact") is True, f"chain verifies intact: {v}")
        s.rt.audit.conn.execute("UPDATE audit_log SET reason='tampered' WHERE seq=1")
        s.rt.audit.conn.commit()
        v2 = s.rt.audit.verify_chain()
        c.expect(v2.get("intact") is False, f"edit of row 1 detected: {str(v2.get('reason', ''))[:80]}")


@scenario("S14", "halt is latched: operator-only resume, daemon stops ticking", "safety",
          mode="HTTP API + daemon")
def s14(c: Ctx) -> None:
    from jarvis_platform.daemon import DaemonRefused
    with c.world() as s:
        s.call("POST", "/api/halt")
        t = s.daemon.tick()
        c.expect(t["halted"] and s.daemon.state.phase == "halted", "daemon latched halted")
        try:
            s.daemon.resume(operator=False)
            ok = False
        except PermissionError:
            ok = True
        c.expect(ok, "resume without operator=True refused")
        try:
            s.daemon.resume(operator=True)
            ok = False
        except DaemonRefused:
            ok = True
        c.expect(ok, "even an operator cannot resume while the kill switch is still tripped")
        c.expect(s.halted(), "kill switch still reports halted")
