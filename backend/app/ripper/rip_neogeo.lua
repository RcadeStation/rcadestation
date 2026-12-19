-- RcadeStation rip logger for SNK Neo-Geo (MVS): Z80 + YM2610 (FM, SSG, ADPCM-A, ADPCM-B).
-- Env: RIP_CMD (sound command, hex), RIP_OUT (event log path), RIP_MAX (seconds after the command),
--      RIP_DUMP=1 (also write the ADPCM sample ROMs to RIP_OUT.pcma / .pcmb).
-- Log lines: "<seconds> A|B <reg hex> <data hex>" for YM2610 port 0 / port 1 writes; C = command sent; E = end.
if rip_running then return end   -- MAME runs this again if the machine resets: keep the first run's log
rip_running = true
local m = manager.machine
local cmd = tonumber(os.getenv("RIP_CMD"), 16)
local maxs = tonumber(os.getenv("RIP_MAX") or "600")
local outp = os.getenv("RIP_OUT")
local out = io.open(outp, "wb")
local maincpu = m.devices[":maincpu"]
local main = maincpu.spaces["program"]
local last_note = 0
local addr = {0, 0}
local function now() return m.time:as_double() end
local function ev(kind, a, d) out:write(string.format("%.9f %s %x %x\n", now(), kind, a, d)) end

-- YM2610 sits on Z80 ports 4 (address 0) / 5 (data 0) / 6 (address 1) / 7 (data 1)
ymtap = m.devices[":audiocpu"].spaces["io"]:install_write_tap(0x0000, 0xffff, "ym", function(off, data, mask)
  local p = off & 0xff
  if p < 4 or p > 7 then return end
  local port = (p >> 1) & 1
  if p & 1 == 0 then addr[port + 1] = data; return end
  local a = addr[port + 1]
  ev(port == 0 and "A" or "B", a, data)
  if (port == 0 and a == 0x28 and (data & 0xf0) ~= 0)            -- FM key on
     or (port == 1 and a == 0x00 and (data & 0x80) == 0 and (data & 0x3f) ~= 0)   -- ADPCM-A key on
     or (port == 0 and a == 0x10 and (data & 0x80) ~= 0) then    -- ADPCM-B start
    last_note = now()
  end
end)

if os.getenv("RIP_DUMP") == "1" then   -- the sample ROMs, for the VGM's data blocks
  for tag, r in pairs(m.memory.regions) do
    local kind = tag:match(":ymsnd:adpcm([ab])$")
    if kind then
      local f = io.open(outp .. ".pcm" .. kind, "wb")
      local chunk = {}
      for i = 0, r.size - 1 do
        chunk[#chunk + 1] = string.char(r:read_u8(i))
        if #chunk == 65536 then f:write(table.concat(chunk)); chunk = {} end
      end
      f:write(table.concat(chunk)); f:close()
    end
  end
end

-- park the 68000 in a loop in work RAM with interrupts off: the game sends no more sound commands
local function park()
  main:write_u16(0x10fff0, 0x60fe)          -- BRA.S *
  maincpu.state["SR"].value = 0x2700
  maincpu.state["PC"].value = 0x10fff0
end

-- The game boots and sets up its sound driver itself (01/03 from the BIOS, the logo tune 02, then
-- init codes like 04/07 that differ per driver). Its first command from 0x10 up is its first real
-- sound: the 68000 is parked on the spot and that command is swapped for the game's last init code
-- (harmless, and some drivers ignore commands right after init); ours follows half a second later.
local stage, t0, init, pre = 0, 0, 0x03, {}
local wait = tonumber(os.getenv("RIP_WAIT") or "0.5")   -- after the init code, before ours
cmdtap = main:install_write_tap(0x320000, 0x320001, "cmd", function(off, data, mask)
  local c = (mask & 0xff00) ~= 0 and (data >> 8) & 0xff or data & 0xff
  if stage == 0 and c >= 0x10 and now() > 1 then
    stage = 1; t0 = now()
    park()
    local sw = os.getenv("RIP_SWAP")
    if sw then sw = tonumber(sw, 16) else sw = init end
    pre = {}
    for h in (os.getenv("RIP_PRE") or ""):gmatch("%x+") do pre[#pre + 1] = tonumber(h, 16) end
    return (sw << 8) | sw
  elseif stage == 0 and c >= 0x04 then
    init = c
  elseif stage == 1 then
    out:write(string.format("%.9f X %x 0\n", now(), c))   -- should never happen: the 68000 is parked
  end
end)

sub = emu.add_machine_frame_notifier(function()
  local t = now()
  if stage >= 1 then main:write_u8(0x300001, 0) end   -- feed the watchdog
  if stage == 1 and t > t0 + wait and #pre > 0 then
    main:write_u8(0x320000, table.remove(pre, 1)); t0 = t
  elseif stage == 1 and t > t0 + wait then
    stage = 2; t0 = t; last_note = t
    out:write(string.format("%.9f C %x 0\n", t, cmd)); main:write_u8(0x320000, cmd)
  elseif stage == 2 then
    if t - t0 > maxs or t - last_note > 4 then
      out:write(string.format("%.9f E 0 0\n", t)); out:close(); m:exit()
    end
  elseif t > 90 then             -- the game never sent a sound command
    out:write(string.format("%.9f E 0 0\n", t)); out:close(); m:exit()
  end
end)
