"""Daemon-startup configuration of the Tier-3 ops tool modules (learning, communication,
infrastructure, CTO report). Before this, those tools returned "not configured" in production.

Nothing here grants authority: every ops action is still a tool spec that only runs when a
mission step is dispatched by MissionRunner (tier gates, approvals). Wiring only supplies the
backing objects. Unknown/unconfigured things stay unknown or absent:
  * no email backend (comm.send_email stays unavailable until a sender is injected);
  * no provisioner (infra.provision stays refused);
  * infrastructure services come only from JARVIS_OPS_SYSTEMD / JARVIS_OPS_DOCKER
    (comma-separated names, root-controlled environment), default none.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional


def _names(env: Dict[str, str], key: str) -> List[str]:
    return [n.strip() for n in (env.get(key) or "").split(",") if n.strip()]


def configure_ops(*, memory: Any, reflection: Any, mission_store: Any = None,
                  env: Optional[Dict[str, str]] = None, repo_root: Optional[str] = None) -> List[str]:
    """Configure the ops modules; returns the names configured (for status/tests)."""
    e = os.environ if env is None else env
    from jarvis_platform.tier3.ops import communication, cto, infrastructure, learning
    done: List[str] = []
    learning.configure(learning.LearningManager(reflection))
    done.append("learning")
    communication.configure(communication.CommunicationAgent(
        communication.RelationshipManager(memory), communication.ToneAnalyzer()))
    done.append("communication")
    monitor = infrastructure.HealthMonitor(systemd=_names(e, "JARVIS_OPS_SYSTEMD"),
                                           docker=_names(e, "JARVIS_OPS_DOCKER"))
    infrastructure.configure(infrastructure.InfrastructureAgent(monitor))
    done.append("infrastructure")
    cto.configure(cto.CtoReport(repo_root=repo_root or e.get("JARVIS_APP", "."),
                                mission_store=mission_store))
    done.append("cto")
    return done
