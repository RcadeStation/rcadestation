-- RcadeStation rip logger for the PC Engine / TurboGrafx-16 (HuC6280's PSG). The music driver runs in an
-- interrupt; the game asks it for songs through a byte of RAM.
-- Env: RIP_OUT (log path), RIP_MAX (seconds after the command), RIP_CMD.
--   RIP_DISCOVER=1: log each RAM byte's first 16 changes (M <address> <value>) and the PSG's notes
--     (K <channel>), for RIP_MAX seconds of attract mode.
--   RIP_RAM (offset in the 8 KB of RAM, hex) + RIP_RVAL + RIP_SWAPAT: the game's write of that value at
--     that time carries our command instead. At the song's first note the CPU parks on a "JMP *" in the
--     cartridge as it's mapped then, interrupts on.
-- Log lines: "<seconds> H <register 0-9> <value>" PSG, C = command, E = end.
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
local out = io.open(os.getenv("RIP_OUT"), "wb")
local cpu = m.devices[":maincpu"]
local prog = cpu.spaces["program"]
local function now() return m.time:as_double() end

local t0, last, firstkey, swapped, parked = nil, 0, nil, false, false
local sel, ctrl, on = 0, {}, {}
local function note(ch)
  if discover then out:write(string.format("%.6f K %x\n", now(), ch))
  elseif t0 then last = now(); if not firstkey then firstkey = now() end end
end
-- (global: a tap whose handle is collected stops)
tpsg = prog:install_write_tap(0x1fe800, 0x1febff, "psg", function(off, data)
  local r = off & 0x0f
  if r > 9 then return end
  data = data & 0xff
  if not discover then out:write(string.format("%.9f H %x %x\n", now(), r, data)) end
  if r == 0 then sel = data & 7
  elseif r == 4 then
    local was = on[sel]
    on[sel] = data & 0x80 ~= 0 and data & 0x40 == 0 and data & 0x1f ~= 0
    if on[sel] and not was then note(sel) end
  elseif r == 3 and on[sel] then note(sel) end       -- a new pitch on a sounding channel
end)

if discover then
  local cnt, lastv = {}, {}
  tram = prog:install_write_tap(0x1f0000, 0x1f1fff, "ram", function(off, data)
    local a = off - 0x1f0000
    data = data & 0xff
    if lastv[a] == data then return end
    lastv[a] = data
    local c = (cnt[a] or 0) + 1
    cnt[a] = c
    if c <= 16 then out:write(string.format("%.6f M %x %x\n", now(), a, data)) end
  end)
elseif ram >= 0 then
  tram = prog:install_write_tap(0x1f0000, 0x1f1fff, "swap", function(off, data)
    if off - 0x1f0000 ~= ram or parked then return end
    if not swapped and now() >= swapat - 0.0005 and (data & 0xff) == rval then
      swapped = true; t0 = now(); last = t0
      out:write(string.format("%.9f C %x 0\n", t0, cmd))
      return give()
    elseif swapped and (data & 0xff) == rval then
      return give()
    end
  end)
end

-- Parking: the frame notifier runs while an interrupt is under way, often in the middle of the music
-- driver; moving PC there drops the rest of that frame's update and leaves channels out of step with each
-- other (Phantasy Star on the Master System). So at the next interrupt's vector fetch (return address and
-- P already pushed, on the stack page at $2100 = RAM page F8; the main program's pages still mapped) the
-- return address becomes a loop: the handler finishes and RTI lands in it. (No interrupt in 10 frames:
-- the old way)
local function find_loop()
  -- a loop in a ROM page as mapped now: JMP to itself (4C lo hi) or BRA to itself (80 FE)
  for page = 2, 7 do
    local mpr = cpu.state["MPR" .. page].value
    if mpr < 0x80 then
      local base = mpr << 13
      for i = 0, 0x1ffd do
        local a = (page << 13) | i
        local b0 = prog:read_u8(base + i)
        if (b0 == 0x4c and prog:read_u8(base + i + 1) == (a & 0xff) and prog:read_u8(base + i + 2) == (a >> 8))
            or (b0 == 0x80 and prog:read_u8(base + i + 1) == 0xfe) then
          return a, 1
        end
      end
    end
  end
  -- none: a BRA to itself at the bottom of the stack page ($2100, page 1 = RAM; the stack grows
  -- down from the top, interrupts push only a few bytes)
  if cpu.state["MPR1"].value == 0xf8 then
    prog:write_u8(0x1f0100, 0x80); prog:write_u8(0x1f0101, 0xfe)
    return 0x2100, 2
  end
end
park_want, park_frames = false, 0
local function on_vector()
  if not park_want then return end
  park_want = false
  local a, how = find_loop()
  if not a then out:write(string.format("%.9f Z 0 0\n", now())); return end
  local sp = cpu.state["S"].value & 0xff
  prog:write_u8(0x1f0100 + ((sp + 2) & 0xff), a & 0xff)
  prog:write_u8(0x1f0100 + ((sp + 3) & 0xff), a >> 8)
  out:write(string.format("%.9f Z %x %d\n", now(), a, how))
end
local function park()
  park_want = true
  -- (vectors FFF6-FFFD: IRQ2, VDC, timer, NMI; logical page 7, the same in every handler)
  local base = (cpu.state["MPR7"].value << 13) | 0x1ff6
  tvec = prog:install_read_tap(base, base + 7, "rip_vec", function(off, data)
    if (off & 1) == 0 then on_vector() end
    return data
  end)
end
local function park_late()
  if not park_want then return end
  park_frames = park_frames + 1
  if park_frames < 10 then return end
  park_want = false
  local a, how = find_loop()
  if not a then out:write(string.format("%.9f Z 0 0\n", now())); return end
  cpu.state["PC"].value = a
  cpu.state["P"].value = cpu.state["P"].value & ~0x04
  out:write(string.format("%.9f Z %x %d\n", now(), a, how + 2))
end

sub = emu.add_machine_frame_notifier(function()
  local t = now()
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
