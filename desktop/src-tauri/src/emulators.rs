//! The native emulators: where each comes from, how to find an installed
//! copy, and how to install the official build when there's none.
//!
//! Nothing is bundled: the app downloads each project's own release (or uses
//! the one already on the PC), so every emulator stays its project's work,
//! under its own license.

use crate::config::{data_dir, Config};
use crate::net;
use serde::Serialize;
use std::path::{Path, PathBuf};

#[derive(Clone, Copy, Debug)]
pub enum Source {
    /// Latest GitHub release; asset names matched per OS ("" = no build for this OS).
    GitHub { repo: &'static str, linux: &'static str, windows: &'static str },
    /// libretro's buildbot (stable RetroArch).
    RetroArch,
    /// dolphin-emu.org's release builds (Windows); Linux has no official build: Flatpak or the distro's.
    Dolphin,
    /// Latest release on a Forgejo server (`api`: its repo's API address), asset names matched per OS.
    Forgejo { api: &'static str, linux: &'static str, windows: &'static str },
}

#[derive(Clone, Copy, Debug)]
pub struct Emu {
    pub id: &'static str,
    pub name: &'static str,
    pub site: &'static str,
    pub systems: &'static [&'static str],
    pub source: Source,
    /// Commands an install from the distro would put on PATH.
    pub commands: &'static [&'static str],
    /// Flathub id.
    pub flatpak: Option<&'static str>,
    /// File inside a Windows archive (lowercase).
    pub win_exe: &'static str,
}

pub const EMUS: &[Emu] = &[
    Emu {
        id: "retroarch",
        name: "RetroArch",
        site: "https://www.retroarch.com",
        systems: &["every browser system", "dc"],
        source: Source::RetroArch,
        commands: &["retroarch"],
        flatpak: Some("org.libretro.RetroArch"),
        win_exe: "retroarch.exe",
    },
    Emu {
        id: "pcsx2",
        name: "PCSX2",
        site: "https://pcsx2.net",
        systems: &["ps2"],
        source: Source::GitHub { repo: "PCSX2/pcsx2", linux: r"(?i)linux-appimage-x64-qt\.appimage$", windows: r"(?i)windows-x64-qt\.7z$" },
        commands: &["pcsx2-qt", "pcsx2"],
        flatpak: Some("net.pcsx2.PCSX2"),
        win_exe: "pcsx2-qt.exe",
    },
    Emu {
        id: "dolphin",
        name: "Dolphin",
        site: "https://dolphin-emu.org",
        systems: &["gc", "wii"],
        source: Source::Dolphin,
        commands: &["dolphin-emu"],
        flatpak: Some("org.DolphinEmu.dolphin-emu"),
        win_exe: "dolphin.exe",
    },
    Emu {
        id: "rpcs3",
        name: "RPCS3",
        site: "https://rpcs3.net",
        systems: &["ps3"],
        source: Source::GitHub { repo: "RPCS3/rpcs3-binaries-linux", linux: r"(?i)linux64\.appimage$", windows: "" },
        commands: &["rpcs3"],
        flatpak: Some("net.rpcs3.RPCS3"),
        win_exe: "rpcs3.exe",
    },
    Emu {
        id: "cemu",
        name: "Cemu",
        site: "https://cemu.info",
        systems: &["wiiu"],
        source: Source::GitHub { repo: "cemu-project/Cemu", linux: r"(?i)x86_64\.appimage$", windows: r"(?i)windows-x64\.zip$" },
        commands: &["cemu", "Cemu"],
        flatpak: Some("info.cemu.Cemu"),
        win_exe: "cemu.exe",
    },
    Emu {
        id: "eden",
        name: "Eden",
        site: "https://eden-emu.dev",
        systems: &["switch"],
        source: Source::Forgejo {
            api: "https://git.eden-emu.dev/api/v1/repos/eden-emu/eden",
            linux: r"(?i)^Eden-Linux-v[0-9.]+-amd64-clang-pgo\.AppImage$",
            windows: r"(?i)^Eden-Windows-v[0-9.]+-amd64-clang-pgo\.zip$",
        },
        // (the app's own copy only: a player's own Eden keeps its settings to itself)
        commands: &[],
        flatpak: None,
        win_exe: "eden.exe",
    },
    Emu {
        id: "xemu",
        name: "xemu",
        site: "https://xemu.app",
        systems: &["xbox"],
        source: Source::GitHub { repo: "xemu-project/xemu", linux: r"(?i)^xemu-[0-9.]+-x86_64\.appimage$", windows: r"(?i)win-x86_64-release\.zip$" },
        commands: &["xemu"],
        flatpak: Some("app.xemu.xemu"),
        win_exe: "xemu.exe",
    },
];

/// RPCS3 publishes Windows builds from a repository of their own.
const RPCS3_WIN_REPO: &str = "RPCS3/rpcs3-binaries-win";
const RPCS3_WIN_ASSET: &str = r"(?i)win64.*\.7z$";

/// The emulator a desktop-only system runs with (the server's "desktop" name).
pub fn for_desktop_name(name: &str) -> Option<&'static Emu> {
    let id = match name.to_ascii_lowercase().as_str() {
        "pcsx2" => "pcsx2",
        "dolphin" => "dolphin",
        "rpcs3" => "rpcs3",
        "cemu" => "cemu",
        "xemu" => "xemu",
        "eden" => "eden",
        "flycast" => "retroarch", // Dreamcast: the Flycast core in RetroArch
        _ => return None,
    };
    by_id(id)
}

pub fn by_id(id: &str) -> Option<&'static Emu> {
    EMUS.iter().find(|e| e.id == id)
}

/// How to start an emulator: a program plus leading arguments ("flatpak run X").
#[derive(Clone, Debug, Serialize)]
pub struct Launcher {
    pub program: PathBuf,
    pub pre_args: Vec<String>,
    /// "yours" (set in settings), "installed" (by this app), "system", "flatpak"
    pub kind: &'static str,
}

pub fn install_dir(e: &Emu) -> PathBuf {
    data_dir().join("emulators").join(e.id)
}

fn which(cmd: &str) -> Option<PathBuf> {
    let path = std::env::var_os("PATH")?;
    for d in std::env::split_paths(&path) {
        let p = d.join(cmd);
        if p.is_file() {
            return Some(p);
        }
        #[cfg(windows)]
        {
            let p = d.join(format!("{cmd}.exe"));
            if p.is_file() {
                return Some(p);
            }
        }
    }
    None
}

fn flatpak_has(app: &str) -> bool {
    if cfg!(windows) {
        return false;
    }
    std::process::Command::new("flatpak")
        .args(["info", app])
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null())
        .status()
        .map(|s| s.success())
        .unwrap_or(false)
}

/// The program this app installed for an emulator, if any.
fn installed_program(e: &Emu) -> Option<PathBuf> {
    let dir = install_dir(e);
    if !dir.is_dir() {
        return None;
    }
    if cfg!(windows) {
        let exe = e.win_exe;
        net::find_file(&dir, &|n| n == exe)
    } else {
        net::find_file(&dir, &|n| n.ends_with(".appimage"))
    }
}

/// Find an emulator: the user's own choice first, then the one this app
/// installed, then the distro's, then Flatpak.
pub fn locate(cfg: &Config, e: &Emu) -> Option<Launcher> {
    if let Some(p) = cfg.emulator_paths.get(e.id) {
        if p.is_file() {
            return Some(Launcher { program: p.clone(), pre_args: vec![], kind: "yours" });
        }
    }
    if let Some(p) = installed_program(e) {
        return Some(Launcher { program: p, pre_args: vec![], kind: "installed" });
    }
    for c in e.commands {
        if let Some(p) = which(c) {
            return Some(Launcher { program: p, pre_args: vec![], kind: "system" });
        }
    }
    if let Some(app) = e.flatpak {
        if flatpak_has(app) {
            return Some(Launcher {
                program: PathBuf::from("flatpak"),
                pre_args: vec!["run".into(), "--filesystem=host".into(), app.into()],
                kind: "flatpak",
            });
        }
    }
    None
}

/// The emulator a game is played with: the user's own choice in Settings, else
/// the app's own copy (installed now if it can be), so a game never runs with
/// the settings of an emulator the player set up for themselves. Only an
/// emulator the app can't install here comes from the system or Flatpak.
pub fn locate_for_play(cfg: &Config, e: &Emu) -> Option<Launcher> {
    if let Some(p) = cfg.emulator_paths.get(e.id) {
        if p.is_file() {
            return Some(Launcher { program: p.clone(), pre_args: vec![], kind: "yours" });
        }
    }
    if let Some(p) = installed_program(e) {
        return Some(Launcher { program: p, pre_args: vec![], kind: "installed" });
    }
    if installable(e) {
        return None;
    }
    locate(cfg, e)
}

/// The folder with the app's RetroArch's own files (controller profiles, assets).
pub fn retroarch_home(l: &Launcher) -> Option<PathBuf> {
    if l.kind != "installed" {
        return None;
    }
    if cfg!(windows) {
        return l.program.parent().map(Path::to_path_buf);
    }
    // the Linux build is an AppImage with a "portable home" beside it
    let mut home = l.program.clone().into_os_string();
    home.push(".home");
    Some(PathBuf::from(home).join(".config").join("retroarch"))
}

/// Many of RetroArch's controller profiles open its menu with the Guide
/// button; in the app's copy, that button opens RcadeStation's menu instead.
pub fn retroarch_no_menu_button(autoconfig: &Path) {
    let mark = autoconfig.join(".rcade-no-menu-button");
    if mark.exists() {
        return;
    }
    fn walk(d: &Path) {
        for e in std::fs::read_dir(d).into_iter().flatten().flatten() {
            let p = e.path();
            if p.is_dir() {
                walk(&p);
            } else if p.extension().map(|x| x == "cfg").unwrap_or(false) {
                if let Ok(t) = std::fs::read_to_string(&p) {
                    if t.contains("input_menu_toggle") {
                        let kept: Vec<&str> = t.lines().filter(|l| !l.trim_start().starts_with("input_menu_toggle")).collect();
                        let _ = std::fs::write(&p, kept.join("\n") + "\n");
                    }
                }
            }
        }
    }
    walk(autoconfig);
    let _ = std::fs::write(mark, b"");
}

/// Whether the app can install this emulator itself on this OS.
pub fn installable(e: &Emu) -> bool {
    match e.source {
        Source::RetroArch => true,
        Source::Dolphin => cfg!(windows),
        Source::Forgejo { linux, windows, .. } => if cfg!(windows) { !windows.is_empty() } else { !linux.is_empty() },
        Source::GitHub { linux, windows, .. } => {
            if cfg!(windows) {
                !windows.is_empty() || e.id == "rpcs3"
            } else {
                !linux.is_empty()
            }
        }
    }
}

async fn github_asset(http: &reqwest::Client, repo: &str, pattern: &str) -> Result<(String, String), String> {
    let url = format!("https://api.github.com/repos/{repo}/releases/latest");
    let rel: serde_json::Value = http
        .get(&url)
        .header("Accept", "application/vnd.github+json")
        .send()
        .await
        .map_err(|e| format!("Couldn't reach GitHub ({})", net::why(&e)))?
        .error_for_status()
        .map_err(|e| format!("Couldn't ask GitHub for the latest {repo}: {e}"))?
        .json()
        .await
        .map_err(|e| e.to_string())?;
    let re = regex::Regex::new(pattern).unwrap();
    for a in rel["assets"].as_array().into_iter().flatten() {
        let name = a["name"].as_str().unwrap_or("");
        if re.is_match(name) {
            return Ok((name.to_string(), a["browser_download_url"].as_str().unwrap_or("").to_string()));
        }
    }
    Err(format!("The latest {repo} release has no build for this PC"))
}

async fn forgejo_asset(http: &reqwest::Client, api: &str, pattern: &str) -> Result<(String, String), String> {
    let host = api.split('/').nth(2).unwrap_or(api);
    let rel: serde_json::Value = http
        .get(format!("{api}/releases/latest"))
        .send()
        .await
        .map_err(|e| format!("Couldn't reach {host} ({})", net::why(&e)))?
        .error_for_status()
        .map_err(|e| format!("Couldn't ask {host} for its latest release: {e}"))?
        .json()
        .await
        .map_err(|e| e.to_string())?;
    let re = regex::Regex::new(pattern).unwrap();
    for a in rel["assets"].as_array().into_iter().flatten() {
        let name = a["name"].as_str().unwrap_or("");
        if re.is_match(name) {
            return Ok((name.to_string(), a["browser_download_url"].as_str().unwrap_or("").to_string()));
        }
    }
    Err(format!("The latest release on {host} has no build for this PC"))
}

async fn retroarch_url(http: &reqwest::Client) -> Result<(String, String), String> {
    let html = http
        .get("https://buildbot.libretro.com/stable/")
        .send()
        .await
        .map_err(|e| e.to_string())?
        .text()
        .await
        .map_err(|e| e.to_string())?;
    let re = regex::Regex::new(r#"/stable/(\d+)\.(\d+)\.(\d+)/"#).unwrap();
    let best = re
        .captures_iter(&html)
        .filter_map(|c| Some((c[1].parse::<u32>().ok()?, c[2].parse::<u32>().ok()?, c[3].parse::<u32>().ok()?)))
        .max()
        .ok_or("Couldn't find the latest RetroArch")?;
    let v = format!("{}.{}.{}", best.0, best.1, best.2);
    let os = if cfg!(windows) { "windows" } else { "linux" };
    Ok(("RetroArch.7z".into(), format!("https://buildbot.libretro.com/stable/{v}/{os}/x86_64/RetroArch.7z")))
}

async fn dolphin_url(http: &reqwest::Client) -> Result<(String, String), String> {
    let html = http
        .get("https://dolphin-emu.org/download/")
        .send()
        .await
        .map_err(|e| e.to_string())?
        .text()
        .await
        .map_err(|e| e.to_string())?;
    let re = regex::Regex::new(r#"https://dl\.dolphin-emu\.org/releases/(\d+)/dolphin-[\w.-]+-x64\.7z"#).unwrap();
    let best = re
        .captures_iter(&html)
        .max_by_key(|c| c[1].parse::<u64>().unwrap_or(0))
        .ok_or("Couldn't find the latest Dolphin release")?;
    let url = best[0].to_string();
    let name = url.rsplit('/').next().unwrap_or("dolphin.7z").to_string();
    Ok((name, url))
}

/// Download and unpack the official build into the app's emulators folder.
pub async fn install(e: &Emu, progress: &net::Progress) -> Result<PathBuf, String> {
    if !installable(e) {
        return Err(if cfg!(windows) {
            format!("{} has no Windows build to install automatically. Install it from {} and choose it in Settings.", e.name, e.site)
        } else {
            format!(
                "{} has no official Linux download. Install it from your distribution or Flathub ({}), then try again.",
                e.name,
                e.flatpak.unwrap_or(e.site)
            )
        });
    }
    let http = net::client();
    let (name, url) = match e.source {
        Source::RetroArch => retroarch_url(&http).await?,
        Source::Dolphin => dolphin_url(&http).await?,
        Source::Forgejo { api, linux, windows } => forgejo_asset(&http, api, if cfg!(windows) { windows } else { linux }).await?,
        Source::GitHub { repo, linux, windows } => {
            if cfg!(windows) {
                if e.id == "rpcs3" {
                    github_asset(&http, RPCS3_WIN_REPO, RPCS3_WIN_ASSET).await?
                } else {
                    github_asset(&http, repo, windows).await?
                }
            } else {
                github_asset(&http, repo, linux).await?
            }
        }
    };
    let dir = install_dir(e);
    let tmp = dir.with_extension("new");
    let _ = tokio::fs::remove_dir_all(&tmp).await;
    tokio::fs::create_dir_all(&tmp).await.map_err(|e| e.to_string())?;
    let file = tmp.join(&name);
    let total = net::remote_size(&http, &url, None).await;
    net::download(&http, &url, None, &file, progress, 0, total).await?;
    let lower = name.to_ascii_lowercase();
    if lower.ends_with(".7z") || lower.ends_with(".zip") {
        let (f, t) = (file.clone(), tmp.clone());
        tokio::task::spawn_blocking(move || net::extract(&f, &t)).await.map_err(|e| e.to_string())??;
        let _ = tokio::fs::remove_file(&file).await;
    }
    if let Some(app) = net::find_file(&tmp, &|n| n.ends_with(".appimage")) {
        net::make_executable(&app);
    }
    // PCSX2 keeps its settings and BIOS beside it ("portable") in the app's copy on Windows
    if cfg!(windows) && e.id == "pcsx2" {
        if let Some(exe) = net::find_file(&tmp, &|n| n == "pcsx2-qt.exe") {
            let _ = std::fs::write(exe.with_file_name("portable.txt"), b"");
        }
    }
    let _ = tokio::fs::remove_dir_all(&dir).await;
    tokio::fs::rename(&tmp, &dir).await.map_err(|e| e.to_string())?;
    installed_program(e).ok_or_else(|| format!("{} was downloaded, but its program wasn't found in it", e.name))
}

/// A libretro core for RetroArch, from the buildbot, kept in the app's cores folder.
pub async fn ensure_core(core: &str, _progress: &net::Progress) -> Result<PathBuf, String> {
    // (this once fetched libretro's nightly builds; RcadeStation only runs cores it built itself,
    // which the app's engine gets from the server)
    let ext = if cfg!(windows) { "dll" } else { "so" };
    let file = data_dir().join("emulators").join("cores").join(format!("{core}_libretro.{ext}"));
    if file.is_file() {
        return Ok(file);
    }
    Err("This game plays in the app's built-in player: open it from the game's page.".into())
}

/// The libretro core for a browser system, by the server's core name. The
/// same cores as in the browser, so saves move freely between the two.
pub fn libretro_core(server_core: &str, system: &str) -> Option<String> {
    if system == "dc" {
        return Some("flycast".into());
    }
    let c = match server_core {
        "" | "dosbox_pure" => return None,
        "beetle_vb" => "mednafen_vb",
        other => other,
    };
    Some(c.to_string())
}

#[derive(Serialize)]
pub struct EmuStatus {
    pub id: &'static str,
    pub name: &'static str,
    pub site: &'static str,
    pub systems: Vec<&'static str>,
    pub found: Option<Launcher>,
    pub installable: bool,
}

pub fn status(cfg: &Config) -> Vec<EmuStatus> {
    EMUS.iter()
        .map(|e| EmuStatus {
            id: e.id,
            name: e.name,
            site: e.site,
            systems: e.systems.to_vec(),
            found: locate(cfg, e),
            installable: installable(e),
        })
        .collect()
}

/// Settings files of the emulators we prepare (PCSX2's BIOS), set only where unset.
pub fn ini_set_missing(path: &Path, section: &str, key: &str, value: &str) -> std::io::Result<()> {
    let text = std::fs::read_to_string(path).unwrap_or_default();
    let mut out = Vec::new();
    let mut in_sec = false;
    let mut found_sec = false;
    let mut done = false;
    for line in text.lines() {
        let t = line.trim();
        if t.starts_with('[') && t.ends_with(']') {
            if in_sec && !done {
                out.push(format!("{key} = {value}"));
                done = true;
            }
            in_sec = &t[1..t.len() - 1] == section;
            found_sec |= in_sec;
        } else if in_sec && !done {
            if let Some((k, v)) = t.split_once('=') {
                if k.trim() == key {
                    done = true;
                    if v.trim().is_empty() {
                        out.push(format!("{key} = {value}"));
                        continue;
                    }
                }
            }
        }
        out.push(line.to_string());
    }
    if !done {
        if !found_sec {
            out.push(format!("[{section}]"));
        }
        out.push(format!("{key} = {value}"));
    }
    if let Some(d) = path.parent() {
        std::fs::create_dir_all(d)?;
    }
    std::fs::write(path, out.join("\n") + "\n")
}
