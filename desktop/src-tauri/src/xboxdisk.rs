//! Xbox saves live inside xemu's hard disk image: a qcow2 file holding the Xbox's own
//! FATX partitions, saves on E: under UDATA/<title id>/. This reads a title's save
//! folder out of the image into a real folder and writes one back, so saves can go to
//! the server's save history like any other folder save. xemu must not be running.
//!
//! qcow2 (v2/v3, no encryption, no backing file): clusters are read through the L1/L2
//! tables; a write to a cluster that isn't allocated yet (or is compressed) appends a
//! new cluster to the file and points the L2 entry at it, with its refcount set.
//! FATX layout as in mborgerson/fatx (same author as xemu).

use std::collections::HashMap;
use std::fs::File;
use std::io::{Read, Seek, SeekFrom, Write};
use std::path::Path;

const QCOW_OFLAG_COPIED: u64 = 1 << 63;
const QCOW_OFLAG_COMPRESSED: u64 = 1 << 62;
const QCOW_OFLAG_ZERO: u64 = 1;
const L2_OFFSET_MASK: u64 = 0x00ff_ffff_ffff_fe00;

struct Qcow {
    f: File,
    cluster_bits: u32,
    size: u64,
    l1_off: u64,
    l1: Vec<u64>,
    refcount_table_off: u64,
    refcount_table: Vec<u64>,
    refcount_bits: u32,
    /// end of the file, where new clusters go (cluster aligned)
    end: u64,
    l2_cache: HashMap<u64, Vec<u64>>,
}

fn be64(b: &[u8]) -> u64 {
    u64::from_be_bytes(b[..8].try_into().unwrap())
}
fn be32(b: &[u8]) -> u32 {
    u32::from_be_bytes(b[..4].try_into().unwrap())
}

impl Qcow {
    fn open(path: &Path) -> Result<Qcow, String> {
        let mut f = std::fs::OpenOptions::new().read(true).write(true).open(path).map_err(|e| e.to_string())?;
        let mut h = [0u8; 104];
        f.read_exact(&mut h[..72]).map_err(|e| e.to_string())?;
        if &h[..4] != b"QFI\xfb" {
            return Err("not a qcow2 image".into());
        }
        let version = be32(&h[4..]);
        if be64(&h[8..]) != 0 {
            return Err("qcow2 image with a backing file".into());
        }
        if be32(&h[32..]) != 0 {
            return Err("encrypted qcow2 image".into());
        }
        let mut refcount_order = 4;
        if version >= 3 {
            f.read_exact(&mut h[72..104]).map_err(|e| e.to_string())?;
            if be64(&h[72..]) != 0 {
                return Err("qcow2 image with features this app can't write (incompatible bits set)".into());
            }
            refcount_order = be32(&h[96..]);
        }
        let cluster_bits = be32(&h[20..]);
        let size = be64(&h[24..]);
        let l1_size = be32(&h[36..]) as usize;
        let l1_off = be64(&h[40..]);
        let rt_off = be64(&h[48..]);
        let rt_clusters = be32(&h[56..]) as u64;
        if be32(&h[60..]) != 0 {
            return Err("qcow2 image with snapshots".into());
        }
        let mut l1 = vec![0u8; l1_size * 8];
        f.seek(SeekFrom::Start(l1_off)).map_err(|e| e.to_string())?;
        f.read_exact(&mut l1).map_err(|e| e.to_string())?;
        let mut rt = vec![0u8; (rt_clusters << cluster_bits) as usize];
        f.seek(SeekFrom::Start(rt_off)).map_err(|e| e.to_string())?;
        f.read_exact(&mut rt).map_err(|e| e.to_string())?;
        let cs = 1u64 << cluster_bits;
        let len = f.metadata().map_err(|e| e.to_string())?.len();
        Ok(Qcow {
            f,
            cluster_bits,
            size,
            l1_off,
            l1: l1.chunks(8).map(be64).collect(),
            refcount_table_off: rt_off,
            refcount_table: rt.chunks(8).map(be64).collect(),
            refcount_bits: 1 << refcount_order,
            end: len.div_ceil(cs) * cs,
            l2_cache: HashMap::new(),
        })
    }

    fn cs(&self) -> u64 {
        1 << self.cluster_bits
    }

    fn l2_entries(&self) -> u64 {
        self.cs() / 8
    }

    fn pread(&mut self, off: u64, buf: &mut [u8]) -> Result<(), String> {
        self.f.seek(SeekFrom::Start(off)).map_err(|e| e.to_string())?;
        self.f.read_exact(buf).map_err(|e| e.to_string())
    }

    fn pwrite(&mut self, off: u64, buf: &[u8]) -> Result<(), String> {
        self.f.seek(SeekFrom::Start(off)).map_err(|e| e.to_string())?;
        self.f.write_all(buf).map_err(|e| e.to_string())
    }

    fn l2(&mut self, l2_off: u64) -> Result<&mut Vec<u64>, String> {
        if !self.l2_cache.contains_key(&l2_off) {
            let mut b = vec![0u8; self.cs() as usize];
            self.pread(l2_off, &mut b)?;
            self.l2_cache.insert(l2_off, b.chunks(8).map(be64).collect());
        }
        Ok(self.l2_cache.get_mut(&l2_off).unwrap())
    }

    /// The L2 entry for a guest cluster (0 when its L2 table doesn't exist).
    fn entry(&mut self, vcluster: u64) -> Result<u64, String> {
        let (l1i, l2i) = ((vcluster / self.l2_entries()) as usize, (vcluster % self.l2_entries()) as usize);
        let l2_off = self.l1.get(l1i).copied().unwrap_or(0) & L2_OFFSET_MASK;
        if l2_off == 0 {
            return Ok(0);
        }
        Ok(self.l2(l2_off)?[l2i])
    }

    /// One guest cluster's contents.
    fn read_cluster(&mut self, vcluster: u64) -> Result<Vec<u8>, String> {
        let cs = self.cs() as usize;
        let e = self.entry(vcluster)?;
        if e & QCOW_OFLAG_COMPRESSED != 0 {
            let x = 62 - (self.cluster_bits - 8);
            let off = e & ((1u64 << x) - 1);
            let sectors = ((e >> x) & ((1u64 << (self.cluster_bits - 8)) - 1)) + 1;
            let len = (sectors * 512 - (off & 511)) as usize;
            let len = len.min((self.end.saturating_sub(off)) as usize);
            let mut c = vec![0u8; len];
            self.pread(off, &mut c)?;
            let mut out = Vec::with_capacity(cs);
            flate2::read::DeflateDecoder::new(&c[..]).take(cs as u64).read_to_end(&mut out).map_err(|e| e.to_string())?;
            out.resize(cs, 0);
            return Ok(out);
        }
        let host = e & L2_OFFSET_MASK;
        if host == 0 || e & QCOW_OFLAG_ZERO != 0 {
            return Ok(vec![0u8; cs]);
        }
        let mut b = vec![0u8; cs];
        self.pread(host, &mut b)?;
        Ok(b)
    }

    /// A new host cluster at the end of the file, refcount 1, filled with `data`.
    fn alloc(&mut self, data: &[u8]) -> Result<u64, String> {
        let off = self.end;
        self.end += self.cs();
        self.pwrite(off, data)?;
        self.set_refcount(off, 1)?;
        Ok(off)
    }

    fn set_refcount(&mut self, host_off: u64, value: u64) -> Result<(), String> {
        let cs = self.cs();
        let per_block = cs * 8 / self.refcount_bits as u64;
        let ci = host_off / cs;
        let (ti, bi) = ((ci / per_block) as usize, ci % per_block);
        if ti >= self.refcount_table.len() {
            return Err("the hard disk image's refcount table is full".into());
        }
        let mut block = self.refcount_table[ti];
        if block == 0 {
            // a new refcount block, which covers (and counts) itself
            block = self.end;
            self.end += cs;
            self.pwrite(block, &vec![0u8; cs as usize])?;
            self.refcount_table[ti] = block;
            let rt_off = self.refcount_table_off + ti as u64 * 8;
            self.pwrite(rt_off, &block.to_be_bytes())?;
            self.set_refcount(block, 1)?;
        }
        let bits = self.refcount_bits as u64;
        if bits == 16 {
            self.pwrite(block + bi * 2, &(value as u16).to_be_bytes())
        } else if bits == 32 {
            self.pwrite(block + bi * 4, &(value as u32).to_be_bytes())
        } else if bits == 64 {
            self.pwrite(block + bi * 8, &value.to_be_bytes())
        } else {
            Err(format!("qcow2 refcount width {bits} isn't supported"))
        }
    }

    /// Writes one whole guest cluster.
    fn write_cluster(&mut self, vcluster: u64, data: &[u8]) -> Result<(), String> {
        let n = self.l2_entries();
        let (l1i, l2i) = ((vcluster / n) as usize, (vcluster % n) as usize);
        if l1i >= self.l1.len() {
            return Err("write past the end of the hard disk image".into());
        }
        let mut l2_off = self.l1[l1i] & L2_OFFSET_MASK;
        if l2_off == 0 {
            l2_off = self.alloc(&vec![0u8; self.cs() as usize])?;
            self.l1[l1i] = l2_off | QCOW_OFLAG_COPIED;
            let pos = self.l1_off + l1i as u64 * 8;
            let v = self.l1[l1i];
            self.pwrite(pos, &v.to_be_bytes())?;
            self.l2_cache.insert(l2_off, vec![0; n as usize]);
        }
        let e = self.l2(l2_off)?[l2i];
        let host = e & L2_OFFSET_MASK;
        if e & QCOW_OFLAG_COMPRESSED == 0 && host != 0 && e & QCOW_OFLAG_COPIED != 0 {
            return self.pwrite(host, data);
        }
        // not allocated, compressed, a zero cluster or shared: a fresh cluster (an old
        // compressed one stays as leaked space, which qemu tolerates)
        let new = self.alloc(data)?;
        let v = new | QCOW_OFLAG_COPIED;
        self.l2(l2_off)?[l2i] = v;
        self.pwrite(l2_off + l2i as u64 * 8, &v.to_be_bytes())
    }

    fn read_at(&mut self, off: u64, buf: &mut [u8]) -> Result<(), String> {
        let cs = self.cs();
        let mut done = 0usize;
        while done < buf.len() {
            let pos = off + done as u64;
            let (vc, within) = (pos / cs, (pos % cs) as usize);
            let n = (cs as usize - within).min(buf.len() - done);
            let c = self.read_cluster(vc)?;
            buf[done..done + n].copy_from_slice(&c[within..within + n]);
            done += n;
        }
        Ok(())
    }

    fn write_at(&mut self, off: u64, buf: &[u8]) -> Result<(), String> {
        if off + buf.len() as u64 > self.size {
            return Err("write past the end of the hard disk".into());
        }
        let cs = self.cs();
        let mut done = 0usize;
        while done < buf.len() {
            let pos = off + done as u64;
            let (vc, within) = (pos / cs, (pos % cs) as usize);
            let n = (cs as usize - within).min(buf.len() - done);
            let mut c = if n == cs as usize { vec![0u8; n] } else { self.read_cluster(vc)? };
            c[within..within + n].copy_from_slice(&buf[done..done + n]);
            self.write_cluster(vc, &c)?;
            done += n;
        }
        Ok(())
    }
}

// ---- FATX ----

const E_OFFSET: u64 = 0xabe8_0000;
const E_SIZE: u64 = 0x1_312d_6000;
const ATTR_DIR: u8 = 0x10;

struct Fatx {
    q: Qcow,
    bpc: u64,
    fat_off: u64,
    fat32: bool,
    cluster_off: u64,
    num_clusters: u32,
    root: u32,
    /// the FAT, read once, written back entry by entry
    fat: Vec<u32>,
}

#[derive(Clone)]
struct Dirent {
    /// byte position of the entry on the disk
    pos: u64,
    name: String,
    attr: u8,
    first: u32,
    size: u32,
}

fn fatx_now() -> (u16, u16) {
    let t = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0) as i64;
    let (days, secs) = (t.div_euclid(86400), t.rem_euclid(86400));
    // civil from days (Howard Hinnant)
    let z = days + 719468;
    let era = z.div_euclid(146097);
    let doe = z - era * 146097;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = yoe + era * 400 + if m <= 2 { 1 } else { 0 };
    let date = (d as u16 & 0x1f) | ((m as u16 & 0xf) << 5) | ((((y - 2000).clamp(0, 127)) as u16) << 9);
    let (h, mi, s) = (secs / 3600, secs / 60 % 60, secs % 60);
    let time = ((h as u16 & 0x1f) << 11) | ((mi as u16 & 0x3f) << 5) | ((s / 2) as u16 & 0x1f);
    (time, date)
}

impl Fatx {
    fn open(path: &Path) -> Result<Fatx, String> {
        let mut q = Qcow::open(path)?;
        let mut sb = [0u8; 16];
        q.read_at(E_OFFSET, &mut sb)?;
        if &sb[..4] != b"FATX" {
            return Err("the Xbox hard disk's E: partition isn't formatted".into());
        }
        let spc = u32::from_le_bytes(sb[8..12].try_into().unwrap()) as u64;
        let root = u32::from_le_bytes(sb[12..16].try_into().unwrap());
        let bpc = spc * 512;
        if bpc == 0 {
            return Err("bad FATX cluster size".into());
        }
        let mut entries = E_SIZE / bpc + 1;
        let fat32 = entries >= 0xfff0;
        let mut fat_size = entries * if fat32 { 4 } else { 2 };
        fat_size = fat_size.div_ceil(4096) * 4096;
        let fat_off = E_OFFSET + 4096;
        let cluster_off = fat_off + fat_size;
        let num_clusters = ((E_SIZE - fat_size - 4096) / bpc + 1) as u32;
        entries = num_clusters as u64;
        let mut raw = vec![0u8; (entries * if fat32 { 4 } else { 2 }) as usize];
        q.read_at(fat_off, &mut raw)?;
        let fat = if fat32 {
            raw.chunks(4).map(|c| u32::from_le_bytes(c.try_into().unwrap())).collect()
        } else {
            raw.chunks(2)
                .map(|c| {
                    let v = u16::from_le_bytes(c.try_into().unwrap()) as u32;
                    if v >= 0xfff0 { v | 0xffff_0000 } else { v }
                })
                .collect()
        };
        Ok(Fatx { q, bpc, fat_off, fat32, cluster_off, num_clusters, root, fat })
    }

    fn coff(&self, c: u32) -> u64 {
        self.cluster_off + (c as u64 - 1) * self.bpc
    }

    fn chain(&self, first: u32) -> Vec<u32> {
        let mut out = Vec::new();
        let mut c = first;
        while c >= 1 && c < self.num_clusters && out.len() < self.num_clusters as usize {
            out.push(c);
            let n = self.fat[c as usize];
            if n >= 0xffff_fff0 || n == 0 {
                break;
            }
            c = n;
        }
        out
    }

    fn set_fat(&mut self, c: u32, v: u32) -> Result<(), String> {
        self.fat[c as usize] = v;
        if self.fat32 {
            self.q.write_at(self.fat_off + c as u64 * 4, &v.to_le_bytes())
        } else {
            self.q.write_at(self.fat_off + c as u64 * 2, &(v as u16).to_le_bytes())
        }
    }

    /// `n` free clusters chained together (the last one ends the chain).
    fn alloc(&mut self, n: usize) -> Result<Vec<u32>, String> {
        let mut got = Vec::with_capacity(n);
        let mut c = 1u32;
        while got.len() < n {
            c += 1;
            if c >= self.num_clusters {
                return Err("the Xbox hard disk is full".into());
            }
            if self.fat[c as usize] == 0 && c != self.root {
                got.push(c);
            }
        }
        for i in 0..got.len() {
            let next = got.get(i + 1).copied().unwrap_or(0xffff_ffff);
            self.set_fat(got[i], next)?;
        }
        Ok(got)
    }

    fn free_chain(&mut self, first: u32) -> Result<(), String> {
        for c in self.chain(first) {
            self.set_fat(c, 0)?;
        }
        Ok(())
    }

    fn entries(&mut self, dir_first: u32) -> Result<Vec<Dirent>, String> {
        let mut out = Vec::new();
        for c in self.chain(dir_first) {
            let base = self.coff(c);
            let mut b = vec![0u8; self.bpc as usize];
            self.q.read_at(base, &mut b)?;
            for (i, e) in b.chunks(64).enumerate() {
                let len = e[0];
                if len == 0x00 || len == 0xff {
                    return Ok(out);
                }
                if len == 0xe5 || len as usize > 42 {
                    continue;
                }
                out.push(Dirent {
                    pos: base + i as u64 * 64,
                    name: String::from_utf8_lossy(&e[2..2 + len as usize]).to_string(),
                    attr: e[1],
                    first: u32::from_le_bytes(e[44..48].try_into().unwrap()),
                    size: u32::from_le_bytes(e[48..52].try_into().unwrap()),
                });
            }
        }
        Ok(out)
    }

    fn find(&mut self, dir_first: u32, name: &str) -> Result<Option<Dirent>, String> {
        Ok(self.entries(dir_first)?.into_iter().find(|e| e.name.eq_ignore_ascii_case(name)))
    }

    fn read_file(&mut self, e: &Dirent) -> Result<Vec<u8>, String> {
        let mut out = Vec::with_capacity(e.size as usize);
        for c in self.chain(e.first) {
            if out.len() >= e.size as usize {
                break;
            }
            let mut b = vec![0u8; self.bpc as usize];
            self.q.read_at(self.coff(c), &mut b)?;
            out.extend_from_slice(&b);
        }
        out.truncate(e.size as usize);
        Ok(out)
    }

    /// Copies a FATX folder into a real one.
    fn export(&mut self, dir_first: u32, to: &Path) -> Result<(), String> {
        std::fs::create_dir_all(to).map_err(|e| e.to_string())?;
        for e in self.entries(dir_first)? {
            if e.name.contains(['/', '\\']) || e.name == ".." || e.name == "." {
                continue;
            }
            let p = to.join(&e.name);
            if e.attr & ATTR_DIR != 0 {
                self.export(e.first, &p)?;
            } else {
                let data = self.read_file(&e)?;
                std::fs::write(&p, data).map_err(|e| e.to_string())?;
            }
        }
        Ok(())
    }

    fn remove_tree(&mut self, e: &Dirent) -> Result<(), String> {
        if e.attr & ATTR_DIR != 0 {
            for c in self.entries(e.first)? {
                self.remove_tree(&c)?;
            }
        }
        if e.first != 0 {
            self.free_chain(e.first)?;
        }
        self.q.write_at(e.pos, &[0xe5])
    }

    /// A free 64-byte slot in a folder (growing it by a cluster when it's full).
    fn free_slot(&mut self, dir_first: u32) -> Result<u64, String> {
        let chain = self.chain(dir_first);
        for &c in &chain {
            let base = self.coff(c);
            let mut b = vec![0u8; self.bpc as usize];
            self.q.read_at(base, &mut b)?;
            for (i, e) in b.chunks(64).enumerate() {
                if e[0] == 0xe5 || e[0] == 0x00 || e[0] == 0xff {
                    return Ok(base + i as u64 * 64);
                }
            }
        }
        let new = self.alloc(1)?[0];
        self.q.write_at(self.coff(new), &vec![0xffu8; self.bpc as usize])?;
        self.set_fat(*chain.last().ok_or("bad folder")?, new)?;
        Ok(self.coff(new))
    }

    fn add_entry(&mut self, dir_first: u32, name: &str, attr: u8, first: u32, size: u32) -> Result<(), String> {
        let n = name.as_bytes();
        if n.is_empty() || n.len() > 42 {
            return Err(format!("the name {name} doesn't fit on the Xbox disk"));
        }
        let slot = self.free_slot(dir_first)?;
        let mut e = [0xffu8; 64];
        e[0] = n.len() as u8;
        e[1] = attr;
        e[2..2 + n.len()].copy_from_slice(n);
        e[44..48].copy_from_slice(&first.to_le_bytes());
        e[48..52].copy_from_slice(&size.to_le_bytes());
        let (t, d) = fatx_now();
        for k in 0..3 {
            e[52 + k * 4..54 + k * 4].copy_from_slice(&t.to_le_bytes());
            e[54 + k * 4..56 + k * 4].copy_from_slice(&d.to_le_bytes());
        }
        self.q.write_at(slot, &e)
    }

    fn mkdir(&mut self, parent: u32, name: &str) -> Result<u32, String> {
        if let Some(e) = self.find(parent, name)? {
            if e.attr & ATTR_DIR != 0 {
                return Ok(e.first);
            }
            self.remove_tree(&e)?;
        }
        let c = self.alloc(1)?[0];
        self.q.write_at(self.coff(c), &vec![0xffu8; self.bpc as usize])?;
        self.add_entry(parent, name, ATTR_DIR, c, 0)?;
        Ok(c)
    }

    /// Copies a real folder into a FATX folder.
    fn import(&mut self, from: &Path, dir_first: u32) -> Result<(), String> {
        let mut items: Vec<_> = std::fs::read_dir(from).map_err(|e| e.to_string())?.flatten().collect();
        items.sort_by_key(|e| e.file_name());
        for it in items {
            let name = it.file_name().to_string_lossy().to_string();
            let md = it.metadata().map_err(|e| e.to_string())?;
            if md.is_dir() {
                let d = self.mkdir(dir_first, &name)?;
                self.import(&it.path(), d)?;
            } else {
                let data = std::fs::read(it.path()).map_err(|e| e.to_string())?;
                if data.len() > u32::MAX as usize {
                    return Err("save file too large".into());
                }
                let first = if data.is_empty() {
                    0
                } else {
                    let cl = self.alloc(data.len().div_ceil(self.bpc as usize))?;
                    for (i, c) in cl.iter().enumerate() {
                        let mut b = data[i * self.bpc as usize..].iter().take(self.bpc as usize).copied().collect::<Vec<_>>();
                        b.resize(self.bpc as usize, 0);
                        self.q.write_at(self.coff(*c), &b)?;
                    }
                    cl[0]
                };
                self.add_entry(dir_first, &name, 0, first, data.len() as u32)?;
            }
        }
        Ok(())
    }

    fn udata(&mut self, create: bool) -> Result<Option<u32>, String> {
        match self.find(self.root, "UDATA")? {
            Some(e) if e.attr & ATTR_DIR != 0 => Ok(Some(e.first)),
            _ if create => {
                let r = self.root;
                Ok(Some(self.mkdir(r, "UDATA")?))
            }
            _ => Ok(None),
        }
    }
}

/// Copies every title's save folder (E:\UDATA\<title>) out of the image into `to/<title>`,
/// replacing what `to` held.
pub fn export_saves(image: &Path, to: &Path) -> Result<(), String> {
    let _ = std::fs::remove_dir_all(to);
    std::fs::create_dir_all(to).map_err(|e| e.to_string())?;
    let mut fs = Fatx::open(image)?;
    let Some(u) = fs.udata(false)? else { return Ok(()) };
    for e in fs.entries(u)? {
        if e.attr & ATTR_DIR != 0 && !e.name.contains(['/', '\\', '.']) {
            fs.export(e.first, &to.join(&e.name))?;
        }
    }
    Ok(())
}

/// Puts the titles' save folders from `from/<title>` into the image (each replaces the
/// title's folder there).
pub fn import_saves(image: &Path, from: &Path, titles: &std::collections::BTreeSet<String>) -> Result<(), String> {
    let mut fs = Fatx::open(image)?;
    let u = fs.udata(true)?.unwrap();
    for t in titles {
        if t.contains(['/', '\\', '.']) {
            continue;
        }
        if let Some(e) = fs.find(u, t)? {
            fs.remove_tree(&e)?;
        }
        let src = from.join(t);
        if src.is_dir() {
            let d = fs.mkdir(u, t)?;
            fs.import(&src, d)?;
        }
    }
    fs.q.f.sync_all().map_err(|e| e.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Needs xemu's blank disk (or a played one) at RCADE_TEST_XBOX_HDD: copies it, writes a
    /// save in, reads it back, and checks other titles' saves are untouched.
    #[test]
    #[ignore]
    fn roundtrip_on_real_image() {
        let src = std::env::var("RCADE_TEST_XBOX_HDD").expect("RCADE_TEST_XBOX_HDD");
        let t = std::env::temp_dir().join(format!("rcade-xbox-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&t);
        std::fs::create_dir_all(&t).unwrap();
        let img = t.join("hdd.qcow2");
        std::fs::copy(&src, &img).unwrap();
        let before = t.join("before");
        export_saves(&img, &before).unwrap();
        let had: Vec<_> = std::fs::read_dir(&before).unwrap().flatten().map(|e| e.file_name()).collect();
        println!("titles before: {had:?}");
        // a save with a big file (several clusters) and a nested folder
        let mine = t.join("mine/ABCD0001");
        std::fs::create_dir_all(mine.join("0123456789AB")).unwrap();
        std::fs::write(mine.join("TitleMeta.xbx"), b"\xff\xfeT\0i\0").unwrap();
        let big: Vec<u8> = (0..100_000u32).map(|i| (i * 7 % 251) as u8).collect();
        std::fs::write(mine.join("0123456789AB/SaveData.dat"), &big).unwrap();
        std::fs::write(mine.join("0123456789AB/empty"), b"").unwrap();
        let titles: std::collections::BTreeSet<String> = ["ABCD0001".to_string()].into();
        import_saves(&img, &t.join("mine"), &titles).unwrap();
        // and again (replacing it) with a smaller file
        std::fs::write(mine.join("0123456789AB/SaveData.dat"), &big[..5000]).unwrap();
        import_saves(&img, &t.join("mine"), &titles).unwrap();
        let after = t.join("after");
        export_saves(&img, &after).unwrap();
        assert_eq!(std::fs::read(after.join("ABCD0001/0123456789AB/SaveData.dat")).unwrap(), &big[..5000]);
        assert_eq!(std::fs::read(after.join("ABCD0001/TitleMeta.xbx")).unwrap(), b"\xff\xfeT\0i\0");
        assert_eq!(std::fs::read(after.join("ABCD0001/0123456789AB/empty")).unwrap().len(), 0);
        for h in had {
            let a = crate::foldersave::digest(&before, &[h.to_string_lossy().to_string()].into());
            let b = crate::foldersave::digest(&after, &[h.to_string_lossy().to_string()].into());
            assert_eq!(a, b, "{h:?} changed");
        }
        println!("ok: {}", img.display());
    }
}
