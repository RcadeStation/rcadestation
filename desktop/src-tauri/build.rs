fn main() {
    // WinFsp's DLL loaded only when the game folder uses it (vdisk.rs): the app also starts
    // on a PC without WinFsp (as the winfsp crate's own build helper does)
    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() == Ok("windows") && std::env::var("CARGO_CFG_TARGET_ENV").as_deref() == Ok("msvc") {
        println!("cargo:rustc-link-lib=dylib=delayimp");
        println!("cargo:rustc-link-arg=/DELAYLOAD:winfsp-x64.dll");
    }
    cc::Build::new().file("src/engine/corelog.c").compile("rcadecorelog");
    println!("cargo:rerun-if-changed=src/engine/corelog.c");
    // The app's own commands, as permissions ("allow-play", ...) that the
    // server's pages are granted at run time (see lib.rs, grant_server).
    tauri_build::try_build(tauri_build::Attributes::new().app_manifest(
        tauri_build::AppManifest::new().commands(&[
            "play", "play_status", "update_check", "update_install", "update_status", "toggle_fullscreen", "is_fullscreen", "quit_app", "has_token", "set_token", "open_settings", "app_info",
            "get_config", "set_server", "save_config", "emulator_list", "install_emulator", "forget_server", "open_server", "change_server", "overlay_info", "overlay_action", "overlay_set", "overlay_favorite", "overlay_controls", "overlay_game",
            "engine_can", "engine_start", "engine_stop", "engine_input", "page_note", "pad_feed", "engine_pads", "engine_key", "engine_layout", "engine_pause", "engine_status", "engine_call",
            "engine_load_state", "engine_option", "engine_shader", "engine_volume", "engine_speed", "engine_screenshot", "engine_rom_tail", "engine_step",
            // WebRTC data channels for the page (Linux: WebKitGTK has none; see src/rtc.rs)
            "rtc_new", "rtc_channel", "rtc_describe", "rtc_remote", "rtc_candidate", "rtc_send", "rtc_close_channel", "rtc_close", "rtc_rtt",
        ]),
    ))
    .expect("failed to run tauri-build");
}
