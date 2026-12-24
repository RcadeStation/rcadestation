//! Rewind, as RetroArch keeps it: a state every few frames ("granularity"), and while the
//! rewind button is held, one state back each frame.
//!
//! The newest state is kept whole; each older one as its difference from the state after
//! it (XOR), deflated: most of a state doesn't change in a few frames, so a difference is
//! a few hundred bytes, and many seconds fit in the buffer. Going back undoes one
//! difference at a time; the oldest go first when the buffer is full.

use std::collections::VecDeque;
use std::io::{Read, Write};

pub struct Rewind {
    newest: Option<Vec<u8>>,
    older: VecDeque<Vec<u8>>,
    bytes: usize,
    limit: usize,
    pub granularity: u32,
    count: u32,
}

impl Rewind {
    pub fn new(limit: usize) -> Self {
        Rewind { newest: None, older: VecDeque::new(), bytes: 0, limit, granularity: 2, count: 0 }
    }

    /// A frame went by: is it time to keep a state?
    pub fn due(&mut self) -> bool {
        self.count += 1;
        if self.count >= self.granularity.max(1) {
            self.count = 0;
            true
        } else {
            false
        }
    }

    pub fn push(&mut self, state: Vec<u8>) {
        if let Some(prev) = self.newest.take() {
            if prev.len() == state.len() {
                let d = deflate(&xor(&prev, &state));
                self.bytes += d.len();
                self.older.push_back(d);
            } else {
                // (a state of another size: a game loaded or reset into another shape)
                self.older.clear();
                self.bytes = 0;
            }
        }
        self.newest = Some(state);
        while self.bytes > self.limit {
            match self.older.pop_front() {
                Some(d) => self.bytes -= d.len(),
                None => break,
            }
        }
    }

    /// The state to go back to, this frame (the oldest stays, when there's nothing older).
    pub fn step_back(&mut self) -> Option<Vec<u8>> {
        let cur = self.newest.take()?;
        let out = cur.clone();
        self.newest = Some(match self.older.pop_back() {
            Some(d) => {
                self.bytes -= d.len();
                match inflate(&d, cur.len()) {
                    Some(x) => xor(&cur, &x),
                    None => cur,
                }
            }
            None => cur,
        });
        self.count = 0;
        Some(out)
    }
}

fn xor(a: &[u8], b: &[u8]) -> Vec<u8> {
    a.iter().zip(b).map(|(x, y)| x ^ y).collect()
}

fn deflate(b: &[u8]) -> Vec<u8> {
    let mut z = flate2::write::DeflateEncoder::new(Vec::new(), flate2::Compression::fast());
    let _ = z.write_all(b);
    z.finish().unwrap_or_default()
}

fn inflate(b: &[u8], size: usize) -> Option<Vec<u8>> {
    let mut out = Vec::with_capacity(size);
    flate2::read::DeflateDecoder::new(b).read_to_end(&mut out).ok()?;
    (out.len() == size).then_some(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn back_in_order() {
        let mut r = Rewind::new(1 << 20);
        for i in 0..10u8 {
            r.push(vec![i; 1000]);
        }
        for i in (0..10u8).rev() {
            assert_eq!(r.step_back().unwrap()[0], i);
        }
        assert_eq!(r.step_back().unwrap()[0], 0); // the oldest stays
    }
}
