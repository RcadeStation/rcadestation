#!/usr/bin/env python3
"""Exact save states for Beetle WonderSwan (RcadeStation rollback netplay).

A few values outlive a frame but aren't in the save state (also the 60Hz
mode's frame cycle, see the end): the CPU's
effective-address temporaries and the sound unit's last output levels and
HyperVoice sample. After a rollback they still hold the values from frames
that were undone, so the re-run can come out differently from the other
player's machine. Save them too. Mednafen matches state fields by name, so
older states still load (the new fields just keep their current values).

Link cable: two WonderSwans in one core, joined by the cable (the second
half of this file).

Usage: python3 mednafen_wswan.py /path/to/beetle-wswan-libretro
"""
import sys
from pathlib import Path

root = Path(sys.argv[1]) / "mednafen" / "wswan"
TAG = "RcadeStation: netplay-exact"


def edit(rel, old, new):
    p = root / rel
    s = p.read_text()
    if new in s:
        return
    if old not in s:
        sys.exit(f"patch point not found in {rel}: {old[:60]!r}")
    p.write_text(s.replace(old, new, 1))


edit("v30mz.c", '      SFVARN(PSW, "PSW"),\n      SFEND',
     '      SFVARN(PSW, "PSW"),\n'
     f'      /* {TAG} */\n'
     '      SFVARN(EA, "EA"),\n      SFVARN(EO, "EO"),\n      SFVARN(E16, "E16"),\n      SFEND')

edit("sound.c", "      SFVAR(nreg),\n      SFEND",
     "      SFVAR(nreg),\n"
     f"      /* {TAG} */\n"
     '      SFVAR(HyperVoice),\n      SFVAR(last_v_val),\n'
     '      SFARRAY32N(&last_hv_val[0], 2, "last_hv_val"),\n'
     '      SFARRAY32N(&sample_cache[0][0], 8, "sample_cache"),\n'
     '      SFARRAY32N(&last_val[0][0], 8, "last_val"),\n'
     "      SFEND")

# 60Hz mode (on by default) runs an extra 75 Hz frame on every 5th call;
# where a machine is in that 4/5 cycle wasn't saved, so two machines that
# joined at different moments ran different numbers of frames per step.
# Kept with the RTC fields (Mednafen fails a load whose section is missing,
# but a missing field just keeps its value, so older states still load).
edit("../../libretro.c", "static uint16_t retro_60hz_counter         = 0;",
     f"/* {TAG}: saved with the RTC state */\nuint16_t retro_60hz_counter                = 0;")
edit("rtc.c", "int WSwan_RTCStateAction(StateMem *sm, int load, int data_only)\n{",
     f"extern uint16_t retro_60hz_counter;   /* {TAG} */\n\n"
     "int WSwan_RTCStateAction(StateMem *sm, int load, int data_only)\n{")
edit("rtc.c", '      { &(Data), (uint32_t)sizeof(Data), MDFNSTATE_RLSB, "Data" },\n',
     '      { &(Data), (uint32_t)sizeof(Data), MDFNSTATE_RLSB, "Data" },\n'
     f'      /* {TAG} */\n'
     '      { &(retro_60hz_counter), (uint32_t)sizeof(retro_60hz_counter), MDFNSTATE_RLSB, "RcadeHz60Ctr" },\n')


# ---------------------------------------------------------------- link cable
# The same design as the other link cables (gambatte.py, mgba.py,
# genesis_plus_gx.py, mednafen_ngp.py, handy.py): both WonderSwans run inside
# this one core, on every player's machine, so a link game is an ordinary
# rollback game whose "controller 2" drives the second machine. Only active
# when the page wrote /rcade_link before the core boots; a normal game runs
# exactly as without it (its states too: the cable lives in link states only).
#
# The emulator keeps its whole machine in globals, so the second one is every
# source compiled again with every global renamed (rcade_ws2/: a names list,
# one wrapper per source, and a bridge that is to it what libretro.c is to the
# first). The machines take turns a scanline (256 CPU cycles) at a time.
#
# The serial port (ports $B1 data, $B3 control/status) was a stub: a byte was
# "sent" at once and nothing ever arrived. With the cable it is a UART as on
# the real machine (ws.nesdev.org/wiki/UART, ares ws/serial): 8N1 at 9600 or
# 38400 baud, so a byte takes 13 or 4 scanlines, the send buffer stays full
# until then, and the byte arrives at the other machine when it ends. $B3
# reads receive full (bit 0), overrun (1), send buffer empty (2); writing
# bit 5 clears the overrun. Reading $B1 empties the receive buffer. Both
# serial interrupts are level-triggered: raised while their condition holds
# (and the port is on), again after an acknowledge, as in ares.
LINK = "RcadeStation: link cable"   # (RCADE_LINK: cores/build.sh marks the core report "link": true)
top = Path(sys.argv[1])
LR = "libretro.c"


def edit_top(path, old, new):
    p = top / path
    t = p.read_text()
    if new in t:
        return
    if t.count(old) != 1:
        sys.exit(f"patch point not found (or not unique) in {path}: {old[:60]!r}")
    p.write_text(t.replace(old, new, 1))


edit("wswan-memory.h", "extern uint8 wsRAM[65536];", f"""/* {LINK} (cores/patches/mednafen_wswan.py): one cable for both machines */
#define RCADE_WS_Q 64
typedef struct
{{
   uint32_t tx_due;                  /* the turn the byte being sent has gone out */
   uint8_t tx_full, rx_full, rx_data, overrun;
}} rcade_wsport_t;
typedef struct
{{
   int32_t on;
   uint32_t now;                     /* turns (a scanline each machine) since the start */
   rcade_wsport_t port[2];
   struct
   {{
      uint32_t due[RCADE_WS_Q];      /* the turn it arrives at the other machine */
      uint8_t data[RCADE_WS_Q];
      uint32_t head, tail;
   }} q[2];                          /* the bytes each machine sent */
}} rcade_wscable_t;
extern rcade_wscable_t rcade_wscable;   /* (libretro.c) */
extern int rcade_ws_unplugged;
extern int rcade_ws_side;               /* this machine: 0, or 1 (the second) */
void rcade_ws_line_start(void);
void rcade_ws_serial_irq(void);

extern uint8 wsRAM[65536];""")

edit("wswan-memory.c", "static uint8 CommControl, CommData;", f"""static uint8 CommControl, CommData;

/* {LINK} */
int rcade_ws_side = 0;
#define RCADE_WS_LINES(ctl) (((ctl) & 0x40) ? 4 : 13)   /* a byte, 10 bits: 38400 or 9600 baud */

/* the serial interrupts are level-triggered: raised while their condition holds */
void rcade_ws_serial_irq(void)
{{
   rcade_wsport_t *p = &rcade_wscable.port[rcade_ws_side];
   if (!rcade_wscable.on || !(CommControl & 0x80))
      return;
   if (!p->tx_full)
      WSwan_Interrupt(WSINT_SERIAL_SEND);
   if (p->rx_full)
      WSwan_Interrupt(WSINT_SERIAL_RECV);
}}

/* each scanline, before it runs: the byte being sent has gone out, the other
   machine's bytes that have arrived go into the receive buffer */
void rcade_ws_line_start(void)
{{
   rcade_wscable_t *c = &rcade_wscable;
   rcade_wsport_t *p = &c->port[rcade_ws_side];
   if (!c->on)
      return;
   if (p->tx_full && (int32_t) (c->now - p->tx_due) >= 0)
      p->tx_full = 0;
   while (c->q[rcade_ws_side ^ 1].head != c->q[rcade_ws_side ^ 1].tail
          && (int32_t) (c->now - c->q[rcade_ws_side ^ 1].due[c->q[rcade_ws_side ^ 1].head % RCADE_WS_Q]) >= 0)
   {{
      uint8_t b = c->q[rcade_ws_side ^ 1].data[c->q[rcade_ws_side ^ 1].head % RCADE_WS_Q];
      c->q[rcade_ws_side ^ 1].head++;
      if (!(CommControl & 0x80) || rcade_ws_unplugged)
         continue;   /* (a port that is off hears nothing) */
      if (p->rx_full)
         p->overrun = 1;
      else
      {{
         p->rx_data = b;
         p->rx_full = 1;
      }}
   }}
   rcade_ws_serial_irq();
}}

static uint8 rcade_ws_status(void)
{{
   rcade_wsport_t *p = &rcade_wscable.port[rcade_ws_side];
   return (CommControl & 0xC0) | (p->rx_full ? 1 : 0) | (p->overrun ? 2 : 0) | (p->tx_full ? 0 : 4);
}}

static void rcade_ws_send(uint8 V)
{{
   rcade_wscable_t *c = &rcade_wscable;
   rcade_wsport_t *p = &c->port[rcade_ws_side];
   if (p->tx_full)
      return;   /* (a byte written while one is going out is lost) */
   p->tx_full = 1;
   p->tx_due = c->now + RCADE_WS_LINES(CommControl);
   if (!rcade_ws_unplugged && c->q[rcade_ws_side].tail - c->q[rcade_ws_side].head < RCADE_WS_Q)
   {{
      c->q[rcade_ws_side].due[c->q[rcade_ws_side].tail % RCADE_WS_Q] = p->tx_due;
      c->q[rcade_ws_side].data[c->q[rcade_ws_side].tail % RCADE_WS_Q] = V;
      c->q[rcade_ws_side].tail++;
   }}
}}""")
edit("wswan-memory.c", "      case 0xB1: return(CommData);", """      case 0xB1:
         if (rcade_wscable.on)
         {
            rcade_wscable.port[rcade_ws_side].rx_full = 0;
            return rcade_wscable.port[rcade_ws_side].rx_data;
         }
         return(CommData);""")
edit("wswan-memory.c", """      case 0xb3: 
                 {
                    uint8 ret = CommControl & 0xf0;
""", """      case 0xb3: 
                 {
                    uint8 ret = CommControl & 0xf0;

                    if (rcade_wscable.on)
                       return rcade_ws_status();
""")
edit("wswan-memory.c", """      case 0xB1: CommData = V; break;
      case 0xB3: CommControl = V & 0xF0; break;""", """      case 0xB1:
         CommData = V;
         if (rcade_wscable.on)
            rcade_ws_send(V);
         break;
      case 0xB3:
         if (rcade_wscable.on)
         {
            CommControl = V & 0xC0;
            if (V & 0x20)
               rcade_wscable.port[rcade_ws_side].overrun = 0;
            rcade_ws_serial_irq();
         }
         else
            CommControl = V & 0xF0;
         break;""")

edit("interrupt.c", "static void RecalcInterrupt(void)\n", f"void rcade_ws_serial_irq(void);   /* {LINK}: level-triggered, again after an acknowledge */\n\nstatic void RecalcInterrupt(void)\n")
edit("interrupt.c", """         IStatus &= IEnable;
         RecalcInterrupt();
         break;""", """         IStatus &= IEnable;
         RecalcInterrupt();
         rcade_ws_serial_irq();
         break;""")
edit("interrupt.c", """         IStatus &= ~V;
         RecalcInterrupt();
         break;""", """         IStatus &= ~V;
         RecalcInterrupt();
         rcade_ws_serial_irq();
         break;""")

# The clock started from the computer's time at power-on, so two machines (or
# a re-run, or the second player's browser) started at different times read
# different dates. A link game starts it from the time the page gives on
# /rcade_link line 2, the same everywhere (libretro.c sets it before a reset).
edit("rtc.c", "void WSwan_RTCReset(void)\n{\n   time_t happy_time = time(NULL);\n\n   CurrentTime       = mktime(localtime(&happy_time));\n",
     f"uint64 rcade_ws_clock = 0;   /* {LINK}: the page's start time, or 0: the computer's */\n\n"
     "void WSwan_RTCReset(void)\n{\n   time_t happy_time = time(NULL);\n\n   CurrentTime       = mktime(localtime(&happy_time));\n"
     "   if (rcade_ws_clock)\n      CurrentTime = rcade_ws_clock;\n")

edit("gfx.c", "bool wsExecuteLine(MDFN_Surface *surface, bool skip)\n{\n   bool ret = false;\n",
     f"void rcade_ws_line_start(void);   /* {LINK} */\n\nbool wsExecuteLine(MDFN_Surface *surface, bool skip)\n{{\n   bool ret = false;\n\n   rcade_ws_line_start();\n")

# ---- libretro.c
edit_top(LR, "static uint8 *chee = NULL;\n", f"""/* {LINK} (rcade_ws2/, the code before retro_run) */
static int rcade_link = 0;
static bool rcade_link_boot(void);
static void rcade_link_reset(void);
static void rcade_link_lines(MDFN_Surface *s, int skip);
static int32 rcade_link_mix(int16_t *buf, int32 n1);
static void rcade_link_video(int skip);
static size_t rcade_link_size(void);
static bool rcade_link_save(void *data);
static bool rcade_link_load(const void *data);
static void *rcade_link_memory(unsigned id, size_t *size);
extern void rcade_ws2_sound_rate(uint32 rate);

static uint8 *chee = NULL;
""")
edit_top(LR, """   if (update_sample_rate)
      WSwan_SetSoundRate(RETRO_SAMPLE_RATE);
""", """   if (update_sample_rate)
   {
      WSwan_SetSoundRate(RETRO_SAMPLE_RATE);
      if (rcade_link)
         rcade_ws2_sound_rate(RETRO_SAMPLE_RATE);
   }
""")
edit_top(LR, "   while (!wsExecuteLine(espec->surface, espec->skip));\n", """   if (rcade_link)
      rcade_link_lines(espec->surface, espec->skip);
   else
      while (!wsExecuteLine(espec->surface, espec->skip));
""")
edit_top(LR, """   espec->SoundBufSize = WSwan_SoundFlush(&audio_samples_buf,
         &audio_samples_buf_size);
""", """   espec->SoundBufSize = WSwan_SoundFlush(&audio_samples_buf,
         &audio_samples_buf_size);
   if (rcade_link)
      espec->SoundBufSize = rcade_link_mix(audio_samples_buf, espec->SoundBufSize);
""")
# a link game keeps the options it started with, and Select doesn't turn the screen
edit_top(LR, """   if (environ_cb(RETRO_ENVIRONMENT_GET_VARIABLE_UPDATE, &updated) && updated)
      check_variables(false);""", """   if (environ_cb(RETRO_ENVIRONMENT_GET_VARIABLE_UPDATE, &updated) && updated && !rcade_link)
      check_variables(false);""")
edit_top(LR, """   if ((retro_display_rotation == DISPLAY_ROTATION_MANUAL) &&
       select_button &&""", """   if ((retro_display_rotation == DISPLAY_ROTATION_MANUAL) && !rcade_link &&
       select_button &&""")
edit_top(LR, """   if (hw_rotate_enabled || !rotate_tall)
   {
      if (!skip_frame)
         video_cb(surf->pixels""", """   if (rcade_link)
      rcade_link_video(skip_frame);
   else if (hw_rotate_enabled || !rotate_tall)
   {
      if (!skip_frame)
         video_cb(surf->pixels""")
edit_top(LR, "void retro_reset(void)\n{\n   DoSimpleCommand(MDFN_MSC_RESET);\n}", """void retro_reset(void)
{
   DoSimpleCommand(MDFN_MSC_RESET);
   if (rcade_link)
      rcade_link_reset();
}""")
edit_top(LR, """size_t retro_serialize_size(void)
{
   StateMem st;
""", """size_t retro_serialize_size(void)
{
   StateMem st;

   if (rcade_link)
      return rcade_link_size();
""")
edit_top(LR, """bool retro_serialize(void *data, size_t size)
{
   StateMem st;
   bool ret          = false;
   uint8_t *_dat     = (uint8_t*)malloc(size);
""", """bool retro_serialize(void *data, size_t size)
{
   StateMem st;
   bool ret          = false;
   uint8_t *_dat;

   if (rcade_link)
      return size >= rcade_link_size() && rcade_link_save(data);
   _dat = (uint8_t*)malloc(size);
""")
edit_top(LR, """bool retro_unserialize(const void *data, size_t size)
{
   StateMem st;
""", """bool retro_unserialize(const void *data, size_t size)
{
   StateMem st;

   if (rcade_link)
      return size >= rcade_link_size() && rcade_link_load(data);
""")
edit_top(LR, """void *retro_get_memory_data(unsigned type)
{
   switch (type)""", """void *retro_get_memory_data(unsigned type)
{
   size_t n;
   if (type >= 0x100)
      return rcade_link_memory(type, &n);
   switch (type)""")
edit_top(LR, """size_t retro_get_memory_size(unsigned type)
{
   switch (type)""", """size_t retro_get_memory_size(unsigned type)
{
   size_t n = 0;
   if (type >= 0x100)
   {
      rcade_link_memory(type, &n);
      return n;
   }
   switch (type)""")
edit_top(LR, """   WSwan_SetSoundRate(RETRO_SAMPLE_RATE);

   return true;""", """   WSwan_SetSoundRate(RETRO_SAMPLE_RATE);

   rcade_link = 0;
   if (!rcade_link_boot())   /* (a second game on /rcade_link: two machines) */
      return false;
   return true;""")
edit_top(LR, "   info->geometry.max_width       = MEDNAFEN_CORE_GEOMETRY_MAX_W;\n",
         "   info->geometry.max_width       = rcade_link ? 2 * MEDNAFEN_CORE_GEOMETRY_MAX_W : MEDNAFEN_CORE_GEOMETRY_MAX_W;   /* (link: side by side) */\n")
s_lr = (top / LR).read_text()
if "rcade_link_lines(MDFN_Surface *s, int skip)\n{" not in s_lr:
    code = Path(__file__).with_name("mednafen_wswan_link.c").read_text()
    if s_lr.count("void retro_run(void)\n{") != 1:
        sys.exit("patch point not found in libretro.c: retro_run")
    (top / LR).write_text(s_lr.replace("void retro_run(void)\n{", code + "\nvoid retro_run(void)\n{", 1))

# ---- the second machine: the emulator's sources again, under other names
G2 = top / "rcade_ws2"
NAMES_FILE = Path(__file__).with_name("mednafen_wswan_names.txt")
SRC2 = sorted([p.relative_to(top).as_posix() for p in (top / "mednafen/wswan").glob("*.c")]
              + ["mednafen/state.c", "mednafen/settings.c", "mednafen/mempatcher.cpp", "mednafen/sound/Blip_Buffer.c"])
GLUE = "wsc rom_size WSButtonStatus StateAction retro_60hz_counter startio".split()
PRE_C = ["stdio.h", "stdlib.h", "string.h", "stddef.h", "stdint.h", "math.h", "time.h", "errno.h", "boolean.h"]
PRE_CXX = PRE_C + ["new", "algorithm", "limits.h", "assert.h", "vector"]
if not NAMES_FILE.exists():
    print("no", NAMES_FILE.name, "yet: the second machine left out (build once, then make the list)")
else:
    G2.mkdir(exist_ok=True)
    names = sorted(set(NAMES_FILE.read_text().split() + GLUE))
    (G2 / "names.h").write_text("\n".join(
        ["/* RcadeStation link cable: the second WonderSwan's names (cores/patches/mednafen_wswan.py) */",
         "#ifndef RCADE_WS2_NAMES", "#define RCADE_WS2_NAMES"] + [f"#define {n} rcade2_{n}" for n in names] + ["#endif", ""]))
    for rel in SRC2:
        cxx = rel.endswith(".cpp")
        pre = "".join(f"#include <{h}>\n" for h in (PRE_CXX if cxx else PRE_C))
        (G2 / ("m2_" + rel.replace("/", "_").replace("-", "_"))).write_text(f'{pre}#include "names.h"\n#include "../{rel}"\n')
    # the bridge, with libretro.c's own Reset, Load and StateAction
    lr = (top / LR).read_text()
    def func(head):
        a = lr.index(head)
        return lr[a:lr.index("\n}\n", a) + 3]
    bridge = Path(__file__).with_name("mednafen_wswan_bridge.c").read_text()
    bridge = bridge.replace("/* RCADE_FROM_LIBRETRO_C: Reset, Load and StateAction, copied from libretro.c by the patch */",
                            func("static void Reset(void)\n{") + "\n" + func("static int Load(const uint8_t *data, size_t size)\n{")
                            + "\n" + func("int StateAction(StateMem *sm, int load, int data_only)\n{"))
    (G2 / "m2_bridge.c").write_text(bridge)
    mk = top / "Makefile.common"
    m = mk.read_text()
    if "rcade_ws2" not in m:
        m += (f"\n# {LINK}: the second WonderSwan (cores/patches/mednafen_wswan.py)\n"
              "SOURCES_C += $(wildcard $(CORE_DIR)/rcade_ws2/*.c)\n"
              "SOURCES_CXX += $(wildcard $(CORE_DIR)/rcade_ws2/*.cpp)\n")
        mk.write_text(m)

print("patched", top)
