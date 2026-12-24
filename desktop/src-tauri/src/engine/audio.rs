//! Sound: the core's samples go into a ring the sound card's callback drains,
//! resampled to the card's rate. The ratio is nudged (at most ±0.5 %) to keep
//! the ring half full, so sound neither runs dry nor lags behind.

use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};
use std::collections::VecDeque;
use std::sync::{Arc, Mutex};

pub struct Audio {
    ring: Arc<Mutex<Ring>>,
    _stream: Option<cpal::Stream>,
    pub out_rate: f64,
}

struct Ring {
    buf: VecDeque<[f32; 2]>,
    /// what's kept ready, in frames of the card's rate
    target: usize,
    pos: f64,
    prev: [f32; 2],
    muted: bool,
}

impl Audio {
    pub fn open() -> Audio {
        let ring = Arc::new(Mutex::new(Ring { buf: VecDeque::new(), target: 2048, pos: 0.0, prev: [0.0; 2], muted: false }));
        // automated tests run silent (RCADE_NO_SOUND), so nothing plays on the PC's speakers
        let silent = std::env::var_os("RCADE_NO_SOUND").is_some();
        let (stream, rate) = match if silent { Err("RCADE_NO_SOUND".to_string()) } else { start(ring.clone()) } {
            Ok(v) => v,
            Err(e) => {
                eprintln!("engine: no sound: {e}");
                (None, 48000.0)
            }
        };
        Audio { ring, _stream: stream, out_rate: rate }
    }

    /// Samples from the core (stereo, interleaved) at `in_rate`.
    pub fn push(&self, data: &[i16], in_rate: f64) {
        push_into(&self.ring, self.out_rate, data, in_rate);
    }

    /// A handle any thread can push through (Dolphin sends its sound from a thread of its own).
    pub fn sink(&self) -> Sink {
        Sink { ring: self.ring.clone(), out_rate: self.out_rate }
    }

    pub fn set_muted(&self, m: bool) {
        let mut r = self.ring.lock().unwrap();
        r.muted = m;
        r.buf.clear();
    }
}

/// The ring and the card's rate, for pushing from any thread.
#[derive(Clone)]
pub struct Sink {
    ring: Arc<Mutex<Ring>>,
    out_rate: f64,
}

impl Sink {
    pub fn push(&self, data: &[i16], in_rate: f64) {
        push_into(&self.ring, self.out_rate, data, in_rate);
    }
}

fn push_into(ring: &Arc<Mutex<Ring>>, out_rate: f64, data: &[i16], in_rate: f64) {
    {
        let mut r = ring.lock().unwrap();
        // keep the ring near its target: a slightly faster or slower ratio
        let fill = r.buf.len() as f64;
        let adjust = ((fill - r.target as f64) / r.target as f64).clamp(-1.0, 1.0) * 0.005;
        let step = in_rate / out_rate * (1.0 + adjust);
        let mut pos = r.pos;
        let mut prev = r.prev;
        for f in data.chunks_exact(2) {
            let cur = [f[0] as f32 / 32768.0, f[1] as f32 / 32768.0];
            // linear interpolation between the previous sample and this one
            while pos < 1.0 {
                let t = pos as f32;
                r.buf.push_back([prev[0] + (cur[0] - prev[0]) * t, prev[1] + (cur[1] - prev[1]) * t]);
                pos += step;
            }
            pos -= 1.0;
            prev = cur;
        }
        r.pos = pos;
        r.prev = prev;
        // far behind (a pause, a slow frame): drop the oldest rather than lag
        let max = r.target * 4;
        while r.buf.len() > max {
            r.buf.pop_front();
        }
    }
}

fn start(ring: Arc<Mutex<Ring>>) -> Result<(Option<cpal::Stream>, f64), String> {
    let host = cpal::default_host();
    let dev = host.default_output_device().ok_or("no output device")?;
    let cfg = dev.default_output_config().map_err(|e| e.to_string())?;
    let rate = cfg.sample_rate() as f64;
    let ch = cfg.channels() as usize;
    let sc: cpal::StreamConfig = cfg.clone().into();
    let r2 = ring.clone();
    let stream = match cfg.sample_format() {
        cpal::SampleFormat::F32 => dev.build_output_stream(
            sc.clone(),
            move |out: &mut [f32], _| fill(&r2, out, ch, |v| v),
            |e| eprintln!("engine: sound error: {e}"),
            None,
        ),
        cpal::SampleFormat::I16 => dev.build_output_stream(
            sc.clone(),
            move |out: &mut [i16], _| fill(&r2, out, ch, |v| (v * 32767.0) as i16),
            |e| eprintln!("engine: sound error: {e}"),
            None,
        ),
        f => return Err(format!("sample format {f:?}")),
    }
    .map_err(|e| e.to_string())?;
    stream.play().map_err(|e| e.to_string())?;
    {
        let mut r = ring.lock().unwrap();
        r.target = (rate * 0.045) as usize; // 45 ms
    }
    Ok((Some(stream), rate))
}

fn fill<T: Copy>(ring: &Arc<Mutex<Ring>>, out: &mut [T], ch: usize, conv: impl Fn(f32) -> T) {
    let mut r = ring.lock().unwrap();
    let muted = r.muted;
    for frame in out.chunks_mut(ch) {
        let s = if muted { [0.0; 2] } else { r.buf.pop_front().unwrap_or([0.0; 2]) };
        for (i, o) in frame.iter_mut().enumerate() {
            *o = conv(s[i.min(1)]);
        }
    }
}
