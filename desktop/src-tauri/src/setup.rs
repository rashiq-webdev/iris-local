// Setting Jarvis up on a PC that doesn't have it yet (launch milestone D3). The installer ships the Jarvis server
// files (scripts/stage_payload.py, bundled as the "payload" resource); this runs their scripts\install.ps1.
//
// Runs one fixed script from the app's own resources. The page can opt in to the literal "-Speech",
// "-GpuSpeech" and "-Ollama" flags and see the progress lines. Setup runs one at a time and refuses to run when any Jarvis
// setup is already in the data folder (an install of ours, or one made by hand).

#[cfg(windows)]
use std::io::{BufRead, BufReader};
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};

use serde::Serialize;
use tauri::{AppHandle, Manager};
#[cfg(windows)]
use tauri::Emitter;

static RUNNING: AtomicBool = AtomicBool::new(false);
#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

struct RunningSetup;

impl Drop for RunningSetup {
    fn drop(&mut self) {
        RUNNING.store(false, Ordering::SeqCst);
    }
}

#[derive(Serialize)]
pub struct SetupState {
    /// Installed by this app's installer (install.json in the data folder).
    installed: bool,
    /// A venv created outside the bundled installer.
    other_setup: bool,
    /// This build carries the Jarvis server files, so setup can run.
    available: bool,
    /// The NVIDIA driver utility is present in System32.
    nvidia: bool,
    /// Ollama is present in its per-user install folder or on PATH.
    ollama_installed: bool,
    /// The voice packages and the speech recognition model are in the data folder.
    voice_installed: bool,
    /// Windows has Microsoft's Visual C++ runtime, which the voice packages load (a brand-new PC may not have it).
    voice_runtime: bool,
    /// Set up by the installer, but the installed server isn't the version this app ships (the app was updated).
    outdated: bool,
    /// "windows", "linux" or "macos": the page shows the Windows setup flow or the install.sh instructions.
    platform: &'static str,
}

#[cfg(windows)]
const PLATFORM: &str = "windows";
#[cfg(target_os = "macos")]
const PLATFORM: &str = "macos";
#[cfg(not(any(windows, target_os = "macos")))]
const PLATFORM: &str = "linux";

use crate::data_folder;

#[cfg(windows)]
fn installer(app: &AppHandle) -> Option<PathBuf> {
    let script = plain_path(app.path().resource_dir().ok()?).join("payload").join("scripts").join("install.ps1");
    script.is_file().then_some(script)
}

/// Tauri returns resource folders in the verbatim form `\\?\C:\...`. Windows PowerShell 5.1's Join-Path fails on that
/// form ("the value of argument drive is null"), so the installer is always started from the plain `C:\...` path.
/// A verbatim UNC path (`\\?\UNC\server\share`) is turned into `\\server\share`.
#[cfg(any(windows, test))]
fn plain_path(path: PathBuf) -> PathBuf {
    let text = path.to_string_lossy();
    if let Some(rest) = text.strip_prefix(r"\\?\UNC\") {
        return PathBuf::from(format!(r"\\{rest}"));
    }
    match text.strip_prefix(r"\\?\") {
        Some(rest) => PathBuf::from(rest),
        None => path,
    }
}

#[cfg(test)]
mod plain_path_tests {
    use super::plain_path;
    use std::path::PathBuf;

    #[test]
    fn verbatim_prefix_is_removed() {
        assert_eq!(plain_path(PathBuf::from(r"\\?\C:\Program Files\Iris")), PathBuf::from(r"C:\Program Files\Iris"));
        assert_eq!(plain_path(PathBuf::from(r"\\?\UNC\srv\share\Iris")), PathBuf::from(r"\\srv\share\Iris"));
        assert_eq!(plain_path(PathBuf::from(r"C:\Iris")), PathBuf::from(r"C:\Iris"));
    }
}

/// Linux and macOS: the app does not ship the server; `install.sh` (docs/linux, docs/macos) sets it up, so the app has no
/// installer to run.
#[cfg(not(windows))]
fn installer(_app: &AppHandle) -> Option<PathBuf> {
    None
}

#[cfg(not(windows))]
fn on_path(name: &str) -> bool {
    std::env::var_os("PATH")
        .as_deref()
        .is_some_and(|path| std::env::split_paths(path).any(|folder| folder.join(name).is_file()))
}

#[cfg(not(windows))]
fn has_nvidia_driver() -> bool {
    on_path("nvidia-smi")
}

#[cfg(not(windows))]
fn has_ollama() -> bool {
    // The last two are for a Mac: Ollama's own app, and Homebrew.
    on_path("ollama") || ["/usr/local/bin/ollama", "/usr/bin/ollama", "/Applications/Ollama.app/Contents/Resources/ollama", "/opt/homebrew/bin/ollama"].iter().any(|path| PathBuf::from(path).is_file())
}

#[cfg(windows)]
fn has_nvidia_driver() -> bool {
    let system_root = std::env::var_os("SystemRoot").unwrap_or_else(|| r"C:\Windows".into());
    PathBuf::from(system_root)
        .join("System32")
        .join("nvidia-smi.exe")
        .is_file()
}

#[cfg(windows)]
fn has_ollama() -> bool {
    let per_user = std::env::var_os("LOCALAPPDATA")
        .is_some_and(|base| {
            PathBuf::from(base)
                .join(r"Programs\Ollama\ollama.exe")
                .is_file()
        });
    per_user || std::env::var_os("PATH")
        .as_deref()
        .is_some_and(|path| {
            std::env::split_paths(path).any(|folder| folder.join("ollama.exe").is_file())
        })
}

/// The voice step of install.ps1 (requirements/speech.txt and speech-models.json) has been done.
fn has_voice(data: &std::path::Path) -> bool {
    data.join("venv").join("Lib").join("site-packages").join("faster_whisper").is_dir()
        && data.join("speech-model").join("model.bin").is_file()
}

/// The files of Microsoft's Visual C++ runtime that onnxruntime and ctranslate2 load by name. Python's own copy covers only the C part.
#[cfg(windows)]
fn has_voice_runtime() -> bool {
    let root = std::env::var("SystemRoot").unwrap_or_else(|_| "C:\\Windows".to_string());
    let folder = std::path::Path::new(&root).join("System32");
    ["msvcp140.dll", "msvcp140_1.dll"].iter().all(|name| folder.join(name).is_file())
}

#[cfg(not(windows))]
fn has_voice_runtime() -> bool {
    true
}

/// True when this app ships a server payload with a BUILD stamp and the installed server's stamp is missing or
/// different. A payload without a stamp (a development build) never reports outdated.
fn server_outdated(app: &AppHandle, data: &PathBuf) -> bool {
    let Some(shipped) = app.path().resource_dir().ok()
        .and_then(|dir| std::fs::read_to_string(dir.join("payload").join("BUILD")).ok()) else { return false };
    let installed = std::fs::read_to_string(data.join("server").join("BUILD")).unwrap_or_default();
    !shipped.trim().is_empty() && shipped.trim() != installed.trim()
}

fn state(app: &AppHandle) -> Result<SetupState, String> {
    let data = data_folder()?;
    let installed = data.join("install.json").is_file();
    Ok(SetupState {
        installed,
        other_setup: !installed && data.join("venv").exists() && !data.join("install.started").exists(),
        available: installer(app).is_some(),
        nvidia: has_nvidia_driver(),
        ollama_installed: has_ollama(),
        voice_installed: has_voice(&data),
        voice_runtime: has_voice_runtime(),
        outdated: installed && server_outdated(app, &data),
        platform: PLATFORM,
    })
}

#[tauri::command]
pub fn setup_state(app: AppHandle) -> Result<SetupState, String> {
    state(&app)
}

/// Starts the Iris server through its own sign-in task, for when the app opens and nothing answers (the server was
/// stopped or crashed). Runs only the fixed task names this app's setup registers; never a path the page supplies.
#[cfg(windows)]
#[tauri::command]
pub async fn start_server() -> Result<(), String> {
    use std::os::windows::process::CommandExt;
    if RUNNING.load(Ordering::SeqCst) {
        return Ok(()); // the installer has stopped Iris to change its files, and starts it itself
    }
    tauri::async_runtime::spawn_blocking(|| {
        for task in ["Iris-Server", "Iris-LocalDashboard"] {
            let started = Command::new("schtasks.exe")
                .args(["/run", "/tn", task])
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .creation_flags(CREATE_NO_WINDOW)
                .status()
                .is_ok_and(|status| status.success());
            if started {
                return Ok(());
            }
        }
        Err("Iris has no start-up task on this PC.".to_string())
    })
    .await
    .map_err(|error| error.to_string())?
}

/// Linux: starts the server through its systemd user service `iris-server` (what install.sh sets up); if the service
/// is missing, runs the installed venv's python on the installed scripts/linux/iris_server.py (the same launcher) directly, detached, the way
/// the Windows sign-in task does. Both paths are fixed locations under the data folder; the page supplies nothing.
#[cfg(not(any(windows, target_os = "macos")))]
#[tauri::command]
pub async fn start_server() -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(|| {
        let by_service = Command::new("systemctl")
            .args(["--user", "start", "iris-server"])
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status()
            .is_ok_and(|status| status.success());
        if by_service {
            return Ok(());
        }
        spawn_direct(&data_folder()?)
    })
    .await
    .map_err(|error| error.to_string())?
}

/// macOS: starts the server through its LaunchAgent (what scripts/macos/install.sh sets up). When launchd doesn't have the job
/// (switched off, or installed with --no-start), it is given the installed file again. The page supplies nothing.
#[cfg(target_os = "macos")]
#[tauri::command]
pub async fn start_server() -> Result<(), String> {
    fn launchctl(args: &[&str]) -> bool {
        Command::new("/bin/launchctl")
            .args(args)
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status()
            .is_ok_and(|status| status.success())
    }
    tauri::async_runtime::spawn_blocking(|| {
        let user = Command::new("/usr/bin/id").arg("-u").output().map_err(|error| error.to_string())?;
        let domain = format!("gui/{}", String::from_utf8_lossy(&user.stdout).trim());
        if launchctl(&["kickstart", &format!("{domain}/{LAUNCH_AGENT}")]) {
            return Ok(());
        }
        let home = std::env::var_os("HOME").map(PathBuf::from).ok_or("HOME is not set")?;
        let file = home.join("Library").join("LaunchAgents").join(format!("{LAUNCH_AGENT}.plist"));
        if !file.is_file() {
            return Err("Iris has no server installed for this account (run install.sh).".to_string());
        }
        if launchctl(&["bootstrap", &domain, &file.to_string_lossy()]) {
            return Ok(());
        }
        Err("macOS did not start the Iris server.".to_string())
    })
    .await
    .map_err(|error| error.to_string())?
}

/// The name scripts/macos/launch_agent.py gives the job.
#[cfg(target_os = "macos")]
const LAUNCH_AGENT: &str = "local.iris.server";

#[cfg(not(any(windows, target_os = "macos")))]
fn spawn_direct(data: &std::path::Path) -> Result<(), String> {
    use std::os::unix::process::CommandExt;

    let python = data.join("venv").join("bin").join("python");
    let server = data.join("app"); // install.sh puts the source here
    let main = server.join("scripts").join("linux").join("iris_server.py"); // the Linux launcher install.sh's service runs
    if !python.is_file() || !main.is_file() {
        return Err("Iris has no server installed for this account (run install.sh).".to_string());
    }
    Command::new(python)
        .arg(main)
        .current_dir(server)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .process_group(0) // its own group: closing this app must not stop the server
        .spawn()
        .map(|_| ())
        .map_err(|error| format!("Couldn't start the Iris server: {error}"))
}

/// Updates the installed server to the version this app ships (the same installer script, which swaps the code,
/// restarts the server and keeps the Python environment). Streams "setup-progress" lines like run_setup.
#[tauri::command]
pub async fn update_server(app: AppHandle) -> Result<(), String> {
    if RUNNING.swap(true, Ordering::SeqCst) {
        return Err("Setup is already running.".into());
    }
    let running = RunningSetup;
    let now = state(&app)?;
    if !now.installed || !now.outdated {
        return Err(format!("{} is already up to date.", crate::branding::ASSISTANT_NAME));
    }
    let script = installer(&app).ok_or_else(|| format!("This copy of {} doesn't include the {} server files.", crate::branding::DESKTOP_APP_NAME, crate::branding::ASSISTANT_NAME))?;
    tauri::async_runtime::spawn_blocking(move || {
        let _running = running;
        run(&app, &script, false, false, false)
    })
    .await
    .map_err(|error| error.to_string())?
}

/// Runs the bundled installer for this Windows user and streams its lines as "setup-progress" events. Returns
/// when it ends: Ok(()) when it succeeded, Err with the reason otherwise.
///
/// On a PC where Iris is already set up by this installer it repairs: the same script puts the program files and the sign-in
/// task back, starts the server, and adds the parts asked for (voice, Ollama). The user's data is not touched. Without this a
/// set-up that failed at the last step, or an app that was uninstalled and installed again, could never be finished.
#[tauri::command]
pub async fn run_setup(app: AppHandle, speech: bool, gpu: bool, ollama: bool) -> Result<(), String> {
    if RUNNING.swap(true, Ordering::SeqCst) {
        return Err("Setup is already running.".into());
    }
    let running = RunningSetup;
    let now = state(&app)?;
    if now.other_setup {
        return Err(format!("{} was set up by hand on this PC, so this app leaves it alone.", crate::branding::ASSISTANT_NAME));
    }
    let script = installer(&app).ok_or_else(|| format!("This copy of {} doesn't include the {} server files.", crate::branding::DESKTOP_APP_NAME, crate::branding::ASSISTANT_NAME))?;
    let gpu_speech = speech && gpu && now.nvidia;
    let install_ollama = ollama && !now.ollama_installed;
    tauri::async_runtime::spawn_blocking(move || {
        let _running = running;
        run(&app, &script, speech, gpu_speech, install_ollama)
    })
    .await
    .map_err(|error| error.to_string())?
}

/// Keeps the PC from going to sleep while set-up downloads (gigabytes, unattended). Screens may still turn off. Ends with the value.
#[cfg(windows)]
struct StayAwake;

#[cfg(windows)]
#[link(name = "kernel32")]
extern "system" {
    fn SetThreadExecutionState(flags: u32) -> u32;
}

#[cfg(windows)]
impl StayAwake {
    fn new() -> Self {
        unsafe { SetThreadExecutionState(0x8000_0001) }; // ES_CONTINUOUS | ES_SYSTEM_REQUIRED
        StayAwake
    }
}

#[cfg(windows)]
impl Drop for StayAwake {
    fn drop(&mut self) {
        unsafe { SetThreadExecutionState(0x8000_0000) }; // ES_CONTINUOUS: back to normal
    }
}

/// Why set-up stopped: the line install.ps1 marks, else the first line of PowerShell's error output. An earlier error that did
/// not stop set-up ("The term 'py' is not recognized") must not hide the real reason.
#[cfg(any(windows, test))]
fn failure_reason(errors: &[String]) -> Option<String> {
    errors.iter().find_map(|line| line.trim().strip_prefix("SETUP FAILED: ").map(str::to_string))
        .or_else(|| errors.iter().find(|line| !line.trim().is_empty()).cloned())
}

#[cfg(test)]
mod voice_tests {
    use super::has_voice;

    #[test]
    fn voice_needs_its_packages_and_its_model() {
        let data = std::env::temp_dir().join(format!("iris-voice-test-{}", std::process::id()));
        std::fs::create_dir_all(data.join("venv").join("Lib").join("site-packages").join("faster_whisper")).unwrap();
        assert!(!has_voice(&data));
        std::fs::create_dir_all(data.join("speech-model")).unwrap();
        std::fs::write(data.join("speech-model").join("model.bin"), b"x").unwrap();
        assert!(has_voice(&data));
        std::fs::remove_dir_all(&data).unwrap();
    }
}

#[cfg(test)]
mod failure_reason_tests {
    use super::failure_reason;

    #[test]
    fn the_marked_line_wins_over_an_earlier_harmless_error() {
        let lines = |all: &[&str]| all.iter().map(|line| line.to_string()).collect::<Vec<_>>();
        assert_eq!(failure_reason(&lines(&["& : The term 'py' is not recognized", "", "SETUP FAILED: No internet"])).as_deref(), Some("No internet"));
        assert_eq!(failure_reason(&lines(&["", "something else"])).as_deref(), Some("something else"));
        assert_eq!(failure_reason(&[]), None);
    }
}

#[cfg(windows)]
fn read_line_lossy(reader: &mut impl BufRead, buffer: &mut Vec<u8>) -> Option<String> {
    buffer.clear();
    match reader.read_until(b'\n', buffer) {
        Ok(0) | Err(_) => None,
        Ok(_) => {
            let line = buffer.strip_suffix(b"\n").unwrap_or(buffer);
            let line = line.strip_suffix(b"\r").unwrap_or(line);
            Some(String::from_utf8_lossy(line).into_owned())
        }
    }
}

#[cfg(not(windows))]
fn run(_app: &AppHandle, _script: &PathBuf, _speech: bool, _gpu_speech: bool, _install_ollama: bool) -> Result<(), String> {
    Err("On Linux and macOS, set up Iris with install.sh (see docs/linux and docs/macos).".to_string())
}

#[cfg(windows)]
fn run(app: &AppHandle, script: &PathBuf, speech: bool, gpu_speech: bool, install_ollama: bool) -> Result<(), String> {
    use std::os::windows::process::CommandExt;

    let _awake = StayAwake::new();
    let source = script.parent().and_then(|folder| folder.parent()).ok_or("bad installer path")?;
    let mut command = Command::new("powershell.exe");
    command
        .args(["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File"])
        .arg(script)
        .arg("-Source")
        .arg(source);
    if speech {
        command.arg("-Speech");
        if gpu_speech {
            command.arg("-GpuSpeech");
        }
    }
    if install_ollama {
        command.arg("-Ollama");
    }
    let mut child = command
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .creation_flags(CREATE_NO_WINDOW)
        .spawn()
        .map_err(|error| format!("Couldn't start the installer: {error}"))?;
    let errors = child.stderr.take().map(|stderr| {
        std::thread::spawn(move || {
            let mut reader = BufReader::new(stderr);
            let mut buffer = Vec::new();
            std::iter::from_fn(|| read_line_lossy(&mut reader, &mut buffer)).collect::<Vec<_>>()
        })
    });
    if let Some(stdout) = child.stdout.take() {
        let mut reader = BufReader::new(stdout);
        let mut buffer = Vec::new();
        while let Some(line) = read_line_lossy(&mut reader, &mut buffer) {
            let _ = app.emit("setup-progress", line);
        }
    }
    let status = child.wait().map_err(|error| error.to_string())?;
    let errors = errors.and_then(|thread| thread.join().ok()).unwrap_or_default();
    if status.success() {
        Ok(())
    } else {
        Err(failure_reason(&errors).unwrap_or_else(|| format!("The installer stopped (exit {}).", status.code().unwrap_or(-1))))
    }
}
