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
            app.flight_owner = SimpleNamespace(armed=False, hb_at=time.monotonic(),parameters={},ftp=MockMAVFTP({}).client)
            app.flight_field = SimpleNamespace(state='IDLE')
            app.settings['mission_defaults']['interval'] = 7
            with patch('forestguard.check_camera_script',return_value='flight'):
                app.enable_flight({'altitude_m':18,'validated':True})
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

    def test_armed_stale_or_pending_dispatch(self):
        self.owner.armed=True
        with self.assertRaises(ValueError):self.app.sync_micoair_photos(capture=True)
        self.owner.armed=False
        self.owner.hb_at-=5
        with self.assertRaises(ValueError):self.app.sync_micoair_photos(capture=True)
        self.owner.hb_at=time.monotonic()
        self.app.ground_only=False
        self.app.flight_dispatch_pending=True
        with self.assertRaises(ValueError):self.app.sync_micoair_photos(capture=True)
        self.conn.mav.param_set_send.assert_not_called()

    def test_drop_expired_or_armed_write(self):
        self.owner.parameters['SCR_USER1']=7
        for armed,deadline in [(True,5),(False,-1)]:
            self.owner.armed=armed
            self.owner.photo_commands.put((time.monotonic()+deadline,'SCR_USER1',8,7))
            self.owner.service_photo_command()
        self.conn.mav.param_set_send.assert_not_called()

    def mock_camera(self, completion='SAVED'):
        import io,zlib
        from PIL import Image
        o=self.owner
        params={b'SCR_USER1':7,b'SCR_USER2':192,b'SCR_USER3':0}
        def param(key,value):
            o.receive(SimpleNamespace(get_type=lambda:'PARAM_VALUE',param_id=key,param_value=value),time.monotonic())
        self.conn.mav.param_request_read_send.side_effect=lambda *a:param(a[2],params[a[2]])
        def send(system,component,key,value,kind):
            params[key]=value
            param(key,value)
            if key!=b'SCR_USER1':return
            self.assertEqual(params[b'SCR_USER2'],512)
            self.assertEqual(params[b'SCR_USER3'],3)
            seq=int(value);raw=io.BytesIO()
            Image.new('RGB',(1024,768),(50,100,150)).save(raw,format='JPEG')
            jpg=raw.getvalue()
            meta={'schema':'forestguard.camera.v1','complete':True,'capture_sequence':seq,
                  'image':f'FG_{seq:06d}.jpg','bytes':len(jpg),'adler32':zlib.adler32(jpg)&0xffffffff,
                  'width_px':1024,'height_px':768,'resolution_id':3,'uart_chunk_bytes':512}
            self.ftp.files.update({f'FG_{seq:06d}.jpg':jpg,f'FG_{seq:06d}.json':json.dumps(meta).encode()})
            for text in ['FGCAM: SAVED 7 12B JPG+JSON',f'FGCAM: ESP READY {seq} 123B',
                         f'FGCAM: {completion} {seq} 123B JPG+JSON']:
                o.receive(SimpleNamespace(get_type=lambda:'STATUSTEXT',text=text),time.monotonic())
        self.conn.mav.param_set_send.side_effect=send

    @patch('forestguard.check_camera_script')
    def test_two_serial_captures(self,check):
        self.mock_camera()
        self.app.sync_micoair_photos(capture=True,options={'count':2})
        with self.assertRaises(ValueError):self.app.sync_micoair_photos(capture=True)
        self.wait_done()
        calls=[c.args for c in self.conn.mav.param_set_send.call_args_list if c.args[2]==b'SCR_USER1']
        self.assertEqual([c[3] for c in calls],[8.,9.])
        self.assertIn('Complete: 2 capture(s)',self.app.micoair_sync_status)
        self.assertFalse(self.app.camera_uncertain.exists())
        self.assertEqual(self.app.camera_applied['image'],9)

    @patch('forestguard.check_camera_script')
    def test_sd_saved_without_release_stops_burst(self,check):
        self.mock_camera('SD SAVED')
        self.app.sync_micoair_photos(capture=True,options={'count':2})
        self.wait_done()
        calls=[c.args for c in self.conn.mav.param_set_send.call_args_list if c.args[2]==b'SCR_USER1']
        self.assertEqual(len(calls),1)
        self.assertTrue(self.app.camera_uncertain.exists())
        # A second operator click must not send another trigger without release/ready proof.
        check.return_value='flight'
        with patch.object(self.owner,'wait_camera_ready',side_effect=ValueError('Camera not ready')):
            self.app.sync_micoair_photos(capture=True)
            self.wait_done()
        self.assertIn('Camera not ready',self.app.micoair_sync_status)
        self.assertTrue(self.app.camera_uncertain.exists())
        calls=[c.args for c in self.conn.mav.param_set_send.call_args_list if c.args[2]==b'SCR_USER1']
        self.assertEqual(len(calls),1)

    @patch('forestguard.check_camera_script',return_value='flight')
    def test_recover_absent_id_then_capture_retired_id_never_reused(self,check):
        self.mock_camera()
        self.app.camera_uncertain.write_text('100035')
        with patch.object(self.owner,'wait_camera_ready',side_effect=lambda after=None: time.monotonic()):
            self.app.sync_micoair_photos(capture=True)
            self.wait_done()
        self.assertIn('Complete: 1 capture(s)',self.app.micoair_sync_status)
        self.assertEqual(self.app.camera_applied['image'],100036)
        self.assertFalse(self.app.camera_uncertain.exists())
        self.assertEqual(self.app.camera_id_file.read_text(),'100036')
        self.assertIn('FG_100035: absent from SD listing',self.app.micoair_issues)

    @patch('forestguard.check_camera_script',return_value='flight')
    def test_recover_complete_pair_archives_previous_and_captures_fresh(self,check):
        self.mock_camera()
        self.app.camera_uncertain.write_text('7')
        old=dict(self.ftp.files)
        with patch.object(self.owner,'wait_camera_ready',side_effect=lambda after=None: time.monotonic()):
            self.app.sync_micoair_photos(capture=True)
            self.wait_done()
        self.assertIn('Complete: 1 capture(s)',self.app.micoair_sync_status)
        self.assertEqual(self.app.camera_applied['image'],8)
        self.assertTrue((self.app.folder/'captures'/'micoair'/'FG_000007.jpg').exists())
        self.assertFalse(self.app.camera_uncertain.exists())
        for name,val in old.items(): self.assertEqual(self.ftp.files[name],val)
        self.assertEqual(self.app.rows("SELECT COUNT(*) AS n FROM app_events WHERE kind='camera_request_recovered'")[0]['n'],1)

    @patch('forestguard.check_camera_script',return_value='flight')
    def test_recover_partial_pair_preserves_original(self,check):
        self.mock_camera()
        self.app.camera_uncertain.write_text('9')
        self.ftp.files['FG_000009.jpg']=b'partial'
        with patch.object(self.owner,'wait_camera_ready',side_effect=lambda after=None: time.monotonic()):
            self.app.sync_micoair_photos(capture=True)
            self.wait_done()
        self.assertIn('Complete: 1 capture(s)',self.app.micoair_sync_status)
        self.assertEqual(self.app.camera_applied['image'],10)
        self.assertEqual(self.ftp.files['FG_000009.jpg'],b'partial')
        self.assertIn('FG_000009: missing JSON',self.app.micoair_issues)

    @patch('forestguard.check_camera_script',return_value='flight')
    def test_unready_camera_does_not_write_config_or_trigger(self,check):
        self.mock_camera()
        with patch.object(self.owner,'wait_camera_ready',side_effect=ValueError('Camera not ready')):
            self.app.sync_micoair_photos(capture=True)
            self.wait_done()
        self.assertIn('Camera not ready',self.app.micoair_sync_status)
        self.conn.mav.param_set_send.assert_not_called()
        self.assertFalse(self.app.camera_uncertain.exists())

    def test_ready_wait_rejects_stale_or_intervening_error(self):
        o=self.owner
        stamp=time.monotonic()
        o.camera_ready_at=stamp-8
        with self.assertRaisesRegex(ValueError,'Camera not ready'):
            o.wait_camera_ready(timeout=.01)
        o.camera_ready_at=stamp
        self.assertEqual(o.wait_camera_ready(timeout=.01),stamp)
        with self.assertRaisesRegex(ValueError,'Camera not ready'):
            o.wait_camera_ready(after=stamp,timeout=.01)
        o.receive(SimpleNamespace(get_type=lambda:'STATUSTEXT',text='FGCAM: UART profile mismatch or camera not ready'),time.monotonic())
        self.assertEqual(o.camera_ready_at,0)

    @patch('forestguard.check_camera_script',return_value='flight')
    def test_recovery_changed_request_keeps_marker(self,check):
        self.app.camera_uncertain.write_text('100035')
        with patch.object(self.owner,'camera_param',side_effect=[100035,100036]), patch.object(self.owner,'wait_camera_ready',side_effect=lambda after=None:time.monotonic()):
            self.app.sync_micoair_photos(capture=True)
            self.wait_done()
        self.assertIn('changed during recovery',self.app.micoair_sync_status)
        self.assertEqual(self.app.camera_uncertain.read_text(),'100035')
        self.conn.mav.param_set_send.assert_not_called()


    @patch('forestguard.check_camera_script')
    def test_disconnect_no_repeat(self,check):
        self.conn.mav.param_set_send.side_effect=lambda *a:self.app.aircraft_stop.set()
        self.app.sync_micoair_photos(capture=True)
        self.wait_done()
        self.assertIn('readback unconfirmed',self.app.micoair_sync_status)
        self.assertFalse(any(c.args[2]==b'SCR_USER1' for c in self.conn.mav.param_set_send.call_args_list))

    def test_invalid_options(self):
        for opts in ({'resolution':7},{'chunk':1024},{'count':21},{'count':True}):
            with self.assertRaises(ValueError):self.app.sync_micoair_photos(capture=True,options=opts)
        self.conn.mav.param_set_send.assert_not_called()


if __name__ == '__main__':
    unittest.main()
