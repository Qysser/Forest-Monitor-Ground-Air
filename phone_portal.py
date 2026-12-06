"""Opt-in LAN page for registering sensors and viewing operator notifications."""

import html
import json
import mimetypes
import secrets
import socket
import threading
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


def local_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 80))
            return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"


class PhonePortal:
    def __init__(self, registry, on_update, can_edit, media_dir, on_media=None, port=8765):
        self.registry, self.on_update, self.can_edit = registry, on_update, can_edit
        self.media_dir = Path(media_dir)
        self.on_media = on_media
        self.port = port
        self.token = secrets.token_urlsafe(24)
        self.alerts = []
        self.lock = threading.Lock()
        self.server = None

    def publish(self, kind, message, sensor="S1", media=None):
        item = {"time": datetime.now().astimezone().isoformat(timespec="seconds"),
                "kind": kind, "message": message, "sensor": sensor,
                "media": media or []}
        with self.lock:
            self.alerts.append(item)
            self.alerts = self.alerts[-50:]
        return item

    def start(self):
        portal = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def authorised(self):
                supplied = parse_qs(urlsplit(self.path).query).get("token", [""])[0]
                return secrets.compare_digest(supplied, portal.token)

            def reply(self, status, body, content_type="text/plain; charset=utf-8"):
                body = body.encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if not self.authorised():
                    return self.reply(403, "Invalid access link")
                path = urlsplit(self.path).path
                if path == "/events":
                    with portal.lock:
                        alerts = list(portal.alerts[-20:])
                    return self.reply(200, json.dumps(alerts), "application/json; charset=utf-8")
                if path.startswith("/media/"):
                    name = path.removeprefix("/media/")
                    if not name or Path(name).name != name or Path(name).suffix.lower() not in (".jpg", ".jpeg", ".png", ".mp4"):
                        return self.reply(404, "Not found")
                    media = portal.media_dir / name
                    if not media.is_file():
                        return self.reply(404, "Not found")
                    self.send_response(200)
                    self.send_header("Content-Type", mimetypes.guess_type(name)[0] or "application/octet-stream")
                    self.send_header("Content-Length", str(media.stat().st_size))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    with media.open("rb") as source:
                        while block := source.read(65536):
                            self.wfile.write(block)
                    return
                if path != "/":
                    return self.reply(404, "Not found")
                rows = []
                for sensor_id, item in sorted(portal.registry.all().items()):
                    rows.append("<tr><td>%s</td><td>%.7f, %.7f</td><td>%s</td></tr>" % (
                        html.escape(sensor_id), item["latitude"], item["longitude"],
                        html.escape(item["source"])))
                page = """<!doctype html><meta name=viewport content="width=device-width,initial-scale=1">
<title>Forest Monitor Sensors</title><style>
body{font:16px system-ui;max-width:640px;margin:auto;padding:18px;background:#102033;color:#fff}
input,button{font:inherit;padding:12px;margin:6px 0;box-sizing:border-box;width:100%%}
button{background:#238de0;color:white;border:0;border-radius:6px}
table{width:100%%;border-collapse:collapse;font-size:14px}td{padding:9px;border-bottom:1px solid #53677b}
.alert{padding:10px;margin:8px 0;border-radius:6px;background:#235278}
.fire{background:#9e1d26}.muted{color:#b9c9d4;font-size:14px}
</style><h1>Forest Monitor</h1><p>Register the location while standing beside the sensor.
Check the position on a map before enabling any flight.</p>
<table><tr><th>Sensor</th><th>Location</th><th>Source</th></tr>%s</table>
<h2>Add or update sensor</h2><form method=post action="/save?token=%s">
<label>ID<input name=id value=S1 required pattern="S[1-9][0-9]{0,2}"></label>
<label>Latitude<input name=lat type=number step=any required></label>
<label>Longitude<input name=lon type=number step=any required></label>
<button type=button onclick="locate()">Use phone location</button>
<button type=submit>Save location</button></form>
<p id=geo class=muted>Phone location requires HTTPS in most browsers. If unavailable, copy coordinates from your map app.</p>
<h2>Add inspection media</h2><input id=media type=file accept="image/jpeg,image/png,video/mp4">
<button type=button onclick="upload()">Upload photo or video</button><p id=uploadstatus class=muted>Photos up to 20 MB; MP4 up to 100 MB.</p>
<h2>Notifications</h2><div id=alerts class=muted>Waiting for events...</div>
<script>
const token=%s;
async function upload(){let f=document.getElementById('media').files[0];if(!f)return;
 let s=document.getElementById('uploadstatus');s.textContent='Uploading...';
 try{let r=await fetch('/upload?token='+encodeURIComponent(token),{method:'POST',headers:{'Content-Type':f.type},body:f});
 s.textContent=r.ok?'Saved. Check the alert feed for the result.':'Upload failed: '+await r.text();update()}
 catch(e){s.textContent='Connection unavailable'}}
function locate(){if(!navigator.geolocation){geo.textContent='Location unavailable; enter map coordinates.';return}
 navigator.geolocation.getCurrentPosition(p=>{document.querySelector('[name=lat]').value=p.coords.latitude.toFixed(7);
 document.querySelector('[name=lon]').value=p.coords.longitude.toFixed(7);
 geo.textContent='Phone accuracy: '+Math.round(p.coords.accuracy)+' m. Check before saving.'},
 e=>geo.textContent='Location unavailable: '+e.message+'; enter map coordinates.',{enableHighAccuracy:true,timeout:15000})}
async function update(){try{let r=await fetch('/events?token='+encodeURIComponent(token));let a=await r.json();
alerts.replaceChildren(...a.reverse().map(x=>{let d=document.createElement('div');d.className='alert '+(x.kind==='possible_fire'?'fire':'');
d.textContent=x.time+' · '+x.sensor+' · '+x.message;
for(let name of x.media){let a=document.createElement('a');a.textContent=' View '+name;
a.href='/media/'+encodeURIComponent(name)+'?token='+encodeURIComponent(token);a.style.color='#fff';a.style.display='block';d.append(a)}
return d}))}catch(e){alerts.textContent='Connection unavailable'}}
update();setInterval(update,3000);
</script>""" % ("".join(rows), html.escape(portal.token, quote=True), json.dumps(portal.token))
                self.reply(200, page, "text/html; charset=utf-8")

            def do_POST(self):
                if not self.authorised():
                    return self.reply(403, "Invalid access link")
                if urlsplit(self.path).path == "/upload":
                    media_type = self.headers.get("Content-Type", "").split(";",1)[0].lower()
                    suffix = {"image/jpeg":".jpg", "image/png":".png", "video/mp4":".mp4"}.get(media_type)
                    try:
                        size = int(self.headers.get("Content-Length", "0"))
                    except ValueError:
                        return self.reply(400, "Invalid size")
                    limit = 100_000_000 if media_type == "video/mp4" else 20_000_000
                    if not suffix or not 0 < size <= limit:
                        return self.reply(400, "Unsupported media or size")
                    portal.media_dir.mkdir(parents=True, exist_ok=True)
                    target = portal.media_dir / (uuid.uuid4().hex + suffix)
                    remaining = size
                    try:
                        with target.open("wb") as output:
                            while remaining:
                                block = self.rfile.read(min(65536, remaining))
                                if not block:raise ConnectionError("Upload interrupted")
                                output.write(block)
                                remaining -= len(block)
                    except (OSError, ConnectionError):
                        target.unlink(missing_ok=True)
                        return self.reply(400, "Upload interrupted")
                    if portal.on_media:portal.on_media(target,media_type)
                    return self.reply(201, json.dumps({"file":target.name}), "application/json; charset=utf-8")
                if urlsplit(self.path).path != "/save":
                    return self.reply(404, "Not found")
                if not portal.can_edit():
                    return self.reply(409, "Locations cannot change while the aircraft is active")
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                    if not 0 < size < 4096:
                        raise ValueError("Invalid form size")
                    form = parse_qs(self.rfile.read(size).decode("utf-8"), strict_parsing=True)
                    sensor_id = form["id"][0].strip().upper()
                    item = portal.registry.set(sensor_id, form["lat"][0], form["lon"][0])
                    portal.on_update(sensor_id, item)
                except (KeyError, ValueError, UnicodeError) as exc:
                    return self.reply(400, str(exc))
                self.send_response(303)
                self.send_header("Location", "/?token=" + portal.token)
                self.end_headers()

        self.server = ThreadingHTTPServer(("0.0.0.0", self.port), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return "http://%s:%d/?token=%s" % (local_ip(), self.server.server_address[1], self.token)

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
