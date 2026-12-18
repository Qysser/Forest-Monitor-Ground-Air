"""Offline test of the strict parser against owner-supplied originals.
Usage: python test_flight_archive.py path/to/flight1.bin path/to/flight2.bin
No network or aircraft connection.
"""
import hashlib
import io
import json
import sys
import tempfile
import threading
import zipfile
from pathlib import Path
from flight_archive import FlightArchive, LogRecovery, analyse_bin, onboard_plan

class App:
    def __init__(self,folder):self.folder=folder;self.lock=threading.RLock()
    def rows(self,*args):return []

class RemoteArchive:
    def __init__(self):self.received=[];self.status='';self.app=None
    def known(self,entry):return False
    def accept_recovered(self,data,remote):self.received.append((data,remote))

class Pool:
    def submit(self,func,*args):func(*args)

class MAV:
    def __init__(self):self.sent=[]
    def __getattr__(self,name):return lambda *args:self.sent.append((name,args))

class Message:
    def __init__(self,kind,**kwargs):self.kind=kind;self.__dict__.update(kwargs)
    def get_type(self):return self.kind

def transfer_test():
    archive=RemoteArchive();owner=type('Owner',(),{})()
    owner.c=type('Conn',(),{})();owner.c.mav=MAV();owner.system=1;owner.component=1
    owner.app=type('Host',(),{})();owner.app.pool=Pool();archive.app=owner.app
    r=LogRecovery(archive,owner);data=bytes(range(256))*12
    r.tick(0,True);r.tick(6,True)
    assert owner.c.mav.sent[-1][0]=='log_request_list_send'
    r.receive(Message('LOG_ENTRY',size=len(data),id=7,time_utc=123,num_logs=1,last_log_num=7),7)
    r.tick(10,True)
    assert owner.c.mav.sent[-1][0]=='log_request_data_send'
    r.receive(Message('LOG_DATA',id=7,ofs=90,count=90,data=data[90:180]),11)
    assert r.offset==0 # Ignore out-of-order bytes, then request the first gap again.
    r.tick(14,True)
    assert owner.c.mav.sent[-1][1][-2:]==(0,len(data)-192)
    for offset in range(0,len(data),90):
        part=data[offset:offset+90]
        r.receive(Message('LOG_DATA',id=7,ofs=offset,count=len(part),data=part),15+offset/90)
    assert archive.received==[(data,{'system':1,'id':7,'time_utc':123,'size':len(data)})]
    r.tick(40,False);assert r.state=='idle'

def archive_test(data):
    with tempfile.TemporaryDirectory() as root:
        a=FlightArchive(App(Path(root)));report=a.import_bytes(data)
        ident=hashlib.sha256(data).hexdigest()
        assert report['id']==ident and a.get(ident)['id']==ident
        with zipfile.ZipFile(io.BytesIO(a.evidence_bundle(ident))) as z:
            assert z.namelist()==['original.bin','report.json','route.csv','route.geojson','README.txt']
            assert z.read('original.bin')==data
            features=json.loads(z.read('route.geojson'))['features']
            assert features[0]['geometry']['type']=='MultiLineString'
            assert len(features[1]['geometry']['coordinates'])>2
        try:a.evidence_bundle('../outside')
        except ValueError:pass
        else:raise AssertionError('unsafe ID accepted')
        (a.path(ident)/'original.bin').write_bytes(b'tampered')
        try:a.evidence_bundle(ident)
        except ValueError:pass
        else:raise AssertionError('tampered original exported')
expected=[(115.042301,184.908897),(114.167815,185.800699)]
for file,(duration,distance) in zip(sys.argv[1:],expected):
    r=analyse_bin(Path(file).read_bytes())
    assert r['status']=='landed_disarmed',r
    assert abs(r['airborne_s']-duration)<.02,r
    assert abs(r['gps_distance_m']-distance)<.1,r
    assert len(r['route'])>500
    assert r['planned_source']=='onboard CMD records'
    assert len(r['planned_points'])==11 and r['planned_points'][-1]['kind']=='RTL'
    assert 95<r['planned_inspection_path_m']<110
    assert r['closest_recorded_s1_m']<1
    assert onboard_plan([],0)==[]
    archive_test(Path(file).read_bytes())
    print(Path(file).name,r['airborne_s'],r['gps_distance_m'])
if len(sys.argv)!=3:raise SystemExit('Pass both original BIN files, in chronological order')
transfer_test()
