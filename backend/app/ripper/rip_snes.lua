-- RcadeStation rip logger for the Super Nintendo (SPC700 + S-DSP). A song is ripped as an SPC file: a
-- snapshot of the sound chip's RAM, DSP registers and CPU registers, which plays on its own.
-- Env: RIP_OUT (log path), RIP_MAX (seconds after the command).
--   RIP_DISCOVER=1: log the main CPU's changes to the four APU ports (W <port> <value>) outside data
--     uploads, and the DSP key-ons (K <voices>), for RIP_MAX seconds of attract mode.
--     With it, the main CPU's work RAM: each byte's first 16 changes (M <address> <value>).
--   RIP_SWAP (port 0-3) + RIP_SWAPAT (seconds) + RIP_CMD: the game's own request on that port, written at
--     RIP_SWAPAT, carries our command instead.
--   RIP_WRAM (work RAM address, hex) + RIP_WVAL (the game's value) + RIP_SWAPAT: the same with the byte
--     where the game keeps the song number before its sound code sends it (Square's drivers upload
--     the song's data with it: the game's own code then does all of that for our song). RIP_SPC: where to write the snapshot, taken at the last
--     frame before the song's first key-on; the main CPU is then parked so the game can't change the music.
-- Log lines: "<seconds> D <reg> <value>" DSP register writes (from power-on), C = command, E = end.
if rip_running then return end
rip_running = true
local m = manager.machine
local discover = os.getenv("RIP_DISCOVER") == "1"
local cmd = tonumber(os.getenv("RIP_CMD") or "0", 16)
-- RIP_NOCMD=1: a baseline: the same run with the game's own value left alone (what plays anyway)
local nocmd = os.getenv("RIP_NOCMD") == "1"
local function give() if nocmd then return nil end return cmd end
local swap, swapat = tonumber(os.getenv("RIP_SWAP") or "-1"), tonumber(os.getenv("RIP_SWAPAT") or "0")
local wram, wval = tonumber(os.getenv("RIP_WRAM") or "-1", 16), tonumber(os.getenv("RIP_WVAL") or "-1", 16)
local maxs = tonumber(os.getenv("RIP_MAX") or "60")
local spcpath = os.getenv("RIP_SPC")
local out = io.open(os.getenv("RIP_OUT"), "wb")
local main = m.devices[":maincpu"]
local mspace = main.spaces["program"]
local smp = m.devices[":soundcpu"]
local z = smp.spaces["program"]
local aram = m.memory.shares[":aram"]
local function now() return m.time:as_double() end

local dsp, dsel = {}, 0          -- shadow of the DSP registers (reading them back through $F3 would disturb the chip)
for i = 0, 127 do dsp[i] = 0 end
local regs = {}                  -- the SMP's control and timer registers ($F0-$FF), as written
for i = 0xf0, 0xff do regs[i] = 0 end
local ports = {0, 0, 0, 0}       -- what the main CPU last wrote to each APU port
local t0, last, firstkey, swapped, parked, snap, orig = nil, 0, nil, false, false, nil, nil
local keyed                -- the first key-on, audible or not
local take                 -- (below; the DSP tap snapshots with it)
-- a key-on of a voice that has a volume (a driver may key notes at volume 0 until the game sets one)
function loud(kon)
  for v = 0, 7 do
    if kon >> v & 1 == 1 and ((dsp[v * 16] or 0) ~= 0 or (dsp[v * 16 + 1] or 0) ~= 0) then return true end
  end
  return false
end

tz = z:install_write_tap(0xf0, 0xff, "smpio", function(off, data)
  regs[off] = data
  if off == 0xf1 then
    -- the sound CPU clearing its input ports (what the main CPU wrote reads 0 from now on): a driver
    -- that takes any non-zero port as a command clears them once done (Final Fantasy III). Kept as the
    -- main CPU left them, the snapshot ran its last command over and over, and played nothing
    if data & 0x10 ~= 0 then ports[1] = 0; ports[2] = 0 end
    if data & 0x20 ~= 0 then ports[3] = 0; ports[4] = 0 end
  end
  if off == 0xf2 then dsel = data & 0x7f
  elseif off == 0xf3 then
    dsp[dsel] = data
    if discover then
      if dsel == 0x4c and data ~= 0 and loud(data) then out:write(string.format("%.6f K %x\n", now(), data)) end
    else
      out:write(string.format("%.9f D %x %x\n", now(), dsel, data))
      if dsel == 0x4c and data ~= 0 and t0 then
        last = now()
        -- the song starts at its first AUDIBLE key-on: a keyed voice with a volume. Final Fantasy III's
        -- driver keys notes at volume 0 until the main CPU sends it a volume, after the song starts:
        -- parked at the first key-on, the CPU never did, and the rip was silent
        if not keyed then keyed = now() end
        if not firstkey and (loud(data) or now() > keyed + 3) then
          firstkey = now()
          -- the snapshot: the sound chip at this key-on, the key-on kept in its DSP registers (players
          -- start it on load). A frame earlier the main CPU can still be talking the song over with the
          -- sound CPU (Final Fantasy III): played back without it, nothing ever started
          if spcpath then snap = take() end
        end
      end
    end
  end
end)

-- the APU ports, in every bank the main CPU reaches them from
local frame, nport = 0, 0
local ring, rn = {}, 0      -- the main CPU's last 32 work RAM reads (discovery)
ptaps = {}           -- (global: a tap whose handle is collected stops)
local function porttap(off, data, mask)
  local p = off & 3
  nport = nport + 1
  if not discover and swap == p and not swapped and now() >= swapat - 0.0005 then
    swapped = true; t0 = now(); last = t0; orig = data
    out:write(string.format("%.9f C %x 0\n", t0, cmd))
    ports[p + 1] = give() or data
    return give()
  end
  if swapped and not parked and swap == p and data == orig then       -- the game repeating its request
    ports[p + 1] = give() or data
    return give()
  end
  if discover and nport <= 12 and data ~= ports[p + 1] then
    out:write(string.format("%.6f W %d %x\n", now(), p, data))
    if data ~= 0 and data ~= 0xff then          -- where the value came from: a recent read of it
      for i = 1, 32 do
        local r = ring[i]
        if r and (r & 0xff) == data then out:write(string.format("%.6f R %x %x\n", now(), r >> 8, data)) end
      end
    end
  end
  ports[p + 1] = data
end
for b = 0, 0x3f do ptaps[#ptaps + 1] = mspace:install_write_tap(b * 0x10000 + 0x2140, b * 0x10000 + 0x2143, "p" .. b, porttap) end
for b = 0x80, 0xbf do ptaps[#ptaps + 1] = mspace:install_write_tap(b * 0x10000 + 0x2140, b * 0x10000 + 0x2143, "q" .. b, porttap) end

-- work RAM: as 7E/7F sees it, and (the first 8 KB) through the mirrors in banks 00-3F and 80-BF
local function wramtap(name, fn)
  local t = {}
  t[1] = mspace:install_write_tap(0x7e0000, 0x7fffff, name, function(off, data) return fn(off - 0x7e0000, data) end)
  for b = 0, 0x3f do t[#t + 1] = mspace:install_write_tap(b * 0x10000, b * 0x10000 + 0x1fff, name .. b, function(off, data) return fn(off & 0x1fff, data) end) end
  for b = 0x80, 0xbf do t[#t + 1] = mspace:install_write_tap(b * 0x10000, b * 0x10000 + 0x1fff, name .. b, function(off, data) return fn(off & 0x1fff, data) end) end
  return t
end
if discover then
  local function rd(addr, data)
    rn = rn % 32 + 1
    ring[rn] = addr << 8 | data
  end
  rtaps = {}
  rtaps[1] = mspace:install_read_tap(0x7e0000, 0x7fffff, "rd", function(off, data) rd(off - 0x7e0000, data & 0xff) end)
  for b = 0, 0x3f do rtaps[#rtaps + 1] = mspace:install_read_tap(b * 0x10000, b * 0x10000 + 0x1fff, "rd" .. b, function(off, data) rd(off & 0x1fff, data & 0xff) end) end
  for b = 0x80, 0xbf do rtaps[#rtaps + 1] = mspace:install_read_tap(b * 0x10000, b * 0x10000 + 0x1fff, "re" .. b, function(off, data) rd(off & 0x1fff, data & 0xff) end) end
  local cnt, lastv = {}, {}
  wtaps = wramtap("disc", function(addr, data)
    if lastv[addr] == data then return end
    lastv[addr] = data
    local c = (cnt[addr] or 0) + 1
    cnt[addr] = c
    if c <= 16 then out:write(string.format("%.6f M %x %x\n", now(), addr, data)) end
  end)
elseif wram >= 0 and os.getenv("RIP_WREAD") == "1" then
  -- the game READS the song number there, set long before (Final Fantasy III asks for its title song
  -- again, at full volume, without writing $509E): at the swap time, while the byte still holds the
  -- game's value, it gets our command, for the game to read when it asks. (Written from the frame
  -- callback: a read tap on it missed the read in about a third of the runs.)
  wread = true
elseif wram >= 0 then
  wtaps = wramtap("swap", function(addr, data)
    if addr ~= wram or parked then return end
    if not swapped and now() >= swapat - 0.0005 and data == wval then
      swapped = true; t0 = now(); last = t0
      out:write(string.format("%.9f C %x 0\n", t0, cmd))
      return give()
    elseif swapped and data == wval then      -- the game setting it again before the song starts
      return give()
    end
  end)
end

function take()            -- (the local declared above)
  -- the chip as it is now (between instructions: a frame boundary)
  local s = smp.state
  local parts, buf = {}, {}
  for a = 0, 0xffff do
    buf[#buf + 1] = aram:read_u8(a)
    if #buf == 4096 then parts[#parts + 1] = string.char(table.unpack(buf)); buf = {} end
  end
  local ram = table.concat(parts)
  return {ram = ram, pc = s["PC"].value, a = s["A"].value, x = s["X"].value, y = s["Y"].value,
          p = s["P"].value, sp = s["S"].value, dsp = {table.unpack(dsp, 0, 127)}, io = {table.unpack(regs, 0xf0, 0xff)},
          ports = {ports[1], ports[2], ports[3], ports[4]}}
end
local function write_spc(sn)
  local f = io.open(spcpath, "wb")
  -- raw state; the Python side builds the SPC file (header, ID666, the RAM's $F0-$FF from the shadows)
  f:write(string.format("PC %x A %x X %x Y %x P %x SP %x\n", sn.pc, sn.a, sn.x, sn.y, sn.p, sn.sp))
  local d = {} for i = 1, 128 do d[i] = string.format("%02x", sn.dsp[i]) end
  f:write("DSP " .. table.concat(d) .. "\n")
  local r = {} for i = 1, 16 do r[i] = string.format("%02x", sn.io[i]) end
  f:write("IO " .. table.concat(r) .. "\n")
  f:write(string.format("PORTS %02x%02x%02x%02x\n", sn.ports[1], sn.ports[2], sn.ports[3], sn.ports[4]))
  f:write("RAM\n")
  f:write(sn.ram)
  f:close()
end

local function park()
  -- the main CPU: no more NMI/IRQ/HDMA, and a BRA to itself in work RAM, as bank 0 sees it ($1FF0)
  mspace:write_u8(0x004200, 0)
  mspace:write_u8(0x00420c, 0)
  mspace:write_u8(0x7e1ff0, 0x80); mspace:write_u8(0x7e1ff1, 0xfe)
  main.state["P"].value = main.state["P"].value | 0x04
  main.state["PB"].value = 0
  main.state["PC"].value = 0x1ff0
end

sub = emu.add_machine_frame_notifier(function()
  frame = frame + 1
  if wread and not swapped and now() >= swapat and mspace:read_u8(0x7e0000 + wram) == wval then
    swapped = true; t0 = now(); last = t0
    out:write(string.format("%.9f C %x 0\n", t0, cmd))
    if not nocmd then mspace:write_u8(0x7e0000 + wram, cmd) end
  end
  nport = 0
  local t = now()
  if discover then
    if t > maxs then out:write(string.format("%.9f E 0 0\n", t)); out:close(); m:exit() end
    return
  end
  if firstkey and not parked then
    parked = true
    if spcpath and snap then write_spc(snap) end
    park()
  end
  if not swapped and t > swapat + 5 then
    out:write(string.format("%.9f E 0 0\n", t)); out:close(); m:exit()
  elseif swapped and (t - t0 > maxs or (firstkey and t - last > 4) or (not firstkey and t - t0 > 10)) then
    out:write(string.format("%.9f E 0 0\n", t)); out:close(); m:exit()
  end
end)
