"""SITL demo plus independent onboard AUTO mission for the physical vehicle."""
import json
import math
import queue
import threading
import time
from datetime import datetime
from pathlib import Path
from field_mission import FieldMission

SENSORS = {
    'S1': (3.0, 0.0),
    'S2': (3.0, 3.0),
    'S3': (0.0, 3.0),
}
REAL_S1 = (45.746251, 21.228425)

def horizontal_distance_m(a, b):
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    dlat, dlon = lat2-lat1, lon2-lon1
    h = math.sin(dlat/2)**2+math.cos(lat1)*math.cos(lat2)*math.sin(dlon/2)**2
    return 6371000*2*math.asin(min(1, math.sqrt(h)))

def orbit_points(center, radius=3):
    lat,lon=center
    return [(lat + north/111195, lon + east/(111195*math.cos(math.radians(lat))))
            for north,east in ((radius,0),(0,radius),(-radius,0),(0,-radius),(radius,0))]

def angle_error(a, b):
    return abs((a-b+180) % 360 - 180)

def make_route(sensors, origin, survey):
    if not sensors or any(s not in SENSORS for s in sensors):
        raise ValueError('Select at least one configured sensor')
    route = []
    for sensor in dict.fromkeys(sensors):
        n, e = SENSORS[sensor]
        point = (origin[0]+n, origin[1]+e, origin[2]-3.0)
        route.append({'kind':'MOVE', 'sensor':sensor, 'point':point})
        for heading in ([0,90,180,270] if survey else [0]):
            route.append({'kind':'VIEW', 'sensor':sensor, 'heading':heading, 'point':point})
    route.append({'kind':'MOVE', 'sensor':'BASE',
                  'point':(origin[0],origin[1],origin[2]-3.0)})
    return route

class Controller(threading.Thread):
    def __init__(self, simulation, output, folder):
        super().__init__(daemon=True)
        self.simulation, self.output, self.folder = simulation, output, Path(folder)
        self.requests = queue.Queue()
        self.c = None
        self.stage = 'IDLE'
        self.active = False
        self.armed = False
        self.mode = ''
        self.pos = None
        self.pos_at = self.yaw_at = self.gps_at = 0
        self.yaw = 0
        self.gps = 0
        self.verified = False
        self.stable = None
        self.route = []
        self.failure = None
        self.run_id = None
        self.parameters = {}
        self.hb_at = 0
        self.global_pos = None
        self.global_at = 0
        self.relative_alt = None
        self.real_stage = 'IDLE'
        self.real_until = 0
        self.real_points = []
        self.real_target = None
        self.real_stable = None
        self.real_gps_ok = False
        self.field = None
        self.airborne_notified = False

    def real_transition(self, stage, now, timeout=30):
        self.real_stage=stage
        self.real_until=now+timeout
        self.real_stable=None
        self.emit('stage','REAL '+stage)

    def real_set_target(self, target):
        self.real_target=target
        self.c.mav.set_position_target_global_int_send(
            0,self.system,self.component,6,3576,
            round(target[0]*1e7),round(target[1]*1e7),5.0,
            0,0,0,0,0,0,0,0)

    def real_start(self, now, target=None, hold_seconds=0, altitude_m=8.0):
        if self.field is not None:
            self.airborne_notified=False
            return self.field.start(now,target,hold_seconds,altitude_m)
        if self.simulation or self.real_stage!='IDLE' or self.active or self.armed:
            self.log('Automatic S1 mission refused: mission active or vehicle armed.')
            return
        reasons=[]
        if not self.c or now-self.hb_at>=3:reasons.append('MAVLink heartbeat missing or older than 3 s')
        if self.gps<3:reasons.append(f'GPS fix {self.gps} (requires 3D fix)')
        if now-self.gps_at>=3:reasons.append('GPS_RAW_INT missing or older than 3 s')
        if not self.real_gps_ok:reasons.append('GPS reports fewer than 3 satellites or no 3D fix')
        if not self.global_pos:reasons.append('GLOBAL_POSITION_INT missing or invalid')
        if now-self.global_at>=3:reasons.append('GLOBAL_POSITION_INT older than 3 s')
        if self.relative_alt is None:reasons.append('relative altitude missing')
        elif abs(self.relative_alt)>1.5:reasons.append(f'relative altitude {self.relative_alt:.1f} m (ground requires ±1.5 m)')
        if reasons:
            self.log('Automatic S1 mission refused: '+ '; '.join(reasons))
            return
        distance=horizontal_distance_m(self.global_pos,REAL_S1)
        if distance>20:
            self.log(f'Automatic S1 mission refused: site {distance:.1f} m away (20 m test limit).')
            return
        if self.parameters.get('ARMING_CHECK',0)==0:
            self.log('Automatic S1 mission refused: ArduPilot arming checks disabled.')
            return
        modes=self.c.mode_mapping() or {}
        if 'GUIDED' not in modes or 'RTL' not in modes:
            self.log('Automatic S1 mission refused: GUIDED/RTL unavailable.')
            return
        self.real_points=[REAL_S1]+orbit_points(REAL_S1)
        self.active=True
        self.emit('busy',True)
        self.run_id=datetime.now().strftime('%Y%m%d_%H%M%S_%f')
        self.event('real_mission_start',sensor='S1',distance_m=distance)
        self.c.mav.set_mode_send(self.system,1,modes['GUIDED'])
        self.real_transition('WAIT_GUIDED',now,10)

    def real_abort(self, reason, now):
        self.log('Real mission: '+reason)
        if self.armed and self.c and now-self.hb_at<3:
            self.real_rtl(now)
            self.real_transition('RTL',now,120)
        else:
            self.event('real_mission_end',result=reason)
            self.active=False
            self.emit('busy',False)
            self.real_transition('IDLE',now)

    def real_tick(self, now):
        if self.field is not None:
            return self.field.tick(now)
        stage=self.real_stage
        if stage=='IDLE':return
        if stage=='RTL':
            if not self.armed:
                self.event('real_mission_end',result='disarmed after RTL request')
                self.active=False
                self.emit('busy',False)
                self.real_transition('IDLE',now)
            elif now>self.real_until:
                self.log('RTL landing unconfirmed; check aircraft and RC controller.')
                self.real_until=now+30
            return
        if now-self.hb_at>=3:
            self.log('MAVLink heartbeat stale; autonomous command state unknown. Use RC failsafe/pilot control.')
            self.event('real_mission_end',result='link lost / outcome unknown')
            self.active=False
            self.emit('busy',False)
            self.real_transition('IDLE',now)
            return
        if now>self.real_until:
            self.real_abort('stage timeout; RTL requested if airborne',now)
            return
        if stage=='WAIT_GUIDED':
            if self.mode=='GUIDED':
                self.c.mav.command_long_send(self.system,self.component,400,0,1,0,0,0,0,0,0)
                self.real_transition('WAIT_ARM',now,10)
        elif stage=='WAIT_ARM':
            if self.mode!='GUIDED':self.real_abort('GUIDED mode lost',now)
            elif self.armed:
                self.c.mav.command_long_send(self.system,self.component,22,0,0,0,0,0,0,0,5)
                self.real_transition('TAKEOFF',now,30)
        else:
            if not self.armed:
                self.real_abort('unexpected disarm',now)
            elif self.mode!='GUIDED':
                self.log('Flight mode changed by pilot/failsafe; automation stopped.')
                self.event('real_mission_end',result='mode changed; pilot/failsafe controls vehicle')
                self.active=False
                self.emit('busy',False)
                self.real_transition('IDLE',now)
            elif now-self.global_at>=3 or self.gps<3 or now-self.gps_at>=3:
                self.real_abort('position stale or GPS fix lost',now)
            elif stage=='TAKEOFF':
                if self.relative_alt is not None and self.relative_alt>=4.5:
                    self.real_set_target(self.real_points.pop(0))
                    self.real_transition('TO_S1',now,40)
            elif stage in ('TO_S1','ORBIT'):
                close=(horizontal_distance_m(self.global_pos,self.real_target)<=1.2
                       and self.relative_alt is not None and abs(self.relative_alt-5)<=1.5)
                if not close:self.real_stable=None
                elif self.real_stable is None:self.real_stable=now
                elif now-self.real_stable>=2:
                    self.event('real_waypoint_arrived',stage=stage,target=self.real_target)
                    if self.real_points:
                        self.real_set_target(self.real_points.pop(0))
                        self.real_transition('ORBIT',now,30)
                    else:self.real_abort('survey complete; RTL requested',now)

    def real_ready(self, now):
        return (not self.simulation and self.c is not None and self.armed
                and self.mode == 'GUIDED' and now-self.hb_at < 3
                and self.gps >= 3 and now-self.gps_at < 3
                and self.global_pos is not None and now-self.global_at < 3
                and self.relative_alt is not None and 3 <= self.relative_alt <= 30)

    def real_goto_s1(self, now):
        if not self.real_ready(now):
            self.log('S1 command refused: require fresh GPS, airborne 3-30 m, armed GUIDED and heartbeat.')
            return
        distance = horizontal_distance_m(self.global_pos, REAL_S1)
        if distance > 30:
            self.log(f'S1 command refused: target {distance:.1f} m away; 30 m test limit.')
            return
        self.c.mav.set_position_target_global_int_send(
            0,self.system,self.component,6,3576,
            round(REAL_S1[0]*1e7),round(REAL_S1[1]*1e7),self.relative_alt,
            0,0,0,0,0,0,0,0)
        self.log(f'GUIDED S1 target sent: {distance:.1f} m; altitude {self.relative_alt:.1f} m relative to home.')
        self.event('real_s1_target_sent',latitude=REAL_S1[0],longitude=REAL_S1[1],distance_m=distance)

    def real_rtl(self, now):
        if self.simulation or not self.c or not self.armed or now-self.hb_at>=3:
            self.log('RTL refused: live armed physical vehicle connection required.')
            return
        mapping=self.c.mode_mapping() or {}
        if 'RTL' not in mapping:
            self.log('RTL refused: flight controller does not advertise RTL mode.')
            return
        self.c.mav.set_mode_send(self.system,1,mapping['RTL'])
        self.log('RTL requested; verify mode change and return in telemetry.')
        self.event('real_rtl_requested')

    def emit(self, kind, value):
        self.output.put((kind, value))

    def log(self, text):
        self.emit('log', text)

    def event(self, name, **details):
        row = dict(time=datetime.now().astimezone().isoformat(),
                   event=name, simulation=self.simulation,
                   run_id=self.run_id, **details)
        try:
            with (self.folder/'events_v2.jsonl').open('a',encoding='utf8') as f:
                f.write(json.dumps(row)+'\n')
        except OSError as exc:
            self.log(f'Log write failed: {exc}')
        if name.startswith('real_mission_'):
            self.emit('mission_event',row)

    def transition(self, name, seconds=45):
        self.stage = name
        self.until = time.monotonic()+seconds
        self.stable = None
        self.emit('stage',name)

    def require_sim(self):
        if not self.simulation or not self.verified:
            raise RuntimeError('Flight commands are restricted to verified SITL')

    def command(self, number, *args):
        self.require_sim()
        self.c.mav.command_long_send(self.system,self.component,number,0,
                                    *(list(args)+[0]*(7-len(args))))

    def set_mode(self, mode):
        self.require_sim()
        self.c.mav.set_mode_send(self.system,1,self.c.mode_mapping()[mode])

    def move(self, point):
        self.require_sim()
        self.c.mav.set_position_target_local_ned_send(
            0,self.system,self.component,1,3576,*point,0,0,0,0,0,0,0,0)

    def finish(self, result):
        self.event('mission_end', result=result)
        self.active = False
        self.emit('busy',False)
        self.transition('IDLE')
        self.log(result)

    def land(self, reason):
        self.failure = reason
        self.set_mode('LAND')
        self.log(reason)
        self.transition('LANDING',90)

    def advance(self):
        if not self.route:
            self.set_mode('LAND')
            self.transition('LANDING',90)
            return
        self.item = self.route.pop(0)
        if self.item['kind']=='MOVE':
            self.move(self.item['point'])
            self.log('Travelling to '+self.item['sensor'])
            self.transition('MOVE')
        else:
            self.command(115,self.item['heading'],30,1,0)
            self.log(f"View {self.item['sensor']} / {self.item['heading']} degrees")
            self.transition('VIEW')

    def start_mission(self, payload, now):
        if not self.simulation:
            self.log('Physical drone: telemetry only. No mission or arming sent.')
            return
        if self.active or self.armed:
            self.log('Request refused: mission active or vehicle armed')
            return
        if not self.verified or not self.pos or now-self.pos_at>2 or self.gps<3 or now-self.gps_at>3:
            self.log('Request refused: simulator verification / fresh position / GPS required')
            return
        self.route=make_route(payload['sensors'],self.pos,payload['survey'])
        self.origin=self.pos
        self.run_id=datetime.now().strftime('%Y%m%d_%H%M%S_%f')
        self.failure=None
        self.event('mission_start',sensors=payload['sensors'],survey=payload['survey'])
        self.active=True
        self.emit('busy',True)
        self.set_mode('GUIDED')
        self.transition('WAIT_GUIDED',15)

    def tick(self, now):
        if not self.simulation:
            return  # Physical mission has its own timer and onboard state machine.
        if not self.active:
            return
        if self.stage=='LANDING':
            if not self.armed:
                self.finish('INTERRUPTED: '+self.failure if self.failure else 'COMPLETED: returned and disarmed')
            elif now>self.until:
                self.log('Landing not confirmed. Inspect Mission Planner.')
                self.until=now+30
            return
        if now>self.until:
            if self.armed:
                self.land('Stage timeout; mission interrupted')
            else:
                self.finish('FAILED: arming/mode timeout')
            return
        if self.stage not in ('WAIT_GUIDED','WAIT_ARM'):
            if not self.armed:
                self.finish('INTERRUPTED: unexpected disarm')
                return
            if self.mode!='GUIDED':
                self.finish('INTERRUPTED: mode changed; inspect Mission Planner')
                return
            if now-self.pos_at>3:
                self.land('Position stale; mission interrupted')
                return
        if self.stage=='WAIT_GUIDED' and self.mode=='GUIDED':
            self.command(400,1)  # Normal arm only, no force parameter.
            self.transition('WAIT_ARM',15)
        elif self.stage=='WAIT_ARM' and self.armed:
            self.command(22,0,0,0,0,0,0,3)
            self.transition('TAKEOFF')
        elif self.stage=='TAKEOFF' and self.origin[2]-self.pos[2]>=2.7:
            self.advance()
        elif self.stage=='MOVE':
            self.settled(math.dist(self.pos,self.item['point'])<=0.5,now,2)
        elif self.stage=='VIEW':
            good=(now-self.yaw_at<2 and angle_error(self.yaw,self.item['heading'])<8
                  and math.dist(self.pos,self.item['point'])<=0.5)
            if good and self.stable is not None and now-self.stable>=2:
                self.event('simulated_capture',sensor=self.item['sensor'],heading=self.item['heading'],image_saved=False)
                self.log('SIMULATED capture confirmed by position/heading; no image produced')
                self.advance()
            else:
                self.stable = (self.stable or now) if good else None

    def settled(self, good, now, duration):
        if not good:
            self.stable=None
        elif self.stable is None:
            self.stable=now
        elif now-self.stable>=duration:
            self.event('arrived',sensor=self.item['sensor'],position=self.pos)
            self.advance()

    def run(self):
        from pymavlink import mavutil
        M=mavutil.mavlink
        try:
            endpoint='tcp:127.0.0.1:5762' if self.simulation else 'COM11'
            self.log('Connecting to '+endpoint)
            self.c=mavutil.mavlink_connection(endpoint,baud=115200,source_system=255,source_component=190)
            h=self.c.wait_heartbeat(timeout=15)
            if not h: raise TimeoutError('No heartbeat')
            self.system,self.component=h.get_srcSystem(),h.get_srcComponent()
            if not self.simulation:self.field=FieldMission(self,M)
            self.hb_at=time.monotonic()
            self.emit('connected',endpoint)
            self.c.mav.request_data_stream_send(self.system,self.component,M.MAV_DATA_STREAM_ALL,5,1)
            if self.simulation:
                self.c.mav.param_request_read_send(self.system,self.component,b'SIM_SPEEDUP',-1)
                self.c.mav.command_long_send(self.system,self.component,511,0,32,200000,0,0,0,0,0)
            else:
                for p in ('ARMING_CHECK','AUTO_OPTIONS','FS_GCS_ENABLE','FS_GCS_TIMEOUT',
                          'FS_OPTIONS','RC_OPTIONS','FS_THR_ENABLE','RTL_ALT_FINAL',
                          'RALLY_TOTAL','COMPASS_USE','COMPASS_USE2'):
                    self.c.mav.param_request_read_send(self.system,self.component,p.encode(),-1)
                for msg_id, interval in ((24,1000000),(33,200000)):
                    self.c.mav.command_long_send(self.system,self.component,511,0,
                                                 msg_id,interval,0,0,0,0,0)
                self.log('Physical MAVLink connected; S1 alert uploads onboard AUTO mission after explicit enable.')
            next_hb=0
            while True:
                now=time.monotonic()
                if now>=next_hb:
                    self.c.mav.heartbeat_send(6,8,0,0,4)
                    next_hb=now+1
                m=self.c.recv_match(blocking=True,timeout=0.1)
                if m and m.get_srcSystem()==self.system and m.get_srcComponent()==self.component:
                    kind=m.get_type()
                    if kind=='HEARTBEAT':
                        self.hb_at=now
                        self.armed=bool(m.base_mode & 128)
                        self.mode=mavutil.mode_string_v10(m)
                        self.emit('flight',dict(armed=self.armed,mode=self.mode,status=m.system_status))
                    elif kind=='LOCAL_POSITION_NED':
                        values=(m.x,m.y,m.z)
                        if all(math.isfinite(v) for v in values): self.pos,self.pos_at=values,now
                    elif kind=='ATTITUDE':
                        if math.isfinite(m.yaw): self.yaw,self.yaw_at=math.degrees(m.yaw)%360,now
                    elif kind=='GPS_RAW_INT':
                        self.gps,self.gps_at=m.fix_type,now
                        self.real_gps_ok=m.fix_type>=3 and m.satellites_visible>=3
                        self.emit('gps',f'Fix {m.fix_type} | satellites {m.satellites_visible} | {m.lat/1e7:.7f}, {m.lon/1e7:.7f}')
                    elif kind=='GLOBAL_POSITION_INT':
                        lat,lon=m.lat/1e7,m.lon/1e7
                        if -90<=lat<=90 and -180<=lon<=180 and (lat or lon):
                            self.global_pos=(lat,lon)
                            self.relative_alt=m.relative_alt/1000
                            self.global_at=now
                            self.emit('global_position',f'{lat:.7f}, {lon:.7f} | relative altitude {self.relative_alt:.1f} m')
                            if self.active and self.armed and self.relative_alt>2 and not self.airborne_notified:
                                self.airborne_notified=True
                                self.emit('airborne',self.relative_alt)
                    elif kind=='SYS_STATUS':
                        if m.voltage_battery!=65535: self.emit('battery',m.voltage_battery/1000)
                    elif kind=='STATUSTEXT': self.log(m.text)
                    elif kind=='PARAM_VALUE':
                        name=m.param_id.decode() if isinstance(m.param_id,bytes) else m.param_id
                        name=name.rstrip('\x00')
                        self.parameters[name]=m.param_value
                        self.log(f'{name} = {m.param_value:g}')
                        if name=='SIM_SPEEDUP' and self.simulation:
                            self.verified=True
                            self.emit('verified',True)
                    elif kind=='COMMAND_ACK':
                        if not self.simulation and self.field is None and self.real_stage not in ('IDLE','RTL') and m.command in (400,22) and m.result not in (0,5):
                            self.real_abort(f'command {m.command} rejected ({m.result})',now)
                        if m.command in (22,115,400) and m.result not in (0,5) and self.active:
                            if self.simulation:
                                if self.armed: self.land(f'Command {m.command} rejected ({m.result})')
                                else: self.finish(f'FAILED: command {m.command} rejected ({m.result})')
                    if self.field is not None:
                        self.field.handle(m,now)
                while not self.requests.empty():
                    action,payload=self.requests.get_nowait()
                    if action=='START': self.start_mission(payload,now)
                    elif action=='REAL_GOTO_S1': self.real_goto_s1(now)
                    elif action=='REAL_RTL': self.real_rtl(now)
                    elif action=='REAL_AUTO_S1':
                        if isinstance(payload,dict):
                            self.real_start(now,payload.get('target'),payload.get('hold_seconds',0),payload.get('altitude_m',8.0))
                        else:self.real_start(now,payload)
                    elif action=='LAND' and self.simulation and self.verified and self.armed: self.land('Operator requested early landing')
                    elif action=='STOP':
                        if self.active or self.armed: self.log('Disconnect refused while mission active or armed')
                        else: return
                if now-self.hb_at>5: raise TimeoutError('Heartbeat lost; outcome unknown. Inspect Mission Planner.')
                self.tick(now)
                self.real_tick(now)
        except Exception as exc:
            self.log(f'ERROR: {exc}')
            if self.active:
                self.event('mission_end',result='UNKNOWN',error=str(exc))
            if not self.simulation and self.field is not None and self.field.state=='MONITOR':
                self.log('Link lost: onboard AUTO mission may continue; outcome unconfirmed. RC pilot retains control.')
            elif not self.simulation and self.armed and self.c:
                try:self.real_rtl(time.monotonic())
                except Exception:pass
            if self.simulation and self.verified and self.armed:
                try:
                    self.set_mode('LAND')
                    self.log('LAND requested after error; landing NOT confirmed')
                except Exception: pass
        finally:
            if self.c: self.c.close()
            self.emit('stopped',None)
