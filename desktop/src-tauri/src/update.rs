//! Updating the app from its server: the server hands out the app's files (Settings → its
//! data/desktop folder, api_library.desktop_downloads); the app compares the newest one for
//! the way it was installed with its own version, and on the player's click downloads it,
//! checks its SHA-256 and puts it in place, then starts the new version.
//!   Windows installer: the new installer, progress bar only, restarts the app (/P /R)
//!   Windows portable (zip): the new RcadeStation.exe swapped in beside the running one
//!   Linux AppImage: the new AppImage written over the old file ($APPIMAGE)
//!   Linux .deb / .rpm: installed through the system's password prompt (pkexec)

use std::path::{Path, PathBuf};
use std::sync::Mutex;

use sha2::Digest;

#[derive(Clone, Debug, PartialEq)]
pub enum Kind {
    Installer,
    Portable,
    AppImage,
    Deb,
    Rpm,
    /// built by hand (cargo run), or a package this app can't update itself
    Other,
}

impl Kind {
    /// The server's name for the file that updates this kind (desktop_downloads "kind").
    fn server_kind(&self) -> Option<&'static str> {
        match self {
            Kind::Installer => Some("installer"),
            Kind::Portable => Some("portable"),
            Kind::AppImage => Some("appimage"),
            Kind::Deb => Some("deb"),
            Kind::Rpm => Some("rpm"),
            Kind::Other => None,
        }
    }
}

/// How this copy of the app was installed.
pub fn kind() -> Kind {
    // (automated tests, debug builds only: act as an installed kind, RCADE_TEST_UPDATE_KIND)
    if cfg!(debug_assertions) {
        match std::env::var("RCADE_TEST_UPDATE_KIND").as_deref() {
            Ok("portable") => return Kind::Portable,
            Ok("appimage") => return Kind::AppImage,
            _ => {}
        }
    }
    let exe = std::env::current_exe().unwrap_or_default();
    if cfg!(windows) {
        if exe.parent().map(|d| d.join("uninstall.exe").is_file()).unwrap_or(false) {
            return Kind::Installer;
        }
        if cfg!(debug_assertions) {
            return Kind::Other;
        }
        return Kind::Portable;
    }
    if std::env::var_os("APPIMAGE").is_some() {
        return Kind::AppImage;
    }
    let owned = |cmd: &str, args: &[&str]| {
        std::process::Command::new(cmd).args(args).output().map(|o| o.status.success()).unwrap_or(false)
    };
    if exe.starts_with("/usr") {
        if owned("dpkg-query", &["-W", "rcade-station"]) {
            return Kind::Deb;
        }
        if owned("rpm", &["-q", "rcade-station"]) {
            return Kind::Rpm;
        }
    }
    Kind::Other
}

/// Version order: 0.2.0-alpha.2 < 0.2.0-alpha.10 < 0.2.0-beta.1 < 0.2.0 < 0.2.1
/// (pre-release parts: words compare as words, numbers as numbers).
fn vkey(v: &str) -> (Vec<u64>, u8, Vec<(String, u64)>) {
    let (core, pre) = v.split_once('-').unwrap_or((v, ""));
    let nums = core.split('.').map(|x| x.parse().unwrap_or(0)).collect();
    if pre.is_empty() {
        return (nums, 1, vec![]);
    }
    let parts = pre
        .split('.')
        .map(|p| match p.parse::<u64>() {
            Ok(n) => (String::new(), n),
            Err(_) => (p.to_string(), 0),
        })
        .collect();
    (nums, 0, parts)
}

pub fn newer(theirs: &str, mine: &str) -> bool {
    vkey(theirs) > vkey(mine)
}

#[derive(Clone, Debug, serde::Serialize)]
pub struct Offer {
    pub version: String,
    pub current: String,
    pub name: String,
    pub size: u64,
    /// installs by itself (every kind but the packages, which need the user's password)
    pub auto: bool,
    #[serde(skip)]
    pub url: String,
    #[serde(skip)]
    pub sha256: String,
}

pub static OFFER: Mutex<Option<Offer>> = Mutex::new(None);
pub static STATE: Mutex<(String, u64, u64)> = Mutex::new((String::new(), 0, 0)); // stage, done, total

fn os() -> &'static str {
    if cfg!(windows) { "windows" } else { "linux" }
}

/// Asks the server whether there's a newer app for this PC.
pub async fn check(server: &str, token: &str) -> Result<Option<Offer>, String> {
    let Some(want) = kind().server_kind() else { return Ok(None) };
    let r = crate::net::client()
        .get(format!("{}/api/desktop/downloads", server.trim_end_matches('/')))
        .bearer_auth(token)
        .send()
        .await
        .map_err(|e| e.to_string())?;
    if !r.status().is_success() {
        return Ok(None); // (a server that doesn't hand out the app)
    }
    let v: serde_json::Value = r.json().await.map_err(|e| e.to_string())?;
    let mine = my_version();
    let offer = v["files"].as_array().into_iter().flatten().find(|f| {
        f["os"] == os() && f["kind"] == want && f["here"] == true && f["sha256"].is_string()
    });
    let Some(f) = offer else { return Ok(None) };
    let version = f["version"].as_str().unwrap_or_default().to_string();
    if version.is_empty() || !newer(&version, &mine) {
        *OFFER.lock().unwrap() = None;
        return Ok(None);
    }
    let o = Offer {
        version,
        current: mine.clone(),
        name: f["name"].as_str().unwrap_or_default().to_string(),
        size: f["size"].as_u64().unwrap_or(0),
        auto: !matches!(kind(), Kind::Deb | Kind::Rpm),
        url: format!("{}{}", server.trim_end_matches('/'), f["url"].as_str().unwrap_or_default()),
        sha256: f["sha256"].as_str().unwrap_or_default().to_string(),
    };
    *OFFER.lock().unwrap() = Some(o.clone());
    Ok(Some(o))
}

/// This app's version (automated tests, debug builds only: RCADE_TEST_VERSION, to be offered
/// an update the server has).
fn my_version() -> String {
    if cfg!(debug_assertions) {
        if let Ok(v) = std::env::var("RCADE_TEST_VERSION") {
            return v;
        }
    }
    env!("CARGO_PKG_VERSION").to_string()
}

fn set_state(stage: &str, done: u64, total: u64) {
    *STATE.lock().unwrap() = (stage.to_string(), done, total);
}

/// Downloads the offered update, checks it, puts it in place and starts it. On success the
/// caller exits the app (the new one is starting).
pub async fn install(token: &str) -> Result<(), String> {
    let o = OFFER.lock().unwrap().clone().ok_or("There's no update to install.")?;
    let dir = std::env::temp_dir().join("rcadestation-update");
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let file = dir.join(o.name.replace(['/', '\\'], "_"));
    set_state("download", 0, o.size);
    let mut r = crate::net::client()
        .get(&o.url)
        .bearer_auth(token)
        .send()
        .await
        .and_then(|r| r.error_for_status())
        .map_err(|e| format!("Couldn't download the update ({e})"))?;
    let mut f = std::fs::File::create(&file).map_err(|e| e.to_string())?;
    let mut h = sha2::Sha256::new();
    let mut done = 0u64;
    while let Some(chunk) = r.chunk().await.map_err(|e| format!("The download stopped ({e})"))? {
        std::io::Write::write_all(&mut f, &chunk).map_err(|e| e.to_string())?;
        h.update(&chunk);
        done += chunk.len() as u64;
        set_state("download", done, o.size);
    }
    drop(f);
    let got = format!("{:x}", h.finalize());
    if !got.eq_ignore_ascii_case(&o.sha256) {
        let _ = std::fs::remove_file(&file);
        set_state("", 0, 0);
        return Err("The update didn't arrive intact. Try again.".into());
    }
    set_state("install", 0, 0);
    let r = apply(&kind(), &file, &dir);
    if r.is_err() {
        set_state("", 0, 0);
    }
    r
}

fn apply(k: &Kind, file: &Path, dir: &Path) -> Result<(), String> {
    let exe = std::env::current_exe().map_err(|e| e.to_string())?;
    match k {
        Kind::Installer => {
            // the installer waits for this app to close, installs over it and starts the new one
            std::process::Command::new(file).args(["/P", "/R"]).spawn().map_err(|e| format!("Couldn't start the installer ({e})"))?;
            Ok(())
        }
        Kind::Portable => {
            let mut a = zip::ZipArchive::new(std::fs::File::open(file).map_err(|e| e.to_string())?).map_err(|e| e.to_string())?;
            let mut inner = a.by_name("RcadeStation.exe").map_err(|_| "The update has no RcadeStation.exe in it.")?;
            let new = exe.with_extension("exe.new");
            let mut out = std::fs::File::create(&new).map_err(|e| e.to_string())?;
            std::io::copy(&mut inner, &mut out).map_err(|e| e.to_string())?;
            drop(out);
            // (Windows lets a running program be renamed, not overwritten)
            let old = exe.with_extension("exe.old");
            let _ = std::fs::remove_file(&old);
            std::fs::rename(&exe, &old).map_err(|e| format!("Couldn't replace the app ({e})"))?;
            if let Err(e) = std::fs::rename(&new, &exe) {
                let _ = std::fs::rename(&old, &exe);
                return Err(format!("Couldn't replace the app ({e})"));
            }
            started_by_update(&mut std::process::Command::new(&exe)).spawn().map_err(|e| e.to_string())?;
            Ok(())
        }
        Kind::AppImage => {
            let target = PathBuf::from(std::env::var_os("APPIMAGE").ok_or("Not running as an AppImage")?);
            let new = target.with_extension("AppImage.new");
            std::fs::copy(file, &new).map_err(|e| format!("Couldn't write the new AppImage beside the old one ({e})"))?;
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                std::fs::set_permissions(&new, std::fs::Permissions::from_mode(0o755)).map_err(|e| e.to_string())?;
            }
            std::fs::rename(&new, &target).map_err(|e| format!("Couldn't replace the AppImage ({e})"))?;
            started_by_update(std::process::Command::new(&target).env_remove("APPIMAGE")).spawn().map_err(|e| e.to_string())?;
            Ok(())
        }
        Kind::Deb | Kind::Rpm => {
            let args: Vec<&std::ffi::OsStr> = if *k == Kind::Deb {
                vec!["dpkg".as_ref(), "-i".as_ref(), file.as_os_str()]
            } else {
                vec!["rpm".as_ref(), "-U".as_ref(), "--force".as_ref(), file.as_os_str()]
            };
            let st = std::process::Command::new("pkexec").args(&args).status().map_err(|e| format!("Couldn't ask for the password to install ({e})"))?;
            if !st.success() {
                return Err("The update wasn't installed (the password prompt was closed, or the install failed).".into());
            }
            started_by_update(&mut std::process::Command::new(&exe)).spawn().map_err(|e| e.to_string())?;
            Ok(())
        }
        Kind::Other => {
            let _ = dir;
            Err("This copy of the app can't update itself: download the new version from your server's /desktop page.".into())
        }
    }
}

/// The new copy an update starts learns this one's process id (RCADE_UPDATED_FROM): it starts
/// while this one is still closing, and its single-instance check would otherwise hand the
/// launch to this one and quit, leaving no app at all.
const UPDATED_FROM: &str = "RCADE_UPDATED_FROM";

fn started_by_update(c: &mut std::process::Command) -> &mut std::process::Command {
    c.env(UPDATED_FROM, std::process::id().to_string())
}

/// At start, before the single-instance check: a copy an update started waits (up to 15 s) for
/// the one it replaces to close.
pub fn wait_for_previous() {
    let Some(pid) = std::env::var(UPDATED_FROM).ok().and_then(|v| v.parse::<u32>().ok()) else { return };
    let t0 = std::time::Instant::now();
    while t0.elapsed() < std::time::Duration::from_secs(15) && alive(pid) {
        std::thread::sleep(std::time::Duration::from_millis(100));
    }
}

#[cfg(windows)]
fn alive(pid: u32) -> bool {
    use windows_sys::Win32::Foundation::{CloseHandle, WAIT_TIMEOUT};
    use windows_sys::Win32::System::Threading::{OpenProcess, WaitForSingleObject, PROCESS_SYNCHRONIZE};
    unsafe {
        let h = OpenProcess(PROCESS_SYNCHRONIZE, 0, pid);
        if h.is_null() {
            return false;
        }
        let r = WaitForSingleObject(h, 0);
        CloseHandle(h);
        r == WAIT_TIMEOUT
    }
}

#[cfg(unix)]
fn alive(pid: u32) -> bool {
    unsafe { libc::kill(pid as libc::pid_t, 0) == 0 }
}

/// Left over from a portable update on Windows: the previous RcadeStation.exe.
pub fn cleanup() {
    if let Ok(exe) = std::env::current_exe() {
        let _ = std::fs::remove_file(exe.with_extension("exe.old"));
    }
}

#[cfg(test)]
mod tests {
    use super::newer;
    #[test]
    fn order() {
        assert!(newer("0.2.0-alpha.3", "0.2.0-alpha.2"));
        assert!(newer("0.2.0-alpha.10", "0.2.0-alpha.9"));
        assert!(newer("0.2.0-beta.1", "0.2.0-alpha.9"));
        assert!(newer("0.2.0", "0.2.0-rc.1"));
        assert!(newer("0.2.1", "0.2.0"));
        assert!(newer("0.10.0", "0.9.9"));
        assert!(!newer("0.2.0-alpha.2", "0.2.0-alpha.2"));
        assert!(!newer("0.1.3", "0.2.0-alpha.2"));
    }
}
