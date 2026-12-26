//! Opens a web page in the person's own browser. The app window itself never leaves the app, and WebView2 drops "new window"
//! links without a word, so the page asks for this instead (desktop/src/links.ts).
use std::process::{Command, Stdio};

/// The sites the app links to: releases, model pages and licences. Anything else is refused, so a page that was tricked into
/// asking can't send data to another site.
const HOSTS: [&str; 5] = ["github.com", "huggingface.co", "ollama.com", "ai.google.dev", "www.apache.org"];
/// The one Windows Settings page the app opens.
const MICROPHONE: &str = "ms-settings:privacy-microphone";

/// Microsoft's own address for its Visual C++ runtime (voice needs it); only this exact download, not all of aka.ms.
const VOICE_RUNTIME: &str = "https://aka.ms/vs/17/release/vc_redist.x64.exe";

fn allowed(link: &str) -> Option<String> {
    if cfg!(windows) && (link == MICROPHONE || link == VOICE_RUNTIME) {
        return Some(link.to_string());
    }
    let url = tauri::Url::parse(link).ok()?;
    let plain = url.scheme() == "https" && url.username().is_empty() && url.password().is_none() && url.port().is_none();
    (plain && HOSTS.contains(&url.host_str()?)).then(|| url.to_string())
}

#[tauri::command]
pub fn open_link(link: String) -> Result<(), String> {
    let link = allowed(&link).ok_or("Iris doesn't open this link.")?;
    // One argument, no shell: explorer hands the address to the default browser.
    let program = if cfg!(windows) { "explorer.exe" } else if cfg!(target_os = "macos") { "open" } else { "xdg-open" };
    Command::new(program)
        .arg(link)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .map(|_| ())
        .map_err(|_| "The browser couldn't be opened.".to_string())
}

#[cfg(test)]
mod tests {
    use super::allowed;

    #[test]
    fn only_https_pages_on_the_sites_the_app_links_to() {
        assert!(allowed("https://ollama.com/download").is_some());
        assert!(allowed("https://github.com/rashiq-webdev/iris-local/releases/tag/v2.0.0").is_some());
        for bad in ["http://ollama.com/", "https://ollama.com.evil.example/", "https://evil.example/?q=https://ollama.com",
                    "https://user:secret@github.com/", "https://github.com:8443/", "file:///C:/Windows/System32/calc.exe",
                    "C:\\Windows\\System32\\calc.exe", "ms-settings:privacy-webcam", "javascript:alert(1)", "https://aka.ms/other", "/select,C:\\", ""] {
            assert!(allowed(bad).is_none(), "{bad}");
        }
    }
}
