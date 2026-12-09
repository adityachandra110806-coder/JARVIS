# JARVIS Desktop

Tauri v2 + Vite + React + TypeScript client for the local JARVIS API (`http://127.0.0.1:8765`).

Screens: Chat (with voice via browser SpeechRecognition), Live Mission (5 gate badges updated from SSE), Audit, Autonomy dial, Memory, Settings/Connectors. A red KILL SWITCH button is always visible (confirm dialog, `POST /api/halt`; there is no un-halt). Tier-3 approvals appear as pop-ups.

## Run

```
npm install
npm run dev          # browser at http://localhost:1420
```

Add `?mock=1` to the URL to run against a built-in mock (no backend, no real safety behavior).

Every API request sends `X-Jarvis-Token`. Set a token file path in Settings (read by the Tauri `read_token` command) or, in a browser during development only, paste the token (kept in localStorage).

Approve/Deny are not functional yet (F-102 pending). The server never accepts a decision: it answers 409 "broker required" on hosts without the approval broker and 501 "approval decisions not supported yet" on hosts with one. The pop-up shows that message; Tier-3 steps stay denied.

The token file path must point at a file named `api_token` (the file the API writes in its data folder); the `read_token` command refuses anything else.

## Desktop build

Requires Rust. See BUILD-NOTES.md.
