-- ForestGuard camera -> MicoAir SD bridge. ArduPilot Lua 5.3.
-- Select the FIRST SERIALx_PROTOCOL=28 port with serial:find_serial(0).
-- A NEW positive integer in SCR_USER1 requests one image. 0 re-arms a retry.
-- Files: APM/scripts/FG_000001.jpg and FG_000001.json.
-- DYN2: SCR_USER2 = 0/192/256/384/512; SCR_USER3 = resolution ID 0..6.
-- Both settings are sampled and locked at the next capture request.
-- DYN2 flight integration: SCR_USER4 signed count (+S1 only, -each point);
-- SCR_USER5 fresh plan token; SCR_USER6 first reserved photo ID.
-- No armed manual requests. A verified, freshly authorized mission is required.
-- Arrival TEST profile 1.5.11: integral UART IDs, camera-only tolerance, bounded SD diagnostics.
-- UART protocol and ESP firmware unchanged. Not flight validated until SITL/bench.
local PROFILE = 1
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

-- ArduPilot SITL loads working-directory scripts; hardware loads APM/scripts.
local STORAGE_DIR="APM/scripts"
local probe=io.open(STORAGE_DIR.."/fg_camera_sd.lua","rb")
if probe then probe:close()
else
  probe=io.open("scripts/fg_camera_sd.lua","rb")
  if probe then probe:close();STORAGE_DIR="scripts" end
end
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
local plan, last_token, active_hold, capture_number = nil, math.floor(param:get("SCR_USER5") or 0), nil, 0
local arrived_since, hold_enter_ms, last_position_check = nil, 0, 0
local auto_inflight, fault_latched, plan_fault, flight_seen = false, false, false, false
local capture_plan_id, capture_ordinal = nil, nil
local arrival_ok, abort_plan
local capture_trigger, capture_item = "manual", nil
local last_ready = 0
local profile_ok, info_pending = false, false
local ping_pending, ping_at, ping_deadline=false,-10000,0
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
-- ArduPilot 4.6.2 limits each chunk to 100 local variables.
-- Keep private helper functions in one local table rather than 17 top-level locals.
local helpers = {}
-- Capture tolerances only; never used to change navigation, flight checks or failsafes.
helpers.arrival_limits = {age_ms=2000, hacc=5, distance=5, altitude=3, speed=2, vertical=1, stable_ms=600}
-- A bounded, best-effort diagnostic file survives loss of the GCS link.
-- No persistent open handle or SD writes on each 20 ms callback.
function helpers.trace(message, force)
  if not plan then return end
  local t = now()
  if not force and plan.trace_at and t-plan.trace_at<5000 then return end
  plan.trace_at=t
  say(message)
  plan.trace_count=(plan.trace_count or 0)+1
  if plan.trace_count>120 or plan.trace_disabled then return end
  local f
  local ok=pcall(function()
    f=assert(io.open(string.format("%s/FGD_%08d.txt",STORAGE_DIR,plan.token),"a"))
    assert(f:write(string.format("%.0f ms %s\n",t,message)))
    assert(f:close());f=nil
  end)
  if f then pcall(function() f:close() end) end
  if not ok then
    plan.trace_disabled=true
    say("diagnostic SD unavailable",4)
  end
end
function helpers.gps_sample()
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
function helpers.jnumber(x)
  if x == nil or x ~= x or x == math.huge or x == -math.huge then return "null" end
  return tostring(x)
end
-- ArduPilot's Lua uses 32-bit integers/floats. Keep both 16-bit halves exact;
-- tonumber("4294967295") and (b * 65536 + a) cannot be compared reliably.
function helpers.decimal_u32_halves(s)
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
function helpers.close_file()
  if file then pcall(function() file:close() end); file = nil end
  if readback then pcall(function() readback:close() end); readback = nil end
end
function helpers.failed(reason)
  local phase=state
  helpers.close_file()
  state = "idle"
  if auto_inflight then
    plan_fault = true
    helpers.trace(string.format("FAIL %d %s %s",seq,phase,tostring(reason)),true)
  end
  auto_inflight, fault_latched = false, true
  line, bytes, remaining = "", "", 0
  say("FAILED " .. tostring(seq) .. " " .. reason .. "; reset camera devices", 3)
  -- The ESP retains the frame until DONE. The incomplete JPG has no JSON marker.
end
function helpers.start_capture(new_seq, automatic)
  if fault_latched or state ~= "idle" then return false end
  -- SCR_USER parameters are floats; the DYN2 serial grammar requires integers.
  if not (new_seq and new_seq>=1 and new_seq<=999999 and new_seq==math.floor(new_seq)) then
    say("invalid photo ID",3);return false
  end
  new_seq=math.floor(new_seq)
  local size = automatic and plan.chunk or num(param:get("SCR_USER2"))
  if size == 0 then size = DEFAULT_CHUNK end
  local res = automatic and plan.res or num(param:get("SCR_USER3"))
  if (size ~= 192 and size ~= 256 and size ~= 384 and size ~= 512)
      or not res or not resolutions[res] then
    say("invalid camera configuration", 3); return false
  end
  local stem = string.format("%s/FG_%06d",STORAGE_DIR,new_seq)
  jpg_path, json_path = stem .. ".jpg", stem .. ".json"
  -- Never overwrite even an incomplete previous capture.
  for _, path in ipairs({jpg_path,json_path}) do
    local existing = io.open(path, "rb")
    if existing then existing:close(); say("ID " .. new_seq .. " exists", 3); return false end
  end
  CHUNK = size
  resolution_id = res
  expected_width, expected_height = table.unpack(resolutions[res])
  config_started_ms, config_ack_ms = now(), 0
  seq, state, offset, line = new_seq, "configure", 0, ""
  started_ms, ready_ms, written_ms = 0, 0, 0
  location_data = nil
  if not send(string.format("FG1 CFG %d %d %d", seq, CHUNK, resolution_id)) then helpers.failed("UART CFG TX")
  else deadline = now() + TIMEOUT; say(string.format("config %d chunk=%d res=%d", seq, CHUNK, resolution_id)); return true end
  return false
end
function helpers.request_chunk()
  local n = math.min(CHUNK, length - offset)
  state, line, bytes, remaining = "header", "", "", 0
  if not send(string.format("FG1 GET %d %d %d", seq, offset, n)) then
    helpers.failed("UART TX")
  else deadline = now() + TIMEOUT end
end
function helpers.metadata()
  local m = location_data or {}
  local fields = {
    '  "schema": "forestguard.camera.v1",',
    '  "capture_sequence": ' .. seq .. ',',
    '  "image": "FG_' .. string.format("%06d", seq) .. '.jpg",',
    '  "capture_trigger": "' .. capture_trigger .. '",',
    '  "mission_hold_index": ' .. helpers.jnumber(capture_item) .. ',',
    '  "mission_id": ' .. helpers.jnumber(capture_plan_id) .. ',',
    '  "capture_ordinal": ' .. helpers.jnumber(capture_ordinal) .. ',',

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
    '  "fc_uptime_ms_at_ack": ' .. helpers.jnumber(m.fc_uptime_ms) .. ',',
    '  "gps_week_at_ack": ' .. helpers.jnumber(m.gps_week) .. ',',
    '  "gps_week_ms_at_ack": ' .. helpers.jnumber(m.gps_week_ms) .. ',',
    '  "gps_fix_type_at_ack": ' .. helpers.jnumber(m.fix) .. ',',
    '  "gps_valid_at_ack": ' .. tostring(m.lat ~= nil and m.lon ~= nil and m.fix>=3 and m.fix_age_ms>=0 and m.fix_age_ms<=2000) .. ',',
    '  "gps_fix_age_ms_at_ack": ' .. helpers.jnumber(m.fix_age_ms) .. ',',
    '  "latitude_deg_at_ack": ' .. helpers.jnumber(m.lat) .. ',',
    '  "longitude_deg_at_ack": ' .. helpers.jnumber(m.lon) .. ',',
    '  "altitude_m_amsl_at_ack": ' .. helpers.jnumber(m.alt_m_amsl) .. ',',
    '  "fc_yaw_deg_at_ack": ' .. helpers.jnumber(m.yaw_deg) .. ',',
    '  "location_note": "FC estimate sampled at image ACK; not verified exposure position or camera pointing",',
    '  "complete": true'
  }
  return "{\n" .. table.concat(fields, "\n") .. "\n}\n"
end
function helpers.save_metadata()
  if readback then readback:close(); readback = nil end
  local meta, why = io.open(json_path, "wb")
  if not meta then helpers.failed("SD metadata: " .. tostring(why)); return end
  local ok, err = pcall(function()
    assert(meta:write(helpers.metadata()))
    assert(meta:flush())
    assert(meta:close())
  end)
  if not ok then
    pcall(function() meta:close() end)
    helpers.failed("SD metadata write: " .. tostring(err)); return
  end
  -- Release the ESP frame ONLY after the complete JPG and JSON were saved.
  state, release_retries = "release", 0
  send(string.format("FG1 DONE %d",seq))
  deadline = now() + TIMEOUT
end
function helpers.verify_step()
  local ok, chunk = pcall(function() return readback:read(math.min(VERIFY_LIMIT, length - read_count)) end)
  if not ok then helpers.failed("SD readback error"); return end
  if not chunk or #chunk == 0 then helpers.failed("SD readback truncated"); return end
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
      helpers.failed("SD readback mismatch")
    else helpers.save_metadata() end
  end
end
function helpers.finish()
  if first_two ~= "\255\216" or last_two ~= "\255\217" then
    helpers.failed("JPEG markers invalid")
    return
  end
  if b ~= expected_hi or a ~= expected_lo then
    say(string.format("HASH got %d/%d want %d/%d", b, a, expected_hi, expected_lo), 4)
    helpers.failed("Adler32 mismatch")
    return
  end
  local ok, err = pcall(function()
    assert(file:flush())
    assert(file:close())
  end)
  file = nil
  if not ok then helpers.failed("SD close: " .. tostring(err)); return end
  readback = io.open(jpg_path, "rb")
  if not readback then helpers.failed("SD readback open"); return end
  written_ms = now()
  state, read_count, read_a, read_b, read_first, read_last = "verify", 0, 1, 0, "", ""
  deadline = now() + TIMEOUT
end
function helpers.on_line(s)
  local baud, chunk, cam_ready, profile = s:match("^FG1 INFO (%d+) (%d+) (%d+) (%d+) DYN2$")
  if info_pending and state == "idle" and baud then
    info_pending = false
    profile_ok = tonumber(baud) == BAUD and tonumber(chunk) == DEFAULT_CHUNK and
                 tonumber(cam_ready) == 1 and tonumber(profile) == PROFILE
    if profile_ok then say("UART profile " .. PROFILE .. " verified handshake DYN2 " .. BAUD)
    else say("UART profile mismatch or camera not ready", 3) end
    return
  end
  local pong_ready,pong_held=s:match("^FG1 PONG (%d+) (%d+)$")
  if ping_pending and state=="idle" and pong_ready then
    ping_pending=false;ping_at=(pong_ready=="1" and pong_held=="0") and now() or -10000
    return
  end
  local cfg_id, cfg_size, cfg_res = s:match("^FG1 CFGOK (%d+) (%d+) (%d+)$")
  if state == "configure" and cfg_id then
    if tonumber(cfg_id) ~= seq or tonumber(cfg_size) ~= CHUNK or tonumber(cfg_res) ~= resolution_id then
      helpers.failed("configuration mismatch"); return
    end
    if auto_inflight then
      local ok,reason=arrival_ok(active_hold)
      if not ok then
        helpers.trace("EXPOSURE BLOCK "..tostring(reason),true)
        helpers.failed("arrival lost before exposure"); return
      end
    end
    state = "ready"
    started_ms = now()
    config_ack_ms = math.floor(started_ms - config_started_ms)
    if not send(string.format("FG1 CAP %d",seq)) then helpers.failed("UART CAP TX"); return end
    deadline = now() + TIMEOUT
    say(string.format("request %d chunk=%d res=%d", seq, CHUNK, resolution_id))
    return
  end
  local id, n, w, h, u, hash, active_chunk, active_res = s:match("^FG1 READY (%d+) (%d+) (%d+) (%d+) (%d+) (%d+) (%d+) (%d+)$")
  if state == "ready" and id and tonumber(id) == seq then
    if tonumber(active_chunk) ~= CHUNK or tonumber(active_res) ~= resolution_id then helpers.failed("READY configuration mismatch"); return end
    length, width, height, cam_ms = tonumber(n), tonumber(w), tonumber(h), tonumber(u)
    expected_hash_text = hash
    expected_hi, expected_lo = helpers.decimal_u32_halves(hash)
    if not expected_hi then helpers.failed("invalid image checksum"); return end
    if length < 4 or length > MAX_BYTES or width ~= expected_width or height ~= expected_height then helpers.failed("invalid JPEG size"); return end
    ready_ms = now()
    location_data = helpers.gps_sample()
    say(string.format("ESP READY %d %dB %dx%d", seq, length, width, height))
    file = io.open(jpg_path, "wb")
    if not file then helpers.failed("SD open"); return end
    offset, a, b, first_two, last_two = 0, 1, 0, "", ""
    helpers.request_chunk()
    return
  end
  local sid, off, count, sum = s:match("^FG1 DATA (%d+) (%d+) (%d+) (%d+)$")
  if state == "header" and sid then
    remaining = math.min(CHUNK, length - offset)
    if tonumber(sid) ~= seq or tonumber(off) ~= offset or tonumber(count) ~= remaining then
      helpers.failed("chunk header"); return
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
    if auto_inflight then
      capture_number, auto_inflight = capture_number + 1, false
      helpers.trace(string.format("PHOTO OK %d",seq),true)
    end
    say(string.format("SAVED %d %dB JPG+JSON", seq, length))
    say(string.format("TIMING %d ack=%d write=%d verify+release=%d ms", seq, math.floor(ready_ms-started_ms), math.floor(written_ms-ready_ms), math.floor(now()-written_ms)))
    return
  end
  if state == "release" and s == string.format("FG1 ERR %d NOFRAME",seq) then
    state = "idle" -- DONE was processed, acknowledgement was lost.
    if auto_inflight then
      capture_number, auto_inflight = capture_number + 1, false
      helpers.trace(string.format("PHOTO OK %d",seq),true)
    end
    say(string.format("SAVED %d %dB JPG+JSON", seq, length))
    say(string.format("TIMING %d ack=%d write=%d verify+release=%d ms", seq, math.floor(ready_ms-started_ms), math.floor(written_ms-ready_ms), math.floor(now()-written_ms)))
    return
  end
  if s:match("^FG1 ERR ") then helpers.failed(s:sub(5)) end
end
function helpers.on_chunk()
  local chunk = bytes
  if #chunk ~= remaining or chunk_sum ~= expected_sum then helpers.failed("chunk checksum"); return end
  local ok, err = pcall(function() assert(file:write(chunk)) end)
  if not ok then helpers.failed("SD write: " .. tostring(err)); return end
  if offset == 0 then first_two = chunk:sub(1, 2) end
  last_two = (last_two .. chunk):sub(-2)
  offset = offset + #chunk
  if offset == length then helpers.finish() else helpers.request_chunk() end
end
function helpers.poll_uart()
  -- Read in bounded blocks; per-byte UART calls exceeded the 4.6 VM budget.
  local count = math.floor(math.min(num(port:available()) or 0, RX_LIMIT))
  if count == 0 then return end
  local data = port:readstring(count)
  if not data then
    if state ~= "idle" then helpers.failed("UART read") end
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
      if #bytes == remaining then helpers.on_chunk() end
    else
      local newline = data:find("\n", i, true)
      if newline then
        line = line .. data:sub(i, newline - 1)
        line = line:gsub("\r$", "")
        if #line > 0 and #line <= 120 then helpers.on_line(line) end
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
function helpers.item_matches(idx, expected)
  local item = mission:get_item(idx)
  return item and item:command() == expected.cmd and item:x() == expected.x
     and item:y() == expected.y and math.abs(item:z() - expected.z) < 0.1
     and item:frame() == expected.frame and math.abs(item:param1()-expected.p1)<0.2
end
function helpers.read_plan(token)
  if mission:num_commands() ~= AUTO_ITEMS or state ~= "idle" or fault_latched or not profile_ok or now()-ping_at>3000 then return nil end
  local n, res, chunk, base = num(param:get("SCR_USER4")), num(param:get("SCR_USER3")),
    num(param:get("SCR_USER2")), num(param:get("SCR_USER6"))
  if not n or n ~= math.floor(n) or math.abs(n)<1 or math.abs(n)>20 or
     not res or not resolutions[res] or
     (chunk~=192 and chunk~=256 and chunk~=384 and chunk~=512) or
     not base or base~=math.floor(base) or base<1 or base+math.abs(n)*(n<0 and 7 or 1)-1>999999 then return nil end
  local takeoff, rtl = mission:get_item(1), mission:get_item(16)
  if not takeoff or takeoff:command()~=22 or not rtl or rtl:command()~=20 then return nil end
  local holds = {}
  for idx=3,15,2 do
    local item, prev = mission:get_item(idx), mission:get_item(idx-1)
    local dwell = (idx==3 or n<0) and 90 or 0
    if not item or not prev or item:command()~=19 or prev:command()~=16 or
       item:x()~=prev:x() or item:y()~=prev:y() or math.abs(item:z()-prev:z())>0.1 or
       item:z()<8 or item:z()>30 or (item:frame()~=3 and item:frame()~=6) or
       math.abs(item:param1()-dwell)>0.2 then return nil end
    local target=Location(); target:lat(item:x()); target:lng(item:y())
    holds[idx]={cmd=19,x=item:x(),y=item:y(),z=item:z(),frame=item:frame(),p1=dwell,target=target}
  end
  return {token=token,count=math.abs(n), signed_count=n, res=res,chunk=chunk,next_id=math.floor(base),
          holds=holds,accepted=now(),seen={},last_index=1}
end
function helpers.in_hold(idx)
  return plan and idx and plan.holds[idx] and arming:is_armed() and vehicle:get_mode()==AUTO_MODE
    and mission:num_commands()==AUTO_ITEMS and num(mission:get_current_nav_index())==idx
    and mission:get_current_nav_id()==AUTO_HOLD_COMMAND and helpers.item_matches(idx,plan.holds[idx])
end
arrival_ok=function(idx)
  if not helpers.in_hold(idx) then return false,"HOLD" end
  local limits=helpers.arrival_limits
  local sensor=gps:primary_sensor()
  local age=now()-(num(gps:last_fix_time_ms(sensor)) or -1e9)
  local fix=num(gps:status(sensor)) or 0
  if not (fix>=3) then return false,"GPS FIX "..tostring(fix) end
  if not (age>=0 and age<=limits.age_ms) then return false,"GPS AGE "..tostring(age) end
  local accuracy=num(gps:horizontal_accuracy(sensor))
  if not (accuracy and accuracy>=0 and accuracy<=limits.hacc) then return false,"HACC "..tostring(accuracy) end
  local pos=ahrs:get_position()
  local rel=ahrs:get_relative_position_NED_home()
  local vel=ahrs:get_velocity_NED()
  if not pos or not rel or not vel then return false,"AHRS unavailable" end
  local hold=plan.holds[idx]
  local distance=pos:get_distance(hold.target)
  local dz=math.abs(-rel:z()-hold.z)
  local speed=math.sqrt(vel:x()^2+vel:y()^2)
  local vertical=math.abs(vel:z())
  -- Positive checks also reject NaN. No elapsed-time-only arrival.
  if not (distance>=0 and distance<=limits.distance) then return false,string.format("DIST %.1fm",distance) end
  if not (dz<=limits.altitude) then return false,string.format("ALT %.1fm",dz) end
  if not (speed<=limits.speed) then return false,string.format("SPEED %.1fm/s",speed) end
  if not (vertical<=limits.vertical) then return false,string.format("VERT %.1fm/s",vertical) end
  return true
end
abort_plan=function(reason)
  local idx=active_hold
  local can_return=helpers.in_hold(idx)
  if state~="idle" and auto_inflight then helpers.failed(reason) end
  helpers.trace("STOP "..reason,true)
  say("PLAN STOP "..reason,3)
  -- Only advance to the *existing* RTL item if the current authorized AUTO
  -- hold is still active and its final item remains RTL. Never override mode.
  local rtl=mission:get_item(16)
  if can_return and rtl and rtl:command()==20 then mission:set_current_cmd(16) end
  plan,active_hold,auto_inflight,arrived_since=nil,nil,false,nil
  plan_fault=false
end
local function update()
  local armed=arming:is_armed()
  local mode=vehicle:get_mode()
  local token=num(param:get("SCR_USER5")) or 0
  local v=num(param:get("SCR_USER1")) or 0
  -- Discard operator changes while armed, rather than queueing them for landing.
  if armed or plan then requested=math.floor(v) end
  if armed then last_token=token end
  if armed and not plan and state~="idle" then helpers.failed("armed during manual transfer") end
  if plan and (token~=plan.token or (flight_seen and (not armed or mode~=AUTO_MODE))) then
    -- Pilot/failsafe mode change or landing revokes the token, no navigation command.
    if auto_inflight and state~="idle" then helpers.failed("plan interrupted") end
    helpers.trace("REVOKED mode="..tostring(mode).." armed="..tostring(armed).." token="..tostring(token==plan.token),true)
    plan,active_hold,auto_inflight,arrived_since=nil,nil,false,nil
    plan_fault=false
  end
  if plan and not flight_seen and now()-plan.accepted>60000 then
    helpers.trace("PLAN EXPIRED before AUTO",true);plan=nil
  end
  if not plan and armed then return update,POLL_MS end
  if plan and flight_seen and active_hold and not plan.seen[active_hold] and not helpers.in_hold(active_hold) then
    abort_plan("hold departed before completion")
  end
  if fault_latched then
    if plan then abort_plan("camera fault") end
    return update,POLL_MS
  end
  helpers.poll_uart()
  if not profile_ok and state=="idle" then
    if not armed and now()>=info_deadline then
      info_pending=send("FG1 INFO");info_deadline=now()+2000
    end
    return update,POLL_MS
  end
  if not armed and state=="idle" and now()>=ping_deadline then
    ping_pending=send("FG1 PING");ping_deadline=now()+1000
  end
  if not armed and token~=last_token then
    last_token=token
    plan=nil
    if token>0 and token<=16000000 and token==math.floor(token) then
      plan=helpers.read_plan(token)
      if plan then
        flight_seen=false;active_hold=nil;capture_number=0;plan_fault=false
        say(string.format("PLAN %d %d %d %d %d",token,plan.signed_count,plan.res,plan.chunk,plan.next_id))
        helpers.trace("TEST1511 PLAN accepted",true)
      else say("PLAN REFUSED",3) end
    end
  end
  if state=="idle" and not armed and not plan and now()-ping_at<=3000 and now()-last_ready>5000 then
    say("ready; arrival DYN2 230400")
    last_ready=now()
  end
  if state=="verify" then helpers.verify_step() end
  if state~="idle" and now()>deadline then
    if state=="release" and release_retries<2 then
      release_retries=release_retries+1
      send(string.format("FG1 DONE %d",seq));deadline=now()+TIMEOUT
    elseif state=="release" then
      say("SD SAVED "..seq.."; ESP release unconfirmed",4)
      helpers.failed("release unconfirmed")
    else helpers.failed("UART timeout") end
  end
  if plan_fault or (fault_latched and plan) then abort_plan("camera failure");return update,POLL_MS end
  if not armed and not plan and not fault_latched then
    local next_id=math.floor(v)
    if next_id==0 then requested=0
    elseif now()-ping_at<=3000 and state=="idle" and next_id~=requested and next_id>0 and next_id<=999999 then
      requested=next_id
      capture_trigger,capture_item,capture_plan_id,capture_ordinal="operator",nil,nil,nil
      helpers.start_capture(next_id,false)
    end
  end
  if not plan or not armed or mode~=AUTO_MODE then return update,POLL_MS end
  if not flight_seen then helpers.trace("AUTO active",true) end
  flight_seen=true
  local idx=num(mission:get_current_nav_index())
  if not idx or idx<plan.last_index then abort_plan("mission index regressed"); return update,POLL_MS end
  plan.last_index=idx
  if not helpers.in_hold(idx) then
    helpers.trace("WAIT HOLD idx="..tostring(idx).." cmd="..tostring(mission:get_current_nav_id()),false)
    active_hold,arrived_since=nil,nil
    return update,POLL_MS
  end
  if plan.holds[idx].p1==0 then return update,POLL_MS end
  if active_hold~=idx then
    active_hold,capture_number,hold_enter_ms,arrived_since=idx,0,now(),nil
    helpers.trace("HOLD "..tostring(idx),true)
  end
  if plan.seen[idx] then return update,POLL_MS end
  if now()-hold_enter_ms>=85000 then abort_plan("hold ceiling");return update,POLL_MS end
  if state~="idle" then return update,POLL_MS end
  if capture_number>=plan.count then
    plan.seen[idx]=true
    say(string.format("BATCH %d %d %d",plan.token,idx,capture_number))
    helpers.trace("BATCH DONE "..tostring(capture_number),true)
    -- The hold's independently programmed ceiling remains if advance fails.
    mission:set_current_cmd(idx+1)
    return update,POLL_MS
  end
  if now()-last_position_check<200 then return update,POLL_MS end
  last_position_check=now()
  local ok,reason=arrival_ok(idx)
  if not ok then
    helpers.trace("WAIT "..reason,false)
    arrived_since=nil; return update,POLL_MS
  end
  if not arrived_since then arrived_since=now();return update,POLL_MS end
  if now()-arrived_since<helpers.arrival_limits.stable_ms then return update,POLL_MS end
  if capture_number==0 then say(string.format("ARRIVED %d %d",plan.token,idx)) end
  helpers.trace(string.format("CAPTURE %d",plan.next_id),true)
  capture_trigger,capture_item,capture_plan_id,capture_ordinal="onboard_arrival",idx,plan.token,capture_number+1
  auto_inflight=true
  if helpers.start_capture(plan.next_id,true) then
    plan.next_id=plan.next_id+1
    -- Each next image gets a fresh arrival check and stability interval.
    arrived_since=nil
  else auto_inflight=false;abort_plan("capture start refused") end
  return update,POLL_MS
end
say("DYN2 arrival bridge profile "..PROFILE.." baud "..BAUD)
return update,POLL_MS
