//! The Iris confirmation pill window (docs/product/ACT_MODES.md).
//!
//! A small, transparent, borderless, always-on-top window at the bottom centre of the main monitor. It exists only while
//! the setting `confirm_pill` in the Iris settings file is true (default false); a short check every few seconds opens or
//! closes it, so switching the setting needs no restart. The page (`index.html#pill`) polls the local Iris server for a
//! pending confirmation and draws it. While nothing is pending the window lets every mouse click through to the app
//! underneath; only while a pill is showing does it take clicks (the page asks for that with `pill_interactive`). It never
//! takes keyboard focus by itself: Enter / Esc work once the owner clicks it or switches to it.

use std::time::Duration;

use tauri::{AppHandle, Manager, WebviewUrl, WebviewWindowBuilder};

pub const LABEL: &str = "pill";
/// Logical size of the window; the page draws its pill inside it.
const WIDTH: f64 = 460.0;
const HEIGHT: f64 = 120.0;
/// Logical gap between the window and the bottom of the monitor (keeps it clear of the taskbar).
const BOTTOM_GAP: f64 = 72.0;

/// True when the settings text says `"confirm_pill": true`. Anything else (missing, false, unreadable) is off.
pub fn wanted_in(settings_json: &str) -> bool {
    serde_json::from_str::<serde_json::Value>(settings_json)
        .ok()
        .and_then(|value| value.get("confirm_pill").and_then(|flag| flag.as_bool()))
        .unwrap_or(false)
}

fn wanted() -> bool {
    crate::data_folder()
        .ok()
        .and_then(|folder| std::fs::read_to_string(folder.join("settings.json")).ok())
        .map(|text| wanted_in(&text))
        .unwrap_or(false)
}

/// Top-left (physical pixels) of a `width` x `height` window centred at the bottom of a monitor, `gap` above its edge.
pub fn bottom_centre(monitor: (i32, i32, u32, u32), width: u32, height: u32, gap: u32) -> (i32, i32) {
    let (mx, my, mw, mh) = monitor;
    let x = mx + (mw as i32 - width as i32) / 2;
    let y = my + mh as i32 - height as i32 - gap as i32;
    (x.max(mx), y.max(my))
}

/// The page tells the window whether a pill is showing: only then may the window take mouse clicks.
#[tauri::command]
pub fn pill_interactive(app: AppHandle, on: bool) -> Result<(), String> {
    let window = app.get_webview_window(LABEL).ok_or_else(|| "The confirmation pill window is not open.".to_string())?;
    window.set_ignore_cursor_events(!on).map_err(|error| error.to_string())
}

fn open(app: &AppHandle) -> Result<(), String> {
    let monitor = app
        .primary_monitor()
        .map_err(|error| error.to_string())?
        .or(app.available_monitors().map_err(|error| error.to_string())?.into_iter().next())
        .ok_or_else(|| "No monitor found.".to_string())?;
    let scale = monitor.scale_factor();
    let (width, height) = ((WIDTH * scale).round() as u32, (HEIGHT * scale).round() as u32);
    let (x, y) = bottom_centre(
        (monitor.position().x, monitor.position().y, monitor.size().width, monitor.size().height),
        width,
        height,
        (BOTTOM_GAP * scale).round() as u32,
    );
    let window = WebviewWindowBuilder::new(app, LABEL, WebviewUrl::App("index.html#pill".into()))
        .title("Iris confirmation")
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
    // Idle: clicks go to the app underneath. The page turns this off only while a pill is on screen.
    window.set_ignore_cursor_events(true).map_err(|error| error.to_string())?;
    window.show().map_err(|error| error.to_string())
}

/// Start the watcher: opens the pill window while the setting is on, closes it when it is turned off.
pub fn watch(app: AppHandle) {
    std::thread::spawn(move || loop {
        let want = wanted();
        let have = app.get_webview_window(LABEL).is_some();
        if want != have {
            let handle = app.clone();
            let _ = app.run_on_main_thread(move || {
                if want {
                    if let Err(error) = open(&handle) {
                        eprintln!("Could not open the confirmation pill: {error}");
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
    use super::{bottom_centre, wanted_in};

    #[test]
    fn only_a_true_flag_opens_the_pill_window() {
        assert!(wanted_in(r#"{"confirm_pill": true}"#));
        assert!(!wanted_in(r#"{"confirm_pill": false}"#));
        assert!(!wanted_in(r#"{"confirm_pill": "true"}"#));
        assert!(!wanted_in(r#"{"overlay_companion": true}"#));
        assert!(!wanted_in("not json"));
    }

    #[test]
    fn the_window_sits_at_the_bottom_centre_of_its_monitor() {
        assert_eq!(bottom_centre((0, 0, 1920, 1080), 460, 120, 72), (730, 888));
        assert_eq!(bottom_centre((-1920, 0, 1920, 1080), 460, 120, 72), (-1190, 888));
        assert_eq!(bottom_centre((0, 0, 300, 100), 460, 120, 72), (0, 0));
    }
}
