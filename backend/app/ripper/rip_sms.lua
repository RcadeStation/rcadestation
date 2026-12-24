-- RcadeStation rip logger for the Sega Master System and Game Gear (SN76489 PSG; the Game Gear's stereo
-- register). The music driver runs in the Z80's frame interrupt; the game asks it for songs through a
-- byte of RAM.
-- Env: RIP_OUT (log path), RIP_MAX (seconds after the command), RIP_CMD.
--   RIP_DISCOVER=1: log each RAM byte's first 16 changes (M <address> <value>) and the PSG's notes
--     (K <channel>), for RIP_MAX seconds of attract mode.
--   RIP_RAM (address, hex) + RIP_RVAL (the game's value) + RIP_SWAPAT (seconds): the game's write of that
--     value at that time carries our command instead; at the song's first note the Z80 parks on RIP_PARK
--     (a "JR $" in the cartridge's fixed first 16 KB), interrupts on, so the driver keeps playing.
-- Log lines: "<seconds> P 0 <byte>" PSG, "G 0 <byte>" Game Gear stereo, "F <register> <value>" the
-- YM2413 of the Mark III's FM Sound Unit (MAME's -sgexp fm; ports F0/F1), "Q 0 <byte>" its output
-- select (F2), C = command, E = end.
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
local cpu = m.devices[":maincpu"] or m.devices[":z80"]     -- (the SG-1000 names its Z80 "z80")
local prog, iosp = cpu.spaces["program"], cpu.spaces["io"]
local gg = os.getenv("RIP_GG") == "1"
-- RIP_COLECO=1: the ColecoVision: the PSG on ports E0-FF, 1 KB of RAM at 6000 (mirrored to 7FFF), and
-- the music driver in the VDP's NMI. The SG-1000 is the Master System's layout (RAM at C000, mirrored)
local coleco = os.getenv("RIP_COLECO") == "1"
local ram0, ramN, ramMask = 0xc000, 0xfffb, 0x1fff
if coleco then ram0, ramN, ramMask = 0x6000, 0x7fff, 0x3ff end
local function now() return m.time:as_double() end

local t0, last, firstkey, swapped, parked = nil, 0, nil, false, false
local vol, latch = {15, 15, 15, 15}, 0
local function psg(d)
  if not discover then out:write(string.format("%.9f P 0 %x\n", now(), d)) end
  local note = false
  if d & 0x80 ~= 0 then
    latch = d >> 5 & 3
    if d & 0x10 ~= 0 then
      if vol[latch + 1] == 15 and d & 0x0f ~= 0x0f then note = true end
      vol[latch + 1] = d & 0x0f
    end
  end
  if note then
    if discover then heard = true; out:write(string.format("%.6f K %x\n", now(), latch))
    elseif t0 then last = now(); if not firstkey then firstkey = now() end end
  end
end
-- (global: a tap whose handle is collected stops)
local fmreg, fmkey = 0, {}
local function fm(d)
  if not discover then out:write(string.format("%.9f F %x %x\n", now(), fmreg, d)) end
  local ch = fmreg - 0x20
  local note = false
  if ch >= 0 and ch <= 8 then
    local on = d & 0x10 ~= 0
    note = on and not fmkey[ch]
    fmkey[ch] = on
  elseif fmreg == 0x0e and d & 0x20 ~= 0 and d & 0x1f ~= 0 then
    note = true; ch = 9                       -- rhythm
  end
  if note then
    if discover then out:write(string.format("%.6f K %x\n", now(), 4 + ch))
    elseif t0 then last = now(); if not firstkey then firstkey = now() end end
  end
end
tio = iosp:install_write_tap(0x00, 0xff, "psg", function(off, data)
  local p = off & 0xff
  if coleco then
    if p >= 0xe0 then psg(data & 0xff) end
  elseif p == 0xf0 then fmreg = data & 0xff
  elseif p == 0xf1 then fm(data & 0xff)
  elseif p == 0xf2 then if not discover then out:write(string.format("%.9f Q 0 %x\n", now(), data & 0xff)) end
  elseif p >= 0x40 and p <= 0x7f then psg(data & 0xff)
  elseif gg and p == 0x06 and not discover then out:write(string.format("%.9f G 0 %x\n", now(), data & 0xff)) end
end)

-- RAM: C000-DFFF, mirrored at E000-FFFF (FFFC-FFFF are the mapper's); the ColecoVision's at 6000
if discover then
  local cnt, lastv = {}, {}
  tram = prog:install_write_tap(ram0, ramN, "ram", function(off, data)
    local a = ram0 + (off & ramMask)
    if lastv[a] == data then return end
    lastv[a] = data
    local c = (cnt[a] or 0) + 1
    cnt[a] = c
    if c <= 16 then out:write(string.format("%.6f M %x %x\n", now(), a, data)) end
  end)
elseif ram >= 0 then
  tram = prog:install_write_tap(ram0, ramN, "swap", function(off, data)
    if ram0 + (off & ramMask) ~= ram or parked then return end
    if not swapped and now() >= swapat - 0.0005 and data == rval then
      swapped = true; t0 = now(); last = t0
      out:write(string.format("%.9f C %x 0\n", t0, cmd))
      return give()
    elseif swapped and data == rval then      -- the game setting it again before the song starts
      return give()
    end
  end)
end

-- RIP_PRESS ("<port>|<field>;..."): games with a silent attract mode (most SG-1000 and ColecoVision games)
-- start their music when a game starts: from RIP_PRESS_FROM seconds on, while nothing has played yet, the
-- buttons are pressed in turn (a tap every 3 s), until the first note (discovery) or the swap (a rip run;
-- the same presses at the same times, so the game gets there the same way)
local presses = {}
for spec in (os.getenv("RIP_PRESS") or ""):gmatch("[^;]+") do
  local pt, fn = spec:match("^(.-)|(.*)$")
  local port = pt and m.ioport.ports[pt]
  local f = port and port.fields[fn]
  if f then presses[#presses + 1] = f end
end
local press_from = tonumber(os.getenv("RIP_PRESS_FROM") or "10")
local heard, held = false, nil
local function press_tick(t)
  -- (each press held for a tenth of a second, so a game that reads its pad now and then sees it)
  local k = math.floor((t - press_from) / 3)
  local down = #presses > 0 and not heard and t >= press_from and not (not discover and swapped)
               and (t - press_from) - k * 3 < 0.1
  local f = down and presses[k % #presses + 1] or nil
  if held and held ~= f then held:clear_value(); held = nil end
  if f and not held then f:set_value(1); held = f end
end

-- Parking: the frame notifier runs while the Z80 is inside its frame interrupt, often in the middle of
-- the music driver; moving PC there drops the rest of that frame's update (Phantasy Star's melody and
-- noise then ran out of step with the other channels). So the park waits for the next interrupt to begin
-- (the fetch at its vector, the return address on top of the stack) and swaps the return address: the
-- driver finishes its frame and returns into the loop.
local function park_ok() return parkat >= 0 and prog:read_u8(parkat) == 0x18 and prog:read_u8(parkat + 1) == 0xfe end
local park_armed, park_frames, park_done = false, 0, false
local function on_vector()
  if not park_armed or park_done then return end
  local sp = cpu.state["SP"].value
  if sp < ram0 then return end                          -- (the return address must be in RAM)
  park_done = true
  prog:write_u8(sp, parkat & 0xff); prog:write_u8(sp + 1, parkat >> 8)
  cpu.state["HALT"].value = 0
  out:write(string.format("%.9f Z %x 1\n", now(), parkat))
end
tvec = prog:install_read_tap(0x0038, 0x0038, "rip_irq", function(off, data) on_vector(); return data end)
tnmi = prog:install_read_tap(0x0066, 0x0066, "rip_nmi", function(off, data) on_vector(); return data end)
local function park()
  if not park_ok() then return end
  park_armed = true
end
-- (no vector fetch seen in 10 frames, e.g. an IM 2 game: park the old way)
local function park_late()
  if not park_armed or park_done then return end
  park_frames = park_frames + 1
  if park_frames < 10 then return end
  park_done = true
  out:write(string.format("%.9f Z %x 2\n", now(), parkat))
  cpu.state["PC"].value = parkat
  cpu.state["HALT"].value = 0
  cpu.state["IFF1"].value = 1
  cpu.state["IFF2"].value = 1
end

sub = emu.add_machine_frame_notifier(function()
  local t = now()
  press_tick(t)
  if discover then
    if t > maxs then out:write(string.format("%.9f E 0 0\n", t)); out:close(); m:exit() end
    return
  end
  if firstkey and not parked then parked = true; park() else park_late() end
  if not swapped and t > swapat + 5 then
    out:write(string.format("%.9f E 0 0\n", t)); out:close(); m:exit()
  elseif swapped and (t - t0 > maxs or (firstkey and t - last > 4) or (not firstkey and t - t0 > 10)) then
    out:write(string.format("%.9f E 0 0\n", t)); out:close(); m:exit()
  end
end)
