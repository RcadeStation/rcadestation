//! RcadeStation desktop app.
//!
//! One window that shows your own RcadeStation server (the same site as in a
//! browser), plus a small bridge, window.rcadeDesktop, that the site uses to
//! hand a game to a native emulator on this PC. rcadestation://play links from
//! any browser do the same. The app's own pages (ui/) are the first-run
//! "connect to your server" page and Settings.

#[cfg(target_os = "linux")]
mod padmap;
mod config;
mod vdisk;
mod embed;
mod engine;
mod shader;
#[cfg(windows)]
mod wingl;
mod emulators;
mod net;
mod pad;
mod play;
mod discord;
mod ps3cache;
mod tree;
mod sdlpads;
mod foldersave;
mod xboxdisk;
mod update;
mod emuopts;
mod remap;
#[cfg(target_os = "linux")]
mod rtc;
#[cfg(any(target_os = "linux", windows))]
mod hoststream;
#[cfg(target_os = "linux")]
mod vpad;
#[cfg(windows)]
mod vpad_win;
mod xlink;
mod adhoc;
mod kwin;

use config::{origin_of, Config};
use std::sync::Mutex;
use tauri::{ipc::CapabilityBuilder, AppHandle, Manager, WebviewUrl, WebviewWindow, WebviewWindowBuilder};
use tauri_plugin_deep_link::DeepLinkExt;
use tauri_plugin_opener::OpenerExt;

/// Desktop-only systems this version can run (the site greys out the rest).
const SYSTEMS: &[&str] = &["ps2", "ps3", "gc", "wii", "wiiu", "dc", "xbox", "switch"];

/// The commands the server's pages may call (granted to its origin only).
const SERVER_PERMISSIONS: &[&str] = &[
    "allow-play", "allow-play-status", "allow-update-check", "allow-update-install", "allow-update-status", "allow-toggle-fullscreen", "allow-is-fullscreen", "allow-quit-app", "allow-has-token", "allow-set-token", "allow-open-settings", "allow-app-info",
    "allow-change-server", "allow-overlay-info", "allow-overlay-action", "allow-overlay-set", "allow-overlay-favorite", "allow-overlay-controls", "allow-overlay-game",
    "allow-engine-can", "allow-engine-start", "allow-engine-stop", "allow-engine-input", "allow-page-note", "allow-pad-feed", "allow-engine-pads", "allow-engine-key", "allow-engine-layout", "allow-engine-pause",
    "allow-engine-status", "allow-engine-call", "allow-engine-load-state", "allow-engine-option", "allow-engine-shader", "allow-engine-volume",
    "allow-engine-speed", "allow-engine-screenshot", "allow-engine-rom-tail", "allow-engine-step",
    "allow-rtc-new", "allow-rtc-channel", "allow-rtc-describe", "allow-rtc-remote", "allow-rtc-candidate", "allow-rtc-send",
    "allow-rtc-close-channel", "allow-rtc-close", "allow-rtc-rtt",
];

struct AppState {
    cfg: Mutex<Config>,
    play: play::Shared,
    /// server origins already granted the bridge permissions
    granted: Mutex<Vec<String>>,
    /// a game an rcadestation:// link asked for before the app was signed in
    pending: Mutex<Option<u64>>,
    /// the Guide menu is open over a paused game
    overlay: Mutex<bool>,
    /// an option was changed in the Guide menu that the emulator reads only at a start
    restart_needed: Mutex<bool>,
    /// servers asked whether they serve the Guide menu page
    menu_servers: Mutex<std::collections::HashMap<String, bool>>,
    /// the game the built-in engine runs, if any
    engine: Mutex<Option<std::sync::Arc<engine::Shared>>>,
}

fn state(app: &AppHandle) -> tauri::State<'_, AppState> {
    app.state::<AppState>()
}

fn platform() -> &'static str {
    if cfg!(windows) { "windows" } else if cfg!(target_os = "macos") { "macos" } else { "linux" }
}

/// The script every page gets before its own: window.rcadeDesktop on web pages.
/// (Only the configured server's pages may use it: see grant_server.)
fn bridge_js(cfg: &Config) -> String {
    include_str!("../../ui/bridge.js")
        .replace("__VERSION__", &serde_json::to_string(env!("CARGO_PKG_VERSION")).unwrap())
        .replace("__PLATFORM__", &serde_json::to_string(platform()).unwrap())
        .replace("__SYSTEMS__", &serde_json::to_string(SYSTEMS).unwrap())
        .replace("__NATIVE__", if cfg.native_everything { "true" } else { "false" })
}

/// Let the server's pages call the bridge commands (and only those).
fn grant_server(app: &AppHandle, origin: &str) {
    let st = state(app);
    let mut g = st.granted.lock().unwrap();
    if g.iter().any(|o| o == origin) {
        return;
    }
    let mut cap = CapabilityBuilder::new(format!("server-{}", g.len())).remote(format!("{origin}/*")).window("main").window("overlay");
    for p in SERVER_PERMISSIONS {
        cap = cap.permission(*p);
    }
    match app.add_capability(cap) {
        Ok(()) => g.push(origin.to_string()),
        Err(e) => eprintln!("couldn't grant {origin}: {e}"),
    }
}

/// Is this page the configured server (or one of the app's own pages)?
fn is_app_page(u: &url::Url) -> bool {
    matches!(u.scheme(), "tauri") || matches!(u.host_str(), Some("tauri.localhost"))
}

fn origin_ok(app: &AppHandle, u: &url::Url) -> bool {
    let st = state(app);
    let mut cfg = st.cfg.lock().unwrap();
    let here = u.origin().ascii_serialization();
    if cfg.server.as_deref() == Some(here.as_str()) {
        return true;
    }
    // the server moved itself from http to https (Cloudflare and most proxies do):
    // follow it, and remember the https address (and its sign-in) from now on
    let upgraded = u.scheme() == "https"
        && cfg.server.as_deref().and_then(|s| url::Url::parse(s).ok()).is_some_and(|s| {
            s.scheme() == "http" && s.host_str() == u.host_str() && u.port().is_none() && s.port().is_none()
        });
    if upgraded {
        let old = cfg.server.replace(here.clone()).unwrap_or_default();
        if let Some(t) = cfg.tokens.remove(&old) {
            cfg.tokens.insert(here.clone(), t);
        }
        let _ = cfg.save();
        drop(cfg);
        grant_server(app, &here);
        return true;
    }
    false
}

fn build_main(app: &AppHandle) -> tauri::Result<WebviewWindow> {
    let cfg = state(app).cfg.lock().unwrap().clone();
    let url = match cfg.server.as_deref().and_then(|s| s.parse().ok()) {
        Some(u) => {
            grant_server(app, cfg.server.as_deref().unwrap());
            WebviewUrl::External(u)
        }
        None => WebviewUrl::App("index.html".into()),
    };
    let handle = app.clone();
    let b = WebviewWindowBuilder::new(app, "main", url)
        .title("RcadeStation")
        .inner_size(1360.0, 860.0)
        .min_inner_size(720.0, 480.0)
        .visible(false)          // shown once it's on the main monitor
        .initialization_script(&bridge_js(&cfg))
        // the window only shows the server and the app's own pages; other links open in the browser
        .on_navigation(move |u| {
            if is_app_page(u) || origin_ok(&handle, u) || u.scheme() == "about" || u.scheme() == "data" || u.scheme() == "blob" {
                return true;
            }
            let _ = handle.opener().open_url(u.as_str(), None::<&str>);
            false
        })
        ;
    // (an automated test's own web data: cookies, storage)
    let b = match config::test_home() {
        Some(h) => b.data_directory(h.join("webview")),
        None => b,
    };
    let w = b.build()?;
    // (GTK has its display now: the browser and other programs the app opens stay native)
    #[cfg(target_os = "linux")]
    if std::env::var_os("RCADE_SET_GDK").is_some() {
        unsafe { std::env::remove_var("GDK_BACKEND") };
    }
    on_main_monitor(&w);
    if cfg.app_fullscreen {
        let _ = w.set_fullscreen(true);
    }
    let _ = w.show();
    // (KWin places a window itself as it appears: moved again once it's up)
    if !cfg.app_fullscreen {
        // (maximized on the main monitor; full screen is the player's choice)
        on_main_monitor(&w);
        let _ = w.maximize();
    } else if let Ok(Some(m)) = w.primary_monitor() {
        let _ = w.set_fullscreen(false);
        let _ = w.set_position(*m.position());
        let _ = w.set_fullscreen(true);
    }
    let _ = w.set_focus();
    attach_game_layer(app, &w);
    Ok(w)
}

/// The window centered on the main monitor (as games open), whichever screen it was started from.
fn on_main_monitor(w: &WebviewWindow) {
    let Ok(Some(m)) = w.primary_monitor() else { return };
    let (mp, ms) = (m.position(), m.size());
    // (0 x 0 until it's drawn: then the size it's made at)
    let size = w.outer_size().ok().filter(|s| s.width > 0)
        .unwrap_or_else(|| tauri::PhysicalSize::new((1360.0 * m.scale_factor()) as u32, (860.0 * m.scale_factor()) as u32));
    let x = mp.x + (ms.width as i32 - size.width as i32).max(0) / 2;
    let y = mp.y + (ms.height as i32 - size.height as i32).max(0) / 2;
    let _ = w.set_position(tauri::PhysicalPosition::new(x, y));
}

/// The game layer under the web page: the built-in engine's game shows there,
/// where the player page leaves its game area see-through.
fn attach_game_layer(app: &AppHandle, w: &WebviewWindow) {
    if std::env::var_os("RCADE_SPIKE").is_some() || std::env::args().any(|a| a == "--embed-test") {
        return; // (the test builds attach their own)
    }
    #[cfg(target_os = "linux")]
    {
        let h = app.clone();
        let _ = w.with_webview(move |pw| {
            let h2 = h.clone();
            let snap = if cfg!(debug_assertions) { std::env::var("RCADE_TEST_SNAPSHOT").ok() } else { None };
            embed::linux::attach(pw.inner(), snap, std::rc::Rc::new(move || h2.state::<AppState>().engine.lock().unwrap().clone()), false);
            // (moved into the game layer's container, the page has no keyboard focus until a
            // click, and the page reads controllers only while it has it)
            use gtk::prelude::WidgetExt;
            pw.inner().grab_focus();
        });
        // and each time the window comes to the front (an update's restart, Alt+Tab)
        let w2 = w.clone();
        w.on_window_event(move |e| {
            if let tauri::WindowEvent::Focused(true) = e {
                let _ = w2.with_webview(|pw| {
                    use gtk::prelude::WidgetExt;
                    if !pw.inner().has_focus() {
                        pw.inner().grab_focus();
                    }
                });
            }
        });
    }
    #[cfg(windows)]
    {
        let _ = w.with_webview(|pw| embed::win::transparent_webview(&pw.controller()));
        if let Ok(hwnd) = w.hwnd() {
            let h = app.clone();
            embed::win::attach_layer(hwnd.0 as isize, move || h.state::<AppState>().engine.lock().unwrap().clone(), |_| {});
        }
    }
}

/// The main window's handle, to own a Windows question box (so it comes in front of the
/// app, full screen or not, rather than behind it).
#[cfg(windows)]
pub fn owner_hwnd() -> *mut core::ffi::c_void {
    APP.get().and_then(main_window).and_then(|w| w.hwnd().ok()).map(|h| h.0 as *mut core::ffi::c_void).unwrap_or(std::ptr::null_mut())
}

fn main_window(app: &AppHandle) -> Option<WebviewWindow> {
    app.get_webview_window("main")
}

/// The app's own first page, as the window's address.
fn app_page(page: &str) -> url::Url {
    let base = if cfg!(windows) { "http://tauri.localhost/" } else { "tauri://localhost/" };
    url::Url::parse(base).unwrap().join(page).unwrap()
}

/// Show the configured server in the main window (or the connect page without one).
fn reload_main(app: &AppHandle) {
    let server = state(app).cfg.lock().unwrap().server.clone();
    let Some(w) = main_window(app) else {
        let _ = build_main(app);
        return;
    };
    let target = match server.as_deref().and_then(|s| url::Url::parse(s).ok()) {
        Some(u) => {
            grant_server(app, server.as_deref().unwrap());
            u
        }
        None => app_page("index.html"),
    };
    let _ = w.navigate(target);
}

/// The page calling a command, as an origin; commands from the server check it.
fn caller_origin(w: &tauri::Webview) -> Option<String> {
    w.url().ok().map(|u| u.origin().ascii_serialization())
}

// ------------------------------------------------------------------ commands for the server's pages

#[tauri::command]
fn app_info(app: AppHandle) -> serde_json::Value {
    let cfg = state(&app).cfg.lock().unwrap().clone();
    let pending = state(&app).pending.lock().unwrap().take();
    serde_json::json!({
        "version": env!("CARGO_PKG_VERSION"), "platform": platform(), "server": cfg.server,
        "native": cfg.native_everything, "systems": SYSTEMS, "pending": pending,
    })
}

/// Whether the server this page came from has a newer app for this PC.
#[tauri::command]
async fn update_check(app: AppHandle, webview: tauri::Webview) -> Result<Option<update::Offer>, String> {
    let o = caller_origin(&webview).ok_or("no page")?;
    let token = state(&app).cfg.lock().unwrap().token_for(&o).map(|t| t.token.clone());
    let Some(token) = token else { return Ok(None) };
    update::check(&o, &token).await
}

/// Installs the offered update and closes this app (the new version starts by itself).
#[tauri::command]
async fn update_install(app: AppHandle, webview: tauri::Webview) -> Result<(), String> {
    let o = caller_origin(&webview).ok_or("no page")?;
    let token = state(&app).cfg.lock().unwrap().token_for(&o).map(|t| t.token.clone()).ok_or("Sign in again first.")?;
    if state(&app).play.status.lock().unwrap().busy {
        return Err("Close the game first, then update.".into());
    }
    update::install(&token).await?;
    let a = app.clone();
    tokio::spawn(async move {
        tokio::time::sleep(std::time::Duration::from_millis(300)).await;
        a.exit(0);
    });
    Ok(())
}

#[tauri::command]
fn update_status() -> serde_json::Value {
    let s = update::STATE.lock().unwrap().clone();
    serde_json::json!({ "stage": s.0, "done": s.1, "total": s.2 })
}

#[tauri::command]
fn has_token(app: AppHandle, webview: tauri::Webview) -> Option<String> {
    let o = caller_origin(&webview)?;
    let st = state(&app);
    let cfg = st.cfg.lock().unwrap();
    cfg.token_for(&o).map(|t| t.user.clone())
}

/// The site hands over a desktop token it just asked its server for.
#[tauri::command]
fn set_token(app: AppHandle, webview: tauri::Webview, token: String, user: String) -> Result<(), String> {
    let o = caller_origin(&webview).ok_or("no page")?;
    let st = state(&app);
    let mut cfg = st.cfg.lock().unwrap();
    if cfg.server.as_deref() != Some(o.as_str()) {
        return Err("Only the app's own server can sign it in".into());
    }
    cfg.tokens.insert(o, config::Token { token, user });
    cfg.save()
}

#[tauri::command]
fn play(app: AppHandle, webview: tauri::Webview, req: play::PlayRequest) -> Result<(), String> {
    // a page may only start games from its own server (deep links come in through on_open_url)
    if !webview.url().map(|u| is_app_page(&u)).unwrap_or(false) && caller_origin(&webview).as_deref() != Some(req.server.trim_end_matches('/')) {
        return Err("That game is on another server".into());
    }
    start_play(&app, req)
}

fn start_play(app: &AppHandle, req: play::PlayRequest) -> Result<(), String> {
    let st = state(app);
    if st.play.status.lock().unwrap().busy {
        return Err(format!("{} is still running. Quit it first.", st.play.status.lock().unwrap().title));
    }
    let cfg = st.cfg.lock().unwrap().clone();
    let sh = st.play.clone();
    let h = app.clone();
    tauri::async_runtime::spawn(async move {
        let server = req.server.trim_end_matches('/').to_string();
        if let Err(e) = play::play(cfg, req, sh).await {
            eprintln!("play: {e}");
            if e == play::SIGN_IN_AGAIN {
                // forget the refused sign-in (another account's, or signed out since): the page
                // gets a new one and presses Play again (bridge.js watch)
                let st = state(&h);
                let mut c = st.cfg.lock().unwrap();
                c.tokens.remove(&server);
                let _ = c.save();
                crate::config::log("play: the server refused the app's sign-in: signing in again");
            }
        }
        // the game ended (or its emulator closed) with the menu still open
        close_overlay(&h);
    });
    Ok(())
}

// ------------------------------------------------------------------ the Guide menu over a running game

/// A controller press while a game runs: Guide opens or closes the menu, the rest moves through it.
fn on_pad(app: &AppHandle, p: pad::Pad) {
    let st = state(app);
    // a game in the built-in engine: the player page's menu, as the Guide button does in a
    // browser (on Windows the page can't see that button; on Linux it can, so not twice)
    let engine_game = st.engine.lock().unwrap().as_ref().is_some_and(|g| g.running.load(std::sync::atomic::Ordering::SeqCst));
    if engine_game {
        if cfg!(windows) && matches!(p, pad::Pad::Guide) {
            if let Some(w) = main_window(app) {
                let _ = w.eval("window.dispatchEvent(new CustomEvent('rcade:guide'))");
            }
        }
        return;
    }
    if st.play.running.lock().unwrap().is_none() {
        return;
    }
    let open = *st.overlay.lock().unwrap();
    if !open && matches!(p, pad::Pad::Accept | pad::Pad::Back) && play::skip_boot_anim() {
        return;
    }
    match (p, open) {
        (pad::Pad::Guide, false) => open_overlay(app),
        (pad::Pad::Guide, true) => close_overlay(app),
        (_, true) => {
            if let Some(w) = app.get_webview_window("overlay") {
                let _ = w.eval(&format!("window.rcadePad && rcadePad({:?})", p.name()));
            }
        }
        _ => {}
    }
}

fn open_overlay(app: &AppHandle) {
    let st = state(app);
    let Some(run) = st.play.running.lock().unwrap().clone() else { return };
    {
        let mut o = st.overlay.lock().unwrap();
        if *o {
            return;
        }
        *o = true;
    }
    pad::pause(run.pid, true);
    eprintln!("guide menu: open, {} paused", run.emu_name);
    let h = app.clone();
    // windows are made on the main thread
    let _ = app.run_on_main_thread(move || {
        if let Some(w) = h.get_webview_window("overlay") {
            let _ = w.close();
        }
        let url = menu_page(&h, &run).map(WebviewUrl::External).unwrap_or_else(|| WebviewUrl::App("overlay.html".into()));
        let b = WebviewWindowBuilder::new(&h, "overlay", url)
            .title(MENU_TITLE)
            .decorations(false)
            .transparent(true)
            .always_on_top(true)
            .visible(false)
            .skip_taskbar(true)
            .focused(true)
            ;
        // (an automated test's own web data, as the main window's: the same sign-in)
        let b = match config::test_home() {
            Some(home) => b.data_directory(home.join("webview")),
            None => b,
        };
        let w = b.build();
        if let Ok(w) = w {
            // (over the game: the main window's monitor, else the main one)
            let m = h.get_webview_window("main").and_then(|mw| mw.current_monitor().ok().flatten())
                .or_else(|| w.primary_monitor().ok().flatten());
            if let Some(m) = m {
                let _ = w.set_position(*m.position());
            }
            let _ = w.set_fullscreen(true);
            let _ = w.show();
            let _ = w.set_focus();
            // (KDE: in front of a full-screen emulator, once the window is on screen)
            let game = run.pid;
            std::thread::spawn(move || {
                let under = kwin::group_pids(game);
                for ms in [150, 600] {
                    std::thread::sleep(std::time::Duration::from_millis(ms));
                    kwin::bring_forward(MENU_TITLE, &under);
                }
            });
        }
    });
}

/// The Guide menu's and the loading curtain's window titles (kwin.rs finds them by these).
const MENU_TITLE: &str = "RcadeStation menu";
pub const CURTAIN_TITLE: &str = "RcadeStation loading";

/// The app, for what runs outside a command (play.rs: the loading curtain)
pub static APP: std::sync::OnceLock<AppHandle> = std::sync::OnceLock::new();

/// A curtain over an outside emulator while it loads (ui/curtain.html): the game's cover, its
/// name and a moving bar, full screen on the main window's monitor, above everything, so the
/// player never sees the emulator's own empty window (Eden's is black for seconds). It takes
/// no focus: the emulator below has it. `data`: title, system, status, cover and bg (data: URLs).
pub fn curtain_show(data: serde_json::Value) {
    let Some(h) = APP.get().cloned() else { return };
    let h2 = h.clone();
    let _ = h.run_on_main_thread(move || {
        if let Some(w) = h2.get_webview_window("curtain") {
            let _ = w.close();
        }
        let init = format!("window.__CURTAIN = {data};");
        let b = WebviewWindowBuilder::new(&h2, "curtain", WebviewUrl::App("curtain.html".into()))
            .title(CURTAIN_TITLE)
            .decorations(false)
            .always_on_top(true)
            .visible(false)
            .skip_taskbar(true)
            .focused(false)
            .initialization_script(&init);
        let b = match config::test_home() {
            Some(home) => b.data_directory(home.join("webview")),
            None => b,
        };
        if let Ok(w) = b.build() {
            let m = h2.get_webview_window("main").and_then(|mw| mw.current_monitor().ok().flatten())
                .or_else(|| w.primary_monitor().ok().flatten());
            if let Some(m) = m {
                let _ = w.set_position(*m.position());
            }
            let _ = w.set_fullscreen(true);
            let _ = w.show();
        }
    });
}

/// The emulator has the game on screen: the curtain fades away (nothing if there is none).
pub fn curtain_hide() {
    let Some(h) = APP.get().cloned() else { return };
    let h2 = h.clone();
    let _ = h.run_on_main_thread(move || {
        if let Some(w) = h2.get_webview_window("curtain") {
            let _ = w.eval("fadeOut()");
            let h3 = h2.clone();
            std::thread::spawn(move || {
                std::thread::sleep(std::time::Duration::from_millis(450));
                let h4 = h3.clone();
                let _ = h3.run_on_main_thread(move || {
                    if let Some(w) = h4.get_webview_window("curtain") {
                        let _ = w.close();
                    }
                });
            });
        }
    });
}

/// The server's Guide menu page for this game (player/DesktopMenu.svelte), if the server
/// has it (an older server: the app's own menu, overlay.html).
fn menu_page(app: &AppHandle, run: &play::Running) -> Option<url::Url> {
    let server = run.req.server.trim_end_matches('/').to_string();
    let st = state(app);
    let known = st.menu_servers.lock().unwrap().get(&server).copied();
    let has = match known {
        Some(h) => h,
        None => {
            // (asked once per server: the hello lists what the server's pages offer the app)
            let token = st.cfg.lock().unwrap().tokens.get(&server).map(|t| t.token.clone());
            // (the pad thread asks: not one of the async runtime's, so it can wait here)
            let url = format!("{server}/api/desktop/hello");
            let h = token.is_some_and(|t| {
                tauri::async_runtime::block_on(async move {
                    let r = reqwest::Client::new().get(url).bearer_auth(t).timeout(std::time::Duration::from_secs(3)).send().await.ok()?;
                    r.json::<serde_json::Value>().await.ok()
                })
                .is_some_and(|v| v["pages"]["guide_menu"].as_bool() == Some(true))
            });
            st.menu_servers.lock().unwrap().insert(server.clone(), h);
            h
        }
    };
    if !has {
        return None;
    }
    url::Url::parse(&format!("{server}/player/{}?menu=desktop", run.req.game_id)).ok()
}

/// Close the menu and let the game go on.
fn close_overlay(app: &AppHandle) {
    let st = state(app);
    {
        let mut o = st.overlay.lock().unwrap();
        if !*o {
            return;
        }
        *o = false;
    }
    if let Some(run) = st.play.running.lock().unwrap().clone() {
        pad::pause(run.pid, false);
        let pid = run.pid;
        std::thread::spawn(move || {
            std::thread::sleep(std::time::Duration::from_millis(200));
            kwin::give_back(&kwin::group_pids(pid));
        });
    }
    eprintln!("guide menu: closed");
    let h = app.clone();
    let _ = app.run_on_main_thread(move || {
        if let Some(w) = h.get_webview_window("overlay") {
            let _ = w.destroy();
        }
    });
}

#[tauri::command]
fn overlay_info(app: AppHandle) -> serde_json::Value {
    // (at once: the menu shows and takes the controller right away; the game's favorite
    // comes from the server to the page itself, or from overlay_game)
    overlay_info_now(&app, None)
}

/// The running game as the server has it (its favorite...), with the app's sign-in: for a
/// menu window that isn't signed in itself.
#[tauri::command]
async fn overlay_game(app: AppHandle) -> Result<serde_json::Value, String> {
    let run = state(&app).play.running.lock().unwrap().clone().ok_or("No game is running")?;
    server_call(&app, &run, reqwest::Method::GET, "").await
}

fn overlay_info_now(app: &AppHandle, fav: Option<bool>) -> serde_json::Value {
    let st = state(app);
    let run = st.play.running.lock().unwrap().clone();
    let ra = run.as_ref().map(|r| r.emu == "retroarch").unwrap_or(false);
    let emu = run.as_ref().map(|r| r.emu).unwrap_or("");
    // (an emulator the player installed themselves keeps its own settings: no options here)
    let own = run.as_ref().is_some_and(|r| r.own_copy);
    let cfg = st.cfg.lock().unwrap();
    let options = if own { emuopts::catalog(emu) } else { vec![] };
    serde_json::json!({
        "title": run.as_ref().map(|r| r.title.clone()),
        "emulator": run.as_ref().map(|r| r.emu_name).unwrap_or(""),
        "emu": emu,
        "own": own,
        "states": ra,
        "reset": ra,
        "options": options,
        "values": emuopts::values(emu, cfg.emu_opts.get(emu)),
        "restart_needed": *st.restart_needed.lock().unwrap(),
        "game_id": run.as_ref().map(|r| r.req.game_id),
        "system": run.as_ref().map(|r| serde_json::json!({ "id": r.system, "name": r.system_name })),
        "fav": fav,
    })
}

/// The running game's server API (`/api/games/<id><rest>`), with the app's sign-in.
async fn server_call(app: &AppHandle, run: &play::Running, method: reqwest::Method, rest: &str) -> Result<serde_json::Value, String> {
    let server = run.req.server.trim_end_matches('/').to_string();
    let token = state(app).cfg.lock().unwrap().tokens.get(&server).map(|t| t.token.clone()).ok_or("Not signed in")?;
    let r = reqwest::Client::new()
        .request(method, format!("{server}/api/games/{}{rest}", run.req.game_id))
        .bearer_auth(token)
        .timeout(std::time::Duration::from_secs(5))
        .send()
        .await
        .map_err(|e| e.to_string())?;
    if !r.status().is_success() {
        return Err(format!("The server said {}", r.status()));
    }
    Ok(r.json().await.unwrap_or(serde_json::Value::Null))
}

/// The player's button remaps for the running game's system, from the Guide menu's Controls
/// (players 1-4): kept, and written into the emulator's controller settings at the next start.
#[tauri::command]
fn overlay_controls(app: AppHandle, players: Vec<remap::Remap>) -> Result<serde_json::Value, String> {
    let st = state(&app);
    let run = st.play.running.lock().unwrap().clone().ok_or("No game is running")?;
    let players: Vec<remap::Remap> = players.into_iter().take(4).collect();
    let changed = {
        let mut cfg = st.cfg.lock().unwrap();
        // (what the emulator got at this start: the menu sends it on opening too)
        let was = cfg.emu_pads.get(&run.system).cloned().unwrap_or_default();
        let same = remap::same(&was, &players);
        if was != players {
            cfg.emu_pads.insert(run.system.clone(), players);
            cfg.save()?;
        }
        !same
    };
    if changed && run.own_copy {
        *st.restart_needed.lock().unwrap() = true;
    }
    Ok(serde_json::json!({ "restart": changed && run.own_copy, "own": run.own_copy }))
}

/// Favorite (or not) the running game, from the Guide menu.
#[tauri::command]
async fn overlay_favorite(app: AppHandle, on: bool) -> Result<(), String> {
    let run = state(&app).play.running.lock().unwrap().clone().ok_or("No game is running")?;
    let m = if on { reqwest::Method::POST } else { reqwest::Method::DELETE };
    server_call(&app, &run, m, "/favorite").await.map(|_| ())
}

/// An option from the Guide menu: kept in the app's settings, written into the emulator's
/// settings at the next start (the volume also now, where it can be).
#[tauri::command]
fn overlay_set(app: AppHandle, key: String, value: String) -> Result<serde_json::Value, String> {
    let st = state(&app);
    let Some(run) = st.play.running.lock().unwrap().clone() else { return Err("No game is running".into()) };
    if !emuopts::valid(run.emu, &key, &value) {
        return Err("That isn't one of this option's choices".into());
    }
    {
        let mut cfg = st.cfg.lock().unwrap();
        cfg.emu_opts.entry(run.emu.to_string()).or_default().insert(key.clone(), value.clone());
        cfg.save()?;
    }
    if key == "volume" && emuopts::live_volume(run.pid, value.parse().unwrap_or(100)) {
        return Ok(serde_json::json!({ "restart": false }));
    }
    *st.restart_needed.lock().unwrap() = true;
    Ok(serde_json::json!({ "restart": true }))
}

/// Restart: the emulator closes (its save goes to the server as at any exit), then the
/// same game starts again, with the options as they are now.
fn restart_game(app: &AppHandle, run: play::Running) {
    let h = app.clone();
    std::thread::spawn(move || {
        pad::close(run.pid);
        let st = state(&h);
        for _ in 0..600 {
            if !st.play.status.lock().unwrap().busy {
                break;
            }
            std::thread::sleep(std::time::Duration::from_millis(100));
        }
        *st.restart_needed.lock().unwrap() = false;
        let mut req = run.req.clone();
        req.slot = None;
        req.fresh = false;
        if let Err(e) = start_play(&h, req) {
            eprintln!("guide menu: restart: {e}");
        }
    });
}

#[tauri::command]
fn overlay_action(app: AppHandle, action: String) -> Result<(), String> {
    let run = state(&app).play.running.lock().unwrap().clone();
    close_overlay(&app);
    let Some(run) = run else { return Ok(()) };
    let ra = run.emu == "retroarch";
    eprintln!("guide menu: {action}");
    match action.as_str() {
        "resume" => {}
        "save_state" if ra => play::retroarch_cmd("SAVE_STATE"),
        "load_state" if ra => play::retroarch_cmd("LOAD_STATE"),
        "reset" if ra => play::retroarch_cmd("RESET"),
        // RetroArch writes the game's save as it quits
        "exit" if ra => {
            play::retroarch_cmd("QUIT");
            // (a RetroArch that asks for a second press to quit gets it)
            std::thread::spawn(|| {
                std::thread::sleep(std::time::Duration::from_millis(300));
                play::retroarch_cmd("QUIT");
            });
        }
        "exit" => pad::close(run.pid),
        "restart" => restart_game(&app, run),
        _ => return Err("That isn't available for this emulator".into()),
    }
    Ok(())
}

// ------------------------------------------------------------------ the built-in engine (the player page drives it)

pub(crate) fn current_engine(app: &AppHandle) -> Result<std::sync::Arc<engine::Shared>, String> {
    state(app).engine.lock().unwrap().clone().ok_or_else(|| "No game is running".to_string())
}

#[derive(serde::Deserialize)]
#[serde(rename_all = "camelCase")]
struct EngineStart {
    game_id: u64,
    #[serde(default)]
    options: std::collections::HashMap<String, String>,
    /// the battery save from the server, if any
    #[serde(default)]
    save: Option<Vec<u8>>,
    #[serde(default)]
    save_name: Option<String>,
    /// keep a rewind history
    #[serde(default)]
    rewind: bool,
    /// an online game (sync.js's step mode)
    #[serde(default)]
    netplay: bool,
    /// a link cable: the game in the other machine
    #[serde(default)]
    link_game: Option<u64>,
    /// a lockstep game online (sync.js): every player plays from the host's save, in a folder
    /// of its own ("online", emptied first), so a guest's own saves are never touched
    #[serde(default)]
    online_save: bool,
    /// PSP wireless (ad hoc) through the server for this lobby (adhoc.rs), as this player's name
    #[serde(default)]
    adhoc_lobby: Option<String>,
    #[serde(default)]
    adhoc_name: Option<String>,
}

/// Whether the built-in engine can run this system's games here: its core is
/// one of our own native builds: from the server, or a folder given in RCADE_CORES_DIR.
/// The last `n` bytes of the game the engine loaded (a cartridge footer).
#[tauri::command]
fn engine_rom_tail(app: AppHandle, n: usize) -> Result<Vec<u8>, String> {
    let g = current_engine(&app)?;
    let path = g.rom.lock().unwrap().clone().ok_or("No game")?;
    let data = std::fs::read(&path).map_err(|e| e.to_string())?;
    Ok(data[data.len().saturating_sub(n.min(4096))..].to_vec())
}

#[tauri::command]
async fn engine_can(app: AppHandle, webview: tauri::Webview, system: String, core: String) -> Result<bool, String> {
    let _ = system;
    let Some(server) = caller_origin(&webview) else { return Ok(false) };
    let cfg = state(&app).cfg.lock().unwrap().clone();
    let r = play::engine_can(&cfg, &server, &core).await;
    if matches!(&r, Err(e) if e == play::SIGN_IN_AGAIN) {
        // forget the refused sign-in; the page gets a new one and asks again
        let st = state(&app);
        let mut c = st.cfg.lock().unwrap();
        c.tokens.remove(&server);
        let _ = c.save();
    }
    r
}

/// Fetch the game and start it in the engine; answers once its first frame is drawn.
#[tauri::command]
async fn engine_start(app: AppHandle, webview: tauri::Webview, req: EngineStart) -> Result<serde_json::Value, String> {
    let server = caller_origin(&webview).ok_or("Unknown page")?;
    crate::config::log(&format!("engine: start asked for game {} by {} in process {} (netplay {}, link {:?})", req.game_id, webview.label(), std::process::id(), req.netplay, req.link_game));
    if let Some(old) = state(&app).engine.lock().unwrap().take() {
        old.stop();
        engine::stream::stop_all();
    }
    let cfg = state(&app).cfg.lock().unwrap().clone();
    let sh = state(&app).play.clone();
    let prep = match play::prepare_engine_for(&cfg, &server, req.game_id, &sh, req.adhoc_lobby.is_some()).await {
        Err(e) if e == play::SIGN_IN_AGAIN => {
            // forget the refused sign-in; the page gets a new one and asks again
            let st = state(&app);
            let mut c = st.cfg.lock().unwrap();
            c.tokens.remove(&server);
            let _ = c.save();
            return Err(e);
        }
        r => r?,
    };
    let mut prep = prep;
    if req.online_save {
        prep.save_dir = prep.save_dir.join("online");
        let _ = std::fs::remove_dir_all(&prep.save_dir);
    }
    let _ = std::fs::create_dir_all(&prep.save_dir);
    let link_rom = match req.link_game {
        Some(id) => Some(play::prepare_engine(&cfg, &server, id, &sh).await?.rom),
        None => None,
    };
    // the server's save is the one to play from
    if let Some(data) = req.save.filter(|d| !d.is_empty()) {
        let stem = prep.rom.file_stem().map(|s| s.to_string_lossy().to_string()).unwrap_or_default();
        let _ = req.save_name; // (the core's own extension: .srm for every RetroArch core)
        engine::place_save(&prep.core, &prep.save_dir, &stem, &data).map_err(|e| e.to_string())?;
    }
    // PSP wireless: PPSSPP reads where to find the lobby's ad hoc server when it starts
    // (cores/patches/ppsspp.py); this process runs one game, so the environment is its own
    adhoc::close();
    engine::netpacket::close();
    xlink::close();
    unsafe {
        std::env::remove_var("RCADE_BBA");
        std::env::remove_var("RCADE_PS2_LAN");
    }
    match &req.adhoc_lobby {
        Some(lobby) => {
            // the app's own sign-in must be the player's (the server lets only the lobby's players
            // in); another account's, from before a switch, is dropped and the page signs it in again
            let token = {
                let st = state(&app);
                let mut cfg = st.cfg.lock().unwrap();
                let t = cfg.tokens.get(&server).cloned();
                match (t, req.adhoc_name.as_deref()) {
                    (Some(t), Some(name)) if !name.is_empty() && !t.user.eq_ignore_ascii_case(name) => {
                        crate::config::log(&format!("adhoc: the app is signed in as {}, the player is {name}: signing in again", t.user));
                        cfg.tokens.remove(&server);
                        let _ = cfg.save();
                        return Err(play::SIGN_IN_AGAIN.into());
                    }
                    (Some(t), _) => t.token,
                    (None, _) => return Err(play::SIGN_IN_AGAIN.into()),
                }
            };
            if prep.system == "dc" {
                // (Dreamcast: Flycast's modem goes online through DCNet by itself; everyone meets
                // in the game's own online mode, nothing to open here)
            } else if prep.system == "ps2" {
                // (PS2 network adapter games' LAN modes: cores/patches/pcsx2/net_rcade.c)
                let (core_at, app_at) = xlink::open(&server, lobby, &token).await?;
                unsafe { std::env::set_var("RCADE_PS2_LAN", format!("{core_at}|{app_at}")) };
            } else if prep.system == "gc" {
                // (GameCube Broadband Adapter games: cores/patches/dolphin.py)
                let at = xlink::open_tap(&server, lobby, &token).await?;
                unsafe { std::env::set_var("RCADE_BBA", at) };
            } else if prep.system == "psp" {
                let ip = adhoc::open(&server, lobby, &token).await?;
                unsafe {
                    std::env::set_var("RCADE_PSP_ADHOC", ip);
                    std::env::set_var("RCADE_PSP_NICK", req.adhoc_name.clone().unwrap_or_default());
                }
            } else {
                // (cores with libretro's netpacket interface: DS local wireless, engine/netpacket.rs)
                unsafe { std::env::remove_var("RCADE_PSP_ADHOC") };
                engine::netpacket::open(&server, lobby, &token).await?;
            }
        }
        None => unsafe { std::env::remove_var("RCADE_PSP_ADHOC") },
    }
    let g = engine::start(engine::Spec {
        core: prep.core,
        rom: prep.rom,
        system_dir: prep.system_dir,
        save_dir: prep.save_dir,
        system: prep.system,
        options: req.options,
        rewind: req.rewind,
        netplay: req.netplay,
        link_rom,
    });
    *state(&app).engine.lock().unwrap() = Some(g.clone());
    play::discord_show(&cfg, &server, req.game_id as i64);
    // wait for the first frame (or the end)
    let t = std::time::Instant::now();
    while !g.started.load(std::sync::atomic::Ordering::SeqCst) {
        if !g.running.load(std::sync::atomic::Ordering::SeqCst) && t.elapsed().as_millis() > 300 {
            let e = g.status.lock().unwrap().clone();
            return Err(if e.is_empty() { "The game stopped at once".into() } else { e });
        }
        if t.elapsed().as_secs() > 30 {
            return Err("The game didn't start".into());
        }
        tokio::time::sleep(std::time::Duration::from_millis(10)).await;
    }
    Ok(engine_info(&g))
}

fn engine_info(g: &engine::Shared) -> serde_json::Value {
    let f = g.frame.lock().unwrap();
    serde_json::json!({
        "running": g.running.load(std::sync::atomic::Ordering::SeqCst),
        "frames": g.frames.load(std::sync::atomic::Ordering::Relaxed),
        "fps": *g.fps.lock().unwrap(),
        "width": f.width, "height": f.height, "aspect": f.aspect,
        "options": g.options.lock().unwrap().iter().map(|(k, d, v)| serde_json::json!({"key": k, "label": d, "values": v})).collect::<Vec<_>>(),
        "error": g.status.lock().unwrap().clone(),
        "paused": g.paused.load(std::sync::atomic::Ordering::SeqCst),
        "speed": *g.speed.lock().unwrap(),
        "input": *g.input.lock().unwrap(),
        "native": *g.native.lock().unwrap(),
    })
}

#[tauri::command]
fn engine_status(app: AppHandle) -> Result<serde_json::Value, String> {
    Ok(engine_info(&*current_engine(&app)?))
}

/// End the game: the engine writes the battery save to its folder, which the page sent already.
#[tauri::command]
fn engine_stop(app: AppHandle) {
    if let Some(g) = state(&app).engine.lock().unwrap().take() {
        g.stop();
    }
    crate::discord::clear();
    adhoc::close();
    xlink::close();
    engine::stream::stop_all();
}

/// How many controllers the page sees (Xbox ones, all): see pad::watch_unseen
#[tauri::command]
fn engine_pads(xbox: usize, all: usize) {
    // (test builds: RCADE_TEST_PAGE_BLIND acts as if the web view saw no controllers, so the
    // app's own reading of them can be tested)
    #[cfg(debug_assertions)]
    let (xbox, all) = if std::env::var_os("RCADE_TEST_PAGE_BLIND").is_some() { (0, 0) } else { (xbox, all) };
    *pad::PAGE_PADS.lock().unwrap() = Some((xbox.min(4), all.min(4)));
}

/// The app's own reading of the controllers, for the page (Linux; bridge.js, pad::PadSnap)
#[tauri::command]
fn pad_feed(on: tauri::ipc::Channel<Option<Vec<pad::PadSnap>>>) {
    pad::add_feed(on);
}

/// A line from the page for the app's log (what it saw go wrong: late controller reads...)
#[tauri::command]
fn page_note(text: String) {
    let t: String = text.chars().filter(|c| !c.is_control()).take(300).collect();
    config::log(&format!("page: {t}"));
}

#[tauri::command]
fn engine_input(app: AppHandle, port: usize, buttons: u16, analog: Option<[i16; 4]>) -> Result<(), String> {
    let g = current_engine(&app)?;
    // (debug builds' test driver holding player 1's pad: the page's own input waits)
    if port == 0 && TEST_DRIVE_HOLD.load(std::sync::atomic::Ordering::Relaxed) {
        return Ok(());
    }
    if port < 4 {
        g.input.lock().unwrap()[port] = buttons;
        if let Some(a) = analog {
            g.analog.lock().unwrap()[port] = a;
        }
    }
    Ok(())
}

/// A computer keyboard key pressed or released (cores that take the keyboard: the Amstrad CPC):
/// libretro's key number (RETROK_), the character it types (0: none) and the modifier keys
/// held (RETROKMOD_ bits).
#[tauri::command]
fn engine_key(app: AppHandle, code: u32, down: bool, character: u32, modifiers: u16) -> Result<(), String> {
    current_engine(&app)?.keys.lock().unwrap().key(code, down, character, modifiers);
    Ok(())
}

/// Where the game goes in the window, in device pixels; null: fit the window.
/// `ambient`: the glow beside the picture on or off (older pages don't send it).
#[tauri::command]
fn engine_layout(app: AppHandle, rect: Option<[f32; 4]>, ambient: Option<bool>) -> Result<(), String> {
    let e = current_engine(&app)?;
    *e.layout.lock().unwrap() = rect;
    if let Some(on) = ambient {
        e.glow.lock().unwrap().on = on && rect.is_some();
    }
    Ok(())
}

#[tauri::command]
fn engine_pause(app: AppHandle, on: bool) -> Result<(), String> {
    current_engine(&app)?.paused.store(on, std::sync::atomic::Ordering::SeqCst);
    Ok(())
}

#[tauri::command]
fn engine_volume(app: AppHandle, volume: f32) -> Result<(), String> {
    *current_engine(&app)?.volume.lock().unwrap() = volume.clamp(0.0, 1.0);
    Ok(())
}

#[tauri::command]
fn engine_speed(app: AppHandle, speed: f32) -> Result<(), String> {
    *current_engine(&app)?.speed.lock().unwrap() = speed.max(0.0);
    Ok(())
}

/// The player's shader: a preset and its files (None: the picture as it is), and its smoothing.
#[tauri::command]
fn engine_shader(
    app: AppHandle,
    preset: Option<String>,
    files: Option<std::collections::HashMap<String, Vec<u8>>>,
    smooth: bool,
) -> Result<(), String> {
    let g = current_engine(&app)?;
    let mut s = g.shader.lock().unwrap();
    s.seq += 1;
    s.preset = preset.map(|p| (p, files.unwrap_or_default()));
    s.smooth = smooth;
    Ok(())
}

/// Ask the engine's thread off the main thread (a sync command runs on the GTK main thread on
/// Linux: waiting there for a busy engine, up to 5 s, froze the whole page).
async fn engine_ask(app: &AppHandle, c: engine::Cmd) -> Result<engine::Reply, String> {
    let g = current_engine(app)?;
    tauri::async_runtime::spawn_blocking(move || g.call(c)).await.map_err(|e| e.to_string())
}

#[tauri::command]
async fn engine_option(app: AppHandle, key: String, value: String) -> Result<(), String> {
    match engine_ask(&app, engine::Cmd::SetOption(key, value)).await? {
        engine::Reply::Err(e) => Err(e),
        _ => Ok(()),
    }
}

/// "serialize" (a save state), "sram" (the battery save) or "reset"; bytes come back raw.
#[tauri::command]
async fn engine_call(app: AppHandle, what: String) -> Result<tauri::ipc::Response, String> {
    // the picture now as 64 x 48 gray (the translation's "has the text held still" check,
    // which in the browser reads the game's canvas): from the newest frame, at once
    if what == "thumb" {
        let e = current_engine(&app)?;
        let f = e.frame.lock().unwrap();
        return Ok(tauri::ipc::Response::new(thumb(f.width as usize, f.height as usize, &f.rgba)));
    }
    // what the core calls each pad button: JSON [[port, id, name], ..]
    if what == "inputdesc" {
        let e = current_engine(&app)?;
        let d = e.input_desc.lock().unwrap().clone();
        return Ok(tauri::ipc::Response::new(serde_json::to_vec(&d).unwrap_or_default()));
    }
    // rewind: held or not, and its speed (frames between states), at once (no queue)
    if let Some(v) = what.strip_prefix("rewind:") {
        let e = current_engine(&app)?;
        e.rewinding.store(v == "1", std::sync::atomic::Ordering::Relaxed);
        return Ok(tauri::ipc::Response::new(Vec::<u8>::new()));
    }
    if let Some(v) = what.strip_prefix("rewind-granularity:") {
        let n: u32 = v.parse().map_err(|_| "Unknown rewind speed")?;
        current_engine(&app)?.rewind_granularity.store(n.clamp(1, 60), std::sync::atomic::Ordering::Relaxed);
        return Ok(tauri::ipc::Response::new(Vec::<u8>::new()));
    }
    let c = match what.as_str() {
        "serialize" => engine::Cmd::Serialize,
        "sram" => engine::Cmd::SaveRam,
        "reset" => engine::Cmd::Reset,
        "discs" => engine::Cmd::Discs,
        d if d.starts_with("disc:") => engine::Cmd::SetDisc(d[5..].parse().map_err(|_| "Unknown disc")?),
        _ => return Err("Unknown engine call".into()),
    };
    let state = matches!(c, engine::Cmd::Serialize);
    match engine_ask(&app, c).await? {
        engine::Reply::Bytes(b) if state => Ok(tauri::ipc::Response::new(pack_state(b))),
        engine::Reply::Bytes(b) => Ok(tauri::ipc::Response::new(b)),
        engine::Reply::Ok => Ok(tauri::ipc::Response::new(Vec::<u8>::new())),
        engine::Reply::Err(e) => Err(e),
    }
}

/// A frame (RGBA) as 64 x 48 gray, each cell the mean of its pixels (screentext.js sampleFrame's
/// way); empty with no frame yet.
fn thumb(w: usize, h: usize, rgba: &[u8]) -> Vec<u8> {
    const FW: usize = 64;
    const FH: usize = 48;
    if w == 0 || h == 0 || rgba.len() < w * h * 4 {
        return Vec::new();
    }
    let (sx, sy) = ((w / FW / 4).max(1), (h / FH / 4).max(1));
    let mut sum = vec![0u32; FW * FH];
    let mut n = vec![0u32; FW * FH];
    for y in (0..h).step_by(sy) {
        let cy = (y * FH / h) * FW;
        for x in (0..w).step_by(sx) {
            let i = (y * w + x) * 4;
            let c = cy + x * FW / w;
            sum[c] += (rgba[i] as u32 * 3 + rgba[i + 1] as u32 * 6 + rgba[i + 2] as u32) / 10;
            n[c] += 1;
        }
    }
    sum.iter().zip(&n).map(|(s, n)| if *n > 0 { (s / n) as u8 } else { 0 }).collect()
}

/// States past this size travel gzipped: a Dreamcast state is 37.7 MB raw, about 5 MB packed,
/// and every one goes to the server and back. A smaller one stays as the core made it, the
/// same bytes the browser's player saves and loads for those systems.
const PACK_STATES_OVER: usize = 16 << 20;

fn pack_state(b: Vec<u8>) -> Vec<u8> {
    if b.len() <= PACK_STATES_OVER {
        return b;
    }
    use std::io::Write;
    let mut z = flate2::write::GzEncoder::new(Vec::with_capacity(b.len() / 6), flate2::Compression::fast());
    match z.write_all(&b).and_then(|_| z.finish()) {
        Ok(packed) => packed,
        Err(_) => b,
    }
}

/// A packed state unpacked (gzip's mark at the start); any other state as it is.
fn unpack_state(data: &[u8]) -> Result<Vec<u8>, String> {
    let data = if data.starts_with(&[0x1f, 0x8b, 0x08]) {
        use std::io::Read;
        let mut out = Vec::with_capacity(data.len() * 8);
        flate2::read::GzDecoder::new(data).read_to_end(&mut out).map_err(|e| format!("That state is damaged ({e})"))?;
        out
    } else {
        data.to_vec()
    };
    ra_state_core_data(&data).map(|m| m.to_vec()).map_or(Ok(data), Ok)
}

/// A state the browser's player saved is in RetroArch's file format: "RASTATE", a version byte,
/// then blocks (a 4-byte tag, a 4-byte little-endian size, the data, padded to 8 bytes). The
/// core's own state is the "MEM " block; the others (achievements, replay) aren't the core's.
/// None: not that format (the app's own states are the core's bytes as they are).
fn ra_state_core_data(data: &[u8]) -> Option<&[u8]> {
    if data.len() < 8 || &data[..7] != b"RASTATE" {
        return None;
    }
    let mut p = 8;
    while p + 8 <= data.len() {
        let tag = &data[p..p + 4];
        let size = u32::from_le_bytes(data[p + 4..p + 8].try_into().ok()?) as usize;
        p += 8;
        if tag == b"END " || p + size > data.len() {
            return None;
        }
        if tag == b"MEM " {
            return Some(&data[p..p + size]);
        }
        p += (size + 7) & !7;
    }
    None
}

#[cfg(test)]
mod state_format_tests {
    use super::*;

    #[test]
    fn retroarch_states_give_the_core_data() {
        let mut f = b"RASTATE\x01".to_vec();
        f.extend_from_slice(b"MEM \x05\0\0\0hello\0\0\0");
        f.extend_from_slice(b"END \0\0\0\0");
        assert_eq!(unpack_state(&f).unwrap(), b"hello");
        // the app's own states pass as they are
        assert_eq!(unpack_state(b"PicoSEXT...").unwrap(), b"PicoSEXT...");
        // a damaged file is left alone (the core refuses it)
        assert_eq!(unpack_state(b"RASTATE\x01MEM \xff\0\0\0ab").unwrap(), b"RASTATE\x01MEM \xff\0\0\0ab");
    }
}

/// Load a save state: the request's body is the state, raw (or packed: see pack_state).
#[tauri::command]
async fn engine_load_state(app: AppHandle, request: tauri::ipc::Request<'_>) -> Result<(), String> {
    let tauri::ipc::InvokeBody::Raw(data) = request.body() else { return Err("Send the state as raw bytes".into()) };
    let data = unpack_state(data)?;
    match engine_ask(&app, engine::Cmd::Unserialize(data)).await? {
        engine::Reply::Err(e) => Err(e),
        _ => Ok(()),
    }
}

/// Netplay's step mode: one batch from the page's netcode (engine/step.rs). The body is the
/// input ring then any bytes the ops refer to; the ops come as JSON in the "rcade-ops" header.
/// Runs off the main thread: a batch can run several frames (after a rollback).
#[tauri::command]
async fn engine_step(app: AppHandle, request: tauri::ipc::Request<'_>) -> Result<tauri::ipc::Response, String> {
    let tauri::ipc::InvokeBody::Raw(data) = request.body() else { return Err("Send the batch as raw bytes".into()) };
    let ops: Vec<serde_json::Value> = request
        .headers()
        .get("rcade-ops")
        .and_then(|h| h.to_str().ok())
        .map(|h| serde_json::from_str(h).map_err(|e| e.to_string()))
        .transpose()?
        .unwrap_or_default();
    let n = engine::STEP_RING_BYTES.min(data.len());
    let (ring, body) = (data[..n].to_vec(), data[n..].to_vec());
    let g = current_engine(&app)?;
    let r = tauri::async_runtime::spawn_blocking(move || g.call(engine::Cmd::Step { ops, ring, body }))
        .await
        .map_err(|e| e.to_string())?;
    match r {
        engine::Reply::Bytes(b) => Ok(tauri::ipc::Response::new(b)),
        engine::Reply::Err(e) => Err(e),
        engine::Reply::Ok => Err("no reply".into()),
    }
}

/// The newest frame: width and height (4 bytes each, little-endian), then RGBA.
#[tauri::command]
fn engine_screenshot(app: AppHandle) -> Result<tauri::ipc::Response, String> {
    let g = current_engine(&app)?;
    let f = g.frame.lock().unwrap();
    let mut out = Vec::with_capacity(8 + f.rgba.len());
    out.extend_from_slice(&f.width.to_le_bytes());
    out.extend_from_slice(&f.height.to_le_bytes());
    out.extend_from_slice(&f.rgba);
    Ok(tauri::ipc::Response::new(out))
}

#[tauri::command]
fn play_status(app: AppHandle) -> play::Status {
    state(&app).play.snapshot()
}

#[tauri::command]
fn open_settings(app: AppHandle) -> Result<(), String> {
    if let Some(w) = app.get_webview_window("settings") {
        let _ = w.set_focus();
        return Ok(());
    }
    WebviewWindowBuilder::new(&app, "settings", WebviewUrl::App("settings.html".into()))
        .title("RcadeStation settings")
        .inner_size(760.0, 720.0)
        .build()
        .map(|_| ())
        .map_err(|e| e.to_string())
}

// ------------------------------------------------------------------ commands for the app's own pages

#[tauri::command]
fn get_config(app: AppHandle) -> serde_json::Value {
    let cfg = state(&app).cfg.lock().unwrap().clone();
    let users: serde_json::Map<String, serde_json::Value> =
        cfg.tokens.iter().map(|(k, v)| (k.clone(), serde_json::Value::String(v.user.clone()))).collect();
    serde_json::json!({
        "server": cfg.server, "signed_in": users, "native_everything": cfg.native_everything,
        "fullscreen": cfg.fullscreen, "app_fullscreen": cfg.app_fullscreen, "discord": cfg.discord, "cache_gb": cfg.cache_gb, "games_dir": cfg.games_dir(),
        "emulator_paths": cfg.emulator_paths, "version": env!("CARGO_PKG_VERSION"), "platform": platform(),
    })
}

/// Connect to a server: check it's an RcadeStation, remember it, open it.
#[tauri::command]
async fn set_server(app: AppHandle, url: String) -> Result<String, String> {
    let u = url.trim().to_string();
    // a bare name tries https first: most servers on the internet redirect http to it
    let tries = if u.contains("://") { vec![u.clone()] } else { vec![format!("https://{u}"), format!("http://{u}")] };
    let mut last = String::from("That doesn't look like a web address");
    for t in tries {
        match check_server(&t).await {
            Ok((origin, name)) => {
                {
                    let s = state(&app);
                    let mut cfg = s.cfg.lock().unwrap();
                    cfg.server = Some(origin.clone());
                    cfg.save()?;
                }
                grant_server(&app, &origin);
                reload_main(&app);
                return Ok(name);
            }
            Err(e) => last = e,
        }
    }
    Err(last)
}

/// (origin, site name) of an RcadeStation server, after any redirect (http → https,
/// a new domain): the origin it ends up at is the one the window will be on.
async fn check_server(u: &str) -> Result<(String, String), String> {
    let origin = origin_of(u).ok_or("That doesn't look like a web address")?;
    let resp = net::client()
        .get(format!("{origin}/api/status"))
        .send()
        .await
        .map_err(|e| format!("Couldn't reach {origin}: {e}"))?;
    let real = origin_of(resp.url().as_str()).unwrap_or(origin.clone());
    let st: serde_json::Value = resp.json().await.map_err(|_| format!("{origin} doesn't look like an RcadeStation server"))?;
    if st.get("version").is_none() {
        return Err(format!("{origin} doesn't look like an RcadeStation server"));
    }
    Ok((real, st["site_name"].as_str().unwrap_or("RcadeStation").to_string()))
}

#[tauri::command]
fn forget_server(app: AppHandle) -> Result<(), String> {
    {
        let s = state(&app);
        let mut cfg = s.cfg.lock().unwrap();
        if let Some(o) = cfg.server.take() {
            cfg.tokens.remove(&o);
        }
        cfg.save()?;
    }
    reload_main(&app);
    Ok(())
}

/// The connect page, with the current server filled in (its sign-in stays until another server is chosen).
fn show_connect(app: &AppHandle, error: Option<&str>) {
    let server = state(app).cfg.lock().unwrap().server.clone();
    let mut u = app_page("index.html");
    {
        let mut q = u.query_pairs_mut();
        if let Some(s) = &server {
            q.append_pair("server", s);
        }
        if let Some(e) = error {
            q.append_pair("error", e);
        }
    }
    match main_window(app) {
        Some(w) => {
            let _ = w.navigate(u);
            let _ = w.set_focus();
        }
        None => {
            let _ = build_main(app);
        }
    }
}

#[tauri::command]
fn change_server(app: AppHandle) {
    show_connect(&app, None);
}

#[tauri::command]
fn open_server(app: AppHandle) {
    if let Some(w) = main_window(&app) {
        let _ = w.set_focus();
    } else {
        let _ = build_main(&app);
    }
}

/// Alt+Enter / F11: the app's window full screen or not (remembered for the next start).
#[tauri::command]
fn toggle_fullscreen(app: AppHandle) -> Result<bool, String> {
    let w = main_window(&app).ok_or("no window")?;
    let on = !w.is_fullscreen().map_err(|e| e.to_string())?;
    w.set_fullscreen(on).map_err(|e| e.to_string())?;
    if !on {
        let _ = w.maximize();          // (out of full screen: back to maximized)
    }
    let st = state(&app);
    let mut cfg = st.cfg.lock().unwrap();
    cfg.app_fullscreen = on;
    cfg.save()?;
    Ok(on)
}

/// Whether the app's window is full screen now (the site's menu shows the right button).
#[tauri::command]
fn is_fullscreen(app: AppHandle) -> bool {
    main_window(&app).and_then(|w| w.is_fullscreen().ok()).unwrap_or(false)
}

/// A page of the app's server in the PC's browser (a stream's guest page on Linux, whose web
/// view has no WebRTC video): the browser signs in with its own session.
#[tauri::command]
fn open_in_browser(app: AppHandle, url: String) -> Result<(), String> {
    let u = url::Url::parse(&url).map_err(|e| e.to_string())?;
    if !origin_ok(&app, &u) {
        return Err("Only pages of this server open from here.".into());
    }
    app.opener().open_url(u.as_str(), None::<&str>).map_err(|e| e.to_string())
}

/// The site's Quit button: close the app (a game in it stops as on closing the window).
#[tauri::command]
fn quit_app(app: AppHandle) {
    if let Some(g) = state(&app).engine.lock().unwrap().take() {
        g.stop();
    }
    engine::stream::stop_all();
    app.exit(0);
}

#[derive(serde::Deserialize)]
struct Settings {
    native_everything: bool,
    fullscreen: bool,
    #[serde(default)]
    app_fullscreen: Option<bool>,
    #[serde(default)]
    discord: Option<bool>,
    cache_gb: u64,
    emulator_paths: std::collections::BTreeMap<String, std::path::PathBuf>,
}

#[tauri::command]
fn save_config(app: AppHandle, settings: Settings) -> Result<(), String> {
    let s = state(&app);
    let native;
    {
        let mut cfg = s.cfg.lock().unwrap();
        cfg.native_everything = settings.native_everything;
        cfg.fullscreen = settings.fullscreen;
        if let Some(f) = settings.app_fullscreen {
            if f != cfg.app_fullscreen {
                if let Some(w) = main_window(&app) {
                    let _ = w.set_fullscreen(f);
                    if !f {
                        let _ = w.maximize();
                    }
                }
            }
            cfg.app_fullscreen = f;
        }
        if let Some(d) = settings.discord {
            if !d && cfg.discord {
                crate::discord::clear();
            }
            cfg.discord = d;
        }
        cfg.cache_gb = settings.cache_gb.clamp(5, 10_000);
        cfg.emulator_paths = settings.emulator_paths.into_iter().filter(|(_, p)| !p.as_os_str().is_empty()).collect();
        native = cfg.native_everything;
        cfg.save()?;
    }
    if let Some(w) = main_window(&app) {
        let _ = w.eval(&format!("window.rcadeDesktop && (window.rcadeDesktop.native = {native})"));
    }
    Ok(())
}

#[tauri::command]
fn emulator_list(app: AppHandle) -> Vec<emulators::EmuStatus> {
    let cfg = state(&app).cfg.lock().unwrap().clone();
    emulators::status(&cfg)
}

/// Settings → Online play: the PS3's RPCN account (None: not set up yet).
#[tauri::command]
fn ps3_online_status(app: AppHandle) -> Option<String> {
    let cfg = state(&app).cfg.lock().unwrap().clone();
    play::ps3_online_status(&cfg)
}

/// Settings → Online play: RPCS3's own window, to make or sign in to an RPCN account.
#[tauri::command]
async fn ps3_online_setup(app: AppHandle) -> Result<(), String> {
    let cfg = state(&app).cfg.lock().unwrap().clone();
    let progress = state(&app).play.progress.clone();
    play::ps3_online_setup(&cfg, &progress).await
}

/// Settings → Online play: the Wii U account Cemu goes online as (None: no online files yet).
#[tauri::command]
fn wiiu_online_status(app: AppHandle) -> Option<String> {
    let cfg = state(&app).cfg.lock().unwrap().clone();
    play::wiiu_online_status(&cfg)
}

/// Settings → Online play: the player picks the folder their Wii U's online files were
/// dumped to (Dumpling), and the app copies them to its Cemu. None: no folder was picked.
#[tauri::command]
async fn wiiu_online_import(app: AppHandle) -> Result<Option<String>, String> {
    use tauri_plugin_dialog::DialogExt;
    let a = app.clone();
    let picked = tokio::task::spawn_blocking(move || a.dialog().file().set_title("Your Wii U's online files (Dumpling)").blocking_pick_folder())
        .await.map_err(|e| e.to_string())?;
    let Some(dir) = picked.and_then(|p| p.into_path().ok()) else { return Ok(None) };
    let cfg = state(&app).cfg.lock().unwrap().clone();
    let progress = state(&app).play.progress.clone();
    play::wiiu_online_import(&cfg, &progress, &dir).await.map(Some)
}

#[tauri::command]
async fn install_emulator(app: AppHandle, id: String) -> Result<String, String> {
    let e = emulators::by_id(&id).ok_or("Unknown emulator")?;
    let progress = state(&app).play.progress.clone();
    let p = emulators::install(e, &progress).await?;
    Ok(p.to_string_lossy().to_string())
}

// ------------------------------------------------------------------ rcadestation:// links

/// rcadestation://play?server=https://retro.example.net&game=123
fn open_link(app: &AppHandle, link: &str) {
    let Ok(u) = url::Url::parse(link) else { return };
    let q: std::collections::HashMap<String, String> = u.query_pairs().into_owned().collect();
    let action = u.host_str().unwrap_or("").to_string();
    let Some(server) = q.get("server").and_then(|s| origin_of(s)) else { return };
    let known = { state(app).cfg.lock().unwrap().server.clone() };
    if known.as_deref() != Some(server.as_str()) {
        // another server: switch to it (signing in there gives the app its token)
        let s = state(app);
        let mut cfg = s.cfg.lock().unwrap();
        cfg.server = Some(server.clone());
        let _ = cfg.save();
        drop(cfg);
        grant_server(app, &server);
        reload_main(app);
    } else if main_window(app).is_none() {
        let _ = build_main(app);
    }
    if let Some(w) = main_window(app) {
        let _ = w.unminimize();
        let _ = w.set_focus();
    }
    if action == "play" {
        if let Some(gid) = q.get("game").and_then(|g| g.parse().ok()) {
            let signed_in = state(app).cfg.lock().unwrap().token_for(&server).is_some();
            if !signed_in {
                // the bridge picks it up on the next page load (app_info), after getting a token
                *state(app).pending.lock().unwrap() = Some(gid);
                if let Some(w) = main_window(app) {
                    let _ = w.eval("location.reload()");
                }
                return;
            }
            let _ = start_play(app, play::PlayRequest { game_id: gid, server: server.clone(), slot: None, fresh: false, lobby: None, ice: vec![], lan: None });
            if let Some(w) = main_window(app) {
                let _ = w.eval("window.rcadeDesktop && window.rcadeDesktop._watch()");
            }
        }
    }
}

/// `rcadestation --play <server> <game id>`: play one game without the window
/// (Steam shortcuts, scripts). Uses the sign-in the app already has.
fn cli_play(server: &str, game: &str) -> ! {
    let cfg = Config::load();
    let Some(origin) = origin_of(server) else {
        eprintln!("not a server address: {server}");
        std::process::exit(2)
    };
    let Ok(gid) = game.parse() else {
        eprintln!("not a game id: {game}");
        std::process::exit(2)
    };
    let sh = play::Shared::default();
    let rt = tokio::runtime::Runtime::new().expect("runtime");
    let watch = sh.clone();
    rt.spawn(async move {
        let mut last = String::new();
        loop {
            let s = watch.snapshot();
            let line = format!("{}: {}{}", s.stage, s.detail, if s.total > 0 { format!(" ({}/{} MB)", s.done >> 20, s.total >> 20) } else { String::new() });
            if line != last && !s.stage.is_empty() {
                eprintln!("{line}");
                last = line;
            }
            tokio::time::sleep(std::time::Duration::from_millis(1000)).await;
        }
    });
    let r = rt.block_on(play::play(cfg, play::PlayRequest { game_id: gid, server: origin, slot: None, fresh: false, lobby: None, ice: vec![], lan: None }, sh));
    match r {
        Ok(()) => {
            eprintln!("done");
            std::process::exit(0)
        }
        Err(e) => {
            eprintln!("error: {e}");
            std::process::exit(1)
        }
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
/// An AppImage isn't installed by anything, so it puts itself in the applications menu
/// (and keeps the entry pointing at wherever the file is now). Packages ship their own entry.
#[cfg(target_os = "linux")]
fn appimage_menu_entry() {
    let Ok(img) = std::env::var("APPIMAGE") else { return };
    let Some(data) = dirs::data_dir() else { return };
    let icon = data.join("icons/hicolor/128x128/apps/rcadestation.png");
    if !icon.exists() {
        if let Some(dir) = icon.parent() {
            let _ = std::fs::create_dir_all(dir);
        }
        let _ = std::fs::write(&icon, include_bytes!("../icons/128x128.png"));
    }
    let entry = data.join("applications/rcadestation-appimage.desktop");
    let text = format!(
        "[Desktop Entry]\nType=Application\nName=RcadeStation\nComment=Play your RcadeStation library natively\n\
         Exec=\"{img}\" %u\nIcon={}\nTerminal=false\nCategories=Game;Emulator;\n\
         MimeType=x-scheme-handler/rcadestation;\nStartupWMClass=rcadestation\n",
        icon.display()
    );
    if std::fs::read_to_string(&entry).ok().as_deref() != Some(text.as_str()) {
        if let Some(dir) = entry.parent() {
            let _ = std::fs::create_dir_all(dir);
        }
        let _ = std::fs::write(&entry, text);
    }
}

pub fn run() {
    #[cfg(windows)]
    engine::guard_crt();
    // Linux: the window through Xwayland, as Steam and its games are: on Wayland a program
    // can't say where its window opens (the compositor puts it on the screen in use, e.g.
    // the file manager's), on X11 it opens on the main monitor. RCADE_WAYLAND=1: native.
    #[cfg(target_os = "linux")]
    if std::env::var_os("GDK_BACKEND").is_none() && std::env::var_os("DISPLAY").is_some()
        && std::env::var_os("WAYLAND_DISPLAY").is_some() && std::env::var_os("RCADE_WAYLAND").is_none()
    {
        unsafe {
            std::env::set_var("GDK_BACKEND", "x11");
            std::env::set_var("RCADE_SET_GDK", "1");   // (emulators don't inherit it: play.rs)
        }
    }
    let args: Vec<String> = std::env::args().collect();
    if cfg!(debug_assertions) && std::env::var_os("RCADE_DNS_PROBE").is_some() {
        std::thread::spawn(|| {
            for when in [0u64, 10, 30] {
                std::thread::sleep(std::time::Duration::from_secs(when.saturating_sub(if when == 30 { 10 } else { 0 })));
                use std::net::ToSocketAddrs;
                let std_r = "api.github.com:443".to_socket_addrs().map(|a| a.count().to_string()).unwrap_or_else(|e| e.to_string());
                let rt = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
                let rq = rt.block_on(async { crate::net::client().head("https://api.github.com/").send().await.map(|r| r.status().to_string()).unwrap_or_else(|e| crate::net::why(&e)) });
                crate::config::log(&format!("dns probe t={when}s: std {std_r}; reqwest {rq}"));
            }
        });
    }
    if args.len() >= 4 && args[1] == "--play" {
        cli_play(&args[2], &args[3]);
    }
    // (a copy an update started: the old one first closes, see update::wait_for_previous)
    update::wait_for_previous();
    // (Linux: controllers the web view's table doesn't know at this firmware get its D-pad)
    #[cfg(target_os = "linux")]
    padmap::fix();
    // (then the previous RcadeStation.exe, which it ran from until now, can go)
    update::cleanup();
    let mut builder = tauri::Builder::default();
    // (an automated test runs beside the user's own app)
    if config::test_home().is_none() {
        builder = builder.plugin(tauri_plugin_single_instance::init(|app, _argv, _cwd| {
            // a second launch (or a link, through the deep-link plugin) focuses this one
            if let Some(w) = main_window(app) {
                let _ = w.unminimize();
                let _ = w.set_focus();
            }
        }));
    }
    builder
        .plugin(tauri_plugin_deep_link::init())
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .manage(AppState { cfg: Mutex::new(Config::load()), play: play::Shared::default(), granted: Mutex::new(vec![]), pending: Mutex::new(None), overlay: Mutex::new(false), restart_needed: Mutex::new(false), menu_servers: Mutex::new(Default::default()), engine: Mutex::new(None) })
        .invoke_handler(tauri::generate_handler![
            play, play_status, has_token, set_token, open_settings, app_info, update_check, update_install, update_status, toggle_fullscreen, is_fullscreen, quit_app, open_in_browser,
            get_config, set_server, save_config, emulator_list, install_emulator, ps3_online_status, ps3_online_setup, wiiu_online_status, wiiu_online_import, forget_server, open_server, change_server,
            overlay_info, overlay_action, overlay_set, overlay_favorite, overlay_controls, overlay_game,
            #[cfg(target_os = "linux")] rtc::rtc_new,
            #[cfg(target_os = "linux")] rtc::rtc_channel,
            #[cfg(target_os = "linux")] rtc::rtc_describe,
            #[cfg(target_os = "linux")] rtc::rtc_remote,
            #[cfg(target_os = "linux")] rtc::rtc_candidate,
            #[cfg(target_os = "linux")] rtc::rtc_send,
            #[cfg(target_os = "linux")] rtc::rtc_close_channel,
            #[cfg(target_os = "linux")] rtc::rtc_close,
            #[cfg(target_os = "linux")] rtc::rtc_rtt,
            engine_can, engine_step,
            engine_rom_tail, engine_start, engine_stop, engine_input, page_note, pad_feed, engine_pads, engine_key, engine_layout, engine_pause, engine_status, engine_call,
            engine_load_state, engine_option, engine_shader, engine_volume, engine_speed, engine_screenshot
        ])
        .setup(|app| {
            let _ = APP.set(app.handle().clone());
            // (testing: RUST_LOG=<target prefix>[,...] prints those crates' debug lines)
            if cfg!(debug_assertions) {
                if let Ok(spec) = std::env::var("RUST_LOG") {
                    struct L(Vec<String>);
                    impl log::Log for L {
                        fn enabled(&self, m: &log::Metadata) -> bool { self.0.iter().any(|p| m.target().starts_with(p.as_str())) }
                        fn log(&self, r: &log::Record) {
                            if self.enabled(r.metadata()) {
                                let t = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs_f64()).unwrap_or(0.0);
                                eprintln!("{t:.3} {} {}: {}", r.level(), r.target(), r.args());
                            }
                        }
                        fn flush(&self) {}
                    }
                    let l: &'static L = Box::leak(Box::new(L(spec.split(',').map(|s| s.trim().to_string()).collect())));
                    if log::set_logger(l).is_ok() { log::set_max_level(log::LevelFilter::Trace); }
                }
            }
            // (testing: RCADE_RT_WATCH=1 logs any stall of the async threads over 300 ms)
            if cfg!(debug_assertions) && std::env::var_os("RCADE_RT_WATCH").is_some() {
                for i in 0..4 {
                    tauri::async_runtime::spawn(async move {
                        loop {
                            let t = std::time::Instant::now();
                            tokio::time::sleep(std::time::Duration::from_millis(100)).await;
                            let ms = t.elapsed().as_millis();
                            if ms > 400 {
                                crate::config::log(&format!("rt watch {i}: stalled {ms} ms"));
                            }
                        }
                    });
                }
            }
            let handle = app.handle().clone();
            // AppImage and portable copies register rcadestation:// themselves (packages do it on install)
            #[cfg(any(target_os = "linux", windows))]
            {
                if config::test_home().is_none() {
                    let _ = app.deep_link().register_all();
                }
            }
            #[cfg(target_os = "linux")]
            appimage_menu_entry();
            let h2 = handle.clone();
            app.deep_link().on_open_url(move |ev| {
                for u in ev.urls() {
                    open_link(&h2, u.as_str());
                }
            });
            build_main(&handle)?;
            // test build: the game layer under the web page on Windows (--embed-test)
            #[cfg(windows)]
            if std::env::args().any(|a| a == "--embed-test") {
                if let Some(w) = main_window(&handle) {
                    let playing = std::env::args().any(|a| a == "--engine-test");
                    let _ = w.navigate(app_page(if playing { "spike.html?game" } else { "spike.html" }));
                    let _ = w.with_webview(|pw| embed::win::transparent_webview(&pw.controller()));
                    // --engine-test <core>::<game>: a game from the engine instead of the test picture
                    let args: Vec<String> = std::env::args().collect();
                    let game = args.iter().position(|a| a == "--engine-test").and_then(|i| args.get(i + 1)).and_then(|v| {
                        let (core, rom) = v.split_once("::")?;
                        let base = config::data_dir().join("engine-test");
                        Some(engine::start(engine::Spec {
                            core: core.into(),
                            rom: rom.into(),
                            system_dir: base.join("system"),
                            save_dir: base.join("saves"),
                            system: String::new(),
                            options: Default::default(),
                            rewind: false,
                            netplay: false,
                            link_rom: None,
                        }))
                    });
                    if let Ok(hwnd) = w.hwnd() {
                        let w2 = w.clone();
                        let report = move |msg: String| {
                            let _ = w2.eval(&format!("window.spikeFps && spikeFps({:?})", msg));
                        };
                        match game {
                            Some(g) => {
                                // the first Xbox controller plays it
                                let g2 = g.clone();
                                std::thread::spawn(move || loop {
                                    let held = pad::xinput_retropad(0).unwrap_or(0);
                                    g2.input.lock().unwrap()[0] = held;
                                    std::thread::sleep(std::time::Duration::from_millis(4));
                                });
                                embed::win::attach_engine(hwnd.0 as isize, g, report);
                            }
                            None => embed::win::attach(hwnd.0 as isize, report),
                        }
                    }
                }
            }
            // development: the test build of the game drawn under the web page (RCADE_SPIKE=1)
            #[cfg(all(debug_assertions, target_os = "linux"))]
            if std::env::var_os("RCADE_SPIKE").is_some() {
                if let Some(w) = main_window(&handle) {
                    let _ = w.navigate(app_page("spike.html"));
                    let snap = std::env::var("RCADE_SPIKE_PNG").ok();
                    // RCADE_ENGINE_TEST=<core>::<game>: a game from the engine instead of the test picture
                    let src = std::env::var("RCADE_ENGINE_TEST").ok().and_then(|v| {
                        let (core, rom) = v.split_once("::")?;
                        let base = config::data_dir().join("engine-test");
                        Some(engine::start(engine::Spec {
                            core: core.into(),
                            rom: rom.into(),
                            system_dir: base.join("system"),
                            save_dir: base.join("saves"),
                            system: String::new(),
                            options: Default::default(),
                            rewind: false,
                            netplay: false,
                            link_rom: None,
                        }))
                    });
                    // press Start now and then, so the test gets past the title screen
                    if let Some(s) = src.clone() {
                        std::thread::spawn(move || loop {
                            std::thread::sleep(std::time::Duration::from_millis(2500));
                            s.input.lock().unwrap()[0] = 1 << 3;
                            std::thread::sleep(std::time::Duration::from_millis(150));
                            s.input.lock().unwrap()[0] = 0;
                            eprintln!("engine: {:.1} frames/s", *s.fps.lock().unwrap());
                        });
                    }
                    let _ = w.with_webview(move |pw| {
                        let test = src.is_none();
                        embed::linux::attach(pw.inner(), snap, std::rc::Rc::new(move || src.clone()), test)
                    });
                }
            }
            // the Guide button while a game runs in its emulator
            let hp = handle.clone();
            pad::watch(move |p| on_pad(&hp, p));
            // development: controller presses from a file, one name a line (automated tests)
            #[cfg(debug_assertions)]
            if let Ok(fifo) = std::env::var("RCADE_TEST_PAD") {
                let h = handle.clone();
                std::thread::spawn(move || loop {
                    use std::io::BufRead;
                    let Ok(f) = std::fs::File::open(&fifo) else { return };
                    for line in std::io::BufReader::new(f).lines().map_while(Result::ok) {
                        let p = match line.trim() {
                            "guide" => pad::Pad::Guide,
                            "up" => pad::Pad::Up,
                            "down" => pad::Pad::Down,
                            "accept" => pad::Pad::Accept,
                            "back" => pad::Pad::Back,
                            _ => continue,
                        };
                        eprintln!("test pad: {line}");
                        on_pad(&h, p);
                    }
                });
            }
            // development: drive the running game from files in a folder (automated tests over
            // two machines): "<name>.cmd" holds lines "press <button> [ms]", "wait <ms>" or
            // "shot <file>" (the newest frame as a PNG in the folder); it's renamed .done after
            #[cfg(windows)]
            pad::watch_unseen(handle.clone());
            #[cfg(debug_assertions)]
            if let Ok(dir) = std::env::var("RCADE_TEST_DRIVE") {
                let h = handle.clone();
                std::thread::spawn(move || test_drive(h, std::path::PathBuf::from(dir)));
            }
            // a saved server that can't be reached: show the connect page (with the address and the error) instead of a blank window
            let saved = handle.state::<AppState>().cfg.lock().unwrap().server.clone();
            if let Some(server) = saved {
                let h = handle.clone();
                tauri::async_runtime::spawn(async move {
                    if let Err(e) = check_server(&server).await {
                        show_connect(&h, Some(&e));
                    }
                });
            }
            // development: run a script in the window once it has loaded (automated tests)
            #[cfg(debug_assertions)]
            if let Ok(js) = std::env::var("RCADE_TEST_EVAL") {
                let h = handle.clone();
                // (debug) every 3 s, so a script can carry on after a page change (it guards itself)
                tauri::async_runtime::spawn(async move {
                    tokio::time::sleep(std::time::Duration::from_secs(6)).await;
                    loop {
                        if let Some(w) = main_window(&h) {
                            let _ = w.eval(&js);
                        }
                        tokio::time::sleep(std::time::Duration::from_secs(3)).await;
                    }
                });
            }
            // started by a link
            if let Ok(Some(urls)) = app.deep_link().get_current() {
                for u in urls {
                    open_link(&handle, u.as_str());
                }
            }
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running RcadeStation");
}

static TEST_DRIVE_HOLD: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);

/// RCADE_TEST_DRIVE (debug builds): see where it starts.
#[cfg(debug_assertions)]
fn test_drive(app: AppHandle, dir: std::path::PathBuf) {
    const BUTTONS: [(&str, u16); 12] = [("b", 0), ("y", 1), ("select", 2), ("start", 3), ("up", 4), ("down", 5),
        ("left", 6), ("right", 7), ("a", 8), ("x", 9), ("l", 10), ("r", 11)];
    let _ = std::fs::create_dir_all(&dir);
    loop {
        std::thread::sleep(std::time::Duration::from_millis(200));
        let Ok(rd) = std::fs::read_dir(&dir) else { continue };
        let mut cmds: Vec<_> = rd.filter_map(|e| e.ok()).map(|e| e.path()).filter(|p| p.extension().is_some_and(|x| x == "cmd")).collect();
        cmds.sort();
        for path in cmds {
            let text = std::fs::read_to_string(&path).unwrap_or_default();
            let mut log = String::new();
            for line in text.lines() {
                let w: Vec<&str> = line.split_whitespace().collect();
                let Ok(g) = current_engine(&app) else { log.push_str("no game\n"); break };
                TEST_DRIVE_HOLD.store(true, std::sync::atomic::Ordering::Relaxed);
                match w.as_slice() {
                    ["press", b, rest @ ..] => {
                        let bits = b.split('+').filter_map(|n| BUTTONS.iter().find(|x| x.0 == n)).fold(0u16, |m, x| m | 1 << x.1);
                        let ms: u64 = rest.first().and_then(|v| v.parse().ok()).unwrap_or(120);
                        let end = std::time::Instant::now() + std::time::Duration::from_millis(ms);
                        while std::time::Instant::now() < end {
                            g.input.lock().unwrap()[0] = bits;   // (again and again: the page sends its own)
                            std::thread::sleep(std::time::Duration::from_millis(8));
                        }
                        g.input.lock().unwrap()[0] = 0;
                        std::thread::sleep(std::time::Duration::from_millis(150));
                    }
                    ["wait", ms] => std::thread::sleep(std::time::Duration::from_millis(ms.parse().unwrap_or(0))),
                    // (the left stick, -32768..32767, for menus that ignore the D-pad)
                    ["stick", x, y, rest @ ..] => {
                        let (x, y): (i16, i16) = (x.parse().unwrap_or(0), y.parse().unwrap_or(0));
                        let ms: u64 = rest.first().and_then(|v| v.parse().ok()).unwrap_or(200);
                        let end = std::time::Instant::now() + std::time::Duration::from_millis(ms);
                        while std::time::Instant::now() < end {
                            let mut a = g.analog.lock().unwrap();
                            a[0][0] = x;
                            a[0][1] = y;
                            drop(a);
                            std::thread::sleep(std::time::Duration::from_millis(8));
                        }
                        let mut a = g.analog.lock().unwrap();
                        a[0][0] = 0;
                        a[0][1] = 0;
                        drop(a);
                        std::thread::sleep(std::time::Duration::from_millis(150));
                    }
                    ["shot", name] => {
                        let f = g.frame.lock().unwrap();
                        let out = dir.join(name);
                        let ok = std::fs::File::create(&out).ok().map(|file| {
                            let mut enc = png::Encoder::new(std::io::BufWriter::new(file), f.width as u32, f.height as u32);
                            enc.set_color(png::ColorType::Rgba);
                            enc.set_depth(png::BitDepth::Eight);
                            enc.write_header().and_then(|mut w| w.write_image_data(&f.rgba)).is_ok()
                        });
                        log.push_str(&format!("shot {name} {}x{} {:?}\n", f.width, f.height, ok));
                    }
                    _ => {}
                }
            }
            TEST_DRIVE_HOLD.store(false, std::sync::atomic::Ordering::Relaxed);
            let _ = std::fs::write(path.with_extension("done"), log);
            let _ = std::fs::remove_file(&path);
        }
    }
}
