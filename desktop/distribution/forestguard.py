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
# BEGIN INLINE MICOAIR; matches micoair_photos.py
"""Download verified camera captures from ArduPilot SD over the existing MAVLink link.

The caller owns the serial port. Feed FTP replies to ``receive`` and send queued
requests on that same owner thread; the transfer worker never reads the port.
"""
import json
import hashlib
import os
import queue
import re
import struct
import threading
import time
import zlib
from pathlib import Path

from PIL import Image


DIRECTORY = '/APM/scripts'
NAME = re.compile(r'FG_([0-9]{6})\.(jpg|json)\Z', re.ASCII | re.I)
MAX_IMAGE = 1_500_000
MAX_JSON = 16_384


class FTPError(RuntimeError):
    pass


class FTPClient:
    """Stop-and-wait MAVFTP client; transport callbacks are serviced by MAVLink owner."""
    def __init__(self, send, permitted, directory=DIRECTORY, on_recovery=None):
        self.send = send
        self.directory=directory
        self.permitted = permitted
        self.replies = queue.Queue(maxsize=32)
        self.seq = int(time.monotonic() * 1000) & 65535
        self.session = 0
        self.wire_sent = 0
        self.foreign_replies = 0
        self.last_foreign = ''
        self.reply_timeout = 2.5
        self.list_timeout = 4.0
        self.on_recovery = on_recovery

    def note_wire_send(self):
        self.wire_sent += 1

    def note_foreign_reply(self, message):
        self.foreign_replies += 1
        self.last_foreign = f'{message.get_srcSystem()}/{message.get_srcComponent()}'

    def receive(self, message):
        try:
            self.replies.put_nowait(bytes(message.payload))
        except queue.Full:
            pass

    def request(self, opcode, data=b'', offset=0, size=None, session=None):
        if not self.permitted():
            raise FTPError('Aircraft armed or disconnected; photo sync stopped')
        if len(data) > 239 or (size is not None and not 0 <= size <= 239):
            raise ValueError('Invalid FTP payload')
        self.seq = (self.seq + 2) & 65535
        seq = self.seq
        sid = self.session if session is None else session
        packet = struct.pack('<HBBBBBBI', seq, sid, opcode,
                             len(data) if size is None else size, 0, 0, 0, offset) + data
        sent_before = self.wire_sent
        foreign_before = self.foreign_replies
        received = rejected = 0
        last_rejected = ''
        attempts = 4 if opcode == 3 else 3
        for attempt in range(attempts):
            if not self.permitted():
                raise FTPError('Aircraft armed or disconnected; photo sync stopped')
            self.send(packet.ljust(251, b'\0'))
            end = time.monotonic() + (self.list_timeout if opcode == 3 else self.reply_timeout)
            while time.monotonic() < end:
                if not self.permitted():
                    raise FTPError('Aircraft armed or disconnected; photo sync stopped')
                try:
                    raw = self.replies.get(timeout=min(.2, max(.001, end-time.monotonic())))
                except queue.Empty:
                    continue
                received += 1
                if len(raw) < 12:
                    rejected += 1
                    last_rejected = f'short reply ({len(raw)} bytes)'
                    continue
                number, response_sid, response_op, count, req_op, _, _, reply_offset = struct.unpack_from('<HBBBBBBI', raw)
                if number != (seq + 1) & 65535 or req_op != opcode or response_op not in (128, 129):
                    rejected += 1
                    last_rejected = f'seq={number}, req={req_op}, op={response_op}'
                    continue
                if count > 239 or len(raw) < 12 + count:
                    raise FTPError('Malformed FTP reply')
                body = raw[12:12+count]
                if response_op == 129:
                    return response_sid, None, body[0] if body else -1, reply_offset
                return response_sid, body, 0, reply_offset
        detail = (f'FTP op={opcode} path={self.directory} offset={offset} seq={seq}; '
                  f'wire sent={self.wire_sent-sent_before}, received={received}, rejected={rejected}, '
                  f'foreign={self.foreign_replies-foreign_before}')
        if last_rejected:
            detail += f'; last rejected {last_rejected}'
        if self.foreign_replies != foreign_before:
            detail += f'; foreign source={self.last_foreign}'
        raise FTPError(f'No FTP reply after {attempt+1} attempts ({detail})')

    def listing(self):
        entries = {}
        offset = 0
        for _ in range(10000):
            _, body, error, _ = self.request(3, self.directory.encode('ascii'), offset=offset)
            if error == 6:  # EOF
                return entries
            if error or body is None:
                raise FTPError(f'Listing failed: {error}')
            names = [entry for entry in body.split(b'\0') if entry]
            if not names:
                raise FTPError('Empty directory page without EOF')
            for entry in names:
                if not entry.startswith(b'F'):
                    continue
                try:
                    filename, size = entry[1:].decode('ascii').split('\t', 1)
                    if NAME.fullmatch(filename) or filename.lower() == 'fg_camera_sd.lua':
                        entries[filename] = int(size)
                except (ValueError, UnicodeDecodeError):
                    continue
            offset += len(names)
        raise FTPError('Directory listing exceeds page limit')

    def _reset_read_session(self, session, reason):
        """ArduCopter 4.6.2 closes an open file only for a matching session ID."""
        _, body, error, _ = self.request(2, session=session)
        if error or body != b'':
            raise FTPError(f'FTP session reset failed: {error}; {reason}')
        self.session = 0
        if self.on_recovery is not None:
            self.on_recovery(f'FTP session {session} reset: {reason}')

    def _close_read_session(self):
        session = self.session
        try:
            _, body, error, _ = self.request(1, session=session)
            if error or body != b'':
                raise FTPError(f'TerminateSession failed: {error}')
        except FTPError as exc:
            # Do not send cleanup packets if armed or no longer connected.
            if not self.permitted():
                raise
            self._reset_read_session(session, str(exc))

    def download(self, name, expected_size, max_size, progress=None):
        if not (NAME.fullmatch(name) or name.lower() == 'fg_camera_sd.lua') or not 0 < expected_size <= max_size:
            raise FTPError('Invalid remote photo or size')
        remote = (self.directory + '/' + name).encode('ascii')
        sid, body, error, _ = self.request(4, remote, session=0)
        if error == 1:
            # Copter 4.6.2's OpenFileRO returns Fail (1) when a file is still
            # open. Directory listing replies can keep that session alive.
            # Reset matching session 0, then issue exactly one fresh open.
            self._reset_read_session(0, f'OpenFileRO rejected for {name} (1)')
            sid, body, error, _ = self.request(4, remote, session=0)
        if error or body is None or len(body) != 4:
            raise FTPError(f'Opening {name} failed: {error}')
        length = struct.unpack('<I', body)[0]
        self.session = sid
        try:
            if length != expected_size:
                raise FTPError(f'{name} changed during listing')
            output = bytearray()
            while len(output) < length:
                pos = len(output)
                _, part, error, reply_offset = self.request(5, offset=pos, size=min(239, length-pos))
                if error or not part or reply_offset != pos or len(part) > length-pos:
                    raise FTPError(f'Incomplete {name} at byte {pos}: {error}')
                output.extend(part)
                if progress:
                    progress(len(output), length)
            return bytes(output)
        finally:
            try:
                self._close_read_session()
            finally:
                self.session = 0


def verified_pair(jpg, metadata, sequence):
    if len(jpg) < 4 or len(jpg) > MAX_IMAGE or not jpg.startswith(b'\xff\xd8') or not jpg.endswith(b'\xff\xd9'):
        raise FTPError('Invalid JPEG markers or size')
    if not 0 < len(metadata) <= MAX_JSON:
        raise FTPError('Invalid JSON size')
    info = json.loads(metadata)
    if (not isinstance(info, dict) or info.get('schema') != 'forestguard.camera.v1' or info.get('complete') is not True
            or info.get('capture_sequence') != sequence or info.get('image') != f'FG_{sequence:06d}.jpg'
            or info.get('bytes') != len(jpg) or info.get('adler32') != zlib.adler32(jpg) & 0xffffffff):
        raise FTPError('Camera metadata does not match JPEG')
    import io
    with Image.open(io.BytesIO(jpg)) as frame:
        if frame.format != 'JPEG' or frame.width * frame.height > 12_000_000:
            raise FTPError('Invalid JPEG dimensions or format')
        frame.load()
        if 'width_px' in info or 'height_px' in info:
            if (info.get('width_px'),info.get('height_px')) != frame.size:
                raise FTPError('JPEG dimensions disagree with JSON')
    return info


def check_camera_script(client, entries):
    """Require an exact known bridge; flight dispatch requires the arrival version."""
    name = next((n for n in entries if n.lower() == 'fg_camera_sd.lua'), None)
    if name:
        script = client.download(name, entries[name], 32768)
        normalized = script.replace(b'\r\n', b'\n').strip()
        digest=hashlib.sha256(normalized).hexdigest()
        if digest in ('406fb4a4141f16e7b82fb9ced3e12173e42c3035fbaac03a4ecc9fa89191b54e', 'ee998ae7cd3b7eac57bbd1601d6da2a8337ccfa3b33ac20ff4d099f949a3359a', '4c97e192eeecbc5d2ad7d96cf3a4a66da3a6fa1a894aa6020da35c109a7d3fb0'):return 'flight'
        if digest == '196313533fad821cade0e80151aa303806eeb6478239030dd365a790a1b5a695':return 'bench'
    raise FTPError('DYN2 Lua version not confirmed. No trigger sent. Archive download is still available.')


def next_sequence(entries, destination, current):
    ids = [int(m[1]) for n in entries if (m := NAME.fullmatch(n))]
    ids.extend(int(m[1]) for f in Path(destination).glob('FG_*')
               if (m := re.match(r'FG_([0-9]{6})[_.]', f.name)))
    if not 0 <= current < 999999 or int(current) != current or max(ids, default=0) >= 999999:
        raise FTPError('Cannot allocate a fresh SCR_USER1 photo ID')
    return max([int(current), *ids]) + 1


def sync_pairs(client, destination, on_saved=None, max_pairs=2300, *,
               on_status=None, on_issue=None, only=None):
    """Verify whole pairs before publishing. Report gaps without assuming capture failure."""
    destination = Path(destination)
    entries = client.listing()
    names = {n.lower(): n for n in entries if NAME.fullmatch(n)}
    ids = sorted({int(n[3:9]) for n in names})[-max_pairs:] if only is None else [only]
    previous = None
    imported = []
    for index, sequence in enumerate(ids, 1):
        if on_issue and previous is not None and sequence > previous + 1:
            gap = str(previous + 1) if sequence == previous + 2 else f'{previous+1}-{sequence-1}'
            on_issue(f'ID {gap}: absent from SD listing')
        previous = sequence
        stem = f'FG_{sequence:06d}'
        jpg_name, json_name = stem+'.jpg', stem+'.json'
        remote_jpg, remote_json = names.get(jpg_name.lower()), names.get(json_name.lower())
        if not remote_jpg or not remote_json:
            reason = 'missing JSON' if remote_jpg else ('missing JPG' if remote_json else 'absent from SD listing')
            if on_issue:
                on_issue(f'{stem}: {reason}')
            continue
        label = f'[{index}/{len(ids)}] {stem}'
        if on_status:
            on_status(label + ' checking metadata')
        jpg_path, json_path = destination/jpg_name, destination/json_name
        if not (0 < entries[remote_json] <= MAX_JSON and 0 < entries[remote_jpg] <= MAX_IMAGE):
            if not on_issue:
                raise FTPError('Invalid remote photo or size')
            on_issue(f'{stem}: invalid file size')
            continue
        metadata = client.download(remote_json, entries[remote_json], MAX_JSON)
        try:
            info = json.loads(metadata)
            if not isinstance(info, dict):
                raise ValueError('invalid JSON object')
            if info.get('complete') is not True:
                if on_issue:
                    on_issue(f'{stem}: JSON not marked complete')
                continue
            if info.get('bytes') != entries[remote_jpg]:
                raise FTPError('JPG size differs from JSON')
            if jpg_path.exists() and json_path.exists() and json_path.read_bytes() == metadata:
                verified_pair(jpg_path.read_bytes(), metadata, sequence)
                continue
        except (ValueError, FTPError, OSError, Image.DecompressionBombError) as exc:
            if not on_issue:
                raise
            on_issue(f'{stem}: {exc}')
            continue

        def progress(done, total):
            if on_status:
                on_status(f'{label} downloading {done*100//total}% ({done}/{total} B)')

        jpg = client.download(remote_jpg, entries[remote_jpg], MAX_IMAGE, progress=progress)
        try:
            verified_pair(jpg, metadata, sequence)
        except (ValueError, FTPError, OSError, Image.DecompressionBombError) as exc:
            if not on_issue:
                raise
            on_issue(f'{stem}: {exc}')
            continue
        if jpg_path.exists() or json_path.exists():
            suffix=hashlib.sha256(jpg+metadata).hexdigest()[:16]
            jpg_path, json_path = destination/(stem+'_'+suffix+'.jpg'), destination/(stem+'_'+suffix+'.json')
            if jpg_path.exists() and json_path.exists():
                verified_pair(jpg_path.read_bytes(),json_path.read_bytes(),sequence)
                continue
        destination.mkdir(parents=True, exist_ok=True)
        # A partial transfer is never presented as a completed photo.
        for path, data in ((jpg_path, jpg), (json_path, metadata)):
            if path.exists() and path.read_bytes() != data:
                raise FTPError(f'Local collision: {path.name}')
            temporary = path.with_suffix(path.suffix+'.partial')
            with temporary.open('wb') as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        imported.append({'name': jpg_name, 'metadata': info})
        if on_saved:
            if on_status:
                on_status(label + ' verified, importing')
            on_saved(jpg_path, info)
    return imported
# END INLINE MICOAIR
CAMERA_RESOLUTIONS = {0:(1600,1200),1:(1280,1024),2:(1280,720),3:(1024,768),4:(800,600),5:(640,480),6:(320,240)}
CAMERA_CHUNKS = (192,256,384,512)
def camera_request_options(data):
    options = tuple(data.get(k,v) for k,v in (('resolution',3),('chunk',512),('count',1)))
    r,c,n = options
    if any(type(x) is not int for x in options) or r not in CAMERA_RESOLUTIONS or c not in CAMERA_CHUNKS or not 1<=n<=20:
        raise ValueError('Invalid camera resolution, chunk or count (1–20)')
    return options

# BEGIN INLINE POSTFLIGHT; regenerate from flight_archive.py before each release
"""Read-only post-flight evidence archive. No flight commands or parameter changes."""
import base64, csv, hashlib, io, json, math, os, re, struct, time, zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from collections import defaultdict
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler

MAX_LOG = 32 * 1024 * 1024
FMT = {'b':'b','B':'B','h':'h','H':'H','i':'i','I':'I','f':'f','d':'d','n':'4s','N':'16s','Z':'64s','c':'h','C':'H','e':'i','E':'I','L':'i','M':'B','q':'q','Q':'Q','a':'64s'}
WANTED = {'GPS','POS','EV','BAT','MODE','MSG','ORGN','CMD'}
def parse_bin(data):
    """Strict FMT-driven reader; reject corrupt or truncated logs rather than resync silently."""
    i=0; types={}; out=defaultdict(list)
    while i<len(data):
        if i+3>len(data) or data[i:i+2]!=b'\xa3\x95':raise ValueError('Invalid DataFlash frame at byte '+str(i))
        t=data[i+2]
        if t==128:
            if i+89>len(data):raise ValueError('Truncated FMT')
            tp,n,name,fmt,cols=struct.unpack_from('<BB4s16s64s',data,i+3)
            types[tp]=(n,name.rstrip(b'\0').decode(),fmt.rstrip(b'\0').decode(),cols.rstrip(b'\0').decode().split(','));i+=89;continue
        if t not in types:raise ValueError('Unknown DataFlash message type at '+str(i))
        n,name,fmt,cols=types[t]
        if n<3 or i+n>len(data):raise ValueError('Truncated DataFlash record')
        if name in WANTED:
            spec='<'+''.join(FMT[k] for k in fmt)
            if struct.calcsize(spec)!=n-3 or len(cols)!=len(fmt):raise ValueError('Unsupported '+name+' format')
            values=struct.unpack_from(spec,data,i+3)
            row={k:(v.rstrip(b'\0').decode(errors='replace') if isinstance(v,bytes) else v/1e7 if x=='L' else v/100 if x in 'cCeE' else v) for k,v,x in zip(cols,values,fmt)}
            if any(isinstance(v,float) and not math.isfinite(v) for v in row.values()):raise ValueError('Nonfinite '+name+' record')
            out[name].append(row)
        i+=n
    if not types:raise ValueError('No DataFlash format records')
    return out
def dist(a,b):
    return 6371000*math.hypot(math.radians(b['Lat']-a['Lat']),math.radians(b['Lng']-a['Lng'])*math.cos(math.radians((a['Lat']+b['Lat'])/2)))
def gps_utc(g):
    if not g or g.get('GWk',0)<2000:return None
    # GPS-UTC offset is 18 seconds for the supported 2026 records; revise after a leap-second change.
    return datetime(1980,1,6,tzinfo=timezone.utc)+timedelta(weeks=g['GWk'],milliseconds=g['GMS'],seconds=-18)
def onboard_plan(commands, takeoff_us):
    """Use a complete, recent onboard CMD sequence; never reconstruct a plan from GPS."""
    candidates=[];current=[]
    for row in sorted(commands,key=lambda x:x['TimeUS']):
        stamp=row['TimeUS']
        if not takeoff_us-600_000_000<=stamp<=takeoff_us:
            continue
        if row.get('CNum')==0:
            if current:candidates.append(current)
            current=[]
        current.append(row)
    if current:candidates.append(current)
    for group in reversed(candidates):
        total=group[0].get('CTot')
        if not isinstance(total,int) or not 3<=total<=100 or len(group)!=total:
            continue
        if any(r.get('CTot')!=total or r.get('CNum')!=i for i,r in enumerate(group)):
            continue
        if group[0].get('CId')!=16 or group[1].get('CId')!=22 or group[-1].get('CId')!=20:
            continue
        if any(r.get('CId') not in (16,19,20,22) for r in group):
            continue
        if any(not all(isinstance(r.get(k),(int,float)) and math.isfinite(r[k]) for k in ('Lat','Lng','Alt')) for r in group):
            continue
        if any(not(-90<=r['Lat']<=90 and -180<=r['Lng']<=180) for r in group[:-1]):
            continue
        if any(r.get('Frame')!=3 for r in group[1:-1]):
            continue
        home=group[0]
        points=[]
        for r in group:
            kind={16:'WAYPOINT',19:'HOLD',20:'RTL',22:'TAKEOFF'}[r['CId']]
            if r['CNum']==0:kind='HOME'
            lat,lon=(home['Lat'],home['Lng']) if kind=='RTL' else (r['Lat'],r['Lng'])
            points.append({'seq':r['CNum'],'kind':kind,'lat':lat,'lon':lon,
                           'alt_m':r['Alt'] if kind not in ('HOME','RTL') else None,
                           'hold_s':r.get('Prm1') if kind=='HOLD' else None})
        return points
    return []
def analyse_bin(data):
    a=parse_bin(data)
    events=sorted(a['EV'],key=lambda x:x['TimeUS'])
    starts=[r['TimeUS'] for r in events if r['Id']==28]
    # Do not silently collapse multiple airborne intervals into one flight.
    if len(starts)!=1:return {'status':'review_required','reason':'Expected exactly one NOT_LANDED event; found '+str(len(starts)),'route':[]}
    lo=starts[0];ends=[r['TimeUS'] for r in events if r['Id']==18 and r['TimeUS']>lo]
    if not ends:return {'status':'incomplete','reason':'No subsequent LAND_COMPLETE event','route':[]}
    hi=ends[0]
    def window(name):return sorted([r for r in a[name] if lo<=r['TimeUS']<=hi],key=lambda r:r['TimeUS'])
    gps=[r for r in window('GPS') if r.get('I')==0 and r.get('Status',0)>=3 and abs(r['Lat'])<=90 and abs(r['Lng'])<=180 and (r['Lat'] or r['Lng'])]
    pos=window('POS');bat=[r for r in window('BAT') if r.get('Inst',0)==0]
    disarm=any(r['Id']==11 and r['TimeUS']>=hi for r in events)
    # A missing GPS interval is not interpolated; distance sums only consecutive samples <=2s apart.
    segments=[(x,y) for x,y in zip(gps,gps[1:]) if 0<y['TimeUS']-x['TimeUS']<=2000000]
    anchor=gps[0] if gps else None;utc=gps_utc(anchor)
    start=(utc-timedelta(microseconds=anchor['TimeUS']-lo)) if utc else None
    end=(start+timedelta(microseconds=hi-lo)) if start else None
    home=next((r for r in reversed(a['ORGN']) if r.get('Type')==1 and r['TimeUS']<=lo),None)
    landing=min(a['POS'],key=lambda r:abs(r['TimeUS']-hi)) if a['POS'] else None
    def delta(key):
        if len(bat)<2 or key not in bat[0] or key not in bat[-1]:return None
        values=[r[key] for r in bat if key in r]
        if any(y<x-0.01 for x,y in zip(values,values[1:])):return None
        return values[-1]-values[0]
    msgs=[str(r.get('Message','')) for r in a['MSG'] if lo-10000000<=r['TimeUS']<=hi+10000000]
    mode_auto=any(r.get('ModeNum',r.get('Mode'))==3 and r['TimeUS']<=hi for r in a['MODE'])
    plan=onboard_plan(a['CMD'],lo)
    inspection=[p for p in plan if p['kind'] not in ('TAKEOFF','HOLD','RTL')]
    target=next((p for p in plan if p['seq']==2 and p['kind']=='WAYPOINT'),None)
    result={'status':'landed_disarmed' if disarm else 'landed_disarm_unconfirmed',
        'start_utc':start.isoformat() if start else None,'end_utc':end.isoformat() if end else None,
        'airborne_s':(hi-lo)/1e6,'gps_samples':len(gps),'gps_gaps':max(0,len(gps)-1-len(segments)),
        'gps_distance_m':sum(dist(x,y) for x,y in segments) if segments else None,
        'max_relative_home_alt_m':max((r['RelHomeAlt'] for r in pos if 'RelHomeAlt' in r),default=None),
        'max_gps_speed_m_s':max((r['Spd'] for r in gps if 'Spd' in r),default=None),
        'consumed_mah':delta('CurrTot'),'consumed_wh':delta('EnrgTot'),
        'min_voltage_v':min((r['Volt'] for r in bat if r.get('Volt',0)>0),default=None),
        'max_current_a':max((r['Curr'] for r in bat if 'Curr' in r),default=None),
        'estimated_home_to_landing_m':dist(home,landing) if home and landing and abs(landing['TimeUS']-hi)<=1000000 else None,
        'auto_mode_observed':mode_auto,'rtl_message_observed':any('RTL' in m.upper() for m in msgs),
        'gcs_failsafe_message':any('GCS' in m.upper() and 'FAILSAFE' in m.upper() for m in msgs),
        'planned_source':'onboard CMD records' if plan else 'unavailable; no complete recent onboard CMD sequence',
        'planned_points':plan,
        'planned_inspection_path_m':sum(dist({'Lat':x['lat'],'Lng':x['lon']},{'Lat':y['lat'],'Lng':y['lon']}) for x,y in zip(inspection,inspection[1:])) if len(inspection)>1 else None,
        'closest_recorded_s1_m':min((dist({'Lat':target['lat'],'Lng':target['lon']},g) for g in gps),default=None) if target else None,
        'route':[{'elapsed_s':(r['TimeUS']-lo)/1e6,'lat':r['Lat'],'lon':r['Lng'],'break_before':i>0 and r['TimeUS']-gps[i-1]['TimeUS']>2000000} for i,r in enumerate(gps)]}
    return result
def airborne_context(app, ident, metrics):
    """Read an optional post-flight environmental sensor log; never controls aircraft."""
    result={'status':'missing','accepted':0,'rejected':0,'measurements':[],
            'scope':'airborne environmental records supplied by a sensor; not regional weather'}
    if not ident or not re.fullmatch(r'[a-f0-9]{64}',ident):return result
    path=app.folder/'airborne_samples'/(ident+'.jsonl')
    if not path.is_file():return result
    try:
        if path.is_symlink() or path.parent.is_symlink():raise ValueError('Symbolic link not allowed')
        with path.open('rb') as stream:raw=stream.read(2*1024*1024+1)
        if len(raw)>2*1024*1024:raise ValueError('Environmental log exceeds 2 MiB limit')
        result['source_sha256']=hashlib.sha256(raw).hexdigest()
        start=datetime.fromisoformat(metrics['start_utc']);end=datetime.fromisoformat(metrics['end_utc'])
        if start.tzinfo is None or end.tzinfo is None:raise ValueError('Flight UTC unavailable')
        groups={};seen=set();quality={}
        for line in raw.decode('utf-8-sig').splitlines():
            if not line.strip():continue
            try:
                x=json.loads(line)
                if x['schema_version']!=1 or x['flight_id']!=ident:raise ValueError()
                stamp=datetime.fromisoformat(x['timestamp_utc'].replace('Z','+00:00'))
                if stamp.tzinfo is None or not start<=stamp<=end:raise ValueError()
                sensor=x['sensor_id'];rid=x['record_id'];name=x['measurement'];unit=x['unit'];q=x['quality']
                if not all(isinstance(v,str) and re.fullmatch(r'[A-Za-z0-9_.-]{1,64}',v) for v in (sensor,rid,name)):raise ValueError()
                if not isinstance(unit,str) or not 1<=len(unit)<=24 or not unit.isprintable():raise ValueError()
                if q not in ('valid','uncalibrated','invalid'):raise ValueError()
                v=x['value']
                if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v):raise ValueError()
                if q=='valid' and (not isinstance(x.get('calibration_id'),str) or not x['calibration_id'].strip()):raise ValueError()
                if (sensor,rid) in seen:raise ValueError()
                seen.add((sensor,rid));result['accepted']+=1;quality[q]=quality.get(q,0)+1
                if q=='valid':
                    g=groups.setdefault((name,unit),{'count':0,'min':v,'max':v})
                    g['count']+=1;g['min']=min(g['min'],v);g['max']=max(g['max'],v)
            except (KeyError,ValueError,TypeError,AttributeError,OverflowError):
                result['rejected']+=1
        result['quality_counts']=quality
        result['measurements']=[{'measurement':n,'unit':u,**g} for (n,u),g in sorted(groups.items())]
        result['status']='review_required' if result['rejected'] or not result['accepted'] else 'available'
    except (OSError,ValueError,TypeError,KeyError,UnicodeError) as e:
        result['status']='review_required';result['reason']=str(e)
    return result

def context(app,r,ident=None):
    result={'weather':None,'visual_session':None,'sensor_events':None,'airborne_environment':airborne_context(app,ident,r),'note':'No verified per-image or per-sensor flight attribution.'}
    if not r.get('start_utc') or not r.get('end_utc'):return result
    try:
        # Match only an operation whose interval contains the whole flight. Never label session images as sortie images.
        ops=app.rows("SELECT id,name FROM operation_records WHERE started_utc<=? AND (ended_utc>=? OR ended_utc IS NULL)",(r['start_utc'],r['end_utc']))
        if len(ops)==1:
            op=ops[0]
            rows=app.rows("SELECT c.source,v.label,COUNT(*) AS n FROM observation_context c LEFT JOIN visual_results v ON v.id=c.id WHERE c.operation_id=? GROUP BY c.source,v.label",(op['id'],))
            result['visual_session']={'operation_id':op['id'],'counts':rows,'scope':'entire recording session, not this flight'}
        # Only time-matched regional weather samples near GPS track; no future-retrieved or remote samples.
        if r['route']:
            start=datetime.fromisoformat(r['start_utc']);lower=(start-timedelta(minutes=30)).isoformat()
            rows=app.rows("SELECT sensor_id,latitude,longitude,observed_utc,retrieved_utc,temperature_c,humidity_pct,wind_kmh,gusts_kmh,precipitation_mm,source FROM weather_observations WHERE observed_utc BETWEEN ? AND ? AND retrieved_utc<=? ORDER BY observed_utc DESC",(lower,r['start_utc'],r['start_utc']))
            point=r['route'][0]
            for w in rows:
                if dist({'Lat':point['lat'],'Lng':point['lon']},{'Lat':w['latitude'],'Lng':w['longitude']})<=1000:
                    result['weather']={k:v for k,v in w.items() if k not in ('latitude','longitude')};result['weather']['scope']='regional pre-flight sample within 1 km; not onboard';break
        result['sensor_events']=app.rows("SELECT sensor,kind,COUNT(*) AS n FROM app_events WHERE stamp BETWEEN ? AND ? AND kind IN ('sensor_motion','sensor_clear') GROUP BY sensor,kind",(r['start_utc'],r['end_utc']))
    except Exception as e:result['context_error']=type(e).__name__
    return result
def narrative(r,c):
    lines=['Measured evidence (deterministic analysis; not a language model).','Status: '+r['status']+'.']
    if r.get('reason'):lines.append(r['reason'])
    if r.get('airborne_s') is not None:lines.append('Airborne interval: %.2f s (NOT_LANDED to LAND_COMPLETE).'%r['airborne_s'])
    if r.get('gps_distance_m') is not None:lines.append('GPS track estimate: %.2f m; %s gaps, no interpolation.'%(r['gps_distance_m'],r['gps_gaps']))
    if r.get('estimated_home_to_landing_m') is not None:lines.append('Onboard HOME-to-landing estimate: %.2f m; not independent surveyed accuracy.'%r['estimated_home_to_landing_m'])
    if r.get('planned_points'):
        lines.append('Mission plan: %s onboard CMD items; inspection path excludes RTL trajectory.'%len(r['planned_points']))
        if r.get('closest_recorded_s1_m') is not None:lines.append('Closest recorded GPS fix to commanded S1: %.2f m; spatial proximity only, not waypoint arrival timing.'%r['closest_recorded_s1_m'])
    else:lines.append('No verified onboard mission plan to compare against the GPS trace.')
    if r.get('gcs_failsafe_message'):lines.append('GCS failsafe message recorded; investigate the communications link.')
    if c['weather']:lines.append('Regional weather available; not airborne measurements.')
    else:lines.append('No verified matching pre-flight weather sample.')
    air=c.get('airborne_environment',{})
    if air.get('status')=='missing':lines.append('No airborne environmental sensor log linked.')
    elif air:lines.append('Airborne sensor log: %s; %d accepted, %d rejected. Calibrated observations: %s.'%(air['status'],air['accepted'],air['rejected'],json.dumps(air['measurements'],ensure_ascii=False)))
    lines.append('Visual evidence is session-level only unless separately verified. No fire, safety or reliability conclusion from this report.')
    return '\n'.join(lines)
class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):return None
def ai_narrative(report,model):
    """Optional local Ollama. Never sends raw GPS, identifiers, files or credentials."""
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:/-]{0,100}',model):raise ValueError('Invalid local model name')
    facts={k:v for k,v in report['metrics'].items() if k not in ('route','planned_points','start_utc','end_utc')}
    weather=report['context'].get('weather')
    if weather:facts['regional_weather']={k:v for k,v in weather.items() if k not in ('sensor_id','observed_utc','retrieved_utc')}
    air=report['context'].get('airborne_environment',{})
    if air.get('status')=='available':facts['airborne_environment']={'measurements':air['measurements'],'quality_counts':air.get('quality_counts',{})}
    facts['visual_attribution']='not verified per flight'
    prompt='Interpret these verified measurements in a concise engineering report. Do not invent data, recommend flight commands or claim fire detection. Explain uncertainty and missing evidence. Facts: '+json.dumps(facts,allow_nan=False)
    body=json.dumps({'model':model,'prompt':prompt,'stream':False,'options':{'temperature':0}}).encode()
    opener=build_opener(ProxyHandler({}),_NoRedirect())
    with opener.open(Request('http://127.0.0.1:11434/api/generate',data=body,headers={'Content-Type':'application/json'}),timeout=60) as response:
        raw=response.read(500001)
    if len(raw)>500000:raise ValueError('Local AI response too large')
    return str(json.loads(raw)['response'])[:12000]
class FlightArchive:
    def __init__(self,app):
        self.app=app;self.root=app.folder/'flight_archive';self.root.mkdir(exist_ok=True)
        self.status='Idle; awaiting disarmed aircraft or BIN import'
        self.config=self.root/'config.json';self.auto_model=''
        try:
            self.auto_model=str(json.loads(self.config.read_text(encoding='utf-8')).get('model',''))
        except (OSError,ValueError):pass
    def configure(self,d):
        model=str(d.get('model','')).strip()
        if model and not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:/-]{0,100}',model):raise ValueError('Invalid local model name')
        with self.app.lock:
            self.save_json(self.config,{'model':model});self.auto_model=model
        return {'model':model}
    def path(self,ident):
        if not re.fullmatch('[a-f0-9]{64}',ident):raise ValueError('Invalid flight ID')
        return self.root/ident
    def save_json(self,path,obj):
        tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(obj,ensure_ascii=False,allow_nan=False,indent=2),encoding='utf-8');os.replace(tmp,path)
    def import_bytes(self,data,source='manual',remote=None):
        if not 0<len(data)<=MAX_LOG:raise ValueError('Invalid BIN size')
        ident=hashlib.sha256(data).hexdigest();folder=self.path(ident);folder.mkdir(exist_ok=True)
        with self.app.lock:
            raw=folder/'original.bin'
            if not raw.exists():
                tmp=folder/'original.part';tmp.write_bytes(data);os.replace(tmp,raw)
            elif hashlib.sha256(raw.read_bytes()).hexdigest()!=ident:raise ValueError('Existing archive hash mismatch')
            prior=folder/'report.json'
            if prior.exists():
                previous=json.loads(prior.read_text(encoding='utf-8'))
                if remote and previous.get('remote')!=remote:
                    previous['remote']=remote;self.save_json(prior,previous)
                return previous
        try:r=analyse_bin(data)
        except Exception as e:r={'status':'review_required','reason':str(e),'route':[]}
        c=context(self.app,r,ident)
        report={'id':ident,'source':source,'remote':remote,'bytes':len(data),'metrics':r,'context':c,'report_engine':'deterministic','report':narrative(r,c)}
        with self.app.lock:
            self.save_json(folder/'report.json',report)
        model=self.auto_model
        if model and r.get('airborne_s') is not None:
            try:report['ai_report']=ai_narrative(report,model);report['report_engine']='local Ollama: '+model+' (unreviewed interpretation)'
            except Exception as e:report['ai_error']=str(e)
            with self.app.lock:self.save_json(folder/'report.json',report)
        return report
    def accept_recovered(self,data,remote):
        try:
            self.import_bytes(data,'MAVLink',remote)
        except Exception as e:
            self.status='Archive write/analysis error: '+str(e)
            self.app.event('flight_archive_error',detail=str(e))
    def import_manual(self,d):return self.import_bytes(base64.b64decode(d['blob'],validate=True))
    def list(self):
        items=[]
        for p in self.root.glob('*/report.json'):
            try:
                r=json.loads(p.read_text(encoding='utf-8'));m=r['metrics']
                items.append({'id':r['id'],'status':m['status'],'start_utc':m.get('start_utc'),'airborne_s':m.get('airborne_s'),'source':r['source']})
            except (OSError,ValueError,KeyError):continue
        return {'status':self.status,'model':self.auto_model,'items':sorted(items,key=lambda r:r['start_utc'] or '',reverse=True)}
    def get(self,ident):
        p=self.path(ident)/'report.json'
        if not p.is_file():raise ValueError('Flight not found')
        return json.loads(p.read_text(encoding='utf-8'))
    def evidence_bundle(self,ident):
        """Export original bytes and derived evidence together, after checking archive identity."""
        report=self.get(ident)
        raw=(self.path(ident)/'original.bin').read_bytes()
        if hashlib.sha256(raw).hexdigest()!=ident:
            raise ValueError('Original BIN hash mismatch; refusing evidence export')
        route=report['metrics'].get('route',[])
        csv_out=io.StringIO();writer=csv.writer(csv_out)
        writer.writerow(('elapsed_s','latitude','longitude','break_before'))
        for p in route:writer.writerow((p['elapsed_s'],p['lat'],p['lon'],p['break_before']))
        segments=[];current=[]
        for p in route:
            if p.get('break_before') and current:segments.append(current);current=[]
            current.append([p['lon'],p['lat']])
        if current:segments.append(current)
        geo={'type':'FeatureCollection','features':[
            {'type':'Feature','properties':{'source':'onboard GPS','flight_id':ident},
             'geometry':{'type':'MultiLineString','coordinates':segments}},
            {'type':'Feature','properties':{'source':report['metrics'].get('planned_source'),'flight_id':ident},
             'geometry':{'type':'LineString','coordinates':[[p['lon'],p['lat']] for p in report['metrics'].get('planned_points',[]) if p['kind'] not in ('TAKEOFF','HOLD','RTL')]}}
        ]}
        contents={'original.bin':raw,'report.json':json.dumps(report,ensure_ascii=False,allow_nan=False,indent=2).encode(),
                  'route.csv':csv_out.getvalue().encode(),
                  'route.geojson':json.dumps(geo,ensure_ascii=False,allow_nan=False,indent=2).encode(),
                  'README.txt':('Forest Guard post-flight evidence\nSHA-256 original.bin: '+ident+'\n'
                                'Private flight GPS and hardware data: share only deliberately.\n'
                                'The dashed plan omits the unknown RTL trajectory; missing data are not inferred.\n').encode()}
        output=io.BytesIO()
        with zipfile.ZipFile(output,'w',compression=zipfile.ZIP_DEFLATED) as z:
            for name,data in contents.items():z.writestr(name,data)
        return output.getvalue()
    def enrich(self,d):
        with self.app.lock:
            r=self.get(d['id']);r['context']=context(self.app,r['metrics'],r['id']);r['report']=narrative(r['metrics'],r['context']);r['report_engine']='deterministic';r.pop('ai_report',None);r.pop('ai_error',None)
            model=str(d.get('model','')).strip()
            self.save_json(self.path(r['id'])/'report.json',r)
        if model:
            try:r['ai_report']=ai_narrative(r,model);r['report_engine']='local Ollama: '+model+' (unreviewed interpretation)'
            except Exception as e:r['ai_error']=str(e)
            with self.app.lock:self.save_json(self.path(r['id'])/'report.json',r)
        return r
    def known(self,remote):
        # A zero/unknown FC timestamp is not a reliable identity. Hash deduplication still applies on import.
        if not remote.get('time_utc'):return False
        for p in self.root.glob('*/report.json'):
            try:
                if json.loads(p.read_text(encoding='utf-8')).get('remote')==remote and (p.parent/'original.bin').is_file() and (p.parent/'original.bin').stat().st_size==remote['size']:return True
            except (OSError,ValueError):continue
        return False

class LogRecovery:
    """Nonblocking read-only MAVLink client; owned exclusively by existing serial thread."""
    def __init__(self,archive,owner):
        self.archive=archive;self.owner=owner;self.state='idle';self.next=0;self.stable=0;self.entries={};self.todo=[];self.remote=None;self.buf=None;self.offset=0;self.deadline=0;self.retries=0;self.was_safe=False
    def send(self,name,*args):
        getattr(self.owner.c.mav,name)(self.owner.system,self.owner.component,*args)
    def cancel(self,reason='Paused'):
        if self.state!='idle':
            try:self.send('log_request_end_send')
            except Exception:pass
            self.archive.status=reason
        self.state='idle';self.buf=None;self.todo=[];self.remote=None;self.next=time.monotonic()+15
    def request_chunk(self,now):
        self.chunk_end=min(self.offset+90*32,len(self.buf))
        self.send('log_request_data_send',self.remote['id'],self.offset,self.chunk_end-self.offset);self.deadline=now+3
    def begin_next(self,now):
        while self.todo:
            entry=self.todo.pop(0)
            if self.archive.known(entry):continue
            self.remote=entry;self.buf=bytearray(entry['size']);self.offset=0;self.retries=0;self.state='data';self.request_chunk(now);return
        self.cancel('Post-flight log check finished; analysis queued as needed');self.next=float('inf')
    def receive(self,m,now):
        kind=m.get_type()
        if self.state=='list' and kind=='LOG_ENTRY':
            if 0<int(m.size)<=MAX_LOG:
                self.entries[int(m.id)]={'system':self.owner.system,'id':int(m.id),'time_utc':int(m.time_utc),'size':int(m.size)}
            self.last=int(m.last_log_num);self.deadline=now+2
            if int(m.num_logs)==0:self.cancel('No onboard logs reported');self.next=float('inf')
        elif self.state=='data' and kind=='LOG_DATA' and int(m.id)==self.remote['id']:
            # Accept only next contiguous data. Out-of-order packets are re-requested from first gap.
            offset=int(m.ofs);n=int(m.count)
            if offset!=self.offset or not 0<n<=90 or offset+n>len(self.buf):return
            self.buf[offset:offset+n]=bytes(m.data[:n]);self.offset+=n;self.deadline=now+3;self.retries=0
            self.archive.status='Receiving log %s: %s/%s bytes'%(m.id,self.offset,len(self.buf))
            if self.offset==len(self.buf):
                data=bytes(self.buf);remote=self.remote
                self.owner.app.pool.submit(self.archive.accept_recovered,data,remote)
                self.buf=None;self.begin_next(now)
            elif self.offset>=self.chunk_end:self.request_chunk(now)
    def tick(self,now,safe):
        if not safe:
            if self.state!='idle':self.cancel('Paused: aircraft not confirmed idle/disarmed')
            self.stable=0;self.was_safe=False;return
        if not self.was_safe:self.stable=now;self.next=now+5;self.was_safe=True
        if now-self.stable<5:return
        if self.state=='idle' and now>=self.next:
            self.entries={};self.last=0;self.state='list';self.deadline=now+3
            self.send('log_request_list_send',0,65535);self.archive.status='Checking onboard log directory'
        elif self.state=='list' and now>=self.deadline:
            # Latest five entries, wrap-aware. Older logs can be imported manually.
            self.todo=sorted(self.entries.values(),key=lambda x:(self.last-x['id'])%65536)[:5]
            if not self.entries:
                self.cancel('No eligible log entries received; will retry');self.next=now+60
            else:self.begin_next(now)
        elif self.state=='data' and now>=self.deadline:
            self.retries+=1
            if self.retries>4:self.cancel('Log transfer incomplete; automatic retry after idle period')
            else:self.request_chunk(now)
# END INLINE POSTFLIGHT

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
MAX_DISTANCE_M = 100.0  # default; not a flight authorization
MAX_CONFIGURED_DISTANCE_M = 5000.0

def mission_distance_limit(value):
    if isinstance(value,bool):raise ValueError('Maximum mission distance must be 1–5000 m')
    try:limit=float(value)
    except (TypeError,ValueError):raise ValueError('Maximum mission distance must be 1–5000 m') from None
    if not math.isfinite(limit) or not 1<=limit<=MAX_CONFIGURED_DISTANCE_M:
        raise ValueError('Maximum mission distance must be 1–5000 m')
    return limit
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
    if not 0 <= hold_seconds <= 90:
        raise ValueError('Hold must be between 0 and 90 seconds')
    if not math.isfinite(altitude_m) or not 8 <= altitude_m <= 30:
        raise ValueError('Mission altitude must be 8–30 m')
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
        self.camera_plan=None;self.camera_ack=False;self.config_queue=[];self.config_read=False;self.config_name=None

    def transition(self, state, now, timeout=12):
        self.state, self.deadline = state, now+timeout
        self.o.emit('stage', 'REAL '+state)

    def command(self, command, *params):
        self.o.c.mav.command_long_send(self.o.system,self.o.component,command,0,
                                      *(list(params)+[0]*(7-len(params))))

    def fail(self, reason, now):
        failed_state=self.state
        if self.camera_plan and not self.o.armed:
            self.o.c.mav.param_set_send(self.o.system,self.o.component,b'SCR_USER5',0.,self.M.MAV_PARAM_TYPE_REAL32)
        self.o.log('Field mission stopped: '+reason)
        self.o.event('real_mission_end',result='REFUSED/ABORTED',reason=reason)
        if failed_state in ('WAIT_ARM','WAIT_HOME','WAIT_AUTO'):
            self.ground_cancel_until=now+15
        if self.o.armed and self.state not in ('MONITOR', 'IDLE'):
            if (self.o.relative_alt is None or abs(self.o.relative_alt)>1.5 or now-self.o.global_at>=3):
                modes=self.o.c.mode_mapping() or {}
                if 'RTL' in modes:self.o.c.mav.set_mode_send(self.o.system,1,modes['RTL'])
                self.o.log('Aircraft may be airborne: RTL requested; no airborne disarm sent.')
            else:
                self.command(self.M.MAV_CMD_COMPONENT_ARM_DISARM,0)
                self.last_ground_disarm=now
        self.o.active=False
        self.o.emit('busy',False)
        self.transition('IDLE',now)

    def start(self, now, target=None, hold_seconds=0, altitude_m=TAKEOFF_M, camera_plan=None, max_distance_m=MAX_DISTANCE_M):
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
        
        if p.get('FS_GCS_ENABLE',0)==0:reasons.append('GCS failsafe must remain enabled')
        if p.get('FS_THR_ENABLE',0)==0:reasons.append('RC/radio failsafe must be enabled')
        if p.get('RTL_ALT_FINAL',-1)!=0:
            reasons.append('RTL_ALT_FINAL must equal 0 to land at HOME')
        if p.get('RALLY_TOTAL',-1)!=0:
            reasons.append('RALLY_TOTAL must equal 0 for return to launch instead of rally point')
        if p.get('SCR_ENABLE')!=1 or p.get('SERIAL4_PROTOCOL')!=28 or p.get('SERIAL4_BAUD')!=230:
            reasons.append('DYN2 Lua and UART4 230400 scripting configuration required')
        if now-o.camera_ready_at>15 or not o.camera_ready_at:
            reasons.append('wait for FGCAM: ready; arrival DYN2 230400')
        if not camera_plan:reasons.append('fresh verified camera plan required')
        modes=o.c.mode_mapping() or {}
        if 'GUIDED' not in modes or 'AUTO' not in modes or 'RTL' not in modes:
            reasons.append('GUIDED, AUTO and RTL modes must be available')
        if reasons:
            o.log('Field mission refused: '+'; '.join(reasons));return
        self.origin=tuple(o.global_pos)
        self.target=tuple(target) if target is not None else S1
        self.hold_seconds=90
        self.altitude_m=altitude_m
        if (len(self.target)!=2 or not all(math.isfinite(v) for v in self.target)
                or not -90<=self.target[0]<=90 or not -180<=self.target[1]<=180):
            o.log('Field mission refused: invalid registered sensor location.');return
        try:self.items=build_plan(self.origin,self.target,hold_seconds,altitude_m)
        except ValueError as exc:o.log('Field mission refused: '+str(exc));return
        longest=max(distance_m(self.origin,point) for kind,point,_ in self.items if kind!='RTL')
        try:limit=mission_distance_limit(max_distance_m)
        except ValueError as exc:o.log('Field mission refused: '+str(exc));return
        if longest>limit:
            o.log(f'Field mission refused: farthest point {longest:.1f} m from launch (limit {limit:g} m).');return
        self.camera_plan=dict(camera_plan);self.camera_ack=False
        o.run_id=time.strftime('%Y%m%d_%H%M%S')
        o.active=True
        o.emit('busy',True)
        o.emit('home',self.origin)
        o.event('real_mission_start',sensor='S1',origin=self.origin,target=self.target,
                farthest_m=longest,max_distance_m=limit,plan=self.items)
        o.log(f'Launch GPS saved: {self.origin[0]:.7f}, {self.origin[1]:.7f}. Uploading onboard AUTO mission.')
        o.c.mav.mission_count_send(o.system,o.component,len(self.items),0)
        self.upload_last=-1
        self.upload_retry=0
        self.transition('UPLOAD',now,8)

    def hold_for(self,seq):
        return 90 if seq==3 or (self.camera_plan and self.camera_plan['count']<0) else 0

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
              cmd,int(seq==1),1,self.hold_for(seq) if kind=='HOLD' else 0,0,0,0)
        if legacy:
            self.o.c.mav.mission_item_send(*args,lat,lon,alt,0)
        else:
            self.o.c.mav.mission_item_int_send(*args,round(lat*1e7),round(lon*1e7),alt,0)
        self.upload_last=seq
        self.deadline=time.monotonic()+8

    def begin_camera_config(self,now):
        d=self.camera_plan
        self.config_queue=[('SCR_USER2',d['chunk']),('SCR_USER3',d['resolution']),
                           ('SCR_USER4',d['count']),('SCR_USER6',d['base']),('SCR_USER5',d['token'])]
        self.camera_ack=False
        self.send_camera_config(now)

    def send_camera_config(self,now):
        if self.o.armed:
            self.fail('unexpected armed state during camera configuration',now);return
        if not self.config_queue:
            self.transition('WAIT_PLAN',now,8)
            self.accept_camera_plan(now)
            return
        self.config_name,self.config_value=self.config_queue.pop(0)
        self.config_read=False
        self.o.c.mav.param_set_send(self.o.system,self.o.component,self.config_name.encode(),
                                   float(self.config_value),self.M.MAV_PARAM_TYPE_REAL32)
        self.transition('CAM_CONFIG',now,5)

    def accept_camera_plan(self,now):
        if self.state!='WAIT_PLAN' or not self.camera_ack:return
        self.o.c.mav.mission_set_current_send(self.o.system,self.o.component,1)
        self.o.camera_plan_confirmed(self.camera_plan)
        self.o.log('Onboard arrival plan and configuration confirmed; flight remains subject to arming checks.')
        self.transition('WAIT_CURRENT',now,8)

    def handle(self, m, now):
        kind=m.get_type()
        if kind=='PARAM_VALUE' and self.state=='CAM_CONFIG':
            name=m.param_id.decode() if isinstance(m.param_id,bytes) else m.param_id
            if name.rstrip('\x00')!=self.config_name:return
            if m.param_value!=self.config_value:
                self.fail('camera parameter mismatch '+self.config_name,now);return
            if not self.config_read:
                self.config_read=True
                self.o.c.mav.param_request_read_send(self.o.system,self.o.component,self.config_name.encode(),-1)
                self.deadline=now+5
            else:self.send_camera_config(now)
        elif kind=='STATUSTEXT' and self.camera_plan:
            d=self.camera_plan
            value=str(m.text)
            expected=f"FGCAM: PLAN {d['token']} {d['count']} {d['resolution']} {d['chunk']} {d['base']}"
            if value==expected and self.state in ('CAM_CONFIG','WAIT_PLAN'):
                self.camera_ack=True;self.accept_camera_plan(now)
            elif value.startswith('FGCAM: PLAN REFUSED') and self.state in ('CAM_CONFIG','WAIT_PLAN'):
                self.fail('onboard camera rejected plan',now)
            elif self.state=='MONITOR':
                match=re.fullmatch(r'FGCAM: ARRIVED (\d+) (\d+)',value)
                if match and int(match[1])==d['token']:
                    self.o.emit('sensor_arrival',{'sensor':'S1','hold':int(match[2]),'target':self.target})
                match=re.fullmatch(r'FGCAM: BATCH (\d+) (\d+) (\d+)',value)
                if match and int(match[1])==d['token']:
                    self.o.emit('camera_batch',{'hold':int(match[2]),'count':int(match[3]),'mission_id':d['token']})
        elif kind in ('MISSION_REQUEST_INT','MISSION_REQUEST') and self.state=='UPLOAD':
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
                valid=valid and abs(m.param1-self.hold_for(m.seq))<0.2
            if not valid:
                self.fail(f'readback item {m.seq} differs from planned {expected_kind}',now);return
            self.verify_seq+=1
            if self.verify_seq<len(self.items):
                self.o.c.mav.mission_request_int_send(self.o.system,self.o.component,self.verify_seq,0)
                self.deadline=now+8
            else:
                self.o.log('Onboard mission readback verified, including return command.')
                self.begin_camera_config(now)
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
            # Waypoint-reached is not sufficient evidence for camera arrival; Lua emits ARRIVED.
        elif kind=='COMMAND_ACK' and self.state in ('WAIT_ARM','WAIT_HOME'):
            if m.command==self.M.MAV_CMD_COMPONENT_ARM_DISARM and m.result not in (0,5):
                self.fail(f'arming command rejected ({m.result})',now)

    def tick(self, now):
        o=self.o
        if self.state=='IDLE':
            if (now<self.ground_cancel_until and o.armed
                    and o.relative_alt is not None and abs(o.relative_alt)<1.5
                    and now-self.o.global_at<3 and now-self.last_ground_disarm>1):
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
                             not self.app.aircraft_stop.is_set() and not self.app.stop.is_set() and
                             self.app.flight_owner is self and time.monotonic()-self.hb_at < 3,
                             directory='scripts' if getattr(app,'sitl',False) else DIRECTORY,
                             on_recovery=lambda message:self.app.event('micoair_ftp_recovery','',message))
        self.ftp_out = queue.Queue(maxsize=8)
        self.photo_commands = queue.Queue(maxsize=2)
        self.photo_replies = queue.Queue(maxsize=64)

    def bench_live(self):
        return (self.app.flight_owner is self
                and self.app.flight_field is not None and self.app.flight_field.state == 'IDLE'
                and not self.app.flight_enabled and not getattr(self.app,'flight_dispatch_pending',False) and not self.armed and time.monotonic()-self.hb_at < 3
                and not self.app.aircraft_stop.is_set() and not self.app.stop.is_set())

    def service_photo_command(self):
        """Serial owner only. Expired and unsafe commands are discarded."""
        try:
            expires, name, value, previous = self.photo_commands.get_nowait()
        except queue.Empty:
            return
        if not self.bench_live() or time.monotonic() >= expires:
            return
        if name not in ('SCR_USER1','SCR_USER2','SCR_USER3'):
            return
        if value is None:
            self.c.mav.param_request_read_send(self.system, self.component, name.encode(), -1)
        elif name != 'SCR_USER1' or (1 <= value <= 999999 and value > previous and
                  self.parameters.get(name) == previous):
            self.c.mav.param_set_send(self.system, self.component, name.encode(), float(value),
                                      self.util.mavlink.MAV_PARAM_TYPE_REAL32)

    def photo_reply(self, kind, value):
        try:
            self.photo_replies.put_nowait((kind, value))
        except queue.Full:
            pass

    def camera_param(self, name, value=None, previous=None):
        """Wait for a new matching PARAM_VALUE, not a stale cached value."""
        while not self.photo_replies.empty():
            self.photo_replies.get_nowait()
        deadline = time.monotonic()+5
        self.photo_commands.put_nowait((deadline,name,value,previous))
        while self.bench_live() and time.monotonic()<deadline:
            try: kind, reply = self.photo_replies.get(timeout=.25)
            except queue.Empty: continue
            if kind==name and (value is None or reply==value):
                return reply
        raise ValueError(f'{name} readback unconfirmed. Stop and inspect the camera.')

    def wait_camera_ready(self, after=None, timeout=16):
        """Fresh readiness from the verified arrival bridge; no parameter writes."""
        deadline = time.monotonic()+timeout
        while self.bench_live() and time.monotonic()<deadline:
            ready = self.camera_ready_at
            if ready and time.monotonic()-ready<=7 and (after is None or ready>after):
                return ready
            self.app.stop.wait(.1)
        raise ValueError('Camera not ready; check ESP32 power and DYN2 UART. No new capture requested.')

    def recover_camera(self, folder, status, on_saved, on_issue):
        """Resolve the previous request only after two new idle/ready reports."""
        marker = self.app.camera_uncertain
        prior_text = marker.read_text(encoding='ascii').strip()
        if not re.fullmatch(r'[1-9][0-9]{0,5}', prior_text) or int(prior_text)>999999:
            raise ValueError('Invalid previous camera request record; inspect recovery record')
        prior = int(prior_text)
        before = self.camera_param('SCR_USER1')
        if not math.isfinite(before) or before!=int(before) or not 0<=before<=999999:
            raise ValueError('Invalid SCR_USER1 readback; previous request retained')
        status(f'Recovering photo {prior}: waiting for two fresh camera-ready reports')
        ready = self.wait_camera_ready(after=time.monotonic())
        self.wait_camera_ready(after=ready)
        if self.camera_param('SCR_USER1')!=before:
            raise ValueError('Camera request changed during recovery; no new capture requested')
        status(f'Recovering photo {prior}: checking SD archive')
        issues=[]
        def record_issue(message):
            issues.append(message)
            if on_issue: on_issue(message)
        # Read-only: preserve all original/partial files and import valid pairs.
        sync_pairs(self.ftp, folder, on_saved=on_saved, on_status=status,
                   on_issue=record_issue, only=prior)
        # A long archive read must not leave us relying on a stale ready report.
        self.wait_camera_ready(after=time.monotonic())
        if self.camera_param('SCR_USER1')!=before or not self.bench_live():
            raise ValueError('Camera state changed during recovery; no new capture requested')
        outcome='; '.join(issues) if issues else 'verified JPG+JSON (saved or already archived)'
        self.app.retire_camera_request(prior,outcome)
        status(f'Photo {prior}: recovered; old ID retired, preparing a fresh request')

    def capture_once(self, folder, status, resolution=3, chunk=512, on_saved=None, on_issue=None):
        if not self.bench_live():
            raise ValueError('Ground test needs live disarmed telemetry')
        status('Checking DYN2 camera script and free photo ID')
        entries=self.ftp.listing()
        bridge=check_camera_script(self.ftp,entries)
        if self.app.camera_uncertain.exists():
            if bridge!='flight':
                raise ValueError('Recovery requires the verified DYN2 arrival Lua bridge; no new capture requested')
            self.recover_camera(folder,status,on_saved,on_issue)
            entries=self.ftp.listing()
        if bridge=='flight':
            status('Waiting for DYN2 camera readiness')
            self.wait_camera_ready()
        for name,value in (('SCR_USER2',chunk),('SCR_USER3',resolution)):
            self.camera_param(name,value)
            self.camera_param(name) == value or self._config_mismatch(name)
        with self.app.lock:
            self.app.camera_applied={'resolution':resolution,'chunk':chunk,'verified':False}
        previous=self.camera_param('SCR_USER1')
        if bridge=='flight': self.wait_camera_ready()
        sequence=self.app.reserve_camera_ids(entries,folder,previous,1)
        # Persist before trigger so a disconnect or laptop restart cannot queue
        # another capture before the operator reconciles the previous request.
        self.app.camera_uncertain.write_text(str(sequence),encoding='ascii')
        status(f'Photo {sequence}: configuration read back; waiting for camera')
        deadline=time.monotonic()+180
        self.photo_commands.put_nowait((time.monotonic()+3,'SCR_USER1',sequence,previous))
        while self.bench_live() and time.monotonic()<deadline:
            try:kind,value=self.photo_replies.get(timeout=.25)
            except queue.Empty:continue
            if kind=='text':
                if re.match(rf'FGCAM: SAVED {sequence}(?: |$)',value):
                    status(f'Photo {sequence}: release confirmed; verifying JPG and JSON')
                    return sequence
                if re.match(rf'FGCAM: (?:SD SAVED|FAILED|ID) {sequence}(?: |;|$)',value):
                    raise ValueError(value)
                if re.match(rf'FGCAM: (?:ESP READY|request) {sequence}(?: |$)',value):
                    status(value+' · waiting for verified save and release')
        raise ValueError(f'Photo {sequence}: completion unconfirmed. No retry; inspect archive.')

    @staticmethod
    def _config_mismatch(name):
        raise ValueError(f'{name} readback differs; no capture requested')

    def camera_plan_confirmed(self,plan):
        with self.app.lock:
            self.app.camera_applied={'resolution':plan['resolution'],'chunk':plan['chunk'],
                                     'verified':False,'mission_id':plan['token']}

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
            if name.rstrip('\x00') in ('SCR_USER1','SCR_USER2','SCR_USER3'):
                self.photo_reply(name.rstrip('\x00'), message.param_value)
        elif kind == 'STATUSTEXT':
            self.log(str(message.text))
            if str(message.text).startswith('FGCAM:'):
                self.photo_reply('text', str(message.text))
            if str(message.text)=='FGCAM: ready; arrival DYN2 230400':
                self.camera_ready_at = stamp
            elif str(message.text).startswith('FGCAM:'):
                # Any intervening camera status invalidates the previous idle report.
                self.camera_ready_at = 0.0
        elif kind == 'FILE_TRANSFER_PROTOCOL':
            self.ftp.receive(message)

class State:
    def __init__(self, folder=DATA, fetch=refresh_for_event):
        self.folder=Path(folder); self.folder.mkdir(parents=True,exist_ok=True); self.db=self.folder/'environment.sqlite3'; self.registry=SensorRegistry(self.folder/'sensors.json'); self.fetch=fetch
        self.lock=threading.RLock(); self.pool=ThreadPoolExecutor(max_workers=2); self.model_lock=threading.Lock(); self.stop=threading.Event(); self.services=[]; self.wireless=None; self.phone=None; self.serial_worker=None; self.serial_stop=threading.Event(); self.phone_url=''; self.monitor=False; self.last_sensor={}; self.weather_status={}; self.pending=set(); self.model_status='Not loaded'; self.camera_status='Not tested'; self.camera_last_at=0; self.jobs={}
        self.sensor_peer=None; self.aircraft_worker=None; self.aircraft_stop=threading.Event(); self.aircraft_data={}; self.aircraft_error=''; self.telemetry_install='idle'
        self.flight_requests=queue.Queue(); self.flight_dispatch_pending=False; self.flight_enable_generation=0; self.flight_enabled=False; self.flight_options={}; self.flight_status='Flight dispatch disabled'; self.flight_owner=None; self.flight_field=None; self.flight_syncing=False; self.micoair_sync_status='idle';self.micoair_issues=[];self.micoair_revision=0;self.next_photo_sync=0;self.next_micoair_sync=0
        self.photo_sync_file=self.folder/'pending_photo_sync.json';self.photo_sync_pending=None
        self.camera_uncertain=self.folder/'camera_request_unresolved.txt';self.camera_applied=None
        self.camera_id_file=self.folder/'camera_reserved_id.txt'
        try:
            if self.photo_sync_file.is_file():
                pending=json.loads(self.photo_sync_file.read_text(encoding='utf-8'))
                if isinstance(pending,dict) and pending.get('camera'):self.photo_sync_pending=pending
        except (OSError,ValueError):pass
        self.camera_sync_lock=threading.Lock()
        self.settings={'diameter':500,'interval':900,'camera':'','mission_defaults':{'resolution':3,'chunk':512,'count':1,'scope':'sensor','max_distance_m':100,'altitude_m':15,'hold_seconds':25,'duration':120,'interval':10,'analyse':True},'auto_analyse':True,'source_modes':{'manual':'visual','camera':'integrated','sensor':'integrated'},'source_auto':{'manual':True,'camera':True,'sensor':True},'weather_enabled':True,'periodic_enabled':True,'fire_history_enabled':False,'notifications_enabled':True,'simulation_enabled':False,'sensor_ip':'','aircraft_port':'COM11','aircraft_baud':115200,'visual_policy':'consensus'}
        self.environmental_status={'status':'WAITING','detail':'Awaiting environmental analysis','at':now()};self.environmental_thread=None
        self.flight_archive=FlightArchive(self)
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
        # Prefer an explicit resource root, then the installed application layout.
        configured=self.settings.get('environmental_root') or os.environ.get('FORESTGUARD_ENVIRONMENTAL_ROOT')
        if configured:
            root=Path(configured).expanduser().resolve()
            if not (root/'02_Environmental_AI').is_dir():
                raise FileNotFoundError('Configured environmental resources not found: '+str(root/'02_Environmental_AI'))
            return root
        desktop=Path.home()/'Desktop'
        candidates=(ROOT,ROOT/'FOREST_GUARD',ROOT.parent,ROOT.parent/'FOREST_GUARD',
                    desktop/'ForestGuard_Desktop_V1'/'FOREST_GUARD',desktop/'FOREST_GUARD')
        for root in candidates:
            if (root/'02_Environmental_AI'/'environmental_live.py').is_file():
                return root
        raise FileNotFoundError('Environmental resources not found. Configure environmental_root or place FOREST_GUARD beside the application.')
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
                if not script.is_file():raise FileNotFoundError('Environmental script not found: '+str(script))
                if not python.is_file():raise FileNotFoundError('Environmental Python environment not found: '+str(root/'.venv_environmental'))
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
                    self.flight_dispatch_pending=True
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
        items=[]
        for path in sorted(folder.glob('FG_*.jpg'),key=lambda p:p.stat().st_mtime,reverse=True):
            if not re.fullmatch(r'FG_[0-9]{6}(?:_[0-9a-f]{16})?\.jpg',path.name):
                continue
            try:
                meta=path.with_suffix('.json')
                if meta.stat().st_size>16384 or path.stat().st_size>1500000:
                    continue
                info=verified_pair(path.read_bytes(),meta.read_bytes(),int(path.name[3:9]))
            except Exception:
                continue
            items.append({'name':path.name,'metadata':info})
            if len(items)>=100:break
        return items
    def micoair_photo(self,name):
        if not re.fullmatch(r'FG_[0-9]{6}(?:_[0-9a-f]{16})?\.jpg',name):raise ValueError('Invalid photo name')
        path=self.folder/'captures'/'micoair'/name
        if not path.is_file() or not path.with_suffix('.json').is_file():raise ValueError('Photo unavailable')
        data=path.read_bytes()
        if len(data)>1_500_000:raise ValueError('Photo too large')
        try:verified_pair(data,path.with_suffix('.json').read_bytes(),int(name[3:9]))
        except Exception as exc:raise ValueError('Photo verification failed') from exc
        return {'name':name,'blob':base64.b64encode(data).decode('ascii')}
    def sync_micoair_photos(self,retries=1,*,capture=False,options=None):
        resolution,chunk,count=camera_request_options(options or {})
        with self.lock:
            if self.flight_syncing:
                if capture:
                    raise ValueError('Camera busy. No new capture requested.')
                return {'status':'running','detail':self.micoair_sync_status}
            owner=self.flight_owner
            if (not owner or owner.armed or self.flight_enabled or self.flight_dispatch_pending or
                    (self.flight_field and self.flight_field.state!='IDLE') or not self.aircraft_worker.is_alive()):
                raise ValueError('Connect disarmed MicoAir telemetry before downloading photos')
            if time.monotonic()-owner.hb_at>3:
                raise ValueError('Aircraft heartbeat is stale')
            self.flight_syncing=True;self.micoair_sync_status='Checking MicoAir SD';self.micoair_issues=[]
        def progress(message):
            with self.lock:
                self.micoair_sync_status=message
        def issue(message):
            with self.lock:
                if message not in self.micoair_issues:
                    self.micoair_issues.append(message)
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
                with self.lock:
                    self.micoair_sync_status='Downloaded '+path.name;self.micoair_revision+=1
                    plan=self.flight_options.get('camera_plan',{})
                    if info and plan and info.get('mission_id')==plan.get('token'):
                        res,chunk=info.get('resolution_id'),info.get('uart_chunk_bytes')
                        if (res==plan['resolution'] and chunk==plan['chunk'] and
                                (info.get('width_px'),info.get('height_px'))==CAMERA_RESOLUTIONS[res]):
                            self.camera_applied={'resolution':res,'chunk':chunk,'verified':True,
                                'image':info['capture_sequence'],'mission_id':plan['token']}
                        else:issue('Downloaded flight image settings differ from requested plan')
                self.event('micoair_photo_imported','',path.name)
            try:
                for attempt in range(retries):
                    try:
                        files=[]
                        for i in range(count if capture else 1):
                            if capture:progress(f'Capture {i+1}/{count}')
                            only=owner.capture_once(folder,progress,resolution,chunk,on_saved=register,on_issue=issue) if capture else None
                            batch=sync_pairs(owner.ftp,folder,on_saved=register,on_status=progress,on_issue=issue,only=only)
                            if capture:
                                if not batch:raise ValueError(f'Photo {only}: no new verified pair. Check archive.')
                                info=batch[0]['metadata']
                                if (info.get('resolution_id')!=resolution or info.get('uart_chunk_bytes')!=chunk or
                                    (info.get('width_px'),info.get('height_px'))!=CAMERA_RESOLUTIONS[resolution]):
                                    raise ValueError('Camera metadata does not match selected configuration')
                                with self.lock:
                                    self.camera_applied={'resolution':resolution,'chunk':chunk,'verified':True,'image':only}
                                self.camera_uncertain.unlink()
                            files.extend(batch)
                        for path in (() if capture else folder.glob('FG_*.jpg')):
                            if re.fullmatch(r'FG_[0-9]{6}(?:_[0-9a-f]{16})?\.jpg',path.name) and path.with_suffix('.json').is_file():
                                try:
                                    verified_pair(path.read_bytes(),path.with_suffix('.json').read_bytes(),int(path.name[3:9]))
                                except Exception:
                                    issue(f'{path.name}: invalid local pair')
                                    continue
                                register(path,None)
                        progress((f'Complete: {len(files)} capture(s), last {files[-1]["name"]} verified' if capture else
                                  f'Complete: {len(files)} new photos') +
                                 (f' · {len(self.micoair_issues)} notices' if self.micoair_issues else ''))
                        self.event('micoair_photo_sync','',f'{len(files)} new photos archived')
                        return
                    except Exception as exc:
                        last = capture or attempt+1==retries
                        progress(('Stopped: ' if last else f'Retrying {attempt+1}/{retries}: ') + str(exc))
                        if last or self.stop.wait(5):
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
        return {'environmental':self.environmental_snapshot(),'connections':self.connections(),'sensors':sensors,'zones':self.rows('SELECT * FROM zones'),'weather':latest,'weather_status':self.weather_status.copy(),'events':self.rows('SELECT * FROM app_events ORDER BY stamp DESC LIMIT 100'),'visuals':results,'energy':self.rows('SELECT * FROM energy_readings ORDER BY stamp DESC LIMIT 100'),'operations':operations,'lan_addresses':self.lan_addresses(),'observations':self.rows('SELECT * FROM observation_context ORDER BY rowid DESC LIMIT 100'),'settings':self.settings.copy(),'monitor':self.monitor,'wireless':self.wireless is not None,'wifi_token_saved':self.wifi_token_saved(),'serial':bool(self.serial_worker and self.serial_worker.is_alive()),'phone_url':self.phone_url,'model':self.model_status,'camera':('Last frame stale' if self.camera_status=='Live frame received' and time.monotonic()-self.camera_last_at>10 else self.camera_status),'average_seconds':sum(r['seconds'] for r in recent_seconds)/len(recent_seconds) if recent_seconds else None}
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
            connected=bool(self.flight_owner);install=self.telemetry_install; error=self.aircraft_error
        heartbeat=data.get('heartbeat_utc'); age=None
        if heartbeat:age=(datetime.now(timezone.utc)-datetime.fromisoformat(heartbeat)).total_seconds()
        status=('Live telemetry' if running and connected and age is not None and age<5
                else 'Stale / last-known telemetry' if running and connected
                else 'Connecting / last-known telemetry' if running else 'Disconnected / last-known telemetry')
        return {'sensor_expected_ip':self.settings['sensor_ip'],'sensor_peer':peer,'aircraft':{'status':status,'running':running,'last':data,'error':error,'install':install,
                'dispatch_enabled':self.flight_enabled,'mission_stage':self.flight_field.state if self.flight_field else 'IDLE',
                'flight_status':self.flight_status,'target':self.flight_options.get('target'),'photo_syncing':self.flight_syncing,
                'photo_sync_pending':bool(self.photo_sync_pending),'micoair_sync_status':self.micoair_sync_status,
                'camera_applied':self.camera_applied,'camera_recovery_required':self.camera_uncertain.exists(),'micoair_revision':self.micoair_revision,'micoair_issues':self.micoair_issues[:100],'ground_only':getattr(self,'ground_only',False),'sitl':getattr(self,'sitl',False)}}
    def device_settings(self,d):
        ip=str(d.get('sensor_ip',self.settings['sensor_ip'])).strip()
        if ip:
            a=ipaddress.ip_address(ip)
            if a.version!=4 or not any(a in ipaddress.ip_network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):raise ValueError('Enter a private LAN IPv4 address for the sensor')
        port=str(d.get('aircraft_port',self.settings['aircraft_port'])).strip()
        baud=int(d.get('aircraft_baud',self.settings['aircraft_baud']))
        if getattr(self,'sitl',False):
            match=re.fullmatch(r'tcp:127\.0\.0\.1:(\d{1,5})',port)
            if not match or not 1<=int(match[1])<=65535:raise ValueError('SITL requires a local simulator TCP endpoint, never a COM port')
        else:
            port=port.upper()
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
    def retire_camera_request(self,sequence,outcome):
        """Preserve the retired ID before releasing its recovery marker."""
        with self.lock:
            if self.camera_uncertain.read_text(encoding='ascii').strip()!=str(sequence):
                raise ValueError('Previous camera request record changed')
            high=int(self.camera_id_file.read_text()) if self.camera_id_file.exists() else 0
            if not 0<=high<=999999:
                raise ValueError('Invalid camera ID high-water mark')
            temp=self.camera_id_file.with_suffix('.tmp')
            temp.write_text(str(max(sequence,high)),encoding='ascii')
            os.replace(temp,self.camera_id_file)
            self.event('camera_request_recovered','',f'ID {sequence} retired; {outcome}')
            self.camera_uncertain.unlink()

    def reserve_camera_ids(self,entries,folder,current,count):
        with self.lock:
            high=int(self.camera_id_file.read_text()) if self.camera_id_file.exists() else 0
            base=next_sequence(entries,folder,max(current,high))
            if base+count-1>999999:raise ValueError('Camera ID space exhausted')
            temp=self.camera_id_file.with_suffix('.tmp')
            temp.write_text(str(base+count-1),encoding='ascii');os.replace(temp,self.camera_id_file)
            return base

    def save_mission_defaults(self,d):
        with self.lock:
            data={**self.settings.get('mission_defaults',{}),**d}
            altitude=float(data.get('altitude_m',15))
            if not math.isfinite(altitude) or not 8<=altitude<=30:
                raise ValueError('Altitude 8–30 m required')
            resolution,chunk,count=camera_request_options(data)
            scope=data.get('scope','sensor')
            if scope not in ('sensor','all'):raise ValueError('Invalid capture scope')
            limit=mission_distance_limit(data.get('max_distance_m',MAX_DISTANCE_M))
            updated={**self.settings.get('mission_defaults',{}),'altitude_m':altitude,
                'resolution':resolution,'chunk':chunk,'count':count,'scope':scope,'max_distance_m':limit}
            if 'analyse' in d:updated['analyse']=bool(d['analyse'])
            self.settings['mission_defaults']=updated
            self.save_settings({})
            return updated

    def enable_flight(self,d):
        if getattr(self,'ground_only',False):raise ValueError('Ground-test mode: flight dispatch disabled')
        if d.get('validated') is not True:
            raise ValueError('Confirm SITL, ground validation and physical preflight first')
        altitude=float(d['altitude_m']);hold=90
        limit=mission_distance_limit(d.get('max_distance_m', self.settings.get('mission_defaults',{}).get('max_distance_m',MAX_DISTANCE_M)))
        resolution,chunk,count=camera_request_options(d)
        scope=d.get('scope','sensor')
        if scope not in ('sensor','all'):raise ValueError('Invalid capture scope')
        if not math.isfinite(altitude) or not 8<=altitude<=30:
            raise ValueError('Altitude 8–30 m required')
        loc=self.registry.get('S1')
        if not loc:raise ValueError('Register S1 location before enabling dispatch')
        with self.lock:
            if not self.wireless and not getattr(self,'sitl',False):raise ValueError('Start the authenticated Wi-Fi sensor listener')
            if not self.aircraft_worker or not self.aircraft_worker.is_alive() or not self.flight_owner:
                raise ValueError('Connect aircraft telemetry and wait for heartbeat')
            owner=self.flight_owner
            if time.monotonic()-owner.hb_at>=3 or owner.armed or self.flight_field.state!='IDLE':
                raise ValueError('Require fresh heartbeat, disarmed aircraft and idle mission')
            if self.flight_enabled or self.flight_dispatch_pending:raise ValueError('A dispatch is already enabled')
            if self.flight_syncing or self.camera_uncertain.exists():raise ValueError('Resolve camera transfer before enabling flight')
            self.flight_syncing=True;self.flight_enable_generation+=1;generation=self.flight_enable_generation
        try:
            # This HTTP worker may wait for MAVFTP. The serial owner stays responsive.
            entries=owner.ftp.listing()
            if check_camera_script(owner.ftp,entries)!='flight':
                raise ValueError('Install the arrival-enabled Lua; bench Lua cannot dispatch a mission')
            base=self.reserve_camera_ids(entries,self.folder/'captures'/'micoair',
                                        owner.parameters.get('SCR_USER1',0),count*(7 if scope=='all' else 1))
            token=secrets.randbelow(15999999)+1
            if token==owner.parameters.get('SCR_USER5'):token=token%15999999+1
            plan={'resolution':resolution,'chunk':chunk,'count':-count if scope=='all' else count,
                  'base':base,'token':token}
            with self.lock:
                if self.flight_enable_generation!=generation or self.flight_owner is not owner or owner.armed or time.monotonic()-owner.hb_at>=3 or self.flight_field.state!='IDLE':
                    raise ValueError('Aircraft changed during camera check')
                self.settings['mission_defaults']={**self.settings.get('mission_defaults',{}),
                    'altitude_m':altitude,'hold_seconds':hold,'analyse':bool(d.get('analyse',True)),
                    'resolution':resolution,'chunk':chunk,'count':count,'scope':scope,'max_distance_m':limit}
                self.save_settings({})
                self.flight_options={'target':(loc['latitude'],loc['longitude']),
                    'altitude_m':altitude,'hold_seconds':hold,'analyse':bool(d.get('analyse',True)),
                    'camera_plan':plan,'max_distance_m':limit}
                self.flight_enabled=True
                self.flight_status='Waiting for one authenticated S1 MOTION event'
        finally:
            with self.lock:self.flight_syncing=False
        self.event('flight_enabled','S1',f'Arrival plan {token}; scope {scope}; count {count}; res {resolution}; chunk {chunk}')
        return {'enabled':True,'target':self.flight_options['target'],'mission_id':token}

    def sitl_trigger(self):
        if not getattr(self,'sitl',False) or not self.settings['aircraft_port'].startswith('tcp:127.0.0.1:'):
            raise ValueError('Simulator-only action')
        with self.lock:
            if not self.flight_enabled:raise ValueError('Enable one SITL mission first')
            self.flight_enabled=False;self.flight_dispatch_pending=True
            self.flight_requests.put(('START',dict(self.flight_options)))
        self.event('sitl_sensor_trigger','S1','Simulator-only explicit S1 event')
        return {'queued':True}

    def disable_flight(self):
        with self.lock:
            self.flight_enabled=False;self.flight_dispatch_pending=False;self.flight_enable_generation+=1
            if not self.flight_field or self.flight_field.state=='IDLE':
                self.flight_status='Flight dispatch disabled'
        self.event('flight_disabled','S1')
        return {'enabled':False}
    def flight_rtl(self):
        if getattr(self,'ground_only',False):raise ValueError('Ground test: RTL command disabled')
        with self.lock:
            if not self.flight_owner or not self.flight_owner.armed or time.monotonic()-self.flight_owner.hb_at>=3:
                raise ValueError('Live armed aircraft heartbeat required for RTL request')
            self.flight_enabled=False
        self.flight_requests.put(('RTL',None))
        self.event('flight_rtl_requested','S1')
        return {'queued':True}
    def mark_photo_sync_pending(self):
        with self.lock:
            options=dict(self.flight_options)
            if not options.get('camera'):return
            pending={'camera':options['camera'],'analyse':options.get('analyse',True),
                     'armed_utc':now()}
            temporary=self.photo_sync_file.with_suffix('.tmp')
            temporary.write_text(json.dumps(pending),encoding='utf-8')
            os.replace(temporary,self.photo_sync_file)
            self.photo_sync_pending=pending
        self.event('flight_photo_sync_pending','S1','Camera photos will transfer after confirmed landing and restored Wi-Fi')
    def schedule_psram_photo_sync(self):
        with self.lock:
            if self.flight_syncing or not self.photo_sync_pending or time.monotonic()<self.next_photo_sync:return
            self.flight_syncing=True;options=dict(self.photo_sync_pending);self.next_photo_sync=time.monotonic()+180
        def worker():
            try:
                for attempt in range(12):
                    if self.stop.is_set():break
                    try:
                        result=self.camera_psram_sync({'url':options['camera'],'analyse':options['analyse']})
                        if not result['transferred']:
                            raise ValueError('Camera archive contains no photos yet')
                        with self.lock:self.flight_status=f'Returned; {result["transferred"]} camera photos archived'
                        with self.lock:
                            if self.photo_sync_pending==options:
                                self.photo_sync_file.unlink(missing_ok=True);self.photo_sync_pending=None
                        return
                    except Exception as exc:
                        with self.lock:self.flight_status=f'Waiting for camera Wi-Fi to return ({attempt+1}/12): {exc}'
                        self.event('flight_photo_sync_retry','S1',str(exc))
                        if self.stop.wait(10):break
                with self.lock:self.flight_status='Photo sync unconfirmed; keep camera powered and use Camera > Sync stored photos'
            finally:
                with self.lock:self.flight_syncing=False
        threading.Thread(target=worker,daemon=True).start()

    def schedule_photo_sync(self):
        try:
            self.sync_micoair_photos(retries=3)
        except ValueError as exc:
            self.event('micoair_photo_sync_wait','',str(exc))
    def schedule_aircraft_reconnect(self):
        if self.stop.is_set() or self.aircraft_stop.is_set():return
        with self.lock:
            self.flight_status='Aircraft telemetry lost; retrying connection. Flight outcome unknown.'
        def retry():
            if self.stop.wait(5):return
            with self.lock:
                if self.aircraft_stop.is_set() or self.stop.is_set():return
                try:self.start_aircraft({})
                except Exception as exc:
                    self.aircraft_error='Automatic telemetry reconnect failed: '+str(exc)
                    self.event('aircraft_reconnect_error','S1',str(exc))
        threading.Thread(target=retry,daemon=True).start()
    def start_aircraft(self,d):
        if self.aircraft_worker and self.aircraft_worker.is_alive():raise ValueError('Disconnect aircraft before changing the port')
        self.device_settings(d)
        try:from pymavlink import mavutil
        except ImportError as exc:raise ValueError('Telemetry library missing; use Install telemetry library') from exc
        self.aircraft_stop.clear()
        with self.lock:
            self.aircraft_error='';self.flight_enabled=False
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
                recovery=LogRecovery(self.flight_archive,owner)
                with self.lock:
                    self.flight_owner=owner;self.flight_field=field
                    self.flight_status='Connected; dispatch disabled'
                    self.aircraft_data['system_id']=owner.system
                c.mav.request_data_stream_send(owner.system,owner.component,mavutil.mavlink.MAV_DATA_STREAM_ALL,5,1)
                for name in ('ARMING_CHECK','AUTO_OPTIONS','FS_GCS_ENABLE','FS_OPTIONS',
                             'FS_THR_ENABLE','RTL_ALT_FINAL','RALLY_TOTAL',
                             'SCR_ENABLE','SERIAL4_PROTOCOL','SERIAL4_BAUD','SCR_USER1','SCR_USER5'):
                    c.mav.param_request_read_send(owner.system,owner.component,name.encode(),-1)
                for msg_id,interval in ((24,1000000),(33,200000)):
                    c.mav.command_long_send(owner.system,owner.component,511,0,msg_id,interval,0,0,0,0,0)
                next_hb=0
                while not self.stop.is_set() and not self.aircraft_stop.is_set():
                    stamp=time.monotonic()
                    if stamp>=next_hb:
                        c.mav.heartbeat_send(6,8,0,0,4);next_hb=stamp+1
                    msg=c.recv_match(blocking=True,timeout=.1)
                    if msg and msg.get_type()=='FILE_TRANSFER_PROTOCOL' and (msg.get_srcSystem()!=owner.system or msg.get_srcComponent()!=owner.component):
                        owner.ftp.note_foreign_reply(msg)
                    if msg and msg.get_srcSystem()==owner.system and msg.get_srcComponent()==owner.component:
                        owner.receive(msg,stamp)
                        field.handle(msg,stamp)
                        recovery.receive(msg,stamp)
                    owner.service_photo_command()
                    try:ftp_payload=owner.ftp_out.get_nowait()
                    except queue.Empty:pass
                    else:
                        if owner.ftp.permitted():
                            c.mav.file_transfer_protocol_send(0,owner.system,owner.component,ftp_payload)
                            owner.ftp.note_wire_send()
                    while True:
                        try:action,payload=self.flight_requests.get_nowait()
                        except queue.Empty:break
                        if action=='START' and not getattr(self,'ground_only',False):
                            with self.lock:
                                pending=self.flight_dispatch_pending
                            if not pending:continue
                            recovery.cancel('Paused for mission dispatch')
                            with self.lock:self.flight_options=dict(payload)
                            field.start(time.monotonic(),target=payload['target'],hold_seconds=payload['hold_seconds'],
                                        altitude_m=payload['altitude_m'],camera_plan=payload['camera_plan'],max_distance_m=payload.get('max_distance_m',MAX_DISTANCE_M))
                            with self.lock:self.flight_dispatch_pending=False
                        elif action=='RTL' and not getattr(self,'ground_only',False) and owner.armed and time.monotonic()-owner.hb_at<3:
                            mapping=c.mode_mapping() or {}
                            if 'RTL' in mapping:
                                c.mav.set_mode_send(owner.system,1,mapping['RTL'])
                                owner.log('Operator RTL requested; verify return and landing with RC.')
                        elif action=='SYNC_PHOTOS':
                            recovery.cancel('Photo transfer after landing')
                            self.schedule_photo_sync()
                        elif action=='STOP':
                            if field.state=='IDLE' and not owner.armed:return
                    if stamp-owner.hb_at>10:raise TimeoutError('Aircraft heartbeat lost for 10 seconds; onboard mission outcome unknown')
                    field.tick(time.monotonic())
                    check=time.monotonic()
                    safe=(field.state=='IDLE' and not self.flight_enabled and not self.flight_dispatch_pending and not owner.armed and check-owner.hb_at<3 and check-owner.global_at<3 and owner.relative_alt is not None and abs(owner.relative_alt)<1.5)
                    recovery.tick(check,safe and not self.flight_syncing)
                    if safe and not getattr(self,'ground_only',False) and not self.flight_syncing and check>=self.next_micoair_sync:
                        self.next_micoair_sync=check+1800
                        self.schedule_photo_sync()
                    if safe and recovery.was_safe and check-recovery.stable>=5 and self.photo_sync_pending:
                        self.schedule_psram_photo_sync()
            except Exception as exc:
                with self.lock:
                    self.aircraft_error=str(exc);self.flight_enabled=False
                    self.flight_status='Aircraft connection lost; mission outcome unconfirmed: '+str(exc)
                self.event('aircraft_error','S1',str(exc))
            finally:
                with self.lock:self.flight_owner=None;self.flight_field=None;self.flight_enabled=False;self.flight_dispatch_pending=False
                if c:c.close()
                if not self.stop.is_set() and not self.aircraft_stop.is_set():
                    self.schedule_aircraft_reconnect()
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
    def legacy_wifi_token_path(self):return self.folder/'sensor_wifi_token.dpapi'
    def wifi_token_path(self):
        # Installed desktop: stable per-user Windows storage, independent of the app folder.
        # Alternate --data directories (including SITL) remain isolated.
        local=os.environ.get('LOCALAPPDATA')
        if os.name=='nt' and local and self.folder.resolve()==DATA.resolve():
            return Path(local)/'ForestGuard'/'credentials'/'sensor_wifi_token.dpapi'
        return self.legacy_wifi_token_path()
    def wifi_token_saved(self):
        return self.wifi_token_path().is_file() or self.legacy_wifi_token_path().is_file()
    def validate_wifi_token(self,token):
        if not isinstance(token,str) or not 24<=len(token)<=256 or not token.isascii() or not token.isprintable() or token=='YOUR_PRIVATE_TEST_TOKEN':
            raise ValueError('Use the private token already configured in ESP32')
        return token
    def save_wifi_token(self,token):
        if self.wireless:raise ValueError('Stop the Wi-Fi listener before changing its token')
        token=self.validate_wifi_token(token)
        encrypted=_camera_key_dpapi(token.encode('utf-8'),True)
        path=self.wifi_token_path()
        path.parent.mkdir(parents=True,exist_ok=True)
        tmp=None
        try:
            with tempfile.NamedTemporaryFile(dir=path.parent,suffix='.partial',delete=False) as f:
                tmp=Path(f.name);f.write(encrypted);f.flush();os.fsync(f.fileno())
            os.replace(tmp,path)
        finally:
            if tmp is not None:tmp.unlink(missing_ok=True)
        # Keep the existing app-data location synchronized with the same encrypted
        # credential for previous desktop versions and backup/restore.
        legacy=self.legacy_wifi_token_path()
        if path!=legacy:
            backup_tmp=None
            try:
                legacy.parent.mkdir(parents=True,exist_ok=True)
                with tempfile.NamedTemporaryFile(dir=legacy.parent,suffix='.partial',delete=False) as f:
                    backup_tmp=Path(f.name);f.write(encrypted);f.flush();os.fsync(f.fileno())
                os.replace(backup_tmp,legacy)
            except OSError:
                # The authoritative Windows credential has already been saved.
                # Remove any stale legacy copy rather than silently using an old token.
                try:legacy.unlink(missing_ok=True)
                except OSError:pass
            finally:
                if backup_tmp is not None:backup_tmp.unlink(missing_ok=True)
        self.event('wireless_token_saved',detail='Private credential saved using Windows account protection')
    def load_wifi_token(self):
        path=self.wifi_token_path()
        if not path.is_file():path=self.legacy_wifi_token_path()
        if not path.is_file():raise ValueError('Choose Add ESP32 token and save it once')
        blob=path.read_bytes()
        if not 0<len(blob)<=16384:raise ValueError('Saved ESP32 token is invalid; enter it again')
        try:token=self.validate_wifi_token(_camera_key_dpapi(blob,False).decode('utf-8'))
        except (ValueError,OSError) as exc:raise ValueError('Saved ESP32 token could not be unlocked; choose Change token') from exc
        if path!=self.wifi_token_path():
            # Migrate the 1.5.3/1.5.4 saved credential without asking the user.
            self.save_wifi_token(token)
        return token
    def forget_wifi_token(self):
        if self.wireless:raise ValueError('Stop the Wi-Fi listener before forgetting its token')
        for path in {self.wifi_token_path(),self.legacy_wifi_token_path()}:path.unlink(missing_ok=True)
        self.event('wireless_token_forgotten',detail='Saved credential removed')
    def start_wifi(self,token=''):
        if self.wireless:
            if token:raise ValueError('Stop the active Wi-Fi listener before replacing its token')
            return
        supplied=bool(token)
        token=self.validate_wifi_token(token) if supplied else self.load_wifi_token()
        if supplied and os.name=='nt':self.save_wifi_token(token)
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
            if p=='/api/flights':return self.reply(app.flight_archive.list())
            if p=='/api/flights/report':
                try:return self.reply(app.flight_archive.get(parse_qs(urlsplit(self.path).query).get('id',[''])[0]))
                except ValueError as e:return self.reply({'error':str(e)},400)
            if p=='/api/flights/bundle':
                try:
                    ident=parse_qs(urlsplit(self.path).query).get('id',[''])[0]
                    b=app.flight_archive.evidence_bundle(ident)
                except ValueError as e:return self.reply({'error':str(e)},400)
                self.send_response(200)
                self.send_header('Content-Type','application/zip')
                self.send_header('Content-Disposition',f'attachment; filename="{ident}.zip"')
                self.send_header('Content-Length',str(len(b)))
                self.send_header('Cache-Control','no-store')
                self.end_headers();self.wfile.write(b);return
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
                if p=='/api/flights/import':r=app.flight_archive.import_manual(d)
                elif p=='/api/flights/report':r=app.flight_archive.enrich(d)
                elif p=='/api/flights/config':r=app.flight_archive.configure(d)
                elif p=='/api/settings':app.save_settings(d)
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
                elif p=='/api/camera/micoair/capture':
                    if d.get('confirm') is not True:raise ValueError('Confirm disarmed bench capture')
                    r=app.sync_micoair_photos(capture=True,options=d)
                elif p=='/api/camera/psram/sync':r=app.camera_psram_sync(d)
                elif p=='/api/camera/psram/key':r=app.camera_key_action(d)
                elif p=='/api/devices':app.device_settings(d)
                elif p=='/api/aircraft/connect':app.start_aircraft(d)
                elif p=='/api/aircraft/disconnect':app.stop_aircraft()
                elif p=='/api/flight/settings':r=app.save_mission_defaults(d)
                elif p=='/api/flight/enable':r=app.enable_flight(d)
                elif p=='/api/flight/disable':r=app.disable_flight()
                elif p=='/api/flight/sitl-trigger':r=app.sitl_trigger()
                elif p=='/api/flight/rtl':r=app.flight_rtl()
                elif p=='/api/aircraft/install':app.install_telemetry()
                elif p=='/api/wifi/stop':app.stop_wifi()
                elif p=='/api/wifi':app.start_wifi(d.get('token',''));r={'saved':app.wifi_token_saved()}
                elif p=='/api/wifi/token':app.save_wifi_token(d.get('token'));r={'saved':True}
                elif p=='/api/wifi/forget':app.forget_wifi_token();r={'saved':False}
                elif p=='/api/ui/notice':
                    detail=str(d.get('message',''))[:1000]
                    # Never store credential-looking tokens in the event timeline.
                    detail=re.sub(r'(?i)\b[0-9a-f]{24,}\b','[redacted]',detail)
                    detail=re.sub(r'(?i)([?&](?:token|key)=)[^&\s]+',r'\1[redacted]',detail)
                    if detail:app.event('ui_error' if d.get('error') is True else 'ui_notice',detail=detail)
                elif p=='/api/serial':app.start_serial(d['port'])
                elif p=='/api/phone':r={'url':app.start_phone(d['host'],int(d['port']))}
                elif p=='/api/camera':
                    data,address=app.camera_frame(d['url']);app.save_settings({'camera':address});d.update(source='camera',captured_now=True,capture_utc=now());r=app.analyse(data,'camera_'+uuid.uuid4().hex[:8]+'.jpg',sid,bool(d.get('analyse',app.settings['source_auto']['camera'])),d)
                else:return self.reply({'error':'Unknown route'},404)
                return self.reply(r)
            except Exception as e:return self.reply({'error':str(e)},400)
    server=ThreadingHTTPServer(('127.0.0.1',port),Handler);threading.Thread(target=server.serve_forever,daemon=True).start();return server

def main():
    p=argparse.ArgumentParser();p.add_argument('--browser',action='store_true');p.add_argument('--ground-only',action='store_true');p.add_argument('--sitl',action='store_true');p.add_argument('--data',type=Path,default=DATA);args=p.parse_args();app=State(args.data);app.ground_only=args.ground_only;app.sitl=args.sitl
    if args.sitl:
        if args.data.resolve()==DATA.resolve():raise ValueError('Use a separate --data folder for SITL')
        app.settings['aircraft_port']='tcp:127.0.0.1:5762'
    srv=serve(app);url=f'http://127.0.0.1:{srv.server_port}/';threading.Thread(target=app.periodic,daemon=True).start()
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

