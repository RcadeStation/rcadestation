-- RcadeStation rip logger for Sega Out Run hardware (Z80 + YM2151 + SegaPCM).
-- Env: RIP_CMD (sound command, hex), RIP_OUT (event log path), RIP_MAX (seconds after the command)
local m = manager.machine
local cmd = tonumber(os.getenv("RIP_CMD"), 16)
local maxs = tonumber(os.getenv("RIP_MAX") or "600")
local wdog = tonumber(os.getenv("RIP_WDOG") or "140060", 16)   -- watchdog: where the game maps the I/O chip, per game
local hold = tonumber(os.getenv("RIP_HOLD") or "1.0")       -- when to stop the game, before it sends sound of its own
local out = io.open(os.getenv("RIP_OUT"), "wb")
local main = m.devices[":maincpu"].spaces["program"]
local scpu = m.devices[":soundcpu"]
local t0 = nil; local last_note = 0; local ymaddr = 0
local function ev(kind, a, d) out:write(string.format("%.9f %s %x %x\n", m.time:as_double(), kind, a, d)) end
ymtap = scpu.spaces["io"]:install_write_tap(0x00, 0x3f, "ym", function(off, data, mask)
  if off & 1 == 0 then ymaddr = data else
    ev("Y", ymaddr, data)
    if ymaddr == 0x08 and (data & 0x78) ~= 0 then last_note = m.time:as_double() end
  end
end)
pcmtap = scpu.spaces["program"]:install_write_tap(0xf000, 0xf7ff, "pcm", function(off, data, mask)
  ev("P", off & 0xff, data)
  if (off & 0x87) == 0x86 and (data & 1) == 0 then last_note = m.time:as_double() end
end)
-- the PCM sample ROM, for the VGM's data block
local r = m.memory.regions[":pcm"]
local rf = io.open(os.getenv("RIP_OUT") .. ".pcm", "wb")
for i = 0, r.size - 1 do rf:write(string.char(r:read_u8(i))) end
rf:close()
local stage = 0
sub = emu.add_machine_frame_notifier(function()
  local t = m.time:as_double()
  if stage >= 1 then main:write_u16(wdog, 0) end   -- feed the watchdog (RIP_WDOG), the main CPU is held
  if stage == 0 and t > hold then main:write_u8(0xFFFF05, 3); stage = 1          -- hold the main CPU in reset: no more game sound traffic
  elseif stage == 1 and t > hold + 0.5 then out:write(string.format("%.9f C %x 0\n", t, cmd)); main:write_u8(0xFFFF07, cmd); t0 = t; last_note = t; stage = 2
  elseif stage == 2 and (t - t0 > maxs or t - last_note > 4) then out:write(string.format("%.9f E 0 0\n", t)); out:close(); m:exit() end
end)
