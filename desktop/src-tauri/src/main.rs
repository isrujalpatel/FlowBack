#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::fs;
use std::path::PathBuf;
use tauri::{
    menu::{Menu, MenuItem},
    tray::TrayIconBuilder,
    Manager,
};
use tauri_plugin_shell::ShellExt;

#[tauri::command]
fn get_local_token() -> Option<String> {
    if let Ok(env_tok) = std::env::var("FLOWBACK_LOCAL_TOKEN") {
        let trimmed = env_tok.trim().to_string();
        if !trimmed.is_empty() {
            return Some(trimmed);
        }
    }
    let base_dir = std::env::var("LOCALAPPDATA")
        .or_else(|_| std::env::var("HOME"))
        .ok()?;
    let token_path: PathBuf = PathBuf::from(base_dir)
        .join(".flowback")
        .join("local_token.txt");
    fs::read_to_string(token_path)
        .ok()
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .invoke_handler(tauri::generate_handler![get_local_token])
        .setup(|app| {
            // Start local Python FlowBack sidecar (127.0.0.1 only)
            if let Ok(cmd) = app.shell().sidecar("flowback-service") {
                let _ = cmd.spawn();
            }

            let open_item = MenuItem::with_id(app, "open", "Open Dashboard", true, None::<&str>)?;
            let pause_item = MenuItem::with_id(app, "pause", "Pause / Resume Monitoring", true, None::<&str>)?;
            let settings_item = MenuItem::with_id(app, "settings", "Settings & Privacy", true, None::<&str>)?;
            let quit_item = MenuItem::with_id(app, "quit", "Exit FlowBack", true, None::<&str>)?;

            let menu = Menu::with_items(app, &[&open_item, &pause_item, &settings_item, &quit_item])?;

            let mut tray = TrayIconBuilder::new()
                .menu(&menu)
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "open" | "settings" => {
                        if let Some(win) = app.get_webview_window("main") {
                            let _ = win.show();
                            let _ = win.set_focus();
                        }
                    }
                    "pause" => {
                        if let Some(win) = app.get_webview_window("main") {
                            let _ = win.show();
                        }
                    }
                    "quit" => {
                        app.exit(0);
                    }
                    _ => {}
                });

            if let Some(icon) = app.default_window_icon() {
                tray = tray.icon(icon.clone());
            }

            tray.build(app)?;

            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running FlowBack Tauri shell");
}
