//! The Guide menu's Display and Emulator options for the standalone emulators (RPCS3, Cemu,
//! xemu): what each offers, kept in the app's settings, and written into the emulator's own
//! settings file when a game starts (they read it only then: a change applies on the next
//! start, which the menu offers right away). Only the app's own copies of the emulators are
//! changed; one the player installed and set up themselves keeps its settings.

use std::collections::BTreeMap;
use std::path::Path;

#[derive(serde::Serialize, Clone, Debug)]
pub struct Opt {
    pub key: &'static str,
    pub label: &'static str,
    /// "display" or "emulator"
    pub group: &'static str,
    /// (value, what the menu calls it)
    pub values: Vec<(&'static str, &'static str)>,
    pub default: &'static str,
}

fn opt(key: &'static str, label: &'static str, group: &'static str, default: &'static str, values: &[(&'static str, &'static str)]) -> Opt {
    Opt { key, label, group, values: values.to_vec(), default }
}

const ONOFF: &[(&str, &str)] = &[("false", "Off"), ("true", "On")];

/// The options an emulator's menu shows.
pub fn catalog(emu: &str) -> Vec<Opt> {
    match emu {
        "rpcs3" => vec![
            opt("res", "Resolution", "display", "100", &[("100", "720p (native)"), ("150", "1080p"), ("200", "1440p"), ("300", "4K")]),
            opt("aspect", "Aspect ratio", "display", "16:9", &[("16:9", "16:9"), ("4:3", "4:3")]),
            opt("stretch", "Stretch to the screen", "display", "false", ONOFF),
            opt("vsync", "VSync", "display", "Disabled", &[("Disabled", "Off"), ("Adaptive", "Adaptive"), ("Full", "On")]),
            opt("fps", "FPS counter", "display", "false", ONOFF),
            opt("aniso", "Texture filtering", "display", "0", &[("0", "As the game sets"), ("4", "4x anisotropic"), ("8", "8x anisotropic"), ("16", "16x anisotropic")]),
            opt("limit", "Frame limit", "emulator", "Auto", &[("Auto", "Auto"), ("30", "30"), ("60", "60"), ("Off", "Off")]),
            opt("shaders", "Shaders", "emulator", "Async Recompiler with Shader Interpreter", &[
                ("Async Recompiler with Shader Interpreter", "Interpreter while compiling (fewest stutters)"),
                ("Async Recompiler (multi-threaded)", "Compile in the background (may skip effects)"),
                ("Legacy Recompiler (single-threaded)", "Compile on the spot (stutters)"),
            ]),
        ],
        "cemu" => vec![
            opt("scaling", "Picture", "display", "0", &[("0", "Keep the aspect ratio"), ("1", "Stretch to the screen")]),
            opt("upscale", "Upscale filter", "display", "2", &[("2", "Bicubic Hermite"), ("1", "Bicubic"), ("0", "Bilinear"), ("3", "Nearest (sharp pixels)")]),
            opt("vsync", "VSync", "display", "0", &[("0", "Off"), ("1", "On")]),
            opt("fps", "FPS counter", "display", "false", ONOFF),
            opt("async", "Compile shaders in the background", "emulator", "true", &[("true", "On (fewer stutters)"), ("false", "Off")]),
        ],
        "xemu" => vec![
            opt("scale", "Resolution", "display", "1", &[("1", "480p (native)"), ("2", "960p"), ("3", "1440p"), ("4", "1920p")]),
            opt("fit", "Picture", "display", "scale", &[("scale", "Fit the screen"), ("stretch", "Stretch to the screen"), ("center", "Actual size")]),
            opt("aspect", "Aspect ratio", "display", "auto", &[("auto", "As the game sets"), ("4x3", "4:3"), ("16x9", "16:9"), ("native", "Native")]),
            opt("vsync", "VSync", "display", "true", ONOFF),
            opt("cache", "Keep compiled shaders", "emulator", "true", ONOFF),
        ],
        _ => vec![],
    }
}

/// The menu's value for every option (the player's, else the default).
pub fn values(emu: &str, set: Option<&BTreeMap<String, String>>) -> BTreeMap<String, String> {
    let mut out: BTreeMap<String, String> = catalog(emu).iter().map(|o| (o.key.to_string(), o.default.to_string())).collect();
    out.insert("volume".into(), "100".into());
    if let Some(s) = set {
        for (k, v) in s {
            if out.contains_key(k) {
                out.insert(k.clone(), v.clone());
            }
        }
    }
    out
}

/// Is `value` one this option takes? (The page's choice is checked before it's kept.)
pub fn valid(emu: &str, key: &str, value: &str) -> bool {
    if key == "volume" {
        return value.parse::<u32>().map(|v| v <= 100).unwrap_or(false);
    }
    catalog(emu).iter().any(|o| o.key == key && o.values.iter().any(|(v, _)| *v == value))
}

// ---- writing them where the emulator reads them

/// RPCS3's config.yml (Linux: in its folder; Windows: config/ beside the program).
pub fn apply_rpcs3(home: &Path, set: Option<&BTreeMap<String, String>>) {
    let path = if cfg!(windows) { home.join("config").join("config.yml") } else { home.join("config.yml") };
    let v = values("rpcs3", set);
    let mut text = std::fs::read_to_string(&path).unwrap_or_default();
    for (key, at) in [
        ("res", &["Video", "Resolution Scale"][..]),
        ("aspect", &["Video", "Aspect ratio"]),
        ("stretch", &["Video", "Stretch To Display Area"]),
        ("vsync", &["Video", "VSync Mode"]),
        ("fps", &["Video", "Performance Overlay", "Enabled"]),
        ("aniso", &["Video", "Anisotropic Filter Override"]),
        ("limit", &["Video", "Frame limit"]),
        ("shaders", &["Video", "Shader Mode"]),
        ("volume", &["Audio", "Master Volume"]),
    ] {
        text = yaml_set(&text, at, &v[key]);
    }
    if let Some(d) = path.parent() {
        let _ = std::fs::create_dir_all(d);
    }
    let _ = std::fs::write(&path, text);
}

/// PS3 online through RPCN: RPCS3's network on, its PSN being RPCN.
pub fn rpcs3_online(home: &Path) {
    let path = if cfg!(windows) { home.join("config").join("config.yml") } else { home.join("config.yml") };
    let mut text = std::fs::read_to_string(&path).unwrap_or_default();
    text = yaml_set(&text, &["Net", "Internet enabled"], "Connected");
    text = yaml_set(&text, &["Net", "PSN status"], "RPCN");
    let _ = std::fs::write(&path, text);
}

/// Wii U online: Cemu's account (by its persistent id), online on, its service Pretendo (1).
pub fn cemu_online(home: &Path, persistent_id: u32) {
    let path = home.join("settings.xml");
    let Ok(mut text) = std::fs::read_to_string(&path) else { return };
    text = xml_set(&text, &["Account", "PersistentId"], &persistent_id.to_string());
    text = xml_set(&text, &["Account", "OnlineEnabled"], "true");
    text = xml_set(&text, &["Account", "ActiveService"], "1");
    let _ = std::fs::write(&path, text);
}

/// Cemu's settings.xml.
pub fn apply_cemu(home: &Path, set: Option<&BTreeMap<String, String>>) {
    let path = home.join("settings.xml");
    let Ok(mut text) = std::fs::read_to_string(&path) else { return };
    let v = values("cemu", set);
    for (key, at) in [
        ("scaling", &["Graphic", "FullscreenScaling"][..]),
        ("upscale", &["Graphic", "UpscaleFilter"]),
        ("vsync", &["Graphic", "VSync"]),
        ("async", &["Graphic", "AsyncCompile"]),
    ] {
        text = xml_set(&text, at, &v[key]);
    }
    // (100% is Cemu's own normal level, 50 of its 100)
    let vol = v["volume"].parse::<u32>().unwrap_or(100) / 2;
    text = xml_set(&text, &["Audio", "TVVolume"], &vol.to_string());
    // (the FPS counter is the overlay's place on the screen: 0 = none, 1 = top left)
    text = xml_set(&text, &["Graphic", "Overlay", "Position"], if v["fps"] == "true" { "1" } else { "0" });
    let _ = std::fs::write(&path, text);
}

/// xemu's xemu.toml.
pub fn apply_xemu(conf: &Path, set: Option<&BTreeMap<String, String>>, remap: Option<&crate::remap::Remap>) {
    let Ok(mut text) = std::fs::read_to_string(conf) else { return };
    let v = values("xemu", set);
    let q = |s: &str| format!("'{s}'");
    text = toml_set(&text, "display.quality", "surface_scale", &v["scale"]);
    text = toml_set(&text, "display.ui", "fit", &q(&v["fit"]));
    text = toml_set(&text, "display.ui", "aspect_ratio", &q(&v["aspect"]));
    text = toml_set(&text, "display.window", "vsync", &v["vsync"]);
    // (its menu bar over the game: the app's Guide menu does that job)
    text = toml_set(&text, "display.ui", "show_menubar", "false");
    text = toml_set(&text, "perf", "cache_shaders", &v["cache"]);
    let vol = v["volume"].parse::<f32>().unwrap_or(100.0) / 100.0;
    text = toml_set(&text, "audio", "volume_limit", &format!("{vol:.2}"));
    let guids: Vec<String> = crate::sdlpads::list().into_iter().map(|p| p.guid).collect();
    text = xemu_guide_off(&text, &guids);
    // player 1's remap on every pad xemu knows (its buttons; triggers and sticks stay)
    text = xemu_buttons(&text, &crate::remap::xemu_mapping(remap));
    let _ = std::fs::write(conf, text);
}

/// xemu opens its own menu on a controller's Guide button, over the app's Guide menu: each
/// pad's Guide is mapped to no button (SDL's -1) in its `input.gamepad_mappings` entry, the
/// pads xemu already knows and the ones connected now (`guids`, SDL's GUID strings).
pub fn xemu_guide_off(text: &str, guids: &[String]) -> String {
    let mut text = text.to_string();
    // (the known pads' entries, as xemu writes them: inline tables in the array)
    let Some(start) = text.find("gamepad_mappings = [") else {
        if guids.is_empty() {
            return text;
        }
        let entries: Vec<String> = guids.iter().map(|g| format!("    {{ gamepad_id = '{g}', controller_mapping = {{ guide = -1 }} }}")).collect();
        return toml_set(&text, "input", "gamepad_mappings", &format!("[\n{}\n    ]", entries.join(",\n")));
    };
    let open = start + "gamepad_mappings = ".len();
    let close = match_bracket(&text, open, b'[', b']').unwrap_or(text.len());
    let mut body = text[open + 1..close].to_string();
    // each entry: { ... } at depth 0 of the array
    let mut out = String::new();
    let mut i = 0;
    let bytes = body.clone().into_bytes();
    let mut seen = vec![];
    while i < bytes.len() {
        if bytes[i] == b'{' {
            let end = match_bracket(&body, i, b'{', b'}').unwrap_or(bytes.len() - 1);
            let entry = &body[i..=end];
            if let Some(g) = entry.split("gamepad_id = '").nth(1).and_then(|r| r.split('\'').next()) {
                seen.push(g.to_string());
            }
            out.push_str(&guide_entry(entry));
            i = end + 1;
        } else {
            out.push(bytes[i] as char);
            i += 1;
        }
    }
    for g in guids.iter().filter(|g| !seen.contains(g)) {
        let t = out.trim_end().trim_end_matches(',').to_string();
        out = format!("{}{}\n    {{ gamepad_id = '{g}', controller_mapping = {{ guide = -1 }} }}\n    ", t, if t.trim().is_empty() { "" } else { "," });
    }
    body = out;
    text.replace_range(open + 1..close, &body);
    text
}

/// Every pad's controller_mapping given these buttons (the rest of each entry kept).
pub fn xemu_buttons(text: &str, buttons: &[(&str, i32)]) -> String {
    let mut text = text.to_string();
    for &(k, v) in buttons {
        text = map_entries(&text, k, v);
    }
    text
}

/// `key = value` in every gamepad_mappings entry's controller_mapping.
fn map_entries(text: &str, key: &str, value: i32) -> String {
    let Some(start) = text.find("gamepad_mappings = [") else { return text.to_string() };
    let open = start + "gamepad_mappings = ".len();
    let Some(close) = match_bracket(text, open, b'[', b']') else { return text.to_string() };
    let body = &text[open + 1..close];
    let (mut out, mut i) = (String::new(), 0);
    let b = body.as_bytes();
    while i < b.len() {
        if b[i] == b'{' {
            let end = match_bracket(body, i, b'{', b'}').unwrap_or(b.len() - 1);
            out.push_str(&set_in_entry(&body[i..=end], key, value));
            i = end + 1;
        } else {
            out.push(b[i] as char);
            i += 1;
        }
    }
    format!("{}{}{}", &text[..open + 1], out, &text[close..])
}

fn set_in_entry(entry: &str, key: &str, value: i32) -> String {
    let Some(cm) = entry.find("controller_mapping") else {
        let last = entry.rfind('}').unwrap_or(entry.len());
        return format!("{}, controller_mapping = {{ {key} = {value} }} }}{}", entry[..last].trim_end(), &entry[last + 1..]);
    };
    let Some(o) = entry[cm..].find('{').map(|x| cm + x) else { return entry.to_string() };
    let c = match_bracket(entry, o, b'{', b'}').unwrap_or(entry.len() - 1);
    let mut parts: Vec<String> = entry[o + 1..c].split(',').map(|x| x.trim().to_string())
        .filter(|x| !x.is_empty() && x.split('=').next().map(|k| k.trim() != key).unwrap_or(true)).collect();
    parts.push(format!("{key} = {value}"));
    format!("{}{{ {} }}{}", &entry[..o], parts.join(", "), &entry[c + 1..])
}

/// One `{ gamepad_id = ..., controller_mapping = { ... } }` entry with guide = -1.
fn guide_entry(entry: &str) -> String {
    if let Some(cm) = entry.find("controller_mapping") {
        let Some(o) = entry[cm..].find('{').map(|x| cm + x) else { return entry.to_string() };
        let c = match_bracket(entry, o, b'{', b'}').unwrap_or(entry.len() - 1);
        let inner = &entry[o + 1..c];
        let mut parts: Vec<String> = inner.split(',').map(|x| x.trim().to_string()).filter(|x| !x.is_empty() && !x.starts_with("guide")).collect();
        parts.push("guide = -1".into());
        return format!("{}{{ {} }}{}", &entry[..o], parts.join(", "), &entry[c + 1..]);
    }
    let last = entry.rfind('}').unwrap_or(entry.len());
    format!("{}, controller_mapping = {{ guide = -1 }} }}{}", entry[..last].trim_end(), &entry[last + 1..])
}

/// Where the bracket opened at `at` closes (strings in quotes skipped).
fn match_bracket(text: &str, at: usize, open: u8, close: u8) -> Option<usize> {
    let b = text.as_bytes();
    let (mut depth, mut quote) = (0i32, None::<u8>);
    for (i, &c) in b.iter().enumerate().skip(at) {
        if let Some(q) = quote {
            if c == q {
                quote = None;
            }
            continue;
        }
        match c {
            b'\'' | b'"' => quote = Some(c),
            _ if c == open => depth += 1,
            _ if c == close => {
                depth -= 1;
                if depth == 0 {
                    return Some(i);
                }
            }
            _ => {}
        }
    }
    None
}

/// `at` (sections, then the key) set to `value` in a YAML file of nested maps as RPCS3
/// writes them (two spaces a level). Missing sections and keys are added at their place.
pub fn yaml_set(text: &str, at: &[&str], value: &str) -> String {
    let mut lines: Vec<String> = text.lines().map(String::from).collect();
    let mut from = 0;
    let mut to = lines.len();
    for (depth, name) in at.iter().enumerate() {
        let ind = "  ".repeat(depth);
        let last = depth == at.len() - 1;
        let head = format!("{ind}{name}:");
        // the line of `name` at this depth, inside [from, to)
        let found = (from..to).find(|&i| {
            let l = &lines[i];
            l.starts_with(&head) && (l.len() == head.len() || l.as_bytes()[head.len()] == b' ')
        });
        match found {
            Some(i) if last => {
                lines[i] = format!("{head} {value}");
                return lines.join("\n") + "\n";
            }
            Some(i) => {
                // the section's lines: those below it indented deeper
                let mut end = i + 1;
                while end < to && (lines[end].starts_with(&format!("{ind}  ")) || lines[end].trim().is_empty()) {
                    end += 1;
                }
                from = i + 1;
                to = end;
            }
            None => {
                // the rest of the path, added at the end of the section
                let mut add = vec![];
                for (d, n) in at.iter().enumerate().skip(depth) {
                    let ind = "  ".repeat(d);
                    add.push(if d == at.len() - 1 { format!("{ind}{n}: {value}") } else { format!("{ind}{n}:") });
                }
                lines.splice(to..to, add);
                return lines.join("\n") + "\n";
            }
        }
    }
    lines.join("\n") + "\n"
}

/// `<a><b>value</b></a>` set in an XML settings file (Cemu's: one element a line). Missing
/// elements are added inside their parent, a missing top one before the root's end.
pub fn xml_set(text: &str, at: &[&str], value: &str) -> String {
    fn inner(text: &str, at: &[&str], value: &str, depth: usize) -> Option<String> {
        let name = at[0];
        let (open, close) = (format!("<{name}>"), format!("</{name}>"));
        let ind = "    ".repeat(depth + 1);
        if let (Some(a), Some(b)) = (text.find(&open), text.find(&close)) {
            if b < a {
                return None;
            }
            let body = &text[a + open.len()..b];
            let new_body = if at.len() == 1 {
                value.to_string()
            } else {
                match inner(body, &at[1..], value, depth + 1) {
                    Some(nb) => nb,
                    None => {
                        // the rest of the path, new, at the end of this element
                        let trimmed = body.trim_end_matches([' ', '\n']);
                        format!("{trimmed}\n{}\n{ind}", build(&at[1..], value, depth + 1))
                    }
                }
            };
            return Some(format!("{}{open}{new_body}{close}{}", &text[..a], &text[b + close.len()..]));
        }
        None
    }
    fn build(at: &[&str], value: &str, depth: usize) -> String {
        let ind = "    ".repeat(depth + 1);
        if at.len() == 1 {
            return format!("{ind}<{0}>{value}</{0}>", at[0]);
        }
        format!("{ind}<{0}>\n{1}\n{ind}</{0}>", at[0], build(&at[1..], value, depth + 1))
    }
    if let Some(t) = inner(text, at, value, 0) {
        return t;
    }
    match text.rfind("</content>") {
        Some(i) => format!("{}{}\n{}", &text[..i], build(at, value, 0), &text[i..]),
        None => text.to_string(),
    }
}

/// `key = value` set in `[section]` of a TOML file (added, section and all, if missing).
pub fn toml_set(text: &str, section: &str, key: &str, value: &str) -> String {
    let mut lines: Vec<String> = text.lines().map(String::from).collect();
    let head = format!("[{section}]");
    let Some(s) = lines.iter().position(|l| l.trim() == head) else {
        let mut t = text.trim_end().to_string();
        t.push_str(&format!("\n\n{head}\n{key} = {value}\n"));
        return t;
    };
    let end = (s + 1..lines.len()).find(|&i| lines[i].trim_start().starts_with('[')).unwrap_or(lines.len());
    let hit = (s + 1..end).find(|&i| lines[i].split('=').next().map(|k| k.trim() == key).unwrap_or(false));
    match hit {
        Some(i) => lines[i] = format!("{key} = {value}"),
        None => {
            // after the section's last line that isn't empty
            let mut at = end;
            while at > s + 1 && lines[at - 1].trim().is_empty() {
                at -= 1;
            }
            lines.insert(at, format!("{key} = {value}"));
        }
    }
    lines.join("\n") + "\n"
}

/// The emulator's sound turned to `percent` now (Linux: its PulseAudio/PipeWire stream;
/// every process in its group). False where this can't be done (then: the next start).
pub fn live_volume(pgid: u32, percent: u32) -> bool {
    #[cfg(target_os = "linux")]
    {
        let Ok(out) = std::process::Command::new("pactl").args(["-f", "json", "list", "sink-inputs"]).output() else { return false };
        let Ok(list) = serde_json::from_slice::<serde_json::Value>(&out.stdout) else { return false };
        let mut any = false;
        for si in list.as_array().into_iter().flatten() {
            let pid = si["properties"]["application.process.id"].as_str().and_then(|p| p.parse::<u32>().ok());
            let Some(pid) = pid else { continue };
            if pid == pgid || process_group(pid) == Some(pgid) {
                if let Some(idx) = si["index"].as_u64() {
                    any |= std::process::Command::new("pactl")
                        .args(["set-sink-input-volume", &idx.to_string(), &format!("{percent}%")])
                        .status()
                        .map(|s| s.success())
                        .unwrap_or(false);
                }
            }
        }
        any
    }
    #[cfg(not(target_os = "linux"))]
    {
        let _ = (pgid, percent);
        false
    }
}

#[cfg(target_os = "linux")]
fn process_group(pid: u32) -> Option<u32> {
    let s = std::fs::read_to_string(format!("/proc/{pid}/stat")).ok()?;
    // (after the name in parentheses: state, ppid, pgrp)
    let rest = &s[s.rfind(')')? + 2..];
    rest.split(' ').nth(2)?.parse().ok()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn yaml_keys_set_and_added() {
        let t = "Core:\n  PPU Threads: 2\nVideo:\n  Renderer: Vulkan\n  Resolution Scale: 100\n  Performance Overlay:\n    Enabled: false\n    Position: Top Left\n  Shader Mode: x\nAudio:\n  Master Volume: 100\n";
        let t = yaml_set(t, &["Video", "Resolution Scale"], "200");
        assert!(t.contains("  Resolution Scale: 200\n"));
        let t = yaml_set(&t, &["Video", "Performance Overlay", "Enabled"], "true");
        assert!(t.contains("  Performance Overlay:\n    Enabled: true\n    Position: Top Left\n"));
        let t = yaml_set(&t, &["Video", "Frame limit"], "60");
        assert!(t.contains("  Shader Mode: x\n  Frame limit: 60\nAudio:"), "{t}");
        let t = yaml_set(&t, &["Audio", "Master Volume"], "40");
        assert!(t.ends_with("Audio:\n  Master Volume: 40\n"));
        // a file with none of it
        let t = yaml_set("", &["Video", "Performance Overlay", "Enabled"], "true");
        assert_eq!(t, "Video:\n  Performance Overlay:\n    Enabled: true\n");
    }

    #[test]
    fn xml_elements_set_and_added() {
        let t = "<?xml version=\"1.0\"?>\n<content>\n    <Graphic>\n        <api>1</api>\n    </Graphic>\n</content>\n";
        let t = xml_set(t, &["Graphic", "api"], "1");
        let t = xml_set(&t, &["Graphic", "VSync"], "1");
        assert!(t.contains("<api>1</api>\n        <VSync>1</VSync>\n    </Graphic>"), "{t}");
        let t = xml_set(&t, &["Graphic", "Overlay", "Position"], "1");
        assert!(t.contains("<Overlay>\n            <Position>1</Position>\n        </Overlay>"), "{t}");
        let t = xml_set(&t, &["Graphic", "Overlay", "Position"], "0");
        assert!(t.contains("<Position>0</Position>") && !t.contains("<Position>1"));
        let t = xml_set(&t, &["Audio", "TVVolume"], "30");
        assert!(t.contains("    <Audio>\n        <TVVolume>30</TVVolume>\n    </Audio>\n</content>"), "{t}");
    }

    #[test]
    fn xemu_guide_mapped_off() {
        let t = "[input]\ngamepad_mappings = [\n    { gamepad_id = 'aaa'}\n    ]\n\n[input.bindings]\nport1 = 'aaa'\n";
        let t = xemu_guide_off(t, &["bbb".into()]);
        assert!(t.contains("{ gamepad_id = 'aaa', controller_mapping = { guide = -1 } }"), "{t}");
        assert!(t.contains("{ gamepad_id = 'bbb', controller_mapping = { guide = -1 } }"), "{t}");
        assert!(t.contains("[input.bindings]\nport1 = 'aaa'"));
        // again: unchanged
        assert_eq!(xemu_guide_off(&t, &["bbb".into()]), t);
        // a mapping xemu wrote in full keeps its buttons
        let t2 = "[input]\ngamepad_mappings = [ { gamepad_id = 'c', controller_mapping = { a = 0, guide = 5, start = 6 } } ]\n";
        let t2 = xemu_guide_off(t2, &[]);
        assert!(t2.contains("controller_mapping = { a = 0, start = 6, guide = -1 }"), "{t2}");
        // none yet: the connected pads'
        let t3 = xemu_guide_off("[general]\nx = 1\n", &["d".into()]);
        assert!(t3.contains("[input]\ngamepad_mappings = [\n    { gamepad_id = 'd', controller_mapping = { guide = -1 } }\n    ]"), "{t3}");
    }

    #[test]
    fn toml_keys_set_and_added() {
        let t = "[general]\nshow_welcome = false\n\n[sys.files]\nbootrom_path = 'a'\n";
        let t = toml_set(t, "general", "show_welcome", "false");
        let t = toml_set(&t, "general", "skip_boot_anim", "true");
        assert!(t.starts_with("[general]\nshow_welcome = false\nskip_boot_anim = true\n\n[sys.files]"), "{t}");
        let t = toml_set(&t, "display.ui", "fit", "'stretch'");
        assert!(t.ends_with("[display.ui]\nfit = 'stretch'\n"));
        let t = toml_set(&t, "display.ui", "fit", "'scale'");
        assert!(t.contains("fit = 'scale'") && !t.contains("stretch"));
    }
}

#[cfg(test)]
mod real_files {
    /// (by hand) writes changed options into copies of real settings files in OPTS_DIR
    #[test]
    #[ignore]
    fn apply_to_copies() {
        let d = std::path::PathBuf::from(std::env::var("OPTS_DIR").unwrap());
        let m = |p: &[(&str, &str)]| p.iter().map(|(k, v)| (k.to_string(), v.to_string())).collect::<std::collections::BTreeMap<_, _>>();
        super::apply_rpcs3(&d.join("r"), Some(&m(&[("res", "200"), ("fps", "true"), ("limit", "60"), ("volume", "40")])));
        super::apply_cemu(&d.join("c"), Some(&m(&[("scaling", "1"), ("vsync", "1"), ("fps", "true"), ("volume", "40")])));
        super::apply_xemu(&d.join("xemu.toml"), Some(&m(&[("scale", "2"), ("fit", "stretch"), ("volume", "40")])), None);
    }
}
