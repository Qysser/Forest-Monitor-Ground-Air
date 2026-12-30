-- Real Lua VM and protocol with simulated ArduPilot bindings / ESP camera.
-- Each invocation runs in a fresh temporary working directory.
local script,scenario=arg[1],arg[2]
local t,armed,mode,idx,dist,height,speed,fix,age=0,false,4,1,100,15,0,3,100
local hacc,vertical=1,0
local caps,advance,logs,rx=0,{},{},""
local done_count=0
-- Real ArduPilot PARAM_VALUE and param:get return floating-point values.
local params={SCR_USER1=0.0,SCR_USER2=512.0,SCR_USER3=3.0,SCR_USER4=2.0,SCR_USER5=0.0,SCR_USER6=100.0}
local current,chunk,res=0,512,3
local jpeg=string.char(255,216,1,2,255,217)
local a,b=1,0
for i=1,#jpeg do a=(a+jpeg:byte(i))%65521;b=(b+a)%65521 end
local hash=tostring(b*65536+a)
local function enqueue(s) rx=rx..s end
local port={}
function port:begin() end
function port:set_flow_control() end
function port:available() return #rx end
function port:readstring(n) local s=rx:sub(1,n);rx=rx:sub(n+1);return s end
function port:writestring(s)
 if s:match("^FG1 INFO") then enqueue("FG1 INFO 230400 192 1 1 DYN2\n")
 elseif s:match("^FG1 PING") then enqueue("FG1 PONG 1 0\n")
 elseif s:match("^FG1 CFG") then
  local id,c,r=s:match("CFG (%d+) (%d+) (%d+)");current,chunk,res=tonumber(id),tonumber(c),tonumber(r)
  enqueue(string.format("FG1 CFGOK %d %d %d\n",current,chunk,res))
 elseif s:match("^FG1 CAP") then
  -- DYN2 uses sscanf("FG1 CAP %lu %c") == 1: a trailing decimal is rejected.
  local id=s:match("^FG1 CAP (%d+)\n$")
  if not id then enqueue("FG1 ERR 0 COMMAND\n");return #s end
  assert(tonumber(id)==current,"CAP sequence mismatch")
  caps=caps+1
  if scenario=="uart_error" then enqueue("FG1 ERR 0 COMMAND\n");return #s end
  enqueue(string.format("FG1 READY %d %d 1024 768 100 %s %d %d\n",current,#jpeg,hash,chunk,res))
 elseif s:match("^FG1 GET") then
  local sum=0;for i=1,#jpeg do sum=sum+jpeg:byte(i) end
  if scenario=="bad_checksum" then sum=sum+1 end
  enqueue(string.format("FG1 DATA %d 0 %d %d\n",current,#jpeg,sum)..jpeg)
 elseif s:match("^FG1 DONE") then
  local id=s:match("^FG1 DONE (%d+)\n$")
  assert(id and tonumber(id)==current,"DONE must use an integer sequence")
  done_count=done_count+1
  if scenario=="release_ack_lost" then
    if done_count%2==0 then enqueue(string.format("FG1 ERR %d NOFRAME\n",current)) end
  elseif scenario~="no_release" then enqueue(string.format("FG1 FREED %d\n",current)) end
 end
 return #s
end
serial={find_serial=function() return port end}
gcs={send_text=function(_,_,msg) logs[#logs+1]=msg end}
param={get=function(_,key) return params[key] end}
function millis() return {tofloat=function() return t end} end
arming={is_armed=function() return armed end}
vehicle={get_mode=function() return mode end}
local function location()
 local lat,lon=0,0
 return {lat=function(_,v) if v then lat=v else return lat end end,
         lng=function(_,v) if v then lon=v else return lon end end,
         alt=function() return 10000 end,get_distance=function() return dist end}
end
Location=location
gps={horizontal_accuracy=function() return hacc end,primary_sensor=function() return 0 end,status=function() return fix end,last_fix_time_ms=function() return t-age end,time_week=function() return 2400 end,time_week_ms=function() return 100 end}
ahrs={get_position=function() return location() end,
get_relative_position_NED_home=function() return {z=function() return -height end} end,
get_velocity_NED=function() return {x=function() return speed end,y=function() return 0 end,z=function() return vertical end} end}
local function item(i)
 local cmd=(i==1 and 22 or i==16 and 20 or i%2==1 and 19 or 16)
 local point=math.floor((i-2)/2)
 return {command=function() return cmd end,x=function() return 450000000+point*100 end,y=function() return 210000000 end,
 z=function() return 15 end,frame=function() return 3 end,param1=function() return i==3 and 90 or 0 end}
end
mission={num_commands=function() return 17 end,get_current_nav_index=function() return idx end,
get_current_nav_id=function() return item(idx):command() end,get_item=function(_,i) return item(i) end,
set_current_cmd=function(_,i) advance[#advance+1]=i;idx=i;return true end}
local update,delay=assert(loadfile(script))()
local function ticks(ms)
 for i=1,math.floor(ms/20) do t=t+20;update,delay=update() end
end
local function seen(str) for _,v in ipairs(logs) do if v:find(str,1,true) then return true end end return false end
ticks(6000)
assert(seen("ready; arrival DYN2"))
if scenario=="boot_token" then
 -- A token first observed while armed must never authorize after landing.
 armed=true;mode=3;idx=3;dist=0;params.SCR_USER5=123.0
 ticks(4000);armed=false;mode=4;ticks(2000)
 assert(caps==0 and not seen("PLAN 123"));return
end
params.SCR_USER5=123.0;ticks(100)
assert(seen("PLAN 123 2 3 512 100"))
armed=true;mode=3;idx=2;dist=0;ticks(3000);assert(caps==0,"waypoint not hold")
idx=3;dist=50;ticks(5000);assert(caps==0,"far from target")
dist=0;fix=2;ticks(2500);assert(caps==0,"invalid GPS")
fix=3;age=3000;ticks(2500);assert(caps==0,"stale GPS")
age=100;hacc=10;ticks(2000);assert(caps==0,"poor horizontal accuracy");hacc=1;height=11;ticks(2500);assert(caps==0,"wrong altitude")
height=15;speed=2.1;ticks(2500);assert(caps==0,"moving")
speed=0
vertical=1.1;ticks(2500);assert(caps==0,"vertical moving")
vertical=0
if scenario=="uart_error" then
 ticks(5000);assert(caps==1 and seen("PLAN STOP") and seen("FAIL 100 ready ERR 0 COMMAND"))
 local f=assert(io.open("APM/scripts/FGD_00000123.txt","rb"));local trace=f:read("*a");f:close()
 assert(trace:find("FAIL 100 ready ERR 0 COMMAND",1,true),"specific UART error must persist")
 return
end
if scenario=="release_ack_lost" then
 ticks(20000);assert(caps==2 and seen("SAVED 100") and seen("SAVED 101") and seen("BATCH 123 3 2"))
 assert(#advance==1 and advance[1]==4)
 return
end
if scenario=="relaxed" then
 dist=4.5;hacc=4.5;height=17.5;speed=1.5;vertical=0.8
 ticks(5000);assert(caps==2,"relaxed conditions allow 2 captures")
 assert(seen("ARRIVED 123 3") and seen("PHOTO OK 100"))
 local file=assert(io.open("APM/scripts/FGD_00000123.txt","rb"))
 local trace=file:read("*a");file:close()
 assert(trace:find("TEST1511 PLAN accepted",1,true) and trace:find("HOLD 3",1,true) and trace:find("PHOTO OK 101",1,true))
 return
end
if scenario=="trace_failure" then
 local original=io.open
 io.open=function(path,mode) if path:find("FGD_",1,true) then return nil,"mock SD error" end;return original(path,mode) end
 ticks(5000);assert(caps==2,"trace failure must not block photos")
 assert(seen("diagnostic SD unavailable"));return
end
if scenario=="pilot_override" then
 ticks(500);mode=5;ticks(2500);mode=3;ticks(3000);assert(caps==0 and #advance==0 and seen("REVOKED"));return
end
if scenario=="bad_checksum" then
 ticks(5000);assert(caps==1 and seen("FAILED") and #advance==1 and advance[1]==16)
 return
end
if scenario=="no_release" then
 ticks(22000);assert(caps==1 and seen("release unconfirmed") and #advance==1 and advance[1]==16)
 return
end
if scenario=="hold_departure" then
 ticks(100);idx=4;ticks(2000);idx=5;dist=0;ticks(3000);assert(caps==0 and seen("PLAN STOP"));return
end
ticks(5000)
assert(caps==2,"exactly two captures")
local f=assert(io.open("APM/scripts/FGD_00000123.txt","rb"));local trace=f:read("*a");f:close()
assert(trace:find("CAPTURE 100\n",1,true) and trace:find("CAPTURE 101\n",1,true),"IDs must be canonical")
assert(not trace:find("CAPTURE 100.0",1,true))
assert(seen("ARRIVED 123 3") and seen("SAVED 100") and seen("SAVED 101") and seen("BATCH 123 3 2"))
assert(#advance==1 and advance[1]==4)
idx=3;ticks(5000);assert(caps==2,"duplicate")
assert(io.open("APM/scripts/FG_000100.jpg","rb"))
assert(io.open("APM/scripts/FG_000101.json","rb"))
