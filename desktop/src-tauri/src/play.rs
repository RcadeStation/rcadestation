//! Playing a game natively: ask the server for it, fetch what's missing
//! (emulator, core, game files, BIOS, save), run the emulator, then send the
//! save and the play time back.

use crate::config::{data_dir, server_slug, Config};
use crate::emulators::{self, Emu, Launcher};
use crate::engine;
use crate::foldersave;
use crate::xboxdisk;
use crate::net::{self, Progress};
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, BTreeSet, HashMap};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant, SystemTime};

#[derive(Deserialize, Debug, Clone)]
#[serde(rename_all = "camelCase")]
#[allow(dead_code)] // slot, fresh: for loading save states natively, later
pub struct PlayRequest {
    pub game_id: u64,
    pub server: String,
    #[serde(default)]
    pub slot: Option<i64>,
    #[serde(default)]
    pub fresh: bool,
    /// online: the lobby this PC hosts, streamed to its guests (hoststream.rs)
    #[serde(default)]
    pub lobby: Option<String>,
    #[serde(default)]
    pub ice: Vec<String>,
    /// LAN Play: the lobby whose players' consoles are linked (Xbox System Link, xlink.rs)
    #[serde(default)]
    pub lan: Option<String>,
}

/// What the page's overlay shows ("play_status").
#[derive(Serialize, Clone, Default, Debug)]
pub struct Status {
    pub busy: bool,
    pub stage: String, // "emulator", "game", "bios", "save", "starting", "playing", "syncing", "done", "error"
    pub title: String,
    pub detail: String,
    pub done: u64,
    pub total: u64,
    pub error: Option<String>,
}

#[derive(Clone, Default)]
pub struct Shared {
    pub status: Arc<Mutex<Status>>,
    pub progress: Progress,
    /// the emulator while it runs, for the Guide menu
    pub running: Arc<Mutex<Option<Running>>>,
}

#[derive(Clone, Debug)]
pub struct Running {
    pub pid: u32,
    /// what started it (the Guide menu's Restart starts it again)
    pub req: PlayRequest,
    /// the app's own copy of the emulator (its settings are the app's to change)
    pub own_copy: bool,
    /// the game's system (the Guide menu's controller drawing)
    pub system: String,
    pub system_name: String,
    pub emu: &'static str,
    pub emu_name: &'static str,
    pub title: String,
}

/// RetroArch takes commands on this port while the app runs it (save state, quit...).
pub const RA_CMD_PORT: u16 = 55355;

/// Send RetroArch one of its network commands ("SAVE_STATE", "QUIT"...).
pub fn retroarch_cmd(cmd: &str) {
    if let Ok(s) = std::net::UdpSocket::bind("127.0.0.1:0") {
        let _ = s.send_to(cmd.as_bytes(), ("127.0.0.1", RA_CMD_PORT));
    }
}

impl Shared {
    fn set(&self, stage: &str, detail: impl Into<String>) {
        let mut s = self.status.lock().unwrap();
        s.stage = stage.into();
        s.detail = detail.into();
        self.progress.set(0, 0);
    }
    pub fn snapshot(&self) -> Status {
        let mut s = self.status.lock().unwrap().clone();
        let (d, t) = self.progress.get();
        s.done = d;
        s.total = t;
        s
    }
}

#[derive(Deserialize, Debug)]
struct PlayInfo {
    game: GameInfo,
    system: SysInfo,
    #[serde(default)]
    core: String,
    #[serde(default)]
    desktop: String,
    /// a desktop-only system the engine runs (Dreamcast): its core
    #[serde(default)]
    engine_core: String,
    rom_url: String,
    rom_name: String,
    #[serde(default)]
    external_files: BTreeMap<String, String>,
    bios_url: Option<String>,
    #[serde(default)]
    has_save: bool,
    /// a game that is a whole folder (PS3 disc as files, Wii U loadiine): backend trees.py
    #[serde(default)]
    tree: Option<TreeInfo>,
    /// a Switch game's title id (Eden keeps its save in a folder of that name)
    #[serde(default)]
    title_id: Option<String>,
}

#[derive(Deserialize, Debug)]
struct TreeInfo {
    /// the file the emulator boots, inside the folder
    main: String,
    name: String,
    #[serde(default)]
    update: bool,
    #[serde(default)]
    serial: Option<String>,
}

#[derive(Deserialize, Debug)]
struct GameInfo {
    id: u64,
    title: String,
    /// the box and a screenshot, under the server's /media/ (the loading curtain)
    #[serde(default)]
    cover: Option<String>,
    #[serde(default)]
    snap: Option<String>,
}

#[derive(Deserialize, Debug)]
struct SysInfo {
    id: String,
    name: String,
    /// a region's own version of another system (Famicom: "nes"); newer servers only
    #[serde(default)]
    variant_of: Option<String>,
}

/// One game at a time: a second Play while one runs is refused.
pub async fn play(cfg: Config, req: PlayRequest, sh: Shared) -> Result<(), String> {
    {
        let mut s = sh.status.lock().unwrap();
        if s.busy {
            return Err(format!("{} is still running. Quit it first.", s.title));
        }
        *s = Status { busy: true, stage: "starting".into(), title: "Getting ready".into(), ..Default::default() };
    }
    let r = run(&cfg, &req, &sh).await;
    let mut s = sh.status.lock().unwrap();
    s.busy = false;
    match &r {
        Ok(()) => s.stage = "done".into(),
        Err(e) => {
            s.stage = "error".into();
            s.error = Some(e.clone());
        }
    }
    r
}

async fn run(cfg: &Config, req: &PlayRequest, sh: &Shared) -> Result<(), String> {
    let server = req.server.trim_end_matches('/').to_string();
    let token = cfg
        .token_for(&server)
        .map(|t| t.token.clone())
        .ok_or("This app isn't signed in to that server yet. Open it in the app once.")?;
    let http = net::client();
    // (game files and the rest straight from the server when it's on this network)
    let base = net::fast_origin(&server, &token).await;
    let api = |path: &str| format!("{base}{path}");

    // 1. the game
    let info: PlayInfo = http
        .get(api(&format!("/api/games/{}/play", req.game_id)))
        .bearer_auth(&token)
        .send()
        .await
        .map_err(|e| format!("Couldn't reach the server: {e}"))?
        .error_for_status()
        .map_err(|e| match e.status().map(|s| s.as_u16()) {
            // (the app drops this sign-in and the page gets a new one, then presses Play again)
            Some(401) => SIGN_IN_AGAIN.to_string(),
            Some(404) => "That game isn't on the server any more.".to_string(),
            _ => format!("The server refused: {e}"),
        })?
        .json()
        .await
        .map_err(|e| format!("Unexpected answer from the server: {e}"))?;
    sh.status.lock().unwrap().title = info.game.title.clone();

    // 2. which emulator
    let (emu, core): (&Emu, Option<String>) = if !info.desktop.is_empty() {
        let e = emulators::for_desktop_name(&info.desktop)
            .ok_or_else(|| format!("This app doesn't know {} yet: update the app.", info.desktop))?;
        let core = if e.id == "retroarch" { emulators::libretro_core(&info.core, &info.system.id) } else { None };
        (e, core)
    } else {
        let core = emulators::libretro_core(&info.core, &info.system.id)
            .ok_or_else(|| format!("{} games don't play natively yet.", info.system.name))?;
        (emulators::by_id("retroarch").unwrap(), Some(core))
    };
    // RetroArch's systems play in the app's own engine, under the normal player
    if emu.id == "retroarch" {
        return Err(format!("{} games play in the app's built-in player: open the game from its page.", info.system.name));
    }
    let launcher = match emulators::locate_for_play(cfg, emu) {
        Some(l) => l,
        None => {
            sh.set("emulator", format!("Installing {} (first time only)", emu.name));
            let p = emulators::install(emu, &sh.progress).await?;
            Launcher { program: p, pre_args: vec![], kind: "installed" }
        }
    };
    let core_path = match &core {
        Some(c) => {
            sh.set("emulator", format!("Getting the {c} core (first time only)"));
            Some(emulators::ensure_core(c, &sh.progress).await?)
        }
        None => None,
    };

    // 3. the game's files, kept in the cache. The standalone emulators' games play while
    // they download where the PC can show them as a folder (vdisk.rs); the folder goes
    // when this function ends, after the emulator closed.
    let slug = server_slug(&server);
    let gdir = cfg.games_dir().join(&slug).join(info.game.id.to_string());
    // (Eden too, on Linux: it reads only what the game needs, about 100 MB of Persona 4
    // Golden's 9.7 GB to boot, measured 2026-12-24. On Windows only through WinFsp: Eden maps
    // most of a .nsp, and Cloud Files fetches a whole mapped range first, 1.2 GB of P4G, with
    // Eden unkillable while it waits; WinFsp serves the pages it touches, as Linux does)
    #[cfg(windows)]
    if emu.id == "eden" && crate::vdisk::available() && !crate::vdisk::lazy_maps() {
        match crate::vdisk::fspwin::offer_install(&http, &info.game.title).await {
            Ok(true) => crate::config::log("play: WinFsp installed: the game streams"),
            Ok(false) => {}
            Err(e) => crate::config::log(&format!("play: WinFsp: {e}")),
        }
    }
    let can_stream = (matches!(emu.id, "rpcs3" | "cemu" | "xemu") || (emu.id == "eden" && crate::vdisk::lazy_maps()))
        && crate::vdisk::available();
    let mut _vdisk: Option<crate::vdisk::Mounted> = None;
    let rom = if let Some(t) = &info.tree {
        let dir = gdir.join("game");
        let _ = std::fs::write(gdir.join(".last-played"), now_secs().to_string());
        // what rides along with the folder (a PS3 package's licence, .rap): small, fetched whole
        for (dest, url) in &info.external_files {
            let p = gdir.join(safe_rel(dest));
            let size = net::remote_size(&http, &api(url), Some(&token)).await;
            if !crate::engine::stream::complete(&p, size) || size == 0 {
                net::download(&http, &api(url), Some(&token), &p, &sh.progress, 0, size).await?;
            }
        }
        let mut streamed = None;
        if can_stream {
            let list = crate::tree::listing(&http, &base, &token, info.game.id, "game").await?;
            let files: Vec<crate::vdisk::VFile> = list
                .iter()
                .enumerate()
                .filter_map(|(i, (p, n))| {
                    Some(crate::vdisk::VFile { rel: p.clone(), size: *n, url: api(&format!("/api/games/{}/treefile/game/{i}", info.game.id)), backing: crate::tree::below(&dir, p)? })
                })
                .collect();
            if !crate::vdisk::all_here(&files) {
                sh.set("game", format!("Starting {} while it downloads", info.game.title));
                let mnt = gdir.join("play");
                let (f2, tok, m2) = (files, token.clone(), mnt.clone());
                let tar = Some((api(&format!("/api/games/{}/tar/game", info.game.id)), dir.clone()));
                let m = tokio::task::spawn_blocking(move || crate::vdisk::mount(f2, tok, &m2, tar)).await.map_err(|e| e.to_string())??;
                streamed = Some(crate::tree::below(&mnt, &t.main).ok_or("The server named an odd file to start.")?);
                _vdisk = Some(m);
            }
        }
        match streamed {
            Some(r) => r,
            None => {
                // a whole folder (backend trees.py), as one stream; an interrupted one goes on where it stopped
                sh.set("game", format!("Downloading {}", info.game.title));
                crate::tree::fetch(&http, &base, &token, info.game.id, "game", &dir, &sh.progress).await?;
                crate::tree::below(&dir, &t.main).ok_or("The server named an odd file to start.")?
            }
        }
    } else {
    let mut files: Vec<(String, PathBuf)> = vec![(info.rom_url.clone(), gdir.join(safe_name(&info.rom_name)))];
    for (dest, url) in &info.external_files {
        files.push((url.clone(), gdir.join(safe_rel(dest))));
    }
    // a PS3 package RPCS3 has installed already: only its licence is fetched again
    if emu.id == "rpcs3" && pkg_installed(&gdir).is_some() {
        files.retain(|(_, p)| !is_ext(p, "pkg"));
    }
    let mut sizes = vec![];
    for (url, _) in &files {
        sizes.push(net::remote_size(&http, &api(url), Some(&token)).await);
    }
    // the game's disc image (not a PS3 package, which RPCS3 installs) plays while it downloads
    let main = gdir.join(safe_name(&info.rom_name));
    let mut rom_at = main.clone();
    if can_stream && !is_ext(&main, "pkg") && sizes[0] >= crate::engine::stream::MIN_STREAM && !crate::engine::stream::complete(&main, sizes[0]) {
        sh.set("game", format!("Starting {} while it downloads", info.game.title));
        let mnt = gdir.join("play");
        let mut vf = vec![crate::vdisk::VFile { rel: safe_name(&info.rom_name), size: sizes[0], url: api(&files[0].0), backing: main.clone() }];
        // a Switch game's updates and DLC go in the same folder: Eden finds them there
        // (its external content folder is the one the game opens from)
        let with_extras = emu.id == "eden";
        if with_extras {
            for (i, (url, path)) in files.iter().enumerate().skip(1) {
                let rel = path.strip_prefix(&gdir).map(|r| r.to_string_lossy().into_owned()).unwrap_or_else(|_| safe_name(&path.to_string_lossy()));
                vf.push(crate::vdisk::VFile { rel, size: sizes[i], url: api(url), backing: path.clone() });
            }
        }
        let (tok, m2) = (token.clone(), mnt.clone());
        _vdisk = Some(tokio::task::spawn_blocking(move || crate::vdisk::mount(vf, tok, &m2, None)).await.map_err(|e| e.to_string())??);
        rom_at = mnt.join(safe_name(&info.rom_name));
        if with_extras {
            files.clear();
            sizes.clear();
        } else {
            files.remove(0);
            sizes.remove(0);
        }
    }
    let total: u64 = sizes.iter().sum();
    let mut base = 0u64;
    sh.set("game", format!("Downloading {}", info.game.title));
    for ((url, path), size) in files.iter().zip(&sizes) {
        // (a file streamed only in part is its full size already)
        if !crate::engine::stream::complete(path, *size) || *size == 0 {
            net::download(&http, &api(url), Some(&token), path, &sh.progress, base, total).await?;
        }
        base += size;
        sh.progress.set(base, total);
    }
    let _ = std::fs::write(gdir.join(".last-played"), now_secs().to_string());
    rom_at
    };

    // 4. BIOS from the server's BIOS folder (the admin's own dumps)
    let bios_dir = data_dir().join("bios").join(&slug).join(&info.system.id);
    if let Some(u) = &info.bios_url {
        // (fetched again only when the bundle changed: the PS3's is 200 MB)
        let size = net::remote_size(&http, &api(u), Some(&token)).await;
        let mark = bios_dir.join(".bundle-size");
        if size == 0 || std::fs::read_to_string(&mark).ok().as_deref() != Some(size.to_string().as_str()) {
            sh.set("bios", "Getting the BIOS");
            let zip = bios_dir.join("bios.zip");
            net::download(&http, &api(u), Some(&token), &zip, &sh.progress, 0, size).await?;
            let (z, d) = (zip.clone(), bios_dir.clone());
            tokio::task::spawn_blocking(move || net::extract(&z, &d)).await.map_err(|e| e.to_string())??;
            let _ = std::fs::remove_file(&zip);
            if size > 0 {
                let _ = std::fs::write(&mark, size.to_string());
            }
        }
    }
    std::fs::create_dir_all(&bios_dir).map_err(|e| e.to_string())?;

    // 5. the save (RetroArch's battery saves are the browser's too)
    let save_dir = data_dir().join("saves").join(&slug).join(info.game.id.to_string());
    std::fs::create_dir_all(&save_dir).map_err(|e| e.to_string())?;
    let stem = rom.file_stem().and_then(|s| s.to_str()).unwrap_or("game").to_string();
    let mut save_meta = SaveMeta::default();
    let save_url = api(&format!("/api/games/{}/save", info.game.id));
    let mut fetch_save = emu.id == "retroarch" && info.has_save;
    // progress from an earlier session that never reached the server (it was
    // offline): send it first instead of overwriting it with the server's copy
    if emu.id == "retroarch" {
        let synced = read_synced(&save_dir);
        if let Some(p) = local_save(&save_dir, &stem) {
            let data = std::fs::read(&p).map_err(|e| e.to_string())?;
            if !data.is_empty() && synced.as_ref().map(|s| s.sha1.as_str()) != Some(sha1_hex(&data).as_str()) {
                sh.set("save", "Sending your last save from this PC");
                let name = synced.as_ref().map(|s| s.name.clone()).unwrap_or_else(|| p.file_name().unwrap().to_string_lossy().to_string());
                let base = synced.as_ref().map(|s| s.sha1.clone());
                let sha = upload_save(&http, &save_url, &token, &name, data, base.as_deref()).await.map_err(|e| {
                    format!("Your last save on this PC hasn't reached the server yet ({e}). Check the connection and press Play again.")
                })?;
                write_synced(&save_dir, &sha, &name);
                save_meta = SaveMeta { server_name: Some(name), base: Some(sha) };
                fetch_save = false;
            }
        }
    }
    if fetch_save {
        sh.set("save", "Getting your save");
        let r = http
            .get(api(&format!("/api/games/{}/save", info.game.id)))
            .bearer_auth(&token)
            .send()
            .await
            .map_err(|e| e.to_string())?;
        if r.status().is_success() {
            let h = r.headers();
            let name = h
                .get("x-save-name")
                .and_then(|v| v.to_str().ok())
                .map(|v| percent_encoding::percent_decode_str(v).decode_utf8_lossy().to_string())
                .unwrap_or_else(|| format!("{stem}.srm"));
            save_meta.server_name = Some(name.clone());
            save_meta.base = h.get("x-save-sha1").and_then(|v| v.to_str().ok()).map(String::from);
            let data = r.bytes().await.map_err(|e| e.to_string())?;
            // the core looks for <game file name>.<its save extension>
            let ext = Path::new(&name).extension().and_then(|e| e.to_str()).unwrap_or("srm").to_string();
            std::fs::write(save_dir.join(format!("{stem}.{ext}")), &data).map_err(|e| e.to_string())?;
            write_synced(&save_dir, &sha1_hex(&data), &name);
        }
    }
    let before = snapshot_dir(&save_dir);

    // RPCS3 and Cemu keep a game's save as folders: one zip in the server's save history
    let folder_save = folder_save_place(emu.id, &launcher, &info);
    let mut fsync: Option<(PathBuf, BTreeSet<String>, BTreeMap<String, String>)> = None;
    // xemu: the saves are inside its hard disk; they're copied out to a folder and back
    let xbox_hdd = if emu.id == "xemu" {
        sh.set("starting", "Setting up xemu (first time only)");
        let home = emu_home("xemu");
        prepare_xemu(&http, &home, &bios_dir, &sh.progress).await?;
        Some(home.join("xbox_hdd.qcow2"))
    } else {
        None
    };
    // Eden: the save is a folder of the player's profile, the same profile on every PC
    let folder_save = match (emu.id, &info.title_id) {
        ("eden", Some(tid)) if launcher.kind == "installed" => {
            let (data, _) = eden_dirs(&launcher);
            let who = cfg.token_for(&server).map(|t| t.user.clone()).unwrap_or_default();
            let prof = eden_profile(&data, &format!("{server} {who}"), &who)?;
            let base = data.join("nand").join("user").join("save").join("0000000000000000").join(prof);
            let _ = std::fs::create_dir_all(&base);
            let tid = tid.clone();
            Some((base, Box::new(move |d: &str| d.eq_ignore_ascii_case(&tid)) as Box<dyn Fn(&str) -> bool + Send>))
        }
        _ => folder_save,
    };
    let folder_save = match &xbox_hdd {
        Some(hdd) => {
            let base = save_dir.join("xbox-udata");
            let h = hdd.clone();
            let b = base.clone();
            tokio::task::spawn_blocking(move || xboxdisk::export_saves(&h, &b)).await.map_err(|e| e.to_string())?
                .map_err(|e| format!("Couldn't read the saves on xemu's hard disk ({e})"))?;
            Some((base, Box::new(|_: &str| false) as Box<dyn Fn(&str) -> bool + Send>))
        }
        None => folder_save,
    };
    if let Some((base, mine)) = folder_save {
        let synced = foldersave::read_synced(&save_dir).unwrap_or_default();
        let mut dirs: BTreeSet<String> = synced.dirs.clone();
        dirs.extend(foldersave::stamps(&base).into_keys().filter(|d| mine(d)));
        let local = if dirs.is_empty() { None } else { Some(foldersave::digest(&base, &dirs)) };
        let pending = local.as_ref().map(|d| *d != synced.digest).unwrap_or(false)
            && foldersave::pack(&base, &dirs)?.is_some();
        if pending {
            // progress from a session that never reached the server: it goes first
            sh.set("save", "Sending your last save from this PC");
            let data = foldersave::pack(&base, &dirs)?.unwrap_or_default();
            let base_sha = Some(synced.sha1.as_str()).filter(|s| !s.is_empty());
            let sha = upload_save(&http, &save_url, &token, FOLDER_SAVE_NAME, data, base_sha).await.map_err(|e| {
                format!("Your last save on this PC hasn't reached the server yet ({e}). Check the connection and press Play again.")
            })?;
            foldersave::write_synced(&save_dir, &foldersave::Synced { sha1: sha, digest: local.clone().unwrap_or_default(), dirs: dirs.clone() });
        } else if info.has_save {
            sh.set("save", "Getting your save");
            let r = http.get(api(&format!("/api/games/{}/save", info.game.id))).bearer_auth(&token).send().await.map_err(|e| e.to_string())?;
            if r.status().is_success() {
                let sha = r.headers().get("x-save-sha1").and_then(|v| v.to_str().ok()).unwrap_or("").to_string();
                let name = r.headers().get("x-save-name").and_then(|v| v.to_str().ok()).unwrap_or("").to_string();
                let data = r.bytes().await.map_err(|e| e.to_string())?;
                if name.ends_with(".zip") && sha != synced.sha1 {
                    std::fs::create_dir_all(&base).map_err(|e| e.to_string())?;
                    let got = foldersave::unpack(&base, &data)?;
                    if let Some(hdd) = &xbox_hdd {
                        let (h, b, g) = (hdd.clone(), base.clone(), got.clone());
                        tokio::task::spawn_blocking(move || xboxdisk::import_saves(&h, &b, &g)).await.map_err(|e| e.to_string())?
                            .map_err(|e| format!("Couldn't put your save on xemu's hard disk ({e})"))?;
                    }
                    dirs.extend(got);
                    let digest = foldersave::digest(&base, &dirs);
                    foldersave::write_synced(&save_dir, &foldersave::Synced { sha1: sha, digest, dirs: dirs.clone() });
                }
            }
        }
        let stamps = foldersave::stamps(&base);
        fsync = Some((base, dirs, stamps));
    }

    // 6. run it
    let mut cmd = std::process::Command::new(&launcher.program);
    if std::env::var_os("RCADE_SET_GDK").is_some() {
        cmd.env_remove("GDK_BACKEND").env_remove("RCADE_SET_GDK");   // (the app's own, lib.rs run)
    }
    // (xemu's settings file, for a boot animation skip's restart)
    let mut xemu_conf_path: Option<std::path::PathBuf> = None;
    let mut ps3_share: Option<(PathBuf, std::collections::HashSet<String>, String)> = None;
    cmd.args(&launcher.pre_args);
    match emu.id {
        "retroarch" => {
            let cfgfile = write_retroarch_cfg(cfg, &launcher, &save_dir, &bios_dir, &info.system.id)?;
            cmd.arg("-L").arg(core_path.as_ref().unwrap()).arg("--config").arg(&cfgfile);
            if cfg!(debug_assertions) {
                cmd.arg("--verbose");
            }
            // everything RetroArch keeps (core options, playlists, history) stays in the app's copy
            if let Some(home) = emulators::retroarch_home(&launcher) {
                if !cfg!(windows) {
                    if let Some(conf) = home.parent() {
                        cmd.env("XDG_CONFIG_HOME", conf);
                    }
                }
            }
            if cfg.fullscreen {
                cmd.arg("--fullscreen");
            }
            cmd.arg(&rom);
        }
        "pcsx2" => {
            prepare_pcsx2(&launcher, &bios_dir)?;
            cmd.arg("-batch");
            if cfg.fullscreen {
                cmd.arg("-fullscreen");
            }
            cmd.arg("--").arg(&rom);
        }
        "dolphin" => {
            cmd.arg("-b").arg("-e").arg(&rom);
        }
        "rpcs3" => {
            sh.set("starting", "Setting up RPCS3 (first time only)");
            let home = rpcs3_home(&launcher);
            prepare_rpcs3(&launcher, &home, &bios_dir).await?;
            if launcher.kind == "installed" {
                rpcs3_pads(&home, cfg.emu_pads.get(&info.system.id).map(|v| v.as_slice()).unwrap_or(&[]));
                crate::emuopts::apply_rpcs3(&home, cfg.emu_opts.get("rpcs3"));
            }
            // PS3 online: with an RPCN account saved, the game goes online through RPCN
            // (LAN Play for the PS3: everyone's game online through RPCN, meeting in its own menus)
            if req.lan.is_some() && rpcn_account(&home).is_none() {
                return Err("PS3 LAN Play goes online through RPCN: set it up first in the app's Settings → Online play.".into());
            }
            if let Some(npid) = rpcn_account(&home) {
                crate::emuopts::rpcs3_online(&home);
                log::info!("play: PS3 online through RPCN as {npid}");
            }
            private_env(&mut cmd, &launcher, &home);
            // what others already compiled for this game on this CPU type (ps3cache.rs)
            {
                let dir = rpcs3_cache(&launcher);
                let before = crate::ps3cache::listing(&dir);
                let cpu = crate::ps3cache::cpu_tag(&before);
                sh.set("starting", "Getting this game's shared PS3 cache");
                match crate::ps3cache::pull(&http, &server, &token, info.game.id as i64, &dir, &before, cpu.as_deref()).await {
                    Ok((n, share)) => {
                        if n > 0 {
                            crate::config::log(&format!("ps3 cache: {n} files from the server ({})", cpu.as_deref().unwrap_or("shaders only")));
                        }
                        let before = crate::ps3cache::listing(&dir);
                        ps3_share = share.then_some((dir, before, cpu)).and_then(|(d, b, c)| c.map(|c| (d, b, c)));
                    }
                    Err(e) => crate::config::log(&format!("ps3 cache: not fetched ({e})")),
                }
            }
            cmd.arg("--no-gui");
            if cfg.fullscreen {
                cmd.arg("--fullscreen");
            }
            if is_ext(&rom, "pkg") {
                // a digital game: installed into RPCS3 once, then started from there
                let eboot = match pkg_installed(&gdir) {
                    Some(e) => {
                        install_raps(&gdir, &home)?;
                        e
                    }
                    None => {
                        sh.set("starting", format!("Installing {} in RPCS3 (first time only, a few minutes)", info.game.title));
                        install_pkg(&launcher, &home, &rom, &gdir).await?
                    }
                };
                // a digital game doesn't start without its licence
                let cid = pkg_content_id(&gdir).unwrap_or_default();
                let rap = home.join("dev_hdd0").join("home").join("00000001").join("exdata").join(format!("{cid}.rap"));
                if !cid.is_empty() && !rap.is_file() {
                    return Err(format!("{} needs its licence file: put {cid}.rap beside the .pkg in the server's PS3 folder and rescan.", info.game.title));
                }
                cmd.arg(&eboot);
            } else {
                // (a digital game streamed as its folder needs its licence in place too)
                install_raps(&gdir, &home)?;
                cmd.arg(&rom);
            }
        }
        "cemu" => {
            let home = cemu_home(&launcher);
            private_env(&mut cmd, &launcher, &home);
            let mlc = cemu_mlc(&launcher, &home);
            prepare_cemu(&launcher, &home)?;
            if launcher.kind == "installed" {
                cemu_pads(&home, cfg.emu_pads.get(&info.system.id).map(|v| v.as_slice()).unwrap_or(&[]));
                crate::emuopts::apply_cemu(&home, cfg.emu_opts.get("cemu"));
                // (LAN Play for the Wii U: everyone's game online through Pretendo)
                if req.lan.is_some() && wiiu_account(&launcher).is_none() {
                    return Err("Wii U LAN Play goes online through Pretendo: add your Wii U's online files first in the app's Settings → Online play.".into());
                }
                // Wii U online: with the player's own online files in place, through Pretendo
                if let Some(id) = wiiu_account(&launcher) {
                    crate::emuopts::cemu_online(&home, u32::from_str_radix(&id, 16).unwrap_or(0x8000_0001));
                    log::info!("play: Wii U online through Pretendo as account {id}");
                }
            }
            // the game's update, where Cemu looks for it (it finds it by the game's title id)
            if let Some(t) = info.tree.as_ref().filter(|t| t.update) {
                let low = t.serial.as_deref().filter(|s| s.len() == 16).map(|s| s[8..].to_lowercase())
                    .ok_or("The server didn't say which Wii U game this update is for.")?;
                sh.set("game", format!("Downloading the update for {}", info.game.title));
                let dest = mlc.join("usr").join("title").join("0005000e").join(low);
                crate::tree::fetch(&http, &base, &token, info.game.id, "update", &dest, &sh.progress).await?;
            }
            if cfg.fullscreen {
                cmd.arg("-f");
            }
            cmd.arg("-g").arg(&rom);
        }
        "eden" => {
            sh.set("starting", "Setting up Eden (first time only)");
            let (data, conf) = eden_dirs(&launcher);
            if cfg!(windows) {
                std::fs::create_dir_all(&data).map_err(|e| e.to_string())?;   // (the portable folder)
            }
            private_env(&mut cmd, &launcher, &conf.parent().unwrap_or(&data).to_path_buf());
            // (the app keeps its Eden up to date, Settings → Emulators: the AppImage's own
            // updater would ask the player about it at every start)
            cmd.env("DISABLE_AUTO_UPDATES", "1");
            prepare_eden(&data, &bios_dir).await?;
            if launcher.kind == "installed" {
                eden_base_settings(&conf);
                eden_pads(&conf);
                // the game's updates and DLC, downloaded beside it: Eden's "external content"
                // (read when the game starts, unlike its game list's folders)
                let t = std::fs::read_to_string(&conf).unwrap_or_default();
                let kv = [("Paths\\external_content_dirs\\size".to_string(), "1".to_string()),
                          ("Paths\\external_content_dirs\\1\\path".to_string(),
                           // (the folder the game is opened from: the files as they're shown
                           // while they download, not the half-done copies beside them, which
                           // Windows won't let Eden open)
                           rom.parent().unwrap_or(&gdir).to_string_lossy().into_owned())];
                let _ = std::fs::write(&conf, ini_set_all(&t, "UI", &kv));
            }
            // LAN Play: the lobby's Eden room (the server's), through the app; Direct Connect
            // filled in with it and the player's name, so joining is Multiplayer → Direct
            // Connect → Connect
            if let Some(lobby) = &req.lan {
                let at = crate::xlink::open_room(&server, lobby, &token).await?;
                let (ip, port) = at.rsplit_once(':').unwrap_or(("127.0.0.1", "24872"));
                let name = cfg.token_for(&server).map(|t| t.user.clone()).filter(|u| !u.is_empty()).unwrap_or_else(|| "Player".into());
                let t = std::fs::read_to_string(&conf).unwrap_or_default();
                let kv: Vec<(String, String)> = [("nickname", name.as_str()), ("ip", ip), ("port", port)].iter()
                    .flat_map(|(k, v)| [(format!("Multiplayer\\{k}\\default"), "false".to_string()), (format!("Multiplayer\\{k}"), v.to_string())]).collect();
                // (Eden keeps them in [UI], as Multiplayer\ip)
                let _ = std::fs::write(&conf, ini_set_all(&t, "UI", &kv));
                sh.set("starting", "LAN Play: in Eden, Multiplayer → Direct Connect → Connect → OK");
            }
            if cfg.fullscreen {
                cmd.arg("-f");
            }
            cmd.arg("-g").arg(&rom);
        }
        "xemu" => {
            sh.set("starting", "Setting up xemu (first time only)");
            let home = emu_home("xemu");
            let conf = prepare_xemu(&http, &home, &bios_dir, &sh.progress).await?;
            xemu_conf_path = Some(conf.clone());
            private_env(&mut cmd, &launcher, &home.join("config").join("xemu"));
            crate::emuopts::apply_xemu(&conf, cfg.emu_opts.get("xemu"), cfg.emu_pads.get(&info.system.id).and_then(|v| v.first()));
            // Volume 0 (or tests): no sound device at all. Its volume_limit 0 alone wasn't silent
            // (2026-12-24); SDL's dummy driver plays to nothing and still paces xemu's audio.
            let vol0 = crate::emuopts::values("xemu", cfg.emu_opts.get("xemu")).get("volume").map(|v| v.trim() == "0").unwrap_or(false);
            if vol0 || std::env::var_os("RCADE_NO_SOUND").is_some() {
                cmd.env("SDL_AUDIO_DRIVER", "dummy");
            }
            // hosting online: each guest's virtual pad (vpad.rs) in its own port, 2 to 4
            #[cfg(target_os = "linux")]
            if req.lobby.is_some() {
                if let Ok(mut t) = std::fs::read_to_string(&conf) {
                    for slot in 1u8..=3 {
                        t = crate::emuopts::toml_set(&t, "input.bindings", &format!("port{}_driver", slot + 1), "'usb-xbox-gamepad'");
                        t = crate::emuopts::toml_set(&t, "input.bindings", &format!("port{}", slot + 1), &format!("'{}'", crate::vpad::sdl_guid(slot)));
                    }
                    // (a guest's pad left in port 1 by an earlier session: port 1 is the host's)
                    for slot in 1u8..=3 {
                        t = t.replace(&format!("port1 = '{}'", crate::vpad::sdl_guid(slot)), "port1 = ''");
                    }
                    let _ = std::fs::write(&conf, t);
                }
            }
            // the console's own boot animation (its BIOS's), skippable with one press (on_pad);
            // not while hosting a stream: the restart a skip takes would end it for the guests
            if let Ok(t) = std::fs::read_to_string(&conf) {
                let t2 = crate::emuopts::toml_set(&t, "general", "skip_boot_anim", if req.lobby.is_some() { "true" } else { "false" });
                if t2 != t {
                    let _ = std::fs::write(&conf, t2);
                }
            }
            // System Link: the network card's frames to the app, which links everyone's (xlink.rs)
            if let Ok(mut t) = std::fs::read_to_string(&conf) {
                match &req.lan {
                    Some(lobby) => {
                        let (xemu_at, app_at) = crate::xlink::open(&server, lobby, &token).await?;
                        t = crate::emuopts::toml_set(&t, "net", "enable", "true");
                        t = crate::emuopts::toml_set(&t, "net", "backend", "'udp'");
                        t = crate::emuopts::toml_set(&t, "net.udp", "bind_addr", &format!("'{xemu_at}'"));
                        t = crate::emuopts::toml_set(&t, "net.udp", "remote_addr", &format!("'{app_at}'"));
                    }
                    None => t = crate::emuopts::toml_set(&t, "net", "enable", "false"),
                }
                let _ = std::fs::write(&conf, t);
            }
            cmd.arg("-config_path").arg(&conf);
            if cfg.fullscreen {
                cmd.arg("-full-screen");
            }
            cmd.arg("-dvd_path").arg(&rom);
        }
        _ => return Err(format!("Don't know how to start {}", emu.name)),
    }
    if launcher.kind != "flatpak" && launcher.program.extension().map(|e| e.eq_ignore_ascii_case("appimage")).unwrap_or(false) {
        // runs even without FUSE 2 (newer distros ship only FUSE 3)
        if !fuse2_present() {
            cmd.env("APPIMAGE_EXTRACT_AND_RUN", "1");
        }
    }
    // hosting online: the window has to be one ffmpeg can grab, an X11 one (Xwayland)
    #[cfg(target_os = "linux")]
    if req.lobby.is_some() {
        cmd.env("SDL_VIDEODRIVER", "x11").env("QT_QPA_PLATFORM", "xcb").env("GDK_BACKEND", "x11");
    }
    sh.set("starting", format!("Starting {}", emu.name));
    // an emulator that shows an empty window while it loads: the game's loading curtain over it
    // until the game is on screen (lib.rs curtain_show; CURTAIN_EMUS)
    let curtain = CURTAIN_EMUS.contains(&emu.id);
    if curtain {
        let pic = |p: &Option<String>| {
            let p = p.clone();
            let (http, token, server) = (http.clone(), token.clone(), server.clone());
            async move {
                let p = p?;
                let r = http.get(format!("{}/media/{p}", server.trim_end_matches('/'))).bearer_auth(&token)
                    .timeout(Duration::from_secs(5)).send().await.ok()?.error_for_status().ok()?;
                let kind = r.headers().get("content-type").and_then(|v| v.to_str().ok()).unwrap_or("image/webp").to_string();
                let b = r.bytes().await.ok()?;
                use base64::Engine;
                Some(format!("data:{kind};base64,{}", base64::engine::general_purpose::STANDARD.encode(&b)))
            }
        };
        let (cover, bg) = (pic(&info.game.cover).await, pic(&info.game.snap).await);
        crate::curtain_show(serde_json::json!({
            "title": info.game.title, "system": info.system.name, "status": format!("Starting in {}…", emu.name),
            "cover": cover, "bg": bg,
        }));
    }
    let started = Instant::now();
    // a process group of its own, so the Guide menu can pause all of it
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        cmd.process_group(0);
    }
    let mut child = cmd.spawn().map_err(|e| {
        crate::curtain_hide();
        format!("Couldn't start {}: {e}", emu.name)
    })?;
    let boot_anim = emu.id == "xemu" && req.lobby.is_none();
    BOOT_SKIP.store(false, std::sync::atomic::Ordering::SeqCst);
    *BOOT_ANIM_UNTIL.lock().unwrap() = boot_anim.then(|| Instant::now() + Duration::from_secs(BOOT_ANIM_SECS));
    *sh.running.lock().unwrap() =
        Some(Running { pid: child.id(), req: req.clone(), own_copy: launcher.kind == "installed" || emu.id == "xemu", system: info.system.id.clone(), system_name: info.system.name.clone(), emu: emu.id, emu_name: emu.name, title: info.game.title.clone() });
    if let Some(lobby) = req.lobby.clone() {
        crate::hoststream::start(crate::hoststream::Start { server: server.clone(), token: token.clone(), lobby, pid: child.id(), ice: req.ice.clone() });
    }
    if curtain {
        watch_until_ready(emu.id, &launcher, std::time::SystemTime::now() - Duration::from_secs(2), child.id());
    }
    sh.set("playing", format!("Playing in {}", emu.name));
    discord_show(cfg, &server, info.game.id as i64);
    let _ = playtime(&http, &api(&format!("/api/games/{}/playtime", info.game.id)), &token, 0, true, true).await;

    // play time heartbeats every minute while it runs
    let mut last = Instant::now();
    let status = loop {
        // a press during the boot animation: xemu again, straight into the game
        if BOOT_SKIP.swap(false, std::sync::atomic::Ordering::SeqCst) {
            *BOOT_ANIM_UNTIL.lock().unwrap() = None;
            if let Some(conf) = xemu_conf_path.as_ref() {
                if let Ok(t) = std::fs::read_to_string(conf) {
                    let _ = std::fs::write(conf, crate::emuopts::toml_set(&t, "general", "skip_boot_anim", "true"));
                }
            }
            // (at once: a polite close takes xemu seconds, and the animation plays on meanwhile;
            // nothing is lost, the game hasn't started)
            #[cfg(target_os = "linux")]
            unsafe {
                libc::kill(-(child.id() as i32), libc::SIGKILL);
            }
            let _ = child.kill();
            let _ = child.wait();
            match cmd.spawn() {
                Ok(c) => {
                    child = c;
                    if let Some(r) = sh.running.lock().unwrap().as_mut() {
                        r.pid = child.id();
                    }
                    crate::config::log("play: boot animation skipped");
                }
                Err(e) => return Err(format!("Couldn't start {}: {e}", emu.name)),
            }
            continue;
        }
        match child.try_wait() {
            Ok(Some(st)) => break Some(st),
            Ok(None) => {}
            Err(_) => break None,
        }
        tokio::time::sleep(Duration::from_millis(500)).await;
        if last.elapsed() >= Duration::from_secs(60) {
            last = Instant::now();
            let _ = playtime(&http, &api(&format!("/api/games/{}/playtime", info.game.id)), &token, 60, false, true).await;
        }
    };
    *sh.running.lock().unwrap() = None;
    *BOOT_ANIM_UNTIL.lock().unwrap() = None;
    crate::discord::clear();
    crate::curtain_hide();   // (an emulator that quit while still loading)
    crate::kwin::restore();
    if req.lan.is_some() {
        crate::xlink::close();
    }
    if req.lobby.is_some() {
        crate::hoststream::stop();
    }
    let rest = last.elapsed().as_secs().min(60) as i64;
    let _ = playtime(&http, &api(&format!("/api/games/{}/playtime", info.game.id)), &token, rest, false, false).await;
    if started.elapsed() < Duration::from_secs(3) && status.map(|s| !s.success()).unwrap_or(true) {
        return Err(format!("{} closed right away. Try starting it on its own once to finish its setup.", emu.name));
    }

    // a trusted player's new PS3 cache, for the next player of this game
    if let Some((dir, before, cpu)) = ps3_share.take() {
        sh.set("syncing", "Sharing what RPCS3 compiled");
        if let Err(e) = crate::ps3cache::push(&http, &server, &token, info.game.id as i64, &dir, &before, &cpu).await {
            crate::config::log(&format!("ps3 cache: not shared ({e})"));
        }
    }

    // 7. the save goes back to the server's save history
    if emu.id == "retroarch" {
        sh.set("syncing", "Saving to your server");
        if let Some((p, data)) = changed_save(&save_dir, &before, &stem) {
            let name = save_meta
                .server_name
                .clone()
                .unwrap_or_else(|| p.file_name().unwrap().to_string_lossy().to_string());
            let sha = upload_save(&http, &save_url, &token, &name, data, save_meta.base.as_deref())
                .await
                .map_err(|e| format!("Your save is kept on this PC and goes to the server next time you play ({e})."))?;
            write_synced(&save_dir, &sha, &name);
        }
    }
    if let Some((base, mut dirs, before)) = fsync {
        if let Some(hdd) = &xbox_hdd {
            let (h, b) = (hdd.clone(), base.clone());
            tokio::task::spawn_blocking(move || xboxdisk::export_saves(&h, &b)).await.map_err(|e| e.to_string())?
                .map_err(|e| format!("Your save stays on xemu's hard disk on this PC ({e})"))?;
        }
        // the folders this session wrote are the game's too (a PS3 game can save under
        // another product code than its own, and an .iso game's serial isn't known here)
        for (d, st) in foldersave::stamps(&base) {
            if before.get(&d) != Some(&st) {
                dirs.insert(d);
            }
        }
        let synced = foldersave::read_synced(&save_dir).unwrap_or_default();
        let digest = foldersave::digest(&base, &dirs);
        if !dirs.is_empty() && digest != synced.digest {
            if let Some(data) = foldersave::pack(&base, &dirs)? {
                sh.set("syncing", "Saving to your server");
                let base_sha = Some(synced.sha1.as_str()).filter(|s| !s.is_empty());
                let sha = upload_save(&http, &save_url, &token, FOLDER_SAVE_NAME, data, base_sha)
                    .await
                    .map_err(|e| format!("Your save is kept on this PC and goes to the server next time you play ({e})."))?;
                foldersave::write_synced(&save_dir, &foldersave::Synced { sha1: sha, digest, dirs });
            }
        }
    }
    trim_cache(cfg);
    Ok(())
}

/// The name a folder save has in the server's save history.
const FOLDER_SAVE_NAME: &str = "savedata.zip";

/// Where an emulator keeps a game's save folders, and which of the folders there are
/// this game's: RPCS3's savedata/<product code>..., Cemu's usr/save/00050000/<title>.
fn folder_save_place(emu: &str, l: &Launcher, info: &PlayInfo) -> Option<(PathBuf, Box<dyn Fn(&str) -> bool + Send>)> {
    let serial = info.tree.as_ref().and_then(|t| t.serial.clone()).unwrap_or_default();
    match emu {
        "rpcs3" => {
            let base = rpcs3_home(l).join("dev_hdd0").join("home").join("00000001").join("savedata");
            Some((base, Box::new(move |d: &str| !serial.is_empty() && d.starts_with(&serial))))
        }
        "cemu" => {
            let base = cemu_mlc(l, &cemu_home(l)).join("usr").join("save").join("00050000");
            let low = if serial.len() == 16 { serial[8..].to_lowercase() } else { String::new() };
            Some((base, Box::new(move |d: &str| !low.is_empty() && d.eq_ignore_ascii_case(&low))))
        }
        _ => None,
    }
}

/// Send a battery save to the server's save history; its sha1 as the server stored it.
async fn upload_save(http: &reqwest::Client, url: &str, token: &str, name: &str, data: Vec<u8>, base: Option<&str>) -> Result<String, String> {
    let local = sha1_hex(&data);
    let mut put = http
        .put(url)
        .bearer_auth(token)
        .header("x-save-name", utf8_percent(name))
        .header("x-device-id", device_id())
        .header("x-device-name", utf8_percent(&device_name()))
        .body(data);
    if let Some(b) = base {
        put = put.header("x-save-base", b);
    }
    let r: serde_json::Value = put
        .send()
        .await
        .and_then(|r| r.error_for_status())
        .map_err(|e| e.to_string())?
        .json()
        .await
        .unwrap_or_default();
    Ok(r["sha1"].as_str().map(String::from).unwrap_or(local))
}

#[derive(Serialize, Deserialize)]
struct Synced {
    sha1: String,
    name: String,
}

/// What the save on this PC was when it last matched the server (.synced).
fn read_synced(d: &Path) -> Option<Synced> {
    serde_json::from_slice(&std::fs::read(d.join(".synced")).ok()?).ok()
}

fn write_synced(d: &Path, sha1: &str, name: &str) {
    let _ = std::fs::write(d.join(".synced"), serde_json::to_vec(&Synced { sha1: sha1.into(), name: name.into() }).unwrap());
}

fn sha1_hex(data: &[u8]) -> String {
    sha1_smol::Sha1::from(data).digest().to_string()
}

/// The game's battery save on this PC (<game file name>.<ext>), newest first.
fn local_save(d: &Path, stem: &str) -> Option<PathBuf> {
    snapshot_dir(d)
        .into_iter()
        .filter(|(p, _)| p.file_stem().and_then(|s| s.to_str()) == Some(stem) && p.extension().map(|e| e != "rtc").unwrap_or(false))
        .max_by_key(|(_, v)| v.1)
        .map(|(p, _)| p)
}

#[derive(Default)]
struct SaveMeta {
    server_name: Option<String>,
    base: Option<String>,
}

fn now_secs() -> u64 {
    SystemTime::now().duration_since(SystemTime::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0)
}

fn safe_name(n: &str) -> String {
    let n: String = n.chars().map(|c| if "/\\:*?\"<>|".contains(c) || c.is_control() { '_' } else { c }).collect();
    let n = n.trim().trim_start_matches('.').to_string();
    if n.is_empty() { "game".into() } else { n }
}

/// "/f0.bin" or "/disc/track 1.bin" -> a path inside the game's folder, never above it.
fn safe_rel(p: &str) -> PathBuf {
    p.split(['/', '\\']).filter(|s| !s.is_empty() && *s != "." && *s != "..").map(safe_name).collect()
}

fn snapshot_dir(d: &Path) -> BTreeMap<PathBuf, (u64, SystemTime)> {
    std::fs::read_dir(d)
        .into_iter()
        .flatten()
        .flatten()
        .filter_map(|e| {
            let m = e.metadata().ok()?;
            if !m.is_file() || e.file_name().to_string_lossy().starts_with('.') {
                return None;
            }
            Some((e.path(), (m.len(), m.modified().ok()?)))
        })
        .collect()
}

/// The battery save the game wrote, if it changed: <stem>.* first, else the newest file.
fn changed_save(d: &Path, before: &BTreeMap<PathBuf, (u64, SystemTime)>, stem: &str) -> Option<(PathBuf, Vec<u8>)> {
    let now = snapshot_dir(d);
    let mut changed: Vec<(&PathBuf, &(u64, SystemTime))> =
        now.iter().filter(|(p, v)| before.get(*p) != Some(*v) && !p.to_string_lossy().ends_with(".rtc")).collect();
    changed.sort_by_key(|(p, v)| (p.file_stem().and_then(|s| s.to_str()) != Some(stem), std::cmp::Reverse(v.1)));
    let (p, _) = changed.first()?;
    let data = std::fs::read(p).ok()?;
    (!data.is_empty()).then(|| ((*p).clone(), data))
}

/// RetroArch's settings for the app's games: a file of the app's own (never
/// the player's RetroArch settings), with the app's folders, the controller
/// profiles that come with the app's RetroArch, no menu on the Guide button
/// (that opens RcadeStation's), and commands from the app on RA_CMD_PORT.
fn write_retroarch_cfg(cfg: &Config, l: &Launcher, save_dir: &Path, bios_dir: &Path, system: &str) -> Result<PathBuf, String> {
    // Flycast looks for its BIOS in system/dc/
    if system == "dc" {
        let dc = bios_dir.join("dc");
        let _ = std::fs::create_dir_all(&dc);
        for f in ["dc_boot.bin", "dc_flash.bin"] {
            if bios_dir.join(f).is_file() {
                let _ = std::fs::copy(bios_dir.join(f), dc.join(f));
            }
        }
    }
    let q = |p: &Path| p.to_string_lossy().replace('\\', "/");
    let mut text = format!(
        "savefile_directory = \"{}\"\nsavestate_directory = \"{}\"\nsystem_directory = \"{}\"\n\
         savefiles_in_content_dir = \"false\"\nsavestates_in_content_dir = \"false\"\nsystemfiles_in_content_dir = \"false\"\n\
         sort_savefiles_enable = \"false\"\nsort_savestates_enable = \"false\"\n\
         sort_savefiles_by_content_enable = \"false\"\nsort_savestates_by_content_enable = \"false\"\n\
         config_save_on_exit = \"false\"\nvideo_fullscreen = \"{}\"\npause_nonactive = \"false\"\n\
         input_autodetect_enable = \"true\"\ninput_menu_toggle_btn = \"nul\"\ninput_menu_toggle_axis = \"nul\"\n\
         input_menu_toggle_gamepad_combo = \"0\"\nnetwork_cmd_enable = \"true\"\nnetwork_cmd_port = \"{}\"\n\
         savestate_auto_index = \"false\"\nquit_press_twice = \"false\"\nstate_slot = \"0\"\nmenu_show_load_content_animation = \"false\"\n",
        q(save_dir),
        q(&save_dir.join("states")),
        q(bios_dir),
        cfg.fullscreen,
        RA_CMD_PORT
    );
    if let Some(home) = emulators::retroarch_home(l) {
        let auto = home.join("autoconfig");
        if auto.is_dir() {
            emulators::retroarch_no_menu_button(&auto);
            text += &format!("joypad_autoconfig_dir = \"{}\"\n", q(&auto));
        }
        for (key, dir) in [("assets_directory", "assets"), ("overlay_directory", "overlays"), ("video_shader_dir", "shaders"),
                           ("audio_filter_dir", "filters/audio"), ("video_filter_dir", "filters/video")] {
            if home.join(dir).is_dir() {
                text += &format!("{key} = \"{}\"\n", q(&home.join(dir)));
            }
        }
    }
    // RetroArch ignores folders that aren't there yet (and saves somewhere else)
    let _ = std::fs::create_dir_all(save_dir.join("states"));
    let dir = data_dir().join("retroarch");
    std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let p = dir.join("retroarch.cfg");
    std::fs::write(&p, text).map_err(|e| e.to_string())?;
    let _ = std::fs::remove_file(data_dir().join("retroarch-rcade.cfg"));
    Ok(p)
}

/// PCSX2 needs a BIOS picked once: put the server's in its BIOS folder and pick
/// it, unless one is picked already. Skips its first-run wizard the same way.
fn prepare_pcsx2(l: &Launcher, bios_dir: &Path) -> Result<(), String> {
    let bios: Vec<PathBuf> = std::fs::read_dir(bios_dir)
        .into_iter()
        .flatten()
        .flatten()
        .map(|e| e.path())
        .filter(|p| p.extension().map(|e| e.eq_ignore_ascii_case("bin")).unwrap_or(false))
        .collect();
    let root = if cfg!(windows) && l.program.with_file_name("portable.txt").is_file() {
        l.program.parent().unwrap().to_path_buf()
    } else if cfg!(windows) {
        dirs::document_dir().unwrap_or_default().join("PCSX2")
    } else if l.kind == "flatpak" {
        dirs::home_dir().unwrap_or_default().join(".var/app/net.pcsx2.PCSX2/config/PCSX2")
    } else {
        dirs::config_dir().unwrap_or_default().join("PCSX2")
    };
    let ini = root.join("inis").join("PCSX2.ini");
    let pcsx_bios = root.join("bios");
    let _ = std::fs::create_dir_all(&pcsx_bios);
    for b in &bios {
        let dest = pcsx_bios.join(b.file_name().unwrap());
        if !dest.exists() {
            let _ = std::fs::copy(b, &dest);
        }
    }
    let have_any = std::fs::read_dir(&pcsx_bios).map(|mut d| d.next().is_some()).unwrap_or(false);
    if !have_any {
        return Err("PlayStation 2 games need a BIOS dumped from your own console. Ask your server's admin to add it under Settings → BIOS.".into());
    }
    if let Some(first) = bios.first() {
        emulators::ini_set_missing(&ini, "Filenames", "BIOS", &first.file_name().unwrap().to_string_lossy())
            .map_err(|e| e.to_string())?;
    }
    emulators::ini_set_missing(&ini, "UI", "SetupWizardIncomplete", "false").map_err(|e| e.to_string())?;
    Ok(())
}

// ---- RPCS3 and Cemu: the app's own copies keep their settings and system files apart
// from any the player has (on Linux by pointing XDG_* at the app's folder; the Windows
// copies are portable: RPCS3 keeps everything beside its exe, Cemu in a "portable" folder)

/// Where an emulator keeps its things when the app runs it (Linux; XDG_* point here).
fn emu_home(id: &str) -> PathBuf {
    data_dir().join("emu-home").join(id)
}

/// The XDG_* folders for the app's copy (Linux, not the player's own install or a Flatpak).
fn private_env(cmd: &mut std::process::Command, l: &Launcher, home: &Path) {
    if cfg!(windows) || l.kind != "installed" {
        return;
    }
    let base = home.parent().and_then(Path::parent).unwrap_or(home);   // <emu-home>/<id>
    cmd.env("XDG_CONFIG_HOME", base.join("config"))
        .env("XDG_DATA_HOME", base.join("data"))
        .env("XDG_CACHE_HOME", base.join("cache"));
}

/// RPCS3's own folder (config.yml, dev_flash, dev_hdd0...).
/// The game on the player's Discord (discord.rs), unless they turned it off: its name, system
/// and public box picture from the server (/presence), asked in the background.
pub fn discord_show(cfg: &Config, server: &str, gid: i64) {
    if !cfg.discord {
        return;
    }
    let Some(token) = cfg.token_for(server).map(|t| t.token.clone()) else { return };
    let url = format!("{}/api/games/{gid}/presence", server.trim_end_matches('/'));
    tauri::async_runtime::spawn(async move {
        let start = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs() as i64).unwrap_or(0);
        let r = net::client().get(&url).bearer_auth(&token).timeout(Duration::from_secs(20)).send().await;
        let Ok(r) = r.and_then(|r| r.error_for_status()) else { return };   // (an older server: nothing shown)
        let Ok(v) = r.json::<serde_json::Value>().await else { return };
        crate::discord::show(crate::discord::Game {
            title: v["title"].as_str().unwrap_or("").to_string(),
            system: v["system"].as_str().unwrap_or("").to_string(),
            cover: v["cover"].as_str().map(String::from),
            start,
        });
    });
}

/// RPCS3's cache folder (its compiled code and shaders), where its own setup keeps it.
fn rpcs3_cache(l: &Launcher) -> PathBuf {
    if cfg!(windows) {
        return rpcs3_home(l).join("cache");
    }
    if l.kind == "installed" {
        return emu_home("rpcs3").join("cache").join("rpcs3").join("cache");
    }
    if l.kind == "flatpak" {
        return dirs::home_dir().unwrap_or_default().join(".var/app/net.rpcs3.RPCS3/cache/rpcs3/cache");
    }
    dirs::cache_dir().unwrap_or_default().join("rpcs3").join("cache")
}

fn rpcs3_home(l: &Launcher) -> PathBuf {
    if cfg!(windows) && l.kind == "installed" {
        return l.program.parent().map(Path::to_path_buf).unwrap_or_default();
    }
    if l.kind == "installed" {
        return emu_home("rpcs3").join("config").join("rpcs3");
    }
    if l.kind == "flatpak" {
        return dirs::home_dir().unwrap_or_default().join(".var/app/net.rpcs3.RPCS3/config/rpcs3");
    }
    if cfg!(windows) {
        return l.program.parent().map(Path::to_path_buf).unwrap_or_default();
    }
    dirs::config_dir().unwrap_or_default().join("rpcs3")
}

fn is_ext(p: &Path, ext: &str) -> bool {
    p.extension().map(|e| e.eq_ignore_ascii_case(ext)).unwrap_or(false)
}

/// The installed game's EBOOT.BIN, when this package was installed into RPCS3 before.
fn pkg_installed(gdir: &Path) -> Option<PathBuf> {
    let v: serde_json::Value = serde_json::from_slice(&std::fs::read(gdir.join(".pkg-installed")).ok()?).ok()?;
    Some(PathBuf::from(v["eboot"].as_str()?)).filter(|p| p.is_file())
}

/// The installed package's content id (UP0700-NPUB31136_00-TALESOFXILLIA1DC).
fn pkg_content_id(gdir: &Path) -> Option<String> {
    let v: serde_json::Value = serde_json::from_slice(&std::fs::read(gdir.join(".pkg-installed")).ok()?).ok()?;
    v["content_id"].as_str().map(String::from)
}

/// The game's licences (.rap) where RPCS3 looks for them: exdata/<content id>.rap.
fn install_raps(gdir: &Path, home: &Path) -> Result<(), String> {
    let exdata = home.join("dev_hdd0").join("home").join("00000001").join("exdata");
    for p in std::fs::read_dir(gdir).into_iter().flatten().flatten().map(|e| e.path()) {
        if is_ext(&p, "rap") {
            let stem = p.file_stem().and_then(|s| s.to_str()).unwrap_or_default().to_string();
            std::fs::create_dir_all(&exdata).map_err(|e| e.to_string())?;
            std::fs::copy(&p, exdata.join(format!("{stem}.rap"))).map_err(|e| format!("Couldn't put the game's licence in place ({e})"))?;
        }
    }
    Ok(())
}

/// Installs a PS3 package into RPCS3 (dev_hdd0/game/<title id>), then drops the download
/// (the installed game is what's played). Returns the EBOOT.BIN to start.
async fn install_pkg(l: &Launcher, home: &Path, pkg: &Path, gdir: &Path) -> Result<PathBuf, String> {
    let mut h = [0u8; 0x60];
    std::fs::File::open(pkg).and_then(|mut f| std::io::Read::read_exact(&mut f, &mut h)).map_err(|e| e.to_string())?;
    if &h[..4] != b"\x7fPKG" {
        return Err("This isn't a PS3 package file.".into());
    }
    let cid = String::from_utf8_lossy(&h[0x30..0x54]).trim_end_matches('\0').to_string();
    let tid = cid.get(7..16).ok_or("The package doesn't name its game.")?.to_string();
    install_raps(gdir, home)?;
    let mut c = std::process::Command::new(&l.program);
    c.args(&l.pre_args);
    private_env(&mut c, l, home);
    if !fuse2_present() {
        c.env("APPIMAGE_EXTRACT_AND_RUN", "1");
    }
    // (headless: RPCS3 installs without asking)
    c.arg("--headless").arg("--installpkg").arg(pkg);
    let st = tokio::task::spawn_blocking(move || c.status()).await.map_err(|e| e.to_string())?;
    let eboot = home.join("dev_hdd0").join("game").join(&tid).join("USRDIR").join("EBOOT.BIN");
    if !eboot.is_file() {
        return Err(format!("RPCS3 couldn't install the game ({}).", st.map(|s| s.to_string()).unwrap_or_else(|e| e.to_string())));
    }
    let mark = serde_json::json!({ "eboot": eboot.to_string_lossy(), "content_id": cid });
    std::fs::write(gdir.join(".pkg-installed"), mark.to_string()).map_err(|e| e.to_string())?;
    let _ = std::fs::remove_file(pkg);
    Ok(eboot)
}

/// Settings so RPCS3 starts straight into the game: no welcome box, no questions.
fn quiet_rpcs3(home: &Path) -> Result<(), String> {
    let ini = home.join("GuiConfigs").join("CurrentSettings.ini");
    for (k, v) in [("infoBoxEnabledWelcome", "false"), ("infoBoxEnabledInstallPUP", "false"),
                   ("confirmationBoxExitGame", "false"), ("confirmationRestart", "false")] {
        emulators::ini_set_missing(&ini, "main_window", k, v).map_err(|e| e.to_string())?;
    }
    Ok(())
}

/// The PS3 system software, installed once from the server's PS3UPDAT.PUP.
async fn prepare_rpcs3(l: &Launcher, home: &Path, bios_dir: &Path) -> Result<(), String> {
    quiet_rpcs3(home)?;
    let have = |h: &Path| h.join("dev_flash").join("vsh").join("module").join("vsh.self").is_file();
    if have(home) {
        return Ok(());
    }
    let pup = std::fs::read_dir(bios_dir).into_iter().flatten().flatten().map(|e| e.path())
        .find(|p| p.extension().map(|e| e.eq_ignore_ascii_case("pup")).unwrap_or(false))
        .ok_or("PS3 games need the PS3 system software: ask your server's admin to add PS3UPDAT.PUP (Sony's official update file) under Settings → BIOS.")?;
    let mut c = std::process::Command::new(&l.program);
    c.args(&l.pre_args);
    private_env(&mut c, l, home);
    if !fuse2_present() {
        c.env("APPIMAGE_EXTRACT_AND_RUN", "1");
    }
    // (headless: RPCS3 installs without asking; with its window it asks first)
    c.arg("--headless").arg("--installfw").arg(&pup);
    let st = tokio::task::spawn_blocking(move || c.status()).await.map_err(|e| e.to_string())?;
    if !have(home) {
        return Err(format!("RPCS3 couldn't install the PS3 system software ({}).", st.map(|s| s.to_string()).unwrap_or_else(|e| e.to_string())));
    }
    Ok(())
}

/// PS3 online: the RPCN account RPCS3 saved, by its name. RPCS3's own window makes the
/// account and signs in to it (Configuration → RPCN): its passwords are its own business.
fn rpcn_account(home: &Path) -> Option<String> {
    let path = if cfg!(windows) { home.join("config").join("rpcn.yml") } else { home.join("rpcn.yml") };
    let t = std::fs::read_to_string(path).ok()?;
    let get = |k: &str| t.lines().find_map(|l| l.trim().strip_prefix(&format!("{k}:")).map(|v| v.trim().trim_matches('"').to_string()));
    let (npid, pw) = (get("NPID")?, get("Password")?);
    (!npid.is_empty() && !pw.is_empty()).then_some(npid)
}

/// PS3 online, for Settings: the RPCN account's name, if one is saved.
pub fn ps3_online_status(cfg: &Config) -> Option<String> {
    let l = emulators::locate_for_play(cfg, emulators::by_id("rpcs3")?)?;
    rpcn_account(&rpcs3_home(&l))
}

/// PS3 online, for Settings: opens RPCS3's own window, where Configuration → RPCN makes an
/// account (RPCN sends a code by email) or signs in to one. Installs RPCS3 first if needed.
pub async fn ps3_online_setup(cfg: &Config, progress: &crate::net::Progress) -> Result<(), String> {
    let emu = emulators::by_id("rpcs3").ok_or("RPCS3 is missing")?;
    let l = match emulators::locate_for_play(cfg, emu) {
        Some(l) => l,
        None => Launcher { program: emulators::install(emu, progress).await?, pre_args: vec![], kind: "installed" },
    };
    let home = rpcs3_home(&l);
    quiet_rpcs3(&home)?;
    let mut c = std::process::Command::new(&l.program);
    c.args(&l.pre_args);
    private_env(&mut c, &l, &home);
    if !fuse2_present() {
        c.env("APPIMAGE_EXTRACT_AND_RUN", "1");
    }
    c.spawn().map_err(|e| format!("Couldn't open RPCS3: {e}"))?;
    Ok(())
}

/// Wii U online (Pretendo): where Cemu reads otp.bin and seeprom.bin, the folder its mlc01 is in.
fn cemu_user_dir(l: &Launcher) -> PathBuf {
    let home = cemu_home(l);
    cemu_mlc(l, &home).parent().map(Path::to_path_buf).unwrap_or(home)
}

/// The Cemu the app plays Wii U games with, installed first if needed.
async fn cemu_launcher(cfg: &Config, progress: &crate::net::Progress) -> Result<Launcher, String> {
    let emu = emulators::by_id("cemu").ok_or("Cemu is missing")?;
    Ok(match emulators::locate_for_play(cfg, emu) {
        Some(l) => l,
        None => Launcher { program: emulators::install(emu, progress).await?, pre_args: vec![], kind: "installed" },
    })
}

/// Wii U online: the console's account Cemu would go online as (its folder name, such as
/// 80000001), if the player's own online files are in place.
fn wiiu_account(l: &Launcher) -> Option<String> {
    let user = cemu_user_dir(l);
    if !user.join("otp.bin").is_file() || !user.join("seeprom.bin").is_file() {
        return None;
    }
    let act = cemu_mlc(l, &cemu_home(l)).join("usr/save/system/act");
    let mut ids: Vec<String> = std::fs::read_dir(act).ok()?.flatten()
        .filter(|e| e.path().join("account.dat").is_file())
        .filter_map(|e| e.file_name().to_str().map(str::to_string))
        .filter(|n| u32::from_str_radix(n, 16).is_ok())
        .collect();
    ids.sort();
    ids.into_iter().next()
}

/// Settings → Online play: the Wii U account name in the player's account.dat, or its number.
pub fn wiiu_online_status(cfg: &Config) -> Option<String> {
    let l = emulators::locate_for_play(cfg, emulators::by_id("cemu")?)?;
    let id = wiiu_account(&l)?;
    let dat = cemu_mlc(&l, &cemu_home(&l)).join("usr/save/system/act").join(&id).join("account.dat");
    let name = std::fs::read_to_string(dat).ok().and_then(|t| {
        t.lines().find_map(|x| x.strip_prefix("AccountId=").map(|v| v.trim().to_string())).filter(|v| !v.is_empty())
    });
    Some(name.unwrap_or(id))
}

/// Settings → Online play: copies the player's own Wii U online files, dumped from their
/// console with Dumpling, into the app's Cemu: otp.bin and seeprom.bin, and from its mlc01
/// the accounts (usr/save/system/act) and the console's certificates (sys/title/0005001b).
pub async fn wiiu_online_import(cfg: &Config, progress: &crate::net::Progress, src: &Path) -> Result<String, String> {
    fn find(dir: &Path, name: &str, depth: u32) -> Option<PathBuf> {
        let mut dirs = vec![];
        for e in std::fs::read_dir(dir).ok()?.flatten() {
            let p = e.path();
            if p.file_name().map(|n| n.to_string_lossy().eq_ignore_ascii_case(name)).unwrap_or(false) {
                return Some(p);
            }
            if p.is_dir() {
                dirs.push(p);
            }
        }
        if depth == 0 {
            return None;
        }
        dirs.iter().find_map(|d| find(d, name, depth - 1))
    }
    fn copy_tree(from: &Path, to: &Path) -> std::io::Result<()> {
        std::fs::create_dir_all(to)?;
        for e in std::fs::read_dir(from)?.flatten() {
            let (a, b) = (e.path(), to.join(e.file_name()));
            if a.is_dir() { copy_tree(&a, &b)?; } else { std::fs::copy(&a, &b)?; }
        }
        Ok(())
    }
    let otp = find(src, "otp.bin", 3).ok_or("That folder has no otp.bin: pick the folder Dumpling made (its \"Online Files\").")?;
    let seeprom = find(src, "seeprom.bin", 3).ok_or("That folder has no seeprom.bin: dump the online files with Dumpling.")?;
    let mlc_src = find(src, "mlc01", 3).ok_or("That folder has no mlc01 folder: dump the online files with Dumpling.")?;
    if !mlc_src.join("usr/save/system/act").is_dir() {
        return Err("The dump has no Wii U accounts (mlc01/usr/save/system/act): dump the online files with Dumpling.".into());
    }
    let l = cemu_launcher(cfg, progress).await?;
    let user = cemu_user_dir(&l);
    let mlc = cemu_mlc(&l, &cemu_home(&l));
    let e = |x: std::io::Error| format!("Couldn't copy the online files: {x}");
    std::fs::create_dir_all(&user).map_err(e)?;
    std::fs::copy(&otp, user.join("otp.bin")).map_err(e)?;
    std::fs::copy(&seeprom, user.join("seeprom.bin")).map_err(e)?;
    copy_tree(&mlc_src.join("usr/save/system/act"), &mlc.join("usr/save/system/act")).map_err(e)?;
    let certs = mlc_src.join("sys/title/0005001b");
    if certs.is_dir() {
        copy_tree(&certs, &mlc.join("sys/title/0005001b")).map_err(e)?;
    }
    wiiu_online_status(cfg).ok_or_else(|| "The files were copied, but no account in them has an account.dat.".to_string())
}

// ---- Eden (Switch)

/// Eden's data folder (keys, nand, sdmc, load) and its qt-config.ini. The app's copy keeps
/// both to itself: under the app's emulator home (Linux), in the portable "user" folder
/// beside eden.exe (Windows).
fn eden_dirs(l: &Launcher) -> (PathBuf, PathBuf) {
    if cfg!(windows) {
        let user = l.program.parent().map(Path::to_path_buf).unwrap_or_default().join("user");
        return (user.clone(), user.join("config").join("qt-config.ini"));
    }
    if l.kind == "installed" {
        let h = emu_home("eden");
        return (h.join("data").join("eden"), h.join("config").join("eden").join("qt-config.ini"));
    }
    (dirs::data_dir().unwrap_or_default().join("eden"), dirs::config_dir().unwrap_or_default().join("eden").join("qt-config.ini"))
}

/// Makes the player's own profile the first in Eden's profiles (its id worked out from the
/// server and the account, so it is the same on every PC and the save folders match), moving
/// the save folder of a profile Eden made up by itself. Answers its save folder's name.
fn eden_profile(data: &Path, who: &str, name: &str) -> Result<String, String> {
    use sha2::{Digest, Sha256};
    let mut id = [0u8; 16];
    id.copy_from_slice(&Sha256::digest(format!("rcade-eden {who}").as_bytes())[..16]);
    // (the folder is the 16 bytes backwards, in capitals)
    let folder = |u: &[u8]| u.iter().rev().map(|b| format!("{b:02X}")).collect::<String>();
    let mine = folder(&id);
    let path = data.join("nand").join("system").join("save").join("8000000000000010").join("su").join("avators").join("profiles.dat");
    let mut raw = std::fs::read(&path).unwrap_or_default();
    raw.resize(0x650, 0);
    let first = raw[0x10..0x20].to_vec();
    if first == id {
        return Ok(mine);
    }
    let saves = data.join("nand").join("user").join("save").join("0000000000000000");
    if first.iter().any(|&b| b != 0) {
        let old = saves.join(folder(&first));
        if old.is_dir() && !saves.join(&mine).exists() {
            let _ = std::fs::rename(&old, saves.join(&mine));
        }
    }
    let mut user = vec![0u8; 0xC8];
    user[..16].copy_from_slice(&id);
    user[16..32].copy_from_slice(&id);
    let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
    user[32..40].copy_from_slice(&now.to_le_bytes());
    let mut n = name.as_bytes().to_vec();
    if n.is_empty() {
        n = b"Player".to_vec();
    }
    n.truncate(0x20);
    user[40..40 + n.len()].copy_from_slice(&n);
    raw[0x10..0x10 + 0xC8].copy_from_slice(&user);
    std::fs::create_dir_all(path.parent().unwrap()).map_err(|e| e.to_string())?;
    std::fs::write(&path, &raw).map_err(|e| format!("Couldn't set up Eden's profile ({e})"))?;
    Ok(mine)
}

/// Sets keys in one section of an ini file's text (each replaced, or added at the section's end).
fn ini_set_all(text: &str, section: &str, kv: &[(String, String)]) -> String {
    let mut out: Vec<String> = Vec::new();
    let mut left: Vec<&(String, String)> = kv.iter().collect();
    let (mut in_sec, mut seen) = (false, false);
    let flush = |out: &mut Vec<String>, left: &mut Vec<&(String, String)>| {
        // (before the section's trailing blank lines)
        let at = out.iter().rposition(|l| !l.trim().is_empty()).map(|i| i + 1).unwrap_or(out.len());
        for (k, v) in left.drain(..).rev() {
            out.insert(at, format!("{k}={v}"));
        }
    };
    for line in text.lines() {
        let t = line.trim();
        if t.starts_with('[') && t.ends_with(']') {
            if in_sec {
                flush(&mut out, &mut left);
            }
            in_sec = &t[1..t.len() - 1] == section;
            seen |= in_sec;
        } else if in_sec {
            if let Some((k, _)) = t.split_once('=') {
                if let Some(i) = left.iter().position(|(kk, _)| kk == k.trim()) {
                    let (k, v) = left.remove(i);
                    out.push(format!("{k}={v}"));
                    continue;
                }
            }
        }
        out.push(line.to_string());
    }
    if in_sec {
        flush(&mut out, &mut left);
    }
    if !seen {
        out.push(format!("[{section}]"));
        for (k, v) in left {
            out.push(format!("{k}={v}"));
        }
    }
    let mut t = out.join("\n");
    t.push('\n');
    t
}

/// Eden's settings the app keeps: no update or telemetry prompts, its keys found, its
/// sound off in tests (RCADE_NO_SOUND).
fn eden_base_settings(conf: &Path) {
    let mut t = std::fs::read_to_string(conf).unwrap_or_default();
    let set = |t: &str, sec: &str, kv: &[(&str, &str)]| {
        let kv: Vec<(String, String)> = kv.iter().flat_map(|(k, v)| [(format!("{k}\\default"), "false".to_string()), (k.to_string(), v.to_string())]).collect();
        ini_set_all(t, sec, &kv)
    };
    t = set(&t, "UI", &[("confirmClose", "false"), ("calloutFlags", "1"), ("firstStart", "false"), ("check_for_updates", "false"), ("enable_discord_presence", "false"), ("pauseWhenInBackground", "false")]);
    t = set(&t, "WebService", &[("enable_telemetry", "false")]);
    if std::env::var_os("RCADE_NO_SOUND").is_some() {
        t = set(&t, "Audio", &[("output_engine", "null"), ("volume", "0")]);
    }
    if let Some(d) = conf.parent() {
        let _ = std::fs::create_dir_all(d);
    }
    let _ = std::fs::write(conf, t);
}

/// The Switch's keys and firmware, from the server's BIOS files (the admin's own console's):
/// prod.keys (and title.keys) to keys/, the firmware's NCAs to the system NAND, once.
async fn prepare_eden(data: &Path, bios_dir: &Path) -> Result<(), String> {
    let find = |name: &str| std::fs::read_dir(bios_dir).into_iter().flatten().flatten().map(|e| e.path())
        .find(|p| p.file_name().map(|n| n.to_string_lossy().eq_ignore_ascii_case(name)).unwrap_or(false));
    let prod = find("prod.keys").ok_or("Switch games need the Switch's keys: ask your server's admin to add prod.keys (dumped from their own console with Lockpick_RCM) under Settings → BIOS.")?;
    let keys = data.join("keys");
    std::fs::create_dir_all(&keys).map_err(|e| e.to_string())?;
    let same = |a: &Path, b: &Path| std::fs::read(a).ok() == std::fs::read(b).ok();
    for (src, name) in [(Some(prod), "prod.keys"), (find("title.keys"), "title.keys")] {
        if let Some(src) = src {
            let dst = keys.join(name);
            if !same(&src, &dst) {
                std::fs::copy(&src, &dst).map_err(|e| format!("Couldn't copy the Switch's {name}: {e}"))?;
            }
        }
    }
    let reg = data.join("nand").join("system").join("Contents").join("registered");
    let have_fw = std::fs::read_dir(&reg).map(|mut d| d.next().is_some()).unwrap_or(false);
    if let (false, Some(zip)) = (have_fw, find("firmware.zip")) {
        let tmp = data.join("firmware.new");
        let _ = std::fs::remove_dir_all(&tmp);
        std::fs::create_dir_all(&tmp).map_err(|e| e.to_string())?;
        let (z, t) = (zip.clone(), tmp.clone());
        tokio::task::spawn_blocking(move || net::extract(&z, &t)).await.map_err(|e| e.to_string())??;
        std::fs::create_dir_all(&reg).map_err(|e| e.to_string())?;
        fn ncas(d: &Path, out: &mut Vec<PathBuf>) {
            for e in std::fs::read_dir(d).into_iter().flatten().flatten() {
                let p = e.path();
                if p.is_dir() { ncas(&p, out); } else if is_ext(&p, "nca") { out.push(p); }
            }
        }
        let mut list = vec![];
        ncas(&tmp, &mut list);
        for p in &list {
            let _ = std::fs::rename(p, reg.join(p.file_name().unwrap()));
        }
        let _ = std::fs::remove_dir_all(&tmp);
        log::info!("play: Switch firmware installed ({} files)", list.len());
    }
    Ok(())
}

/// Eden's controllers: each connected pad a Pro Controller, its buttons the device's own
/// (what Eden's "auto map" writes: Switch buttons by position, A on the right, ZL/ZR the
/// triggers). Players without a pad are left unplugged.
#[cfg(any(target_os = "linux", windows))]
fn eden_pads(conf: &Path) {
    use crate::sdlpads::{In, Out};
    let pads = crate::sdlpads::list();
    if pads.is_empty() {
        return;   // (no controller now: what was written last time still names the player's pad)
    }
    // SDL_GamepadButton / SDL_GamepadAxis numbers
    const SOUTH: i32 = 0; const EAST: i32 = 1; const WEST: i32 = 2; const NORTH: i32 = 3;
    const BACK: i32 = 4; const GUIDE: i32 = 5; const START: i32 = 6; const LSTICK: i32 = 7; const RSTICK: i32 = 8;
    const LSHOULDER: i32 = 9; const RSHOULDER: i32 = 10; const UP: i32 = 11; const DOWN: i32 = 12; const LEFT: i32 = 13; const RIGHT: i32 = 14;
    const MISC1: i32 = 15;
    let buttons: [(&str, Out); 22] = [
        ("button_a", Out::Button(EAST)), ("button_b", Out::Button(SOUTH)), ("button_x", Out::Button(NORTH)), ("button_y", Out::Button(WEST)),
        ("button_lstick", Out::Button(LSTICK)), ("button_rstick", Out::Button(RSTICK)), ("button_l", Out::Button(LSHOULDER)), ("button_r", Out::Button(RSHOULDER)),
        ("button_zl", Out::Axis(4)), ("button_zr", Out::Axis(5)), ("button_plus", Out::Button(START)), ("button_minus", Out::Button(BACK)),
        ("button_dleft", Out::Button(LEFT)), ("button_dup", Out::Button(UP)), ("button_dright", Out::Button(RIGHT)), ("button_ddown", Out::Button(DOWN)),
        ("button_slleft", Out::Button(LSHOULDER)), ("button_srleft", Out::Button(RSHOULDER)), ("button_home", Out::Button(GUIDE)), ("button_screenshot", Out::Button(MISC1)),
        ("button_slright", Out::Button(LSHOULDER)), ("button_srright", Out::Button(RSHOULDER)),
    ];
    let mut seen: HashMap<String, usize> = HashMap::new();
    let mut kv: Vec<(String, String)> = vec![];
    let mut put = |kv: &mut Vec<(String, String)>, k: String, v: String| {
        kv.push((format!("{k}\\default"), "false".into()));
        kv.push((k, v));
    };
    for i in 0..8usize {
        let pre = format!("player_{i}_");
        let Some(p) = pads.get(i) else {
            if i > 0 {
                put(&mut kv, format!("{pre}connected"), "false".into());
            }
            continue;
        };
        let n = seen.entry(p.guid.clone()).or_insert(0);
        let port = *n;
        *n += 1;
        // (Eden's GUID: SDL's, its name checksum, bytes 2-3, zeroed)
        let mut g = p.guid.to_lowercase();
        if g.len() == 32 {
            g.replace_range(4..8, "0000");
        }
        let base = format!("engine:sdl,guid:{g},port:{port}");
        let find = |o: Out| p.binds.iter().find(|(out, _)| *out == o).map(|(_, i)| *i);
        put(&mut kv, format!("{pre}connected"), "true".into());
        put(&mut kv, format!("{pre}type"), "0".into());
        for (key, o) in buttons {
            let v = match find(o) {
                Some(In::Button(b)) => format!("button:{b},{base}"),
                Some(In::Axis { axis, min, max }) => format!("axis:{axis},{base},invert:{},threshold:0.5", if max < min || (min < 0 && max <= 0) { "-" } else { "+" }),
                Some(In::Hat { hat, mask }) => {
                    let dir = match mask { 1 => "up", 2 => "right", 4 => "down", 8 => "left", _ => "" };
                    format!("direction:{dir},{base},hat:{hat}")
                }
                None => String::new(),
            };
            put(&mut kv, format!("{pre}{key}"), format!("\"{v}\""));
        }
        for (key, x, y) in [("lstick", 0, 1), ("rstick", 2, 3)] {
            let ax = |a: i32| match find(Out::Axis(a)) { Some(In::Axis { axis, .. }) => axis, _ => a };
            put(&mut kv, format!("{pre}{key}"), format!("\"axis_x:{},axis_y:{},deadzone:0.150000,{base},invert_x:+,invert_y:+,offset_x:0.000000,offset_y:0.000000,range:1.000000\"", ax(x), ax(y)));
        }
        put(&mut kv, format!("{pre}motionleft"), format!("\"{base},motion:0\""));
        put(&mut kv, format!("{pre}motionright"), format!("\"{base},motion:0\""));
    }
    let t = std::fs::read_to_string(conf).unwrap_or_default();
    let _ = std::fs::write(conf, ini_set_all(&t, "Controls", &kv));
}

#[cfg(not(any(target_os = "linux", windows)))]
fn eden_pads(_conf: &Path) {}

/// Cemu's settings folder (settings.xml, controllerProfiles).
fn cemu_home(l: &Launcher) -> PathBuf {
    if cfg!(windows) && l.kind == "installed" {
        return l.program.parent().map(|d| d.join("portable")).unwrap_or_default();
    }
    if l.kind == "installed" {
        return emu_home("cemu").join("config").join("Cemu");
    }
    if l.kind == "flatpak" {
        return dirs::home_dir().unwrap_or_default().join(".var/app/info.cemu.Cemu/config/Cemu");
    }
    dirs::config_dir().unwrap_or_default().join("Cemu")
}

/// Cemu's Wii U storage (mlc01): installed updates and DLC, saves.
fn cemu_mlc(l: &Launcher, home: &Path) -> PathBuf {
    if cfg!(windows) && l.kind == "installed" {
        return home.join("mlc01");
    }
    if l.kind == "installed" {
        return emu_home("cemu").join("data").join("Cemu").join("mlc01");
    }
    if l.kind == "flatpak" {
        return dirs::home_dir().unwrap_or_default().join(".var/app/info.cemu.Cemu/data/Cemu/mlc01");
    }
    dirs::data_dir().unwrap_or_default().join("Cemu").join("mlc01")
}

fn prepare_cemu(l: &Launcher, home: &Path) -> Result<(), String> {
    // (Windows: the "portable" folder beside Cemu.exe is what makes it keep everything there)
    std::fs::create_dir_all(home).map_err(|e| e.to_string())?;
    // without a settings.xml Cemu opens its "Getting started" wizard instead of the game;
    // the app's copy starts with Vulkan, no update checks and no graphic pack download offer
    let xml = home.join("settings.xml");
    if l.kind == "installed" && !xml.exists() {
        std::fs::write(&xml, CEMU_SETTINGS).map_err(|e| e.to_string())?;
    }
    // (a copy the app made before it wrote a sound section gets one; Cemu writes its own once changed)
    if l.kind == "installed" {
        if let Ok(t) = std::fs::read_to_string(&xml) {
            if !t.contains("<Audio>") {
                if let Some(i) = t.rfind("</content>") {
                    let _ = std::fs::write(&xml, format!("{}{CEMU_AUDIO}{}", &t[..i], &t[i..]));
                }
            }
        }
    }
    Ok(())
}

// ---- controllers for RPCS3 and Cemu: both start with none (RPCS3: keyboard only), so the
// app writes a profile for the pads connected when the game starts. A profile the player
// changed in the emulator stays theirs: the app only replaces what it wrote itself.

/// Writes `text` to `path` unless the file there is no longer the app's (changed since the
/// app wrote it). The app's last version is remembered by checksum in `<path>.rcade`.
fn write_managed(path: &Path, text: &str) {
    let mark = path.with_extension(format!("{}.rcade", path.extension().and_then(|e| e.to_str()).unwrap_or("")));
    if let Ok(now) = std::fs::read(path) {
        let ours = std::fs::read_to_string(&mark).map(|m| m.trim() == sha1_hex(&now)).unwrap_or(false);
        if !ours {
            log::info!("{} was changed by the player: left as it is", path.display());
            return;
        }
        if now == text.as_bytes() {
            return;
        }
    }
    if let Some(d) = path.parent() {
        let _ = std::fs::create_dir_all(d);
    }
    if std::fs::write(path, text).is_ok() {
        let _ = std::fs::write(&mark, sha1_hex(text.as_bytes()));
    }
}

/// XInput slots (0-3), the connected ones first.
fn xinput_slots() -> Vec<u32> {
    #[cfg(windows)]
    let on = |i: u32| crate::pad::xinput_retropad(i).is_some();
    #[cfg(not(windows))]
    let on = |_: u32| false;
    let (mut a, b): (Vec<u32>, Vec<u32>) = (0..4).partition(|&i| on(i));
    a.extend(b);
    a
}

/// RPCS3's controller bindings for one player (its own defaults for the handler).
fn rpcs3_player(n: usize, handler: &str, device: &str, map: Option<&crate::remap::Remap>) -> String {
    let xi = handler == "XInput";
    // (deadzones: XInput's own; SDL's as RPCS3 sets them for any pad)
    let dz = if xi { (7849, 8689, 30) } else { (8000, 8000, 0) };
    let mut o = format!("Player {n} Input:\n  Handler: {handler}\n  Device: \"{}\"\n  Config:\n", device.replace('"', "\\\""));
    // every PS3 button from the player's remap (the site's Controls), else the site's default
    for &(k, slot) in crate::remap::PS3 {
        o += &format!("    {k}: {}\n", crate::remap::rpcs3_value(map, slot, xi));
    }
    o += &format!("    PS Button: {}\n", if xi { "\"Guide,Start&Back\"" } else { "\"Back&Start,Guide\"" });
    o += &format!("    Left Stick Deadzone: {}\n    Right Stick Deadzone: {}\n", dz.0, dz.1);
    o += "    Left Stick Anti-Deadzone: 4259\n    Right Stick Anti-Deadzone: 4259\n";
    o += &format!("    Left Trigger Threshold: {}\n    Right Trigger Threshold: {}\n", dz.2, dz.2);
    o += "    Left Pad Squircling Factor: 4000\n    Right Pad Squircling Factor: 4000\n";
    o += "    Left Stick Multiplier: 100\n    Right Stick Multiplier: 100\n";
    o += "    Large Vibration Motor Multiplier: 100\n    Small Vibration Motor Multiplier: 100\n    Vibration Threshold: 63\n";
    o += "  Buddy Device: \"\"\n";
    o
}

/// RPCS3's global input profile: on Windows XInput pads 1-4; on Linux the pads connected
/// now, by SDL's names for them (RPCS3 numbers pads with the same name: "... 1", "... 2").
fn rpcs3_pads(home: &Path, remaps: &[crate::remap::Remap]) {
    let mut players = Vec::new();
    if cfg!(windows) {
        // (the connected slots first, so the first pad switched on is player 1 even when
        // it isn't in slot 1; the empty ones after, for pads switched on later)
        let slots = xinput_slots();
        for (i, slot) in slots.iter().enumerate() {
            players.push(rpcs3_player(i + 1, "XInput", &format!("XInput Pad #{}", slot + 1), remaps.get(i)));
        }
    } else {
        let mut seen: HashMap<String, usize> = HashMap::new();
        for p in crate::sdlpads::list().into_iter().take(4) {
            let n = seen.entry(p.name.clone()).or_insert(0);
            *n += 1;
            players.push(rpcs3_player(players.len() + 1, "SDL", &format!("{} {}", p.name, n), remaps.get(players.len())));
        }
        if players.is_empty() {
            return;   // (no controller now: what was written last time still names the player's pad)
        }
    }
    // (Windows: RPCS3 keeps config.yml and input_configs in "config" beside the exe;
    // GuiConfigs and the system files stay beside the exe itself)
    let dir = if cfg!(windows) { home.join("config") } else { home.to_path_buf() };
    write_managed(&dir.join("input_configs").join("global").join("Default.yml"), &players.concat());
}

/// Cemu's players: player 1 is the Wii U GamePad on the first controller, players 2-4 Wii U
/// Pro Controllers on the next ones, Cemu's own default layout (by position: the Wii U's A
/// is the right face button). Windows: XInput slots, the connected ones first; Linux: SDL,
/// which Cemu finds by GUID and the count among pads with that GUID. A player whose pad
/// isn't there now gets no profile (games count the controllers they see).
fn cemu_pads(home: &Path, remaps: &[crate::remap::Remap]) {
    // (api, uuid, display name) per pad
    let pads: Vec<(&str, String, String)> = if cfg!(windows) {
        let slots = xinput_slots();
        #[cfg(windows)]
        let connected = slots.iter().filter(|&&s| crate::pad::xinput_retropad(s).is_some()).count().max(1);
        #[cfg(not(windows))]
        let connected = 1;
        slots.into_iter().take(connected).map(|s| ("XInput", s.to_string(), format!("Controller {}", s + 1))).collect()
    } else {
        let mut seen: HashMap<String, usize> = HashMap::new();
        crate::sdlpads::list()
            .into_iter()
            .map(|p| {
                let n = seen.entry(p.guid.clone()).or_insert(0);
                *n += 1;
                ("SDLController", format!("{}_{}", *n - 1, p.guid), p.name)
            })
            .collect()
    };
    if pads.is_empty() {
        return;   // (no controller now: what was written last time still names the player's pad)
    }
    let dir = home.join("controllerProfiles");
    for i in 0..4usize {
        let path = dir.join(format!("controller{i}.xml"));
        match pads.get(i) {
            Some((api, uuid, name)) => write_managed(&path, &cemu_profile(i == 0, api, uuid, name, remaps.get(i))),
            None => remove_managed(&path),
        }
    }
}

/// One Cemu controller profile: the GamePad (player 1) or a Pro Controller.
fn cemu_profile(gamepad: bool, api: &str, uuid: &str, name: &str, remap: Option<&crate::remap::Remap>) -> String {
    // the pad's buttons from the player's remap (the site's Controls), else the site's default:
    // by position, Nintendo's way round (remap.rs cemu_mappings)
    let map = crate::remap::cemu_mappings(remap, gamepad, api == "XInput");
    let esc = |t: &str| t.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;");
    let kind = if gamepad { "Wii U GamePad" } else { "Wii U Pro Controller" };
    let mut x = format!("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<emulated_controller>\n    <type>{kind}</type>\n    <controller>\n");
    x += &format!("        <api>{api}</api>\n        <uuid>{}</uuid>\n        <display_name>{}</display_name>\n", esc(uuid), esc(name));
    x += "        <rumble>0</rumble>\n        <axis>\n            <deadzone>0.25</deadzone>\n            <range>1</range>\n        </axis>\n";
    x += "        <rotation>\n            <deadzone>0.25</deadzone>\n            <range>1</range>\n        </rotation>\n";
    x += "        <trigger>\n            <deadzone>0.25</deadzone>\n            <range>1</range>\n        </trigger>\n        <mappings>\n";
    for (m, b) in map {
        x += &format!("            <entry>\n                <mapping>{m}</mapping>\n                <button>{b}</button>\n            </entry>\n");
    }
    x += "        </mappings>\n    </controller>\n</emulated_controller>\n";
    x
}

/// Removes a file the app wrote, unless the player has changed it since.
fn remove_managed(path: &Path) {
    let mark = path.with_extension(format!("{}.rcade", path.extension().and_then(|e| e.to_str()).unwrap_or("")));
    let Ok(now) = std::fs::read(path) else { return };
    if std::fs::read_to_string(&mark).map(|m| m.trim() == sha1_hex(&now)).unwrap_or(false) {
        let _ = std::fs::remove_file(path);
        let _ = std::fs::remove_file(&mark);
    }
}

// ---- xemu: its own settings file (-config_path) beside the console's files

/// The blank, formatted Xbox hard disk the xemu project publishes (what xemu's own
/// first-run screen offers): games keep their saves on it.
const XEMU_HDD_URL: &str = "https://github.com/xemu-project/xemu-hdd-image/releases/download/1.0/xbox_hdd.qcow2.zip";

/// Copies the console's boot ROM and BIOS from the server's BIOS files, gets the blank
/// hard disk once, and writes xemu.toml (only when missing: the player's own changes in
/// xemu's menus stay). Returns the settings file's path.
async fn prepare_xemu(http: &reqwest::Client, home: &Path, bios_dir: &Path, progress: &Progress) -> Result<PathBuf, String> {
    std::fs::create_dir_all(home).map_err(|e| e.to_string())?;
    let find = |names: &[&str]| -> Option<PathBuf> {
        std::fs::read_dir(bios_dir).into_iter().flatten().flatten().map(|e| e.path()).find(|p| {
            let n = p.file_name().and_then(|n| n.to_str()).unwrap_or("").to_lowercase();
            names.iter().any(|w| n == *w)
        })
    };
    let need = "Xbox games need your console's MCPX boot ROM (mcpx_1.0.bin) and BIOS (Complex_4627.bin): ask your server's admin to add them under Settings → BIOS.";
    let mcpx = find(&["mcpx_1.0.bin"]).ok_or(need)?;
    let flash = find(&["complex_4627.bin", "complex_4627v1.03.bin"]).ok_or(need)?;
    let hdd = home.join("xbox_hdd.qcow2");
    if !hdd.is_file() {
        let zip = home.join("xbox_hdd.qcow2.zip");
        net::download(http, XEMU_HDD_URL, None, &zip, progress, 0, 0).await
            .map_err(|e| format!("Couldn't get the blank Xbox hard disk: {e}"))?;
        let (z, out) = (zip.clone(), hdd.clone());
        tokio::task::spawn_blocking(move || -> Result<(), String> {
            let mut a = zip::ZipArchive::new(std::fs::File::open(&z).map_err(|e| e.to_string())?).map_err(|e| e.to_string())?;
            let mut f = a.by_name("xbox_hdd.qcow2").map_err(|e| e.to_string())?;
            let tmp = out.with_extension("qcow2.part");
            let mut w = std::fs::File::create(&tmp).map_err(|e| e.to_string())?;
            std::io::copy(&mut f, &mut w).map_err(|e| e.to_string())?;
            drop(w);
            std::fs::rename(&tmp, &out).map_err(|e| e.to_string())
        }).await.map_err(|e| e.to_string())??;
        let _ = std::fs::remove_file(&zip);
    }
    let conf = home.join("xemu.toml");
    // (single quotes: TOML literal strings, so Windows backslashes stay as they are)
    let q = |p: &Path| format!("'{}'", p.display());
    let files = format!(
        "[sys.files]\nbootrom_path = {}\nflashrom_path = {}\neeprom_path = {}\nhdd_path = {}\n",
        q(&mcpx), q(&flash), q(&home.join("eeprom.bin")), q(&hdd));
    match std::fs::read_to_string(&conf) {
        Ok(old) => {
            // keep the player's settings, but the console's files are always where the app put them
            let mut out = String::new();
            let mut skip = false;
            for line in old.lines() {
                let t = line.trim();
                if t.starts_with('[') {
                    skip = t == "[sys.files]";
                }
                if !skip {
                    out.push_str(line);
                    out.push('\n');
                }
            }
            // (one empty line before the app's section, not one more each start)
            let mut out = out.trim_end().to_string();
            out.push_str("\n\n");
            out.push_str(&files);
            if out != old {
                std::fs::write(&conf, out).map_err(|e| e.to_string())?;
            }
        }
        Err(_) => {
            std::fs::write(&conf, format!("{XEMU_SETTINGS}\n{files}")).map_err(|e| e.to_string())?;
        }
    }
    Ok(conf)
}

/// How long an Xbox's boot animation can be skipped after xemu starts (it takes about 8 s,
/// with xemu's own start before it).
const BOOT_ANIM_SECS: u64 = 15;
static BOOT_ANIM_UNTIL: Mutex<Option<Instant>> = Mutex::new(None);
static BOOT_SKIP: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);

/// A controller press while the game runs in an emulator program: true if it skipped the
/// console's boot animation (the press goes nowhere else then).
pub fn skip_boot_anim() -> bool {
    let mut until = BOOT_ANIM_UNTIL.lock().unwrap();
    if until.is_some_and(|u| Instant::now() < u) {
        *until = None;
        BOOT_SKIP.store(true, std::sync::atomic::Ordering::SeqCst);
        return true;
    }
    false
}

/// xemu without its welcome window or update check, straight into the game.
const XEMU_SETTINGS: &str = "[general]\nshow_welcome = false\nskip_boot_anim = true\n\n[general.updates]\ncheck = false\n";

const CEMU_SETTINGS: &str = r#"<?xml version="1.0" encoding="UTF-8"?>
<content>
    <check_update>false</check_update>
    <gp_download>false</gp_download>
    <vk_warning>false</vk_warning>
    <use_discord_presence>false</use_discord_presence>
    <fullscreen_menubar>false</fullscreen_menubar>
    <Graphic>
        <api>1</api>
    </Graphic>
</content>
"#;

/// Sound for the app's Cemu: without this section Cemu falls back to DirectSound (Windows
/// only) and no output device, so a Linux PC had no sound at all. Cubeb (3) on both.
const CEMU_AUDIO: &str = "    <Audio>\n        <api>3</api>\n        <delay>2</delay>\n        <TVChannels>1</TVChannels>\n        <TVVolume>50</TVVolume>\n        <TVDevice>default</TVDevice>\n    </Audio>\n";

fn fuse2_present() -> bool {
    ["/usr/lib/libfuse.so.2", "/usr/lib64/libfuse.so.2", "/usr/lib/x86_64-linux-gnu/libfuse.so.2", "/lib/x86_64-linux-gnu/libfuse.so.2"]
        .iter()
        .any(|p| Path::new(p).exists())
}

/// Play time to the server; `playing` also says whether the game still runs (the player list's
/// "Playing ..."): false only for the last one, when the emulator has closed.
async fn playtime(http: &reqwest::Client, url: &str, token: &str, seconds: i64, launch: bool, playing: bool) -> Result<(), reqwest::Error> {
    http.post(url)
        .bearer_auth(token)
        .json(&serde_json::json!({ "seconds": seconds, "launch": launch, "playing": playing }))
        .send()
        .await?
        .error_for_status()
        .map(|_| ())
}

fn utf8_percent(s: &str) -> String {
    percent_encoding::utf8_percent_encode(s, percent_encoding::NON_ALPHANUMERIC).to_string()
}

/// A random id for this PC, so the save history can say which device saved.
fn device_id() -> String {
    let p = data_dir().join("device-id");
    if let Ok(s) = std::fs::read_to_string(&p) {
        if !s.trim().is_empty() {
            return s.trim().to_string();
        }
    }
    let id = format!("desktop-{}", sha1_smol::Sha1::from(format!("{:?}{}", SystemTime::now(), std::process::id())).digest());
    let _ = std::fs::create_dir_all(data_dir());
    let _ = std::fs::write(&p, &id);
    id[..id.len().min(48)].to_string()
}

fn device_name() -> String {
    let host = std::env::var("HOSTNAME")
        .or_else(|_| std::env::var("COMPUTERNAME"))
        .ok()
        .or_else(|| std::fs::read_to_string("/etc/hostname").ok().map(|s| s.trim().to_string()))
        .unwrap_or_default();
    let os = if cfg!(windows) { "Windows" } else { "Linux" };
    if host.is_empty() { format!("Desktop app ({os})") } else { format!("Desktop app on {host}") }
}

/// Keep the game cache under its size limit: the least recently played go first.
fn trim_cache(cfg: &Config) {
    let limit = cfg.cache_gb.saturating_mul(1 << 30);
    let root = cfg.games_dir();
    let mut games: Vec<(u64, u64, PathBuf)> = vec![];
    for server in std::fs::read_dir(&root).into_iter().flatten().flatten() {
        for g in std::fs::read_dir(server.path()).into_iter().flatten().flatten() {
            let p = g.path();
            let when = std::fs::read_to_string(p.join(".last-played")).ok().and_then(|s| s.trim().parse().ok()).unwrap_or(0);
            games.push((when, dir_size(&p), p));
        }
    }
    let mut total: u64 = games.iter().map(|g| g.1).sum();
    games.sort();
    // the game just played (or about to be) always stays, even one bigger than the
    // whole cache: otherwise a 20 GB Wii U game would download again every time
    games.pop();
    for (_, size, p) in games {
        if total <= limit {
            break;
        }
        if std::fs::remove_dir_all(&p).is_ok() {
            total = total.saturating_sub(size);
        }
    }
}

fn dir_size(p: &Path) -> u64 {
    std::fs::read_dir(p)
        .into_iter()
        .flatten()
        .flatten()
        .map(|e| match e.metadata() {
            Ok(m) if m.is_dir() => dir_size(&e.path()),
            Ok(m) => m.len(),
            _ => 0,
        })
        .sum()
}

// ------------------------------------------------------------------ the built-in engine

/// What the built-in engine needs to run a game, fetched from the server
/// (game files kept in the cache, the admin's BIOS) plus the native core.
pub struct Prepared {
    pub core: PathBuf,
    pub rom: PathBuf,
    pub system_dir: PathBuf,
    pub save_dir: PathBuf,
    pub system: String,
}

/// The answer when the app's sign-in was refused (bridge.js gets a new one and tries again).
pub const SIGN_IN_AGAIN: &str = "SIGN_IN_AGAIN";

/// Fetch a game for the built-in engine; `sh` shows the progress.
pub async fn prepare_engine(cfg: &Config, server: &str, game_id: u64, sh: &Shared) -> Result<Prepared, String> {
    prepare_engine_for(cfg, server, game_id, sh, false).await
}

/// The core LAN Play runs for a system, where it isn't the system's own: Nintendo DS local
/// wireless needs melonDS DS (its netpacket interface, netpacket.rs); DeSmuME has none.
pub fn lan_core(system: &str) -> Option<&'static str> {
    (system == "nds").then_some("melondsds")
}

/// `lan`: for LAN Play (lan_core).
pub async fn prepare_engine_for(cfg: &Config, server: &str, game_id: u64, sh: &Shared, lan: bool) -> Result<Prepared, String> {
    let server = server.trim_end_matches('/').to_string();
    let token = cfg
        .token_for(&server)
        .map(|t| t.token.clone())
        .ok_or("This app isn't signed in to that server yet.")?;
    let http = net::client();
    let base = net::fast_origin(&server, &token).await;
    let api = |path: &str| format!("{base}{path}");
    let resp = http
        .get(api(&format!("/api/games/{game_id}/play")))
        .bearer_auth(&token)
        .send()
        .await
        .map_err(|e| format!("Couldn't reach the server: {e}"))?;
    // a sign-in the server no longer takes (signed out, another account): the page asks for a new one
    if resp.status() == reqwest::StatusCode::UNAUTHORIZED {
        return Err(SIGN_IN_AGAIN.into());
    }
    let info: PlayInfo = resp
        .error_for_status()
        .map_err(|e| format!("The server refused: {e}"))?
        .json()
        .await
        .map_err(|e| format!("Unexpected answer from the server: {e}"))?;
    sh.status.lock().unwrap().title = info.game.title.clone();

    let mut core_name = if info.core.is_empty() { info.engine_core.clone() } else { info.core.clone() };
    if lan {
        let base = info.system.variant_of.clone().filter(|v| !v.is_empty()).unwrap_or_else(|| info.system.id.clone());
        if let Some(c) = lan_core(&base) {
            core_name = c.to_string();
        }
    }
    crate::config::log(&format!("engine: {} ({}), core {core_name}: getting the core", info.game.title, info.system.id));
    let core = match engine_core(cfg, &server, &core_name, sh).await {
        Err(e) if e == "NO_CORE" => return Err(format!("{} games don't play in the app's engine yet.", info.system.name)),
        r => r?,
    };

    // the game's files
    let slug = server_slug(&server);
    let gdir = cfg.games_dir().join(&slug).join(info.game.id.to_string());
    let mut files: Vec<(String, PathBuf)> = vec![(info.rom_url.clone(), gdir.join(safe_name(&info.rom_name)))];
    for (dest, url) in &info.external_files {
        files.push((url.clone(), gdir.join(safe_rel(dest))));
    }
    crate::config::log(&format!("engine: core {}; sizing {} file(s)", core.display(), files.len()));
    let mut sizes = vec![];
    for (url, path) in &files {
        match net::remote_size_checked(&http, &api(url), Some(&token)).await {
            Ok(n) => sizes.push(n),
            // (a copy already here still plays when the server can't be asked)
            Err(_) if local_complete(path) > 0 => sizes.push(local_complete(path)),
            Err(e) => {
                crate::config::log(&format!("engine: no size for {url}: {e}"));
                return Err(format!(
                    "The server isn't sending {}'s files right now ({e}). It may be busy or its game storage may be offline: try again in a minute, and if it keeps happening, tell the server's admin.",
                    info.game.title
                ));
            }
        }
    }
    // Disc images not here yet play while they download (engine/stream.rs), as in the
    // browser; everything else (and every arcade set) downloads first.
    let streams: Vec<bool> = files
        .iter()
        .zip(&sizes)
        .map(|((_, path), size)| {
            info.core != "fbneo"
                && engine::stream::streamable(&path.to_string_lossy(), *size)
                && !engine::stream::complete(path, *size)
        })
        .collect();
    let total: u64 = sizes.iter().zip(&streams).filter(|(_, st)| !**st).map(|(s, _)| *s).sum();
    let mut base = 0u64;
    sh.set("game", format!("Downloading {}", info.game.title));
    for (((url, path), size), stream) in files.iter().zip(&sizes).zip(&streams) {
        if *stream {
            engine::stream::open(path, api(url), token.clone(), *size)?;
            continue;
        }
        let have = std::fs::metadata(path).map(|m| m.len()).unwrap_or(u64::MAX);
        if have != *size || *size == 0 {
            net::download(&http, &api(url), Some(&token), path, &sh.progress, base, total).await?;
        }
        base += size;
    }
    if streams.iter().any(|s| *s) {
        engine::stream::start_background();
    }
    let _ = std::fs::write(gdir.join(".last-played"), now_secs().to_string());

    // BIOS (the admin's own dumps)
    let system_dir = data_dir().join("bios").join(&slug).join(&info.system.id);
    if let Some(u) = &info.bios_url {
        sh.set("bios", "Getting the BIOS");
        let zip = system_dir.join("bios.zip");
        net::download(&http, &api(u), Some(&token), &zip, &sh.progress, 0, 0).await
            .map_err(|e| format!("Couldn't get the BIOS ({}): {e}", zip.display()))?;
        let (z, d) = (zip.clone(), system_dir.clone());
        tokio::task::spawn_blocking(move || net::extract(&z, &d)).await.map_err(|e| e.to_string())?
            .map_err(|e| format!("{e} ({})", zip.display()))?;
        let _ = std::fs::remove_file(&zip);
        // a core that looks for its BIOS in a folder of its own (PCSX2: pcsx2/bios)
        if let Some(sub) = bios_subdir(&core_name) {
            let dest = system_dir.join(sub);
            std::fs::create_dir_all(&dest).map_err(|e| e.to_string())?;
            for e in std::fs::read_dir(&system_dir).map_err(|e| e.to_string())?.flatten() {
                if e.path().is_file() && !e.file_name().to_string_lossy().starts_with('.') {
                    std::fs::copy(e.path(), dest.join(e.file_name())).map_err(|e| e.to_string())?;
                }
            }
        }
    }
    core_assets(cfg, &server, &core_name, &system_dir, sh).await.map_err(|e| format!("Couldn't set up the emulator's files: {e}"))?;
    let save_dir = data_dir().join("engine-saves").join(&slug).join(info.game.id.to_string());
    // An archive is unpacked, as the browser's player does for every system but arcade (whose
    // cores read the zip set itself); the engine picks the file in it (engine::pick_game).
    let mut rom = files[0].1.clone();
    let lower = rom.file_name().and_then(|n| n.to_str()).unwrap_or("").to_ascii_lowercase();
    if info.core != "fbneo" && (lower.ends_with(".zip") || lower.ends_with(".7z")) {
        let dir = gdir.join("unpacked");
        let done = dir.join(".rcade-unpacked");
        let fresh = std::fs::metadata(&done).and_then(|d| d.modified()).ok()
            >= std::fs::metadata(&rom).and_then(|r| r.modified()).ok();
        if !done.is_file() || !fresh {
            sh.set("game", "Unpacking the game");
            let _ = std::fs::remove_dir_all(&dir);
            let (z, d) = (rom.clone(), dir.clone());
            tokio::task::spawn_blocking(move || net::extract(&z, &d)).await.map_err(|e| e.to_string())??;
            std::fs::write(&done, b"").map_err(|e| e.to_string())?;
        }
        rom = dir;
    }
    trim_cache(cfg);
    Ok(Prepared { core, rom, system_dir, save_dir, system: info.system.id.clone() })
}

/// Our own native build of a system's core, if this PC has it.
/// Which platform's cores the server hands this app.
pub const CORE_PLATFORM: &str = if cfg!(windows) { "windows" } else { "linux" };
const CORE_EXT: &str = if cfg!(windows) { "dll" } else { "so" };

/// A core in a folder given in RCADE_CORES_DIR (development and tests), which wins over the
/// server's: `<core>_libretro.so` / `.dll`, named as the server names its cores.
pub fn local_core(server_core: &str) -> Option<PathBuf> {
    if !valid_core(server_core) {
        return None;
    }
    let dir = std::env::var_os("RCADE_CORES_DIR").map(PathBuf::from)?;
    Some(dir.join(format!("{server_core}_libretro.{CORE_EXT}"))).filter(|p| p.is_file())
}

fn valid_core(c: &str) -> bool {
    !c.is_empty() && c != "dosbox_pure" && c.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'_')
}

#[derive(Deserialize, Clone)]
pub struct CoreInfo {
    pub sha256: String,
    pub size: u64,
    /// data files the core reads from the system folder (Dolphin's Sys): a zip
    #[serde(default)]
    pub assets: Option<CoreAssets>,
}

#[derive(Deserialize, Clone)]
pub struct CoreAssets {
    pub sha256: String,
    pub size: u64,
}

#[derive(Deserialize)]
struct CoreList {
    cores: HashMap<String, CoreInfo>,
}

/// The server's native cores for this platform (asked again after five minutes).
pub async fn server_cores(cfg: &Config, server: &str) -> Result<HashMap<String, CoreInfo>, String> {
    static CACHE: std::sync::Mutex<Option<HashMap<String, (std::time::Instant, HashMap<String, CoreInfo>)>>> =
        std::sync::Mutex::new(None);
    let server = server.trim_end_matches('/').to_string();
    if let Some((at, list)) = CACHE.lock().unwrap().as_ref().and_then(|c| c.get(&server)) {
        if at.elapsed().as_secs() < 300 {
            return Ok(list.clone());
        }
    }
    let token = cfg.token_for(&server).map(|t| t.token.clone()).ok_or("This app isn't signed in to that server yet.")?;
    let resp = net::client()
        .get(format!("{server}/api/desktop/cores/{CORE_PLATFORM}"))
        .bearer_auth(&token)
        .send()
        .await
        .map_err(|e| format!("Couldn't reach the server: {e}"))?;
    if resp.status() == reqwest::StatusCode::UNAUTHORIZED {
        return Err(SIGN_IN_AGAIN.into());
    }
    // a server from before the app's engine: no native cores there
    if resp.status() == reqwest::StatusCode::NOT_FOUND {
        return Ok(HashMap::new());
    }
    let list: CoreList = resp
        .error_for_status()
        .map_err(|e| format!("The server refused: {e}"))?
        .json()
        .await
        .map_err(|e| format!("Unexpected answer from the server: {e}"))?;
    CACHE.lock().unwrap().get_or_insert_with(HashMap::new).insert(server, (std::time::Instant::now(), list.cores.clone()));
    Ok(list.cores)
}

/// Whether a game on `system` (played with the server's `core`) runs in the app's engine.
/// Err(SIGN_IN_AGAIN) when the server refused the app's sign-in (the page gets a new one).
pub async fn engine_can(cfg: &Config, server: &str, server_core: &str) -> Result<bool, String> {
    if !valid_core(server_core) {
        return Ok(false);
    }
    if local_core(server_core).is_some() {
        return Ok(true);
    }
    match server_cores(cfg, server).await {
        Ok(l) => Ok(l.contains_key(server_core)),
        Err(e) if e == SIGN_IN_AGAIN => Err(e),
        Err(_) => Ok(false),
    }
}

fn sha256_file(p: &Path) -> Option<String> {
    use sha2::{Digest, Sha256};
    let mut f = std::fs::File::open(p).ok()?;
    let mut h = Sha256::new();
    std::io::copy(&mut f, &mut h).ok()?;
    Some(h.finalize().iter().map(|b| format!("{b:02x}")).collect())
}

/// Where in the system folder a core looks for its BIOS, if not the folder itself.
fn bios_subdir(core: &str) -> Option<&'static str> {
    match core {
        "pcsx2" => Some("pcsx2/bios"),
        _ => None,
    }
}

/// A core's data files (the server's `<core>_libretro.assets.zip`), unpacked into the system
/// folder where the core looks for them; again whenever the server's zip changes. A local
/// core (RCADE_CORES_DIR) takes a zip beside it of the same name, if there is one.
async fn core_assets(cfg: &Config, server: &str, server_core: &str, system_dir: &Path, sh: &Shared) -> Result<(), String> {
    let mark = system_dir.join(format!(".{server_core}-assets"));
    let have = std::fs::read_to_string(&mark).unwrap_or_default();
    let zip = system_dir.join(format!("{server_core}.assets.zip"));
    let want = if let Some(p) = local_core(server_core) {
        let local = p.with_file_name(format!("{server_core}_libretro.assets.zip"));
        if !local.is_file() {
            return Ok(());
        }
        let sha = sha256_file(&local).unwrap_or_default();
        if sha == have.trim() {
            return Ok(());
        }
        std::fs::create_dir_all(system_dir).map_err(|e| e.to_string())?;
        std::fs::copy(&local, &zip).map_err(|e| e.to_string())?;
        sha
    } else {
        let list = server_cores(cfg, server).await?;
        let Some(a) = list.get(server_core).and_then(|i| i.assets.clone()) else { return Ok(()) };
        if a.sha256 == have.trim() {
            return Ok(());
        }
        let token = cfg.token_for(server).map(|t| t.token.clone()).ok_or("This app isn't signed in to that server yet.")?;
        sh.set("emulator", "Getting the emulator's data files");
        let url = format!("{}/api/desktop/cores/{CORE_PLATFORM}/{server_core}/assets", server.trim_end_matches('/'));
        net::download(&net::client(), &url, Some(&token), &zip, &sh.progress, 0, a.size).await?;
        if sha256_file(&zip).as_deref() != Some(a.sha256.as_str()) {
            let _ = std::fs::remove_file(&zip);
            return Err("The emulator's data files didn't download correctly. Try again.".into());
        }
        a.sha256
    };
    let (z, d) = (zip.clone(), system_dir.to_path_buf());
    tokio::task::spawn_blocking(move || net::extract(&z, &d)).await.map_err(|e| e.to_string())??;
    let _ = std::fs::remove_file(&zip);
    std::fs::write(&mark, want).map_err(|e| e.to_string())
}

/// The engine's core for a game: from RCADE_CORES_DIR, else the server's build, downloaded
/// once and kept by its hash (`<core>-<hash>.so`), so a newer build never has to overwrite
/// one that is loaded. Checked against the server's hash before every load.
pub async fn engine_core(cfg: &Config, server: &str, server_core: &str, sh: &Shared) -> Result<PathBuf, String> {
    if let Some(p) = local_core(server_core) {
        return Ok(p);
    }
    let list = server_cores(cfg, server).await?;
    let info = list.get(server_core).ok_or("NO_CORE")?;
    let dir = data_dir().join("cores").join(server_slug(server));
    let short = &info.sha256[..info.sha256.len().min(16)];
    let path = dir.join(format!("{server_core}-{short}.{CORE_EXT}"));
    if path.is_file() && sha256_file(&path).as_deref() == Some(info.sha256.as_str()) {
        return Ok(path);
    }
    let token = cfg.token_for(server).map(|t| t.token.clone()).ok_or("This app isn't signed in to that server yet.")?;
    let tmp = dir.join(format!("{server_core}-{short}.download"));
    sh.set("emulator", "Getting the emulator");
    let url = format!("{}/api/desktop/cores/{CORE_PLATFORM}/{server_core}", server.trim_end_matches('/'));
    net::download(&net::client(), &url, Some(&token), &tmp, &sh.progress, 0, info.size).await?;
    if sha256_file(&tmp).as_deref() != Some(info.sha256.as_str()) {
        let _ = std::fs::remove_file(&tmp);
        return Err("The emulator didn't download correctly. Try again.".into());
    }
    std::fs::rename(&tmp, &path).map_err(|e| e.to_string())?;
    // older builds of this core (one still loaded stays until the next time)
    if let Ok(rd) = std::fs::read_dir(&dir) {
        let prefix = format!("{server_core}-");
        for e in rd.flatten() {
            let n = e.file_name().to_string_lossy().to_string();
            if n.starts_with(&prefix) && e.path() != path && n[prefix.len()..].bytes().all(|b| b != b'_') {
                let _ = std::fs::remove_file(e.path());
            }
        }
    }
    Ok(path)
}

#[cfg(test)]
mod cemu_profile_tests {
    /// The GamePad profile is the one the earlier code wrote (and Cemu was tested with).
    #[test]
    fn gamepad_profile_unchanged() {
        let p = std::path::Path::new(env!("HOME")).join(".cache/rcade-test-homes/ps3app/data/emu-home/cemu/config/Cemu/controllerProfiles/controller0.xml");
        let Ok(old) = std::fs::read_to_string(&p) else { return };
        assert_eq!(super::cemu_profile(true, "SDLController", "0_0300e8fb5e040000ea02000001030000", "Xbox One S Controller", None), old);
    }
}

#[cfg(test)]
mod cemu_pads_live {
    /// Needs pads plugged in: writes the profiles to a temp folder and prints them.
    #[test]
    #[ignore]
    fn writes_players() {
        let d = std::env::temp_dir().join("rcade-cemu-pads");
        let _ = std::fs::remove_dir_all(&d);
        super::cemu_pads(&d, &[]);
        for i in 0..4 {
            let p = d.join(format!("controllerProfiles/controller{i}.xml"));
            match std::fs::read_to_string(&p) {
                Ok(x) => println!("P{}: {} | {}", i + 1, x.lines().nth(2).unwrap_or("").trim(), x.lines().nth(5).unwrap_or("").trim()),
                Err(_) => println!("P{}: none", i + 1),
            }
        }
    }
}

#[cfg(test)]
mod rpcs3_remap_live {
    /// Needs a pad plugged in: RPCS3's buttons from the test profile's saved PS3 remap.
    #[test]
    #[ignore]
    fn writes_the_remap() {
        let cfg: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(std::env::var("CFG").unwrap()).unwrap()).unwrap();
        let remaps: Vec<crate::remap::Remap> = serde_json::from_value(cfg["emu_pads"]["ps3"].clone()).unwrap_or_default();
        let dir = std::env::temp_dir().join("rcade-rpcs3-remap");
        let _ = std::fs::remove_dir_all(&dir);
        super::rpcs3_pads(&dir, &remaps);
        let t = std::fs::read_to_string(dir.join("input_configs/global/Default.yml")).unwrap_or_default();
        for l in t.lines().filter(|l| l.contains("Cross:") || l.contains("Circle:") || l.contains("Handler:")).take(3) {
            println!("{l}");
        }
    }
}

/// The size of a whole copy of a game file already here (0: none, or only pieces of it).
fn local_complete(path: &Path) -> u64 {
    let n = std::fs::metadata(path).map(|m| m.len()).unwrap_or(0);
    if n > 0 && engine::stream::complete(path, n) { n } else { 0 }
}

#[cfg(test)]
mod online_tests {
    use super::*;
    #[test]
    fn rpcn_account_needs_a_password() {
        let d = std::env::temp_dir().join("rcade-rpcn-test");
        let _ = std::fs::remove_dir_all(&d);
        let f = if cfg!(windows) { d.join("config") } else { d.clone() };
        std::fs::create_dir_all(&f).unwrap();
        std::fs::write(f.join("rpcn.yml"), "Version: 2\nHost: np.rpcs3.net\nNPID: RPCS3_ABC\nPassword: \"\"\nToken: \"\"\n").unwrap();
        assert_eq!(rpcn_account(&d), None);
        std::fs::write(f.join("rpcn.yml"), "Version: 2\nHost: np.rpcs3.net\nNPID: hydro\nPassword: 0A1B2C\nToken: XYZ\n").unwrap();
        assert_eq!(rpcn_account(&d).as_deref(), Some("hydro"));
        crate::emuopts::rpcs3_online(&d);
        let c = std::fs::read_to_string(f.join("config.yml")).unwrap();
        assert!(c.contains("Internet enabled: Connected") && c.contains("PSN status: RPCN"), "{c}");
    }
    #[test]
    fn cemu_online_settings() {
        let d = std::env::temp_dir().join("rcade-cemu-online");
        let _ = std::fs::remove_dir_all(&d);
        std::fs::create_dir_all(&d).unwrap();
        std::fs::write(d.join("settings.xml"), CEMU_SETTINGS).unwrap();
        crate::emuopts::cemu_online(&d, 0x8000_0001);
        let t = std::fs::read_to_string(d.join("settings.xml")).unwrap();
        assert!(t.contains("<PersistentId>2147483649</PersistentId>") && t.contains("<OnlineEnabled>true</OnlineEnabled>") && t.contains("<ActiveService>1</ActiveService>"), "{t}");
        println!("{t}");
    }
}

#[cfg(test)]
mod eden_tests {
    #[test]
    fn ini_set_all_replaces_and_adds() {
        let t = "[UI]\nPaths\\gamedirs\\size=5\nPaths\\external_content_dirs\\size=0\n\n[Controls]\nplayer_0_type=0\n";
        let kv = vec![("Paths\\external_content_dirs\\size".to_string(), "1".to_string()), ("Paths\\external_content_dirs\\1\\path".to_string(), "/g".to_string())];
        let o = super::ini_set_all(t, "UI", &kv);
        assert_eq!(o, "[UI]\nPaths\\gamedirs\\size=5\nPaths\\external_content_dirs\\size=1\nPaths\\external_content_dirs\\1\\path=/g\n\n[Controls]\nplayer_0_type=0\n");
        let o2 = super::ini_set_all("", "Audio", &[("volume".into(), "0".into())]);
        assert_eq!(o2, "[Audio]\nvolume=0\n");
    }
}

/// Outside emulators whose own window is empty while they load: the app's loading curtain
/// covers it (watch_until_ready says when to lift it). Add others as they show up.
const CURTAIN_EMUS: [&str; 1] = ["eden"];

/// Lifts the loading curtain once the emulator has the game on screen: Eden logs "Booting game"
/// as its game window takes over (its log, newer than the start; a moment more for the first
/// frames). At the latest after 90 s, or when the emulator is gone (the play loop's end).
fn watch_until_ready(emu: &str, l: &Launcher, since: std::time::SystemTime, pid: u32) {
    let log = match emu {
        "eden" => eden_dirs(l).0.join("log").join("eden_log.txt"),
        _ => {
            crate::curtain_hide();
            return;
        }
    };
    std::thread::spawn(move || {
        let end = Instant::now() + Duration::from_secs(90);
        let mut n = 0u32;
        while Instant::now() < end {
            std::thread::sleep(Duration::from_millis(250));
            // (KDE: the emulator's full-screen window takes the front when it opens; the curtain
            // goes back in front of it while it loads)
            n += 1;
            if n % 4 == 0 {
                crate::kwin::bring_forward(crate::CURTAIN_TITLE, &[]);
            }
            let fresh = std::fs::metadata(&log).and_then(|m| m.modified()).is_ok_and(|t| t >= since);
            if fresh && std::fs::read(&log).is_ok_and(|b| b.windows(13).any(|w| w == b"Booting game:")) {
                std::thread::sleep(Duration::from_millis(1500));
                break;
            }
        }
        crate::curtain_hide();
        std::thread::sleep(Duration::from_millis(500));
        crate::kwin::give_back(&crate::kwin::group_pids(pid));
    });
}
