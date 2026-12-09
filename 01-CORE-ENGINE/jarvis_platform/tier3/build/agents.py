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

HUMAN_APPROVAL_TIER = 3   # the tier the kernel always puts to a human (GATE 4)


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

    def act_or_request_approval(self, action: str, args: Dict[str, Any], description: str, **extra: Any):
        """Run one gated step. If the kernel refuses it only because this tier needs a human at
        the current autonomy level (e.g. a tier-2 write at APPROVE_TO_ACT), ask for that human:
        re-submit the SAME step declared as tier 3, which the kernel puts to its approver with
        the full step content. Over-declaring risk is always honoured by the kernel; nothing is
        approved here. No approver, or a refusal, stays a refusal. A level that forbids all
        execution (OBSERVE/PROPOSE) is never retried. Returns (ok, outcome, result, asked)."""
        ok, o, res = self.act_result(action, args, description, **extra)
        status = getattr(getattr(o, "status", None), "value", "")
        reason = str(getattr(o, "reason", ""))
        if ok or status != "blocked" or "requires approval at autonomy" not in reason:
            return ok, o, res, False
        ok, o, res = self.act_result(action, args, description + " (approval requested)",
                                     **{**extra, "risk_tier": HUMAN_APPROVAL_TIER})
        return ok, o, res, True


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
    tier = 2
    capabilities = ("build.engineering", "code.write")
    subscriptions = (ARCH_READY, REVISE)
    tool_tiers = {"app_scaffold": 1, "app_write_files": 2, "code_write": 1}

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
        ok, o, wres, asked = self.act_or_request_approval(
            "app_write_files", {"name": name, "files": files, **base},
            f"write {len(files)} generated files", side_effect_free=False)
        if not ok:
            what = "write awaiting approval" if asked and self.refused(o) else "write"
            return self.fail(env, "engineering", f"{what} {o.status.value}: {o.reason}", self.refused(o))
        digest = wres.get("content_sha256", "")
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
        # content_sha256: digest of the tree the gated write step just produced. The test and
        # deploy approvals are bound to exactly this content (see tools.test_bound).
        self.publish(CODE_READY, {**_carry(env), "name": name, "paths": [f["path"] for f in files],
                                  "content_sha256": digest if isinstance(digest, str) else "",
                                  "syntax_error": syntax[:1000], "attempt": p.get("attempt", 0)}, cause=env)


class TestingAgent(_Stage):
    __test__ = False  # not a pytest class
    name = "build_testing"
    tier = 3
    capabilities = ("build.testing", "code.test")
    subscriptions = (CODE_READY,)
    tool_tiers = {"app_test_bound": 3}

    def on_event(self, env: Envelope) -> None:
        p = env.payload
        if p.get("syntax_error"):
            return self.publish(TESTED, {**_carry(env), "name": p["name"], "ok": False,
                                         "output": "syntax error: " + p["syntax_error"],
                                         "attempt": p.get("attempt", 0)}, cause=env)
        digest = p.get("content_sha256", "")
        args = {"name": p["name"], "content_sha256": digest}
        if p.get("workspace"):
            args["workspace"] = p["workspace"]
        ok, o, res = self.act_result("app_test_bound", args,
                                     f"run tests for {p['name']} (content sha256 {str(digest)[:16]})",
                                     side_effect_free=False)
        if self.refused(o):
            return self.fail(env, "testing", f"test run {o.status.value}: {o.reason}", True)
        why = " ".join(str(getattr(o, a, "") or "") for a in ("reason", "error"))
        if "changed after approval" in why or "content_sha256" in why:
            # not a test failure to revise: the approved content is not what is on disk
            return self.fail(env, "testing", f"test run refused: {why.strip()}", True)
        out = (res.get("stdout", "") + res.get("stderr", "") or o.reason)[-3000:]
        self.publish(TESTED, {**_carry(env), "name": p["name"], "ok": bool(ok), "output": out,
                              "content_sha256": digest, "attempt": p.get("attempt", 0)}, cause=env)


class DeploymentAgent(_Stage):
    name = "build_deployment"
    tier = 3
    capabilities = ("build.deployment", "deploy.local")
    subscriptions = (DEPLOY_REQ,)
    tool_tiers = {"deploy_local_bound": 3}

    def on_event(self, env: Envelope) -> None:
        p = env.payload
        digest = p.get("content_sha256", "")   # the digest of the tree that was tested
        args = {"source_dir": p["name"], "dest_dir": p["deploy_dest"], "content_sha256": digest}
        if p.get("workspace"):
            args["workspace"] = p["workspace"]
        ok, o, res = self.act_result("deploy_local_bound", args,
                                     f"deploy {p['name']} (tier 3, content sha256 {str(digest)[:16]})",
                                     side_effect_free=False)
        if not ok:
            return self.fail(env, "deployment", f"deploy {o.status.value}: {o.reason}", self.refused(o))
        self.publish(DEPLOYED, {**_carry(env), "name": p["name"], "dest": res.get("dest", "")}, cause=env)


def _carry(env: Envelope) -> Dict[str, Any]:
    return {k: env.payload[k] for k in ("workspace", "deploy_dest", "name") if k in env.payload}
