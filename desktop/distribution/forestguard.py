"""Forest Guard desktop: environmental observations and local AI, one UI."""
import subprocess, sys, csv
import argparse, base64, ctypes, hashlib, hmac, html, io, ipaddress, json, math, os, queue, re, secrets, socket, socketserver, sqlite3, tempfile, threading, time, uuid, webbrowser
from urllib.request import build_opener, ProxyHandler, HTTPRedirectHandler, Request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from ctypes import wintypes
from urllib.parse import urlsplit, parse_qs, urlencode
from weather_collector import initialize, refresh_for_event
from sensor_registry import SensorRegistry
from micoair_photos import FTPClient, sync_pairs

ROOT=Path(__file__).resolve().parent
DATA=ROOT/'data'
class _DataBlob(ctypes.Structure):
    _fields_=[('cbData',wintypes.DWORD),('pbData',ctypes.POINTER(ctypes.c_ubyte))]

def _camera_key_dpapi(data,protect):
    if os.name!='nt':raise ValueError('Saving the camera key requires Windows')
    source=(ctypes.c_ubyte*len(data)).from_buffer_copy(data)
    incoming=_DataBlob(len(data),source)
    outgoing=_DataBlob()
    crypt=ctypes.WinDLL('crypt32',use_last_error=True)
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    name='CryptProtectData' if protect else 'CryptUnprotectData'
    fn=getattr(crypt,name)
    fn.argtypes=[ctypes.POINTER(_DataBlob),ctypes.c_void_p,ctypes.POINTER(_DataBlob),ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(_DataBlob)]
    fn.restype=wintypes.BOOL
    kernel.LocalFree.argtypes=[ctypes.c_void_p]
    kernel.LocalFree.restype=ctypes.c_void_p
    # User account scope; do not use CRYPTPROTECT_LOCAL_MACHINE.
    if not fn(ctypes.byref(incoming),None,None,None,None,0x1,ctypes.byref(outgoing)):
        raise ValueError('Windows could not '+('protect' if protect else 'unlock')+' the camera key')
    try:return ctypes.string_at(outgoing.pbData,outgoing.cbData)
    finally:kernel.LocalFree(ctypes.cast(outgoing.pbData,ctypes.c_void_p))

def now(): return datetime.now(timezone.utc).isoformat()
def distance(a,b):
    p,q=map(math.radians,(a[0],b[0])); d=math.radians(b[1]-a[1]); h=math.sin((q-p)/2)**2+math.cos(p)*math.cos(q)*math.sin(d/2)**2
    return 6371000*2*math.asin(min(1,math.sqrt(h)))

def consensus_decision(heads):
    values=[float(heads[k]) for k in ('D','Joint')]
    if not all(math.isfinite(v) and 0<=v<=1 for v in values):raise ValueError('Invalid model scores')
    votes=[v>=0.5 for v in values]
    return ('smoke' if all(votes) else 'no_smoke' if not any(votes) else 'uncertain'),sum(values)/2,dict(zip(('D','Joint'),values))

def visual_predict(path,policy):
    if policy=='e04':
        from smoke_app import predict_image
        return predict_image(path)
    if policy!='consensus':raise ValueError('Unknown visual decision policy')
    import torch
    from PIL import Image
    from smoke_app import load_model
    saved,groups,heads=load_model();vectors={};individual={}
    with torch.inference_mode(),Image.open(path) as source:
        image=source.convert('RGB')
        for name in ('D','Joint'):
            head,classes,gid=heads[name]
            if gid not in vectors:
                model,prepare=groups[gid]
                vectors[gid]=model.avgpool(model.features(prepare(image).unsqueeze(0))).flatten(1)
            individual[name]=float(head(vectors[gid]).softmax(1)[0,classes.index('smoke')])
    return consensus_decision(individual)


# Camera PSRAM transport lives here so the installed launcher can update it.
from PIL import Image

_PSRAM_NAME = re.compile(r"FG_[0-9]{4}\.jpg\Z")


class _PsramNoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_PSRAM_OPENER = build_opener(ProxyHandler({}), _PsramNoRedirect())


def _psram_archive_base(address):
    from camera_capture import camera_urls

    address = str(address).strip()
    if "://" not in address:
        address = "http://" + address
    capture, _ = camera_urls(address)
    ip = ipaddress.ip_address(urlsplit(capture).hostname)
    if ip.version != 4 or not ip.is_private or ip.is_loopback or ip.is_link_local:
        raise ValueError("Enter the camera's private LAN IPv4 address")
    return f"http://{ip}:82"


def _psram_request(base, key, path, *, method="GET", limit=5_000_000):
    if not key or key == "CHANGE_THIS_LOCAL_KEY":
        raise ValueError("Enter the private camera archive key")
    req = Request(base + path, method=method, headers={"X-Camera-Key": key})
    with _PSRAM_OPENER.open(req, timeout=8) as response:
        data = response.read(limit + 1)
        if response.status != 200:
            raise ValueError("Camera did not acknowledge the _psram_request")
        if path.startswith("/photo?") and response.headers.get_content_type() != "image/jpeg":
            raise ValueError("Camera did not return a JPEG")
    if len(data) > limit:
        raise ValueError("Camera response is too large")
    return data


def _psram_arm_timer(address, key, duration=120, interval=10):
    if not (10 <= duration <= 300 and 1 <= interval <= 10):
        raise ValueError("Timer must use 10–300 seconds and 1–10 seconds between photos")
    return _psram_request(_psram_archive_base(address), key,
                   "/arm?" + urlencode({"duration": duration, "interval": interval}),
                   method="POST", limit=1024)


def _psram_sync_photos(address, key, destination, on_saved=None):
    """Stop capture and ACK each JPEG only after a validated local copy exists."""
    base = _psram_archive_base(address)
    if _psram_request(base, key, "/storage", limit=100).strip() != b"PSRAM_VOLATILE":
        raise ValueError("This camera is not running the PSRAM archive firmware")
    _psram_request(base, key, "/stop", method="POST", limit=1024)
    names = _psram_request(base, key, "/files", limit=12000).decode("ascii").splitlines()
    if len(names) > 100 or len(names) != len(set(names)) or any(not _PSRAM_NAME.fullmatch(n) for n in names):
        raise ValueError("Invalid image list from camera")
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    saved = []
    for name in names:
        data = _psram_request(base, key, "/photo?" + urlencode({"name": name}))
        if not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
            raise ValueError("Incomplete JPEG from camera: " + name)
        with Image.open(io.BytesIO(data)) as image:
            image.verify()
        path = destination / name
        if path.exists() and path.read_bytes() != data:
            path = destination / f"{path.stem}_{hashlib.sha256(data).hexdigest()[:16]}.jpg"
        if path.exists() and path.read_bytes() != data:
            raise ValueError("Local photo filename collision: " + str(path))
        if not path.exists():
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(dir=destination, suffix=".partial", delete=False) as file:
                    temporary = Path(file.name)
                    file.write(data)
                    file.flush()
                    os.fsync(file.fileno())
                temporary.replace(path)
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
        with Image.open(path) as image:
            image.verify()
        if on_saved is not None:
            on_saved(path)
        saved.append(path)
        _psram_request(base, key, "/ack?" + urlencode({"name": name}), method="POST", limit=1024)
    return saved


# Verified physical AUTO mission used by the earlier field-trial application.
"""Onboard AUTO mission uploaded before arming; never needs per-waypoint GCS control."""
import math
import time


S1 = (45.746251, 21.228425)
MAX_DISTANCE_M = 100.0
TAKEOFF_M = 8.0
ORBIT_RADIUS_M = 3.0


def distance_m(a, b):
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    h = math.sin((lat2-lat1)/2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin((lon2-lon1)/2)**2
    return 12742000 * math.asin(min(1, math.sqrt(h)))


def loop_points(center=S1):
    lat, lon = center
    return [(lat+n/111195.0, lon+e/(111195.0*math.cos(math.radians(lat))))
            for n,e in ((3,0),(3,3),(-3,3),(-3,-3),(3,-3),(3,0))]


def build_plan(origin, target=S1, hold_seconds=0, altitude_m=TAKEOFF_M):
    """ArduPilot reserves seq 0 for HOME; first executable item is TAKEOFF at seq 1."""
    if not 0 <= hold_seconds <= 30:
        raise ValueError('Hold must be between 0 and 30 seconds')
    if not math.isfinite(altitude_m) or not 8 <= altitude_m <= 30:
        raise ValueError('Mission altitude must be 8–30 m')
    # Each hold gives the onboard camera time to acquire and write a verified
    # image. Lua triggers on the hold index; no ground station timer is involved.
    points=[target]+loop_points(target)
    return ([('HOME', origin, 0.0), ('TAKEOFF', origin, altitude_m)] +
            [item for point in points for item in (('WAYPOINT',point,altitude_m),
                                                    ('HOLD',point,altitude_m))] +
            [('RTL',(0.0,0.0),0.0)])


class FieldMission:
    def __init__(self, owner, mavlink):
        self.o, self.M = owner, mavlink
        self.state = 'IDLE'
        self.deadline = 0.0
        self.items = []
        self.origin = None
        self.target = S1
        self.hold_seconds = 0
        self.altitude_m = TAKEOFF_M
        self.arm_time = 0.0
        self.current_seq = -1
        self.upload_last = -1
        self.upload_retry = 0
        self.verify_seq = 0
        self.ground_cancel_until = 0.0
        self.last_ground_disarm = 0.0
        self.camera_result = queue.Queue(maxsize=1)

    def transition(self, state, now, timeout=12):
        self.state, self.deadline = state, now+timeout
        self.o.emit('stage', 'REAL '+state)

    def command(self, command, *params):
        self.o.c.mav.command_long_send(self.o.system,self.o.component,command,0,
                                      *(list(params)+[0]*(7-len(params))))

    def fail(self, reason, now):
        failed_state=self.state
        self.o.log('Field mission stopped: '+reason)
        self.o.event('real_mission_end',result='REFUSED/ABORTED',reason=reason)
        if failed_state in ('WAIT_ARM','WAIT_HOME','WAIT_AUTO'):
            self.ground_cancel_until=now+15
        if self.o.armed and self.state not in ('MONITOR', 'IDLE'):
            if (self.o.relative_alt is not None and self.o.relative_alt>1.5):
                modes=self.o.c.mode_mapping() or {}
                if 'RTL' in modes:self.o.c.mav.set_mode_send(self.o.system,1,modes['RTL'])
                self.o.log('Aircraft may be airborne: RTL requested; no airborne disarm sent.')
            else:
                self.command(self.M.MAV_CMD_COMPONENT_ARM_DISARM,0)
                self.last_ground_disarm=now
        self.o.active=False
        self.o.emit('busy',False)
        self.transition('IDLE',now)

    def start(self, now, target=None, hold_seconds=0, altitude_m=TAKEOFF_M):
        o=self.o
        if now<self.ground_cancel_until:
            o.log('Field mission refused: wait for earlier arming cancellation to settle.');return
        if self.state!='IDLE' or o.active or o.armed:
            o.log('Field mission refused: already active or armed.'); return
        reasons=[]
        if not o.c or now-o.hb_at>=3:reasons.append('fresh MAVLink heartbeat required')
        if o.gps<3 or not o.real_gps_ok or now-o.gps_at>=3:
            reasons.append('fresh 3D GPS fix required')
        if not o.global_pos or now-o.global_at>=3:
            reasons.append('fresh ground GPS position required')
        if o.relative_alt is None or abs(o.relative_alt)>1.5:
            reasons.append('aircraft must be on ground with near-zero relative altitude')
        p=o.parameters
        if p.get('ARMING_CHECK',0)==0:reasons.append('ARMING_CHECK must remain enabled')
        if not (int(p.get('AUTO_OPTIONS',0)) & 2):
            reasons.append('set AUTO_OPTIONS bit 1 (value 2): takeoff without RC throttle')
        if not (int(p.get('FS_OPTIONS',0)) & 2):
            reasons.append('set FS_OPTIONS bit 1 (value 2): continue AUTO on GCS loss')
        if p.get('FS_GCS_ENABLE',0)==0:reasons.append('GCS failsafe must remain enabled')
        if p.get('FS_THR_ENABLE',0)==0:reasons.append('RC/radio failsafe must be enabled')
        if p.get('RTL_ALT_FINAL',-1)!=0:
            reasons.append('RTL_ALT_FINAL must equal 0 to land at HOME')
        if p.get('RALLY_TOTAL',-1)!=0:
            reasons.append('RALLY_TOTAL must equal 0 for return to launch instead of rally point')
        if p.get('SCR_ENABLE')!=1 or p.get('SERIAL4_PROTOCOL')!=28 or p.get('SERIAL4_BAUD')!=115:
            reasons.append('camera Lua and UART4 115200 scripting configuration required')
        if now-o.camera_ready_at>90:
            reasons.append('wait for FGCAM: ready from the onboard script')
        modes=o.c.mode_mapping() or {}
        if 'GUIDED' not in modes or 'AUTO' not in modes or 'RTL' not in modes:
            reasons.append('GUIDED, AUTO and RTL modes must be available')
        if reasons:
            o.log('Field mission refused: '+'; '.join(reasons));return
        self.origin=tuple(o.global_pos)
        self.target=tuple(target) if target is not None else S1
        self.hold_seconds=30  # seven fixed hover windows for onboard SD transfer
        self.altitude_m=altitude_m
        if (len(self.target)!=2 or not all(math.isfinite(v) for v in self.target)
                or not -90<=self.target[0]<=90 or not -180<=self.target[1]<=180):
            o.log('Field mission refused: invalid registered sensor location.');return
        try:self.items=build_plan(self.origin,self.target,hold_seconds,altitude_m)
        except ValueError as exc:o.log('Field mission refused: '+str(exc));return
        longest=max(distance_m(self.origin,point) for kind,point,_ in self.items if kind!='RTL')
        if longest>MAX_DISTANCE_M:
            o.log(f'Field mission refused: farthest point {longest:.1f} m from launch (limit 100 m).');return
        o.run_id=time.strftime('%Y%m%d_%H%M%S')
        o.active=True
        o.emit('busy',True)
        o.emit('home',self.origin)
        o.event('real_mission_start',sensor='S1',origin=self.origin,target=self.target,
                farthest_m=longest,plan=self.items)
        o.log(f'Launch GPS saved: {self.origin[0]:.7f}, {self.origin[1]:.7f}. Uploading onboard AUTO mission.')
        o.c.mav.mission_count_send(o.system,o.component,len(self.items),0)
        self.upload_last=-1
        self.upload_retry=0
        self.transition('UPLOAD',now,8)

    def send_item(self, seq, legacy=False):
        kind,point,alt=self.items[seq]
        cmd={'HOME':self.M.MAV_CMD_NAV_WAYPOINT,
             'TAKEOFF':self.M.MAV_CMD_NAV_TAKEOFF,
             'WAYPOINT':self.M.MAV_CMD_NAV_WAYPOINT,
             'HOLD':self.M.MAV_CMD_NAV_LOITER_TIME,
             'RTL':self.M.MAV_CMD_NAV_RETURN_TO_LAUNCH}[kind]
        lat,lon=point
        frame=(self.M.MAV_FRAME_GLOBAL_RELATIVE_ALT if legacy
               else self.M.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT)
        args=(self.o.system,self.o.component,seq,frame,
              cmd,int(seq==1),1,30 if kind=='HOLD' else 0,0,0,0)
        if legacy:
            self.o.c.mav.mission_item_send(*args,lat,lon,alt,0)
        else:
            self.o.c.mav.mission_item_int_send(*args,round(lat*1e7),round(lon*1e7),alt,0)
        self.upload_last=seq
        self.deadline=time.monotonic()+8

    def handle(self, m, now):
        kind=m.get_type()
        if kind in ('MISSION_REQUEST_INT','MISSION_REQUEST') and self.state=='UPLOAD':
            if getattr(m,'mission_type',0)!=0:return
            if not 0<=m.seq<len(self.items):
                self.fail(f'invalid mission item request {m.seq}',now);return
            if m.seq>self.upload_last+1:
                self.fail(f'out-of-order mission request {m.seq}',now);return
            self.send_item(m.seq,legacy=(kind=='MISSION_REQUEST'))
        elif kind=='MISSION_ACK' and self.state=='UPLOAD':
            if getattr(m,'mission_type',0)!=0:return
            if m.type!=self.M.MAV_MISSION_ACCEPTED or self.upload_last!=len(self.items)-1:
                self.fail(f'mission upload not accepted (ACK {m.type})',now);return
            self.o.log('Autopilot accepted upload; reading back mission before arming.')
            self.o.c.mav.mission_request_list_send(self.o.system,self.o.component,0)
            self.transition('VERIFY_COUNT',now,8)
        elif kind=='MISSION_COUNT' and self.state=='VERIFY_COUNT':
            if getattr(m,'mission_type',0)!=0:return
            if m.count!=len(self.items):
                self.fail(f'readback count {m.count}, expected {len(self.items)}',now);return
            self.verify_seq=1  # ArduPilot overwrites HOME (item 0) on arming.
            self.o.c.mav.mission_request_int_send(self.o.system,self.o.component,1,0)
            self.transition('VERIFY_ITEM',now,8)
        elif kind in ('MISSION_ITEM_INT','MISSION_ITEM') and self.state=='VERIFY_ITEM':
            if getattr(m,'mission_type',0)!=0 or m.seq!=self.verify_seq:return
            expected_kind, expected_point, expected_alt=self.items[m.seq]
            expected_cmd={'TAKEOFF':self.M.MAV_CMD_NAV_TAKEOFF,
                          'WAYPOINT':self.M.MAV_CMD_NAV_WAYPOINT,
                          'HOLD':self.M.MAV_CMD_NAV_LOITER_TIME,
                          'RTL':self.M.MAV_CMD_NAV_RETURN_TO_LAUNCH}[expected_kind]
            lat,lon=((m.x/1e7,m.y/1e7) if kind=='MISSION_ITEM_INT' else (m.x,m.y))
            valid=(m.command==expected_cmd and
                   (expected_kind=='RTL' or abs(m.z-expected_alt)<0.3))
            if expected_kind in ('WAYPOINT','HOLD'):
                valid=valid and distance_m((lat,lon),expected_point)<1.0
            if expected_kind=='HOLD':
                valid=valid and abs(m.param1-30)<0.2
            if not valid:
                self.fail(f'readback item {m.seq} differs from planned {expected_kind}',now);return
            self.verify_seq+=1
            if self.verify_seq<len(self.items):
                self.o.c.mav.mission_request_int_send(self.o.system,self.o.component,self.verify_seq,0)
                self.deadline=now+8
            else:
                self.o.log('Onboard mission readback verified, including return command.')
                self.o.c.mav.mission_set_current_send(self.o.system,self.o.component,1)
                self.transition('WAIT_CURRENT',now,8)
        elif kind=='MISSION_CURRENT':
            self.current_seq=m.seq
            if self.state=='WAIT_CURRENT' and m.seq==1:
                modes=self.o.c.mode_mapping() or {}
                self.o.c.mav.set_mode_send(self.o.system,1,modes['GUIDED'])
                self.transition('WAIT_GUIDED',now,10)
            elif self.state=='MONITOR':self.o.log(f'Onboard mission item: {m.seq}')
        elif kind=='HOME_POSITION' and self.state=='WAIT_HOME' and now>=self.arm_time:
            home=(m.latitude/1e7,m.longitude/1e7)
            delta=distance_m(home,self.origin)
            if delta>8:
                self.fail(f'HOME differs from launch GPS by {delta:.1f} m',now);return
            self.o.log(f'Autopilot HOME confirmed: {home[0]:.7f}, {home[1]:.7f}.')
            self.o.emit('home',home)
            modes=self.o.c.mode_mapping() or {}
            self.o.c.mav.set_mode_send(self.o.system,1,modes['AUTO'])
            self.transition('WAIT_AUTO',now,10)
        elif kind=='MISSION_ITEM_REACHED' and self.state=='MONITOR':
            self.o.log(f'Onboard item reached: {m.seq}')
            if m.seq==2:
                self.o.emit('sensor_arrival',{'sensor':'S1','target':self.target})
        elif kind=='COMMAND_ACK' and self.state in ('WAIT_ARM','WAIT_HOME'):
            if m.command==self.M.MAV_CMD_COMPONENT_ARM_DISARM and m.result not in (0,5):
                self.fail(f'arming command rejected ({m.result})',now)

    def tick(self, now):
        o=self.o
        if self.state=='IDLE':
            if (now<self.ground_cancel_until and o.armed
                    and o.relative_alt is not None and abs(o.relative_alt)<1.5
                    and now-self.last_ground_disarm>1):
                self.command(self.M.MAV_CMD_COMPONENT_ARM_DISARM,0)
                self.last_ground_disarm=now
                o.log('Late arm confirmation after cancellation: ground disarm requested.')
            return
        if self.state=='MONITOR':
            if not o.armed:
                if self.current_seq>=len(self.items)-1:
                    o.log('Autopilot disarmed after last mission item; verify landing position in flight log.')
                    o.event('real_mission_end',result='DISARMED_AFTER_RTL')
                else:o.event('real_mission_end',result='DISARMED_EARLY_UNKNOWN')
                o.active=False;o.emit('busy',False);self.transition('IDLE',now)
            elif o.mode not in ('AUTO','RTL','LAND'):
                o.log('Pilot or failsafe changed mode; app stops mission tracking.')
                o.active=False;o.emit('busy',False);self.transition('IDLE',now)
            return
        if now>self.deadline:
            if self.state=='UPLOAD' and self.upload_retry<2:
                self.upload_retry+=1
                if self.upload_last<0:
                    o.c.mav.mission_count_send(o.system,o.component,len(self.items),0)
                else:self.send_item(self.upload_last)
                self.deadline=now+8
                return
            self.fail(f'timeout in {self.state}',now);return
        if self.state=='WAIT_GUIDED' and o.mode=='GUIDED':
            self.command(self.M.MAV_CMD_COMPONENT_ARM_DISARM,1)
            self.transition('WAIT_ARM',now,12)
        elif self.state=='WAIT_ARM' and o.armed:
            self.arm_time=now
            self.command(self.M.MAV_CMD_REQUEST_MESSAGE,self.M.MAVLINK_MSG_ID_HOME_POSITION)
            self.transition('WAIT_HOME',now,10)
        elif self.state=='WAIT_AUTO' and o.mode=='AUTO':
            o.log('AUTO confirmed: FC controls takeoff, S1 loop and RTL independently of laptop.')
            self.transition('MONITOR',now,3600)

class _PhysicalOwner:
    """Single MAVLink serial owner; the HTTP and sensor threads only enqueue requests."""
    def __init__(self, app, conn, mavutil):
        self.app, self.c, self.util = app, conn, mavutil
        self.system = self.component = 0
        self.armed = self.active = self.real_gps_ok = False
        self.mode = ''
        self.gps = 0
        self.hb_at = self.gps_at = self.global_at = 0.0
        self.global_pos = self.relative_alt = None
        self.parameters = {}
        self.run_id = None
        self.camera_ready_at = 0.0
        self.ftp = FTPClient(self.queue_ftp, lambda: not self.armed and
                             not self.app.aircraft_stop.is_set() and not self.app.stop.is_set())
        self.ftp_out = queue.Queue(maxsize=8)
    def queue_ftp(self, payload):
        self.ftp_out.put(payload, timeout=1)
    def emit(self, kind, value):
        with self.app.lock:
            self.app.aircraft_data[kind] = value
            if kind == 'stage': self.app.flight_status = value
    def log(self, message):
        self.app.event('flight_log', 'S1', message)
        with self.app.lock: self.app.flight_status = message
    def event(self, name, **details):
        self.app.event(name, 'S1', json.dumps(details, default=str))
        if name == 'real_mission_end':
            with self.app.lock:
                self.app.flight_enabled = False
                self.app.flight_status = details.get('result', 'Mission ended')
            if details.get('result') == 'DISARMED_AFTER_RTL':
                self.app.flight_requests.put(('SYNC_PHOTOS',None))
    def prepare_camera(self):
        with self.app.lock:
            opts = dict(self.app.flight_options)
        self.app.camera_psram_arm({'url': opts['camera'], 'duration': opts['duration'],
                                   'interval': opts['interval']})
    def receive(self, message, stamp):
        M = self.util.mavlink
        kind = message.get_type()
        if kind == 'HEARTBEAT':
            self.hb_at = stamp
            self.armed = bool(message.base_mode & M.MAV_MODE_FLAG_SAFETY_ARMED)
            self.mode = self.util.mode_string_v10(message)
            self.emit('armed', self.armed)
            self.emit('mode', self.mode)
            self.app.aircraft_data.update(heartbeat_utc=now(), armed=self.armed, mode=self.mode)
        elif kind == 'GPS_RAW_INT':
            self.gps, self.gps_at = int(message.fix_type), stamp
            self.real_gps_ok = self.gps >= 3 and message.satellites_visible >= 3
            self.emit('gps_fix', self.gps)
            self.emit('satellites', int(message.satellites_visible))
            self.app.aircraft_data.update(gps_fix=self.gps, satellites=int(message.satellites_visible), gps_utc=now())
        elif kind == 'GLOBAL_POSITION_INT':
            lat, lon = message.lat/1e7, message.lon/1e7
            if -90 <= lat <= 90 and -180 <= lon <= 180 and (lat or lon):
                self.global_pos, self.global_at = (lat, lon), stamp
                self.relative_alt = message.relative_alt/1000
                self.app.aircraft_data.update(position=self.global_pos, relative_alt=self.relative_alt, position_utc=now())
        elif kind == 'SYS_STATUS':
            self.app.aircraft_data.update(voltage_v=message.voltage_battery/1000 if 0 < message.voltage_battery < 65535 else None,
                                          battery_pct=message.battery_remaining if 0 <= message.battery_remaining <= 100 else None,
                                          battery_utc=now())
        elif kind == 'PARAM_VALUE':
            name=message.param_id.decode() if isinstance(message.param_id, bytes) else message.param_id
            self.parameters[name.rstrip('\x00')] = message.param_value
        elif kind == 'STATUSTEXT':
            self.log(str(message.text))
            if str(message.text).startswith('FGCAM: ready; onboard holds'):
                self.camera_ready_at = stamp
        elif kind == 'FILE_TRANSFER_PROTOCOL':
            self.ftp.receive(message)

class State:
    def __init__(self, folder=DATA, fetch=refresh_for_event):
        self.folder=Path(folder); self.folder.mkdir(parents=True,exist_ok=True); self.db=self.folder/'environment.sqlite3'; self.registry=SensorRegistry(self.folder/'sensors.json'); self.fetch=fetch
        self.lock=threading.RLock(); self.pool=ThreadPoolExecutor(max_workers=2); self.model_lock=threading.Lock(); self.stop=threading.Event(); self.services=[]; self.wireless=None; self.phone=None; self.serial_worker=None; self.serial_stop=threading.Event(); self.phone_url=''; self.monitor=False; self.last_sensor={}; self.weather_status={}; self.pending=set(); self.model_status='Not loaded'; self.camera_status='Not tested'; self.camera_last_at=0; self.jobs={}
        self.sensor_peer=None; self.aircraft_worker=None; self.aircraft_stop=threading.Event(); self.aircraft_data={}; self.aircraft_error=''; self.telemetry_install='idle'
        self.flight_requests=queue.Queue(); self.flight_enabled=False; self.flight_options={}; self.flight_status='Flight dispatch disabled'; self.flight_owner=None; self.flight_field=None; self.flight_syncing=False; self.micoair_sync_status='idle'
        self.camera_sync_lock=threading.Lock()
        self.settings={'diameter':500,'interval':900,'camera':'','auto_analyse':True,'source_modes':{'manual':'visual','camera':'integrated','sensor':'integrated'},'source_auto':{'manual':True,'camera':True,'sensor':True},'weather_enabled':True,'periodic_enabled':True,'fire_history_enabled':False,'notifications_enabled':True,'simulation_enabled':False,'sensor_ip':'','aircraft_port':'COM11','aircraft_baud':115200,'visual_policy':'consensus'}
        self.environmental_status={'status':'WAITING','detail':'Awaiting environmental analysis','at':now()};self.environmental_thread=None
        self.config=self.folder/'settings.json'
        if self.config.exists(): self.settings.update(json.loads(self.config.read_text(encoding='utf-8')))
        with self.connect() as db:
            initialize(db)
            db.executescript('''CREATE TABLE IF NOT EXISTS app_events(id TEXT PRIMARY KEY,stamp TEXT,kind TEXT,sensor TEXT,detail TEXT);
            CREATE TABLE IF NOT EXISTS zones(id TEXT PRIMARY KEY,lat REAL,lon REAL);
            CREATE TABLE IF NOT EXISTS wireless_events(boot TEXT,seq INTEGER,event_id TEXT,PRIMARY KEY(boot,seq));
            CREATE TABLE IF NOT EXISTS visual_results(id TEXT PRIMARY KEY,stamp TEXT,sensor TEXT,file TEXT,label TEXT,score REAL,heads TEXT,seconds REAL);
            CREATE TABLE IF NOT EXISTS energy_readings(id TEXT PRIMARY KEY,stamp TEXT,capacity REAL,used REAL,seconds REAL);
            CREATE TABLE IF NOT EXISTS environmental_runs(processed_at TEXT PRIMARY KEY,observation_date TEXT NOT NULL,status TEXT NOT NULL,result TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS environmental_assessments(id TEXT PRIMARY KEY,result TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS visual_policies(id TEXT PRIMARY KEY,policy TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS observation_context(id TEXT PRIMARY KEY,source TEXT NOT NULL,mode TEXT NOT NULL,sensor TEXT,latitude REAL,longitude REAL,capture_utc TEXT,zone TEXT,weather_status TEXT NOT NULL,fire_status TEXT NOT NULL,archive_path TEXT,operation_id TEXT);
            CREATE TABLE IF NOT EXISTS camera_psram_imports(path TEXT PRIMARY KEY,observation_id TEXT NOT NULL,digest TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS camera_micoair_imports(path TEXT PRIMARY KEY,observation_id TEXT NOT NULL,digest TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS operation_records(id TEXT PRIMARY KEY,kind TEXT NOT NULL,name TEXT NOT NULL,started_utc TEXT NOT NULL,ended_utc TEXT,status TEXT NOT NULL,metadata TEXT NOT NULL,duration_seconds REAL,estimated_seconds REAL);
            ''')
    def environmental_root(self):
        return Path.home()/'Desktop'/'FOREST_GUARD'
    def environmental_import(self):
        folder=self.environmental_root()/'02_Environmental_AI'
        r=json.loads((folder/'environmental_latest.json').read_text(encoding='utf-8-sig'))
        if r.get('model')!='Isolation Forest V1' or r.get('location')!='Timisoara':raise ValueError('Unexpected environmental model or location')
        day=datetime.strptime(r['observation_date'],'%Y-%m-%d').date(); processed=datetime.fromisoformat(r['processed_at'])
        if processed.tzinfo is None or day>processed.date():raise ValueError('Invalid environmental timestamps')
        if r.get('status') not in ('NORMAL','UNUSUAL') or not all(math.isfinite(float(r[k])) for k in ('score','threshold')):raise ValueError('Invalid environmental result')
        if not isinstance(r.get('features'),dict) or not all(math.isfinite(float(v)) for v in r['features'].values()):raise ValueError('Invalid environmental features')
        r['fire_risk']=None
        with self.connect() as db:
            inserted=db.execute('INSERT OR IGNORE INTO environmental_runs VALUES(?,?,?,?)',(r['processed_at'],r['observation_date'],r['status'],json.dumps(r,allow_nan=False))).rowcount
        if inserted:self.event('environmental_analysis','',r['observation_date']+' · '+r['status'])
        return r
    def environmental_snapshot(self):
        history=self.rows('SELECT result FROM environmental_runs ORDER BY processed_at DESC LIMIT 30')
        history=[json.loads(r['result']) for r in history]
        return {'latest':history[0] if history else None,'history':history,'total':self.rows('SELECT COUNT(*) AS n FROM environmental_runs')[0]['n'],'worker':self.environmental_status.copy()}
    def environmental_refresh(self):
        with self.lock:
            if self.environmental_status['status']=='RUNNING':return {'status':'RUNNING'}
            self.environmental_status={'status':'RUNNING','detail':'Downloading source data and evaluating saved model','at':now()}
        def worker():
            proc=None
            try:
                root=self.environmental_root(); folder=root/'02_Environmental_AI'; script=folder/'environmental_live.py'
                python=root/'.venv_environmental'/'Scripts'/'python.exe'
                if not python.is_file():python=root/'.venv_environmental'/'bin'/'python'
                if not python.is_file() or not script.is_file():raise RuntimeError('Environmental model environment or script not found in Desktop/FOREST_GUARD')
                log=self.folder/'environmental_refresh.log'
                with log.open('ab') as stream:
                    stream.write(('\n'+now()+' Environmental refresh\n').encode());stream.flush()
                    proc=subprocess.Popen([str(python),str(script)],cwd=str(folder),stdout=stream,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                    started=time.monotonic()
                    while proc.poll() is None:
                        if self.stop.wait(.5) or time.monotonic()-started>300:
                            proc.kill();proc.wait();raise RuntimeError('Environmental refresh interrupted or timed out')
                    if proc.returncode:raise RuntimeError('Refresh failed; see data/environmental_refresh.log')
                result=self.environmental_import()
                self.environmental_status={'status':'READY','detail':'Latest available daily observation: '+result['observation_date'],'at':now()}
            except Exception as e:
                self.environmental_status={'status':'ERROR','detail':str(e),'at':now()}
                if not self.stop.is_set():self.event('environmental_error','',str(e))
            finally:
                if proc is not None and proc.poll() is None:proc.kill();proc.wait()
        self.environmental_thread=threading.Thread(target=worker,daemon=True);self.environmental_thread.start()
        return {'status':'RUNNING'}
    def environmental_periodic(self):
        try:
            r=self.environmental_import();self.environmental_status={'status':'READY','detail':'Imported '+r['observation_date'],'at':now()}
        except Exception as e:self.environmental_status={'status':'WAITING','detail':str(e),'at':now()}
        while not self.stop.is_set():
            latest=self.environmental_snapshot()['latest']; due=True
            if latest:
                due=(datetime.now(timezone.utc)-datetime.fromisoformat(latest['processed_at'])).total_seconds()>=86400
            if due:self.environmental_refresh()
            if self.stop.wait(3600):break
    def environmental_context(self,c,label):
        result={'visual_label':label,'environmental_status':'NOT_LINKED','reason':'Visual-only or no capture location/time','context':None,'fire_risk':None}
        if c.get('mode') not in ('integrated','geographic') or not c.get('capture_utc') or c.get('latitude') is None or c.get('longitude') is None:return result
        if c.get('weather_status')=='DISABLED':result['reason']='Environmental context disabled';return result
        if distance((float(c['latitude']),float(c['longitude'])),(45.771,21.258))>20000:
            result['reason']='Outside provisional 20 km Timisoara station study region';return result
        try:tz=ZoneInfo('Europe/Bucharest')
        except Exception:
            tzfile=self.environmental_root()/'.venv_environmental'/'Lib'/'site-packages'/'tzdata'/'zoneinfo'/'Europe'/'Bucharest'
            with tzfile.open('rb') as f:tz=ZoneInfo.from_file(f,key='Europe/Bucharest')
        captured=datetime.fromisoformat(c['capture_utc']).astimezone(tz).date()
        rows=self.rows('SELECT result FROM environmental_runs WHERE observation_date<=? ORDER BY observation_date DESC,processed_at DESC LIMIT 1',(str(captured),))
        if rows:
            r=json.loads(rows[0]['result']);lag=(captured-datetime.strptime(r['observation_date'],'%Y-%m-%d').date()).days
            if lag<=14:
                result.update(environmental_status=r['status'],reason='Regional daily background, not fire probability or image-time measurement',context={'observation_date':r['observation_date'],'lag_days':lag,'score':r['score'],'threshold':r['threshold'],'model':r['model'],'processed_at':r['processed_at']})
                return result
        result['reason']='No suitable regional daily analysis available within 14 days before capture'
        return result
    def connect(self):
        db=sqlite3.connect(self.db,timeout=20); db.row_factory=sqlite3.Row; return db
    def rows(self,sql,args=()):
        with self.connect() as db: return [dict(r) for r in db.execute(sql,args).fetchall()]
    def event(self,kind,sensor='',detail='',eid=None):
        eid=eid or uuid.uuid4().hex
        with self.connect() as db: db.execute('INSERT OR IGNORE INTO app_events VALUES(?,?,?,?,?)',(eid,now(),kind,sensor,detail))
        return eid
    def zone(self,lat,lon):
        with self.lock,self.connect() as db:
            rows=[dict(r) for r in db.execute('SELECT * FROM zones')]; close=sorted((distance((lat,lon),(r['lat'],r['lon'])),r['id'],r) for r in rows)
            if close and close[0][0]<=self.settings['diameter']/2: return close[0][2]
            z={'id':'Z'+str(len(rows)+1).zfill(2),'lat':lat,'lon':lon};db.execute('INSERT INTO zones VALUES(?,?,?)',(z['id'],lat,lon));return z
    def weather(self,sensor,trigger,eid=None,force=False):
        if not force and not self.settings['weather_enabled']:return
        loc=self.registry.get(sensor)
        if not loc: return
        z=self.zone(loc['latitude'],loc['longitude']); eid=eid or self.event(trigger,sensor,'Weather context requested')
        def work():
            try:
                r=self.fetch(z['id'],z['lat'],z['lon'],trigger,eid,self.db)
                with self.lock:self.weather_status[z['id']]=r['status']
                self.event('weather_'+r['status'].lower(),sensor,z['id'])
            except Exception as e:self.event('weather_error',sensor,str(e))
        self.pool.submit(work)
    def periodic(self):
        last=time.monotonic()
        while not self.stop.wait(1):
            if self.monitor and self.settings['weather_enabled'] and self.settings['periodic_enabled'] and time.monotonic()-last>=self.settings['interval']:
                last=time.monotonic(); zones=set()
                for sid,loc in self.registry.all().items():
                    z=self.zone(loc['latitude'],loc['longitude'])['id']
                    if z not in zones: zones.add(z);self.weather(sid,'periodic_refresh')
    def sensor(self,sid,state,source,boot=None,seq=None):
        if not self.registry.get(sid): raise ValueError('Register sensor first')
        with self.lock,self.connect() as db:
            eid=uuid.uuid4().hex
            if boot is not None:
                cur=db.execute('INSERT OR IGNORE INTO wireless_events VALUES(?,?,?)',(boot,seq,eid))
                if cur.rowcount==0:return False
            db.execute('INSERT INTO app_events VALUES(?,?,?,?,?)',(eid,now(),'sensor_'+state.lower(),sid,source)); self.last_sensor[sid]={'state':state,'at':now(),'source':source}
        self.weather(sid,'sensor_detection',eid)
        if sid=='S1' and state=='MOTION' and source=='Wi-Fi':
            with self.lock:
                if self.flight_enabled:
                    self.flight_enabled=False  # One authentic event per explicit operator enable.
                    self.flight_status='S1 alert received; dispatch queued'
                    self.flight_requests.put(('START',dict(self.flight_options)))
        return True
    def register(self,d):
        sid=d['id'].strip().upper(); item=self.registry.set(sid,d['lat'],d['lon'],source='phone_entry' if d.get('phone') else 'desktop_entry');self.zone(item['latitude'],item['longitude']);self.event('sensor_registered',sid);return item
    def image_context(self,d,source):
        if source not in ('manual','camera','sensor'):raise ValueError('Unknown observation source')
        mode=d.get('mode',self.settings['source_modes'].get(source,'visual'))
        if mode not in ('visual','geographic','integrated'):raise ValueError('Unknown analysis mode')
        context={'source':source,'mode':mode,'sensor':'','latitude':None,'longitude':None,'capture_utc':None,'zone':None,'weather_status':'NOT_REQUESTED','fire_status':'DISABLED'}
        if mode=='visual':return context
        if mode=='integrated':
            sid=d.get('sensor','');loc=self.registry.get(sid)
            if not loc:raise ValueError('Choose a registered observation location')
            context.update(sensor=sid,latitude=loc['latitude'],longitude=loc['longitude'])
        else:
            lat,lon=float(d.get('latitude')),float(d.get('longitude'))
            if not (math.isfinite(lat) and math.isfinite(lon) and -90<=lat<=90 and -180<=lon<=180):raise ValueError('Invalid geographic coordinates')
            context.update(latitude=lat,longitude=lon)
        captured=d.get('capture_utc')
        if not captured and source in ('camera','sensor') and d.get('captured_now'):captured=now()
        if not captured:raise ValueError('Enter the actual image capture date and time')
        t=datetime.fromisoformat(captured.replace('Z','+00:00'))
        if t.tzinfo is None:raise ValueError('Capture time requires a timezone')
        age=(datetime.now(timezone.utc)-t).total_seconds()
        if age < -300:raise ValueError('Capture time is in the future')
        context['capture_utc']=t.astimezone(timezone.utc).isoformat()
        context['zone']=self.zone(context['latitude'],context['longitude'])['id']
        if not self.settings['weather_enabled'] or not d.get('weather',True):context['weather_status']='DISABLED'
        elif age>3600:context['weather_status']='HISTORICAL_NOT_CONNECTED'
        else:context['weather_status']='QUEUED'
        if self.settings['fire_history_enabled'] and d.get('fire',True):context['fire_status']='NOT_CONNECTED'
        return context
    def analyse(self,blob,name,sid='',auto=True,options=None):
        from PIL import Image
        d=dict(options or {}); d.setdefault('sensor',sid); source=d.get('source','manual')
        if len(blob)>20_000_000:raise ValueError('Image too large')
        with Image.open(io.BytesIO(blob)) as im:
            if im.width*im.height>40_000_000:raise ValueError('Image resolution too large')
            im.verify()
        c=self.image_context(d,source)
        iid=uuid.uuid4().hex; p=self.folder/'captures'/(iid+'.jpg'); p.parent.mkdir(exist_ok=True)
        with Image.open(io.BytesIO(blob)) as im:im.convert('RGB').save(p,'JPEG',quality=95)
        with self.lock,self.connect() as db:
            active=db.execute("SELECT id FROM operation_records WHERE status='RECORDING' ORDER BY started_utc DESC LIMIT 1").fetchone()
            db.execute('INSERT INTO observation_context VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(iid,c['source'],c['mode'],c['sensor'],c['latitude'],c['longitude'],c['capture_utc'],c['zone'],c['weather_status'],c['fire_status'],str(p.relative_to(self.folder)),active[0] if active else None))
        self.event('image_received',c['sensor'],name,iid)
        if c['weather_status']=='QUEUED':
            def context_work():
                try:
                    z=self.rows('SELECT * FROM zones WHERE id=?',(c['zone'],))[0]
                    r=self.fetch(z['id'],z['lat'],z['lon'],'image_received',iid,self.db); status=r['status']
                    with self.lock:self.weather_status[z['id']]=status
                except Exception as e:status='UNAVAILABLE';self.event('weather_error',c['sensor'],str(e))
                with self.connect() as db:db.execute('UPDATE observation_context SET weather_status=? WHERE id=?',(status,iid))
            self.pool.submit(context_work)
        if not auto:return {'id':iid,'status':'archived','context':c}
        with self.lock:
            policy=self.settings['visual_policy']
            self.jobs[iid]={'status':'running','start':time.monotonic()}
        def work():
            try:
                with self.model_lock:
                    label,score,heads=visual_predict(p,policy); self.model_status='Loaded'
                sec=time.monotonic()-self.jobs[iid]['start']; row={'id':iid,'stamp':now(),'sensor':c['sensor'],'file':name,'label':label,'score':score,'heads':heads,'seconds':sec,'context':c,'policy':policy}
                try:row['environmental_assessment']=self.environmental_context(c,label)
                except Exception as e:row['environmental_assessment']={'visual_label':label,'environmental_status':'NOT_LINKED','reason':str(e),'context':None,'fire_risk':None}
                with self.connect() as db:
                    db.execute('INSERT INTO environmental_assessments VALUES(?,?)',(iid,json.dumps(row['environmental_assessment'],allow_nan=False)))
                    db.execute('INSERT INTO visual_results VALUES(?,?,?,?,?,?,?,?)',(iid,row['stamp'],c['sensor'],name,label,score,json.dumps(heads),sec))
                    db.execute('INSERT INTO visual_policies VALUES(?,?)',(iid,policy))
                with self.lock:self.jobs[iid]={'status':'complete',**row}
                self.event('visual_'+label,c['sensor'],f'{policy} score {score:.2%}')
            except Exception as e:
                with self.lock:self.jobs[iid]={'status':'error','error':str(e)}
                self.event('analysis_error',c['sensor'],str(e))
        self.pool.submit(work);return {'id':iid,'status':'running','context':c}
    def start_operation(self,d):
        name=str(d.get('name','')).strip()[:100]; kind=str(d.get('kind','observation'))
        if not name or kind not in ('observation','camera','field_record'):raise ValueError('Enter an experiment name and type')
        metadata={'notes':str(d.get('notes',''))[:2000],'sensor':str(d.get('sensor',''))[:20]}
        for field in ('height_m','hold_s','image_count','battery_mah'):
            v=d.get(field)
            if v not in (None,''):
                v=float(v)
                if not math.isfinite(v) or v<0 or (field=='image_count' and int(v)!=v):raise ValueError('Invalid recorded measurement: '+field)
                metadata[field]=v
        with self.lock,self.connect() as db:
            if db.execute("SELECT 1 FROM operation_records WHERE status='RECORDING'").fetchone():raise ValueError('Finish the active experiment first')
            estimate=db.execute("SELECT AVG(duration_seconds) FROM operation_records WHERE kind=? AND status='COMPLETED'",(kind,)).fetchone()[0]
            oid=uuid.uuid4().hex;db.execute('INSERT INTO operation_records VALUES(?,?,?,?,?,?,?,?,?)',(oid,kind,name,now(),None,'RECORDING',json.dumps(metadata),None,estimate))
        self.event('experiment_started',detail=name);return {'id':oid,'estimated_seconds':estimate}
    def end_operation(self,d):
        oid=d.get('id');status=d.get('status')
        if status not in ('COMPLETED','INTERRUPTED'):raise ValueError('Choose a recorded outcome')
        with self.lock,self.connect() as db:
            row=db.execute("SELECT * FROM operation_records WHERE id=? AND status='RECORDING'",(oid,)).fetchone()
            if not row:raise ValueError('Active experiment not found')
            sec=max(0,(datetime.now(timezone.utc)-datetime.fromisoformat(row['started_utc'])).total_seconds())
            meta=json.loads(row['metadata']);meta['outcome_notes']=str(d.get('notes',''))[:2000]
            db.execute('UPDATE operation_records SET ended_utc=?,status=?,duration_seconds=?,metadata=? WHERE id=?',(now(),status,sec,json.dumps(meta),oid))
        self.event('experiment_'+status.lower(),detail=row['name']);return {'duration_seconds':sec}
    def camera_frame(self,address):
        from camera_capture import camera_urls
        from PIL import Image
        address=str(address).strip()
        if '://' not in address:address='http://'+address
        cap,stream=camera_urls(address);host=urlsplit(cap).hostname
        ip=ipaddress.ip_address(host)
        if ip.version!=4 or not any(ip in ipaddress.ip_network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):raise ValueError('Enter the local camera IPv4 address')
        class NoRedirect(HTTPRedirectHandler):
            def redirect_request(self,*a,**kw):return None
        try:
            with build_opener(ProxyHandler({}),NoRedirect()).open(cap,timeout=4) as response:
                if response.headers.get_content_type()!='image/jpeg':raise ValueError('Camera did not return JPEG')
                data=response.read(5_000_001)
            if len(data)>5_000_000:raise ValueError('Camera frame too large')
            with Image.open(io.BytesIO(data)) as im:im.verify()
            self.camera_status='Live frame received';self.camera_last_at=time.monotonic();return data,address
        except Exception:
            self.camera_status='Unavailable / stale';raise
    def camera_psram_arm(self,d):
        duration=int(d.get('duration',120));interval=int(d.get('interval',10))
        if d.get('key'):self.save_camera_key(d['key'])
        _psram_arm_timer(d['url'],self.camera_key(d),duration,interval)
        self.event('camera_psram_armed','',f'{duration} seconds, {interval} second interval')
        return {'status':'armed','duration':duration,'interval':interval}
    def camera_key_path(self):return self.folder/'camera_key.dpapi'
    def camera_key_status(self):return {'saved':self.camera_key_path().is_file()}
    def save_camera_key(self,key):
        if not isinstance(key,str) or not key or key=='CHANGE_THIS_LOCAL_KEY' or len(key)>256:
            raise ValueError('Enter the camera archive key')
        encrypted=_camera_key_dpapi(key.encode('utf-8'),True)
        path=self.camera_key_path();path.parent.mkdir(parents=True,exist_ok=True)
        temporary=None
        try:
            with tempfile.NamedTemporaryFile(dir=path.parent,suffix='.partial',delete=False) as f:
                temporary=Path(f.name);f.write(encrypted);f.flush();os.fsync(f.fileno())
            os.replace(temporary,path)
        finally:
            if temporary is not None:temporary.unlink(missing_ok=True)
        return self.camera_key_status()
    def camera_key(self,d):
        if d.get('key'):return d['key']
        path=self.camera_key_path()
        if not path.is_file():raise ValueError('Enter and save the camera archive key')
        blob=path.read_bytes()
        if not blob or len(blob)>16384:raise ValueError('Saved camera key is invalid')
        return _camera_key_dpapi(blob,False).decode('utf-8')
    def camera_key_action(self,d):
        if d.get('action')=='save':return self.save_camera_key(d.get('key'))
        if d.get('action')=='forget':
            self.camera_key_path().unlink(missing_ok=True)
            return self.camera_key_status()
        raise ValueError('Unknown camera key action')
    def camera_psram_sync(self,d):
        if not self.camera_sync_lock.acquire(blocking=False):raise ValueError('Camera sync already in progress')
        imported=[];previous=[]
        try:
            if d.get('key'):self.save_camera_key(d['key'])
            def register(path):
                relative=str(path.relative_to(self.folder));digest=hashlib.sha256(path.read_bytes()).hexdigest()
                existing=self.rows('SELECT observation_id,digest FROM camera_psram_imports WHERE path=?',(relative,))
                if existing:
                    if existing[0]['digest']!=digest:raise ValueError('Saved photo changed after import')
                    previous.append(path.name);return
                # The ESP does not record capture time or location. Do not assign
                # download time as capture time or infer the S1 position.
                result=self.analyse(path.read_bytes(),'PSRAM_'+path.name,'',bool(d.get('analyse',False)),
                                    {'source':'camera','mode':'visual'})
                with self.connect() as db:
                    db.execute('INSERT INTO camera_psram_imports VALUES(?,?,?)',(relative,result['id'],digest))
                imported.append({'file':path.name,'id':result['id'],'status':result['status']})
            files=_psram_sync_photos(d['url'],self.camera_key(d),self.folder/'captures'/'psram',on_saved=register)
            self.event('camera_psram_synced','',f'{len(files)} transferred, {len(imported)} newly archived')
            return {'transferred':len(files),'imported':imported,'previously_archived':previous,
                    'folder':str((self.folder/'captures'/'psram').resolve()),
                    'note':'Visual only: the ESP did not provide capture time or geographic location.'}
        finally:self.camera_sync_lock.release()
    def camera_psram_files(self):
        records=self.rows('''SELECT i.observation_id AS id,i.path,v.label,v.score
            FROM camera_psram_imports i LEFT JOIN visual_results v ON v.id=i.observation_id
            ORDER BY i.rowid DESC LIMIT 50''')
        return [{'id':r['id'],'name':Path(r['path']).name,'label':r['label'],'score':r['score']}
                for r in records]
    def camera_psram_photo(self,identifier):
        if not re.fullmatch(r'[0-9a-f]{32}',identifier):raise ValueError('Invalid photo identifier')
        records=self.rows('SELECT path FROM camera_psram_imports WHERE observation_id=?',(identifier,))
        if not records:raise ValueError('Photo not found')
        root=(self.folder/'captures'/'psram').resolve()
        path=(self.folder/records[0]['path']).resolve()
        if path.parent!=root or not path.is_file():raise ValueError('Photo unavailable')
        data=path.read_bytes()
        if len(data)>5_000_000:raise ValueError('Photo too large')
        return {'name':path.name,'blob':base64.b64encode(data).decode('ascii')}
    def micoair_photos(self):
        folder=self.folder/'captures'/'micoair'
        return [{'name':p.name,'metadata':json.loads(p.with_suffix('.json').read_text(encoding='utf-8'))}
                for p in sorted(folder.glob('FG_*.jpg'),key=lambda p:p.stat().st_mtime,reverse=True)
                if re.fullmatch(r'FG_[0-9]{6}(?:_[0-9a-f]{16})?\.jpg',p.name)
                if p.with_suffix('.json').is_file()][:100]
    def micoair_photo(self,name):
        if not re.fullmatch(r'FG_[0-9]{6}(?:_[0-9a-f]{16})?\.jpg',name):raise ValueError('Invalid photo name')
        path=self.folder/'captures'/'micoair'/name
        if not path.is_file() or not path.with_suffix('.json').is_file():raise ValueError('Photo unavailable')
        data=path.read_bytes()
        if len(data)>1_500_000:raise ValueError('Photo too large')
        return {'name':name,'blob':base64.b64encode(data).decode('ascii')}
    def sync_micoair_photos(self,retries=1):
        with self.lock:
            owner=self.flight_owner
            if (not owner or owner.armed or self.flight_syncing or self.flight_enabled or
                    (self.flight_field and self.flight_field.state!='IDLE') or not self.aircraft_worker.is_alive()):
                raise ValueError('Connect disarmed MicoAir telemetry; no sync may already be running')
            if time.monotonic()-owner.hb_at>3:
                raise ValueError('Aircraft heartbeat is stale')
            self.flight_syncing=True;self.micoair_sync_status='running'
        def worker():
            folder=self.folder/'captures'/'micoair'
            def register(path,info):
                relative=str(path.relative_to(self.folder))
                jpg=path.read_bytes();digest=hashlib.sha256(jpg).hexdigest()
                prior=self.rows('SELECT digest FROM camera_micoair_imports WHERE path=?',(relative,))
                if prior:
                    if prior[0]['digest']!=digest:raise ValueError('Previously archived photo changed')
                    return
                # The FC samples GPS at image acknowledgement, not exposure.
                # No verified UTC timestamp is available: analyse visual content only.
                result=self.analyse(jpg,path.name,'',self.settings['source_auto']['camera'],
                                    {'source':'camera','mode':'visual'})
                with self.connect() as db:
                    db.execute('INSERT INTO camera_micoair_imports VALUES(?,?,?)',
                               (relative,result['id'],digest))
                with self.lock:self.micoair_sync_status='Downloaded '+path.name
                self.event('micoair_photo_imported','',path.name)
            try:
                for attempt in range(retries):
                    try:
                        files=sync_pairs(owner.ftp,folder,on_saved=register)
                        for path in folder.glob('FG_*.jpg'):
                            if re.fullmatch(r'FG_[0-9]{6}(?:_[0-9a-f]{16})?\.jpg',path.name) and path.with_suffix('.json').is_file():
                                register(path,None)
                        with self.lock:self.micoair_sync_status=f'Complete: {len(files)} new photos'
                        self.event('micoair_photo_sync','',f'{len(files)} new photos archived')
                        return
                    except Exception as exc:
                        with self.lock:self.micoair_sync_status=f'Retry {attempt+1}/{retries}: {exc}'
                        if attempt+1==retries or self.stop.wait(5):
                            self.event('micoair_photo_sync_error','',str(exc))
                            return
            finally:
                with self.lock:self.flight_syncing=False
        threading.Thread(target=worker,daemon=True).start()
        return {'status':'running'}
    def lan_addresses(self):
        try: return sorted({x[4][0] for x in socket.getaddrinfo(socket.gethostname(),None,socket.AF_INET) if not x[4][0].startswith('127.')})
        except OSError:return []
    def energy(self,d):
        c,u,t=map(float,(d['capacity'],d['used'],d['seconds']))
        if not all(map(math.isfinite,(c,u,t))) or not (0<=u<=c and c>0 and t>0):raise ValueError('Invalid measurements')
        with self.connect() as db:db.execute('INSERT INTO energy_readings VALUES(?,?,?,?,?)',(uuid.uuid4().hex,now(),c,u,t))
        self.event('energy_saved',detail=f'{u:g} mAh / {t:g} s')
    def snapshot(self):
        sensors=[]
        for sid,loc in self.registry.all().items():
            z=self.zone(loc['latitude'],loc['longitude']); sensors.append({'id':sid,**loc,'zone':z['id'],'last':self.last_sensor.get(sid)})
        w=self.rows('SELECT * FROM weather_observations ORDER BY retrieved_utc DESC LIMIT 50'); latest={}
        for r in w:
            latest.setdefault(r['sensor_id'],{k:v for k,v in r.items() if k!='raw_json'})
        results=self.visual_records(limit=10)['items']
        recent_seconds=self.rows('SELECT seconds FROM visual_results ORDER BY stamp DESC LIMIT 30')
        operations=self.rows('SELECT * FROM operation_records ORDER BY started_utc DESC LIMIT 100')
        for op in operations:op['metadata']=json.loads(op['metadata'])
        return {'environmental':self.environmental_snapshot(),'connections':self.connections(),'sensors':sensors,'zones':self.rows('SELECT * FROM zones'),'weather':latest,'weather_status':self.weather_status.copy(),'events':self.rows('SELECT * FROM app_events ORDER BY stamp DESC LIMIT 100'),'visuals':results,'energy':self.rows('SELECT * FROM energy_readings ORDER BY stamp DESC LIMIT 100'),'operations':operations,'lan_addresses':self.lan_addresses(),'observations':self.rows('SELECT * FROM observation_context ORDER BY rowid DESC LIMIT 100'),'settings':self.settings.copy(),'monitor':self.monitor,'wireless':self.wireless is not None,'serial':bool(self.serial_worker and self.serial_worker.is_alive()),'phone_url':self.phone_url,'model':self.model_status,'camera':('Last frame stale' if self.camera_status=='Live frame received' and time.monotonic()-self.camera_last_at>10 else self.camera_status),'average_seconds':sum(r['seconds'] for r in recent_seconds)/len(recent_seconds) if recent_seconds else None}
    def visual_records(self,offset=0,limit=10):
        offset=max(0,int(offset));limit=max(1,min(50,int(limit)))
        with self.connect() as db:
            total=db.execute('SELECT COUNT(*) FROM visual_results').fetchone()[0]
            records=[dict(r) for r in db.execute('SELECT * FROM visual_results ORDER BY stamp DESC, rowid DESC LIMIT ? OFFSET ?',(limit,offset))]
            for r in records:
                rid=r['id']
                pol=db.execute('SELECT policy FROM visual_policies WHERE id=?',(rid,)).fetchone()
                env=db.execute('SELECT result FROM environmental_assessments WHERE id=?',(rid,)).fetchone()
                ctx=db.execute('SELECT * FROM observation_context WHERE id=?',(rid,)).fetchone()
                r['policy']=pol['policy'] if pol else 'e04'
                r['environmental_assessment']=json.loads(env['result']) if env else None
                r['heads']=json.loads(r['heads'])
                r['context']=dict(ctx) if ctx else {'mode':'legacy','source':'unknown','weather_status':'UNVERIFIED_LEGACY_ASSOCIATION'}
                linked=db.execute('''SELECT w.* FROM event_weather_context e JOIN weather_observations w ON w.sensor_id=e.sensor_id AND w.latitude=e.latitude AND w.longitude=e.longitude AND w.observed_utc=e.observed_utc AND w.source=e.source WHERE e.event_id=? AND e.status IN ('STORED','UNCHANGED') ORDER BY e.completed_utc DESC LIMIT 1''',(rid,)).fetchone()
                if linked:r['context']['weather']={k:v for k,v in dict(linked).items() if k!='raw_json'}
        return {'items':records,'total':total,'offset':offset,'next_offset':offset+len(records) if offset+len(records)<total else None}
    def save_settings(self,d):
        v=int(d.get('diameter',self.settings['diameter'])); interval=int(d.get('interval',self.settings['interval']))
        if not 100<=v<=10000 or interval<60:raise ValueError('Invalid zone or refresh interval')
        if d.get('visual_policy',self.settings['visual_policy']) not in ('consensus','e04'):raise ValueError('Invalid visual policy')
        for m in d.get('source_modes',{}).values():
            if m not in ('visual','geographic','integrated'):raise ValueError('Invalid source mode')
        with self.lock:
            self.settings.update(diameter=v,interval=interval)
            if 'visual_policy' in d:self.settings['visual_policy']=d['visual_policy']
            for k in ('auto_analyse','weather_enabled','periodic_enabled','fire_history_enabled','notifications_enabled','simulation_enabled'):
                if k in d:self.settings[k]=bool(d[k])
            for source in ('manual','camera','sensor'):
                if source in d.get('source_modes',{}):
                    m=d['source_modes'][source]
                    if m not in ('visual','geographic','integrated'):raise ValueError('Invalid source mode')
                    self.settings['source_modes'][source]=m
                if source in d.get('source_auto',{}):self.settings['source_auto'][source]=bool(d['source_auto'][source])
            if 'camera' in d:self.settings['camera']=str(d['camera'])[:300]
            self.config.write_text(json.dumps(self.settings,indent=2),encoding='utf-8')
    def connections(self):
        with self.lock:
            data=dict(self.aircraft_data); peer=dict(self.sensor_peer) if self.sensor_peer else None
            running=bool(self.aircraft_worker and self.aircraft_worker.is_alive())
            install=self.telemetry_install; error=self.aircraft_error
        heartbeat=data.get('heartbeat_utc'); age=None
        if heartbeat:age=(datetime.now(timezone.utc)-datetime.fromisoformat(heartbeat)).total_seconds()
        status=('Live telemetry' if running and age is not None and age<5 else 'Stale / no heartbeat' if running else 'Disconnected')
        return {'sensor_expected_ip':self.settings['sensor_ip'],'sensor_peer':peer,'aircraft':{'status':status,'running':running,'last':data,'error':error,'install':install,
                'dispatch_enabled':self.flight_enabled,'mission_stage':self.flight_field.state if self.flight_field else 'IDLE',
                'flight_status':self.flight_status,'target':self.flight_options.get('target'),'photo_syncing':self.flight_syncing,
                'micoair_sync_status':self.micoair_sync_status}}
    def device_settings(self,d):
        ip=str(d.get('sensor_ip',self.settings['sensor_ip'])).strip()
        if ip:
            a=ipaddress.ip_address(ip)
            if a.version!=4 or not any(a in ipaddress.ip_network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):raise ValueError('Enter a private LAN IPv4 address for the sensor')
        port=str(d.get('aircraft_port',self.settings['aircraft_port'])).strip().upper()
        baud=int(d.get('aircraft_baud',self.settings['aircraft_baud']))
        if not re.fullmatch(r'COM[1-9][0-9]{0,3}',port) or baud not in (57600,115200):raise ValueError('Select a valid Windows COM port and baud rate')
        camera=str(d.get('camera',self.settings['camera'])).strip()
        if camera:
            from camera_capture import camera_urls
            if '://' not in camera:camera='http://'+camera
            addr,_=camera_urls(camera);a=ipaddress.ip_address(urlsplit(addr).hostname)
            if a.version!=4 or not any(a in ipaddress.ip_network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):raise ValueError('Enter a private LAN camera IPv4 address')
        with self.lock:
            self.settings.update(sensor_ip=ip,aircraft_port=port,aircraft_baud=baud,camera=camera)
            self.save_settings({})
    def serial_ports(self):
        from serial.tools import list_ports
        return [{'port':p.device,'description':p.description} for p in list_ports.comports()]
    def install_telemetry(self):
        with self.lock:
            if self.telemetry_install=='installing':return
            self.telemetry_install='installing'
        def work():
            try:
                with (self.folder/'telemetry-install.log').open('a',encoding='utf-8') as log:
                    subprocess.run([sys.executable,'-m','pip','install','pymavlink>=2.4.50'],stdout=log,stderr=subprocess.STDOUT,check=True,timeout=300,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                import importlib
                importlib.invalidate_caches()
                from pymavlink.dialects.v20 import ardupilotmega
                result='installed'
            except Exception as exc:result='failed: '+str(exc)
            with self.lock:self.telemetry_install=result
        threading.Thread(target=work,daemon=True).start()
    def enable_flight(self,d):
        altitude=float(d['altitude_m']);hold=30
        if not math.isfinite(altitude) or not 8<=altitude<=30:
            raise ValueError('Altitude 8–30 m required')
        loc=self.registry.get('S1')
        if not loc:raise ValueError('Register S1 location before enabling dispatch')
        with self.lock:
            if not self.wireless:raise ValueError('Start the authenticated Wi-Fi sensor listener')
            if not self.aircraft_worker or not self.aircraft_worker.is_alive() or not self.flight_owner:
                raise ValueError('Connect aircraft telemetry and wait for heartbeat')
            owner=self.flight_owner
            if time.monotonic()-owner.hb_at>=3 or owner.armed or self.flight_field.state!='IDLE':
                raise ValueError('Require fresh heartbeat, disarmed aircraft and idle mission')
            if self.flight_enabled:raise ValueError('A dispatch is already enabled')
            if self.flight_syncing:raise ValueError('Wait for camera photo download to finish')
            self.flight_options={'target':(loc['latitude'],loc['longitude']),
                                 'altitude_m':altitude,'hold_seconds':hold,
                                 'analyse':bool(d.get('analyse',True))}
            self.flight_enabled=True
            self.flight_status='Waiting for one authenticated S1 MOTION event'
        self.event('flight_enabled','S1',f'Target {loc["latitude"]:.7f},{loc["longitude"]:.7f}; altitude {altitude:g} m; hold {hold:g} s')
        return {'enabled':True,'target':self.flight_options['target']}
    def disable_flight(self):
        with self.lock:
            self.flight_enabled=False
            if not self.flight_field or self.flight_field.state=='IDLE':
                self.flight_status='Flight dispatch disabled'
        self.event('flight_disabled','S1')
        return {'enabled':False}
    def flight_rtl(self):
        with self.lock:
            if not self.flight_owner or not self.flight_owner.armed or time.monotonic()-self.flight_owner.hb_at>=3:
                raise ValueError('Live armed aircraft heartbeat required for RTL request')
            self.flight_enabled=False
        self.flight_requests.put(('RTL',None))
        self.event('flight_rtl_requested','S1')
        return {'queued':True}
    def schedule_photo_sync(self):
        try:
            self.sync_micoair_photos(retries=3)
        except ValueError as exc:
            self.event('micoair_photo_sync_wait','',str(exc))
    def start_aircraft(self,d):
        if self.aircraft_worker and self.aircraft_worker.is_alive():raise ValueError('Disconnect aircraft before changing the port')
        self.device_settings(d)
        try:from pymavlink import mavutil
        except ImportError as exc:raise ValueError('Telemetry library missing; use Install telemetry library') from exc
        self.aircraft_stop.clear()
        with self.lock:
            self.aircraft_data={};self.aircraft_error='';self.flight_enabled=False
            self.flight_status='Connecting aircraft telemetry'
        def work():
            c=None
            try:
                c=mavutil.mavlink_connection(self.settings['aircraft_port'],baud=self.settings['aircraft_baud'],
                                              source_system=255,source_component=190)
                owner=_PhysicalOwner(self,c,mavutil)
                h=c.wait_heartbeat(timeout=15)
                if h is None or h.autopilot==mavutil.mavlink.MAV_AUTOPILOT_INVALID or h.type==mavutil.mavlink.MAV_TYPE_GCS:
                    raise RuntimeError('No ArduPilot heartbeat on selected COM port')
                owner.system,owner.component=h.get_srcSystem(),h.get_srcComponent()
                owner.receive(h,time.monotonic())
                field=FieldMission(owner,mavutil.mavlink)
                with self.lock:
                    self.flight_owner=owner;self.flight_field=field
                    self.flight_status='Connected; dispatch disabled'
                    self.aircraft_data['system_id']=owner.system
                c.mav.request_data_stream_send(owner.system,owner.component,mavutil.mavlink.MAV_DATA_STREAM_ALL,5,1)
                for name in ('ARMING_CHECK','AUTO_OPTIONS','FS_GCS_ENABLE','FS_OPTIONS',
                             'FS_THR_ENABLE','RTL_ALT_FINAL','RALLY_TOTAL',
                             'SCR_ENABLE','SERIAL4_PROTOCOL','SERIAL4_BAUD'):
                    c.mav.param_request_read_send(owner.system,owner.component,name.encode(),-1)
                for msg_id,interval in ((24,1000000),(33,200000)):
                    c.mav.command_long_send(owner.system,owner.component,511,0,msg_id,interval,0,0,0,0,0)
                next_hb=0
                while not self.stop.is_set() and not self.aircraft_stop.is_set():
                    stamp=time.monotonic()
                    if stamp>=next_hb:
                        c.mav.heartbeat_send(6,8,0,0,4);next_hb=stamp+1
                    msg=c.recv_match(blocking=True,timeout=.1)
                    if msg and msg.get_srcSystem()==owner.system and msg.get_srcComponent()==owner.component:
                        owner.receive(msg,stamp)
                        field.handle(msg,stamp)
                    try:ftp_payload=owner.ftp_out.get_nowait()
                    except queue.Empty:pass
                    else:c.mav.file_transfer_protocol_send(0,owner.system,owner.component,ftp_payload)
                    while True:
                        try:action,payload=self.flight_requests.get_nowait()
                        except queue.Empty:break
                        if action=='START':
                            with self.lock:self.flight_options=dict(payload)
                            field.start(time.monotonic(),target=payload['target'],hold_seconds=payload['hold_seconds'],altitude_m=payload['altitude_m'])
                        elif action=='RTL' and owner.armed and time.monotonic()-owner.hb_at<3:
                            mapping=c.mode_mapping() or {}
                            if 'RTL' in mapping:
                                c.mav.set_mode_send(owner.system,1,mapping['RTL'])
                                owner.log('Operator RTL requested; verify return and landing with RC.')
                        elif action=='SYNC_PHOTOS':
                            self.schedule_photo_sync()
                        elif action=='STOP':
                            if field.state=='IDLE' and not owner.armed:return
                    if stamp-owner.hb_at>5:raise TimeoutError('Aircraft heartbeat lost; onboard mission outcome unknown')
                    field.tick(time.monotonic())
            except Exception as exc:
                with self.lock:
                    self.aircraft_error=str(exc);self.flight_enabled=False
                    self.flight_status='Aircraft connection lost; mission outcome unconfirmed: '+str(exc)
                self.event('aircraft_error','S1',str(exc))
            finally:
                with self.lock:self.flight_owner=None;self.flight_field=None;self.flight_enabled=False
                if c:c.close()
        self.aircraft_worker=threading.Thread(target=work,daemon=True);self.aircraft_worker.start()
        self.event('aircraft_listener_started',detail='MAVLink command link; dispatch requires explicit enable')
    def stop_aircraft(self):
        with self.lock:
            if self.flight_owner and (self.flight_owner.armed or self.flight_field.state!='IDLE'):
                raise ValueError('Aircraft armed or mission active; use RTL and confirm landing before disconnect')
            self.flight_enabled=False
        self.aircraft_stop.set();self.flight_requests.put(('STOP',None))
        if self.aircraft_worker:self.aircraft_worker.join(timeout=3)
    def stop_wifi(self):
        if not self.wireless:return
        for srv in self.wireless:
            srv.shutdown();srv.server_close();self.services.remove(srv)
        self.wireless=None
    def start_wifi(self,token):
        if self.wireless:return
        if len(token)<24 or token=='YOUR_PRIVATE_TEST_TOKEN':raise ValueError('Use the private token already configured in ESP32')
        app=self
        class Receiver(BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def do_POST(self):
                self.connection.settimeout(5)
                def reply(code,msg):self.send_response(code);self.end_headers();self.wfile.write(msg.encode())
                if self.path!='/sensor':return reply(404,'NOT FOUND')
                if not hmac.compare_digest(self.headers.get('X-Sensor-Token',''),token):return reply(403,'BAD TOKEN')
                boot=self.headers.get('X-Boot-ID','');seq=self.headers.get('X-Sequence','')
                if not re.fullmatch('[0-9a-fA-F]{1,8}',boot) or not re.fullmatch('[1-9][0-9]{0,9}',seq) or int(seq)>0xffffffff:return reply(400,'BAD EVENT ID')
                try:
                    size=int(self.headers.get('Content-Length','0')); assert 0<size<64
                    state={b'SENSOR=S1;EVENT=MOTION':'MOTION',b'SENSOR=S1;EVENT=CLEAR':'CLEAR'}[self.rfile.read(size)]
                    app.sensor('S1',state,'Wi-Fi',boot.lower(),int(seq));
                    with app.lock:app.sensor_peer={'ip':self.client_address[0],'at':now(),'kind':'authenticated event'}
                    return reply(200,'ACK')
                except Exception:return reply(400,'BAD EVENT')
        class Discovery(socketserver.BaseRequestHandler):
            def handle(self):
                data,sock=self.request
                try:
                    if len(data)>160:return
                    prefix,boot,supplied=data.decode('ascii').split(' ',2)
                    if prefix=='S1_DISCOVER' and re.fullmatch('[0-9a-fA-F]{1,8}',boot) and hmac.compare_digest(supplied,token):
                        with app.lock:app.sensor_peer={'ip':self.client_address[0],'at':now(),'kind':'authenticated discovery'}
                        sock.sendto(f'S1_RECEIVER {boot} {token}'.encode('ascii'),self.client_address)
                except (ValueError,UnicodeError):pass
        http=ThreadingHTTPServer(('0.0.0.0',8766),Receiver)
        try:udp=socketserver.ThreadingUDPServer(('0.0.0.0',8767),Discovery)
        except Exception:http.server_close();raise
        self.wireless=(http,udp);self.services.extend(self.wireless)
        for srv in self.wireless:threading.Thread(target=srv.serve_forever,daemon=True).start()
        self.event('wireless_listener_started',detail='Awaiting authentic S1 event')
    def start_serial(self,port):
        if self.serial_worker and self.serial_worker.is_alive():return
        import serial
        conn=serial.Serial(port,115200,timeout=.5); self.serial_stop.clear()
        def work():
            try:
                with conn:
                    while not self.serial_stop.is_set() and not self.stop.is_set():
                        b=conn.readline().strip()
                        if b in (b'SENSOR=S1;EVENT=MOTION',b'SENSOR=S1;EVENT=CLEAR'):self.sensor('S1',b.decode().split('=')[-1],'Serial')
            except Exception as e:self.event('serial_error','S1',str(e))
        self.serial_worker=threading.Thread(target=work,daemon=True);self.serial_worker.start()
    def start_phone(self,host,port):
        if self.phone:
            if self.phone.server_address==(host,port):return self.phone_url
            self.phone.shutdown();self.phone.server_close();self.services.remove(self.phone);self.phone=None;self.phone_url=''
        # User selects the laptop's actual LAN IPv4 address, not the phone's.
        socket.inet_pton(socket.AF_INET,host)
        if host.startswith('127.') or host=='0.0.0.0':raise ValueError('Choose the laptop LAN IPv4 address')
        token=secrets.token_urlsafe(24);app=self
        class Phone(BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def handle_page(self,post=False):
                self.connection.settimeout(10); q=parse_qs(urlsplit(self.path).query)
                if not hmac.compare_digest(q.get('token',[''])[0],token):self.send_error(403);return
                msg=''
                if post:
                    try:
                        n=int(self.headers.get('Content-Length','0'))
                        if not 0<n<4096:raise ValueError('Invalid request')
                        d={k:v[0] for k,v in parse_qs(self.rfile.read(n).decode()).items()};app.register({'id':d['id'],'lat':d['lat'],'lon':d['lon'],'phone':True});msg='Location saved.'
                    except Exception as e:msg=str(e)
                content=f'''<!doctype html><meta name="viewport" content="width=device-width, initial-scale=1"><style>body{{background:#10231a;color:#def2d9;font:17px system-ui;max-width:480px;margin:auto;padding:20px}}input,button{{display:block;width:100%;padding:12px;margin:9px 0;box-sizing:border-box}}button{{background:#85b95c;border:0;border-radius:8px}}</style><h1>FOREST GUARD</h1><h2>Sensor registration</h2><p>{html.escape(msg)}</p><form method="post"><label>Sensor ID<input name="id" value="S1" required></label><label>Latitude<input name="lat" id="lat" type="number" step="any" required></label><label>Longitude<input name="lon" id="lon" type="number" step="any" required></label><button type="button" onclick="if(window.isSecureContext&&navigator.geolocation)navigator.geolocation.getCurrentPosition(p=>{{lat.value=p.coords.latitude;lon.value=p.coords.longitude}},e=>alert(e.message));else alert('GPS requires HTTPS. Copy coordinates from your map app.')">Use phone GPS</button><button>Save location</button></form><p>Local network registration. If GPS is unavailable, paste latitude and longitude from your map app.</p>'''.encode()
                self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Referrer-Policy','no-referrer');self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(content)
            def do_GET(self):self.handle_page()
            def do_POST(self):self.handle_page(True)
        self.phone=ThreadingHTTPServer((host,port),Phone);self.services.append(self.phone);threading.Thread(target=self.phone.serve_forever,daemon=True).start();self.phone_url=f'http://{host}:{port}/?token={token}';return self.phone_url
    def shutdown(self):
        self.stop.set();self.serial_stop.set()
        try:self.stop_aircraft()
        except ValueError:self.aircraft_stop.set()
        for srv in self.services:srv.shutdown();srv.server_close()
        if self.environmental_thread:self.environmental_thread.join(timeout=3)
        self.pool.shutdown(wait=True,cancel_futures=True)

def serve(app,port=0):
    token=secrets.token_urlsafe(24)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*a):pass
        def reply(self,obj,code=200):
            b=json.dumps(obj,ensure_ascii=False).encode();self.send_response(code);self.send_header('Content-Type','application/json');self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(b)
        def auth(self):return hmac.compare_digest(self.headers.get('X-FG-Token',''),token)
        def do_GET(self):
            p=urlsplit(self.path).path
            if p=='/':
                b=(ROOT/'index.html').read_text(encoding='utf-8').replace('__FG_TOKEN__',token).encode();self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(b);return
            if not self.auth():return self.reply({'error':'Unauthorized'},403)
            if p=='/api/state':return self.reply(app.snapshot())
            if p=='/api/camera/psram/key':return self.reply(app.camera_key_status())
            if p=='/api/camera/psram/files':return self.reply({'items':app.camera_psram_files()})
            if p=='/api/camera/micoair/files':return self.reply({'items':app.micoair_photos()})
            if p=='/api/camera/micoair/photo':
                try:return self.reply(app.micoair_photo(parse_qs(urlsplit(self.path).query).get('name',[''])[0]))
                except ValueError as e:return self.reply({'error':str(e)},400)
            if p=='/api/camera/psram/photo':
                try:return self.reply(app.camera_psram_photo(parse_qs(urlsplit(self.path).query).get('id',[''])[0]))
                except ValueError as e:return self.reply({'error':str(e)},400)
            if p=='/api/visual-records':
                query=parse_qs(urlsplit(self.path).query)
                try:return self.reply(app.visual_records(query.get('offset',['0'])[0],query.get('limit',['10'])[0]))
                except ValueError:return self.reply({'error':'Invalid archive page'},400)
            if p=='/api/ports':return self.reply(app.serial_ports())
            if p.startswith('/api/job/'):return self.reply(app.jobs.get(p.split('/')[-1],{'status':'unknown'}))
            return self.reply({'error':'Unknown route'},404)
        def do_POST(self):
            if not self.auth():return self.reply({'error':'Unauthorized'},403)
            try:
                n=int(self.headers.get('Content-Length','0'))
                if not 0<n<29_000_000:raise ValueError('Invalid request size')
                d=json.loads(self.rfile.read(n));p=urlsplit(self.path).path;sid=d.get('sensor','S1');r={'ok':True}
                if p=='/api/settings':app.save_settings(d)
                elif p=='/api/register':r=app.register(d)
                elif p=='/api/monitor':
                    app.monitor=bool(d['enabled']);app.event('monitoring_'+('started' if app.monitor else 'stopped'))
                    if app.monitor:
                        for s in app.registry.all():app.weather(s,'activation')
                elif p=='/api/environmental/refresh':r=app.environmental_refresh()
                elif p=='/api/weather':app.weather(sid,'on_demand',force=True)
                elif p=='/api/energy':app.energy(d)
                elif p=='/api/analyse':r=app.analyse(base64.b64decode(d['blob'],validate=True),Path(d['name']).name,sid,bool(d.get('analyse',True)),d)
                elif p=='/api/operation/start':r=app.start_operation(d)
                elif p=='/api/operation/end':r=app.end_operation(d)
                elif p=='/api/camera/preview':
                    data,address=app.camera_frame(d['url']);
                    if app.settings['camera']!=address:app.save_settings({'camera':address})
                    r={'blob':base64.b64encode(data).decode('ascii'),'stamp':now(),'url':address}
                elif p=='/api/camera/psram/arm':r=app.camera_psram_arm(d)
                elif p=='/api/camera/micoair/sync':r=app.sync_micoair_photos()
                elif p=='/api/camera/psram/sync':r=app.camera_psram_sync(d)
                elif p=='/api/camera/psram/key':r=app.camera_key_action(d)
                elif p=='/api/devices':app.device_settings(d)
                elif p=='/api/aircraft/connect':app.start_aircraft(d)
                elif p=='/api/aircraft/disconnect':app.stop_aircraft()
                elif p=='/api/flight/enable':r=app.enable_flight(d)
                elif p=='/api/flight/disable':r=app.disable_flight()
                elif p=='/api/flight/rtl':r=app.flight_rtl()
                elif p=='/api/aircraft/install':app.install_telemetry()
                elif p=='/api/wifi/stop':app.stop_wifi()
                elif p=='/api/wifi':app.start_wifi(d['token'])
                elif p=='/api/serial':app.start_serial(d['port'])
                elif p=='/api/phone':r={'url':app.start_phone(d['host'],int(d['port']))}
                elif p=='/api/camera':
                    data,address=app.camera_frame(d['url']);app.save_settings({'camera':address});d.update(source='camera',captured_now=True,capture_utc=now());r=app.analyse(data,'camera_'+uuid.uuid4().hex[:8]+'.jpg',sid,bool(d.get('analyse',app.settings['source_auto']['camera'])),d)
                else:return self.reply({'error':'Unknown route'},404)
                return self.reply(r)
            except Exception as e:return self.reply({'error':str(e)},400)
    server=ThreadingHTTPServer(('127.0.0.1',port),Handler);threading.Thread(target=server.serve_forever,daemon=True).start();return server

def main():
    p=argparse.ArgumentParser();p.add_argument('--browser',action='store_true');p.add_argument('--data',type=Path,default=DATA);args=p.parse_args();app=State(args.data);srv=serve(app);url=f'http://127.0.0.1:{srv.server_port}/';threading.Thread(target=app.periodic,daemon=True).start()
    threading.Thread(target=app.environmental_periodic,daemon=True).start()
    app.monitor=True
    for sensor in app.registry.all():app.weather(sensor,'activation')
    try:
        if args.browser:webbrowser.open(url);print('Forest Guard:',url);input('Press Enter to stop Forest Guard.\n')
        else:
            try:import webview
            except ImportError:print('Install pywebview or use --browser');return
            webview.create_window('FOREST GUARD | Ground · Air · AI',url,width=1440,height=950,min_size=(950,650));webview.start()
    finally:srv.shutdown();srv.server_close();app.shutdown()
if __name__=='__main__':main()
