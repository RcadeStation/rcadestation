-- RcadeStation rip logger for the NES (2A03 APU). The music driver runs in the NMI; the game asks it for
-- songs through a byte of RAM.
-- Env: RIP_OUT (log path), RIP_MAX (seconds after the command), RIP_CMD.
--   RIP_DISCOVER=1: log each RAM byte's first 16 changes (M <address> <value>) and the channels' note
--     starts (K <channel>), for RIP_MAX seconds of attract mode.
--   RIP_RAM (address, hex) + RIP_RVAL (the game's value) + RIP_SWAPAT (seconds): the game's write of that
--     value at that time carries our command instead. At the song's first note the CPU parks on a
--     "JMP *" in the cartridge (the NMI keeps the driver going) and $C000-$FFFF, where DPCM samples
--     live, goes to <RIP_OUT>.dmc.
-- Log lines: "<seconds> N <register 00-17> <value>" APU, C = command, E = end.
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
local maxs = tonumber(os.getenv("RIP_MAX") or "60")
local outpath = os.getenv("RIP_OUT")
local out = io.open(outpath, "wb")
local cpu = m.devices[":maincpu"]
local prog = cpu.spaces["program"]
local function now() return m.time:as_double() end
-- RIP_FDS=1: the Famicom Disk System: its wavetable channel too ($4040-$409F, $4023), logged as
-- registers 40-9F and 23. Its program runs from RAM ($6000-$DFFF) under the BIOS ($E000-$FFFF)
local fds = os.getenv("RIP_FDS") == "1"

local t0, last, firstkey, swapped, parked = nil, 0, nil, false, false
-- (global: a tap whose handle is collected stops)
tapu = prog:install_write_tap(0x4000, 0x4017, "apu", function(off, data)
  local r = off - 0x4000
  if r == 0x14 or r == 0x16 then return end           -- sprite DMA, joypads
  data = data & 0xff
  if not discover then out:write(string.format("%.9f N %x %x\n", now(), r, data)) end
  if r == 3 or r == 7 or r == 0xb or r == 0xf then     -- a channel's note (its length counter loads)
    rip_notes = (rip_notes or 0) + 1
    if discover then out:write(string.format("%.6f K %x\n", now(), r >> 2))
    elseif t0 then last = now(); if not firstkey then firstkey = now() end end
  end
end)

if fds then
  local fdsf = {0, 0}
  tfds = prog:install_write_tap(0x4023, 0x409f, "fds", function(off, data)
    if off ~= 0x4023 and off < 0x4040 then return end
    local r = off - 0x4000
    data = data & 0xff
    if not discover then out:write(string.format("%.9f N %x %x\n", now(), r, data)) end
    if r == 0x82 then fdsf[1] = data elseif r == 0x83 then
      -- a note: a new pitch with the channel running
      local f = (data & 0xf) << 8 | fdsf[1]
      if data & 0x80 == 0 and f ~= 0 and f ~= fdsf[2] then
        fdsf[2] = f
        if discover then out:write(string.format("%.6f K 5\n", now()))
        elseif t0 then last = now(); if not firstkey then firstkey = now() end end
      end
    end
  end)
end

-- the RAM watched: $0000-$07FF (mirrored to $1FFF); on the FDS also the disk unit's $6000-$DFFF, where
-- a game keeps its program and often its variables (Zelda II)
local function addr(off) if off < 0x2000 then return off & 0x7ff end return off end
local function ramtap(name, fn)
  local t1 = prog:install_write_tap(0x0000, 0x1fff, name, fn)
  local t2 = fds and prog:install_write_tap(0x6000, 0xdfff, name .. "2", fn) or nil
  return {t1, t2}
end
local cnt, lastv = {}, {}
if discover then
  tram = ramtap("ram", function(off, data)
    local a = addr(off)
    if lastv[a] == data then return end
    lastv[a] = data
    local c = (cnt[a] or 0) + 1
    cnt[a] = c
    if c <= 16 then out:write(string.format("%.6f M %x %x\n", now(), a, data)) end
  end)
elseif ram >= 0 then
  tram = ramtap("swap", function(off, data)
    if addr(off) ~= ram or parked then return end
    if not swapped and now() >= swapat - 0.0005 and data == rval then
      swapped = true; t0 = now(); last = t0
      out:write(string.format("%.9f C %x 0\n", t0, cmd))
      return give()
    elseif swapped and data == rval then      -- the game setting it again before the song starts
      return give()
    end
  end)
end

local function park()
  local f = io.open(outpath .. ".dmc", "wb")
  local b = {}
  for a = 0xc000, 0xffff do b[#b + 1] = string.char(prog:read_u8(a)) end
  f:write(table.concat(b)); f:close()
  for a = fds and 0x6000 or 0x8000, 0xfffd do        -- a JMP to itself, as the cartridge (or disk program) is mapped now
    if prog:read_u8(a) == 0x4c and prog:read_u8(a + 1) == (a & 0xff) and prog:read_u8(a + 2) == (a >> 8) then
      cpu.state["PC"].value = a
      return
    end
  end
end

-- RIP_PRESS ("<port>|<field>;..."), RIP_PRESS_FROM: buttons tapped in turn every 3 s while nothing has
-- played (a title screen with no music: Super Mario Bros. 2), until the first note (discovery) or the swap
local presses = {}
for spec in (os.getenv("RIP_PRESS") or ""):gmatch("[^;]+") do
  local pt, fn = spec:match("^(.-)|(.*)$")
  local port = pt and m.ioport.ports[pt]
  local f = port and port.fields[fn]
  if f then presses[#presses + 1] = f end
end
local press_from = tonumber(os.getenv("RIP_PRESS_FROM") or "20")
local heard, held = false, nil
local function press_tick(t)
  local k = math.floor((t - press_from) / 3)
  local down = #presses > 0 and not heard and t >= press_from and not (not discover and swapped)
               and (t - press_from) - k * 3 < 0.1
  local f = down and presses[k % #presses + 1] or nil
  if held and held ~= f then held:clear_value(); held = nil end
  if f and not held then f:set_value(1); held = f end
end

-- (FDS: the disk BIOS's loading churns RAM for seconds; the count of each byte's changes starts again once
-- the game's own code runs, from RAM, for a few frames ("R" line))
local gameframes, reset = 0, not fds
sub = emu.add_machine_frame_notifier(function()
  local t = now()
  -- (heard: a note since the game's own code took over: the FDS BIOS's start-up chime doesn't count)
  if discover and reset and (rip_notes or 0) > (notes0 or 0) then heard = true end
  press_tick(t)
  if discover and not reset then
    local pc = cpu.state["PC"].value
    gameframes = (pc >= 0x6000 and pc < 0xe000) and gameframes + 1 or 0
    if gameframes >= 3 then
      reset = true; cnt = {}; notes0 = rip_notes or 0
      out:write(string.format("%.6f R 0 0\n", t))
    end
  end
  if discover then
    if t > maxs then out:write(string.format("%.9f E 0 0\n", t)); out:close(); m:exit() end
    return
  end
  if firstkey and not parked then parked = true; park() end
  if not swapped and t > swapat + 5 then
    out:write(string.format("%.9f E 0 0\n", t)); out:close(); m:exit()
  elseif swapped and (t - t0 > maxs or (firstkey and t - last > 4) or (not firstkey and t - t0 > 10)) then
    out:write(string.format("%.9f E 0 0\n", t)); out:close(); m:exit()
  end
end)
