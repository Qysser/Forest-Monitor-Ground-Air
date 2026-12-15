import io
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from camera_archive import arm_timer, sync_photos


class CameraArchiveTests(unittest.TestCase):
    def test_arm_and_sync_without_duplicate_download(self):
        jpg = io.BytesIO()
        Image.new('RGB', (12, 12), 'green').save(jpg, format='JPEG')
        photo = jpg.getvalue()
        hits = {'photo': 0, 'arm': 0}

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                if self.headers.get('X-Camera-Key') != 'test-secret':self.send_error(403);return
                hits['arm'] += 1
                self.send_response(200);self.end_headers();self.wfile.write(b'armed')

            def do_GET(self):
                if self.headers.get('X-Camera-Key') != 'test-secret':self.send_error(403);return
                if self.path == '/files':data=b'FG_0000.jpg\n'
                elif self.path == '/photo?name=FG_0000.jpg':
                    hits['photo'] += 1;data=photo
                else:self.send_error(404);return
                self.send_response(200);self.end_headers();self.wfile.write(data)

            def log_message(self, *_):pass

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        t = threading.Thread(target=server.serve_forever, daemon=True);t.start()
        try:
            with tempfile.TemporaryDirectory() as folder, patch('camera_archive.archive_base',return_value=f'http://127.0.0.1:{server.server_port}'):
                arm_timer('192.168.1.10','test-secret',25,3)
                self.assertEqual(len(sync_photos('192.168.1.10','test-secret',folder)),1)
                self.assertEqual(sync_photos('192.168.1.10','test-secret',folder),[])
                self.assertEqual((Path(folder)/'FG_0000.jpg').read_bytes(),photo)
            self.assertEqual(hits,{'photo':1,'arm':1})
        finally:
            server.shutdown();server.server_close();t.join()


if __name__ == '__main__':unittest.main()
