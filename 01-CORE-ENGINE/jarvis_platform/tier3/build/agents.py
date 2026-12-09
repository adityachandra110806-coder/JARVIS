"""The five build agents. Each reacts to a bus event, publishes the next one (same
correlation id, causation chain), and acts ONLY through gated steps (self._act)."""
from __future__ import annotations

from typing import Any, Dict, List

from jarvis_platform.agents.sdk import SDKAgent
from jarvis_platform.bus import Envelope

from .spec import (BuildError, RoleLLM, validate_architecture, validate_files, validate_spec)

# Event types (the stage handoff protocol)
REQUESTED, SPEC_READY, ARCH_READY = "build.requested", "build.spec_ready", "build.arch_ready"
CODE_READY, TESTED, REVISE = "build.code_ready", "build.tested", "build.revise"
DEPLOY_REQ, DEPLOYED, DONE, FAILED = "build.deploy_requested", "build.deployed", "build.done", "build.failed"


class _Stage(SDKAgent):
    def __init__(self, llm: RoleLLM = None, **kw: Any) -> None:
        super().__init__(**kw)
        self.llm = llm

    def fail(self, env: Envelope, stage: str, reason: str, gate: bool = False) -> None:
        self.publish(FAILED, {"stage": stage, "reason": reason[:500], "gate_refusal": gate},
                     cause=env)

    @staticmethod
    def refused(outcome: Any) -> bool:
        return getattr(getattr(outcome, "status", None), "value", "") in ("denied", "blocked", "escalated")


class RequirementInterpreter(_Stage):
    name = "build_requirements"
    tier = 0
    capabilities = ("build.requirements",)
    subscriptions = (REQUESTED,)

    def on_event(self, env: Envelope) -> None:
        try:
            spec = validate_spec(self.llm.plan(env.payload["sentence"], {"role": "requirements"}))
        except Exception as exc:
            return self.fail(env, "requirements", f"{type(exc).__name__}: {exc}")
        self.publish(SPEC_READY, {**_carry(env), "spec": spec}, cause=env)


class SoftwareArchitect(_Stage):
    name = "build_architect"
    tier = 0
    capabilities = ("build.architecture",)
    subscriptions = (SPEC_READY,)

    def on_event(self, env: Envelope) -> None:
        try:
            arch = validate_architecture(self.llm.plan(
                env.payload["spec"]["description"], {"role": "architect", "spec": env.payload["spec"]}))
        except Exception as exc:
            return self.fail(env, "architecture", f"{type(exc).__name__}: {exc}")
        self.publish(ARCH_READY, {**_carry(env), "spec": env.payload["spec"], "architecture": arch},
                     cause=env)


class EngineeringAgent(_Stage):
    name = "build_engineering"
    tier = 1
    capabilities = ("build.engineering", "code.write")
    subscriptions = (ARCH_READY, REVISE)
    tool_tiers = {"app_scaffold": 1, "app_write_files": 1, "code_write": 1}

    def __init__(self, *a: Any, **kw: Any) -> None:
        super().__init__(*a, **kw)
        self._spec: Dict[str, Any] = {}
        self._arch: Dict[str, Any] = {}
        self._files: List[Dict[str, str]] = []

    def on_event(self, env: Envelope) -> None:
        p = env.payload
        first = env.type == ARCH_READY
        if first:
            self._spec, self._arch = p["spec"], p["architecture"]
        ctx = {"role": "engineer", "spec": self._spec, "architecture": self._arch,
               "revision": p.get("attempt", 0), "failure": p.get("failure", ""),
               "previous_files": self._files}
        try:
            files = validate_files(self.llm.plan(self._spec["description"], ctx),
                                   [f["path"] for f in self._arch["files"]])
        except Exception as exc:
            return self.fail(env, "engineering", f"{type(exc).__name__}: {exc}")
        self._files = files
        name, ws = self._spec["name"], p.get("workspace")
        base = {"workspace": ws} if ws else {}
        if first:
            ok, o, _ = self.act_result("app_scaffold", {"name": name, "description": self._spec["description"], **base},
                                       f"scaffold {name}", side_effect_free=False)
            if not ok:
                return self.fail(env, "engineering", f"scaffold {o.status.value}", self.refused(o))
        ok, o, _ = self.act_result("app_write_files", {"name": name, "files": files, **base},
                                   f"write {len(files)} generated files", side_effect_free=False)
        if not ok:
            return self.fail(env, "engineering", f"write {o.status.value}: {o.reason}", self.refused(o))
        syntax = ""
        for f in files:
            if f["path"].endswith(".py"):
                ok, o, _ = self.act_result("code_write", {"source": f["content"]},
                                           f"syntax check {f['path']}", side_effect_free=True)
                if not ok:
                    if self.refused(o):
                        return self.fail(env, "engineering", f"syntax check {o.status.value}", True)
                    syntax = f"{f['path']}: {o.reason}"
                    break
        self.publish(CODE_READY, {**_carry(env), "name": name, "paths": [f["path"] for f in files],
                                  "syntax_error": syntax[:1000], "attempt": p.get("attempt", 0)}, cause=env)


class TestingAgent(_Stage):
    __test__ = False  # not a pytest class
    name = "build_testing"
    tier = 3
    capabilities = ("build.testing", "code.test")
    subscriptions = (CODE_READY,)
    tool_tiers = {"app_test": 3}

    def on_event(self, env: Envelope) -> None:
        p = env.payload
        if p.get("syntax_error"):
            return self.publish(TESTED, {**_carry(env), "name": p["name"], "ok": False,
                                         "output": "syntax error: " + p["syntax_error"],
                                         "attempt": p.get("attempt", 0)}, cause=env)
        args = {"name": p["name"]}
        if p.get("workspace"):
            args["workspace"] = p["workspace"]
        ok, o, res = self.act_result("app_test", args, f"run tests for {p['name']}",
                                     side_effect_free=False)
        if self.refused(o):
            return self.fail(env, "testing", f"test run {o.status.value}: {o.reason}", True)
        out = (res.get("stdout", "") + res.get("stderr", "") or o.reason)[-3000:]
        self.publish(TESTED, {**_carry(env), "name": p["name"], "ok": bool(ok), "output": out,
                              "attempt": p.get("attempt", 0)}, cause=env)


class DeploymentAgent(_Stage):
    name = "build_deployment"
    tier = 3
    capabilities = ("build.deployment", "deploy.local")
    subscriptions = (DEPLOY_REQ,)
    tool_tiers = {"deploy_local": 3}

    def on_event(self, env: Envelope) -> None:
        p = env.payload
        args = {"source_dir": p["name"], "dest_dir": p["deploy_dest"]}
        if p.get("workspace"):
            args["workspace"] = p["workspace"]
        ok, o, res = self.act_result("deploy_local", args, f"deploy {p['name']} (tier 3)",
                                     side_effect_free=False)
        if not ok:
            return self.fail(env, "deployment", f"deploy {o.status.value}: {o.reason}", self.refused(o))
        self.publish(DEPLOYED, {**_carry(env), "name": p["name"], "dest": res.get("dest", "")}, cause=env)


def _carry(env: Envelope) -> Dict[str, Any]:
    return {k: env.payload[k] for k in ("workspace", "deploy_dest", "name") if k in env.payload}
