"""Focused image-context tests using synthetic data, no aircraft or live services.

Extract definitions by AST because the distributed desktop depends on local runtime
modules and installed packages. Run with Python 3.12 and Pillow:
    python -m unittest test_image_context.py
"""
import ast
import csv
import hashlib
import io
import json
import math
import sqlite3
import struct
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from PIL import Image

def distance(a,b):
    # Test double: enough to distinguish identical and remote coordinates.
    return math.hypot(a[0]-b[0],a[1]-b[1])*111000

def extract():
    src=Path(__file__).with_name('forestguard.py')
    parsed=ast.parse(src.read_text(encoding='utf-8'))
    f=next(n for n in parsed.body if isinstance(n,ast.FunctionDef) and n.name=='photo_capture_metadata')
    cls=next(n for n in parsed.body if isinstance(n,ast.ClassDef) and n.name=='State')
    names={'cached_image_weather','local_fire_history','automatic_image_context'}
    methods=[n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name in names]
    fake=ast.parse('class TestState: pass').body[0];fake.body=methods
    mod=ast.fix_missing_locations(ast.Module(body=[f,fake],type_ignores=[]))
    scope=dict(globals())
    exec(compile(mod,str(src),'exec'),scope)
    return scope['photo_capture_metadata'],scope['TestState']

metadata, State=extract()

class Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        out=io.BytesIO();Image.new('RGB',(16,16)).save(out,'JPEG');self.image=out.getvalue()
        self.id=hashlib.sha256(self.image).hexdigest()
        self.stamp='2026-01-02T12:00:00+00:00'
    def sidecar(self,**changes):
        path=self.root/'photo_metadata';path.mkdir(exist_ok=True)
        data={'schema_version':1,'image_sha256':self.id,'capture_utc':self.stamp,'latitude':45.0,'longitude':21.0}
        data.update(changes);(path/(self.id+'.json')).write_text(json.dumps(data),encoding='utf-8')
    def test_missing_metadata(self):
        self.assertEqual(metadata(self.image,self.root)['status'],'missing')
    def test_hash_and_timezone(self):
        self.sidecar(flight_id='synthetic')
        m=metadata(self.image,self.root);self.assertEqual(m['status'],'available');self.assertEqual(m['flight_id'],'synthetic')
        self.sidecar(image_sha256='wrong');self.assertEqual(metadata(self.image,self.root)['status'],'invalid')
        self.sidecar(capture_utc='2026-01-02T12:00:00');self.assertEqual(metadata(self.image,self.root)['status'],'invalid')
    def test_exif_with_timezone(self):
        from PIL.TiffImagePlugin import IFDRational
        ex=Image.Exif()
        ex[36867]='2026:01:02 14:00:00'
        ex[36881]='+02:00'
        ex[34853]={1:'N',2:(IFDRational(45),IFDRational(0),IFDRational(0)),
                   3:'E',4:(IFDRational(21),IFDRational(0),IFDRational(0))}
        out=io.BytesIO();Image.new('RGB',(16,16)).save(out,'JPEG',exif=ex)
        m=metadata(out.getvalue(),self.root)
        self.assertEqual(m['status'],'available')
        self.assertEqual(m['capture_utc'],self.stamp)
    def test_local_weather(self):
        db=sqlite3.connect(':memory:');self.addCleanup(db.close);db.row_factory=sqlite3.Row
        db.execute('CREATE TABLE weather_observations(observed_utc TEXT, latitude REAL, longitude REAL, source TEXT)')
        db.executemany('INSERT INTO weather_observations VALUES(?,?,?,?)',[
            ('2026-01-02T12:05:00+00:00',45,21,'local'),
            ('2026-01-02T12:00:00+00:00',47,21,'remote'),
            ('2026-01-02T13:00:00+00:00',45,21,'wrong-hour')])
        a=State();a.rows=lambda sql,args: [dict(r) for r in db.execute(sql,args)]
        c={'capture_utc':self.stamp,'latitude':45,'longitude':21,'weather_status':'QUEUED'}
        self.assertEqual(a.cached_image_weather(c)['source'],'local')
        c['capture_utc']='2025-01-02T12:00:00+00:00';self.assertIsNone(a.cached_image_weather(c))
    def test_fire_history_coverage(self):
        a=State();a.folder=self.root
        c={'capture_utc':self.stamp,'latitude':45,'longitude':21}
        self.assertEqual(a.local_fire_history(c)['status'],'CACHE_MISS')
        p=self.root/'fire_history';p.mkdir()
        (p/'firms.csv').write_text('latitude,longitude,acq_date,acq_time,satellite\n45,21,2026-01-01,1200,SYNTHETIC\n45,21,2026-01-03,1200,SYNTHETIC\n47,21,2026-01-01,1200,SYNTHETIC\n',encoding='utf-8')
        r=a.local_fire_history(c);self.assertEqual(r['detections'],1);self.assertIn('coverage unverified',r['scope'])

if __name__=='__main__':unittest.main()
