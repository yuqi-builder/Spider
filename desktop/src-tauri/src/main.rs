#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::io::{Read, Write};
use std::net::TcpStream;
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::thread;
use std::time::{Duration, Instant};

use tauri::menu::{Menu, MenuItem, PredefinedMenuItem, Submenu};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{Manager, RunEvent, Url, WindowEvent};

const API_HOST: &str = "127.0.0.1";
const DEFAULT_API_PORT: u16 = 9999;
const DEFAULT_PROXY_PORT: u16 = 8888;

struct DaemonState {
    child: Mutex<Option<Child>>,
    owned_daemon: Mutex<bool>,
    api_port: u16,
    proxy_port: u16,
}

fn env_port(key: &str, default: u16) -> u16 {
    std::env::var(key)
        .ok()
        .and_then(|v| v.parse::<u16>().ok())
        .filter(|&p| p > 0)
        .unwrap_or(default)
}

fn spider_home() -> PathBuf {
    if let Ok(h) = std::env::var("SPIDER_HOME") {
        return PathBuf::from(h);
    }
    if let Ok(home) = std::env::var("HOME").or_else(|_| std::env::var("USERPROFILE")) {
        return PathBuf::from(home).join(".spider");
    }
    PathBuf::from(".spider")
}

fn read_spider_token() -> String {
    std::fs::read_to_string(spider_home().join("token"))
        .map(|s| s.trim().to_string())
        .unwrap_or_default()
}

fn api_request(api_port: u16, method: &str, path: &str, body: Option<&str>) -> Option<String> {
    let mut stream = TcpStream::connect((API_HOST, api_port)).ok()?;
    let _ = stream.set_read_timeout(Some(Duration::from_secs(3)));
    let _ = stream.set_write_timeout(Some(Duration::from_secs(3)));
    let token = read_spider_token();
    let payload = body.unwrap_or("");
    let req = format!(
        "{method} {path} HTTP/1.1\r\nHost: {API_HOST}:{api_port}\r\nAuthorization: Bearer {token}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{payload}",
        payload.len()
    );
    stream.write_all(req.as_bytes()).ok()?;
    let mut resp = String::new();
    let _ = stream.read_to_string(&mut resp);
    Some(resp)
}

fn api_is_ready(api_port: u16) -> bool {
    TcpStream::connect((API_HOST, api_port)).is_ok()
}

fn find_project_venv_python() -> Option<PathBuf> {
    let rel = if cfg!(target_os = "windows") {
        ".venv/Scripts/python.exe"
    } else {
        ".venv/bin/python"
    };
    if let Ok(dir) = std::env::var("SPIDER_PROJECT_DIR") {
        let p = PathBuf::from(dir).join(rel);
        if p.exists() {
            return Some(p);
        }
    }
    if let Ok(exe) = std::env::current_exe() {
        let mut cur = exe.parent().map(|p| p.to_path_buf());
        for _ in 0..16 {
            if let Some(dir) = cur {
                let candidate = dir.join(rel);
                if candidate.exists() {
                    return Some(candidate);
                }
                cur = dir.parent().map(|p| p.to_path_buf());
            } else {
                break;
            }
        }
    }
    if let Ok(cwd) = std::env::current_dir() {
        for base in [cwd.clone(), cwd.parent().unwrap_or(&cwd).to_path_buf()] {
            let candidate = base.join(rel);
            if candidate.exists() {
                return Some(candidate);
            }
        }
    }
    None
}

fn spawn_cmd(program: impl AsRef<std::ffi::OsStr>, args: &[&str]) -> Option<Child> {
    let mut cmd = Command::new(program);
    cmd.args(args)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    #[cfg(target_os = "windows")]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    cmd.spawn().ok()
}

fn spawn_daemon(proxy_port: u16, api_port: u16) -> Option<Child> {
    let port_s = proxy_port.to_string();
    let api_s = api_port.to_string();
    // Out-of-the-box mobile capture: default to 0.0.0.0 unless user explicitly toggled LAN off (persisted in settings.json)
    // or overrode SPIDER_LISTEN_HOST.
    let explicit_host = std::env::var("SPIDER_LISTEN_HOST").ok().filter(|s| !s.is_empty());
    let mut daemon_args: Vec<String> = vec![
        "--port".to_string(),
        port_s.clone(),
        "--api-port".to_string(),
        api_s.clone(),
    ];
    if let Some(ref h) = explicit_host {
        daemon_args.push("--listen-host".to_string());
        daemon_args.push(h.clone());
    } else {
        daemon_args.push("--default-listen-host".to_string());
        daemon_args.push("0.0.0.0".to_string());
    }
    let daemon_arg_refs: Vec<&str> = daemon_args.iter().map(String::as_str).collect();

    // 1. Packaged Tauri sidecar next to executable (for standalone release builds)
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            let sidecar_name = if cfg!(target_os = "windows") {
                "spider-daemon.exe"
            } else {
                "spider-daemon"
            };
            let sidecar = dir.join(sidecar_name);
            if sidecar.exists() {
                if let Some(c) = spawn_cmd(sidecar, &daemon_arg_refs) {
                    return Some(c);
                }
            }
        }
    }

    // 2. Local project .venv Python (dev fallback)
    if let Some(py) = find_project_venv_python() {
        let mut args = vec!["-m", "spider.daemon.main"];
        args.extend_from_slice(&daemon_arg_refs);
        if let Some(c) = spawn_cmd(py, &args) {
            return Some(c);
        }
    }

    // 3. Fallback to global `spider` CLI on PATH
    let cli_host = explicit_host.as_deref().unwrap_or("0.0.0.0");
    spawn_cmd(
        "spider",
        &[
            "start",
            "--foreground",
            "--listen-host",
            cli_host,
            "--port",
            &port_s,
            "--ui-port",
            &api_s,
        ],
    )
}

fn disable_sysproxy_safety_net(proxy_port: u16) {
    let port_marker = format!(":{proxy_port}");
    #[cfg(target_os = "macos")]
    {
        if let Ok(out) = Command::new("networksetup")
            .arg("-listallnetworkservices")
            .output()
        {
            let text = String::from_utf8_lossy(&out.stdout);
            for line in text.lines().skip(1) {
                let svc = line.trim();
                if svc.is_empty() || svc.starts_with('*') {
                    continue;
                }
                // Only disable services that currently point to Spider's port
                let cur = Command::new("networksetup")
                    .args(["-getwebproxy", svc])
                    .output()
                    .ok()
                    .map(|o| String::from_utf8_lossy(&o.stdout).into_owned())
                    .unwrap_or_default();
                if cur.contains("Enabled: Yes") && cur.contains(&format!("Port: {proxy_port}")) {
                    let _ = Command::new("networksetup")
                        .args(["-setwebproxystate", svc, "off"])
                        .status();
                    let _ = Command::new("networksetup")
                        .args(["-setsecurewebproxystate", svc, "off"])
                        .status();
                }
            }
        }
        let _ = port_marker;
    }
    #[cfg(target_os = "windows")]
    {
        let reg_key = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Internet Settings";
        let cur = Command::new("reg")
            .args(["query", reg_key, "/v", "ProxyServer"])
            .output()
            .ok()
            .map(|o| String::from_utf8_lossy(&o.stdout).into_owned())
            .unwrap_or_default();
        if cur.contains(&port_marker) {
            let _ = Command::new("reg")
                .args([
                    "add",
                    reg_key,
                    "/v",
                    "ProxyEnable",
                    "/t",
                    "REG_DWORD",
                    "/d",
                    "0",
                    "/f",
                ])
                .status();
        }
    }
}

fn cleanup(state: &DaemonState) {
    let owned = state.owned_daemon.lock().map(|g| *g).unwrap_or(false);
    if !owned {
        return;
    }
    if let Ok(mut guard) = state.child.lock() {
        if let Some(mut child) = guard.take() {
            // Request graceful shutdown via control API so SQLite & PID files clean up cleanly
            let _ = api_request(state.api_port, "POST", "/api/v1/shutdown", Some("{}"));
            let deadline = Instant::now() + Duration::from_secs(3);
            let mut exited = false;
            while Instant::now() < deadline {
                if let Ok(Some(_)) = child.try_wait() {
                    exited = true;
                    break;
                }
                thread::sleep(Duration::from_millis(80));
            }
            if !exited {
                let _ = child.kill();
                let _ = child.wait();
            }
        }
    }
    disable_sysproxy_safety_net(state.proxy_port);
}

fn eval_ui(app: &tauri::AppHandle, js: &str) {
    if let Some(win) = app.get_webview_window("main") {
        let _ = win.eval(js);
    }
}

fn build_app_menu(app: &tauri::App) -> tauri::Result<Menu<tauri::Wry>> {
    // Standard Spider / App menu
    let settings_i = MenuItem::with_id(app, "m_settings", "Settings...", true, Some("CmdOrCtrl+,"))?;
    let phone_i = MenuItem::with_id(app, "m_phone", "Connect Phone & CA Cert...", true, None::<&str>)?;
    let quit_i = MenuItem::with_id(app, "m_quit", "Quit Spider", true, Some("CmdOrCtrl+Q"))?;
    let app_sub = Submenu::with_items(
        app,
        "Spider",
        true,
        &[
            &PredefinedMenuItem::about(app, None, None)?,
            &PredefinedMenuItem::separator(app)?,
            &settings_i,
            &phone_i,
            &PredefinedMenuItem::separator(app)?,
            &PredefinedMenuItem::hide(app, None)?,
            &PredefinedMenuItem::hide_others(app, None)?,
            &PredefinedMenuItem::separator(app)?,
            &quit_i,
        ],
    )?;

    // Standard Edit menu so Cmd+C / Cmd+V / Cmd+A work cleanly in inputs
    let edit_sub = Submenu::with_items(
        app,
        "Edit",
        true,
        &[
            &PredefinedMenuItem::undo(app, None)?,
            &PredefinedMenuItem::redo(app, None)?,
            &PredefinedMenuItem::separator(app)?,
            &PredefinedMenuItem::cut(app, None)?,
            &PredefinedMenuItem::copy(app, None)?,
            &PredefinedMenuItem::paste(app, None)?,
            &PredefinedMenuItem::select_all(app, None)?,
        ],
    )?;

    // Proxy menu (moves global controls off the sidebar into native macOS top bar!)
    let rec_i = MenuItem::with_id(app, "m_rec", "Toggle Recording", true, Some("CmdOrCtrl+Shift+R"))?;
    let nocache_i = MenuItem::with_id(app, "m_nocache", "Toggle No Caching", true, None::<&str>)?;
    let lan_i = MenuItem::with_id(app, "m_lan", "Toggle LAN Access (Phone)", true, None::<&str>)?;
    let sys_i = MenuItem::with_id(app, "m_sysproxy", "Toggle System Proxy", true, None::<&str>)?;
    let compose_i = MenuItem::with_id(app, "m_compose", "Compose New Request...", true, Some("CmdOrCtrl+Shift+N"))?;
    let copy_p_i = MenuItem::with_id(app, "m_copy_proxy", "Copy Proxy Address", true, None::<&str>)?;
    let clear_f_i = MenuItem::with_id(app, "m_clear_flows", "Clear Captured Requests", true, Some("CmdOrCtrl+Backspace"))?;
    let proxy_sub = Submenu::with_items(
        app,
        "Proxy",
        true,
        &[
            &rec_i,
            &nocache_i,
            &lan_i,
            &sys_i,
            &PredefinedMenuItem::separator(app)?,
            &compose_i,
            &copy_p_i,
            &clear_f_i,
        ],
    )?;

    // Rules & Tools menu
    let new_rule_i = MenuItem::with_id(app, "m_new_rule", "New Mock Rule...", true, Some("CmdOrCtrl+N"))?;
    let bp_i = MenuItem::with_id(app, "m_breakpoints", "Breakpoints...", true, None::<&str>)?;
    let scripts_i = MenuItem::with_id(app, "m_scripts", "Python Scripts...", true, None::<&str>)?;
    let disable_mocks_i = MenuItem::with_id(app, "m_disable_mocks", "Disable All Mocks", true, None::<&str>)?;
    let rules_sub = Submenu::with_items(
        app,
        "Tools",
        true,
        &[
            &new_rule_i,
            &bp_i,
            &scripts_i,
            &PredefinedMenuItem::separator(app)?,
            &disable_mocks_i,
        ],
    )?;

    // View menu
    let cmd_i = MenuItem::with_id(app, "m_cmd", "Command Palette...", true, Some("CmdOrCtrl+K"))?;
    let sidebar_i = MenuItem::with_id(app, "m_sidebar", "Toggle Sidebar", true, Some("CmdOrCtrl+B"))?;
    let layout_i = MenuItem::with_id(app, "m_layout", "Toggle Split / Stacked Layout", true, None::<&str>)?;
    let theme_i = MenuItem::with_id(app, "m_theme", "Toggle Light / Dark Theme", true, Some("CmdOrCtrl+Shift+L"))?;
    let view_sub = Submenu::with_items(app, "View", true, &[&cmd_i, &PredefinedMenuItem::separator(app)?, &sidebar_i, &layout_i, &theme_i])?;

    Menu::with_items(app, &[&app_sub, &edit_sub, &proxy_sub, &rules_sub, &view_sub])
}

fn show_main(app: &tauri::AppHandle) {
    if let Some(win) = app.get_webview_window("main") {
        let _ = win.show();
        let _ = win.unminimize();
        let _ = win.set_focus();
    }
}

fn main() {
    let api_port = env_port("SPIDER_API_PORT", DEFAULT_API_PORT);
    let proxy_port = env_port("SPIDER_PROXY_PORT", DEFAULT_PROXY_PORT);

    let app = tauri::Builder::default()
        .manage(DaemonState {
            child: Mutex::new(None),
            owned_daemon: Mutex::new(false),
            api_port,
            proxy_port,
        })
        .setup(move |app| {
            // Start Spider daemon if not already running
            if !api_is_ready(api_port) {
                if let Some(child) = spawn_daemon(proxy_port, api_port) {
                    let st = app.state::<DaemonState>();
                    if let Ok(mut guard) = st.child.lock() {
                        *guard = Some(child);
                    }
                    if let Ok(mut owned) = st.owned_daemon.lock() {
                        *owned = true;
                    };
                }
            }

            // Native macOS / desktop top Menu Bar
            if let Ok(app_menu) = build_app_menu(app) {
                let _ = app.set_menu(app_menu);
            }
            app.on_menu_event(move |app, event| match event.id.as_ref() {
                "m_settings" => {
                    show_main(app);
                    eval_ui(app, "window.__spiderMenu?.openSettings()");
                }
                "m_phone" => {
                    show_main(app);
                    eval_ui(app, "window.__spiderMenu?.openPhone()");
                }
                "m_rec" => eval_ui(app, "window.__spiderMenu?.toggleRecording()"),
                "m_nocache" => eval_ui(app, "window.__spiderMenu?.toggleNoCache()"),
                "m_lan" => eval_ui(app, "window.__spiderMenu?.toggleLan()"),
                "m_sysproxy" => eval_ui(app, "window.__spiderMenu?.toggleSysproxy()"),
                "m_compose" => {
                    show_main(app);
                    eval_ui(app, "window.__spiderMenu?.openCompose()");
                }
                "m_copy_proxy" => eval_ui(app, "window.__spiderMenu?.copyProxy()"),
                "m_clear_flows" => eval_ui(app, "window.__spiderMenu?.clearFlows()"),
                "m_new_rule" => {
                    show_main(app);
                    eval_ui(app, "window.__spiderMenu?.newRule()");
                }
                "m_breakpoints" => {
                    show_main(app);
                    eval_ui(app, "window.__spiderMenu?.openBreakpoints()");
                }
                "m_scripts" => {
                    show_main(app);
                    eval_ui(app, "window.__spiderMenu?.openScripts()");
                }
                "m_disable_mocks" => {
                    thread::spawn(move || {
                        let _ = api_request(api_port, "DELETE", "/api/v1/rules?disable_only=1", None);
                    });
                }
                "m_cmd" => {
                    show_main(app);
                    eval_ui(app, "window.__spiderMenu?.openCommandPalette()");
                }
                "m_sidebar" => eval_ui(app, "window.__spiderMenu?.toggleSidebar()"),
                "m_layout" => eval_ui(app, "window.__spiderMenu?.toggleLayout()"),
                "m_theme" => eval_ui(app, "window.__spiderMenu?.toggleTheme()"),
                "m_quit" => {
                    cleanup(&app.state::<DaemonState>());
                    app.exit(0);
                }
                _ => {}
            });

            // System tray menu with quick actions
            let open_i = MenuItem::with_id(app, "open", "Open Spider", true, None::<&str>)?;
            let sep1 = PredefinedMenuItem::separator(app)?;
            let sysproxy_on_i = MenuItem::with_id(app, "sysproxy_on", "System Proxy: ON", true, None::<&str>)?;
            let sysproxy_off_i = MenuItem::with_id(app, "sysproxy_off", "System Proxy: OFF", true, None::<&str>)?;
            let disable_mocks_i = MenuItem::with_id(app, "disable_mocks", "Disable All Mocks", true, None::<&str>)?;
            let sep2 = PredefinedMenuItem::separator(app)?;
            let quit_i = MenuItem::with_id(app, "quit", "Quit Spider", true, None::<&str>)?;
            let menu = Menu::with_items(
                app,
                &[
                    &open_i,
                    &sep1,
                    &sysproxy_on_i,
                    &sysproxy_off_i,
                    &disable_mocks_i,
                    &sep2,
                    &quit_i,
                ],
            )?;

            let mut tray_builder = TrayIconBuilder::new()
                .menu(&menu)
                .tooltip(format!("Spider — Proxy :{proxy_port} / UI :{api_port}"))
                .on_menu_event(move |app, event| match event.id.as_ref() {
                    "open" => show_main(app),
                    "sysproxy_on" => {
                        thread::spawn(move || {
                            let _ = api_request(api_port, "POST", "/api/v1/setup/sysproxy", Some(r#"{"enabled":true}"#));
                        });
                    }
                    "sysproxy_off" => {
                        thread::spawn(move || {
                            let _ = api_request(api_port, "POST", "/api/v1/setup/sysproxy", Some(r#"{"enabled":false}"#));
                        });
                    }
                    "disable_mocks" => {
                        thread::spawn(move || {
                            let _ = api_request(api_port, "DELETE", "/api/v1/rules?disable_only=1", None);
                        });
                    }
                    "quit" => {
                        cleanup(&app.state::<DaemonState>());
                        app.exit(0);
                    }
                    _ => {}
                })
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    } = event
                    {
                        show_main(tray.app_handle());
                    }
                });
            if let Some(icon) = app.default_window_icon() {
                tray_builder = tray_builder.icon(icon.clone());
            }
            let _tray = tray_builder.build(app)?;

            // Wait until Spider control server is ready, then navigate main window to Web UI
            let handle = app.handle().clone();
            thread::spawn(move || {
                let deadline = Instant::now() + Duration::from_secs(15);
                while Instant::now() < deadline {
                    if api_is_ready(api_port) {
                        break;
                    }
                    thread::sleep(Duration::from_millis(150));
                }
                if let Some(win) = handle.get_webview_window("main") {
                    if let Ok(url) = Url::parse(&format!("http://{API_HOST}:{api_port}/")) {
                        let _ = win.navigate(url);
                    }
                }
            });

            Ok(())
        })
        .on_window_event(|window, event| {
            // Hide to tray instead of quitting when clicking the close button
            if let WindowEvent::CloseRequested { api, .. } = event {
                let _ = window.hide();
                api.prevent_close();
            }
        })
        .build(tauri::generate_context!())
        .expect("error while building Spider Desktop");

    app.run(|app_handle, event| {
        if let RunEvent::ExitRequested { .. } | RunEvent::Exit = event {
            cleanup(&app_handle.state::<DaemonState>());
        }
    });
}
