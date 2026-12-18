"""PSRAM camera transfer and desktop provenance checks without an aircraft."""

import io
import json
import re
import sys
import tempfile
import threading
import types
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen

from PIL import Image


ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'desktop' / 'distribution'))
# The distributed desktop code loads weather_collector from a local companion
# file that is not in this checkout. Archive tests do not use that service.
if 'weather_collector' not in sys.modules:
    weather = types.ModuleType('weather_collector')
    weather.initialize = lambda db: None
    weather.refresh_for_event = lambda *a, **kw: None
    sys.modules['weather_collector'] = weather
import forestguard as appmod
from forestguard import State, serve


def jpeg():
    output = io.BytesIO()
    Image.new('RGB', (12, 12), 'green').save(output, 'JPEG')
    return output.getvalue()


class CameraPsramTests(unittest.TestCase):
    def setUp(self):
        # Windows DPAPI is unavailable in this Linux test runner. Verify
        # persistence behavior while stubbing only the OS protection call.
        self.dpapi = patch.object(appmod, '_camera_key_dpapi', side_effect=lambda data, protect: data[::-1])
        self.dpapi.start()
        self.addCleanup(self.dpapi.stop)

    def test_transfer_validates_and_saves_before_ack(self):
        photo = jpeg()
        seen = {'saved': False, 'ack': 0, 'arm': 0, 'stop': 0}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.headers.get('X-Camera-Key') != 'private-test-key':
                    self.send_error(403); return
                if self.path == '/storage': data, kind = b'PSRAM_VOLATILE', 'text/plain'
                elif self.path == '/files': data, kind = b'FG_0000.jpg\n' if not seen['ack'] else b'', 'text/plain'
                elif self.path == '/photo?name=FG_0000.jpg': data, kind = photo, 'image/jpeg'
                else: self.send_error(404); return
                self.send_response(200)
                self.send_header('Content-Type', kind)
                self.end_headers(); self.wfile.write(data)

            def do_POST(self):
                if self.headers.get('X-Camera-Key') != 'private-test-key':
                    self.send_error(403); return
                if self.path == '/arm?duration=120&interval=10': seen['arm'] += 1
                elif self.path == '/stop': seen['stop'] += 1
                elif self.path == '/ack?name=FG_0000.jpg':
                    if not seen['saved']: self.send_error(409); return
                    seen['ack'] += 1
                else: self.send_error(404); return
                self.send_response(200); self.end_headers(); self.wfile.write(b'OK')

            def log_message(self, *_): pass

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        worker = threading.Thread(target=server.serve_forever, daemon=True); worker.start()
        try:
            base = f'http://127.0.0.1:{server.server_port}'
            with tempfile.TemporaryDirectory() as folder, patch.object(appmod, '_psram_archive_base', return_value=base):
                appmod._psram_arm_timer('10.41.66.50', 'private-test-key')
                def registered(path):
                    self.assertEqual(path.read_bytes(), photo)
                    seen['saved'] = True
                paths = appmod._psram_sync_photos('10.41.66.50', 'private-test-key', Path(folder), registered)
                self.assertEqual(len(paths), 1)
                self.assertEqual(appmod._psram_sync_photos('10.41.66.50', 'private-test-key', Path(folder)), [])
            self.assertEqual(seen, {'saved': True, 'ack': 1, 'arm': 1, 'stop': 2})
        finally:
            server.shutdown(); server.server_close(); worker.join()

    def test_desktop_import_is_visual_only_and_idempotent(self):
        with tempfile.TemporaryDirectory() as folder:
            app = State(Path(folder))
            path = app.folder / 'captures' / 'psram' / 'FG_0000.jpg'
            path.parent.mkdir(parents=True)
            path.write_bytes(jpeg())
            def transfer(address, key, destination, on_saved):
                on_saved(path)
                return [path]
            try:
                with patch.object(appmod, '_psram_sync_photos', side_effect=transfer):
                    first = app.camera_psram_sync({'url': '10.41.66.50', 'key': 'private-test-key', 'analyse': False})
                    second = app.camera_psram_sync({'url': '10.41.66.50', 'key': 'private-test-key', 'analyse': False})
                self.assertEqual(len(first['imported']), 1)
                self.assertEqual(app.camera_key({}), 'private-test-key')
                self.assertNotIn(b'private-test-key', app.camera_key_path().read_bytes())
                self.assertEqual(second['imported'], [])
                self.assertEqual(second['previously_archived'], ['FG_0000.jpg'])
                rows = app.rows('SELECT source,mode,capture_utc,latitude,longitude FROM observation_context')
                self.assertEqual(len(rows), 1)
                self.assertEqual((rows[0]['source'], rows[0]['mode']), ('camera', 'visual'))
                self.assertIsNone(rows[0]['capture_utc'])
                self.assertIsNone(rows[0]['latitude'])
                photos=app.camera_psram_files()
                self.assertEqual(len(photos),1)
                self.assertEqual(photos[0]['name'],'FG_0000.jpg')
                self.assertIsNone(photos[0]['label'])
                import base64
                self.assertEqual(base64.b64decode(app.camera_psram_photo(photos[0]['id'])['blob']),jpeg())
                with self.assertRaises(ValueError):app.camera_psram_photo('../FG_0000.jpg')
            finally:
                app.shutdown()

    def test_camera_key_can_be_forgotten(self):
        with tempfile.TemporaryDirectory() as folder:
            app = State(Path(folder))
            try:
                self.assertEqual(app.camera_key_action({'action':'save','key':'private-test-key'}), {'saved':True})
                self.assertEqual(app.camera_key({}), 'private-test-key')
                self.assertEqual(app.camera_key_action({'action':'forget'}), {'saved':False})
                with self.assertRaises(ValueError):app.camera_key({})
            finally:app.shutdown()

    def test_local_ui_route_arms_and_saves_key_outside_plain_settings(self):
        with tempfile.TemporaryDirectory() as folder:
            app = State(Path(folder))
            server = serve(app)
            base = f'http://127.0.0.1:{server.server_port}'
            try:
                html = urlopen(base).read().decode()
                token = re.search(r"const apiToken='([^']+)'", html).group(1)
                payload = json.dumps({'url': '10.41.66.50', 'key': 'private-test-key',
                                      'duration': 120, 'interval': 10}).encode()
                req = Request(base + '/api/camera/psram/arm', data=payload,
                              headers={'X-FG-Token': token, 'Content-Type': 'application/json'})
                with patch.object(appmod, '_psram_arm_timer') as arm:
                    result = json.load(urlopen(req))
                arm.assert_called_once_with('10.41.66.50', 'private-test-key', 120, 10)
                self.assertEqual(result['status'], 'armed')
                self.assertNotIn('private-test-key', app.config.read_text() if app.config.exists() else '')
                self.assertEqual(json.load(urlopen(Request(base + '/api/camera/psram/key', headers={'X-FG-Token': token}))), {'saved': True})
                self.assertNotIn(b'private-test-key', app.camera_key_path().read_bytes())
                with patch.object(appmod, '_psram_arm_timer') as remembered:
                    app.camera_psram_arm({'url': '10.41.66.50', 'duration': 120, 'interval': 10})
                remembered.assert_called_once_with('10.41.66.50', 'private-test-key', 120, 10)
                photo = app.folder / 'captures' / 'psram' / 'FG_0000.jpg'
                photo.parent.mkdir(parents=True)
                photo.write_bytes(jpeg())
                with patch.object(appmod, '_psram_sync_photos', side_effect=lambda *a, **k: [k['on_saved'](photo)]):
                    app.camera_psram_sync({'url': '10.41.66.50', 'key': 'private-test-key'})
                headers = {'X-FG-Token': token}
                items = json.load(urlopen(Request(base + '/api/camera/psram/files', headers=headers)))['items']
                self.assertEqual(len(items), 1)
                detail = json.load(urlopen(Request(base + '/api/camera/psram/photo?id=' + items[0]['id'], headers=headers)))
                import base64
                self.assertEqual(base64.b64decode(detail['blob']), jpeg())
            finally:
                server.shutdown(); server.server_close(); app.shutdown()


if __name__ == '__main__': unittest.main()
