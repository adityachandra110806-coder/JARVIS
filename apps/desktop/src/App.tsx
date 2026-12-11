import { useCallback, useEffect, useRef, useState } from "react";
import {
  api, subscribe, getSetting, setSetting, isMock, GATES, LEVELS, DAEMON_DOWN_HINT, DaemonUnreachable,
  type Approval, type ApiEvent, type AuditRow, type Gate, type GateResult, type Level,
  type MemoryItem, type Mission, type MissionSummary, type State,
} from "./api";

type Tab = "chat" | "mission" | "audit" | "autonomy" | "memory" | "settings";
const TABS: [Tab, string][] = [
  ["chat", "Chat"], ["mission", "Mission"], ["audit", "Audit"],
  ["autonomy", "Autonomy"], ["memory", "Memory"], ["settings", "Settings"],
];
const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));

export default function App() {
  const [tab, setTab] = useState<Tab>("chat");
  const [state, setState] = useState<State | null>(null);
  const [live, setLive] = useState(false);
  const [events, setEvents] = useState<ApiEvent[]>([]);
  const [gateLive, setGateLive] = useState<Record<string, GateResult>>({}); // key mission|step|gate
  const [approvals, setApprovals] = useState<Approval[]>([]);
  const [confirmKill, setConfirmKill] = useState(false);
  const [err, setErr] = useState("");
  const [down, setDown] = useState(false);   // API unreachable (W9): a hint, not a HALTED status

  const refresh = useCallback(async () => {
    try {
      setState(await api.state());
      setDown(false);
      setApprovals(await api.approvals());
      setErr("");
    } catch (e) {
      // Only "no HTTP response" means not running; an HTTP error (401, 503...) means it answered.
      const unreachable = e instanceof DaemonUnreachable;
      setDown(unreachable);
      if (unreachable) { setState(null); setApprovals([]); }   // never keep stale RUNNING / approvals
      setErr(errMsg(e));
    }
  }, []);

  useEffect(() => {
    refresh();
    const t = setInterval(refresh, 5000);
    const stop = subscribe((ev) => {
      setEvents((p) => [ev, ...p].slice(0, 200));
      const d = ev.data ?? {};
      if (ev.type.startsWith("gate.") && d.gate) {
        setGateLive((p) => ({ ...p, [`${d.mission_id}|${d.step_id}|${d.gate}`]: { result: d.result, reason: d.reason } }));
      }
      if (ev.type.startsWith("mission.") || ev.type.startsWith("notice.")) refresh();
    }, setLive);
    return () => { clearInterval(t); stop(); };
  }, [refresh]);

  async function kill() {
    setConfirmKill(false);
    try { await api.halt(); } catch (e) { setErr("Halt failed: " + errMsg(e)); }
    refresh();
  }

  return (
    <div className="app">
      <header>
        <b>JARVIS</b>
        {/* owner Decision 34 (W9): HALTED only when the daemon reports it; unreachable shows the hint */}
        <span className={"pill " + (state?.halted ? "deny" : state ? "pass" : down ? "warn" : "")}
              title={!state && down ? DAEMON_DOWN_HINT : ""}>
          {state?.halted ? "HALTED" : state ? "RUNNING" : down ? "DAEMON NOT RUNNING" : "OFFLINE"}
        </span>
        <span className="pill">autonomy: {state?.autonomy ?? "?"}</span>
        {/* owner decision 6: an objection log that is off must be visible, never silent */}
        <span className={"pill " + (state?.objection_log === "ON" ? "pass" : state ? "deny" : "")}
              title="Objection log ('disagree loudly'): records only, never blocks">
          objection log: {state?.objection_log ?? "?"}
        </span>
        <span className={"pill " + (live ? "pass" : "")}>events: {live ? "live" : "off"}</span>
        {isMock() && <span className="pill warn">MOCK</span>}
        <span className="spacer" />
        <button className="kill" onClick={() => setConfirmKill(true)}>KILL SWITCH</button>
      </header>
      {err && <div className="banner">{err}</div>}
      <nav>
        {TABS.map(([k, l]) => (
          <button key={k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{l}</button>
        ))}
        {approvals.length > 0 && <span className="pill deny">{approvals.length} approval(s)</span>}
      </nav>
      <main>
        {tab === "chat" && <Chat onMission={() => setTab("mission")} />}
        {tab === "mission" && <MissionView state={state} gateLive={gateLive} events={events} />}
        {tab === "audit" && <Audit />}
        {tab === "autonomy" && <Autonomy state={state} onChange={refresh} />}
        {tab === "memory" && <Memory />}
        {tab === "settings" && <Settings state={state} />}
      </main>

      {confirmKill && (
        <Modal title="Trip the kill switch?" onClose={() => setConfirmKill(false)}>
          <p>This halts JARVIS. There is no un-halt button; only an operator on the host can re-arm.</p>
          <button className="kill" onClick={kill}>YES, HALT NOW</button>{" "}
          <button onClick={() => setConfirmKill(false)}>Cancel</button>
        </Modal>
      )}
      {approvals[0] && <ApprovalPopup a={approvals[0]} onDone={refresh} />}
    </div>
  );
}

function Modal(p: { title: string; onClose: () => void; children: React.ReactNode }) {
  return (
    <div className="overlay" onClick={p.onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <h3>{p.title}</h3>{p.children}
      </div>
    </div>
  );
}

function ApprovalPopup({ a, onDone }: { a: Approval; onDone: () => void }) {
  const [msg, setMsg] = useState("");
  async function decide(d: "approve" | "deny") {
    try { await api.decide(a.id ?? a.challenge_id ?? "", d); setMsg(""); onDone(); }
    catch (e) { setMsg(errMsg(e)); }
  }
  return (
    <Modal title={`Tier ${a.tier ?? "?"} approval requested`} onClose={() => {}}>
      <p><b>{a.action ?? a.id ?? a.challenge_id}</b>{a.reason ? ` - ${a.reason}` : ""}{a.mission_id ? ` (mission ${a.mission_id})` : ""}</p>
      <p>Approving or denying from this window is not supported yet (F-102 pending). Until then this step stays denied.</p>
      {msg && <p className="err">Nothing was recorded: {msg}{msg.includes("broker required") ? " (this host has no approval broker)" : ""}</p>}
      <button onClick={() => decide("approve")}>Approve</button>{" "}
      <button onClick={() => decide("deny")}>Deny</button>
    </Modal>
  );
}

type Msg = { who: "you" | "jarvis"; text: string };
function Chat({ onMission }: { onMission: () => void }) {
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [listening, setListening] = useState(false);
  const recRef = useRef<any>(null);
  const SR = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;

  async function send(m = text) {
    if (!m.trim()) return;
    setText(""); setBusy(true);
    setMsgs((p) => [...p, { who: "you", text: m }]);
    try {
      const r = await api.chat(m);
      setMsgs((p) => [...p, { who: "jarvis", text: r.reply + (r.mission_id ? `  [mission ${r.mission_id}]` : "") }]);
      if (r.mission_id) onMission();
    } catch (e) { setMsgs((p) => [...p, { who: "jarvis", text: "Error: " + errMsg(e) }]); }
    setBusy(false);
  }
  function voice() {
    if (!SR) return;
    if (listening) { recRef.current?.stop(); return; }
    const r = new SR(); recRef.current = r;
    r.lang = "en-US"; r.interimResults = false;
    r.onresult = (e: any) => setText(e.results[0][0].transcript);
    r.onend = () => setListening(false);
    r.onerror = () => setListening(false);
    setListening(true); r.start();
  }
  return (
    <section>
      <div className="log">
        {msgs.length === 0 && <p className="dim">Say something to JARVIS.</p>}
        {msgs.map((m, i) => <p key={i} className={m.who}><b>{m.who}:</b> {m.text}</p>)}
      </div>
      <div className="row">
        <input value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => e.key === "Enter" && send()} placeholder="Message" />
        <button onClick={voice} disabled={!SR} title={SR ? "Voice input" : "SpeechRecognition not available in this webview"}>{listening ? "Stop" : "Voice"}</button>
        <button onClick={() => send()} disabled={busy}>Send</button>
      </div>
    </section>
  );
}

function GateBadge({ g, r }: { g: Gate; r?: GateResult }) {
  return <span className={"badge " + (r ? r.result : "wait")} title={r?.reason ?? ""}>{g}: {r ? r.result : "..."}</span>;
}

function MissionView({ state, gateLive, events }: { state: State | null; gateLive: Record<string, GateResult>; events: ApiEvent[] }) {
  const [missions, setMissions] = useState<MissionSummary[]>([]);
  const [sel, setSel] = useState<string>("");
  const [detail, setDetail] = useState<Mission | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => { api.missions().then((m) => { setMissions(m); if (!sel) setSel(state?.current_mission?.mission_id ?? m[0]?.id ?? ""); }).catch((e) => setErr(errMsg(e))); }, [events.length, state?.current_mission?.mission_id]); // eslint-disable-line
  useEffect(() => { if (sel) api.mission(sel).then(setDetail).catch((e) => setErr(errMsg(e))); }, [sel, events.length]);
  return (
    <section>
      {err && <p className="err">{err}</p>}
      <select value={sel} onChange={(e) => setSel(e.target.value)}>
        <option value="">(select mission)</option>
        {missions.map((m) => <option key={m.id} value={m.id}>{m.id} {m.goal} [{m.state}]</option>)}
      </select>
      {detail?.steps.map((s) => (
        <div className="step" key={`${s.index}|${s.step_id}`}>
          <b>{s.step_id}</b> <span className="dim">[{s.status}] {s.reason}</span>
          <div>{GATES.map((g) => <GateBadge key={g} g={g} r={gateLive[`${detail.id}|${s.step_id}|${g}`] ?? s.gates[g]} />)}</div>
          {GATES.map((g) => { const r = gateLive[`${detail.id}|${s.step_id}|${g}`] ?? s.gates[g]; return r?.result === "deny" ? <div key={g} className="err">{g}: {r.reason}</div> : null; })}
        </div>
      ))}
      <h4>Live events</h4>
      <div className="log small">{events.slice(0, 30).map((e, i) => <div key={i}>{e.type} {JSON.stringify(e.data)}</div>)}</div>
    </section>
  );
}

function Audit() {
  const [rows, setRows] = useState<AuditRow[]>([]);
  const [err, setErr] = useState("");
  const load = () => api.audit(200).then(setRows).catch((e) => setErr(errMsg(e)));
  useEffect(() => { load(); }, []);
  return (
    <section>
      <button onClick={load}>Reload</button> {err && <span className="err">{err}</span>}
      <table><thead><tr><th>#</th><th>Time</th><th>Phase</th><th>Tool</th><th>Decision</th><th>Reason</th></tr></thead>
        <tbody>{rows.map((r) => <tr key={r.seq}><td>{r.seq}</td><td>{String(r.recorded_at ?? "")}</td><td>{r.phase}</td><td>{r.tool}</td><td>{r.decision}</td><td>{r.reason}</td></tr>)}</tbody></table>
    </section>
  );
}

function Autonomy({ state, onChange }: { state: State | null; onChange: () => void }) {
  const [msg, setMsg] = useState("");
  const cur = state?.autonomy;
  async function set(l: Level) {
    if (cur && LEVELS.indexOf(l) > LEVELS.indexOf(cur)) {
      setMsg("Raising autonomy needs operator approval.");
    }
    try { await api.setAutonomy(l); setMsg(""); }
    catch (e) { setMsg((e as any)?.status === 403 || /403|operator/i.test(errMsg(e)) ? "Needs operator approval to raise autonomy." : errMsg(e)); }
    onChange();
  }
  return (
    <section>
      <p>Current: <b>{cur ?? "?"}</b>. Lowering is always allowed. Tier 3 actions never run unattended at any level.</p>
      <div className="row">
        {LEVELS.map((l) => (
          <button key={l} className={l === cur ? "on" : ""} onClick={() => set(l)}>
            {l}{cur && LEVELS.indexOf(l) > LEVELS.indexOf(cur) ? " (needs operator approval)" : ""}
          </button>
        ))}
      </div>
      {msg && <p className="err">{msg}</p>}
    </section>
  );
}

function Memory() {
  const [q, setQ] = useState("");
  const [items, setItems] = useState<MemoryItem[]>([]);
  const [err, setErr] = useState("");
  const go = () => api.memory(q).then((r) => { setItems(r); setErr(""); }).catch((e) => setErr(errMsg(e)));
  useEffect(() => { go(); }, []); // eslint-disable-line
  return (
    <section>
      <div className="row"><input value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => e.key === "Enter" && go()} placeholder="Search memory" /><button onClick={go}>Search</button></div>
      {err && <p className="err">{err}</p>}
      {items.map((m) => <p key={m.type + "|" + m.key}><span className="dim">{m.type}/{m.key}</span> {m.value}</p>)}
    </section>
  );
}

const CONNECTORS = ["Documents", "Calendar / Scheduling", "Messaging", "Smart home", "Voice", "Cross-device sync"];
function Settings({ state }: { state: State | null }) {
  const [base, setBase] = useState(getSetting("base", "http://127.0.0.1:8765"));
  const [tokenPath, setTokenPath] = useState(getSetting("tokenPath"));
  const [token, setToken] = useState(getSetting("token"));
  const [saved, setSaved] = useState(false);
  function save() { setSetting("base", base); setSetting("tokenPath", tokenPath); setSetting("token", token); setSaved(true); setTimeout(() => location.reload(), 300); }
  return (
    <section>
      <label>API base URL<input value={base} onChange={(e) => setBase(e.target.value)} /></label>
      <label>Token file path (read by the Tauri command read_token)<input value={tokenPath} onChange={(e) => setTokenPath(e.target.value)} placeholder="C:\\path\\to\\token" /></label>
      <label>Or paste token (browser dev only, stored in localStorage)<input type="password" value={token} onChange={(e) => setToken(e.target.value)} /></label>
      <button onClick={save}>{saved ? "Saved" : "Save"}</button>
      <h4>Connectors</h4>
      <p className="dim">Status display only. Connector availability depends on the host; unavailable ones are real gaps, not simulated.</p>
      <ul>{CONNECTORS.map((c) => <li key={c}>{c}: <span className="dim">unknown (no connector endpoint in API v1)</span></li>)}</ul>
      <h4>Notices</h4>
      <ul>{(state?.notices ?? []).map((n, i) => <li key={i}>[{n.severity ?? n.kind}] {n.message}</li>)}</ul>
    </section>
  );
}
