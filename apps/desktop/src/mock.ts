// Mock backend for `?mock=1`. No network, no real safety behavior. Shapes follow
// apps/contract/api-contract.json (same as the real server).
import type { ApiEvent, Gate, GateResult, Level } from "./api";
import { GATES } from "./api";

let level: Level = "PROPOSE";
let halted = false;
const approvals = [{ id: "ap-1", action: "deploy", tier: 3, reason: "Tier 3 never runs unattended", mission_id: "m-1" }];
const pass = (): GateResult => ({ result: "pass", reason: "" });
const notReached = (): GateResult => ({ result: "not_reached", reason: "" });
const allPass = () => Object.fromEntries(GATES.map((g) => [g, pass()])) as Record<Gate, GateResult>;
const mission = {
  id: "m-1", goal: "Restart nginx", state: "failed", reason: "step 1 blocked: blocked_by_autonomy: level PROPOSE",
  steps: [
    { index: 0, step_id: "s1", status: "dispatched", reason: "ok", gates: allPass() },
    { index: 1, step_id: "s2", status: "blocked", reason: "blocked_by_autonomy: level PROPOSE",
      gates: { killswitch: pass(), autonomy: { result: "deny", reason: "level PROPOSE" }, scope: notReached(), recovery: notReached(), audit: notReached() } },
  ],
};
const rank: Level[] = ["OBSERVE", "PROPOSE", "APPROVE_TO_ACT", "ACT_AND_REPORT"];

export async function mockRequest(method: string, path: string, body?: any): Promise<unknown> {
  await new Promise((r) => setTimeout(r, 120));
  if (path === "/api/state") return { daemon: "mock", halted, autonomy: level, objection_log: "ON",current_mission: { queue_id: 1, goal: mission.goal, mission_id: "m-1" }, queue: { counts: {}, head: [] }, notices: [{ kind: "mock", key: "mock", message: "Mock mode: no backend", severity: "info" }] };
  if (path === "/api/chat") return { reply: `(mock) You said: ${body.message}`, mission_id: "m-1" };
  if (path === "/api/missions") return { missions: [{ id: mission.id, goal: mission.goal, state: mission.state, reason: mission.reason, updated_at: Date.now() / 1000 }] };
  if (path.startsWith("/api/missions/")) return mission;
  if (path.startsWith("/api/audit")) return { rows: ["INTENT", "AUTHORIZATION", "APPROVAL", "OUTCOME"].map((p, i) => ({ seq: i + 1, correlation_id: "c-1", phase: p, actor: "mock", tool: "restart_service", decision: p === "OUTCOME" ? "deny" : "n/a", reason: "", risk_tier: 3, recorded_at: Date.now() / 1000 })) };
  if (path === "/api/autonomy" && method === "GET") return { level };
  if (path === "/api/autonomy") {
    if (rank.indexOf(body.level) > rank.indexOf(level)) throw Object.assign(new Error("operator approval required"), { status: 403 });
    level = body.level; return { level };
  }
  if (path === "/api/halt") { halted = true; return { halted }; }
  if (path === "/api/approvals" && method === "GET") return { approvals, broker: false };
  if (path.startsWith("/api/approvals/")) throw Object.assign(new Error("broker required"), { status: 409 });
  if (path.startsWith("/api/memory")) return { items: [{ type: "semantic", key: "nginx", value: "nginx is pre-authorized for recovery" }] };
  throw new Error("mock: unknown " + path);
}

export function mockEvents(on: (e: ApiEvent) => void): () => void {
  let i = 0;
  const t = setInterval(() => {
    const g = GATES[i++ % GATES.length];
    on({ type: "gate.result", data: { mission_id: "m-1", step_id: "s2", gate: g, result: "pass", reason: "" } });
  }, 2500);
  return () => clearInterval(t);
}