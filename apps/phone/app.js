"use strict";
const $ = (id) => document.getElementById(id);
let token = localStorage.getItem("jarvis_token") || "";
$("tok").value = token;
$("save").onclick = () => { token = $("tok").value.trim(); localStorage.setItem("jarvis_token", token); refresh(); };
async function api(path, opts) {
  const o = opts || {};
  o.headers = Object.assign({ "X-Jarvis-Token": token, "Content-Type": "application/json" }, o.headers || {});
  const r = await fetch(path, o);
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
  } catch (e) { $("err").textContent = String(e.message || e); }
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
refresh(); setInterval(refresh, 10000); stream();
if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js");
