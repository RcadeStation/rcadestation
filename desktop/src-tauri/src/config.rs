//! The app's settings (one JSON file) and where it keeps things.
//!
//! Linux: ~/.config/rcadestation/desktop.json, games in ~/.cache/rcadestation,
//! emulators and saves in ~/.local/share/rcadestation.
//! Windows: %APPDATA%\rcadestation\desktop.json, %LOCALAPPDATA%\rcadestation\...

use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
use std::path::PathBuf;

#[derive(Serialize, Deserialize, Clone, Debug)]
#[serde(default)]
pub struct Config {
    /// The RcadeStation server this app opens, as an origin ("https://retro.example.net").
    pub server: Option<String>,
    /// Sign-ins per server origin (a desktop token from /api/desktop/token).
    pub tokens: BTreeMap<String, Token>,
    /// Play the browser systems natively too (RetroArch), not only the desktop-only ones.
    pub native_everything: bool,
    /// Downloaded games are kept here; the oldest are cleared past cache_gb.
    pub cache_dir: Option<PathBuf>,
    pub cache_gb: u64,
    /// Emulators the user pointed at themselves: emulator id -> executable.
    pub emulator_paths: BTreeMap<String, PathBuf>,
    /// Start games full screen.
    pub fullscreen: bool,
    /// The app's own window full screen (no title bar); Alt+Enter or F11 switches, and is remembered.
    pub app_fullscreen: bool,
    /// The Guide menu's Display and Emulator options per emulator program (emuopts.rs):
    /// emulator id -> option -> value.
    pub emu_opts: BTreeMap<String, BTreeMap<String, String>>,
    /// The player's button remaps for the emulator programs, per system (remap.rs): players 1-4.
    pub emu_pads: BTreeMap<String, Vec<crate::remap::Remap>>,
    /// Show friends on Discord what's being played (discord.rs).
    pub discord: bool,
}

#[derive(Serialize, Deserialize, Clone, Debug)]
pub struct Token {
    pub token: String,
    pub user: String,
}

impl Default for Config {
    fn default() -> Self {
        Config {
            server: None,
            tokens: BTreeMap::new(),
            native_everything: true,
            cache_dir: None,
            cache_gb: 100,
            emulator_paths: BTreeMap::new(),
            fullscreen: true,
            app_fullscreen: true,
            emu_opts: BTreeMap::new(),
            emu_pads: BTreeMap::new(),
            discord: true,
        }
    }
}

/// (development) RCADE_HOME: a profile of its own for automated tests (settings, sign-in,
/// web data, saves, cache), so a test never touches the user's own.
pub fn test_home() -> Option<PathBuf> {
    if cfg!(debug_assertions) { std::env::var_os("RCADE_HOME").map(PathBuf::from) } else { None }
}

fn config_file() -> PathBuf {
    if let Some(h) = test_home() {
        return h.join("config").join("desktop.json");
    }
    dirs::config_dir().unwrap_or_else(std::env::temp_dir).join("rcadestation").join("desktop.json")
}

/// Emulators the app installed, saves, BIOS.
pub fn data_dir() -> PathBuf {
    if let Some(h) = test_home() {
        return h.join("data");
    }
    dirs::data_local_dir().unwrap_or_else(std::env::temp_dir).join("rcadestation")
}

/// A line in the app's log (data folder, desktop.log; kept small), and on stderr.
pub fn log(line: &str) {
    eprintln!("{line}");
    use std::io::Write;
    let p = data_dir().join("desktop.log");
    if std::fs::metadata(&p).map(|m| m.len() > 512 * 1024).unwrap_or(false) {
        let _ = std::fs::rename(&p, data_dir().join("desktop.old.log"));
    }
    let _ = std::fs::create_dir_all(data_dir());
    if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(&p) {
        let t = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
        let _ = writeln!(f, "{t} {line}");
    }
}

impl Config {
    pub fn load() -> Config {
        std::fs::read(config_file())
            .ok()
            .and_then(|b| serde_json::from_slice(&b).ok())
            .unwrap_or_default()
    }

    pub fn save(&self) -> Result<(), String> {
        let p = config_file();
        if let Some(d) = p.parent() {
            std::fs::create_dir_all(d).map_err(|e| e.to_string())?;
        }
        let tmp = p.with_extension("json.tmp");
        std::fs::write(&tmp, serde_json::to_vec_pretty(self).unwrap()).map_err(|e| e.to_string())?;
        // the file holds sign-ins: only this user may read it
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let _ = std::fs::set_permissions(&tmp, std::fs::Permissions::from_mode(0o600));
        }
        std::fs::rename(&tmp, &p).map_err(|e| e.to_string())
    }

    pub fn games_dir(&self) -> PathBuf {
        self.cache_dir
            .clone()
            .or_else(|| test_home().map(|h| h.join("cache").join("games")))
            .unwrap_or_else(|| dirs::cache_dir().unwrap_or_else(std::env::temp_dir).join("rcadestation").join("games"))
    }

    pub fn token_for(&self, origin: &str) -> Option<&Token> {
        self.tokens.get(origin)
    }
}

/// "https://Retro.Example.net:443/some/page" -> "https://retro.example.net"
pub fn origin_of(u: &str) -> Option<String> {
    let u = url::Url::parse(u.trim()).ok()?;
    if u.scheme() != "http" && u.scheme() != "https" {
        return None;
    }
    Some(u.origin().ascii_serialization())
}

/// A folder name for a server ("retro.example.net_8686").
pub fn server_slug(origin: &str) -> String {
    origin
        .split("://")
        .nth(1)
        .unwrap_or(origin)
        .chars()
        .map(|c| if c.is_ascii_alphanumeric() || c == '.' || c == '-' { c } else { '_' })
        .collect()
}
