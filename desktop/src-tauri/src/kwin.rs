//! Bringing the app's own windows (the Guide menu, the loading curtain) in front of a full-screen
//! emulator on KDE Plasma under Wayland. There an active full-screen window sits above every
//! "always on top" window, and Wayland lets no program take the focus by itself (a controller
//! press gives the app no right to it), so the menu would open behind the game. KWin's own
//! scripting interface may: a short script makes the window active, which drops the game below
//! it; another gives the focus back to the game afterwards. Elsewhere this does nothing.

#[cfg(target_os = "linux")]
fn on_kde_wayland() -> bool {
    std::env::var("WAYLAND_DISPLAY").is_ok()
        && std::env::var("XDG_CURRENT_DESKTOP").is_ok_and(|d| d.to_uppercase().contains("KDE"))
}

/// Run a KWin script (JavaScript); errors are only logged.
#[cfg(target_os = "linux")]
fn run(name: &str, js: &str) {
    let dir = std::env::temp_dir().join(format!("rcadestation-kwin-{}", std::process::id()));
    let _ = std::fs::create_dir_all(&dir);
    let path = dir.join(format!("{name}.js"));
    if std::fs::write(&path, js).is_err() {
        return;
    }
    let name = format!("rcadestation-{name}");
    let send = |args: &[&str]| {
        std::process::Command::new("dbus-send")
            .args(["--session", "--print-reply", "--dest=org.kde.KWin"])
            .args(args)
            .output()
    };
    // (a script of the same name still loaded from last time would refuse the new one)
    let _ = send(&["/Scripting", "org.kde.kwin.Scripting.unloadScript", &format!("string:{name}")]);
    let Ok(out) = send(&["/Scripting", "org.kde.kwin.Scripting.loadScript", &format!("string:{}", path.display()), &format!("string:{name}")]) else {
        crate::config::log("kwin: dbus-send not found");
        return;
    };
    let text = String::from_utf8_lossy(&out.stdout);
    let Some(id) = text.split_whitespace().skip_while(|w| *w != "int32").nth(1) else {
        crate::config::log(&format!("kwin: script not loaded: {}", String::from_utf8_lossy(&out.stderr).trim()));
        return;
    };
    // (KWin 6 names the script's object /Scripting/Script<id>; KWin 5 used /<id>)
    if send(&[&format!("/Scripting/Script{id}"), "org.kde.kwin.Script.run"]).is_ok_and(|o| !o.status.success()) {
        let _ = send(&[&format!("/{id}"), "org.kde.kwin.Script.run"]);
    }
    let _ = send(&["/Scripting", "org.kde.kwin.Scripting.unloadScript", &format!("string:{name}")]);
}

/// The JavaScript list of every window KWin has (KWin 6 and 5).
#[cfg(target_os = "linux")]
const WINDOWS: &str = "(workspace.windowList ? workspace.windowList() : workspace.clientList())";
#[cfg(target_os = "linux")]
const ACTIVATE: &str = "function act(w){ if (workspace.activeWindow !== undefined) workspace.activeWindow = w; else workspace.activeClient = w; }";

/// Make the app's window with this exact title the active one (in front of a full-screen game).
/// `under`: the game's processes, whose window is raised just below it (seen through the menu,
/// not the app's own window).
pub fn bring_forward(title: &str, under: &[u32]) {
    #[cfg(target_os = "linux")]
    if on_kde_wayland() {
        let t = serde_json::to_string(title).unwrap_or_default();
        let pid = std::process::id();
        // (the game below the menu, seen through it: the app's main window under it for now;
        // KWin won't raise another program's window above the active one's)
        let below = if under.is_empty() { String::new() } else { format!("for (const w of {WINDOWS}) if (w.pid === {pid} && w.caption !== {t} && w.normalWindow !== false) w.minimized = true;") };
        run("forward", &format!("{ACTIVATE}\nfor (const w of {WINDOWS}) if (w.caption === {t} && w.pid === {pid}) act(w);\n{below}"));
    }
    #[cfg(not(target_os = "linux"))]
    let _ = (title, under);
}

/// Give the focus back to the emulator: the window of one of these processes (its process
/// group), full screen ones first.
pub fn give_back(pids: &[u32]) {
    #[cfg(target_os = "linux")]
    if on_kde_wayland() && !pids.is_empty() {
        let list = serde_json::to_string(pids).unwrap_or_default();
        let me = std::process::id();
        run("back", &format!("{ACTIVATE}\nfor (const w of {WINDOWS}) if (w.pid === {me}) w.minimized = false;\nconst p = {list}; let best = null;\nfor (const w of {WINDOWS}) if (p.indexOf(w.pid) >= 0 && w.normalWindow !== false && (!best || (w.fullScreen && !best.fullScreen))) best = w;\nif (best) act(best);"));
    }
    #[cfg(not(target_os = "linux"))]
    let _ = pids;
}

/// The app's windows back in their normal layer (a game that ended with the menu open).
pub fn restore() {
    #[cfg(target_os = "linux")]
    if on_kde_wayland() {
        let me = std::process::id();
        run("restore", &format!("for (const w of {WINDOWS}) if (w.pid === {me}) w.minimized = false;"));
    }
}

/// The processes of a process group (an emulator started in a group of its own).
pub fn group_pids(pgid: u32) -> Vec<u32> {
    let mut out = vec![pgid];
    #[cfg(target_os = "linux")]
    if let Ok(rd) = std::fs::read_dir("/proc") {
        for e in rd.flatten() {
            let Some(pid) = e.file_name().to_str().and_then(|s| s.parse::<u32>().ok()) else { continue };
            // (stat: "pid (comm) state ppid pgrp ...": after the last ')')
            if let Ok(s) = std::fs::read_to_string(format!("/proc/{pid}/stat")) {
                if let Some(rest) = s.rsplit_once(')').map(|x| x.1) {
                    if rest.split_whitespace().nth(2).and_then(|g| g.parse::<u32>().ok()) == Some(pgid) && pid != pgid {
                        out.push(pid);
                    }
                }
            }
        }
    }
    out
}
