// Facts and a short history for each system's library banner.
// Specs are the commonly cited figures; dates are first release (region noted).

export const SYSTEM_INFO = {
  nes: {
    released: "1983 (JP) · 1985 (NA)", generation: "3rd generation", sold: "61.9 million",
    cpu: "Ricoh 2A03 (6502) @ 1.79 MHz", ram: "2 KB + 2 KB video", res: "256 × 240", colors: "25 on screen of 54", media: "Cartridge",
    history: "Launched in Japan as the Famicom, the NES arrived in North America after the 1983 crash and almost single-handedly revived home gaming. Its strict licensing and its 'Seal of Quality' set the template for the console business, and it introduced Mario, Zelda and Metroid.",
  },
  famicom: {
    released: "1983 (JP)", generation: "3rd generation", sold: "19.35 million (Japan)",
    cpu: "Ricoh 2A03 (6502) @ 1.79 MHz", ram: "2 KB + 2 KB video", res: "256 × 240", colors: "25 on screen of 54", media: "Cartridge",
    history: "Nintendo's Family Computer, the red and white console that became the NES abroad. Its two controllers were wired to the console, the second with a microphone, and its cartridges could carry extra sound chips that the NES couldn't play. Super Mario Bros., Dragon Quest and Final Fantasy all started on it.",
  },
  fds: {
    released: "1986 (JP)", generation: "3rd generation", sold: "4.4 million",
    cpu: "Ricoh 2A03 @ 1.79 MHz (via Famicom)", ram: "32 KB program RAM", res: "256 × 240", colors: "25 on screen of 54", media: "Quick Disk (112 KB)",
    history: "A disk drive add-on for the Famicom. Its rewritable disks were cheaper than cartridges and could save progress, and game kiosks in stores let players rewrite them with new titles. The Legend of Zelda and Metroid both debuted on it.",
  },
  snes: {
    released: "1990 (JP) · 1991 (NA)", generation: "4th generation", sold: "49.1 million",
    cpu: "Ricoh 5A22 (65C816) @ 3.58 MHz", ram: "128 KB + 64 KB video", res: "256 × 224 (up to 512 × 448)", colors: "256 on screen of 32,768", media: "Cartridge",
    history: "Nintendo's 16-bit answer to the Genesis brought Mode 7 scaling, a Sony-designed sound chip, and enhancement chips like the Super FX. Many consider its library, from Super Metroid to Chrono Trigger, among the best ever made.",
  },
  sfc: {
    released: "1990 (JP)", generation: "4th generation", sold: "17.17 million (Japan)",
    cpu: "Ricoh 5A22 (65C816) @ 3.58 MHz", ram: "128 KB + 64 KB video", res: "256 × 224 (up to 512 × 448)", colors: "256 on screen of 32,768", media: "Cartridge",
    history: "The SNES's Japanese original, with a rounder case and red, yellow, green and blue face buttons. It was the best-selling console of its generation in Japan, and many of its games, among them Dragon Quest V and Seiken Densetsu 3, weren't released in English at the time.",
  },
  n64: {
    released: "1996", generation: "5th generation", sold: "32.9 million",
    cpu: "NEC VR4300 @ 93.75 MHz", ram: "4 MB RDRAM (8 MB with Expansion Pak)", res: "320 × 240 to 640 × 480", colors: "16.8 million", media: "Cartridge",
    history: "Built with Silicon Graphics, the Nintendo 64 stayed with cartridges while rivals moved to CD. Its analog stick and four controller ports defined 3D platforming with Super Mario 64 and couch multiplayer with GoldenEye 007.",
  },
  gb: {
    released: "1989", generation: "4th generation", sold: "118.7 million (with Color)",
    cpu: "Sharp LR35902 @ 4.19 MHz", ram: "8 KB + 8 KB video", res: "160 × 144", colors: "4 shades of green", media: "Cartridge",
    history: "Gunpei Yokoi's 'lateral thinking with withered technology': a modest screen, but huge battery life and Tetris in the box. It outlasted every technically superior rival and launched Pokémon into a worldwide phenomenon.",
  },
  gbc: {
    released: "1998", generation: "5th generation", sold: "118.7 million (with Game Boy)",
    cpu: "Sharp LR35902 @ 8.39 MHz", ram: "32 KB + 16 KB video", res: "160 × 144", colors: "56 on screen of 32,768", media: "Cartridge",
    history: "Color, a faster CPU and full backward compatibility kept the Game Boy line on top for another generation. It added an infrared port and got Pokémon Gold and Silver plus a run of excellent Zelda titles.",
  },
  gba: {
    released: "2001", generation: "6th generation", sold: "81.5 million",
    cpu: "ARM7TDMI @ 16.78 MHz", ram: "32 KB + 256 KB + 96 KB video", res: "240 × 160", colors: "512 on screen of 32,768", media: "Cartridge",
    history: "A 32-bit handheld that played like a pocket SNES, with a wider screen and shoulder buttons. It was home to a golden age of 2D games: Metroid Fusion, Advance Wars, Castlevania's Aria of Sorrow and many SNES ports.",
  },
  nds: {
    released: "2004", generation: "7th generation", sold: "154 million",
    cpu: "ARM946E-S @ 67 MHz + ARM7 @ 33 MHz", ram: "4 MB", res: "2 × 256 × 192", colors: "262,144", media: "Game Card",
    history: "Two screens, a touchscreen and a microphone made the DS Nintendo's most experimental handheld. It reached far beyond traditional players with Brain Age and Nintendogs, and became one of the best-selling consoles of all time.",
  },
  vb: {
    released: "1995", generation: "5th generation", sold: "770,000",
    cpu: "NEC V810 @ 20 MHz", ram: "64 KB + 128 KB video", res: "384 × 224 per eye", colors: "Red monochrome (4 shades)", media: "Cartridge",
    history: "Gunpei Yokoi's stereoscopic 3D tabletop 'portable' used oscillating mirrors and red LEDs to create true depth. It was discontinued within a year, which makes its 22-game library a curiosity, and it has a devoted following today.",
  },
  sg1000: {
    released: "1983 (JP)", generation: "3rd generation", sold: "~160,000",
    cpu: "Zilog Z80 @ 3.58 MHz", ram: "1 KB + 16 KB video", res: "256 × 192", colors: "16", media: "Cartridge / card",
    history: "Sega's first home console launched in Japan on the very same day as Nintendo's Famicom. It was outsold, but it began Sega's hardware line and led directly to the Mark III and the Master System.",
  },
  sms: {
    released: "1985 (JP) · 1986 (NA)", generation: "3rd generation", sold: "10–13 million",
    cpu: "Zilog Z80 @ 3.58 MHz", ram: "8 KB + 16 KB video", res: "256 × 192", colors: "32 on screen of 64", media: "Cartridge / card",
    history: "Technically stronger than the NES, the Master System struggled in Japan and North America but was a huge success in Europe and Brazil, where it was sold for decades. Alex Kidd and Phantasy Star started here.",
  },
  mark3: {
    released: "1985 (JP)", generation: "3rd generation",
    cpu: "Zilog Z80 @ 3.58 MHz", ram: "8 KB + 16 KB video", res: "256 × 192", colors: "32 on screen of 64", media: "Cartridge / card",
    history: "Sega's third console, which went abroad as the Master System. Its FM Sound Unit add-on, a Yamaha YM2413, gave games that support it richer music; the Japanese Master System of 1987 had it built in, the western one never did.",
  },
  md: {
    released: "1988 (JP) · 1989 (NA)", generation: "4th generation", sold: "30.75 million",
    cpu: "Motorola 68000 @ 7.67 MHz + Z80", ram: "64 KB + 64 KB video", res: "320 × 224", colors: "61 on screen of 512", media: "Cartridge",
    history: "The Genesis (the Mega Drive in Japan and Europe) took on Nintendo with arcade ports, sports games and a 'Genesis does what Nintendon't' attitude. Sonic the Hedgehog made Sega a household name, and the console war it started still shapes gaming today.",
  },
  megadrive: {
    released: "1988 (JP)", generation: "4th generation", sold: "3.58 million (Japan)",
    cpu: "Motorola 68000 @ 7.67 MHz + Z80", ram: "64 KB + 64 KB video", res: "320 × 224", colors: "61 on screen of 512", media: "Cartridge",
    history: "Sega's 16-bit console reached Japan two years before the Super Famicom, yet came third there, behind it and the PC Engine. Some of its Japanese games never left: the original Puyo Puyo reached the West only reworked as Dr. Robotnik's Mean Bean Machine.",
  },
  gg: {
    released: "1990 (JP) · 1991 (NA)", generation: "4th generation", sold: "10.6 million",
    cpu: "Zilog Z80 @ 3.58 MHz", ram: "8 KB + 16 KB video", res: "160 × 144", colors: "32 on screen of 4,096", media: "Cartridge",
    history: "A full-color, backlit answer to the Game Boy, essentially a portable Master System. It burned through six AA batteries in a few hours, but its screen and library made it the Game Boy's strongest challenger of the era.",
  },
  segacd: {
    released: "1991 (JP) · 1992 (NA)", generation: "4th generation", sold: "2.24 million",
    cpu: "Motorola 68000 @ 12.5 MHz (add-on)", ram: "768 KB", res: "320 × 224", colors: "64 on screen of 512", media: "CD-ROM",
    history: "A CD-ROM add-on for the Genesis with its own faster CPU and scaling hardware. Remembered for full-motion video experiments like Night Trap, it also hosts Sonic CD, Lunar and Snatcher with CD-quality soundtracks.",
  },
  megacd: {
    released: "1991 (JP)", generation: "4th generation",
    cpu: "Motorola 68000 @ 12.5 MHz (add-on)", ram: "768 KB", res: "320 × 224", colors: "64 on screen of 512", media: "CD-ROM",
    history: "The Mega Drive's CD-ROM add-on, out in Japan a year before the Sega CD, with its own faster CPU and scaling hardware. Lunar: The Silver Star started here in 1992. Japanese discs start only on a Japanese unit, so its games need the Japanese BIOS.",
  },
  "32x": {
    released: "1994", generation: "5th generation", sold: "665,000",
    cpu: "2 × Hitachi SH-2 @ 23 MHz", ram: "256 KB + 256 KB video", res: "320 × 240", colors: "32,768", media: "Cartridge",
    history: "A mushroom-shaped add-on meant to bridge the Genesis to the next generation. It arrived just months before the Saturn and split Sega's audience, but games like Virtua Racing Deluxe and Knuckles' Chaotix showed real promise.",
  },
  saturn: {
    released: "1994 (JP) · 1995 (NA)", generation: "5th generation", sold: "9.26 million",
    cpu: "2 × Hitachi SH-2 @ 28.6 MHz", ram: "2 MB + 1.5 MB video", res: "320 × 224 to 704 × 512", colors: "16.8 million", media: "CD-ROM",
    history: "A twin-CPU powerhouse for 2D and arcade-perfect ports, the Saturn struggled in the West after a surprise early launch but thrived in Japan. Its library of shoot-'em-ups, fighters and Panzer Dragoon is beloved by collectors.",
  },
  psx: {
    released: "1994 (JP) · 1995 (NA)", generation: "5th generation", sold: "102.5 million",
    cpu: "MIPS R3000A @ 33.87 MHz", ram: "2 MB + 1 MB video", res: "256 × 224 to 640 × 480", colors: "16.8 million", media: "CD-ROM",
    history: "Born from a failed Nintendo partnership, Sony's first console made 3D, CD-quality audio and cinematic games mainstream. It was the first console to sell over 100 million units and gave the world Final Fantasy VII, Metal Gear Solid and Crash.",
  },
  psp: {
    released: "2004 (JP) · 2005 (NA)", generation: "7th generation", sold: "~80 million",
    cpu: "MIPS R4000 @ up to 333 MHz", ram: "32–64 MB", res: "480 × 272", colors: "16.8 million", media: "UMD disc",
    history: "Sony's first handheld delivered near-PS2 graphics on a gorgeous widescreen. Monster Hunter turned it into a phenomenon in Japan, and it doubled as a movie and music player years before smartphones.",
  },
  ps2: {
    released: "2000", generation: "6th generation", sold: "~160 million",
    cpu: "Emotion Engine @ 294.9 MHz", ram: "32 MB + 4 MB video", res: "Up to 1280 × 1024", colors: "16.8 million", media: "DVD / CD",
    history: "The best-selling console of all time, and a cheap DVD player as well. Its library of more than 4,000 games defined a generation.",
  },
  ps3: {
    released: "2006", generation: "7th generation", sold: "~87.4 million",
    cpu: "Cell Broadband Engine @ 3.2 GHz (1 PPE + 7 SPEs)", ram: "256 MB + 256 MB video", res: "Up to 1920 × 1080", colors: "16.8 million", media: "Blu-ray / DVD / CD",
    history: "Sony's Cell-powered giant launched expensive and hard to program for, then won players over with Uncharted, The Last of Us and Metal Gear Solid 4. It brought Blu-ray into living rooms and is still one of the hardest consoles to emulate.",
  },
  dc: {
    released: "1998 (JP) · 1999 (NA)", generation: "6th generation", sold: "9.13 million",
    cpu: "Hitachi SH-4 @ 200 MHz", ram: "16 MB + 8 MB video + 2 MB sound", res: "640 × 480", colors: "16.8 million", media: "GD-ROM",
    history: "Sega's last console was years ahead of its time: built-in online play, a memory card with its own screen, and arcade-perfect ports. Shenmue, Jet Set Radio and Soulcalibur made it a legend even after its short life.",
  },
  gc: {
    released: "2001", generation: "6th generation", sold: "21.74 million",
    cpu: "IBM Gekko PowerPC @ 486 MHz", ram: "24 MB + 16 MB auxiliary", res: "640 × 480", colors: "16.8 million", media: "8 cm mini DVD",
    history: "A compact cube with a handle, Nintendo's first disc console traded DVD movies for fast loading and strong hardware. Metroid Prime, Wind Waker, Melee and Pikmin made it a favorite of a generation.",
  },
  wii: {
    released: "2006", generation: "7th generation", sold: "101.63 million",
    cpu: "IBM Broadway PowerPC @ 729 MHz", ram: "88 MB", res: "640 × 480", colors: "16.8 million", media: "Wii Optical Disc",
    history: "Motion controls got grandparents bowling in living rooms around the world. Wii Sports, Mario Kart Wii and Super Mario Galaxy made it one of the best-selling consoles ever, and it plays GameCube discs too.",
  },
  wiiu: {
    released: "2012", generation: "8th generation", sold: "13.56 million",
    cpu: "IBM Espresso PowerPC (3 cores) @ 1.24 GHz", ram: "2 GB", res: "Up to 1920 × 1080", colors: "16.8 million", media: "Wii U Optical Disc",
    history: "A tablet controller with its own screen came years before the Switch. The Wii U sold poorly, but Splatoon, Super Mario Maker and Breath of the Wild started on it.",
  },
  xbox: {
    released: "2001", generation: "6th generation", sold: "~24 million",
    cpu: "Intel Pentium III @ 733 MHz", ram: "64 MB", res: "Up to 1920 × 1080", colors: "16.8 million", media: "DVD",
    history: "Microsoft's first console was practically a PC in a big black box, with a built-in hard drive and Ethernet port. Halo and Xbox Live turned it into the home of online console play.",
  },
  pce: {
    released: "1987 (JP) · 1989 (NA)", generation: "4th generation", sold: "~10 million (all models)",
    cpu: "Hudson HuC6280 @ 7.16 MHz", ram: "8 KB + 64 KB video", res: "256 × 224 (up to 512)", colors: "482 on screen of 512", media: "HuCard",
    history: "Developed by NEC and Hudson Soft, the tiny PC Engine briefly beat the Famicom in Japan. Sold in the US as the TurboGrafx-16, it struggled there but is revered for its shooters and arcade-quality ports on credit-card-sized HuCards.",
  },
  tg16: {
    released: "1989 (NA)", generation: "4th generation", sold: "~2.5 million (North America)",
    cpu: "Hudson HuC6280 @ 7.16 MHz", ram: "8 KB + 64 KB video", res: "256 × 224 (up to 512)", colors: "482 on screen of 512", media: "TurboChip (HuCard)",
    history: "NEC's American PC Engine, in a bigger black case with a single controller port. It lost the 16-bit war to Sega and Nintendo, but games like Bonk's Adventure, Blazing Lazers and Bomberman made it a cult favorite.",
  },
  tgcd: {
    released: "1989 (NA)", generation: "4th generation", sold: "~200,000 (North America)",
    cpu: "Hudson HuC6280 @ 7.16 MHz", ram: "64 KB + up to 2 MB (Arcade Card)", res: "256 × 224", colors: "482 on screen of 512", media: "CD-ROM",
    history: "The TurboGrafx-16's CD drive, the first for a home console in North America. Ys Book I & II, Lords of Thunder and Gate of Thunder showed what CD audio and storage could do.",
  },
  pcecd: {
    released: "1988 (JP) · 1989 (NA)", generation: "4th generation", sold: "~1.9 million",
    cpu: "Hudson HuC6280 @ 7.16 MHz", ram: "64 KB + up to 2 MB (Arcade Card)", res: "256 × 224", colors: "482 on screen of 512", media: "CD-ROM²",
    history: "The first CD-ROM add-on for any home console. Its anime cutscenes, voice acting and Red Book audio made it the home of Ys, Dracula X: Rondo of Blood and many cult classics.",
  },
  sgx: {
    released: "1989 (JP)", generation: "4th generation", sold: "~75,000",
    cpu: "Hudson HuC6280 @ 7.16 MHz", ram: "32 KB + 128 KB video", res: "256 × 224", colors: "482 on screen of 512", media: "HuCard",
    history: "A souped-up PC Engine with a second video chip for extra sprite layers. Only seven games used its powers, among them a near-perfect Ghouls 'n Ghosts, which makes it one of the rarest consoles out there.",
  },
  pcfx: {
    released: "1994 (JP)", generation: "5th generation", sold: "~400,000",
    cpu: "NEC V810 @ 21.5 MHz", ram: "2 MB + 1.25 MB video", res: "256 × 240 (up to 341 × 480)", colors: "16.8 million", media: "CD-ROM",
    history: "NEC's PC Engine successor bet on high-quality full-motion video instead of 3D polygons. The bet didn't pay off against PlayStation and Saturn, and the console stayed a Japan-only curiosity with a heavy anime library.",
  },
  ngp: {
    released: "1998 (JP)", generation: "5th generation", sold: "Under 2 million (both models)",
    cpu: "Toshiba TLCS-900H @ 6.14 MHz + Z80", ram: "12 KB + 4 KB", res: "160 × 152", colors: "8 shades of gray", media: "Cartridge",
    history: "SNK's first handheld had a superb clicky micro-switch joystick. It was quickly replaced by the color model within a year.",
  },
  ngpc: {
    released: "1999", generation: "5th generation", sold: "Under 2 million (both models)",
    cpu: "Toshiba TLCS-900H @ 6.14 MHz + Z80", ram: "12 KB + 4 KB", res: "160 × 152", colors: "146 on screen of 4,096", media: "Cartridge",
    history: "Known for excellent fighting games like SNK vs. Capcom: Match of the Millennium. Its 40-hour battery life and arcade-style stick earned it a loyal cult following despite a short life.",
  },
  ws: {
    released: "1999 (JP)", generation: "5th generation", sold: "3.5 million (all models)",
    cpu: "NEC V30 MZ @ 3.07 MHz", ram: "16 KB", res: "224 × 144", colors: "8 shades of gray", media: "Cartridge",
    history: "Gunpei Yokoi's final hardware design, made with Bandai after he left Nintendo. It runs 30+ hours on a single AA battery and can be played vertically or horizontally.",
  },
  wsc: {
    released: "2000 (JP)", generation: "6th generation", sold: "3.5 million (all models)",
    cpu: "NEC V30 MZ @ 3.07 MHz", ram: "64 KB", res: "224 × 144", colors: "241 on screen of 4,096", media: "Cartridge",
    history: "The color WonderSwan won Square's support, with remakes of Final Fantasy I, II and IV, and briefly held a real share of the Japanese handheld market before the Game Boy Advance arrived.",
  },
  a2600: {
    released: "1977", generation: "2nd generation", sold: "~30 million",
    cpu: "MOS 6507 @ 1.19 MHz", ram: "128 bytes", res: "160 × 192", colors: "128", media: "Cartridge",
    history: "The machine that put interchangeable cartridges and arcade hits in living rooms. Programmers 'raced the beam' with only 128 bytes of RAM, and Space Invaders, Pitfall! and Adventure defined home gaming for a generation.",
  },
  a5200: {
    released: "1982", generation: "2nd generation", sold: "~1 million",
    cpu: "MOS 6502C @ 1.79 MHz", ram: "16 KB", res: "320 × 192", colors: "16 on screen of 256", media: "Cartridge",
    history: "Based on Atari's 8-bit computers, the 5200 offered near-arcade graphics but was hampered by fragile analog controllers. It arrived just before the 1983 crash and was soon replaced by the 7800.",
  },
  a7800: {
    released: "1986", generation: "3rd generation", sold: "~3.77 million",
    cpu: "Atari SALLY (6502C) @ 1.79 MHz", ram: "4 KB", res: "160/320 × 240", colors: "25 on screen of 256", media: "Cartridge",
    history: "Designed in 1984 but shelved during Atari's sale, the 7800 finally launched against the NES. It could play 2600 games and handle huge numbers of sprites, and its arcade ports have aged well.",
  },
  lynx: {
    released: "1989", generation: "4th generation", sold: "~3 million",
    cpu: "65SC02 @ 4 MHz + 'Suzy' 16-bit graphics chip", ram: "64 KB", res: "160 × 102", colors: "16 on screen of 4,096", media: "Cartridge",
    history: "The first handheld with a color backlit screen, hardware sprite scaling and a flip-for-left-handed design. Created by the team behind the Amiga, it was technically impressive and is home to fast arcade ports.",
  },
  jaguar: {
    released: "1993", generation: "5th generation", sold: "~150,000",
    cpu: "'Tom' & 'Jerry' custom chips + Motorola 68000", ram: "2 MB", res: "Up to 720 × 576", colors: "16.8 million", media: "Cartridge",
    history: "Atari's final console was marketed as 'the first 64-bit system'. It was hard to program and had a thin library, but Tempest 2000, Alien vs Predator and Doom made it an enduring cult favorite.",
  },
  coleco: {
    released: "1982", generation: "2nd generation", sold: "~2 million",
    cpu: "Zilog Z80 @ 3.58 MHz", ram: "1 KB + 16 KB video", res: "256 × 192", colors: "16", media: "Cartridge",
    history: "ColecoVision launched with a near-arcade-perfect Donkey Kong in the box and was the most advanced console of its day. An expansion module even let it play Atari 2600 games.",
  },
  "3do": {
    released: "1993", generation: "5th generation", sold: "~2 million",
    cpu: "ARM60 @ 12.5 MHz", ram: "2 MB + 1 MB video", res: "320 × 240", colors: "16.8 million", media: "CD-ROM",
    history: "Created by EA founder Trip Hawkins as a licensed standard that any manufacturer could build. Panasonic's version launched at $699. Rich multimedia titles like Road Rash and Gex couldn't overcome the price.",
  },
  arcade: {
    released: "1971 onward", generation: "Every era", sold: "",
    cpu: "Hundreds of boards: Z80, 68000, CPS, Neo Geo MVS…", ram: "Varies by board", res: "Varies", colors: "Varies", media: "Arcade PCB",
    history: "Before home consoles, there was the arcade: smoky rooms of glowing cabinets where Pong, Space Invaders, Pac-Man and Street Fighter II were born. FinalBurn Neo recreates hundreds of these boards, from Capcom's CPS systems to SNK's Neo Geo, one quarter at a time.",
  },
  c64: {
    released: "1982", generation: "8-bit home computer", sold: "12.5–17 million",
    cpu: "MOS 6510 @ ~1 MHz", ram: "64 KB", res: "320 × 200", colors: "16", media: "Cassette / floppy / cartridge",
    history: "The best-selling single computer model of all time. Its SID sound chip and sprite hardware made it a gaming powerhouse, and a whole generation learned to program on it.",
  },
  vic20: {
    released: "1980 (JP) · 1981", generation: "8-bit home computer", sold: "~2.5 million",
    cpu: "MOS 6502 @ ~1 MHz", ram: "5 KB", res: "176 × 184", colors: "16", media: "Cassette / cartridge / floppy",
    history: "The first computer to sell a million units, advertised by William Shatner as a 'wonder computer of the 1980s'. Cheap and friendly, it brought home computing to the mass market.",
  },
  plus4: {
    released: "1984", generation: "8-bit home computer", sold: "~400,000",
    cpu: "MOS 7501 @ 1.76 MHz", ram: "64 KB", res: "320 × 200", colors: "121", media: "Cassette / floppy",
    history: "Meant as a business-oriented successor with built-in productivity software, the Plus/4 lacked the C64's sprites and SID chip. It flopped in the US but found a following in Europe, especially Hungary.",
  },
  amiga: {
    released: "1985", generation: "16-bit home computer", sold: "~4.8 million",
    cpu: "Motorola 68000 @ 7.16 MHz", ram: "512 KB (A500)", res: "320 × 256 to 640 × 512", colors: "32 (4,096 in HAM) of 4,096", media: "Floppy disk",
    history: "Its custom chips gave the Amiga multimedia abilities years ahead of its time: preemptive multitasking, stereo sampled sound and stunning graphics. It launched the demoscene and studios like Psygnosis, Team17 and DMA Design.",
  },
  c128: {
    released: "1985", generation: "8-bit home computer", sold: "4–5 million",
    cpu: "MOS 8502 @ 2 MHz + Zilog Z80 @ 4 MHz", ram: "128 KB", res: "320 × 200 (640 × 200 in 80 columns)", colors: "16", media: "Floppy / cassette / cartridge",
    history: "Three computers in one box: a full Commodore 64, a faster C128 mode with an 80-column screen, and CP/M on its second processor, a Z80. Most owners used it to play C64 games, which it runs almost perfectly.",
  },
  pet: {
    released: "1977", generation: "8-bit personal computer",
    cpu: "MOS 6502 @ 1 MHz", ram: "4–8 KB (up to 32 KB)", res: "40 × 25 characters", colors: "Monochrome (green or white phosphor)", media: "Built-in cassette deck, floppy",
    history: "One of the 1977 'trinity' with the Apple II and the TRS-80. Commodore's all-in-one PET came with its own screen, keyboard and tape deck, schools bought it by the thousand, and early hobbyists wrote their first games for it in BASIC.",
  },
  zxs: {
    released: "1982", generation: "8-bit home computer", sold: "~5 million",
    cpu: "Zilog Z80A @ 3.5 MHz", ram: "16 / 48 KB (128 KB on later models)", res: "256 × 192", colors: "15", media: "Cassette (3\" floppy on the +3)",
    history: "Sinclair's rubber-keyed micro was Britain's computer of the 1980s. Cheap enough for every bedroom, it gave rise to the UK games industry, from Manic Miner and Jet Set Willy to Ultimate Play the Game, the studio that became Rare.",
  },
  zx81: {
    released: "1981", generation: "8-bit home computer", sold: "~1.5 million",
    cpu: "Zilog Z80A @ 3.25 MHz", ram: "1 KB (16 KB RAM pack)", res: "32 × 24 characters (64 × 48 block graphics)", colors: "Black and white", media: "Cassette",
    history: "At £49.95 as a kit or £69.95 built, the ZX81 put a computer in hundreds of thousands of homes. Its processor also drew the screen, so the picture blanked whenever FAST mode was busy, and its flat membrane keyboard was famously hard to type on.",
  },
  cpc: {
    released: "1984", generation: "8-bit home computer", sold: "~3 million",
    cpu: "Zilog Z80A @ 4 MHz", ram: "64 KB (128 KB on the 6128)", res: "160 × 200 to 640 × 200", colors: "27 (up to 16 on screen)", media: "Cassette / 3\" floppy",
    history: "Alan Sugar's Amstrad sold the CPC as a complete system with its own monitor and a built-in tape deck or disk drive: one plug and you were playing. A hit in Britain, France and Spain, it was home to much of Spain's 'golden age' of games.",
  },
  dos: {
    released: "1981 (IBM PC) · DOS gaming until ~1997", generation: "IBM PC compatible", games: "8,000+ (MobyGames)",
    cpu: "Intel 8088 @ 4.77 MHz up to Pentium @ 200 MHz (typical: 386 / 486 @ 25–66 MHz)", ram: "64 KB to 16 MB+ (typical: 1–8 MB)",
    res: "320 × 200 (CGA / EGA / VGA) to 640 × 480 (VGA / SVGA)", colors: "4 (CGA) · 16 (EGA) · 256 of 262,144 (VGA)",
    media: "5.25\" / 3.5\" floppy disk, CD-ROM",
    history: "IBM's 1981 PC shipped with Microsoft's DOS, and cheap clones turned it into the world's most common computer. VGA graphics, Sound Blaster cards and CD-ROM drives made it the home of Sierra and LucasArts adventures, Wing Commander, Civilization, shareware, and id Software's Wolfenstein 3D and Doom, until Windows 95 and DirectX took over in the late 1990s.",
  },
};
