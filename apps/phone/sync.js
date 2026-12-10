"use strict";
// Phone side of cross-device sync: the same signed-change scheme as
// 01-CORE-ENGINE/jarvis_platform/tools/batch2/sync.py (HMAC-SHA256 over the canonical JSON of
// {key, value, ts, device, deleted}, as Python's json.dumps(sort_keys=True, separators=(",", ":"))
// writes it: sorted keys, no spaces, non-ASCII escaped as \uXXXX). No DOM here, so the same file
// is loaded by index.html and by the Python test suite (through node) to check signatures match.
(function (root) {
  const subtle = () => {
    const c = root.crypto || (typeof require === "function" ? require("crypto").webcrypto : null);
    if (!c || !c.subtle) throw new Error("sync needs Web Crypto (https or localhost only)");
    return c.subtle;
  };
  const esc = (s) => JSON.stringify(s).replace(/[\u0080-￿]/g,
    (ch) => "\\u" + ch.charCodeAt(0).toString(16).padStart(4, "0"));
  // Python writes a float that has no fraction as "5.0"; ts is always a float on the desktop.
  function pyFloat(x) {
    if (typeof x !== "number" || !isFinite(x)) throw new Error("ts must be a finite number");
    return Number.isInteger(x) && Math.abs(x) < 1e16 ? x.toFixed(1) : String(x);
  }
  function canon(v) {
    if (v === null || typeof v === "boolean") return JSON.stringify(v);
    if (typeof v === "number") { if (!isFinite(v)) throw new Error("non-finite number"); return String(v); }
    if (typeof v === "string") return esc(v);
    if (Array.isArray(v)) return "[" + v.map(canon).join(",") + "]";
    if (typeof v === "object") {
      return "{" + Object.keys(v).sort().map((k) => esc(k) + ":" + canon(v[k])).join(",") + "}";
    }
    throw new Error("unsupported value");
  }
  // The signed body. Keys in sorted order: deleted, device, key, ts, value.
  function signedText(c) {
    return "{" + '"deleted":' + (c.deleted ? "true" : "false") + ',"device":' + esc(c.device) +
      ',"key":' + esc(c.key) + ',"ts":' + pyFloat(c.ts) + ',"value":' + canon(c.value) + "}";
  }
  async function hmacHex(keyText, msg) {
    const enc = new TextEncoder();
    const k = await subtle().importKey("raw", enc.encode(keyText), { name: "HMAC", hash: "SHA-256" },
      false, ["sign"]);
    const sig = await subtle().sign("HMAC", k, enc.encode(msg));
    return Array.from(new Uint8Array(sig)).map((b) => b.toString(16).padStart(2, "0")).join("");
  }
  async function makeChange(keyText, device, key, value, deleted, ts) {
    let t = typeof ts === "number" ? ts : Date.now() / 1000;
    // the desktop stores ts as a float: a whole-number ts would not re-verify there, so never send one
    if (Number.isInteger(t)) t += 0.001;
    const c = { key: String(key), value: deleted ? null : value, ts: t, device: String(device),
      deleted: !!deleted };
    c.sig = await hmacHex(keyText, signedText(c));
    return c;
  }
  async function verifyChange(keyText, c) {
    try {
      if (!c || typeof c.key !== "string" || typeof c.device !== "string" ||
          typeof c.deleted !== "boolean" || typeof c.sig !== "string") return false;
      return (await hmacHex(keyText, signedText(c))) === c.sig;
    } catch (e) { return false; }
  }
  // last-writer-wins on (ts, device), the same rule as SyncStore.apply
  function newer(a, b) { return !b || a.ts > b.ts || (a.ts === b.ts && a.device > b.device); }
  // REVIEW-P4-1210 #7: what stays in the outbox after a 200 push. `sent` is the batch that was
  // posted, `results` the desktop's per-change answers, `current` the outbox as it is now (it may
  // have grown while the push was in flight). Only changes the desktop answered "applied" or
  // "stale" (an older write it already superseded) leave the outbox; "rejected", "denied", any
  // unknown answer, or a results list of the wrong shape keep the change for another try or for
  // the user to see. Changes queued during the push are kept as well.
  function remainingOutbox(sent, results, current) {
    const done = new Set();
    if (Array.isArray(results) && results.length === sent.length) {
      sent.forEach((c, i) => { if (results[i] === "applied" || results[i] === "stale") done.add(c.sig); });
    }
    const sentSigs = new Set(sent.map((c) => c.sig));
    const kept = sent.filter((c) => !done.has(c.sig));
    const later = (current || []).filter((c) => !sentSigs.has(c.sig));
    return kept.concat(later);
  }
  const api = { canon, signedText, hmacHex, makeChange, verifyChange, newer, remainingOutbox };
  if (typeof module === "object" && module.exports) module.exports = api;
  root.JarvisSync = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
