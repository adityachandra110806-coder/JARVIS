"""BuildPipeline: sentence -> spec -> architecture -> code -> tests -> (revise) -> deploy.

Stages hand off only through bus events (one correlation id per build). A conductor agent
decides after each test: pass -> deploy/done, fail -> bounded revision, then failure.
All tool actions run via runner_factory(mission_id).run_step (the MissionRunner gates);
deploy is tier 3 and needs the approver the runner was built with.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from core.identity import EntityType, new_id

from jarvis_platform.agents.sdk import SDKAgent
from jarvis_platform.bus import Bus, Envelope, InMemoryBus, new_correlation_id
from jarvis_platform.registry import Registry

from . import agents as A
from .spec import BuildResult, RoleLLM


class _Conductor(SDKAgent):
    name = "build_conductor"
    tier = 0
    capabilities = ("build.conduct",)
    subscriptions = ("build.*", "agent.error")

    def __init__(self, max_revisions: int, on_progress: Optional[Callable[[str], None]], **kw: Any):
        super().__init__(**kw)
        self.max_revisions = max_revisions
        self.on_progress = on_progress
        self.progress: List[str] = []
        self.terminal: Optional[str] = None
        self.reason = ""
        self.attempts = 0
        self.dest = ""
        self.spec: Dict[str, Any] = {}

    def _say(self, msg: str) -> None:
        self.progress.append(msg)
        if self.on_progress:
            try:
                self.on_progress(msg)
            except Exception:
                pass

    def on_event(self, env: Envelope) -> None:
        t, p = env.type, env.payload
        if t == A.SPEC_READY:
            self.spec = p["spec"]
            self._say(f"requirements understood: {p['spec']['name']}")
        elif t == A.ARCH_READY:
            self._say(f"architecture planned: {len(p['architecture']['files'])} files")
        elif t == A.CODE_READY:
            self._say(f"code written (attempt {p.get('attempt', 0) + 1})")
        elif t == A.TESTED:
            self.attempts = p.get("attempt", 0) + 1
            if p["ok"]:
                self._say("tests passed")
                if p.get("deploy_dest"):
                    self._say("deploy requested (tier 3, needs approval)")
                    self.publish(A.DEPLOY_REQ, {k: p[k] for k in ("name", "deploy_dest", "workspace",
                                                                  "content_sha256")
                                                if k in p}, cause=env)
                else:
                    self.publish(A.DONE, {"name": p["name"], "workspace": p.get("workspace", "")}, cause=env)
            elif p.get("attempt", 0) < self.max_revisions:
                self._say(f"tests failed; revising ({p.get('attempt', 0) + 1}/{self.max_revisions})")
                self.publish(A.REVISE, {**{k: p[k] for k in ("name", "deploy_dest", "workspace") if k in p},
                                        "attempt": p.get("attempt", 0) + 1, "failure": p["output"][-3000:]},
                             cause=env)
            else:
                self.publish(A.FAILED, {"stage": "testing", "gate_refusal": False,
                                        "reason": f"tests still failing after {self.max_revisions} revisions"},
                             cause=env)
        elif t == A.DEPLOYED:
            self.dest = p.get("dest", "")
            self._say(f"deployed to {self.dest}")
            self.publish(A.DONE, {"name": p["name"], "workspace": p.get("workspace", "")}, cause=env)
        elif t == A.DONE:
            self.terminal = "done"
            self.reason = "build complete"
            self._say("done")
        elif t == "agent.error":
            self.terminal, self.reason = "failed", f"agent error in {p.get('agent')}: {p.get('error')}"
            self._say(self.reason)
        elif t == A.FAILED:
            self.terminal = "failed"
            self.reason = f"{p.get('stage')}: {p.get('reason')}"
            self._say(f"failed at {p.get('stage')}: {p.get('reason')}")


class BuildPipeline:
    def __init__(self, *, llm: RoleLLM, runner_factory: Callable[[str], Any],
                 bus_factory: Callable[[], Bus] = InMemoryBus,
                 registry: Optional[Registry] = None, max_revisions: int = 2,
                 max_rounds: int = 200,
                 mission_factory: Optional[Callable[[str], str]] = None,
                 on_progress: Optional[Callable[[str], None]] = None) -> None:
        self.llm, self.runner_factory, self.bus_factory = llm, runner_factory, bus_factory
        self.registry = registry
        self.max_revisions, self.max_rounds = max(0, int(max_revisions)), max_rounds
        self.mission_factory = mission_factory or (lambda goal: new_id(EntityType.MISSION))
        self.on_progress = on_progress

    def run(self, sentence: str, *, workspace: Optional[str] = None,
            deploy_dest: Optional[str] = None) -> BuildResult:
        if not isinstance(sentence, str) or not sentence.strip():
            raise ValueError("a one-sentence description is required")
        mission_id = self.mission_factory(sentence)
        corr = new_correlation_id()
        bus, runner = self.bus_factory(), self.runner_factory(mission_id)
        kw = dict(bus=bus, registry=self.registry, scope=corr)
        conductor = _Conductor(self.max_revisions, self.on_progress, **kw)
        stages: List[SDKAgent] = [
            A.RequirementInterpreter(llm=self.llm, **kw), A.SoftwareArchitect(llm=self.llm, **kw),
            A.EngineeringAgent(llm=self.llm, runner=runner, **kw),
            A.TestingAgent(runner=runner, **kw), A.DeploymentAgent(runner=runner, **kw)]
        everyone = [conductor] + stages
        for a in everyone:
            a.start()
        payload: Dict[str, Any] = {"sentence": sentence}
        if workspace:
            payload["workspace"] = workspace
        if deploy_dest:
            payload["deploy_dest"] = deploy_dest
        conductor.publish(A.REQUESTED, payload, correlation_id=corr)
        for _ in range(self.max_rounds):
            if conductor.terminal or sum(a.pump() for a in everyone) == 0:
                break
        if conductor.terminal is None:
            conductor.terminal, conductor.reason = "failed", "pipeline stalled or round limit reached"
        for a in everyone:
            a.stop()
        import os
        app_dir = ""
        if conductor.spec:
            from jarvis_platform.tools._common import workspace as ws_of
            app_dir = os.path.join(ws_of({"workspace": workspace} if workspace else None),
                                   conductor.spec["name"])
        return BuildResult(ok=conductor.terminal == "done", state=conductor.terminal,
                           reason=conductor.reason, correlation_id=corr, mission_id=mission_id,
                           app_dir=app_dir, spec=conductor.spec, attempts=conductor.attempts,
                           deployed_to=conductor.dest, progress=list(conductor.progress))

