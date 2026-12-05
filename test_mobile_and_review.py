import json
import tempfile
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from phone_portal import PhonePortal
from sensor_registry import SensorRegistry
from smoke_review import review_outcome


class MobileAndReviewTests(unittest.TestCase):
    def test_registry_persists_and_rejects_bad_coordinates(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sensors.json"
            registry = SensorRegistry(path)
            registry.set("S2", 45.7, 21.2)
            self.assertEqual(SensorRegistry(path).get("S2")["latitude"], 45.7)
            with self.assertRaises(ValueError):
                registry.set("S2", float("nan"), 21.2)
            self.assertEqual(SensorRegistry(path).get("S2")["latitude"], 45.7)

    def test_phone_entry_upload_auth_and_busy_lock(self):
        with tempfile.TemporaryDirectory() as folder:
            registry = SensorRegistry(Path(folder) / "sensors.json")
            updated, media = [], []
            busy = [False]
            portal = PhonePortal(registry, lambda *args: updated.append(args),
                                 lambda: not busy[0], Path(folder) / "captures",
                                 on_media=lambda *args: media.append(args), port=0)
            portal.start()
            base = f"http://127.0.0.1:{portal.server.server_address[1]}"
            try:
                with self.assertRaises(HTTPError) as error:
                    urlopen(base + "/events", timeout=3)
                self.assertEqual(error.exception.code, 403)
                form = urlencode({"id":"S2", "lat":"45.1", "lon":"21.2"}).encode()
                request = Request(base + "/save?token=" + portal.token, data=form, method="POST")
                urlopen(request, timeout=3).close()
                self.assertEqual(registry.get("S2")["longitude"], 21.2)
                self.assertEqual(len(updated), 1)
                busy[0] = True
                with self.assertRaises(HTTPError) as error:
                    urlopen(request, timeout=3)
                self.assertEqual(error.exception.code, 409)
                upload = Request(base + "/upload?token=" + portal.token, data=b"image bytes",
                                 headers={"Content-Type":"image/jpeg"}, method="POST")
                with urlopen(upload, timeout=3) as response:
                    name = json.load(response)["file"]
                self.assertEqual(len(media), 1)
                with urlopen(base + "/media/" + name + "?token=" + portal.token, timeout=3) as response:
                    self.assertEqual(response.read(), b"image bytes")
            finally:
                portal.stop()

    def test_review_needs_more_than_one_smoke_frame(self):
        self.assertEqual(review_outcome([{"prediction":"smoke"}]), "review_required")
        self.assertEqual(review_outcome([{"prediction":"smoke"}]*2), "possible_fire")
        self.assertEqual(review_outcome([{"prediction":"no_smoke"}]*2), "no_smoke_detected")


if __name__ == "__main__":
    unittest.main()
