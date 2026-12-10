// Setting Jarvis up on a PC that doesn't have it yet (launch milestone D3). The installer ships the Jarvis server
// files (scripts/stage_payload.py, bundled as the "payload" resource); this runs their scripts\install.ps1.
//
// Runs one fixed script from the app's own resources. The page can opt in to the literal "-Speech",
// "-GpuSpeech" and "-Ollama" flags and see the progress lines. Setup runs one at a time and refuses to run when any Jarvis
// setup is already in the data folder (an install of ours, or one made by hand).

use std::io::{BufRead, BufReader};
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};

use serde::Serialize;
use tauri::{AppHandle, Emitter, Manager};

static RUNNING: AtomicBool = AtomicBool::new(false);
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
    /// Set up by the installer, but the installed server isn't the version this app ships (the app was updated).
    outdated: bool,
}

fn data_folder() -> Result<PathBuf, String> {
    let base = std::env::var("LOCALAPPDATA").map_err(|_| "LOCALAPPDATA is not set".to_string())?;
    Ok(PathBuf::from(base).join("OpenJarvisLocal"))
}

fn installer(app: &AppHandle) -> Option<PathBuf> {
    let script = app.path().resource_dir().ok()?.join("payload").join("scripts").join("install.ps1");
    script.is_file().then_some(script)
}

fn has_nvidia_driver() -> bool {
    let system_root = std::env::var_os("SystemRoot").unwrap_or_else(|| r"C:\Windows".into());
    PathBuf::from(system_root)
        .join("System32")
        .join("nvidia-smi.exe")
        .is_file()
}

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
        outdated: installed && server_outdated(app, &data),
    })
}

#[tauri::command]
pub fn setup_state(app: AppHandle) -> Result<SetupState, String> {
    state(&app)
}

/// Starts the Iris server through its own sign-in task, for when the app opens and nothing answers (the server was
/// stopped or crashed). Runs only the fixed task names this app's setup registers; never a path the page supplies.
#[tauri::command]
pub async fn start_server() -> Result<(), String> {
    use std::os::windows::process::CommandExt;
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
#[tauri::command]
pub async fn run_setup(app: AppHandle, speech: bool, gpu: bool, ollama: bool) -> Result<(), String> {
    if RUNNING.swap(true, Ordering::SeqCst) {
        return Err("Setup is already running.".into());
    }
    let running = RunningSetup;
    let now = state(&app)?;
    if now.installed || now.other_setup {
        return Err(format!("{} is already set up on this PC.", crate::branding::ASSISTANT_NAME));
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

fn run(app: &AppHandle, script: &PathBuf, speech: bool, gpu_speech: bool, install_ollama: bool) -> Result<(), String> {
    use std::os::windows::process::CommandExt;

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
        // PowerShell's error record: the first line is the message the installer threw.
        let reason = errors.iter().find(|line| !line.trim().is_empty()).cloned();
        Err(reason.unwrap_or_else(|| format!("The installer stopped (exit {}).", status.code().unwrap_or(-1))))
    }
}
