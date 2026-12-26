// Jarvis Desktop (Jarvis 2.0 milestones 6.1-6.6). The window shows the React UI; everything Jarvis does happens in the
// local Jarvis server (http://127.0.0.1:8765), reached through /api/v1 with the same approvals as the HUD and phone.
//
// Like the old HUD window (dashboard.py), this app also owns:
// - a tray icon: open, microphone off/on, pause (emergency stop), resume, quit;
// - the global emergency-stop hotkey Ctrl+Alt+Shift+J (works in any app);
// - one instance only (opening it again brings the window forward); closing the window hides it to the tray.
// Pause and the microphone switch write the same flag files the server reads (%LOCALAPPDATA%\OpenJarvisLocal\paused,
// \microphone-muted), so they work even when the window isn't signed in; the page is also told, so it can call
// /api/v1/stop to end running work.
#![cfg_attr(all(not(debug_assertions), target_os = "windows"), windows_subsystem = "windows")]

mod branding;
mod links;
mod overlay;
mod pill;
mod setup;

use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};

use tauri::menu::{Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::webview::{PermissionKind, PermissionResponse};
use tauri::{AppHandle, Emitter, Manager, WindowEvent};
use tauri_plugin_global_shortcut::{Code, GlobalShortcutExt, Modifiers, Shortcut, ShortcutState};

/// Set when Jarvis Desktop is started with --setup-live (the installer's optional "Set up Jarvis Live" answer, or a
/// second launch). The page asks for it with `launch_flags` once it is ready, so a flag that arrives before the page
/// is listening is not lost.
static SETUP_LIVE: AtomicBool = AtomicBool::new(false);

fn wants_setup_live<I: IntoIterator<Item = String>>(args: I) -> bool {
    args.into_iter().any(|arg| arg == "--setup-live")
}

#[derive(serde::Serialize)]
struct LaunchFlags {
    setup_live: bool,
}

/// The one-shot launch flags for the page: asking clears them.
#[tauri::command]
fn launch_flags() -> LaunchFlags {
    LaunchFlags { setup_live: SETUP_LIVE.swap(false, Ordering::SeqCst) }
}

/// The data folder the Iris server uses: %LOCALAPPDATA%\OpenJarvisLocal on Windows (unchanged); on Linux
/// $IRIS_DATA_DIR, else $XDG_DATA_HOME/iris-local, else ~/.local/share/iris-local; on macOS $IRIS_DATA_DIR, else
/// ~/Library/Application Support/iris-local (the same rules as jarvis_core/data_root.py).
#[cfg(windows)]
pub(crate) fn data_folder() -> Result<PathBuf, String> {
    let base = std::env::var("LOCALAPPDATA").map_err(|_| "LOCALAPPDATA is not set".to_string())?;
    Ok(PathBuf::from(base).join("OpenJarvisLocal"))
}

#[cfg(not(windows))]
pub(crate) fn data_folder() -> Result<PathBuf, String> {
    let absolute = |name: &str| std::env::var_os(name).map(PathBuf::from).filter(|path| path.is_absolute());
    if let Some(folder) = absolute("IRIS_DATA_DIR") {
        return Ok(folder);
    }
    if cfg!(target_os = "macos") {
        let home = absolute("HOME").ok_or_else(|| "HOME is not set".to_string())?;
        return Ok(home.join("Library").join("Application Support").join("iris-local"));
    }
    if let Some(base) = absolute("XDG_DATA_HOME") {
        return Ok(base.join("iris-local"));
    }
    let home = absolute("HOME").ok_or_else(|| "HOME is not set".to_string())?;
    Ok(home.join(".local").join("share").join("iris-local"))
}

fn publish_hotkey(ok: bool) {
    use std::time::{SystemTime, UNIX_EPOCH};

    let Ok(folder) = data_folder() else { return };
    let Ok(stamp) = SystemTime::now().duration_since(UNIX_EPOCH) else { return };
    let pid = std::process::id();
    let report = format!(r#"{{"ok":{ok},"pid":{pid},"at":{}}}"#, stamp.as_secs_f64());
    let temp = folder.join(format!("emergency-hotkey-{pid}.tmp"));
    if std::fs::create_dir_all(&folder).is_ok() && std::fs::write(&temp, report).is_ok() {
        let _ = std::fs::rename(temp, folder.join("emergency-hotkey.json"));
    }
}

fn report_hotkey(app: &AppHandle, ok: bool) {
    publish_hotkey(ok);
    if !ok {
        return;
    }
    let app = app.clone();
    std::thread::spawn(move || loop {
        std::thread::sleep(std::time::Duration::from_secs(5));
        let (done, written) = std::sync::mpsc::channel();
        if app.run_on_main_thread(move || {
            publish_hotkey(true);
            let _ = done.send(());
        }).is_err() || written.recv().is_err() {
            break;
        }
    });
}

/// The local sign-in token Jarvis writes for this Windows account (only this account can read the file). The UI
/// trades it for a desktop session at /api/v1/session; it is never stored by the web view.
#[tauri::command]
fn local_token() -> Result<String, String> {
    std::fs::read_to_string(data_folder()?.join("local-hud-token"))
        .map(|token| token.trim().to_string())
        .map_err(|_| format!("{} is running on this PC, but not for this {} account. If another account on this PC uses it, sign out of that account (or restart the PC), then try again.", branding::ASSISTANT_NAME, branding::OS_ACCOUNT))
}

/// Only the app's own page may use the microphone (for talking to Jarvis); camera and location are always refused.
/// Answering here also means no WebView2 prompt that could wait unseen. Windows' own microphone privacy setting
/// still applies on top.
fn permission(url: Option<tauri::Url>, kind: PermissionKind) -> PermissionResponse {
    let ours = url
        .as_ref()
        .and_then(|url| url.host_str())
        .map(|host| host == "tauri.localhost" || host == "localhost")
        .unwrap_or(false);
    match kind {
        PermissionKind::Microphone if ours => PermissionResponse::Allow,
        PermissionKind::Microphone | PermissionKind::Camera | PermissionKind::Geolocation => PermissionResponse::Deny,
        _ => PermissionResponse::Default,
    }
}

fn set_flag(name: &str, on: bool) {
    if let Ok(folder) = data_folder() {
        let path = folder.join(name);
        let _ = if on { std::fs::write(&path, b"").map(|_| ()) } else { std::fs::remove_file(&path).or(Ok(())) };
    }
}

fn show_window(app: &AppHandle, label: &str) {
    if let Some(window) = app.get_webview_window(label) {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
    }
}

fn show(app: &AppHandle) {
    show_window(app, "main");
}

#[tauri::command]
fn show_main(app: AppHandle) {
    show(&app);
}

#[tauri::command]
fn hide_compact(app: AppHandle) -> Result<(), String> {
    app.get_webview_window("compact")
        .ok_or_else(|| "Compact window is unavailable.".to_string())?
        .hide()
        .map_err(|error| error.to_string())
}

fn toggle_compact(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("compact") {
        match (window.is_visible(), window.is_minimized()) {
            (Ok(true), Ok(false)) => { let _ = window.hide(); }
            (Ok(false), _) | (_, Ok(true)) => show_window(app, "compact"),
            _ => {}
        }
    }
}

/// The emergency stop: pause at once (the flag file), then let the page end running work through the API.
fn emergency_stop(app: &AppHandle) {
    set_flag("paused", true);
    let _ = app.emit("jarvis-control", "stop");
}

fn tray(app: &AppHandle) -> tauri::Result<()> {
    let open = MenuItem::with_id(app, "open", &format!("Open {}", branding::ASSISTANT_NAME), true, None::<&str>)?;
    let quick_ask = MenuItem::with_id(app, "quick_ask", "Quick ask", true, None::<&str>)?;
    let mic_off = MenuItem::with_id(app, "mic_off", "Turn microphone off", true, None::<&str>)?;
    let mic_on = MenuItem::with_id(app, "mic_on", "Turn microphone on", true, None::<&str>)?;
    let pause = MenuItem::with_id(app, "pause", &format!("Pause {} (emergency stop: Ctrl+Alt+Shift+J)", branding::ASSISTANT_NAME), true, None::<&str>)?;
    let resume = MenuItem::with_id(app, "resume", &format!("Resume {}", branding::ASSISTANT_NAME), true, None::<&str>)?;
    let quit = MenuItem::with_id(app, "quit", &format!("Quit {}", branding::DESKTOP_APP_NAME), true, None::<&str>)?;
    let separator = PredefinedMenuItem::separator(app)?;
    let separator2 = PredefinedMenuItem::separator(app)?;
    let menu = Menu::with_items(app, &[&open, &quick_ask, &separator, &mic_off, &mic_on, &pause, &resume, &separator2, &quit])?;
    TrayIconBuilder::with_id("jarvis")
        .icon(app.default_window_icon().cloned().expect("the app icon"))
        .tooltip(branding::ASSISTANT_NAME)
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_menu_event(|app, event| match event.id.as_ref() {
            "open" => show(app),
            "quick_ask" => show_window(app, "compact"),
            "mic_off" => set_flag("microphone-muted", true),
            "mic_on" => set_flag("microphone-muted", false),
            "pause" => emergency_stop(app),
            "resume" => {
                set_flag("paused", false);
                let _ = app.emit("jarvis-control", "resume");
            }
            "quit" => app.exit(0),
            _ => {}
        })
        .on_tray_icon_event(|tray, event| {
            if let TrayIconEvent::Click { button: MouseButton::Left, button_state: MouseButtonState::Up, .. } = event {
                show(tray.app_handle());
            }
        })
        .build(app)?;
    Ok(())
}

/// Opt-in only (the Settings switch): this plugin never enables itself. On Linux the name picks the file,
/// ~/.config/autostart/iris-desktop.desktop, which scripts/linux/autostart.sh and uninstall.sh also manage. Windows and
/// macOS keep the plugin's default name, so existing entries keep working.
fn autostart_plugin() -> tauri::plugin::TauriPlugin<tauri::Wry> {
    let builder = tauri_plugin_autostart::Builder::new().args(["--minimized"]); // macOS default: LaunchAgent
    #[cfg(target_os = "linux")]
    let builder = builder.app_name("iris-desktop");
    builder.build()
}

fn main() {
    let hotkey = Shortcut::new(Some(Modifiers::CONTROL | Modifiers::ALT | Modifiers::SHIFT), Code::KeyJ);
    let quick_ask = Shortcut::new(Some(Modifiers::CONTROL | Modifiers::ALT), Code::KeyJ);
    let hotkey_id = hotkey.id();
    let quick_ask_id = quick_ask.id();
    tauri::Builder::default()
        // First: a second launch only brings this window forward.
        .plugin(tauri_plugin_single_instance::init(|app, args, _cwd| {
            if wants_setup_live(args) {
                SETUP_LIVE.store(true, Ordering::SeqCst);
                let _ = app.emit("jarvis-open-live-setup", ());
            }
            show(app)
        }))
        .plugin(
            tauri_plugin_global_shortcut::Builder::new()
                .with_handler(move |app, shortcut, event| {
                    if event.state == ShortcutState::Pressed {
                        if shortcut.id() == hotkey_id {
                            emergency_stop(app);
                        } else if shortcut.id() == quick_ask_id {
                            toggle_compact(app);
                        }
                    }
                })
                .build(),
        )
        .plugin(autostart_plugin())
        .on_permission_request(|webview, kind| permission(webview.url().ok(), kind))
        .on_window_event(|window, event| {
            if let WindowEvent::CloseRequested { api, .. } = event {
                // Closing hides to the tray (the emergency hotkey keeps working); Quit is in the tray menu.
                let _ = window.hide();
                api.prevent_close();
            }
        })
        .setup(move |app| {
            tray(app.handle())?;
            // Not on macOS yet: whether these windows are really see-through there was never tried, and the overlay covers the screen.
            if !cfg!(target_os = "macos") {
                overlay::watch(app.handle().clone()); // the guide overlay exists only while overlay_companion is on
                pill::watch(app.handle().clone()); // the confirmation pill window exists only while confirm_pill is on
            }
            // Registered here, not in the plugin builder: if another app (the old HUD window) holds the hotkey, Jarvis
            // Desktop still starts; the tray's Pause works either way.
            let emergency = app.global_shortcut().register(hotkey);
            if let Err(error) = &emergency {
                eprintln!("Ctrl+Alt+Shift+J is taken by another program: {error}");
            }
            report_hotkey(app.handle(), emergency.is_ok());
            if let Err(error) = app.global_shortcut().register(quick_ask) {
                eprintln!("Could not register Ctrl+Alt+J: {error}");
            }
            if wants_setup_live(std::env::args()) {
                SETUP_LIVE.store(true, Ordering::SeqCst);
            }
            if std::env::args().any(|arg| arg == "--minimized") && !SETUP_LIVE.load(Ordering::SeqCst) {
                if let Some(window) = app.get_webview_window("main") {
                    let _ = window.hide(); // started at sign-in: wait in the tray
                }
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![local_token, show_main, hide_compact, launch_flags, links::open_link, overlay::overlay_info, pill::pill_interactive, setup::setup_state, setup::run_setup, setup::start_server, setup::update_server])
        .build(tauri::generate_context!())
        .expect("the desktop app failed to start")
        .run(|_app, event| {
            // A click on the Dock icon while the window is closed to the menu bar.
            #[cfg(target_os = "macos")]
            if let tauri::RunEvent::Reopen { .. } = event {
                show(_app);
            }
            if let tauri::RunEvent::Exit = event {
                if let Ok(folder) = data_folder() {
                    let _ = std::fs::remove_file(folder.join("emergency-hotkey.json"));
                }
            }
        });
}

#[cfg(test)]
mod tests {
    use super::wants_setup_live;

    #[test]
    fn only_the_exact_flag_asks_for_live_setup() {
        let args = |list: &[&str]| list.iter().map(|item| item.to_string()).collect::<Vec<_>>();
        assert!(wants_setup_live(args(&["jarvis-desktop.exe", "--setup-live"])));
        assert!(!wants_setup_live(args(&["jarvis-desktop.exe", "--minimized"])));
        assert!(!wants_setup_live(args(&["jarvis-desktop.exe", "--setup-live-now"])));
    }
}
