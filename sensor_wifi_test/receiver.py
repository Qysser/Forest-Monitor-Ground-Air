"""Standalone S1 Wi-Fi bench receiver. This file cannot control a drone."""

import hmac
import json
import os
import re
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock

TOKEN = os.environ.get("S1_TEST_TOKEN", "")
EVENTS = {b"SENSOR=S1;EVENT=MOTION": "MOTION", b"SENSOR=S1;EVENT=CLEAR": "CLEAR"}
BOOT_ID = re.compile(r"[0-9a-fA-F]{1,8}\Z")
SEQUENCE = re.compile(r"[1-9][0-9]{0,9}\Z")
LOG = Path(__file__).with_name("events_test.jsonl")


class Receiver(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(self, address):
        super().__init__(address, Handler)
        self.lock = Lock()
        self.seen = set()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, status, body):
        data = body.encode("ascii")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=ascii")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if self.path != "/sensor":
            return self.reply(404, "NOT FOUND")
        if not hmac.compare_digest(self.headers.get("X-Sensor-Token", ""), TOKEN):
            return self.reply(403, "BAD TOKEN")
        boot = self.headers.get("X-Boot-ID", "")
        seq = self.headers.get("X-Sequence", "")
        if not BOOT_ID.fullmatch(boot) or not SEQUENCE.fullmatch(seq) or int(seq) > 0xFFFFFFFF:
            return self.reply(400, "BAD EVENT ID")
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self.reply(400, "BAD SIZE")
        if not 0 < length < 64:
            return self.reply(400, "BAD SIZE")
        event = EVENTS.get(self.rfile.read(length))
        if not event:
            return self.reply(400, "BAD EVENT")
        key = (boot.lower(), int(seq))
        with self.server.lock:
            if key not in self.server.seen:
                record = {"time": datetime.now().astimezone().isoformat(timespec="seconds"),
                          "sensor": "S1", "event": event, "source": "wifi_bench_test",
                          "remote_ip": self.client_address[0], "boot_id": key[0], "sequence": key[1]}
                try:
                    with LOG.open("a", encoding="utf-8") as output:
                        output.write(json.dumps(record) + "\n")
                except OSError:
                    return self.reply(500, "LOG FAILED")
                self.server.seen.add(key)
                print(f"{record['time']}  S1 {event}  from {record['remote_ip']}", flush=True)
            else:
                print(f"S1 duplicate ACK: {boot}:{seq}", flush=True)
        return self.reply(200, "ACK")


def main():
    if len(TOKEN) < 24 or TOKEN == "YOUR_PRIVATE_TEST_TOKEN":
        raise SystemExit("Set S1_TEST_TOKEN to a private random value (24+ characters) first.")
    with Receiver(("0.0.0.0", 8766)) as server:
        print("S1 bench receiver listening on TCP 8766; no flight commands.", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
