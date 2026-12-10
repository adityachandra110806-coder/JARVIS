"use strict";
const $ = (id) => document.getElementById(id);
let token = localStorage.getItem("jarvis_token") || "";
$("tok").value = token;
$("save").onclick = () => { token = $("tok").value.trim(); localStorage.setItem("jarvis_token", token); refresh(); };
// Owner Decision 34 (W9): no HTTP response at all. The page itself may come from the service-worker
// cache, so the API can be down while the page shows. The service refuses to start while
// /etc/jarvis/HALT exists, but the page cannot see the host: a hint, never a HALTED status.
// Same text in apps/desktop/src/api.ts.
const DAEMON_DOWN_HINT =
  "daemon not running: check HALT on the host (the service refuses to start while /etc/jarvis/HALT exists; the app cannot reach the API, so it cannot tell why)";
async function api(path, opts) {
  const o = opts || {};
  o.headers = Object.assign({ "X-Jarvis-Token": token, "Content-Type": "application/json" }, o.headers || {});
  let r;
  try { r = await fetch(path, o); } catch (e) { const d = new Error(DAEMON_DOWN_HINT); d.daemonDown = true; throw d; }
  const b = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(path + " -> " + r.status + " " + (b.error || ""));
  return b;
}
async function refresh() {
  try {
    const s = await api("/api/state");
    // owner decision 6: the objection log status ("ON" / "OFF (<reason>)") is always shown
    $("state").textContent = "objection log: " + (s.objection_log || "unknown") + "\n" +
      JSON.stringify({ daemon: s.daemon, halted: s.halted, autonomy: s.autonomy,
      objection_log: s.objection_log, current_mission: s.current_mission, queue: s.queue }, null, 1);
    $("notices").textContent = JSON.stringify(s.notices, null, 1);
    $("appr").textContent = JSON.stringify((await api("/api/approvals")).approvals, null, 1);
    $("err").textContent = "";
  } catch (e) {
    if (e && e.daemonDown) { $("state").textContent = "-"; $("notices").textContent = "-"; $("appr").textContent = "-"; }
    $("err").textContent = String(e.message || e);
  }
}
function line(who, text) { const d = document.createElement("div"); d.textContent = who + ": " + text; $("log").appendChild(d); }
$("send").onclick = async () => {
  const m = $("msg").value.trim(); if (!m) return; $("msg").value = ""; line("you", m);
  try { line("jarvis", (await api("/api/chat", { method: "POST", body: JSON.stringify({ message: m }) })).reply); }
  catch (e) { line("error", e.message); }
};
$("halt").onclick = async () => {
  if (!confirm("Trip the kill switch? It can only be cleared by the operator on the host.")) return;
  try { await api("/api/halt", { method: "POST", body: "{}" }); refresh(); } catch (e) { $("err").textContent = e.message; }
};
// fetch-based SSE (EventSource cannot send the auth header)
async function stream() {
  if (!token) return;
  try {
    const r = await fetch("/api/events", { headers: { "X-Jarvis-Token": token } });
    const rd = r.body.getReader(), dec = new TextDecoder();
    for (;;) { const { done } = await rd.read(); if (done) break; refresh(); }
  } catch (e) { /* retry below */ }
  setTimeout(stream, 5000);
}
// ---- Sync panel: pull/push signed changes through GET/POST /api/sync/changes (token + HMAC).
// The sync key is kept in sessionStorage only (gone when the tab closes); the local copy of the
// synced items, the outbox and the last seen seq are in localStorage.
const S = window.JarvisSync;
const load = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) || d; } catch (e) { return d; } };
const keep = (k, v) => localStorage.setItem(k, JSON.stringify(v));
let syncKey = sessionStorage.getItem("jarvis_sync_key") || "";
$("skey").value = syncKey;
$("sdev").value = localStorage.getItem("jarvis_sync_device") || "phone";
function syncShow(msg) {
  const items = load("jarvis_sync_items", {}), out = load("jarvis_sync_outbox", []);
  const live = {};
  Object.keys(items).sort().forEach((k) => { if (!items[k].deleted) live[k] = items[k].value; });
  $("sitems").textContent = JSON.stringify(live, null, 1);
  $("sstat").textContent = (msg ? msg + "\n" : "") + "last seq " + load("jarvis_sync_since", 0) +
    ", outbox " + out.length;
}
function syncReady() {
  syncKey = $("skey").value; sessionStorage.setItem("jarvis_sync_key", syncKey);
  localStorage.setItem("jarvis_sync_device", $("sdev").value.trim() || "phone");
  if (syncKey.length < 16) throw new Error("sync key must be at least 16 characters (the desktop sync_key)");
  return $("sdev").value.trim() || "phone";
}
function syncLocal(c) {
  const items = load("jarvis_sync_items", {});
  if (S.newer(c, items[c.key])) { items[c.key] = c; keep("jarvis_sync_items", items); return true; }
  return false;
}
async function syncPull() {
  syncReady();
  let since = load("jarvis_sync_since", 0), got = 0, bad = 0, used = 0;
  for (let page = 0; page < 50; page++) {
    const b = await api("/api/sync/changes?since=" + since);
    for (const c of b.changes) {
      got++;
      if (!(await S.verifyChange(syncKey, c))) { bad++; continue; }   // never applied unverified
      if (syncLocal(c)) used++;
    }
    if (b.last_seq === since || !b.changes.length) break;
    since = b.last_seq; keep("jarvis_sync_since", since);
  }
  syncShow("pulled " + got + " change(s): " + used + " applied, " + bad + " failed signature check");
}
async function syncPush() {
  syncReady();
  const out = load("jarvis_sync_outbox", []);
  if (!out.length) return syncShow("nothing to push");
  const r = await api("/api/sync/changes", { method: "POST", body: JSON.stringify({ changes: out }) });
  // keep every change the desktop did not take ("rejected"/"denied"/unknown), plus anything
  // queued while the push was in flight (REVIEW-P4-1210 #7)
  const left = S.remainingOutbox(out, r.results, load("jarvis_sync_outbox", []));
  keep("jarvis_sync_outbox", left);
  const res = Array.isArray(r.results) ? r.results.join(", ") : "no per-change results";
  syncShow("pushed " + out.length + ": " + r.applied + " applied (" + res + ")" +
    (left.length ? "; " + left.length + " change(s) still in the outbox" : ""));
}
async function syncPut(deleted) {
  const dev = syncReady(), k = $("sk").value.trim();
  if (!k) throw new Error("key required");
  const c = await S.makeChange(syncKey, dev, k, $("sv").value, deleted);
  syncLocal(c);
  const out = load("jarvis_sync_outbox", []); out.push(c); keep("jarvis_sync_outbox", out);
  await syncPush();
}
const guard = (fn) => async () => { try { await fn(); } catch (e) { syncShow("sync error: " + (e.message || e)); } };
$("spull").onclick = guard(syncPull);
$("spush").onclick = guard(syncPush);
$("sput").onclick = guard(() => syncPut(false));
$("sdel").onclick = guard(() => syncPut(true));
syncShow("");

refresh(); setInterval(refresh, 10000); stream();
if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js");
