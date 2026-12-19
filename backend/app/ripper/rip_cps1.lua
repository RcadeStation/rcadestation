-- RcadeStation rip logger for Capcom CPS1 (Z80 + YM2151 + OKI6295; not the QSound boards).
-- Env: RIP_CMD (sound command, hex), RIP_OUT (event log path), RIP_MAX (seconds after the command),
--      RIP_HOLD (when to stop the 68000: the sound driver is up by then), RIP_DUMP=1 (also write the
--      OKI sample ROM to RIP_OUT.oki), RIP_MODE (2: the later driver, Mega Man's, see below).
-- Log lines: "<seconds> Y <reg hex> <data hex>" YM2151; "O 0 <byte>" OKI6295 command byte;
-- "O c <0|1>" OKI pin 7; C = command sent; E = end.
if rip_running then return end   -- MAME runs this again if the machine resets: keep the first run's log
rip_running = true
local m = manager.machine
local cmd = tonumber(os.getenv("RIP_CMD"), 16)
local maxs = tonumber(os.getenv("RIP_MAX") or "600")
local hold = tonumber(os.getenv("RIP_HOLD") or "3")
local outp = os.getenv("RIP_OUT")
local out = io.open(outp, "wb")
local maincpu = m.devices[":maincpu"]
local main = maincpu.spaces["program"]
local last_note, ymaddr, oki_phrase = 0, 0, false
local function now() return m.time:as_double() end
local function ev(kind, a, d) out:write(string.format("%.9f %s %x %x\n", now(), kind, a, d)) end

-- the sound CPU's chips: 0xF000/1 YM2151 address/data, 0xF002 OKI6295, 0xF006 OKI pin 7
ztap = m.devices[":audiocpu"].spaces["program"]:install_write_tap(0xf000, 0xf007, "snd", function(off, data, mask)
  local r = off & 0xf
  if r == 0 then ymaddr = data
  elseif r == 1 then
    ev("Y", ymaddr, data)
    if ymaddr == 0x08 and (data & 0x78) ~= 0 then last_note = now() end
  elseif r == 2 then
    ev("O", 0, data)
    if oki_phrase then
      oki_phrase = false
      if (data & 0xf0) ~= 0 then last_note = now() end   -- the voices that start the phrase
    elseif (data & 0x80) ~= 0 then oki_phrase = true end
  elseif r == 6 then ev("O", 0xc, data & 1) end
end)

if os.getenv("RIP_DUMP") == "1" then   -- the sample ROM, for the VGM's data block
  local r = m.memory.regions[":oki"]
  if r then
    local f = io.open(outp .. ".oki", "wb")
    local chunk = {}
    for i = 0, r.size - 1 do
      chunk[#chunk + 1] = string.char(r:read_u8(i))
      if #chunk == 65536 then f:write(table.concat(chunk)); chunk = {} end
    end
    f:write(table.concat(chunk)); f:close()
  end
end

-- park the 68000 in a loop in work RAM with interrupts off: the game sends no more sound commands
local function park()
  main:write_u16(0xfffff0, 0x60fe)          -- BRA.S *
  maincpu.state["SR"].value = 0x2700
  maincpu.state["PC"].value = 0xfffff0
end

-- The first driver: the latch holds a code until the game writes FF (idle) a frame later; F0 stops
-- everything. The later one (RIP_MODE=2): the code at 0x800180 and 0 (music) at 0x800188, then 0 and
-- FFFF (idle) a frame later; F0F0 at 0x800188 stops everything.
local mode2 = os.getenv("RIP_MODE") == "2"
local function send(a, b) main:write_u16(0x800180, a); if mode2 then main:write_u16(0x800188, b) end end
local function stop() if mode2 then main:write_u16(0x800188, 0xf0f0) else main:write_u16(0x800180, 0xf0) end end
local function idle() if mode2 then send(0, 0xffff) else send(0xff) end end
local stage, t0 = 0, 0
sub = emu.add_machine_frame_notifier(function()
  local t = now()
  if stage == 0 and t > hold then park(); stop(); stage = 1; t0 = t
  elseif stage == 1 and t > t0 + 0.1 then idle(); stage = 2; t0 = t
  elseif stage == 2 and t > t0 + 0.5 then
    out:write(string.format("%.9f C %x 0\n", t, cmd)); send(mode2 and cmd * 0x101 or cmd, 0)
    stage = 3; t0 = t; last_note = t
  elseif stage == 3 and t > t0 + 0.1 then idle(); stage = 4
  elseif stage == 4 and (t - t0 > maxs or t - last_note > 4) then
    out:write(string.format("%.9f E 0 0\n", t)); out:close(); m:exit()
  end
end)
