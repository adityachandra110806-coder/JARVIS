// Typed client for the local JARVIS API. `?mock=1` runs without a backend.
// Shapes follow apps/contract/api-contract.json (single source of truth, also used by the server
// tests). Change that file first, then this one; tests/platform/api/test_api_contract_p7.py checks both.
export type Gate = "killswitch" | "autonomy" | "scope" | "recovery" | "audit";
export const GATES: Gate[] = ["killswitch", "autonomy", "scope", "recovery", "audit"];
export type GateResult = { result: "pass" | "deny" | "not_reached" | "not_evaluated"; reason?: string };
export type Step = { index: number; step_id: string; status: string; reason: string; gates: Partial<Record<Gate, GateResult>> };
export type MissionSummary = { id: string; goal: string; state: string; reason: string; updated_at: number };
export type Mission = { id: string; goal: string; state: string; reason: string; steps: Step[] };
export type Level = "OBSERVE" | "PROPOSE" | "APPROVE_TO_ACT" | "ACT_AND_REPORT";
export const LEVELS: Level[] = ["OBSERVE", "PROPOSE", "APPROVE_TO_ACT", "ACT_AND_REPORT"];
export type Notice = { kind: string; key: string; message: string; severity?: string; proposal?: string; at?: number };
export type State = {
  daemon: string; halted: boolean; autonomy: Level;
  objection_log: string; // owner decision 6: "ON" | "OFF (<reason>)"; shown in the header
  current_mission: { queue_id: number | string; goal: string; mission_id?: string } | null;
  queue: { counts: Record<string, number>; head: unknown[] }; notices: Notice[];
};
export type AuditRow = {
  seq: number; correlation_id: string | null; phase: string; actor: string | null; tool: string | null;
  decision: string | null; reason: string | null; risk_tier: number | null; recorded_at: number | string | null;
};
// Broker-defined pending item (shape owned by the approval broker; only these are read here).
export type Approval = { id?: string; challenge_id?: string; action?: string; tier?: number; reason?: string; mission_id?: string };
export type MemoryItem = { type: string; key: string; value: string };
// SSE frame data: {id, type, source, ts, correlation_id, data:{...}}; `data` is the event payload.
export type ApiEvent = { type: string; data: any };
export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}
// Owner Decision 34 (W9). Shown when the API cannot be reached at all (no HTTP response). In the
// WSL2 setup the unit's ExecStartPre refuses to start the daemon while /etc/jarvis/HALT exists, so a
// halted host looks exactly like this. The app cannot see the host, so this is a hint, never a
// HALTED status: HALTED is shown only when the daemon itself reports halted=true.
// Same text in apps/phone/app.js.
export const DAEMON_DOWN_HINT =
  "daemon not running: check HALT on the host (the service refuses to start while /etc/jarvis/HALT exists; the app cannot reach the API, so it cannot tell why)";
export class DaemonUnreachable extends ApiError {
  constructor() { super(0, DAEMON_DOWN_HINT); }
}

export const isMock = () => new URLSearchParams(location.search).get("mock") === "1";
export const getSetting = (k: string, d = "") => localStorage.getItem("jarvis." + k) ?? d;
export const setSetting = (k: string, v: string) => localStorage.setItem("jarvis." + k, v);
export const baseUrl = () => getSetting("base", "http://127.0.0.1:8765");

export async function getToken(): Promise<string> {
  const inline = getSetting("token");
  if (inline) return inline;
  const path = getSetting("tokenPath");
  const tauri = (window as any).__TAURI_INTERNALS__;
  if (tauri) {
    const { invoke } = await import("@tauri-apps/api/core");
    return (await invoke<string>("read_token", { path: path || null })).trim();
  }
  return "";
}

async function req<T>(method: string, path: string, body?: unknown): Promise<T> {
  if (isMock()) return (await import("./mock")).mockRequest(method, path, body) as T;
  const token = await getToken();
  let r: Response;
  try {
    r = await fetch(baseUrl() + path, {
      method,
      headers: { "X-Jarvis-Token": token, "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new DaemonUnreachable();   // network error: nothing answered (an HTTP error is not this)
  }
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = j.detail ?? j.error ?? JSON.stringify(j); } catch { /* ignore */ }
    throw new ApiError(r.status, msg);
  }
  return (await r.json()) as T;
}

export const api = {
  state: () => req<State>("GET", "/api/state"),
  chat: (message: string) => req<{ reply: string; mission_id?: string }>("POST", "/api/chat", { message }),
  missions: async () => (await req<{ missions: MissionSummary[] }>("GET", "/api/missions")).missions,
  mission: (id: string) => req<Mission>("GET", `/api/missions/${encodeURIComponent(id)}`),
  audit: async (limit = 100) => (await req<{ rows: AuditRow[] }>("GET", `/api/audit?limit=${limit}`)).rows,
  autonomy: () => req<{ level: Level }>("GET", "/api/autonomy"),
  setAutonomy: (level: Level) => req<{ level: Level }>("POST", "/api/autonomy", { level }),
  halt: () => req<{ halted: boolean }>("POST", "/api/halt"),
  approvals: async () => (await req<{ approvals: Approval[]; broker: boolean }>("GET", "/api/approvals")).approvals,
  decide: (id: string, decision: "approve" | "deny") => req<unknown>("POST", `/api/approvals/${encodeURIComponent(id)}`, { decision }),
  memory: async (q = "") => (await req<{ items: MemoryItem[] }>("GET", `/api/memory?q=${encodeURIComponent(q)}`)).items,
};

// SSE. EventSource cannot set headers, so we stream with fetch.
export function subscribe(onEvent: (e: ApiEvent) => void, onStatus: (ok: boolean) => void): () => void {
  if (isMock()) {
    let stop: () => void = () => {};
    import("./mock").then((m) => { onStatus(true); stop = m.mockEvents(onEvent); });
    return () => stop();
  }
  const ctl = new AbortController();
  (async () => {
    while (!ctl.signal.aborted) {
      try {
        const token = await getToken();
        const r = await fetch(baseUrl() + "/api/events", { headers: { "X-Jarvis-Token": token, Accept: "text/event-stream" }, signal: ctl.signal });
        if (!r.ok || !r.body) throw new Error("sse " + r.status);
        onStatus(true);
        const reader = r.body.getReader();
        const dec = new TextDecoder();
        let buf = "";
        for (;;) {
          const { done, value } = await reader.read();
          if (done) break;
          buf += dec.decode(value, { stream: true });
          let i: number;
          while ((i = buf.indexOf("\n\n")) >= 0) {
            const chunk = buf.slice(0, i); buf = buf.slice(i + 2);
            let type = "message"; let data = "";
            for (const line of chunk.split("\n")) {
              if (line.startsWith("event:")) type = line.slice(6).trim();
              else if (line.startsWith("data:")) data += line.slice(5).trim();
            }
            if (!data) continue;
            let parsed: any = data; try { parsed = JSON.parse(data); } catch { /* keep text */ }
            onEvent({ type: parsed?.type ?? type, data: parsed?.data ?? {} });
          }
        }
      } catch { /* retry */ }
      onStatus(false);
      await new Promise((res) => setTimeout(res, 3000));
    }
  })();
  return () => ctl.abort();
}
