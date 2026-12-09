# BUILD-NOTES

Status: fast-build stage. Web part built; Tauri part written but NOT compiled (Rust/cargo not installed on the builder host).

## Not verified
- `src-tauri/` has never been compiled. Cargo.toml, tauri.conf.json (v2), main.rs (`read_token`) are unchecked.
- `src-tauri/icons/icon.ico` is missing; run `npx tauri icon <png>` before `tauri build`.
- Tauri v2 capabilities/permissions file not added (custom commands registered via `invoke_handler` need none by default, but check on first build).
- The UI was not tested against the real API server (parallel builder); only mock mode.
- The SSE event payload shape is assumed: `{type, data: {mission_id, step_id, gate, result, reason}}` for `gate.*` events. Align with the server.
- `GET /api/missions` and `/api/approvals` are assumed to return bare arrays.

## Windows installer
- Targets: NSIS and MSI (`bundle.targets`).
- Signing is placeholder only: `bundle.windows.certificateThumbprint` is null, `timestampUrl` empty. Do not sign until the owner/Javed approve.
- Build: `npm install && npx tauri build` on Windows with Rust (MSVC toolchain) and WebView2.

## Security notes
- Token file is read by Rust; the webview only holds it in memory (localStorage only if pasted manually in dev).
- CSP limits network to 127.0.0.1:8765.
- UI never raises autonomy or un-halts on its own; server decides (403 on raise).
