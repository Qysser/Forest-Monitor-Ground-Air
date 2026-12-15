"""Forest Guard desktop: environmental observations and local AI, one UI."""
import subprocess, sys, csv
import argparse, base64, ctypes, hashlib, hmac, html, io, ipaddress, json, math, os, re, secrets, socket, socketserver, sqlite3, tempfile, threading, time, uuid, webbrowser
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


class State:
    def __init__(self, folder=DATA, fetch=refresh_for_event):
        self.folder=Path(folder); self.folder.mkdir(parents=True,exist_ok=True); self.db=self.folder/'environment.sqlite3'; self.registry=SensorRegistry(self.folder/'sensors.json'); self.fetch=fetch
        self.lock=threading.RLock(); self.pool=ThreadPoolExecutor(max_workers=2); self.model_lock=threading.Lock(); self.stop=threading.Event(); self.services=[]; self.wireless=None; self.phone=None; self.serial_worker=None; self.serial_stop=threading.Event(); self.phone_url=''; self.monitor=False; self.last_sensor={}; self.weather_status={}; self.pending=set(); self.model_status='Not loaded'; self.camera_status='Not tested'; self.camera_last_at=0; self.jobs={}
        self.sensor_peer=None; self.aircraft_worker=None; self.aircraft_stop=threading.Event(); self.aircraft_data={}; self.aircraft_error=''; self.telemetry_install='idle'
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
        self.weather(sid,'sensor_detection',eid);return True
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
        return {'sensor_expected_ip':self.settings['sensor_ip'],'sensor_peer':peer,'aircraft':{'status':status,'running':running,'last':data,'error':error,'install':install}}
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
    def start_aircraft(self,d):
        if self.aircraft_worker and self.aircraft_worker.is_alive():raise ValueError('Disconnect aircraft before changing the port')
        self.device_settings(d)
        import serial
        try:from pymavlink.dialects.v20 import ardupilotmega as mav
        except ImportError as exc:raise ValueError('Telemetry library missing; use Install telemetry library') from exc
        # Passive serial receive only. No outbound MAVLink messages or commands.
        conn=serial.Serial(self.settings['aircraft_port'],self.settings['aircraft_baud'],timeout=.25)
        self.aircraft_stop.clear()
        with self.lock:self.aircraft_data={};self.aircraft_error=''
        def work():
            parser=mav.MAVLink(None);parser.robust_parsing=True;system=None
            try:
                with conn:
                    while not self.stop.is_set() and not self.aircraft_stop.is_set():
                        chunk=conn.read(4096)
                        if not chunk:continue
                        for msg in parser.parse_buffer(chunk) or []:
                            kind=msg.get_type(); sid=msg.get_srcSystem();stamp=now()
                            if kind=='HEARTBEAT' and msg.autopilot!=mav.MAV_AUTOPILOT_INVALID and msg.type!=mav.MAV_TYPE_GCS and sid>0:
                                if system is None:system=sid
                                if sid==system:
                                    with self.lock:self.aircraft_data.update(system_id=sid,heartbeat_utc=stamp,armed=bool(msg.base_mode & mav.MAV_MODE_FLAG_SAFETY_ARMED))
                            if sid!=system:continue
                            if kind=='GPS_RAW_INT':
                                with self.lock:self.aircraft_data.update(gps_fix=int(msg.fix_type),satellites=None if msg.satellites_visible==255 else int(msg.satellites_visible),gps_utc=stamp)
                            elif kind=='SYS_STATUS':
                                with self.lock:self.aircraft_data.update(voltage_v=msg.voltage_battery/1000 if 0<msg.voltage_battery<65535 else None,battery_pct=msg.battery_remaining if 0<=msg.battery_remaining<=100 else None,battery_utc=stamp)
            except Exception as exc:
                with self.lock:self.aircraft_error=str(exc)
        self.aircraft_worker=threading.Thread(target=work,daemon=True);self.aircraft_worker.start()
        self.event('aircraft_listener_started',detail='Passive serial telemetry')
    def stop_aircraft(self):
        self.aircraft_stop.set()
        if self.aircraft_worker:self.aircraft_worker.join(timeout=2)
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
        self.stop.set();self.serial_stop.set();self.stop_aircraft()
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
                elif p=='/api/camera/psram/sync':r=app.camera_psram_sync(d)
                elif p=='/api/camera/psram/key':r=app.camera_key_action(d)
                elif p=='/api/devices':app.device_settings(d)
                elif p=='/api/aircraft/connect':app.start_aircraft(d)
                elif p=='/api/aircraft/disconnect':app.stop_aircraft()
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
