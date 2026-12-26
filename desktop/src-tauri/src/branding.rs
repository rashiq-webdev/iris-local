// The one place for the tray's user-facing names (IRIS program P1a). The name is not final: change it here, in
// desktop/src/branding.ts, jarvis_core/branding.py and the Android Branding.kt. ASSISTANT_NAME is what people see in
// the tray and window titles; PRODUCT_NAME is the formal name (About, installer, store). The Tauri `productName` is
// "Iris" since the 2026-12 rename (the installer removes the old "Jarvis" install); the `identifier`
// local.jarvis.desktop stays (the WebView data folder follows it); a test compares the window titles in
// tauri.conf.json with this file.
#[allow(dead_code)] // the formal name: for About, installer and store text, not the tray
pub const PRODUCT_NAME: &str = "IRIS Local";
pub const ASSISTANT_NAME: &str = "Iris";
pub const DESKTOP_APP_NAME: &str = "Iris Desktop";
/// What the signed-in operating system account is called in messages.
#[cfg(windows)]
pub const OS_ACCOUNT: &str = "Windows";
#[cfg(target_os = "macos")]
pub const OS_ACCOUNT: &str = "Mac";
#[cfg(not(any(windows, target_os = "macos")))]
pub const OS_ACCOUNT: &str = "Linux";
