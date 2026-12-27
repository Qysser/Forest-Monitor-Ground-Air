-- ForestGuard camera -> MicoAir SD bridge. ArduPilot Lua 5.3.
-- Select the FIRST SERIALx_PROTOCOL=28 port with serial:find_serial(0).
-- A NEW positive integer in SCR_USER1 requests one image. 0 re-arms a retry.
-- Files: APM/scripts/FG_000001.jpg and FG_000001.json.
-- DYN2: SCR_USER2 = 0/192/256/384/512; SCR_USER3 = resolution ID 0..6.
-- Both settings are sampled and locked at the next capture request.
-- Fixed 230400 baud; experimental chunk sizes; ground only.
local PROFILE = 1
local BENCH_ONLY = true
local BAUD, DEFAULT_CHUNK, POLL_MS, RX_LIMIT, VERIFY_LIMIT = 230400, 192, 20, 128, 256
local CHUNK = DEFAULT_CHUNK -- latched until the transaction ends
local resolutions = {[0]={1600,1200}, {1280,1024}, {1280,720}, {1024,768},
                     {800,600}, {640,480}, {320,240}}
local resolution_id = 0
local expected_width, expected_height = 1600, 1200
local config_started_ms, config_ack_ms = 0, 0
local port = assert(serial:find_serial(0), "FGCAM: no Scripting UART")
port:begin(BAUD)
port:set_flow_control(0)

local MAX_BYTES = 1500000
local TIMEOUT = 5000
local state, seq, length, offset = "idle", 0, 0, 0
local expected_hash_text, expected_hi, expected_lo = "0", 0, 0
local width, height, cam_ms = 0, 0, 0
local file, jpg_path, json_path, location_data = nil, nil, nil, nil
local readback, read_count, read_a, read_b, read_first, read_last = nil, 0, 1, 0, "", ""
local line, bytes, remaining, expected_sum = "", "", 0, 0
local a, b, first_two, last_two = 1, 0, "", ""
local chunk_sum = 0
local deadline = 0
local release_retries = 0
local requested = math.floor(param:get("SCR_USER1") or 0)
-- The desktop uploads 17 items: TAKEOFF, seven waypoint/LOITER_TIME pairs, RTL.
-- A photo starts when the FC enters a hold at the location, never at takeoff.
local AUTO_ITEMS, AUTO_HOLD_COMMAND, AUTO_MODE = 17, 19, 3
local MAX_SLOTS = 2300 -- 2300 * 1.5 MB < 3.45 GB; reserve ~0.55 GB on nominal 4 GB SD.
local auto_seq, auto_seen, auto_inflight, last_auto_index, auto_attempts = 1, -1, nil, -1, 0
local hold_enter_ms = 0
local capture_trigger, capture_item = "manual", nil
local last_ready = 0
local profile_ok, info_pending = false, false
local info_deadline, started_ms, ready_ms, written_ms = 0, 0, 0, 0

local function now() return millis():tofloat() end
local function say(msg, severity) gcs:send_text(severity or 6, "FGCAM: " .. msg) end
local function send(msg)
  return port:writestring(msg .. "\n") == #msg + 1
end
local function num(v)
  if v == nil then return nil end
  if type(v) == "userdata" then
    local ok, x = pcall(function() return v:tofloat() end)
    return ok and x or nil
  end
  return tonumber(v)
end
local function gps_sample()
  local sensor = gps:primary_sensor()
  local fix = num(gps:status(sensor)) or 0
  local age = num(gps:last_fix_time_ms(sensor))
  age = age and (now() - age) or nil
  local valid = fix >= 3 and age and age >= 0 and age <= 2000
  local pos = valid and ahrs:get_position() or nil
  local lat, lon, alt = nil, nil, nil
  if pos then
    lat, lon, alt = num(pos:lat()), num(pos:lng()), num(pos:alt())
  end
  return {
    fix = fix, fix_age_ms = age, lat = lat and lat / 1e7 or nil,
    lon = lon and lon / 1e7 or nil, alt_m_amsl = alt and alt / 100 or nil,
    gps_week = valid and num(gps:time_week(sensor)) or nil,
    gps_week_ms = valid and num(gps:time_week_ms(sensor)) or nil,
    fc_uptime_ms = now(),
    yaw_deg = nil -- not exposed by every ArduPilot firmware build
  }
end
local function jnumber(x)
  if x == nil or x ~= x or x == math.huge or x == -math.huge then return "null" end
  return tostring(x)
end
-- ArduPilot's Lua uses 32-bit integers/floats. Keep both 16-bit halves exact;
-- tonumber("4294967295") and (b * 65536 + a) cannot be compared reliably.
local function decimal_u32_halves(s)
  if #s < 1 or #s > 10 or not s:match("^%d+$") then return nil end
  local hi, lo = 0, 0
  for i = 1, #s do
    local v = lo * 10 + (s:byte(i) - 48)
    local carry = math.floor(v / 65536)
    lo = v - carry * 65536
    hi = hi * 10 + carry
    if hi > 65535 then return nil end
  end
  return hi, lo
end
local function close_file()
  if file then pcall(function() file:close() end); file = nil end
  if readback then pcall(function() readback:close() end); readback = nil end
end
local function failed(reason)
  close_file()
  state = "idle"
  auto_inflight = nil
  line, bytes, remaining = "", "", 0
  say("FAILED " .. tostring(seq) .. " " .. reason .. "; retry 0 then " .. tostring(seq), 3)
  -- The ESP retains the frame until DONE. The incomplete JPG has no JSON marker.
end
local function start_capture(new_seq, rotate)
  local size = num(param:get("SCR_USER2"))
  if size == 0 then size = DEFAULT_CHUNK end
  if size ~= 192 and size ~= 256 and size ~= 384 and size ~= 512 then
    say("invalid SCR_USER2; use 0/192/256/384/512; reset SCR_USER1 to 0 then retry", 3)
    return false
  end
  local res = num(param:get("SCR_USER3"))
  if not res or not resolutions[res] then
    say("invalid SCR_USER3; use integer 0..6; reset SCR_USER1 to 0 then retry", 3)
    return false
  end
  local stem = string.format("APM/scripts/FG_%06d", new_seq)
  jpg_path, json_path = stem .. ".jpg", stem .. ".json"
  local existing = io.open(json_path, "rb")
  if existing then
    local body = existing:read("*a") or ""
    existing:close()
    if body:find('"complete": true', 1, true) then
      if rotate then
        local ok, removed_json, removed_jpg = pcall(function()
          return os.remove(json_path), os.remove(jpg_path)
        end)
        if not ok or not removed_json or not removed_jpg then
          say("SD rotation failed at " .. tostring(new_seq), 3)
          return false
        end
        say("rotated oldest camera slot " .. tostring(new_seq), 4)
      else
      say("ID " .. new_seq .. " exists; choose next ID", 4)
      return false
      end
    end
  end
  CHUNK = size
  resolution_id = res
  expected_width, expected_height = table.unpack(resolutions[res])
  config_started_ms, config_ack_ms = now(), 0
  seq, state, offset, line = new_seq, "configure", 0, ""
  started_ms, ready_ms, written_ms = 0, 0, 0
  location_data = nil
  if not send(string.format("FG1 CFG %d %d %d", seq, CHUNK, resolution_id)) then failed("UART CFG TX")
  else deadline = now() + TIMEOUT; say(string.format("config %d chunk=%d res=%d", seq, CHUNK, resolution_id)); return true end
  return false
end
local function request_chunk()
  local n = math.min(CHUNK, length - offset)
  state, line, bytes, remaining = "header", "", "", 0
  if not send(string.format("FG1 GET %d %d %d", seq, offset, n)) then
    failed("UART TX")
  else deadline = now() + TIMEOUT end
end
local function metadata()
  local m = location_data or {}
  local fields = {
    '  "schema": "forestguard.camera.v1",',
    '  "capture_sequence": ' .. seq .. ',',
    '  "image": "FG_' .. string.format("%06d", seq) .. '.jpg",',
    '  "capture_trigger": "' .. capture_trigger .. '",',
    '  "mission_hold_index": ' .. jnumber(capture_item) .. ',',
    '  "bytes": ' .. length .. ',',
    '  "width_px": ' .. width .. ',',
    '  "height_px": ' .. height .. ',',
    '  "jpeg_quality_setting": 10,',
    '  "transport": "UART0 ' .. BAUD .. ' -> MicoAir SD",',
    '  "uart_baud": ' .. BAUD .. ',',
    '  "uart_chunk_bytes": ' .. CHUNK .. ',',
    '  "resolution_id": ' .. resolution_id .. ',',
    '  "config_ack_ms": ' .. config_ack_ms .. ',',
    '  "capture_ack_ms": ' .. math.floor(ready_ms - started_ms) .. ',',
    '  "transfer_write_ms": ' .. math.floor(written_ms - ready_ms) .. ',',
    '  "sd_verify_ms": ' .. math.floor(now() - written_ms) .. ',',
    '  "adler32": ' .. expected_hash_text .. ',',
    '  "esp_uptime_ms_at_ack": ' .. cam_ms .. ',',
    '  "fc_uptime_ms_at_ack": ' .. jnumber(m.fc_uptime_ms) .. ',',
    '  "gps_week_at_ack": ' .. jnumber(m.gps_week) .. ',',
    '  "gps_week_ms_at_ack": ' .. jnumber(m.gps_week_ms) .. ',',
    '  "gps_fix_type_at_ack": ' .. jnumber(m.fix) .. ',',
    '  "gps_fix_age_ms_at_ack": ' .. jnumber(m.fix_age_ms) .. ',',
    '  "latitude_deg_at_ack": ' .. jnumber(m.lat) .. ',',
    '  "longitude_deg_at_ack": ' .. jnumber(m.lon) .. ',',
    '  "altitude_m_amsl_at_ack": ' .. jnumber(m.alt_m_amsl) .. ',',
    '  "fc_yaw_deg_at_ack": ' .. jnumber(m.yaw_deg) .. ',',
    '  "location_note": "FC estimate sampled at image ACK; not verified exposure position or camera pointing",',
    '  "complete": true'
  }
  return "{\n" .. table.concat(fields, "\n") .. "\n}\n"
end
local function save_metadata()
  if readback then readback:close(); readback = nil end
  local meta, why = io.open(json_path, "wb")
  if not meta then failed("SD metadata: " .. tostring(why)); return end
  local ok, err = pcall(function()
    assert(meta:write(metadata()))
    assert(meta:flush())
    assert(meta:close())
  end)
  if not ok then
    pcall(function() meta:close() end)
    failed("SD metadata write: " .. tostring(err)); return
  end
  -- Release the ESP frame ONLY after the complete JPG and JSON were saved.
  state, release_retries = "release", 0
  send("FG1 DONE " .. seq)
  deadline = now() + TIMEOUT
end
local function verify_step()
  local ok, chunk = pcall(function() return readback:read(math.min(VERIFY_LIMIT, length - read_count)) end)
  if not ok then failed("SD readback error"); return end
  if not chunk or #chunk == 0 then failed("SD readback truncated"); return end
  if read_count == 0 then read_first = chunk:sub(1, 2) end
  read_last = (read_last .. chunk):sub(-2)
  for i = 1, #chunk do
    read_a = (read_a + chunk:byte(i)) % 65521
    read_b = (read_b + read_a) % 65521
  end
  read_count = read_count + #chunk
  deadline = now() + TIMEOUT
  if read_count == length then
    if read_b ~= expected_hi or read_a ~= expected_lo or
       read_first ~= "\255\216" or read_last ~= "\255\217" then
      failed("SD readback mismatch")
    else save_metadata() end
  end
end
local function finish()
  if first_two ~= "\255\216" or last_two ~= "\255\217" then
    failed("JPEG markers invalid")
    return
  end
  if b ~= expected_hi or a ~= expected_lo then
    say(string.format("HASH got %d/%d want %d/%d", b, a, expected_hi, expected_lo), 4)
    failed("Adler32 mismatch")
    return
  end
  local ok, err = pcall(function()
    assert(file:flush())
    assert(file:close())
  end)
  file = nil
  if not ok then failed("SD close: " .. tostring(err)); return end
  readback = io.open(jpg_path, "rb")
  if not readback then failed("SD readback open"); return end
  written_ms = now()
  state, read_count, read_a, read_b, read_first, read_last = "verify", 0, 1, 0, "", ""
  deadline = now() + TIMEOUT
end
local function on_line(s)
  local baud, chunk, cam_ready, profile = s:match("^FG1 INFO (%d+) (%d+) (%d+) (%d+) DYN2$")
  if info_pending and state == "idle" and baud then
    info_pending = false
    profile_ok = tonumber(baud) == BAUD and tonumber(chunk) == DEFAULT_CHUNK and
                 tonumber(cam_ready) == 1 and tonumber(profile) == PROFILE
    if profile_ok then say("UART profile " .. PROFILE .. " verified handshake DYN2 " .. BAUD)
    else say("UART profile mismatch or camera not ready", 3) end
    return
  end
  local cfg_id, cfg_size, cfg_res = s:match("^FG1 CFGOK (%d+) (%d+) (%d+)$")
  if state == "configure" and cfg_id then
    if tonumber(cfg_id) ~= seq or tonumber(cfg_size) ~= CHUNK or tonumber(cfg_res) ~= resolution_id then
      failed("configuration mismatch"); return
    end
    state = "ready"
    started_ms = now()
    config_ack_ms = math.floor(started_ms - config_started_ms)
    if not send("FG1 CAP " .. seq) then failed("UART CAP TX"); return end
    deadline = now() + TIMEOUT
    say(string.format("request %d chunk=%d res=%d", seq, CHUNK, resolution_id))
    return
  end
  local id, n, w, h, u, hash, active_chunk, active_res = s:match("^FG1 READY (%d+) (%d+) (%d+) (%d+) (%d+) (%d+) (%d+) (%d+)$")
  if state == "ready" and id and tonumber(id) == seq then
    if tonumber(active_chunk) ~= CHUNK or tonumber(active_res) ~= resolution_id then failed("READY configuration mismatch"); return end
    length, width, height, cam_ms = tonumber(n), tonumber(w), tonumber(h), tonumber(u)
    expected_hash_text = hash
    expected_hi, expected_lo = decimal_u32_halves(hash)
    if not expected_hi then failed("invalid image checksum"); return end
    if length < 4 or length > MAX_BYTES or width ~= expected_width or height ~= expected_height then failed("invalid JPEG size"); return end
    ready_ms = now()
    location_data = gps_sample()
    say(string.format("ESP READY %d %dB %dx%d", seq, length, width, height))
    file = io.open(jpg_path, "wb")
    if not file then failed("SD open"); return end
    offset, a, b, first_two, last_two = 0, 1, 0, "", ""
    request_chunk()
    return
  end
  local sid, off, count, sum = s:match("^FG1 DATA (%d+) (%d+) (%d+) (%d+)$")
  if state == "header" and sid then
    remaining = math.min(CHUNK, length - offset)
    if tonumber(sid) ~= seq or tonumber(off) ~= offset or tonumber(count) ~= remaining then
      failed("chunk header"); return
    end
    expected_sum = tonumber(sum)
    chunk_sum = 0
    bytes, state = "", "body"
    deadline = now() + TIMEOUT
    return
  end
  local freed = s:match("^FG1 FREED (%d+)$")
  if state == "release" and freed and tonumber(freed) == seq then
    state = "idle"
    if auto_inflight then auto_seen, auto_inflight = auto_inflight, nil end
    say(string.format("SAVED %d %dB JPG+JSON", seq, length))
    say(string.format("TIMING %d ack=%d write=%d verify+release=%d ms", seq, math.floor(ready_ms-started_ms), math.floor(written_ms-ready_ms), math.floor(now()-written_ms)))
    return
  end
  if state == "release" and s == "FG1 ERR " .. seq .. " NOFRAME" then
    state = "idle" -- DONE was processed, acknowledgement was lost.
    if auto_inflight then auto_seen, auto_inflight = auto_inflight, nil end
    say(string.format("SAVED %d %dB JPG+JSON", seq, length))
    say(string.format("TIMING %d ack=%d write=%d verify+release=%d ms", seq, math.floor(ready_ms-started_ms), math.floor(written_ms-ready_ms), math.floor(now()-written_ms)))
    return
  end
  if s:match("^FG1 ERR ") then failed(s:sub(5)) end
end
local function on_chunk()
  local chunk = bytes
  if #chunk ~= remaining or chunk_sum ~= expected_sum then failed("chunk checksum"); return end
  local ok, err = pcall(function() assert(file:write(chunk)) end)
  if not ok then failed("SD write: " .. tostring(err)); return end
  if offset == 0 then first_two = chunk:sub(1, 2) end
  last_two = (last_two .. chunk):sub(-2)
  offset = offset + #chunk
  if offset == length then finish() else request_chunk() end
end
local function poll_uart()
  -- Read in bounded blocks; per-byte UART calls exceeded the 4.6 VM budget.
  local count = math.floor(math.min(num(port:available()) or 0, RX_LIMIT))
  if count == 0 then return end
  local data = port:readstring(count)
  if not data then
    if state ~= "idle" then failed("UART read") end
    return
  end
  local i = 1
  while i <= #data do
    if state == "body" then
      local take = math.min(remaining - #bytes, #data - i + 1)
      -- Bound checksum work by RX_LIMIT per poll, not the negotiated packet size.
      -- A bad chunk aborts the entire image before a complete marker is written.
      local part = data:sub(i, i + take - 1)
      for j = 1, #part do
        local v = part:byte(j)
        chunk_sum = (chunk_sum + v) % 65536
        a = (a + v) % 65521
        b = (b + a) % 65521
      end
      bytes = bytes .. part
      i = i + take
      if #bytes == remaining then on_chunk() end
    else
      local newline = data:find("\n", i, true)
      if newline then
        line = line .. data:sub(i, newline - 1)
        line = line:gsub("\r$", "")
        if #line > 0 and #line <= 120 then on_line(line) end
        line = ""
        i = newline + 1
      else
        line = line .. data:sub(i)
        if #line > 120 then line = "" end
        i = #data + 1
      end
    end
  end
end
local function update()
  -- Never start or continue bench transfer while armed. No flight commands.
  if BENCH_ONLY and arming:is_armed() then
    if state ~= "idle" then failed("bench armed; transfer stopped") end
    profile_ok, info_pending = false, false
    return update, 20
  end
  poll_uart()
  if not profile_ok and state == "idle" then
    if now() >= info_deadline then
      info_pending = send("FG1 INFO")
      info_deadline = now() + 2000
    end
    return update, 20
  end
  if state == "idle" and now() - last_ready > 30000 then
    say("ready; SCR_USER2 chunk; SCR_USER3 res; SCR_USER1 capture")
    last_ready = now()
  end
  if state == "verify" then verify_step() end
  if state ~= "idle" and now() > deadline then
    if state == "release" then
      release_retries = release_retries + 1
      if release_retries <= 2 then
        send("FG1 DONE " .. seq)
        deadline = now() + TIMEOUT
      else
        state = "idle"
        if auto_inflight then auto_seen, auto_inflight = auto_inflight, nil end
        say("SD SAVED " .. seq .. "; ESP release unconfirmed", 4)
      end
    else failed("UART timeout") end
  end
  local v = param:get("SCR_USER1")
  if v then
    local next_id = math.floor(v)
    if next_id == 0 then requested = 0
    elseif state == "idle" and next_id ~= requested and next_id > 0 and next_id <= 999999 then
      requested = next_id
      capture_trigger, capture_item = "operator", nil
      start_capture(next_id, false)
    end
  end
  -- The camera protocol runs in this Lua VM. Never command capture while the
  -- preceding image is transferring or when the FC is not armed in AUTO.
  if not BENCH_ONLY and PROFILE == 0 and arming:is_armed() and vehicle:get_mode() == AUTO_MODE and
     mission:num_commands() == AUTO_ITEMS then
    local idx = num(mission:get_current_nav_index())
    if idx and idx >= 3 and idx <= 15 and idx % 2 == 1 and
       mission:get_current_nav_id() == AUTO_HOLD_COMMAND then
      if idx ~= last_auto_index then
        last_auto_index, auto_attempts, hold_enter_ms = idx, 0, now()
      end
      if idx == auto_seen and state == "idle" then
        -- The autopilot has independently verified the JPG and JSON. Move to
        -- the next waypoint now instead of waiting for the full dwell ceiling.
        if mission:set_current_cmd(idx + 1) then
          say("image complete; advancing from hold " .. tostring(idx))
        end
        return update, 20
      end
      -- LOITER_TIME is an independent 90 s ceiling if the Lua VM stops.
      -- While Lua runs, abort to RTL before that ceiling on failure/timeout.
      if idx ~= auto_seen and now() - hold_enter_ms >= 85000 then
        if mission:set_current_cmd(AUTO_ITEMS - 1) then
          say("hold timed out without saved image; RTL", 3)
        end
        return update, 20
      end
      if state ~= "idle" then return update, 20 end
      if auto_attempts >= 2 then
        if mission:set_current_cmd(AUTO_ITEMS - 1) then
          say("two camera attempts failed; RTL", 3)
        end
        return update, 20
      end
      if now() - hold_enter_ms < 2000 then return update, 20 end
      -- Bounded search avoids exceeding ArduPilot's per-callback Lua time limit.
      local attempts = 0
      while attempts < 10 do
        local slot = auto_seq
        local marker = io.open(string.format("APM/scripts/FG_%06d.json", slot), "rb")
        if marker then marker:close() end
        if not marker or auto_seq > MAX_SLOTS then break end
        auto_seq = auto_seq + 1
        attempts = attempts + 1
      end
      if auto_seq > MAX_SLOTS or attempts < 10 then
        if auto_seq > MAX_SLOTS then auto_seq = 1 end
        local marker = io.open(string.format("APM/scripts/FG_%06d.json", auto_seq), "rb")
        if marker then marker:close() end
        capture_trigger, capture_item = "onboard_mission_hold", idx
        auto_attempts = auto_attempts + 1
        if start_capture(auto_seq, marker ~= nil) then
          auto_inflight, auto_seq = idx, auto_seq + 1
        end
      end
    end
  end
  return update, POLL_MS
end

say("bench candidate profile " .. PROFILE .. " baud " .. BAUD)
return update, POLL_MS

