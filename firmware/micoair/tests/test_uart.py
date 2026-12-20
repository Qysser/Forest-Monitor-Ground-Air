"""Host-side Lua test using liblua; no physical UART timing is inferred."""
import ctypes as C
import ctypes.util
import pathlib
import tempfile
import os
import unittest
import zlib
import json

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / 'fg_camera_sd.lua').read_text()
lib = C.CDLL(ctypes.util.find_library('lua5.4') or ctypes.util.find_library('texlua53'))
lib.luaL_newstate.restype = C.c_void_p
for name,args,res in [
    ('luaL_openlibs',[C.c_void_p],None),
    ('luaL_loadstring',[C.c_void_p,C.c_char_p],C.c_int),
    ('lua_pcallk',[C.c_void_p,C.c_int,C.c_int,C.c_int,C.c_longlong,C.c_void_p],C.c_int),
    ('lua_tolstring',[C.c_void_p,C.c_int,C.c_void_p],C.c_char_p),
    ('lua_close',[C.c_void_p],None),
]:
    fn=getattr(lib,name); fn.argtypes=args; fn.restype=res

MOCK = r'''
local clock, request, armed, rx, calls, sent = 0, 0, false, "", {}, {}
local payload_file = assert(io.open("fixture.jpg","rb"))
local payload = payload_file:read("*a"); payload_file:close()
local held, baud, get_count = false, 0, 0
local real_open = io.open
if SCENARIO=="disk" then
  function io.open(path, mode)
    if mode=="rb" and path:match("FG_000009%.jpg$") then
      local f=assert(real_open(path,"r+b"))
      f:seek("set",2);f:write("X");f:close()
    end
    return real_open(path,mode)
  end
end
local profile = TEST_PROFILE
local config = {{115200,192},{230400,192},{460800,192},{921600,192},{921600,384}}
local expected_baud, chunk = table.unpack(config[profile+1])
local function add(s) rx=rx..s end
local function sum(s)
  local v=0; for i=1,#s do v=(v+s:byte(i))%65536 end; return v
end
local port={}
function port:begin(v) baud=v end
function port:set_flow_control(v) assert(v==0) end
function port:available() return #rx end
function port:readstring(n) local s=rx:sub(1,n);rx=rx:sub(n+1);return s end
function port:writestring(s)
  sent[#sent+1]=s
  if s=="FG1 INFO\n" then
    add(string.format("FG1 INFO %d %d 1 %d\n", expected_baud,chunk, SCENARIO=="mismatch" and ((profile+1)%5) or profile))
  elseif s:match("^FG1 CAP ") then
    local id=s:match("CAP (%d+)")
    held=true
    add(string.format("FG1 READY %s %d %d 1200 100 %s\n",id,#payload,SCENARIO=="size" and 800 or 1600,HASH))
  elseif s:match("^FG1 GET ") then
    local id, off, n = s:match("GET (%d+) (%d+) (%d+)")
    off,n=tonumber(off),tonumber(n);get_count=get_count+1
    assert(n<=chunk and n>0)
    local data=payload:sub(off+1,off+n)
    if SCENARIO=="timeout" then return #s end
    local check=sum(data)
    if SCENARIO=="corrupt" and get_count==2 then check=(check+1)%65536 end
    if SCENARIO=="hash" and get_count==1 then
      data=data:sub(1,2)..string.char((data:byte(3)+1)%256)..data:sub(4)
      check=sum(data)
    end
    add(string.format("FG1 DATA %s %d %d %d\n",id,off,n,check)..data)
  elseif s:match("^FG1 DONE ") then
    held=false;add("FG1 FREED "..s:match("DONE (%d+)").."\n")
  else error("unexpected command "..s) end
  return #s
end
serial={find_serial=function() return port end}
gcs={send_text=function(_,_,s) calls[#calls+1]=s end}
param={get=function() return request end}
gps={primary_sensor=function() return 0 end,status=function() return 0 end,last_fix_time_ms=function() return nil end}
ahrs={get_position=function() error("unexpected GPS call") end}
arming={is_armed=function() return armed end}
vehicle={get_mode=function() error("unexpected flight mode call") end}
mission={set_current_cmd=function() error("flight mutation") end}
millis=function() return {tofloat=function() return clock end} end
local fn, delay = assert(load(SOURCE))()
assert(baud==expected_baud)
local function tick()
  clock=clock+delay
  fn,delay=fn()
end
for i=1,5 do tick() end
request=9
if SCENARIO=="armed" then armed=true end
for i=1,40000 do
  tick()
  if SCENARIO=="arm_mid" and get_count==2 then armed=true end
  if i%100==0 then
    for _,s in ipairs(calls) do
      if s:match("SAVED 9") or s:match("FAILED 9") then goto done end
    end
    if SCENARIO=="mismatch" or SCENARIO=="armed" then break end
  end
end
::done::
local f=assert(io.open("result.log","w"))
f:write(table.concat(calls,"\n"),"\nGETS ",get_count,"\nHELD ",tostring(held),"\n")
f:close()
'''
class TestUART(unittest.TestCase):
    def run_case(self, profile, scenario):
        payload=b'\xff\xd8'+bytes((i*73+19)%256 for i in range(152034))+b'\xff\xd9'
        with tempfile.TemporaryDirectory() as d:
            old=os.getcwd(); os.chdir(d)
            try:
                pathlib.Path("APM/scripts").mkdir(parents=True)
                pathlib.Path("fixture.jpg").write_bytes(payload)
                source=SCRIPT.replace('local PROFILE = 0',f'local PROFILE = {profile}',1)
                pre=f'TEST_PROFILE={profile}; SCENARIO="{scenario}"; HASH="{zlib.adler32(payload)}"; SOURCE=[====[{source}]====]\n'
                state=lib.luaL_newstate()
                try:
                    lib.luaL_openlibs(state)
                    rc=lib.luaL_loadstring(state,(pre+MOCK).encode())
                    if not rc: rc=lib.lua_pcallk(state,0,0,0,0,None)
                    if rc: self.fail(lib.lua_tolstring(state,-1,None).decode())
                finally: lib.lua_close(state)
                log=pathlib.Path('result.log').read_text()
                meta=pathlib.Path('APM/scripts/FG_000009.json')
                if scenario=='ok':
                    self.assertIn("SAVED 9",log)
                    self.assertIn("TIMING 9",log)
                    self.assertIn("HELD false",log)
                    self.assertEqual(pathlib.Path('APM/scripts/FG_000009.jpg').read_bytes(),payload)
                    m=json.loads(meta.read_text())
                    self.assertEqual((m['width_px'],m['height_px']),(1600,1200))
                    self.assertEqual(m['adler32'],zlib.adler32(payload))
                    self.assertEqual(m['uart_chunk_bytes'],384 if profile==4 else 192)
                    self.assertTrue(m['complete'])
                else:
                    self.assertFalse(meta.exists(),log)
                    self.assertNotIn("SAVED 9",log)
                    if scenario in ('mismatch','armed','size'): self.assertIn('GETS 0',log)
                    if scenario=='arm_mid': self.assertIn('bench armed',log)
                    if scenario in ('corrupt','hash','disk','timeout','size'): self.assertIn('FAILED 9',log)
            finally: os.chdir(old)
    def test_profiles(self):
        for p in range(5):
            with self.subTest(p=p): self.run_case(p,'ok')
    def test_rejects_bad_data(self):
        for s in ('mismatch','armed','arm_mid','corrupt','hash','disk','timeout','size'):
            with self.subTest(s=s): self.run_case(4,s)
if __name__=='__main__': unittest.main(verbosity=2)
