#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

// NOT COMPILED: no Rust toolchain on the builder host. Review before the first build.

use std::fs;
use std::path::Path;

/// The local API writes its token to `$JARVIS_DATA/api_token` (jarvis_platform/api/server.py).
const TOKEN_FILE_NAME: &str = "api_token";
/// A token is 43 url-safe base64 characters; allow some slack, never a whole document.
const MAX_TOKEN_FILE_BYTES: u64 = 512;
const MIN_TOKEN_CHARS: usize = 32;
const MAX_TOKEN_CHARS: usize = 128;

fn is_token(s: &str) -> bool {
    s.len() >= MIN_TOKEN_CHARS
        && s.len() <= MAX_TOKEN_CHARS
        && s.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_')
}

/// Reads the local API token. The path comes from Settings (the webview) or, when none is given,
/// from the JARVIS_TOKEN_FILE environment variable.
///
/// The webview chooses the path, so this must not be a general file reader: it only opens a
/// regular file that is NAMED `api_token`, is at most 512 bytes, and whose whole content is one
/// token-shaped string. Anything else is refused, and no file content is ever put in an error.
#[tauri::command]
fn read_token(path: Option<String>) -> Result<String, String> {
    let p = match path.filter(|s| !s.trim().is_empty()) {
        Some(p) => p,
        None => std::env::var("JARVIS_TOKEN_FILE")
            .map_err(|_| "no token path set (Settings) and JARVIS_TOKEN_FILE unset".to_string())?,
    };
    // Resolve symlinks and `..` first, then judge the real file.
    let real = fs::canonicalize(Path::new(p.trim()))
        .map_err(|e| format!("cannot open token file: {}", e.kind()))?;
    if real.file_name().and_then(|n| n.to_str()) != Some(TOKEN_FILE_NAME) {
        return Err(format!("refused: the token file must be named {}", TOKEN_FILE_NAME));
    }
    let meta = fs::metadata(&real).map_err(|e| format!("cannot open token file: {}", e.kind()))?;
    if !meta.is_file() || meta.len() > MAX_TOKEN_FILE_BYTES {
        return Err("refused: not a token file (not a regular file, or too large)".to_string());
    }
    let text = fs::read_to_string(&real).map_err(|e| format!("cannot read token file: {}", e.kind()))?;
    let token = text.trim();
    if !is_token(token) {
        return Err("refused: the file does not contain an API token".to_string());
    }
    Ok(token.to_string())
}

fn main() {
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![read_token])
        .run(tauri::generate_context!())
        .expect("error while running JARVIS desktop");
}
