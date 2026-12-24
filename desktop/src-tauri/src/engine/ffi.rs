//! The libretro API: what a core exports and what it calls back.
#![allow(non_camel_case_types, dead_code)]

use std::ffi::{c_char, c_uint, c_void};

pub const API_VERSION: c_uint = 1;

#[repr(C)]
pub struct retro_system_info {
    pub library_name: *const c_char,
    pub library_version: *const c_char,
    pub valid_extensions: *const c_char,
    pub need_fullpath: bool,
    pub block_extract: bool,
}

#[repr(C)]
#[derive(Default, Clone, Copy, Debug)]
pub struct retro_game_geometry {
    pub base_width: c_uint,
    pub base_height: c_uint,
    pub max_width: c_uint,
    pub max_height: c_uint,
    pub aspect_ratio: f32,
}

#[repr(C)]
#[derive(Default, Clone, Copy, Debug)]
pub struct retro_system_timing {
    pub fps: f64,
    pub sample_rate: f64,
}

#[repr(C)]
#[derive(Default, Clone, Copy, Debug)]
pub struct retro_system_av_info {
    pub geometry: retro_game_geometry,
    pub timing: retro_system_timing,
}

#[repr(C)]
pub struct retro_game_info {
    pub path: *const c_char,
    pub data: *const c_void,
    pub size: usize,
    pub meta: *const c_char,
}

#[repr(C)]
pub struct retro_variable {
    pub key: *const c_char,
    pub value: *const c_char,
}

pub type environment_t = unsafe extern "C" fn(cmd: c_uint, data: *mut c_void) -> bool;
pub type video_refresh_t = unsafe extern "C" fn(data: *const c_void, width: c_uint, height: c_uint, pitch: usize);
pub type audio_sample_t = unsafe extern "C" fn(left: i16, right: i16);
pub type audio_sample_batch_t = unsafe extern "C" fn(data: *const i16, frames: usize) -> usize;
pub type input_poll_t = unsafe extern "C" fn();
pub type input_state_t = unsafe extern "C" fn(port: c_uint, device: c_uint, index: c_uint, id: c_uint) -> i16;
pub type log_printf_t = unsafe extern "C" fn(level: c_uint, fmt: *const c_char, ...);

#[repr(C)]
pub struct retro_input_descriptor {
    pub port: c_uint,
    pub device: c_uint,
    pub index: c_uint,
    pub id: c_uint,
    pub description: *const c_char,
}

#[repr(C)]
pub struct retro_log_callback {
    pub log: log_printf_t,
}

// environment commands
pub const ENV_SET_ROTATION: c_uint = 1;
pub const ENV_SET_HW_RENDER: c_uint = 14;
pub const ENV_SET_HW_SHARED_CONTEXT: c_uint = 44 | 0x10000;
pub const ENV_GET_PREFERRED_HW_RENDER: c_uint = 56;
pub const ENV_GET_VFS_INTERFACE: c_uint = 45 | 0x10000;
pub const ENV_GET_CAN_DUPE: c_uint = 3;
pub const ENV_SET_MESSAGE: c_uint = 6;
pub const ENV_SHUTDOWN: c_uint = 7;
pub const ENV_SET_PERFORMANCE_LEVEL: c_uint = 8;
pub const ENV_GET_SYSTEM_DIRECTORY: c_uint = 9;
pub const ENV_SET_PIXEL_FORMAT: c_uint = 10;
pub const ENV_SET_INPUT_DESCRIPTORS: c_uint = 11;
pub const ENV_GET_VARIABLE: c_uint = 15;
pub const ENV_SET_VARIABLES: c_uint = 16;
pub const ENV_GET_VARIABLE_UPDATE: c_uint = 17;
pub const ENV_SET_SUPPORT_NO_GAME: c_uint = 18;
pub const ENV_GET_LOG_INTERFACE: c_uint = 27;
pub const ENV_GET_PERF_INTERFACE: c_uint = 28;
pub const ENV_GET_CORE_ASSETS_DIRECTORY: c_uint = 30;
pub const ENV_GET_SAVE_DIRECTORY: c_uint = 31;
pub const ENV_SET_SYSTEM_AV_INFO: c_uint = 32;
pub const ENV_SET_CONTROLLER_INFO: c_uint = 35;
pub const ENV_SET_GEOMETRY: c_uint = 37;
pub const ENV_GET_LANGUAGE: c_uint = 39;
pub const ENV_GET_INPUT_BITMASKS: c_uint = 51;
pub const ENV_SET_DISK_CONTROL_INTERFACE: c_uint = 13;
pub const ENV_GET_DISK_CONTROL_INTERFACE_VERSION: c_uint = 57;
pub const ENV_SET_DISK_CONTROL_EXT_INTERFACE: c_uint = 58;

/// retro_disk_control_callback, and its _ext form's first fields (the same order)
#[repr(C)]
#[derive(Clone, Copy)]
pub struct DiskControl {
    pub set_eject_state: Option<unsafe extern "C" fn(bool) -> bool>,
    pub get_eject_state: Option<unsafe extern "C" fn() -> bool>,
    pub get_image_index: Option<unsafe extern "C" fn() -> c_uint>,
    pub set_image_index: Option<unsafe extern "C" fn(c_uint) -> bool>,
    pub get_num_images: Option<unsafe extern "C" fn() -> c_uint>,
}
pub const ENV_GET_CORE_OPTIONS_VERSION: c_uint = 52;
pub const ENV_SET_CORE_OPTIONS_DISPLAY: c_uint = 55;
pub const ENV_GET_AUDIO_VIDEO_ENABLE: c_uint = 47 | 0x10000;
pub const ENV_GET_SAVESTATE_CONTEXT: c_uint = 72 | 0x10000;

pub const PIXEL_0RGB1555: c_uint = 0;
pub const PIXEL_XRGB8888: c_uint = 1;
pub const PIXEL_RGB565: c_uint = 2;

pub const DEVICE_JOYPAD: c_uint = 1;
pub const DEVICE_KEYBOARD: c_uint = 3;
pub const ENV_SET_KEYBOARD_CALLBACK: c_uint = 12;
/// RETRO_ENVIRONMENT_SET_KEYBOARD_CALLBACK's struct: the core's key event function
#[repr(C)]
pub struct retro_keyboard_callback {
    pub callback: Option<unsafe extern "C" fn(down: bool, keycode: c_uint, character: u32, modifiers: u16)>,
}
pub const DEVICE_ANALOG: c_uint = 5;
pub const DEVICE_ID_JOYPAD_MASK: c_uint = 256;


#[repr(C)]
pub struct retro_perf_counter {
    pub ident: *const c_char,
    pub start: u64,
    pub total: u64,
    pub call_cnt: u64,
    pub registered: bool,
}

#[repr(C)]
pub struct retro_perf_callback {
    pub get_time_usec: unsafe extern "C" fn() -> i64,
    pub get_cpu_features: unsafe extern "C" fn() -> u64,
    pub get_perf_counter: unsafe extern "C" fn() -> u64,
    pub perf_register: unsafe extern "C" fn(*mut retro_perf_counter),
    pub perf_start: unsafe extern "C" fn(*mut retro_perf_counter),
    pub perf_stop: unsafe extern "C" fn(*mut retro_perf_counter),
    pub perf_log: unsafe extern "C" fn(),
}
