//! The glow beside the picture (the player's "Beside the picture" option): the bars
//! around the game are filled with a soft, dim light of the game itself, as in the
//! browser (Player.svelte, ambient glow). The browser draws the game's canvas into a
//! 64x36 picture 10 times a second, blurred, more colorful, blended with the last
//! ones, and stretches it under the game at 55%; here the same picture is made from
//! the newest frame, and the game layer (embed.rs) stretches it under the game.

use std::time::{Duration, Instant};

pub const W: usize = 64;
pub const H: usize = 36;

#[derive(Default)]
pub struct Glow {
    /// the player wants it (bars wide enough, the option on)
    pub on: bool,
    /// goes up when `px` changes
    pub seq: u64,
    /// RGBA, W x H, already dimmed (black when off)
    pub px: Vec<u8>,
    acc: Vec<f32>,
    last: Option<Instant>,
    frame_seq: u64,
}

/// Brings the glow up to date (at most 10 times a second); the layer then shows `px`.
pub fn step(sh: &super::Shared) {
    let mut g = sh.glow.lock().unwrap();
    if g.px.len() != W * H * 4 {
        g.px = [0, 0, 0, 255].repeat(W * H);
        g.acc = vec![0.0; W * H * 3];
    }
    if !g.on {
        if g.last.is_some() {
            g.last = None;
            g.px = [0, 0, 0, 255].repeat(W * H);
            g.acc.iter_mut().for_each(|v| *v = 0.0);
            g.seq += 1;
        }
        return;
    }
    if g.last.map(|t| t.elapsed() < Duration::from_millis(100)).unwrap_or(false) {
        return;
    }
    let f = sh.frame.lock().unwrap();
    if f.width == 0 || f.rgba.len() < (f.width * f.height * 4) as usize {
        return;
    }
    let first = g.last.is_none();
    g.last = Some(Instant::now());
    // (an unchanged picture: the blend has settled once it ran a while)
    if f.seq == g.frame_seq && !first {
        return;
    }
    g.frame_seq = f.seq;
    let sample = small(&f.rgba, f.width as usize, f.height as usize, f.rotation);
    drop(f);
    let soft = blur(&blur(&sample));
    let Glow { acc, px, .. } = &mut *g;
    for i in 0..W * H {
        let (r, gr, b) = (soft[i * 3], soft[i * 3 + 1], soft[i * 3 + 2]);
        // saturate(1.5) brightness(1.15), as the browser's canvas filter
        let l = 0.2126 * r + 0.7152 * gr + 0.0722 * b;
        let c = [l + (r - l) * 1.5, l + (gr - l) * 1.5, l + (b - l) * 1.5];
        for k in 0..3 {
            let v = (c[k] * 1.15).clamp(0.0, 255.0);
            // (the first picture whole; then 35% of each new one: it drifts, never flickers)
            acc[i * 3 + k] = if first { v } else { acc[i * 3 + k] * 0.65 + v * 0.35 };
            px[i * 4 + k] = (acc[i * 3 + k] * 0.55).round() as u8; // shown at 55%
        }
        px[i * 4 + 3] = 255;
    }
    g.seq += 1;
}

/// The frame shrunk to W x H (a little zoomed in, as the browser draws it: 6 and 4
/// pixels past each edge), each pixel the average of a few of the frame's.
fn small(rgba: &[u8], fw: usize, fh: usize, rotation: u32) -> Vec<f32> {
    let mut out = vec![0f32; W * H * 3];
    const N: usize = 3;
    for y in 0..H {
        for x in 0..W {
            let mut sum = [0f32; 3];
            for sy in 0..N {
                for sx in 0..N {
                    // where this lands on the picture as shown (0..1)
                    let u = ((x as f32 + (sx as f32 + 0.5) / N as f32) + 6.0) / (W as f32 + 12.0);
                    let v = ((y as f32 + (sy as f32 + 0.5) / N as f32) + 4.0) / (H as f32 + 8.0);
                    // and on the frame, which the screen shows turned
                    let (fu, fv) = match rotation % 4 {
                        1 => (1.0 - v, u),
                        2 => (1.0 - u, 1.0 - v),
                        3 => (v, 1.0 - u),
                        _ => (u, v),
                    };
                    let px = ((fu * fw as f32) as usize).min(fw - 1);
                    let py = ((fv * fh as f32) as usize).min(fh - 1);
                    let o = (py * fw + px) * 4;
                    for k in 0..3 {
                        sum[k] += rgba[o + k] as f32;
                    }
                }
            }
            for k in 0..3 {
                out[(y * W + x) * 3 + k] = sum[k] / (N * N) as f32;
            }
        }
    }
    out
}

/// A 3x3 box blur (twice: about the browser's 2-pixel blur).
fn blur(p: &[f32]) -> Vec<f32> {
    let mut out = vec![0f32; p.len()];
    for y in 0..H {
        for x in 0..W {
            let mut sum = [0f32; 3];
            let mut n = 0.0;
            for dy in -1i32..=1 {
                for dx in -1i32..=1 {
                    let (xx, yy) = (x as i32 + dx, y as i32 + dy);
                    if xx < 0 || yy < 0 || xx >= W as i32 || yy >= H as i32 {
                        continue;
                    }
                    let o = (yy as usize * W + xx as usize) * 3;
                    for k in 0..3 {
                        sum[k] += p[o + k];
                    }
                    n += 1.0;
                }
            }
            for k in 0..3 {
                out[(y * W + x) * 3 + k] = sum[k] / n;
            }
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn red_frame_glows_dim_red_and_off_goes_black() {
        let sh = crate::engine::Shared::default();
        {
            let mut f = sh.frame.lock().unwrap();
            f.width = 4;
            f.height = 2;
            f.rgba = [200u8, 0, 0, 255].repeat(8);
            f.seq = 1;
        }
        sh.glow.lock().unwrap().on = true;
        step(&sh);
        let g = sh.glow.lock().unwrap();
        assert_eq!(g.seq, 1);
        let p = &g.px[(10 * W + 20) * 4..][..4];
        // red 200, saturated (l = 42.5; 42.5 + 157.5 * 1.5 = 278.75 -> 255 after * 1.15), at 55%
        assert_eq!(p, &[140, 0, 0, 255]);
        drop(g);
        sh.glow.lock().unwrap().on = false;
        step(&sh);
        let g = sh.glow.lock().unwrap();
        assert_eq!(g.seq, 2);
        assert!(g.px.iter().enumerate().all(|(i, v)| i % 4 == 3 || *v == 0));
    }
}
