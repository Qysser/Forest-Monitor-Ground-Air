"""Bench-only LAN transport for the ESP32-CAM's volatile PSRAM archive.

No aircraft commands are sent. The archive key is passed in an HTTP header and
never written to the desktop settings. Sync is explicitly requested after return.
"""

import hashlib
import io
import ipaddress
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from PIL import Image


NAME = re.compile(r"FG_[0-9]{4}\.jpg\Z")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


OPENER = build_opener(ProxyHandler({}), NoRedirect())


def archive_base(address):
    from camera_capture import camera_urls

    address = str(address).strip()
    if "://" not in address:
        address = "http://" + address
    capture, _ = camera_urls(address)
    ip = ipaddress.ip_address(urlsplit(capture).hostname)
    if ip.version != 4 or not ip.is_private or ip.is_loopback or ip.is_link_local:
        raise ValueError("Enter the camera's private LAN IPv4 address")
    return f"http://{ip}:82"


def request(base, key, path, *, method="GET", limit=5_000_000):
    if not key or key == "CHANGE_THIS_LOCAL_KEY":
        raise ValueError("Enter the private camera archive key")
    req = Request(base + path, method=method, headers={"X-Camera-Key": key})
    with OPENER.open(req, timeout=8) as response:
        data = response.read(limit + 1)
        if response.status != 200:
            raise ValueError("Camera did not acknowledge the request")
        if path.startswith("/photo?") and response.headers.get_content_type() != "image/jpeg":
            raise ValueError("Camera did not return a JPEG")
    if len(data) > limit:
        raise ValueError("Camera response is too large")
    return data


def arm_timer(address, key, duration=120, interval=10):
    if not (10 <= duration <= 300 and 1 <= interval <= 10):
        raise ValueError("Timer must use 10–300 seconds and 1–10 seconds between photos")
    return request(archive_base(address), key,
                   "/arm?" + urlencode({"duration": duration, "interval": interval}),
                   method="POST", limit=1024)


def sync_photos(address, key, destination, on_saved=None):
    """Stop capture and ACK each JPEG only after a validated local copy exists."""
    base = archive_base(address)
    if request(base, key, "/storage", limit=100).strip() != b"PSRAM_VOLATILE":
        raise ValueError("This camera is not running the PSRAM archive firmware")
    request(base, key, "/stop", method="POST", limit=1024)
    names = request(base, key, "/files", limit=12000).decode("ascii").splitlines()
    if len(names) > 100 or len(names) != len(set(names)) or any(not NAME.fullmatch(n) for n in names):
        raise ValueError("Invalid image list from camera")
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    saved = []
    for name in names:
        data = request(base, key, "/photo?" + urlencode({"name": name}))
        if not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
            raise ValueError("Incomplete JPEG from camera: " + name)
        with Image.open(io.BytesIO(data)) as image:
            image.verify()
        path = destination / name
        if path.exists() and path.read_bytes() != data:
            path = destination / f"{path.stem}_{hashlib.sha256(data).hexdigest()[:16]}.jpg"
        if path.exists() and path.read_bytes() != data:
            raise ValueError("Local photo filename collision: " + str(path))
        if not path.exists():
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(dir=destination, suffix=".partial", delete=False) as file:
                    temporary = Path(file.name)
                    file.write(data)
                    file.flush()
                    os.fsync(file.fileno())
                temporary.replace(path)
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
        with Image.open(path) as image:
            image.verify()
        if on_saved is not None:
            on_saved(path)
        saved.append(path)
        request(base, key, "/ack?" + urlencode({"name": name}), method="POST", limit=1024)
    return saved
