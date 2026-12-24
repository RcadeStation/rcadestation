-- RcadeStation rip logger for the Game Boy (the DMG's APU, also a Color game's: the same four channels).
-- The music driver runs in an interrupt (VBlank, or the timer); the game asks it for songs through a byte
-- of RAM (WRAM C000-DFFF or HRAM FF80-FFFE).
-- Env: RIP_OUT (log path), RIP_MAX (seconds after the command), RIP_CMD.
--   RIP_DISCOVER=1: log each RAM byte's first 16 changes (M <address> <value>) and the channels' note
--     starts (K <channel>), for RIP_MAX seconds of attract mode.
--   RIP_RAM (address, hex) + RIP_RVAL (the game's value) + RIP_SWAPAT (seconds): the game's write of that
--     value at that time carries our command instead; at the song's first note the CPU parks on RIP_PARK
--     (a "JR $" in the cartridge's fixed bank 0) or, with none, on a "JR $" written into the stack the
--     main program leaves behind.
-- Log lines: "<seconds> B <register 00-2F = FF10-FF3F> <value>" APU, C = command, Z = parked, E = end.
if rip_running then return end
rip_running = true
local m = manager.machine
local discover = os.getenv("RIP_DISCOVER") == "1"
local cmd = tonumber(os.getenv("RIP_CMD") or "0", 16)
-- RIP_NOCMD=1: a baseline: the same run with the game's own value left alone (what plays anyway)
local nocmd = os.getenv("RIP_NOCMD") == "1"
local function give() if nocmd then return nil end return cmd end
local ram, rval = tonumber(os.getenv("RIP_RAM") or "-1", 16), tonumber(os.getenv("RIP_RVAL") or "-1", 16)
local swapat = tonumber(os.getenv("RIP_SWAPAT") or "0")
local parkat = tonumber(os.getenv("RIP_PARK") or "-1", 16)
local maxs = tonumber(os.getenv("RIP_MAX") or "60")
local out = io.open(os.getenv("RIP_OUT"), "wb")
local cpu = m.devices[":maincpu"]
local prog = cpu.spaces["program"]
local function now() return m.time:as_double() end

local t0, last, firstkey, swapped, parked = nil, 0, nil, false, false
heard_n = 0
local function key(ch)
  -- (heard: music, not a jingle: a dozen notes since the boot ROM handed over)
  if discover then heard_n = heard_n + 1; heard = heard_n >= 12; out:write(string.format("%.6f K %x\n", now(), ch))
  elseif t0 then last = now(); if not firstkey then firstkey = now() end end
end
-- Main-loop drivers (Link's Awakening: the main loop switches to the driver's bank and calls it once a
-- frame): parking the main loop silences them. So while the song starts, an APU write made outside any
-- interrupt tells where the main loop calls the driver: the outermost return address on the stack that
-- follows a CALL (the CALL's target is the entry), with the ROM bank of that moment. If the music stops
-- once parked, the rip calls that entry itself once a frame (call_mode, at the loop's next fetch after
-- each VBlank).
local function rd16(a) return prog:read_u8(a) | (prog:read_u8(a + 1) << 8) end
local function region_end(a)
  if a >= 0xff80 then return 0xfffe elseif a >= 0xc000 then return 0xdfff else return 0xbfff end
end
local CALLS = {[0xcd] = true, [0xc4] = true, [0xcc] = true, [0xd4] = true, [0xdc] = true}
callers, last_bank, vec_sp, vec_ret = {}, nil, nil, nil
irq_writes, main_writes = 0, 0
function note_caller()
  local sp = cpu.state["SP"].value
  -- (inside an interrupt: the return address the last one pushed is still below us)
  if vec_sp and sp <= vec_sp and rd16(vec_sp) == vec_ret then irq_writes = irq_writes + 1; return end
  main_writes = main_writes + 1
  local e, best = region_end(sp), nil
  for i = 0, 15 do
    local p = sp + 2 * i
    if p + 1 > e then break end
    local w = rd16(p)
    if w >= 3 and w < 0x8000 and CALLS[prog:read_u8(w - 3)] then best = w end
  end
  if not best then return end
  local k = string.format("%x %x %x", rd16(best - 2), last_bank and last_bank[1] or 0, last_bank and last_bank[2] or 0)
  callers[k] = (callers[k] or 0) + 1
end
-- (global: a tap whose handle is collected stops)
apu = {}
tapu = prog:install_write_tap(0xff10, 0xff3f, "apu", function(off, data)
  local r = off - 0xff10
  data = data & 0xff
  if not discover then
    out:write(string.format("%.9f B %x %x\n", now(), r, data))
    apu_t = now()
    if t0 and not parked then note_caller() end
  end
  apu[r] = data
  -- a channel's trigger (NRx4 bit 7: NR14, NR24, NR34, NR44) that can be heard: its DAC on with a
  -- volume (NRx2 bits 3-7; the wave channel: NR30 bit 7 and an output level in NR32). Drivers trigger
  -- every channel at volume 0 when they start up
  if data & 0x80 ~= 0 then
    if r == 0x04 and (apu[0x02] or 0) & 0xf8 ~= 0 then key(0)
    elseif r == 0x09 and (apu[0x07] or 0) & 0xf8 ~= 0 then key(1)
    elseif r == 0x0e and (apu[0x0a] or 0) & 0x80 ~= 0 and (apu[0x0c] or 0) & 0x60 ~= 0 then key(2)
    elseif r == 0x13 and (apu[0x11] or 0) & 0xf8 ~= 0 then key(3) end
  end
end)

local function in_ram(a) return (a >= 0xc000 and a <= 0xdfff) or (a >= 0xff80 and a <= 0xfffe) end
-- (where a stack can be: also the cartridge's RAM, A000-BFFF: Super Mario Land 2 keeps its stack there)
local function stack_ram(a) return in_ram(a) or (a >= 0xa000 and a <= 0xbfff) end
if discover then
  local cnt, lastv = {}, {}
  local function seen(a, data)
    if lastv[a] == data then return end
    lastv[a] = data
    local c = (cnt[a] or 0) + 1
    cnt[a] = c
    if c <= 16 then out:write(string.format("%.6f M %x %x\n", now(), a, data)) end
  end
  tram = prog:install_write_tap(0xc000, 0xdfff, "ram", function(off, data) seen(off, data & 0xff) end)
  thram = prog:install_write_tap(0xff80, 0xfffe, "hram", function(off, data) seen(off, data & 0xff) end)
elseif ram >= 0 then
  local function swap(off, data)
    if off ~= ram or parked then return end
    if not swapped and now() >= swapat - 0.0005 and data == rval then
      swapped = true; t0 = now(); last = t0
      out:write(string.format("%.9f C %x 0\n", t0, cmd))
      return give()
    elseif swapped and data == rval then      -- the game setting it again before the song starts
      return give()
    end
  end
  if ram >= 0xff80 then tram = prog:install_write_tap(0xff80, 0xfffe, "swap", swap)
  else tram = prog:install_write_tap(0xc000, 0xdfff, "swap", swap) end
end

-- RIP_PRESS ("<port>|<field>;..."): games with a silent title screen start their music when a game starts:
-- from RIP_PRESS_FROM seconds on, while nothing has played yet, the buttons are pressed in turn (a tap
-- every 3 s), until the first note (discovery) or the swap (a rip run: the same presses at the same times)
local presses = {}
for spec in (os.getenv("RIP_PRESS") or ""):gmatch("[^;]+") do
  local pt, fn = spec:match("^(.-)|(.*)$")
  local port = pt and m.ioport.ports[pt]
  local f = port and port.fields[fn]
  if f then presses[#presses + 1] = f end
end
local press_from = tonumber(os.getenv("RIP_PRESS_FROM") or "10")
heard = false
local held = nil
-- (the boot ROM's chime doesn't count: it unmaps itself with a write to FF50, then the game runs)
tboot = prog:install_write_tap(0xff50, 0xff50, "boot", function(off, data)
  heard = false; heard_n = 0; booted = true
  -- (discovery: the game's own code runs from here; the counts start again, like the FDS BIOS's hand-over)
  if discover then out:write(string.format("%.6f R 0 0\n", now())) end
end)
local function press_tick(t)
  local k = math.floor((t - press_from) / 3)
  local down = #presses > 0 and not heard and t >= press_from and not (not discover and swapped)
               and (t - press_from) - k * 3 < 0.1
  local f = down and presses[k % #presses + 1] or nil
  if held and held ~= f then held:clear_value(); held = nil end
  if f and not held then f:set_value(1); held = f end
end

-- Parking: the frame notifier runs while the VBlank interrupt is under way, often in the middle of the
-- music driver; moving PC there would drop the rest of that frame's update and leave channels out of
-- step with each other. So at the next interrupt's vector fetch (the return address on top of the
-- stack) the return address becomes the loop: the driver finishes, RETI lands in the loop with
-- interrupts on.
tbank = prog:install_write_tap(0x2000, 0x3fff, "bank", function(off, data) last_bank = {off, data & 0xff} end)
local park_want, park_frames = false, 0
call_mode, call_due, park_loop = nil, false, nil
local function on_vector()
  if discover and booted then
    local sp = cpu.state["SP"].value
    if stack_ram(sp) and sp > (top_sp or 0) then top_sp = sp end
    if stack_ram(sp) and sp < (low_sp or 0x10000) then low_sp = sp end
  end
  local sp0 = cpu.state["SP"].value
  vec_sp, vec_ret = sp0, rd16(sp0)
  if call_mode then call_due = true end
  if not park_want then return end
  local sp = cpu.state["SP"].value
  if not stack_ram(sp) or not stack_ram(sp + 1) then return end
  park_want = false
  local a, how = parkat, 1
  if a < 0 or prog:read_u8(a) ~= 0x18 or prog:read_u8(a + 1) ~= 0xfe then
    -- none in bank 0: a JR $ just above the return address, in the stack the main program leaves
    -- behind (the interrupts after this push below it)
    a, how = sp + 2, 2
    if not stack_ram(a) or not stack_ram(a + 1) then out:write(string.format("%.9f Z 0 0\n", now())); return end
    prog:write_u8(a, 0x18); prog:write_u8(a + 1, 0xfe)
  end
  prog:write_u8(sp, a & 0xff); prog:write_u8(sp + 1, a >> 8)
  park_loop, park_t = a, now()
  out:write(string.format("%.9f Z %x %d\n", now(), a, how))
end
-- call mode: at the loop's opcode fetch after a VBlank, push the loop as the return address, select the
-- driver's bank and fetch a NOP instead, with PC at the entry (the fetch has already moved PC on)
local function start_call_mode()
  local bestk, bestn = nil, 0
  for k, n in pairs(callers) do if n > bestn then bestk, bestn = k, n end end
  if not bestk or not park_loop then return end
  local e, ba, bv = bestk:match("(%x+) (%x+) (%x+)")
  call_mode = {entry = tonumber(e, 16), ba = tonumber(ba, 16), bv = tonumber(bv, 16)}
  out:write(string.format("%.9f Z %x 4\n", now(), call_mode.entry))
  tloop = prog:install_read_tap(park_loop, park_loop, "rip_loop", function(off, data)
    if not call_due or cpu.state["PC"].value ~= park_loop + 1 then return data end
    call_due = false
    local sp = (cpu.state["SP"].value - 2) & 0xffff
    prog:write_u8(sp, park_loop & 0xff); prog:write_u8(sp + 1, park_loop >> 8)
    cpu.state["SP"].value = sp
    if call_mode.ba ~= 0 then prog:write_u8(call_mode.ba, call_mode.bv) end
    cpu.state["PC"].value = call_mode.entry
    return 0x00
  end)
end
-- (vectors: VBlank 40, LCD STAT 48, timer 50, serial 58, joypad 60)
tvec = prog:install_read_tap(0x0040, 0x0060, "rip_vec", function(off, data)
  if off & 7 == 0 then on_vector() end
  return data
end)

-- RIP_CALLPC (hex) + RIP_CALLV (the game's value, hex) + RIP_SWAPAT: a driver the game asks for songs by
-- calling a routine with the song in A (Kirby's Dream Land): from RIP_SWAPAT on, the first call
-- there with A = RIP_CALLV gets our command in A instead (MAME runs with its debugger). RIP_TRACE (file)
-- + RIP_T0/RIP_T1 (seconds): discovery's second look, the CPU's trace with A between the two times.
local callpc = tonumber(os.getenv("RIP_CALLPC") or "-1", 16)
local callv = tonumber(os.getenv("RIP_CALLV") or "-1", 16)
local trace_f, tr0, tr1 = os.getenv("RIP_TRACE"), tonumber(os.getenv("RIP_T0") or "0"), tonumber(os.getenv("RIP_T1") or "0")
local trace_on, trace_done = false, false
local calls_seen, call_armed = 0, false
if callpc >= 0 and not discover then
  m.debugger:command("temp9 = 0")
  cpu.debug:bpset(callpc, string.format("temp9 == 1 && a == 0x%x", callv),
                  string.format('temp9 = 2; a = 0x%x; printf "RIPCALL"; g', nocmd and callv or cmd))
end
local function call_tick(t)
  if trace_f then
    if not trace_on and t >= tr0 then
      trace_on = true
      m.debugger:command('trace ' .. trace_f .. ',maincpu,noloop,{tracelog "%02X ",a}')
    elseif trace_on and not trace_done and t >= tr1 then
      trace_done = true; m.debugger:command("trace off")
    end
  end
  if callpc < 0 or discover then return end
  if not call_armed and t >= swapat then call_armed = true; m.debugger:command("temp9 = 1") end
  local log = m.debugger.consolelog
  while calls_seen < #log do
    calls_seen = calls_seen + 1
    if not swapped and log[calls_seen]:find("RIPCALL") then
      swapped = true; t0 = now(); last = t0
      out:write(string.format("%.9f C %x 0\n", t0, cmd))
    end
  end
end

sub = emu.add_machine_frame_notifier(function()
  local t = now()
  press_tick(t)
  call_tick(t)
  if discover then
    -- (the stack, as interrupts find it once the game runs: its bytes aren't requests)
    if t > maxs then
      if top_sp then out:write(string.format("%.9f S %x %x\n", t, low_sp, top_sp)) end
      out:write(string.format("%.9f E 0 0\n", t)); out:close(); m:exit()
    end
    return
  end
  if firstkey and not parked then parked = true; park_want = true end
  -- (parked, and the driver went quiet: it runs from the main loop)
  -- (only for a driver that wrote from the main program before: an interrupt-driven one just rests)
  if park_loop and not call_mode and not call_tried and t - park_t > 0.3 and t - (apu_t or 0) > 0.3
     and main_writes > irq_writes then
    call_tried = true; start_call_mode()
  end
  if park_want then
    park_frames = park_frames + 1
    if park_frames > 30 then park_want = false; out:write(string.format("%.9f Z 0 3\n", t)) end
  end
  if not swapped and t > swapat + 5 then
    out:write(string.format("%.9f E 0 0\n", t)); out:close(); m:exit()
  elseif swapped and (t - t0 > maxs or (firstkey and t - last > 4) or (not firstkey and t - t0 > 10)) then
    out:write(string.format("%.9f E 0 0\n", t)); out:close(); m:exit()
  end
end)
