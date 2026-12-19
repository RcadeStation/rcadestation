# Sound Test ripper (prototype)

Rips a game's soundtrack as chip instructions (VGM), not audio, from the user's own ROM.

How it works (Out Run, Sega arcade):
1. Stock MAME (0.289) runs the game headless (`-video none -sound none -nothrottle`) with
   `backend/app/ripper/rip_segaorun.lua` as `-autoboot_script`.
2. The script holds the main CPU in reset (mapper register `0xFFFF05 = 3`) so the game stops
   sending sound traffic, feeds the watchdog (`0x140060`), and sends one sound command
   (`RIP_CMD`) through the mapper (`0xFFFF07`).
3. Write taps on the sound CPU log every YM2151 / SegaPCM register write with its exact time.
   The PCM sample ROM is dumped next to the log for the VGM's data block.
4. Running every command 0x00-0xFF for 12 s (8 at a time, ~45 s total) shows which play music.
5. `backend/app/ripper/build_vgm.py LOG OUT.vgz TITLE` cuts the song at its first note, restores the chip state
   from before it, finds the loop (the point after which the writes repeat exactly) and writes
   a tagged .vgz.

Out Run result (2026-12-17), against the vgmrips pack (Valley Bell, v4.00):
| cmd | song | ours | vgmrips |
|---|---|---|---|
| 0x85 | Magical Sound Shower | loop 61.4 s | loop 1:01 |
| 0x81 | Passing Breeze | 5:19.7, loop 30.7 s | 5:20, loop 0:31 |
| 0x82 | Splash Wave | 5:41.4, loop 6.1 s | 5:41, loop 0:06 |
| 0xA5 | Last Wave | 80.5 s, no loop | 1:33, no loop |
Rendered through Sound Test's engine all four match the pack (spectrum correlation 1.00,
same loudness). Song names are not in the ROM; they were matched by length here.

Run (env): `RIP_CMD=81 RIP_OUT=r81.log RIP_MAX=600 mame outrun -noplugins -video none -sound none
-nothrottle -skip_gameinfo -seconds_to_run 700 -autoboot_script rip_segaorun.lua`

## SNK Neo-Geo (profile `neogeo`, `rip_neogeo.lua`)

Every game of MAME's `snk/neogeo.cpp` (99 in our library); needs `neogeo.zip` in the server's BIOS folder.
Z80 + YM2610: the log has port 0 (`A`: FM 1-2, SSG, ADPCM-B) and port 1 (`B`: FM 3-4, ADPCM-A) writes.

1. The game boots and sets its sound driver up itself (BIOS 01/03, the Neo-Geo logo tune 02, then the
   driver's own init codes, e.g. 04 or 07). Its first command from 0x10 up is its first real sound: a
   write tap swaps it and parks the 68000 on the spot (`BRA.S *` in work RAM, interrupts off, watchdog fed).
2. Drivers differ in what they need then. SNK's (KOF98, Garou, Puzzle Bobble, Samurai Shodown II) want their
   init code again, Metal Slug's wants a reset (03; its 04 mutes it). A calibration runs 0x20-0x2F both
   ways and keeps the one that plays.
3. Sweep 0x02 + 0x10-0xFF. Songs = the first block of neighbouring commands that play (gaps of up to 4),
   without exact copies and without the logo tune. Above the songs, unused commands of some drivers
   (Metal Slug's) play leftover data, so "still playing after 12 s" isn't enough here.
4. Loops: these drivers are paced by the YM2610 timer and jitter a little (notes on one tick in varying
   order, now and then a tick late), so the exact-write loop finder rarely works. `find_loop_notes`
   matches notes in time instead: FM by channel + nearest semitone (vibratos run free) + operator levels,
   ADPCM-A by sample (Metal Slug hands its channels out in turn), ADPCM-B by sample + pitch + level.
   Candidate periods come from how far apart runs of three chords recur. The loop starts where the slow
   settings (levels, pans, LFO) and the key-on-less parts (SSG, ADPCM-B pitch moves) also repeat, on a
   chord that comes back whole on the usual period.
5. The VGM carries only the ADPCM sample ranges the song plays (data blocks 0x82/0x83); timer writes
   are dropped (0x27 kept only when its FM3 mode bits change).

Checked against MAME's own audio (`-wavwrite`), rendered through Sound Test's engine: KOF98 0x23 and
Metal Slug 0x21/22/24/26 match (envelope 0.99-1.00, spectrum 0.999) and stay in step across the loop
seam (lag 0 ms; 0.86-0.98 after it, about as much as two passes in MAME differ from each other).
Each MAME run gets its own blank nvram/cfg folder: runs go in parallel, and Neo-Geo backup RAM saved by
one changes how the next boots.

## Capcom CPS1 (profile `cps1`, `rip_cps1.lua`)

Games of MAME's `capcom/cps1.cpp` with a YM2151 + OKI6295 (24 in our library); the QSound boards
(Cadillacs and Dinosaurs, Punisher, Warriors of Fate, Slam Masters, Muscle Bomber Duo) are left out by
their chip list (`mame -listxml`). Z80 at 0xF000/1 (YM2151), 0xF002 (OKI6295), 0xF006 (OKI pin 7).

1. Two drivers. The first: the 68000 writes a code to 0x800180 and FF ("no command") a frame later; F0
   stops everything. The later one (Mega Man, `RIP_MODE=2`): the code at 0x800180 with 0 (music) at
   0x800188, then 0 / FFFF; F0F0 at 0x800188 stops. The ripper parks the 68000 at 3 s, stops, goes idle,
   sends the command. Calibration tries 00-0F and 40-4F both ways and takes the *first* way that plays
   (the later driver's idle writes 0, which the first driver plays as song 00, so it "plays" anything).
2. Sweep 00-EF. Music = commands with YM2151 notes (commands with only OKI samples are voices or
   crowds); every block of 2+ neighbouring commands, without exact copies (the codes are mirrored, e.g.
   Final Fight 40-5F = A0-BF). Street Fighter II has a second block, 79-84 (likely the fast versions).
3. `vgm_cps1`: YM2151 + the whole OKI ROM (256 KB, data block 0x8B), VGM 1.61, OKI clock 1 MHz with pin 7
   high. Loops by `find_loop_notes` (YM2151 channel + pitch + levels; OKI phrase + volume, any voice),
   anchored on an OKI phrase's first byte so a loop never splits its two bytes. Then:
   - a channel keyed over 10 times a second is a noise effect with random pitch and levels (SF2's Sagat
     and Guile stages): matched by its channel alone;
   - no loop: loop on the tune channels alone (more than 4 different notes), at least 30 s round; drum
     channels can loop on a length of their own (Strider 03: 10.469 s of drums under a 105.027 s tune)
     and then repeat one take of themselves. Strider 03's tune is a 1.46 s figure, so it stays a 180 s
     excerpt, as does 1941's 58 (75% at best at any period).
   - `find_loop_notes` (shared with Neo-Geo, which is unchanged on its test songs) also tries each
     candidate period halved down to sixthed, and prefers the single round when a loop is the song two
     or three times round (a 600 s capture of Final Fight 40 otherwise came out at 103.8 s, not 34.6 s).

Dry runs: SF2 46 songs (5.2 min), Final Fight 22, Ghouls'n Ghosts 25, Strider 23, 1941 26, Mega Man 31
(second driver). Checked against libvgm (vgm2wav) and MAME: our render and libvgm's agree through the loops (0.99+);
MAME's own passes differ from each other at 0.5-0.9 (free-running LFO and OKI timing), so the seam can't
match MAME more closely than that. This showed the engine's OKI6295 was stepped at ~88 kHz and held each
7.5 kHz sample (hiss above 4 kHz, +5-12 dB): it now runs at the chip's own rate and is interpolated.

## Sega System 16B (profile `segas16b`, `rip_segas16b.lua`)

Games of MAME's `sega/segas16b.cpp` with a YM2151 + uPD7759 (9 in our library: Golden Axe, Altered
Beast, Alien Syndrome, Wonder Boy III, Dynamite Dux, ESWAT, Aurail, Riot City, Cotton). Z80 io: 00/01
YM2151, 40 uPD7759 control (bit 7 START, bit 6 /RESET, low bits the Z80's ROM bank), 80 uPD7759 data,
C0 the command latch (each mirrored over 64).

1. The 68000 sends commands through the 315-5195 mapper, which a script can't reach. Instead the
   sound CPU's read of the latch is answered with our command: from the game's first command once
   the sound has been quiet for a second (Alien Syndrome's power-on jingle would play on under ours;
   commands then come 9-23 s in, so a run boots up to 120 s), and on every read after (a latch holds
   its value). The 68000 is parked at the swap.
2. Sweep 00-FF; each driver has its own codes (Golden Axe C0-CC, Altered Beast 90-97).
3. `vgm_s16b` (shares `_vgm_opm` with CPS1): the uPD7759 runs in slave mode, the Z80 feeding it one byte
   per request, so the samples travel in the log as writes (VGM B6 02 dd; clock 640 kHz with bit 31 =
   slave), no ROM block. Its notes: START with /RESET high, known by the sample's first 4 bytes.

Loop finding, added here (shared, Neo-Geo and CPS1 test songs unchanged):
- candidate periods are the median of the measured gaps, not the 10 ms bin;
- a period that half matches is re-centred on the notes it matched and tried again;
- a loop's multiples: the single round, unless a longer one leaves <=0.1% of notes unmatched where the
  single one leaves 5x more (Golden Axe C5: a 4.29 s bar with a fill every sixth, 25.76 s);
- a channel that wanders (Golden Axe C7: channel 5 loops every 18.72 s, the rest every 18.78 s, so on
  the board they slide apart): each channel's own period, loop on the largest group that agree
  (half the notes, at least 30 s round), the wanderer repeats its take;
- seam fallback: a whole chord as near the period as alternating rounds allow.

Checked: Golden Axe C0 and Altered Beast 90 against MAME's audio, envelope 0.97-0.99 through the seams.
