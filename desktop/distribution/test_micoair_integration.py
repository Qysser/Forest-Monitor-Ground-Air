"""Postflight desktop camera integration with an in-memory MAVFTP server."""
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

if 'weather_collector' not in sys.modules:
    weather = types.ModuleType('weather_collector')
    weather.initialize = lambda db: None
    weather.refresh_for_event = lambda *a, **kw: None
    sys.modules['weather_collector'] = weather

from forestguard import State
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
            self.assertEqual(app.sync_micoair_photos()['status'], 'running')
            self.assertEqual(app.sync_micoair_photos()['status'], 'running')
            for _ in range(100):
                if not app.flight_syncing:
                    break
                time.sleep(.01)
            self.assertEqual(app.micoair_sync_status, 'Complete: 1 new photos')
            self.assertEqual(len(app.micoair_photos()), 1)
            self.assertTrue(app.micoair_photo('FG_000007.jpg')['blob'])
            self.assertEqual(app.rows('SELECT COUNT(*) AS n FROM camera_micoair_imports')[0]['n'], 1)


if __name__ == '__main__':
    unittest.main()
