//! The player's button remaps (the site's Controls menu) for the emulator programs the app
//! runs: a remap is, per player, console button slot (the RetroPad index the site uses,
//! frontend lib/prefs.js) -> the pad's inputs, in the site's names (EmulatorJS's labels:
//! BUTTON_1 is the bottom face button...). The Guide menu sends them (overlay_controls);
//! the app keeps them per system and writes them into RPCS3's, Cemu's and xemu's own
//! controller settings at each start. With none, the site's default layout: the same
//! buttons the app always gave those emulators.

use std::collections::BTreeMap;

/// One player's: slot ("0".."23") -> the pad's inputs.
pub type Remap = BTreeMap<String, Vec<String>>;

/// The site's default layout ("positional", prefs.js LAYOUTS): the bottom face button is B.
fn default_label(slot: u8) -> Option<&'static str> {
    Some(match slot {
        0 => "BUTTON_1",
        8 => "BUTTON_2",
        1 => "BUTTON_3",
        9 => "BUTTON_4",
        2 => "SELECT",
        3 => "START",
        4 => "DPAD_UP",
        5 => "DPAD_DOWN",
        6 => "DPAD_LEFT",
        7 => "DPAD_RIGHT",
        10 => "LEFT_TOP_SHOULDER",
        11 => "RIGHT_TOP_SHOULDER",
        12 => "LEFT_BOTTOM_SHOULDER",
        13 => "RIGHT_BOTTOM_SHOULDER",
        14 => "LEFT_STICK",
        15 => "RIGHT_STICK",
        16 => "LEFT_STICK_X:+1",
        17 => "LEFT_STICK_X:-1",
        18 => "LEFT_STICK_Y:+1",
        19 => "LEFT_STICK_Y:-1",
        20 => "RIGHT_STICK_X:+1",
        21 => "RIGHT_STICK_X:-1",
        22 => "RIGHT_STICK_Y:+1",
        23 => "RIGHT_STICK_Y:-1",
        _ => return None,
    })
}

/// The pad's inputs for a slot: the player's remap, else the default.
pub fn inputs(map: Option<&Remap>, slot: u8) -> Vec<String> {
    if let Some(v) = map.and_then(|m| m.get(&slot.to_string())) {
        return v.clone();
    }
    default_label(slot).map(|l| vec![l.to_string()]).unwrap_or_default()
}

/// Do two sets of players' remaps press the same buttons? (Missing ones are the default.)
pub fn same(a: &[Remap], b: &[Remap]) -> bool {
    (0..4).all(|p| (0..24u8).all(|slot| inputs(a.get(p), slot) == inputs(b.get(p), slot)))
}

/// RPCS3's name for one of the pad's inputs (its SDL or XInput handler).
pub fn rpcs3_name(label: &str, xinput: bool) -> Option<&'static str> {
    Some(match (label, xinput) {
        ("BUTTON_1", false) => "South",
        ("BUTTON_2", false) => "East",
        ("BUTTON_3", false) => "West",
        ("BUTTON_4", false) => "North",
        ("BUTTON_1", true) => "A",
        ("BUTTON_2", true) => "B",
        ("BUTTON_3", true) => "X",
        ("BUTTON_4", true) => "Y",
        ("LEFT_TOP_SHOULDER", _) => "LB",
        ("RIGHT_TOP_SHOULDER", _) => "RB",
        ("LEFT_BOTTOM_SHOULDER", _) => "LT",
        ("RIGHT_BOTTOM_SHOULDER", _) => "RT",
        ("SELECT", _) => "Back",
        ("START", _) => "Start",
        ("LEFT_STICK", _) => "LS",
        ("RIGHT_STICK", _) => "RS",
        ("DPAD_UP", _) => "Up",
        ("DPAD_DOWN", _) => "Down",
        ("DPAD_LEFT", _) => "Left",
        ("DPAD_RIGHT", _) => "Right",
        // (the site's Y axis points down, RPCS3's up)
        ("LEFT_STICK_X:+1", _) => "LS X+",
        ("LEFT_STICK_X:-1", _) => "LS X-",
        ("LEFT_STICK_Y:+1", _) => "LS Y-",
        ("LEFT_STICK_Y:-1", _) => "LS Y+",
        ("RIGHT_STICK_X:+1", _) => "RS X+",
        ("RIGHT_STICK_X:-1", _) => "RS X-",
        ("RIGHT_STICK_Y:+1", _) => "RS Y-",
        ("RIGHT_STICK_Y:-1", _) => "RS Y+",
        _ => return None,
    })
}

/// The PS3 pad's buttons in RPCS3's profile, by the site's slot.
pub const PS3: &[(&str, u8)] = &[
    ("Cross", 0), ("Circle", 8), ("Square", 1), ("Triangle", 9), ("L1", 10), ("R1", 11), ("L2", 12), ("R2", 13),
    ("L3", 14), ("R3", 15), ("Select", 2), ("Start", 3), ("Up", 4), ("Down", 5), ("Left", 6), ("Right", 7),
    ("Left Stick Up", 19), ("Left Stick Down", 18), ("Left Stick Left", 17), ("Left Stick Right", 16),
    ("Right Stick Up", 23), ("Right Stick Down", 22), ("Right Stick Left", 21), ("Right Stick Right", 20),
];

/// RPCS3's value for a PS3 button: the inputs that press it (a comma between them).
pub fn rpcs3_value(map: Option<&Remap>, slot: u8, xinput: bool) -> String {
    let names: Vec<&str> = inputs(map, slot).iter().filter_map(|l| rpcs3_name(l, xinput)).collect();
    if names.is_empty() {
        return "\"\"".into();
    }
    let v = names.join(",");
    if v.contains(',') { format!("\"{v}\"") } else { v }
}

/// Cemu's code for one of the pad's inputs: SDL button numbers or XInput bits; stick and
/// trigger directions 38 X+, 39 Y+, 40 RX+, 41 RY+, 42 LT, 43 RT, 44 X-, 45 Y-, 46 RX-, 47 RY-
/// (XInput's Y axis points up, SDL's down, as the site's).
pub fn cemu_code(label: &str, xinput: bool) -> Option<u8> {
    let xi = xinput;
    Some(match label {
        "BUTTON_1" => if xi { 12 } else { 0 },
        "BUTTON_2" => if xi { 13 } else { 1 },
        "BUTTON_3" => if xi { 14 } else { 2 },
        "BUTTON_4" => if xi { 15 } else { 3 },
        "LEFT_TOP_SHOULDER" => if xi { 8 } else { 9 },
        "RIGHT_TOP_SHOULDER" => if xi { 9 } else { 10 },
        "LEFT_BOTTOM_SHOULDER" => 42,
        "RIGHT_BOTTOM_SHOULDER" => 43,
        "SELECT" => if xi { 5 } else { 4 },
        "START" => if xi { 4 } else { 6 },
        "LEFT_STICK" => if xi { 6 } else { 7 },
        "RIGHT_STICK" => if xi { 7 } else { 8 },
        "DPAD_UP" => if xi { 0 } else { 11 },
        "DPAD_DOWN" => if xi { 1 } else { 12 },
        "DPAD_LEFT" => if xi { 2 } else { 13 },
        "DPAD_RIGHT" => if xi { 3 } else { 14 },
        "LEFT_STICK_X:+1" => 38,
        "LEFT_STICK_X:-1" => 44,
        "LEFT_STICK_Y:+1" => if xi { 45 } else { 39 },
        "LEFT_STICK_Y:-1" => if xi { 39 } else { 45 },
        "RIGHT_STICK_X:+1" => 40,
        "RIGHT_STICK_X:-1" => 46,
        "RIGHT_STICK_Y:+1" => if xi { 47 } else { 41 },
        "RIGHT_STICK_Y:-1" => if xi { 41 } else { 47 },
        _ => return None,
    })
}

/// The Wii U GamePad's (and Pro Controller's) buttons in Cemu's profile, by the site's slot:
/// A..Minus are 1-10; then the GamePad's Up is 11, the Pro Controller's 12 (its Home is 11).
const WIIU_FIRST: &[u8] = &[8, 0, 9, 1, 10, 11, 12, 13, 3, 2];
const WIIU_REST: &[u8] = &[4, 5, 6, 7, 14, 15, 19, 18, 17, 16, 23, 22, 21, 20];

/// (Cemu's mapping id, the pad's code) for each GamePad / Pro Controller button.
pub fn cemu_mappings(map: Option<&Remap>, gamepad: bool, xinput: bool) -> Vec<(u8, u8)> {
    let code = |slot: u8| inputs(map, slot).iter().find_map(|l| cemu_code(l, xinput));
    let mut out = vec![];
    for (i, &slot) in WIIU_FIRST.iter().enumerate() {
        if let Some(c) = code(slot) {
            out.push((i as u8 + 1, c));
        }
    }
    let first = if gamepad { 11 } else { 12 };
    for (i, &slot) in WIIU_REST.iter().enumerate() {
        if let Some(c) = code(slot) {
            out.push((first + i as u8, c));
        }
    }
    out
}

/// xemu's controller_mapping: the Xbox pad's buttons by the site's slot -> the SDL gamepad
/// button that presses it. (Its triggers and sticks are axes there: they stay as they are.)
pub fn xemu_mapping(map: Option<&Remap>) -> Vec<(&'static str, i32)> {
    let sdl = |l: &str| -> Option<i32> {
        Some(match l {
            "BUTTON_1" => 0,
            "BUTTON_2" => 1,
            "BUTTON_3" => 2,
            "BUTTON_4" => 3,
            "SELECT" => 4,
            "START" => 6,
            "LEFT_STICK" => 7,
            "RIGHT_STICK" => 8,
            "LEFT_TOP_SHOULDER" => 9,
            "RIGHT_TOP_SHOULDER" => 10,
            "DPAD_UP" => 11,
            "DPAD_DOWN" => 12,
            "DPAD_LEFT" => 13,
            "DPAD_RIGHT" => 14,
            _ => return None,
        })
    };
    let xbox = [
        ("a", 0u8), ("b", 8), ("x", 1), ("y", 9), ("back", 2), ("start", 3), ("lstick_btn", 14), ("rstick_btn", 15),
        ("lshoulder", 10), ("rshoulder", 11), ("dpad_up", 4), ("dpad_down", 5), ("dpad_left", 6), ("dpad_right", 7),
    ];
    xbox.iter().filter_map(|&(k, slot)| inputs(map, slot).iter().find_map(|l| sdl(l)).map(|b| (k, b))).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn defaults_are_the_apps_old_buttons() {
        // RPCS3 SDL: Cross South, Circle East...; XInput: Cross A
        assert_eq!(rpcs3_value(None, 0, false), "South");
        assert_eq!(rpcs3_value(None, 8, false), "East");
        assert_eq!(rpcs3_value(None, 0, true), "A");
        assert_eq!(rpcs3_value(None, 19, false), "LS Y+");
        // Cemu, the GamePad on SDL: A (1) is East (1), B (2) South (0), up (11) 11, LS up (17) 45
        let m = cemu_mappings(None, true, false);
        assert_eq!(&m[..4], &[(1, 1), (2, 0), (3, 3), (4, 2)]);
        assert!(m.contains(&(11, 11)) && m.contains(&(17, 45)) && m.contains(&(7, 42)));
        // Cemu XInput: A is bit 13, LS up 39
        let m = cemu_mappings(None, false, true);
        assert_eq!(m[0], (1, 13));
        assert!(m.contains(&(18, 39)));
        // xemu: A is the bottom button (0), White LB (9)
        let x = xemu_mapping(None);
        assert!(x.contains(&("a", 0)) && x.contains(&("b", 1)) && x.contains(&("lshoulder", 9)));
    }

    #[test]
    fn the_default_written_out_is_the_same() {
        let full: Remap = (0..24u8).filter_map(|s| default_label(s).map(|l| (s.to_string(), vec![l.to_string()]))).collect();
        assert!(same(&[], &[full.clone(), full.clone()]));
        let mut moved = full;
        moved.insert("0".into(), vec!["BUTTON_2".into()]);
        assert!(!same(&[], &[moved]));
    }

    #[test]
    fn a_remap_moves_the_button() {
        let mut m = Remap::new();
        // Cross on the right face button, and also on RB
        m.insert("0".into(), vec!["BUTTON_2".into(), "RIGHT_TOP_SHOULDER".into()]);
        assert_eq!(rpcs3_value(Some(&m), 0, false), "\"East,RB\"");
        // Wii U B (slot 0) -> East (SDL 1)
        assert_eq!(cemu_mappings(Some(&m), true, false)[1], (2, 1));
        assert!(xemu_mapping(Some(&m)).contains(&("a", 1)));
        // a button left with nothing
        m.insert("8".into(), vec![]);
        assert_eq!(rpcs3_value(Some(&m), 8, false), "\"\"");
    }
}
