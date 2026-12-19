-- RcadeStation rip logger for the ColecoVision (SN76489 PSG on ports E0-FF). Nearly every game plays its
-- music through the BIOS's sound routines: SOUND_INIT (1FEE: HL = the game's song table, B = its voice
-- areas) and PLAY_IT (1FF1: B = a song number, one voice of a tune; a tune is a few numbers started in a
-- row). MAME runs with its debugger (no window) so breakpoints see those calls.
-- Env: RIP_OUT (log path), RIP_MAX (seconds after the command), RIP_CMD (the tune: an index into RIP_GROUPS).
--   RIP_DISCOVER=1: log the song table at SOUND_INIT ("T <number> <note list> <area>"), each PLAY_IT
--     ("Y <number>") and the PSG's note starts ("K <channel>"), for RIP_MAX seconds.
--   RIP_GROUPS ("1-3,4-5,..."): the tunes; RIP_SWAPAT (seconds): from then on, the game's next PLAY_IT
--     instead stops all sound (TURN_OFF_SOUND, 1FD6) and starts every voice of tune RIP_CMD, then the CPU
--     stays on a "JR $" (the NMI keeps the music going). RIP_NOCMD=1: the game's own call goes through.
--   RIP_PRESS ("<port>|<field>;..."), RIP_PRESS_FROM: buttons tapped in turn every 3 s while nothing
--     has played (the BIOS's skill screen wants a number; many games start their music on fire).
-- Log lines: "<seconds> P 0 <byte>" PSG, C = command, E = end.
if rip_running then return end
rip_running = true
local m = manager.machine
local discover = os.getenv("RIP_DISCOVER") == "1"
local cmd = tonumber(os.getenv("RIP_CMD") or "0", 16)
local nocmd = os.getenv("RIP_NOCMD") == "1"
local swapat = tonumber(os.getenv("RIP_SWAPAT") or "0")
local maxs = tonumber(os.getenv("RIP_MAX") or "60")
local out = io.open(os.getenv("RIP_OUT"), "wb")
local cpu = m.devices[":maincpu"]
local prog, iosp = cpu.spaces["program"], cpu.spaces["io"]
local dbg = cpu.debug
local function now() return m.time:as_double() end

local t0, last, firstkey, swapped = nil, 0, nil, false
local heard = false
local vol, latch = {15, 15, 15, 15}, 0
tio = iosp:install_write_tap(0xe0, 0xff, "psg", function(off, d)
  d = d & 0xff
  if not discover then out:write(string.format("%.9f P 0 %x\n", now(), d)) end
  -- (a held note gliding to new pitches is the tune going on too: ColecoVision voices often play that way)
  if t0 and not discover and (d & 0x90 == 0x80 or d & 0x80 == 0) and vol[latch + 1] ~= 15 then last = now() end
  if d & 0x80 ~= 0 then
    latch = d >> 5 & 3
    if d & 0x10 ~= 0 then
      local note = vol[latch + 1] == 15 and d & 0x0f ~= 0x0f
      vol[latch + 1] = d & 0x0f
      if note then
        if discover then heard = true; out:write(string.format("%.6f K %x\n", now(), latch))
        elseif t0 then last = now(); if not firstkey then firstkey = now() end end
      end
    end
  end
end)

-- a "JR $" (18 FE) in the cartridge, else in the BIOS: where our calls return to, between voices
local park
for a = 0x8000, 0xfffe do
  if prog:read_u8(a) == 0x18 and prog:read_u8(a + 1) == 0xfe then park = a; break end
end
if not park then
  for a = 0x0000, 0x1ffe do
    if prog:read_u8(a) == 0x18 and prog:read_u8(a + 1) == 0xfe then park = a; break end
  end
end

local groups = {}
for a, b in (os.getenv("RIP_GROUPS") or ""):gmatch("(%x+)-(%x+)") do groups[#groups + 1] = {tonumber(a, 16), tonumber(b, 16)} end

if discover then
  dbg:bpset(0x1fee, "", 'printf "RIPINIT %04x %02x",hl,b; g')
  dbg:bpset(0x1ff1, "", 'printf "RIPPLAY %02x",b; g')
elseif not nocmd and park and groups[cmd] then
  -- the game's next PLAY_IT call (once armed) becomes: TURN_OFF_SOUND, then PLAY_IT for each voice of our
  -- tune, the last returning to where the game's call would have; the game then runs on, and its later
  -- PLAY_IT / TURN_OFF_SOUND / SOUND_INIT calls do nothing (its sound effects would cut into the tune).
  -- Our calls go straight to the routines (the BIOS's entries are JPs), past the breakpoints.
  -- temp3: armed; temp2: 1 taking over, 2 done; temp0..temp1: voices to start; temp5: the game's return
  local function target(a) return prog:read_u8(a) == 0xc3 and prog:read_u16(a + 1) or a end
  local play, off = target(0x1ff1), target(0x1fd6)
  local g = groups[cmd]
  m.debugger:command(string.format("temp0 = 0x%x; temp1 = 0x%x; temp2 = 0; temp3 = 0", g[1], g[2]))
  dbg:bpset(0x1ff1, "temp3 == 1 && temp2 == 0",
            string.format('temp2 = 1; temp5 = w@sp; printf "RIPSWAP"; w@sp = 0x%x; pc = 0x%x; g', park, off))
  dbg:bpset(park, "temp2 == 1 && temp0 <= temp1",
            string.format('sp = sp - 2; w@sp = 0x%x + (temp0 == temp1) * (temp5 - 0x%x); temp2 = 1 + (temp0 == temp1); b = temp0; temp0 = temp0 + 1; pc = 0x%x; g',
                          park, park, play))
  for _, a in ipairs({0x1ff1, 0x1fd6, 0x1fee}) do
    dbg:bpset(a, "temp2 == 2", "pc = w@sp; sp = sp + 2; g")
  end
end

-- buttons (see above)
local presses = {}
for spec in (os.getenv("RIP_PRESS") or ""):gmatch("[^;]+") do
  local pt, fn = spec:match("^(.-)|(.*)$")
  local port = pt and m.ioport.ports[pt]
  local f = port and port.fields[fn]
  if f then presses[#presses + 1] = f end
end
local press_from = tonumber(os.getenv("RIP_PRESS_FROM") or "10")
local held
local function press_tick(t)
  local k = math.floor((t - press_from) / 3)
  local down = #presses > 0 and not heard and t >= press_from and not (not discover and swapped)
               and (t - press_from) - k * 3 < 0.1
  local f = down and presses[k % #presses + 1] or nil
  if held and held ~= f then held:clear_value(); held = nil end
  if f and not held then f:set_value(1); held = f end
end

local seen, armed, tabled = 0, false, false
sub = emu.add_machine_frame_notifier(function()
  local t = now()
  press_tick(t)
  local log = m.debugger.consolelog
  while seen < #log do
    seen = seen + 1
    local l = log[seen]
    if discover then
      local hl = l:match("RIPINIT (%x+)")
      if hl and not tabled then
        -- the table: 4 bytes a song (note list, voice area), until an entry that can't be one
        tabled = true
        local a = tonumber(hl, 16)
        for i = 0, 254 do
          local nl, ar = prog:read_u16(a + 4 * i), prog:read_u16(a + 4 * i + 2)
          if nl < 0x8000 or ar < 0x6000 or ar >= 0x8000 then break end
          out:write(string.format("%.6f T %x %x %x\n", t, i + 1, nl, ar))
        end
      end
      local b = l:match("RIPPLAY (%x+)")
      if b then out:write(string.format("%.6f Y %s\n", t, b)) end
    elseif l:match("RIPSWAP") and not swapped then
      swapped = true; t0 = t; last = t
      -- the game runs on (its main loop drives the sound routines), but its own code no longer writes
      -- the BIOS's sound pointers (7020-702B) or the voice areas (RIP_AREAS): its attract mode ending
      -- would clear them and stop our tune
      local lo, hi = (os.getenv("RIP_AREAS") or ""):match("(%x+)-(%x+)")
      lo, hi = lo and tonumber(lo, 16), hi and tonumber(hi, 16)
      tguard = prog:install_write_tap(0x7020, 0x73ff, "guard", function(off, data)
        local a = 0x7000 + (off & 0x3ff)
        if (a <= 0x702b or (lo and a >= lo and a <= hi)) and cpu.state["PC"].value >= 0x2000 then
          return prog:read_u8(a)
        end
      end)
      out:write(string.format("%.9f C %x 0\n", t, cmd))
    end
  end
  if discover then
    if t > maxs then out:write(string.format("%.9f E 0 0\n", t)); out:close(); m:exit() end
    return
  end
  if not armed and t >= swapat - 0.05 then
    armed = true
    if nocmd then swapped = true; t0 = t; last = t; out:write(string.format("%.9f C %x 0\n", t, cmd))
    else m.debugger:command("temp3 = 1") end
  end
  if not swapped and t > swapat + 5 then
    out:write(string.format("%.9f E 0 0\n", t)); out:close(); m:exit()
  elseif swapped and (t - t0 > maxs or (firstkey and t - last > 4) or (not firstkey and t - t0 > 10)) then
    out:write(string.format("%.9f E 0 0\n", t)); out:close(); m:exit()
  end
end)
