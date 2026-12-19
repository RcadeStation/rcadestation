-- RcadeStation rip logger for the Sega Mega Drive (YM2612 + SN76489), games whose sound driver runs on
-- the Z80 (SMPS Z80, GEMS and most others; the 68000 only drops a song number into the Z80's RAM).
-- and games whose driver runs on the 68000 itself (SMPS 68k: Shinobi III, Gunstar Heroes, Phantasy Star IV).
-- Env: RIP_OUT (log path), RIP_MAX (seconds after the command).
--   RIP_DISCOVER=1: no command; log the 68000's small writes into Z80 RAM (W <addr> <byte>), every
--     YM2612 key-on with who wrote it (K z|m <byte>), and the 68000 RAM bytes read every frame with their
--     writes (I <addr> <writes> <frame>:<byte>@<pc>...) for RIP_MAX seconds of the game's attract mode.
--   RIP_QUEUE (Z80 address, hex), RIP_CMD (hex), RIP_AT (seconds): at RIP_AT the 68000 is parked,
--     the Z80 bus released and the command written to the queue byte.
--   RIP_SWAP (Z80 address) + RIP_SWAPAT (seconds): drivers that take several bytes per request (GEMS's
--     command ring, Konami's flag + command): the game's own first request goes ahead, the byte at RIP_SWAP
--     written at RIP_SWAPAT carries our command instead, and the 68000 parks at the end of that frame.
--   RIP_RAMQ (68000 RAM address) instead of RIP_QUEUE: the command goes there and the 68000 parks on
--     RIP_PARK (a BRA.S * in the cartridge) with interrupts on, so the driver keeps running from the
--     vertical blank (a loop in RAM would be under the stack the interrupts push to).
-- Log lines: "<seconds> A|B <reg> <data>" YM2612 port 0/1 (from power-on, so the chip's setup is known),
-- "P 0 <byte>" SN76489, C = command sent, E = end.
if rip_running then return end
rip_running = true
local m = manager.machine
local discover = os.getenv("RIP_DISCOVER") == "1"
local cmd, q = tonumber(os.getenv("RIP_CMD") or "0", 16), tonumber(os.getenv("RIP_QUEUE") or "0", 16)
local swap, swapat = tonumber(os.getenv("RIP_SWAP") or "-1", 16), tonumber(os.getenv("RIP_SWAPAT") or "0")
local swapped, parked = false, false
local ramq, park = tonumber(os.getenv("RIP_RAMQ") or "0", 16), tonumber(os.getenv("RIP_PARK") or "0", 16)
local at, maxs = tonumber(os.getenv("RIP_AT") or "4"), tonumber(os.getenv("RIP_MAX") or "60")
local out = io.open(os.getenv("RIP_OUT"), "wb")
local cpu = m.devices[":maincpu"]
local main = cpu.spaces["program"]
local z = m.devices[":genesis_snd_z80"].spaces["program"]
local function now() return m.time:as_double() end
local t0, last = nil, 0
local ya = {0, 0}

local function ym(src, a, d)
  local p = (a >> 1) & 1
  if a & 1 == 0 then ya[p + 1] = d; return end
  local on = p == 0 and ya[1] == 0x28 and (d & 0xf0) ~= 0
  if discover then
    if on then out:write(string.format("%.6f K %s %x\n", now(), src, d)) end
    return
  end
  out:write(string.format("%.9f %s %x %x\n", now(), p == 0 and "A" or "B", ya[p + 1], d))
  if t0 and on then last = now() end
end
local function psg(d)
  if discover then return end
  out:write(string.format("%.9f P 0 %x\n", now(), d))
  if t0 and d & 0x90 == 0x90 and d & 0x0f ~= 0x0f then last = now() end   -- a channel's volume up
end
tz = z:install_write_tap(0x4000, 0x4003, "zym", function(off, data) ym("z", off - 0x4000, data) end)
tzp = z:install_write_tap(0x7f11, 0x7f11, "zpsg", function(off, data) psg(data) end)
tm = main:install_write_tap(0xa04000, 0xa04003, "mym", function(off, data, mask)
  if mask & 0xff00 ~= 0 then ym("m", off - 0xa04000, data >> 8) end
  if mask & 0x00ff ~= 0 then ym("m", off - 0xa04000 + 1, data & 0xff) end
end)
tmp = main:install_write_tap(0xc00010, 0xc00011, "mpsg", function(off, data, mask) if mask & 0xff ~= 0 then psg(data & 0xff) end end)

if discover then
  -- 68000 -> Z80 RAM; a frame with many writes is the driver or its data being uploaded
  local frame, n, buf = -1, 0, {}
  local zlast, zn = {}, {}
  tw = main:install_write_tap(0xa00000, 0xa01fff, "zram", function(off, data, mask)
    local f = math.floor(now() * 60)
    if f ~= frame then
      if n <= 16 then for _, s in ipairs(buf) do out:write(s) end end
      frame, n, buf = f, 0, {}
    end
    local a = off - 0xa00000
    local function one(ad, v)
      n = n + 1
      if n <= 16 then buf[#buf + 1] = string.format("%.6f W %x %x\n", now(), ad, v) end
      -- and each byte's first 24 changes, whatever else the frame wrote (Sonic & Knuckles writes to Z80
      -- RAM every frame): V lines, for when the W lines show no request
      if zlast[ad] ~= v then
        zlast[ad] = v
        zn[ad] = (zn[ad] or 0) + 1
        if zn[ad] <= 24 then out:write(string.format("%.6f V %x %x\n", now(), ad, v)) end
      end
    end
    if mask & 0xff00 ~= 0 then one(a, data >> 8) end
    if mask & 0x00ff ~= 0 then one(a + 1, data & 0xff) end
  end)
  -- 68000 RAM: which bytes something reads every frame (a driver polling its queue), and their writes
  local pcs, frame = cpu.state["PC"], 0
  local reads, lastread, rw = {}, {}, {}
  dfr = emu.add_machine_frame_notifier(function() frame = frame + 1 end)
  trr = main:install_read_tap(0xff0000, 0xffffff, "ramr", function(off, data, mask)
    local a = off & 0xfffe
    if lastread[a] ~= frame then lastread[a] = frame; reads[a] = (reads[a] or 0) + 1 end
  end)
  trw = main:install_write_tap(0xff0000, 0xffffff, "ramw", function(off, data, mask)
    local a = off & 0xfffe
    local function one(ad, v)
      local e = rw[ad]; if not e then e = {n = 0}; rw[ad] = e end
      e.n = e.n + 1
      if e.n <= 400 then e[#e + 1] = frame .. ":" .. string.format("%x@%x", v, pcs.value) end
    end
    if mask & 0xff00 ~= 0 then one(a, data >> 8) end
    if mask & 0x00ff ~= 0 then one(a + 1, data & 0xff) end
  end)
  function dump_ram()
    for a, e in pairs(rw) do
      if e.n <= 400 and (reads[a & 0xfffe] or 0) >= frame * 0.5 then
        out:write(string.format("I %x %d %s\n", 0xff0000 + a, e.n, table.concat(e, " ")))
      end
    end
  end
end

if swap >= 0 then
  -- the game's own request, its song byte swapped for ours as the 68000 writes it into Z80 RAM
  local base = 0xa00000 + (swap & ~1)
  tsw = main:install_write_tap(base, base + 1, "swap", function(off, data, mask)
    if swapped or now() < swapat - 0.002 then return end
    local hi = (swap & 1) == 0
    if hi and mask & 0xff00 ~= 0 then
      swapped = true; t0 = now(); last = t0
      out:write(string.format("%.9f C %x 0\n", t0, cmd))
      return (data & 0x00ff) | (cmd << 8)
    elseif not hi and mask & 0x00ff ~= 0 then
      swapped = true; t0 = now(); last = t0
      out:write(string.format("%.9f C %x 0\n", t0, cmd))
      return (data & 0xff00) | cmd
    end
  end)
end
sub = emu.add_machine_frame_notifier(function()
  local t = now()
  if swap >= 0 then
    if swapped and not parked then           -- the game finishes its request this frame; then it rests
      parked = true
      main:write_u16(0xfffff0, 0x60fe)
      cpu.state["SR"].value = 0x2700
      cpu.state["PC"].value = 0xfffff0
      main:write_u16(0xa11100, 0x0000)
    elseif not swapped and t > swapat + 5 then
      out:write(string.format("%.9f E 0 0\n", t)); out:close(); m:exit()
    elseif swapped and (t - t0 > maxs or t - last > 4) then
      out:write(string.format("%.9f E 0 0\n", t)); out:close(); m:exit()
    end
    return
  end
  if discover then
    if t > maxs then dump_ram(); out:write(string.format("%.9f E 0 0\n", t)); out:close(); m:exit() end
  elseif not t0 and t >= at and ramq ~= 0 then
    if os.getenv("RIP_NOCMD") ~= "1" then main:write_u8(ramq, cmd) end   -- (a baseline: what plays anyway)
    cpu.state["SR"].value = 0x2000
    cpu.state["PC"].value = park
    t0 = t; last = t
    out:write(string.format("%.9f C %x 0\n", t, cmd))
  elseif not t0 and t >= at then
    main:write_u16(0xfffff0, 0x60fe)          -- BRA.S *, in work RAM
    cpu.state["SR"].value = 0x2700
    cpu.state["PC"].value = 0xfffff0
    main:write_u16(0xa11100, 0x0000)          -- give the Z80 its bus back
    if os.getenv("RIP_NOCMD") ~= "1" then z:write_u8(q, cmd) end
    t0 = t; last = t
    out:write(string.format("%.9f C %x 0\n", t, cmd))
  elseif t0 and (t - t0 > maxs or t - last > 4) then
    out:write(string.format("%.9f E 0 0\n", t)); out:close(); m:exit()
  end
end)
