//! The player's controllers as SDL sees them (Linux). RPCS3 and Cemu find a controller
//! by what SDL calls it: RPCS3 by its name ("Xbox One S Controller 1"), Cemu by its GUID
//! and the count among pads with that GUID. SDL builds both from the driver it picks and
//! the device's name, so only SDL itself can say what they are.

#[derive(Debug, Clone)]
pub struct Pad {
    /// SDL's name for the controller ("Xbox Series X Controller").
    pub name: String,
    /// SDL's GUID, as SDL writes it (32 hex digits).
    pub guid: String,
    /// What each of its gamepad buttons and axes is, on the device itself (Eden's profiles
    /// name the device's own buttons): (SDL gamepad button or axis, what it is).
    pub binds: Vec<(Out, In)>,
}

/// A gamepad part, as SDL numbers them (SDL_GamepadButton / SDL_GamepadAxis).
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Out { Button(i32), Axis(i32) }

/// What a gamepad part is on the device: its button, axis (with its range) or hat direction.
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum In { Button(i32), Axis { axis: i32, min: i32, max: i32 }, Hat { hat: i32, mask: i32 } }

/// The controllers connected now, in SDL's order.
#[cfg(any(target_os = "linux", windows))]
pub fn list() -> Vec<Pad> {
    use sdl3_sys::everything::*;
    use std::ffi::CStr;
    let mut out = Vec::new();
    unsafe {
        // (no events thread, no window: only the joystick and gamepad parts)
        if !SDL_InitSubSystem(SDL_INIT_GAMEPAD) {
            return out;
        }
        // HIDAPI devices show up after a few updates
        for _ in 0..5 {
            SDL_UpdateGamepads();
            std::thread::sleep(std::time::Duration::from_millis(40));
        }
        let mut n: std::ffi::c_int = 0;
        let ids = SDL_GetGamepads(&mut n);
        if !ids.is_null() {
            for i in 0..n.max(0) as usize {
                let id = *ids.add(i);
                let name = SDL_GetGamepadNameForID(id);
                let name = if name.is_null() { String::new() } else { CStr::from_ptr(name).to_string_lossy().into_owned() };
                let g = SDL_GetGamepadGUIDForID(id);
                let mut buf = [0 as std::ffi::c_char; 33];
                SDL_GUIDToString(g, buf.as_mut_ptr(), buf.len() as std::ffi::c_int);
                let guid = CStr::from_ptr(buf.as_ptr()).to_string_lossy().into_owned();
                let mut binds = Vec::new();
                let pad = SDL_OpenGamepad(id);
                if !pad.is_null() {
                    let mut c: std::ffi::c_int = 0;
                    let list = SDL_GetGamepadBindings(pad, &mut c);
                    if !list.is_null() {
                        for j in 0..c.max(0) as usize {
                            let b = &**list.add(j);
                            let out = match b.output_type {
                                SDL_GAMEPAD_BINDTYPE_BUTTON => Out::Button(b.output.button.0),
                                SDL_GAMEPAD_BINDTYPE_AXIS => Out::Axis(b.output.axis.axis.0),
                                _ => continue,
                            };
                            let inp = match b.input_type {
                                SDL_GAMEPAD_BINDTYPE_BUTTON => In::Button(b.input.button),
                                SDL_GAMEPAD_BINDTYPE_AXIS => In::Axis { axis: b.input.axis.axis, min: b.input.axis.axis_min, max: b.input.axis.axis_max },
                                SDL_GAMEPAD_BINDTYPE_HAT => In::Hat { hat: b.input.hat.hat, mask: b.input.hat.hat_mask },
                                _ => continue,
                            };
                            binds.push((out, inp));
                        }
                        SDL_free(list as *mut std::ffi::c_void);
                    }
                    SDL_CloseGamepad(pad);
                }
                out.push(Pad { name, guid, binds });
            }
            SDL_free(ids as *mut std::ffi::c_void);
        }
        SDL_QuitSubSystem(SDL_INIT_GAMEPAD);
    }
    out
}

#[cfg(not(any(target_os = "linux", windows)))]
pub fn list() -> Vec<Pad> {
    Vec::new()
}

#[cfg(test)]
mod tests {
    /// Lists what SDL sees here: `cargo test sdlpads -- --ignored --nocapture`
    #[test]
    #[ignore]
    fn shows_pads() {
        for p in super::list() {
            println!("{} | {} | {:?}", p.name, p.guid, p.binds);
        }
    }
}
