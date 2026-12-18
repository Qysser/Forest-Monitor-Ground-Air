"""Read-only post-flight evidence archive. No flight commands or parameter changes."""
import base64, csv, hashlib, io, json, math, os, re, struct, time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from collections import defaultdict
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler

MAX_LOG = 32 * 1024 * 1024
FMT = {'b':'b','B':'B','h':'h','H':'H','i':'i','I':'I','f':'f','d':'d','n':'4s','N':'16s','Z':'64s','c':'h','C':'H','e':'i','E':'I','L':'i','M':'B','q':'q','Q':'Q','a':'64s'}
WANTED = {'GPS','POS','EV','BAT','MODE','MSG','ORGN'}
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
        'route':[{'elapsed_s':(r['TimeUS']-lo)/1e6,'lat':r['Lat'],'lon':r['Lng'],'break_before':i>0 and r['TimeUS']-gps[i-1]['TimeUS']>2000000} for i,r in enumerate(gps)]}
    return result
def context(app,r):
    result={'weather':None,'visual_session':None,'sensor_events':None,'note':'No verified per-image or per-sensor flight attribution.'}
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
    if r.get('gcs_failsafe_message'):lines.append('GCS failsafe message recorded; investigate the communications link.')
    if c['weather']:lines.append('Regional weather available; not airborne measurements.')
    else:lines.append('No verified matching pre-flight weather sample.')
    lines.append('Visual evidence is session-level only unless separately verified. No fire, safety or reliability conclusion from this report.')
    return '\n'.join(lines)
class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):return None
def ai_narrative(report,model):
    """Optional local Ollama. Never sends raw GPS, identifiers, files or credentials."""
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:/-]{0,100}',model):raise ValueError('Invalid local model name')
    facts={k:v for k,v in report['metrics'].items() if k not in ('route','start_utc','end_utc')}
    weather=report['context'].get('weather')
    if weather:facts['regional_weather']={k:v for k,v in weather.items() if k not in ('sensor_id','observed_utc','retrieved_utc')}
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
        c=context(self.app,r)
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
    def enrich(self,d):
        with self.app.lock:
            r=self.get(d['id']);r['context']=context(self.app,r['metrics']);r['report']=narrative(r['metrics'],r['context']);r['report_engine']='deterministic';r.pop('ai_report',None);r.pop('ai_error',None)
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
