#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::fs;

/// Reads the local API token from a file the user chose in Settings.
/// Falls back to the JARVIS_TOKEN_FILE environment variable when no path is given.
#[tauri::command]
fn read_token(path: Option<String>) -> Result<String, String> {
    let p = match path.filter(|s| !s.trim().is_empty()) {
        Some(p) => p,
        None => std::env::var("JARVIS_TOKEN_FILE")
            .map_err(|_| "no token path set (Settings) and JARVIS_TOKEN_FILE unset".to_string())?,
    };
    fs::read_to_string(&p)
        .map(|s| s.trim().to_string())
        .map_err(|e| format!("cannot read token file {}: {}", p, e))
}

fn main() {
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![read_token])
        .run(tauri::generate_context!())
        .expect("error while running JARVIS desktop");
}
