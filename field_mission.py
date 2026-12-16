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
    return [('HOME', origin, 0.0), ('TAKEOFF', origin, altitude_m),
            ('WAYPOINT', target, altitude_m)] + ([('HOLD', target, altitude_m)] if hold_seconds else []) + [
        ('WAYPOINT', point, altitude_m) for point in loop_points(target)
    ] + [('RTL', (0.0,0.0), 0.0)]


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
        modes=o.c.mode_mapping() or {}
        if 'GUIDED' not in modes or 'AUTO' not in modes or 'RTL' not in modes:
            reasons.append('GUIDED, AUTO and RTL modes must be available')
        if reasons:
            o.log('Field mission refused: '+'; '.join(reasons));return
        self.origin=tuple(o.global_pos)
        self.target=tuple(target) if target is not None else S1
        self.hold_seconds=hold_seconds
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
              cmd,int(seq==1),1,self.hold_seconds if kind=='HOLD' else 0,0,0,0)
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
                valid=valid and abs(m.param1-self.hold_seconds)<0.2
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
