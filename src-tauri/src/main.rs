// VoiceForge Local — Tauri 2 shell.
//
// On startup the shell spawns the bundled Python engine sidecar
// (embedded Python + PyTorch + Chatterbox, all inside the package) on a
// free 127.0.0.1 port, with the app-data directory for voices/models/
// output. The UI asks for the sidecar URL via the `engine_url` command.
// On exit the sidecar is killed. Only model-pack *data* is downloaded
// in-app after install; no executable code is ever downloaded.
//
// NOTE: written on a Linux VM without Cargo — not compile-verified.
// First compile is the GitHub Actions windows-latest run. Kept to std +
// tauri only, no extra plugins, to minimise first-build surprises.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::fs;
use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use tauri::{Manager, RunEvent, State};

struct EngineState {
    url: Mutex<String>,
    child: Mutex<Option<Child>>,
}

/// The UI calls this once on load to learn the sidecar's free port.
#[tauri::command]
fn engine_url(state: State<'_, EngineState>) -> String {
    state.url.lock().map(|u| u.clone()).unwrap_or_default()
}

fn free_port() -> Option<u16> {
    // Bind port 0, read the assigned port, release it for the sidecar.
    // Small race if another process grabs it first; the health poll
    // below detects a dead sidecar and the UI shows "engine offline".
    TcpListener::bind("127.0.0.1:0")
        .ok()
        .and_then(|listener| listener.local_addr().ok())
        .map(|addr| addr.port())
}

/// Candidate locations of the bundled runtime folder, in order:
/// 1. Tauri resource dir (installed/MSIX layout: resources/runtime)
/// 2. Next to the exe (test-build zip layout: runtime/ beside the exe)
/// 3. Dev tree (build/runtime produced by build_windows_runtime.ps1)
fn runtime_candidates(app: &tauri::AppHandle) -> Vec<PathBuf> {
    let mut candidates = Vec::new();
    if let Ok(resource_dir) = app.path().resource_dir() {
        candidates.push(resource_dir.join("runtime"));
        candidates.push(resource_dir.clone());
    }
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            candidates.push(dir.join("runtime"));
            candidates.push(dir.join("..").join("..").join("..").join("build").join("runtime"));
        }
    }
    candidates
}

fn find_runtime(app: &tauri::AppHandle) -> Option<PathBuf> {
    runtime_candidates(app)
        .into_iter()
        .find(|dir| dir.join("engine").join("run_server.py").exists())
}

fn python_exe(runtime: &Path) -> PathBuf {
    let bundled = runtime.join("python").join("python.exe");
    if bundled.exists() {
        bundled
    } else if cfg!(windows) {
        PathBuf::from("python")
    } else {
        PathBuf::from("python3")
    }
}

fn wait_healthy(port: u16, timeout: Duration) -> bool {
    let deadline = Instant::now() + timeout;
    while Instant::now() < deadline {
        if let Ok(mut stream) =
            TcpStream::connect_timeout(&([127, 0, 0, 1], port).into(), Duration::from_millis(300))
        {
            let _ = stream.set_read_timeout(Some(Duration::from_millis(500)));
            let request = "GET /health HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n";
            if stream.write_all(request.as_bytes()).is_ok() {
                let mut buf = [0u8; 256];
                if let Ok(n) = stream.read(&mut buf) {
                    if String::from_utf8_lossy(&buf[..n]).contains("200") {
                        return true;
                    }
                }
            }
        }
        std::thread::sleep(Duration::from_millis(200));
    }
    false
}

fn spawn_engine(app: &tauri::AppHandle) -> Result<(String, Child), String> {
    let runtime = find_runtime(app)
        .ok_or_else(|| "bundled runtime folder not found".to_string())?;
    let data_dir = app
        .path()
        .app_data_dir()
        .map_err(|e| format!("app-data dir unavailable: {e}"))?;
    fs::create_dir_all(&data_dir).map_err(|e| e.to_string())?;

    let port = free_port().ok_or_else(|| "no free local port".to_string())?;
    let log_path = data_dir.join("engine.log");
    let log = fs::File::create(&log_path).map_err(|e| e.to_string())?;
    let log_err = log.try_clone().map_err(|e| e.to_string())?;

    let mut command = Command::new(python_exe(&runtime));
    command
        .arg(runtime.join("engine").join("run_server.py"))
        .arg("--port")
        .arg(port.to_string())
        .arg("--data-dir")
        .arg(&data_dir)
        .env("VOICEFORGE_DATA_DIR", &data_dir)
        .env("PYTHONNOUSERSITE", "1")
        .env("HF_HUB_OFFLINE", "1")
        .env("TRANSFORMERS_OFFLINE", "1")
        .stdin(Stdio::null())
        .stdout(Stdio::from(log))
        .stderr(Stdio::from(log_err));

    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        command.creation_flags(CREATE_NO_WINDOW);
    }

    let mut child = command
        .spawn()
        .map_err(|e| format!("could not start engine sidecar: {e}"))?;

    // Engine is stdlib-only at startup (torch loads lazily), so this is
    // normally well under a second; 15s covers a slow first disk read.
    if !wait_healthy(port, Duration::from_secs(15)) {
        let _ = child.kill();
        let _ = child.wait();
        return Err(format!(
            "engine did not become healthy on port {port}; see {}",
            log_path.display()
        ));
    }
    Ok((format!("http://127.0.0.1:{port}"), child))
}

fn main() {
    let app = tauri::Builder::default()
        .manage(EngineState {
            url: Mutex::new(String::new()),
            child: Mutex::new(None),
        })
        .invoke_handler(tauri::generate_handler![engine_url])
        .setup(|app| {
            let handle = app.handle().clone();
            match spawn_engine(&handle) {
                Ok((url, child)) => {
                    let state = app.state::<EngineState>();
                    // Bind guards separately: locking inside an if-let
                    // scrutinee keeps the State borrow alive past its
                    // lifetime (E0597 on the first Windows build).
                    let mut url_slot =
                        state.url.lock().unwrap_or_else(|e| e.into_inner());
                    *url_slot = url;
                    drop(url_slot);
                    let mut child_slot =
                        state.child.lock().unwrap_or_else(|e| e.into_inner());
                    *child_slot = Some(child);
                }
                Err(message) => {
                    // UI still opens and shows "engine offline" with the
                    // dev-port fallback; log next to the app data.
                    eprintln!("VoiceForge engine sidecar failed: {message}");
                    if let Ok(data_dir) = handle.path().app_data_dir() {
                        let _ = fs::create_dir_all(&data_dir);
                        let _ = fs::write(
                            data_dir.join("engine-start-error.txt"),
                            &message,
                        );
                    }
                }
            }
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building VoiceForge Local");

    app.run(|app_handle, event| {
        if let RunEvent::Exit = event {
            let state = app_handle.state::<EngineState>();
            let mut slot = state.child.lock().unwrap_or_else(|e| e.into_inner());
            if let Some(mut child) = slot.take() {
                let _ = child.kill();
                let _ = child.wait();
            }
        }
    });
}
