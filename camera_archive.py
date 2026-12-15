"""Bench candidate: arm offline camera timer and retrieve completed JPEGs over LAN."""
import io
import ipaddress
import hashlib
import re
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit, urlencode
from urllib.request import build_opener, ProxyHandler, HTTPRedirectHandler, Request

from PIL import Image

NAME = re.compile(r"FG_[0-9]{4}\.jpg\Z")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


OPENER = build_opener(ProxyHandler({}), NoRedirect())


def archive_base(camera_url):
    from camera_capture import normalize_camera_base
    u = urlsplit(normalize_camera_base(camera_url))
    host = ipaddress.ip_address(u.hostname)
    if host.version != 4 or not host.is_private or host.is_loopback or host.is_link_local:
        raise ValueError('Camera must have a private LAN IPv4 address')
    return f'http://{host}:82'


def request(base, key, path, *, method='GET', limit=5_000_000):
    if not key or key == 'CHANGE_THIS_LOCAL_KEY':
        raise ValueError('Set a private camera key in both camera firmware and laptop settings')
    req = Request(base + path, method=method, headers={'X-Camera-Key': key})
    with OPENER.open(req, timeout=5) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError('Camera response too large')
    return data


def arm_timer(camera_url, key, duration=180, interval=3):
    if not (10 <= duration <= 300 and 1 <= interval <= 10):
        raise ValueError('Invalid timer settings')
    return request(archive_base(camera_url), key,
                   '/arm?' + urlencode({'duration': duration, 'interval': interval}),
                   method='POST', limit=1024)


def sync_photos(camera_url, key, destination):
    base = archive_base(camera_url)
    # Older SD firmware has no /storage route. PSRAM images must be acknowledged
    # after durable, validated laptop storage or they occupy the camera until reset.
    try:
        volatile = request(base, key, '/storage', limit=100).strip() == b'PSRAM_VOLATILE'
    except HTTPError as exc:
        if exc.code != 404:
            raise
        volatile = False
    if volatile:
        request(base, key, '/stop', method='POST', limit=1024)
    names = request(base, key, '/files', limit=12000).decode('ascii').splitlines()
    if len(names) > 10000 or len(names) != len(set(names)) or any(not NAME.fullmatch(n) for n in names):
        raise ValueError('Invalid camera archive listing')
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    saved = []
    for name in names:
        path = destination / name
        if volatile or not path.exists():
            data = request(base, key, '/photo?' + urlencode({'name': name}))
            if len(data) < 4 or not data.startswith(b'\xff\xd8') or not data.endswith(b'\xff\xd9'):
                raise ValueError('Invalid JPEG from camera: ' + name)
            with Image.open(io.BytesIO(data)) as im:
                im.verify()
            if path.exists() and path.read_bytes() != data:
                # The ESP resets its in-memory sequence on every boot.
                path = destination / f'{path.stem}_{hashlib.sha256(data).hexdigest()[:16]}.jpg'
            if not path.exists():
                temporary = path.with_suffix('.partial')
                temporary.write_bytes(data)
                temporary.replace(path)
                saved.append(path)
        if volatile:
            # Also acknowledge a file saved before a previous network failure.
            existing = path.read_bytes()
            with Image.open(io.BytesIO(existing)) as im:
                im.verify()
            if path not in saved:
                saved.append(path)
            request(base, key, '/ack?' + urlencode({'name': name}), method='POST', limit=1024)
    return saved
