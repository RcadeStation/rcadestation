-- RcadeStation rip logger for Sega System 16B (Z80 + YM2151 + uPD7759 in slave mode).
-- Env: RIP_CMD (sound command, hex), RIP_OUT (event log path), RIP_MAX (seconds after the command),
--      RIP_AFTER (the first command the game sends after this many seconds is swapped for ours).
-- The 68000 sends commands through the 315-5195 mapper, which a script can't write to, so the sound
-- CPU's read of the command latch is answered with our command instead, from the game's first command
-- once the sound has been quiet for a second (Alien Syndrome plays a 5 s jingle at power-on, which
-- would play on under ours) — a latch keeps its value, so every later read gets ours too — and the
-- 68000 is parked.
-- Log lines: "<seconds> Y <reg hex> <data hex>" YM2151; "U 0 <0|1>" uPD7759 /RESET, "U 1 <0|1>" START,
-- "U 2 <byte>" a sample byte the Z80 feeds it; C = command swapped in; E = end.
if rip_running then return end   -- MAME runs this again if the machine resets: keep the first run's log
rip_running = true
local m = manager.machine
local cmd = tonumber(os.getenv("RIP_CMD"), 16)
local maxs = tonumber(os.getenv("RIP_MAX") or "600")
local after = tonumber(os.getenv("RIP_AFTER") or "1")
local out = io.open(os.getenv("RIP_OUT"), "wb")
local maincpu = m.devices[":maincpu"]
local main = maincpu.spaces["program"]
local z = m.devices[":soundcpu"].spaces["io"]
local last_note, ymaddr, t0, swapped, heard = 0, 0, nil, false, 0
local start, reset = 0, 1
local function now() return m.time:as_double() end
local function ev(kind, a, d) out:write(string.format("%.9f %s %x %x\n", now(), kind, a, d)) end

-- the sound CPU's ports (each mirrored over 64): 00/01 YM2151, 40 uPD7759 control, 80 uPD7759 data
ztap = z:install_write_tap(0x00, 0xbf, "snd", function(off, data, mask)
  local p = off & 0xc0
  if p == 0x00 then
    if off & 1 == 0 then ymaddr = data
    else
      ev("Y", ymaddr, data)
      if ymaddr == 0x08 and (data & 0x78) ~= 0 then last_note = now(); heard = now() end
    end
  elseif p == 0x40 then
    -- START first, then /RESET, as the board does: a sample doesn't start if both drop at once
    local s, r = (data & 0x80) ~= 0 and 1 or 0, (data & 0x40) ~= 0 and 1 or 0
    if s ~= start then ev("U", 1, s); start = s; if s == 1 and reset == 1 then last_note = now(); heard = now() end end
    if r ~= reset then ev("U", 0, r); reset = r end
  else
    ev("U", 2, data)
  end
end)

local function park()
  main:write_u16(0xfffff0, 0x60fe)          -- BRA.S *, in work RAM
  maincpu.state["SR"].value = 0x2700
  maincpu.state["PC"].value = 0xfffff0
end

ltap = z:install_read_tap(0xc0, 0xff, "latch", function(off, data, mask)
  if swapped then return cmd end
  if now() > after and now() - heard > 1 then
    swapped = true; park(); t0 = now(); last_note = t0
    out:write(string.format("%.9f C %x 0\n", t0, cmd))
    return cmd
  end
  return data
end)

sub = emu.add_machine_frame_notifier(function()
  local t = now()
  if not swapped and t > after + 90 then   -- the game never sent a command
    out:write(string.format("%.9f E 0 0\n", t)); out:close(); m:exit()
  elseif swapped and (t - t0 > maxs or t - last_note > 4) then
    out:write(string.format("%.9f E 0 0\n", t)); out:close(); m:exit()
  end
end)
