"""Postflight desktop camera integration with an in-memory MAVFTP server."""
import sys
import threading
import json
import tempfile
import time
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

if 'weather_collector' not in sys.modules:
    weather = types.ModuleType('weather_collector')
    weather.initialize = lambda db: None
    weather.refresh_for_event = lambda *a, **kw: None
    sys.modules['weather_collector'] = weather

from forestguard import State, _PhysicalOwner
from test_micoair_photos import MockMAVFTP, pair


class DesktopPhotoIntegration(unittest.TestCase):
    def test_mission_altitude_persists_without_erasing_other_defaults(self):
        with tempfile.TemporaryDirectory() as root:
            app = State(Path(root), fetch=lambda *a: {'status': 'STORED'})
            app.registry.set('S1', 45.746251, 21.228425, source='test')
            app.wireless = (object(),)
            app.aircraft_worker = Mock()
            app.aircraft_worker.is_alive.return_value = True
            app.flight_owner = SimpleNamespace(armed=False, hb_at=time.monotonic())
            app.flight_field = SimpleNamespace(state='IDLE')
            app.settings['mission_defaults']['interval'] = 7
            app.enable_flight({'altitude_m': 18})
            self.assertEqual(app.settings['mission_defaults']['interval'], 7)
            app.shutdown()
            again = State(Path(root), fetch=lambda *a: {'status': 'STORED'})
            try:
                self.assertEqual(again.settings['mission_defaults']['altitude_m'], 18)
                self.assertEqual(again.settings['mission_defaults']['interval'], 7)
            finally:
                again.shutdown()

    def test_completed_pair_is_archived_and_visible(self):
        with tempfile.TemporaryDirectory() as root:
            app = State(Path(root), fetch=lambda *a: {'status': 'STORED'})
            self.addCleanup(app.shutdown)
            jpg, metadata = pair()
            ftp = MockMAVFTP({'FG_000007.jpg': jpg, 'FG_000007.json': metadata})
            app.flight_owner = SimpleNamespace(armed=False, hb_at=time.monotonic(), ftp=ftp.client)
            app.flight_field = SimpleNamespace(state='IDLE')
            app.aircraft_worker = Mock()
            app.aircraft_worker.is_alive.return_value = True
            app.analyse = lambda *a, **kw: {'id': 'observation-7'}
            ready=threading.Event()
            original=ftp.client.listing
            ftp.client.listing=lambda: (ready.wait(2),original())[1]
            self.assertEqual(app.sync_micoair_photos()['status'], 'running')
            try:
                self.assertIn('detail',app.sync_micoair_photos())
                with self.assertRaises(ValueError):
                    app.sync_micoair_photos(capture=True)
            finally:
                ready.set()
            for _ in range(100):
                if not app.flight_syncing:
                    break
                time.sleep(.01)
            self.assertEqual(app.micoair_sync_status, 'Complete: 1 new photos')
            self.assertEqual(len(app.micoair_photos()), 1)
            self.assertTrue(app.micoair_photo('FG_000007.jpg')['blob'])
            self.assertEqual(app.rows('SELECT COUNT(*) AS n FROM camera_micoair_imports')[0]['n'], 1)


class GroundTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.app = app = State(Path(temp.name), fetch=lambda *a: {'status':'STORED'})
        self.addCleanup(app.shutdown)
        app.ground_only = True
        app.flight_field = SimpleNamespace(state='IDLE')
        self.conn = Mock()
        app.flight_owner = self.owner = _PhysicalOwner(app,self.conn,SimpleNamespace(mavlink=SimpleNamespace(MAV_PARAM_TYPE_REAL32=9)))
        self.owner.hb_at=time.monotonic()
        app.aircraft_worker=Mock()
        app.aircraft_worker.is_alive.return_value=True
        app.analyse=lambda *a,**kw:{'id':'photo-8'}
        jpg,meta=pair()
        self.ftp=MockMAVFTP({'FG_000007.jpg':jpg,'FG_000007.json':meta})
        self.owner.ftp=self.ftp.client

    def wait_done(self):
        for _ in range(250):
            self.owner.service_photo_command()
            if not self.app.flight_syncing:
                return
            time.sleep(.005)
        self.fail(self.app.micoair_sync_status)

    def test_unknown_lua_cannot_write(self):
        self.app.sync_micoair_photos(capture=True)
        self.wait_done()
        self.assertIn('No trigger sent',self.app.micoair_sync_status)
        self.conn.mav.param_set_send.assert_not_called()

    def test_armed_stale_or_outside_ground_test(self):
        self.owner.armed=True
        with self.assertRaises(ValueError):self.app.sync_micoair_photos(capture=True)
        self.owner.armed=False
        self.owner.hb_at-=5
        with self.assertRaises(ValueError):self.app.sync_micoair_photos(capture=True)
        self.owner.hb_at=time.monotonic()
        self.app.ground_only=False
        with self.assertRaises(ValueError):self.app.sync_micoair_photos(capture=True)
        self.conn.mav.param_set_send.assert_not_called()

    def test_drop_expired_or_armed_write(self):
        self.owner.parameters['SCR_USER1']=7
        for armed,deadline in [(True,5),(False,-1)]:
            self.owner.armed=armed
            self.owner.photo_commands.put((time.monotonic()+deadline,8,7))
            self.owner.service_photo_command()
        self.conn.mav.param_set_send.assert_not_called()

    @patch('forestguard.check_camera_script')
    def test_one_trigger_then_only_new_pair(self,check):
        o=self.owner
        def param(value):
            o.receive(SimpleNamespace(get_type=lambda:'PARAM_VALUE',param_id=b'SCR_USER1',param_value=value),time.monotonic())
        self.conn.mav.param_request_read_send.side_effect=lambda *a:param(7)
        def send(system,component,key,value,kind):
            self.assertEqual((key,value,kind),(b'SCR_USER1',8.,9))
            param(8)
            jpg,meta=pair()
            self.ftp.files.update({'FG_000008.jpg':jpg,'FG_000008.json':json.dumps(
                dict(json.loads(meta),capture_sequence=8,image='FG_000008.jpg')).encode()})
            for text in ['FGCAM: SAVED 7 12B JPG+JSON','FGCAM: ESP READY 8 123B','FGCAM: SAVED 8 123B JPG+JSON']:
                o.receive(SimpleNamespace(get_type=lambda:'STATUSTEXT',text=text),time.monotonic())
        self.conn.mav.param_set_send.side_effect=send
        self.app.sync_micoair_photos(capture=True)
        with self.assertRaises(ValueError):self.app.sync_micoair_photos(capture=True)
        self.wait_done()
        self.conn.mav.param_set_send.assert_called_once()
        self.assertIn('FG_000008.jpg captured and verified',self.app.micoair_sync_status)
        self.assertEqual([x['name'] for x in self.app.micoair_photos()],['FG_000008.jpg'])

    @patch('forestguard.check_camera_script')
    def test_disconnect_no_repeat(self,check):
        o=self.owner
        def disconnect(*args):
            self.app.aircraft_stop.set()
        self.conn.mav.param_request_read_send.side_effect=disconnect
        self.app.sync_micoair_photos(capture=True)
        self.wait_done()
        self.assertIn('No trigger sent',self.app.micoair_sync_status)
        self.conn.mav.param_set_send.assert_not_called()


if __name__ == '__main__':
    unittest.main()
