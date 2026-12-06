import io
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image

from camera_capture import camera_urls, capture_photos, normalize_camera_base


class CameraCaptureTests(unittest.TestCase):
    def test_standard_camera_webserver_urls(self):
        self.assertEqual(camera_urls("http://192.168.1.40"),
                         ("http://192.168.1.40:80/capture",
                          "http://192.168.1.40:81/stream"))
        self.assertEqual(normalize_camera_base("192.168.1.40"),"http://192.168.1.40:80")
        self.assertEqual(normalize_camera_base("http://192.168.1.40/capture"),"http://192.168.1.40:80")
        self.assertEqual(normalize_camera_base("http://192.168.1.40:81/stream"),"http://192.168.1.40:80")
        with self.assertRaises(ValueError):
            camera_urls("https://example.com/capture")

    def test_still_photos_are_saved_and_verified(self):
        buffer = io.BytesIO()
        Image.new("RGB", (40, 30), "green").save(buffer, format="JPEG")
        jpeg = buffer.getvalue()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                if self.path != "/capture":
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(jpeg)))
                self.end_headers()
                self.wfile.write(jpeg)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as temp:
                base = f"http://127.0.0.1:{server.server_address[1]}"
                photos = capture_photos(base, Path(temp), count=3)
                self.assertEqual(len(photos), 3)
                self.assertEqual(len({p.name for p in photos}), 3)
                for path in photos:
                    with Image.open(path) as image:
                        self.assertEqual(image.size, (40, 30))
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
