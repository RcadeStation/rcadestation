//! Linux: controllers whose exact firmware isn't in the web view's controller table.
//!
//! WebKitGTK reads controllers through libmanette, which maps each by SDL's GUID: bus,
//! vendor, product and *version*. A newer firmware than its table knows (an Xbox Series
//! controller on Bluetooth reporting version 0523, where the table stops at 0517) gets a
//! generic layout without the D-pad: the site's menus then only move with the stick. Each
//! start, before the web view is made, every connected controller missing from that table
//! gets the entry of the same controller (same bus, vendor and product) at another version,
//! added to libmanette's own user mappings (~/.config/libmanette/gamecontrollerdb, which it
//! reads at start). Only lines are added; the user's own are kept.

use std::collections::BTreeMap;
use std::path::PathBuf;

const MARK: &str = "# added by RcadeStation: this controller's firmware wasn't in libmanette's table";

/// SDL's GUID of an evdev device: bus, vendor, product, version (each little-endian 16 bits + 0000).
fn guid(bus: u16, vendor: u16, product: u16, version: u16) -> String {
    let le = |v: u16| format!("{:02x}{:02x}0000", v & 0xff, v >> 8);
    format!("{}{}{}{}", le(bus), le(vendor), le(product), le(version))
}

fn hex(p: PathBuf) -> Option<u16> {
    u16::from_str_radix(std::fs::read_to_string(p).ok()?.trim(), 16).ok()
}

/// The connected joysticks' GUIDs.
fn connected() -> Vec<String> {
    let mut out = vec![];
    let Ok(rd) = std::fs::read_dir("/sys/class/input") else { return out };
    for e in rd.flatten() {
        let n = e.file_name().to_string_lossy().to_string();
        if !n.starts_with("js") {
            continue; // (one per joystick, the same device as its event node)
        }
        let id = e.path().join("device/id");
        if let (Some(b), Some(v), Some(p), Some(ver)) = (hex(id.join("bustype")), hex(id.join("vendor")), hex(id.join("product")), hex(id.join("version"))) {
            out.push(guid(b, v, p, ver));
        }
    }
    out.sort();
    out.dedup();
    out
}

/// libmanette's built-in table: its SDL lines are plain text inside the library.
fn builtin() -> BTreeMap<String, String> {
    let mut dirs: Vec<PathBuf> = vec![];
    if let Some(a) = std::env::var_os("APPDIR") {
        dirs.push(PathBuf::from(a).join("usr/lib"));
    }
    for d in ["/usr/lib", "/usr/lib64", "/usr/lib/x86_64-linux-gnu", "/lib/x86_64-linux-gnu", "/usr/local/lib"] {
        dirs.push(PathBuf::from(d));
    }
    let mut map = BTreeMap::new();
    for d in dirs {
        let Ok(data) = std::fs::read(d.join("libmanette-0.2.so.0")) else { continue };
        for line in data.split(|&b| b == b'\n' || b == 0) {
            if line.len() > 40 && line[32] == b',' && line[..32].iter().all(|c| c.is_ascii_hexdigit()) {
                if let Ok(s) = std::str::from_utf8(line) {
                    if s.contains("platform:Linux") || !s.contains("platform:") {
                        map.entry(s[..32].to_ascii_lowercase()).or_insert_with(|| s.trim().to_string());
                    }
                }
            }
        }
        break;
    }
    map
}

pub fn fix() {
    let pads = connected();
    if pads.is_empty() {
        return;
    }
    let table = builtin();
    if table.is_empty() {
        return;
    }
    let path = match std::env::var_os("XDG_CONFIG_HOME").filter(|v| !v.is_empty()) {
        Some(c) => PathBuf::from(c),
        None => match std::env::var_os("HOME") {
            Some(h) => PathBuf::from(h).join(".config"),
            None => return,
        },
    }
    .join("libmanette/gamecontrollerdb");
    let mine = std::fs::read_to_string(&path).unwrap_or_default();
    let have = |g: &str| mine.lines().any(|l| l.to_ascii_lowercase().starts_with(g));
    let mut add = vec![];
    for g in pads {
        if table.contains_key(&g) || have(&g) {
            continue;
        }
        // the same controller at another firmware version: GUID without its version part
        let stem = &g[..24];
        if let Some((_, line)) = table.iter().rev().find(|(k, _)| k.starts_with(stem)) {
            add.push(format!("{g}{}", &line[32..]));
        }
    }
    if add.is_empty() {
        return;
    }
    let mut text = mine;
    if !text.is_empty() && !text.ends_with('\n') {
        text.push('\n');
    }
    text.push_str(MARK);
    text.push('\n');
    for l in &add {
        text.push_str(l);
        text.push('\n');
    }
    if let Some(d) = path.parent() {
        let _ = std::fs::create_dir_all(d);
    }
    match std::fs::write(&path, text) {
        Ok(()) => crate::config::log(&format!("controllers: added {} mapping(s) to {}: {}", add.len(), path.display(), add.iter().map(|l| l.split(',').nth(1).unwrap_or("")).collect::<Vec<_>>().join(", "))),
        Err(e) => crate::config::log(&format!("controllers: couldn't write {} ({e})", path.display())),
    }
}

#[cfg(test)]
mod tests {
    #[test]
    fn guid_of_a_series_pad_on_bluetooth() {
        assert_eq!(super::guid(0x0005, 0x045e, 0x0b13, 0x0517), "050000005e040000130b000017050000");
    }
}
