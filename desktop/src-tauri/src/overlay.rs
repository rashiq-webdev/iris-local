//! The Iris overlay window (guide mode and the companion dot; docs/product/GUIDE_MODE.md).
//!
//! A transparent, borderless, always-on-top window that covers every monitor and lets all mouse input through. It
//! only draws what the local Iris server publishes at /api/v1/guide/events. It exists only while the setting
//! `overlay_companion` in the Iris settings file is true (default false); a short check every few seconds creates or
//! closes it, so switching the setting needs no restart.

use std::time::Duration;

use tauri::{AppHandle, Manager, WebviewUrl, WebviewWindowBuilder};

pub const LABEL: &str = "overlay";

/// True when the settings text says `"overlay_companion": true`. Anything else (missing, false, unreadable) is off.
pub fn wanted_in(settings_json: &str) -> bool {
    serde_json::from_str::<serde_json::Value>(settings_json)
        .ok()
        .and_then(|value| value.get("overlay_companion").and_then(|flag| flag.as_bool()))
        .unwrap_or(false)
}

fn wanted() -> bool {
    crate::data_folder()
        .ok()
        .and_then(|folder| std::fs::read_to_string(folder.join("settings.json")).ok())
        .map(|text| wanted_in(&text))
        .unwrap_or(false)
}

/// (x, y, width, height) in physical pixels of all monitors together.
pub fn virtual_screen(monitors: &[(i32, i32, u32, u32)]) -> Option<(i32, i32, u32, u32)> {
    let left = monitors.iter().map(|m| m.0).min()?;
    let top = monitors.iter().map(|m| m.1).min()?;
    let right = monitors.iter().map(|m| m.0 + m.2 as i32).max()?;
    let bottom = monitors.iter().map(|m| m.1 + m.3 as i32).max()?;
    Some((left, top, (right - left) as u32, (bottom - top) as u32))
}

#[derive(serde::Serialize)]
pub struct OverlayInfo {
    x: i32,
    y: i32,
    scale: f64,
}

/// Where the overlay's top-left corner sits on the virtual screen, so the page can turn screen pixels into its own.
#[tauri::command]
pub fn overlay_info(app: AppHandle) -> Result<OverlayInfo, String> {
    let window = app.get_webview_window(LABEL).ok_or_else(|| "The overlay is not open.".to_string())?;
    let position = window.outer_position().map_err(|error| error.to_string())?;
    let scale = window.scale_factor().map_err(|error| error.to_string())?;
    Ok(OverlayInfo { x: position.x, y: position.y, scale })
}

fn open(app: &AppHandle) -> Result<(), String> {
    let monitors: Vec<(i32, i32, u32, u32)> = app
        .available_monitors()
        .map_err(|error| error.to_string())?
        .iter()
        .map(|m| (m.position().x, m.position().y, m.size().width, m.size().height))
        .collect();
    let (x, y, width, height) = virtual_screen(&monitors).ok_or_else(|| "No monitor found.".to_string())?;
    let window = WebviewWindowBuilder::new(app, LABEL, WebviewUrl::App("index.html#overlay".into()))
        .title("Iris overlay")
        .transparent(true)
        .decorations(false)
        .shadow(false)
        .always_on_top(true)
        .skip_taskbar(true)
        .resizable(false)
        .focused(false)
        .visible(false)
        .build()
        .map_err(|error| error.to_string())?;
    window.set_position(tauri::PhysicalPosition::new(x, y)).map_err(|error| error.to_string())?;
    window.set_size(tauri::PhysicalSize::new(width, height)).map_err(|error| error.to_string())?;
    // Every mouse click and key goes to the app underneath: the overlay is only ever looked at.
    window.set_ignore_cursor_events(true).map_err(|error| error.to_string())?;
    window.show().map_err(|error| error.to_string())
}

/// Start the watcher: creates the overlay while the setting is on, closes it when it is turned off.
pub fn watch(app: AppHandle) {
    std::thread::spawn(move || loop {
        let want = wanted();
        let have = app.get_webview_window(LABEL).is_some();
        if want != have {
            let handle = app.clone();
            let _ = app.run_on_main_thread(move || {
                if want {
                    if let Err(error) = open(&handle) {
                        eprintln!("Could not open the overlay: {error}");
                    }
                } else if let Some(window) = handle.get_webview_window(LABEL) {
                    let _ = window.destroy();
                }
            });
        }
        std::thread::sleep(Duration::from_secs(3));
    });
}

#[cfg(test)]
mod tests {
    use super::{virtual_screen, wanted_in};

    #[test]
    fn only_a_true_flag_turns_the_overlay_on() {
        assert!(wanted_in(r#"{"overlay_companion": true}"#));
        assert!(!wanted_in(r#"{"overlay_companion": false}"#));
        assert!(!wanted_in(r#"{"overlay_companion": "true"}"#));
        assert!(!wanted_in(r#"{"mode": "assistant"}"#));
        assert!(!wanted_in("not json"));
    }

    #[test]
    fn the_virtual_screen_covers_every_monitor() {
        assert_eq!(virtual_screen(&[]), None);
        assert_eq!(virtual_screen(&[(0, 0, 1920, 1080)]), Some((0, 0, 1920, 1080)));
        assert_eq!(virtual_screen(&[(-1920, 100, 1920, 1080), (0, 0, 2560, 1440)]), Some((-1920, 0, 4480, 1440)));
    }
}
