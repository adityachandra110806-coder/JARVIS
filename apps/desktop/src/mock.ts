// Mock backend for `?mock=1`. No network, no real safety behavior.
import type { ApiEvent, Level, Mission } from "./api";
import { GATES } from "./api";

let level: Level = "PROPOSE";
let halted = false;
let approvals = [{ id: "ap-1", action: "deploy", tier: 3, reason: "Tier 3 never runs unattended", mission_id: "m-1" }];
const missions: Mission[] = [{
  id: "m-1", title: "Restart nginx", status: "running",
  steps: [
    { id: "s1", action: "check_service", service: "nginx", gates: Object.fromEntries(GATES.map((g) => [g, { result: "pass" }])) },
    { id: "s2", action: "restart_service", service: "nginx", gates: { killswitch: { result: "pass" }, autonomy: { result: "deny", reason: "level PROPOSE" } } },
  ],
}];
const rank: Level[] = ["OBSERVE", "PROPOSE", "APPROVE_TO_ACT", "ACT_AND_REPORT"];

export async function mockRequest(method: string, path: string, body?: any): Promise<unknown> {
  await new Promise((r) => setTimeout(r, 120));
  if (path === "/api/state") return { daemon: "mock", halted, autonomy: level, current_mission: "m-1", queue: [], notices: ["Mock mode: no backend"] };
  if (path === "/api/chat") return { reply: `(mock) You said: ${body.message}`, mission_id: "m-1" };
  if (path === "/api/missions") return missions;
  if (path.startsWith("/api/missions/")) return missions[0];
  if (path.startsWith("/api/audit")) return ["INTENT", "AUTHORIZATION", "APPROVAL", "OUTCOME"].map((p, i) => ({ id: i + 1, ts: new Date().toISOString(), phase: p, action: "restart_service", status: p === "OUTCOME" ? "DENIED" : "NOT_ATTEMPTED" }));
  if (path === "/api/autonomy" && method === "GET") return { level };
  if (path === "/api/autonomy") {
    if (rank.indexOf(body.level) > rank.indexOf(level)) throw Object.assign(new Error("operator approval required"), { status: 403 });
    level = body.level; return { level };
  }
  if (path === "/api/halt") { halted = true; return { halted }; }
  if (path === "/api/approvals" && method === "GET") return approvals;
  if (path.startsWith("/api/approvals/")) throw Object.assign(new Error("broker required"), { status: 409 });
  if (path.startsWith("/api/memory")) return [{ id: "k1", kind: "fact", text: "nginx is pre-authorized for recovery" }];
  throw new Error("mock: unknown " + path);
}

export function mockEvents(on: (e: ApiEvent) => void): () => void {
  let i = 0;
  const t = setInterval(() => {
    const g = GATES[i++ % GATES.length];
    on({ type: "gate.result", data: { mission_id: "m-1", step_id: "s2", gate: g, result: "pass" } });
  }, 2500);
  return () => clearInterval(t);
}
