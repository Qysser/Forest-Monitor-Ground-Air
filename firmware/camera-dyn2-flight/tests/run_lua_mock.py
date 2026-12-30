import ctypes as C, pathlib, os, tempfile, unittest, json, shutil, subprocess, re
ROOT=pathlib.Path(__file__).resolve().parent
SCRIPT=ROOT.parent/'fg_camera_sd.lua'
TEST=ROOT/'test_lua_arrival.lua'
L=C.CDLL('libtexlua53.so.5')
L.luaL_newstate.restype=C.c_void_p
L.luaL_openlibs.argtypes=[C.c_void_p]
L.luaL_loadstring.argtypes=[C.c_void_p,C.c_char_p]
L.lua_pcallk.argtypes=[C.c_void_p,C.c_int,C.c_int,C.c_int,C.c_longlong,C.c_void_p]
L.lua_tolstring.argtypes=[C.c_void_p,C.c_int,C.c_void_p];L.lua_tolstring.restype=C.c_char_p
L.lua_close.argtypes=[C.c_void_p]
class LuaArrival(unittest.TestCase):
 def run_case(self,case):
  old=os.getcwd()
  with tempfile.TemporaryDirectory() as d:
   os.chdir(d);pathlib.Path('APM/scripts').mkdir(parents=True)
   state=L.luaL_newstate();L.luaL_openlibs(state)
   try:
    code=f'arg={{{json.dumps(str(SCRIPT))},{json.dumps(case)}}}; dofile({json.dumps(str(TEST))})'.encode()
    rc=L.luaL_loadstring(state,code) or L.lua_pcallk(state,0,0,0,0,None)
    self.assertEqual(rc,0,L.lua_tolstring(state,-1,None).decode() if rc else '')
   finally:L.lua_close(state);os.chdir(old)
 def test_main_local_budget(self):
  compiler=shutil.which("texluac") or shutil.which("luac5.3")
  if not compiler:self.skipTest("Lua 5.3 compiler listing unavailable")
  listing=subprocess.check_output([compiler,"-p","-l","-l",str(SCRIPT)],text=True)
  self.assertLessEqual(int(re.search(r"(\d+) locals",listing).group(1)),100)
 def test_success(self):self.run_case('success')
 def test_relaxed(self):self.run_case('relaxed')
 def test_trace_failure(self):self.run_case('trace_failure')
 def test_uart_error_trace(self):self.run_case('uart_error')
 def test_release_ack_lost(self):self.run_case('release_ack_lost')
 def test_no_release(self):self.run_case('no_release')
 def test_bad_checksum(self):self.run_case('bad_checksum')
 def test_pilot_override(self):self.run_case('pilot_override')
 def test_boot_token(self):self.run_case('boot_token')
 def test_hold_departure(self):self.run_case('hold_departure')
if __name__=='__main__':unittest.main()
