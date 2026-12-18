"""Download verified camera captures from ArduPilot SD over the existing MAVLink link.

The caller owns the serial port. Feed FTP replies to ``receive`` and send queued
requests on that same owner thread; the transfer worker never reads the port.
"""
import json
import hashlib
import os
import queue
import re
import struct
import threading
import time
import zlib
from pathlib import Path

from PIL import Image


DIRECTORY = 'APM/scripts'
NAME = re.compile(r'FG_(\d{6})\.(jpg|json)\Z')
MAX_IMAGE = 1_500_000
MAX_JSON = 16_384


class FTPError(RuntimeError):
    pass


class FTPClient:
    """Stop-and-wait MAVFTP client; transport callbacks are serviced by MAVLink owner."""
    def __init__(self, send, permitted):
        self.send = send
        self.permitted = permitted
        self.replies = queue.Queue(maxsize=32)
        self.seq = int(time.monotonic() * 1000) & 65535
        self.session = 0

    def receive(self, message):
        try:
            self.replies.put_nowait(bytes(message.payload))
        except queue.Full:
            pass

    def request(self, opcode, data=b'', offset=0, size=None, session=None):
        if not self.permitted():
            raise FTPError('Aircraft armed or disconnected; photo sync stopped')
        if len(data) > 239 or (size is not None and not 0 <= size <= 239):
            raise ValueError('Invalid FTP payload')
        self.seq = (self.seq + 2) & 65535
        seq = self.seq
        sid = self.session if session is None else session
        packet = struct.pack('<HBBBBBBI', seq, sid, opcode,
                             len(data) if size is None else size, 0, 0, 0, offset) + data
        for attempt in range(3):
            self.send(packet.ljust(251, b'\0'))
            end = time.monotonic() + 2.5
            while time.monotonic() < end:
                if not self.permitted():
                    raise FTPError('Aircraft armed or disconnected; photo sync stopped')
                try:
                    raw = self.replies.get(timeout=min(.2, max(.001, end-time.monotonic())))
                except queue.Empty:
                    continue
                if len(raw) < 12:
                    continue
                number, response_sid, response_op, count, req_op, _, _, reply_offset = struct.unpack_from('<HBBBBBBI', raw)
                if number != (seq + 1) & 65535 or req_op != opcode or response_op not in (128, 129):
                    continue
                if count > 239 or len(raw) < 12 + count:
                    raise FTPError('Malformed FTP reply')
                body = raw[12:12+count]
                if response_op == 129:
                    return response_sid, None, body[0] if body else -1, reply_offset
                return response_sid, body, 0, reply_offset
        raise FTPError(f'No FTP reply for operation {opcode} after {attempt+1} attempts')

    def listing(self):
        entries = {}
        offset = 0
        for _ in range(10000):
            _, body, error, _ = self.request(3, DIRECTORY.encode('ascii'), offset=offset)
            if error == 6:  # EOF
                return entries
            if error or body is None:
                raise FTPError(f'Listing failed: {error}')
            names = [entry for entry in body.split(b'\0') if entry]
            if not names:
                raise FTPError('Empty directory page without EOF')
            for entry in names:
                if not entry.startswith(b'F'):
                    continue
                try:
                    filename, size = entry[1:].decode('ascii').split('\t', 1)
                    if NAME.fullmatch(filename):
                        entries[filename] = int(size)
                except (ValueError, UnicodeDecodeError):
                    continue
            offset += len(names)
        raise FTPError('Directory listing exceeds page limit')

    def download(self, name, expected_size, max_size):
        if not NAME.fullmatch(name) or not 0 < expected_size <= max_size:
            raise FTPError('Invalid remote photo or size')
        remote = (DIRECTORY + '/' + name).encode('ascii')
        sid, body, error, _ = self.request(4, remote, session=0)
        if error or body is None or len(body) != 4:
            raise FTPError(f'Opening {name} failed: {error}')
        length = struct.unpack('<I', body)[0]
        self.session = sid
        try:
            if length != expected_size:
                raise FTPError(f'{name} changed during listing')
            output = bytearray()
            while len(output) < length:
                pos = len(output)
                _, part, error, reply_offset = self.request(5, offset=pos, size=min(239, length-pos))
                if error or not part or reply_offset != pos or len(part) > length-pos:
                    raise FTPError(f'Incomplete {name} at byte {pos}: {error}')
                output.extend(part)
            return bytes(output)
        finally:
            try:
                self.request(1)
            finally:
                self.session = 0


def verified_pair(jpg, metadata, sequence):
    if len(jpg) < 4 or len(jpg) > MAX_IMAGE or not jpg.startswith(b'\xff\xd8') or not jpg.endswith(b'\xff\xd9'):
        raise FTPError('Invalid JPEG markers or size')
    if not 0 < len(metadata) <= MAX_JSON:
        raise FTPError('Invalid JSON size')
    info = json.loads(metadata)
    if (info.get('schema') != 'forestguard.camera.v1' or info.get('complete') is not True
            or info.get('capture_sequence') != sequence or info.get('image') != f'FG_{sequence:06d}.jpg'
            or info.get('bytes') != len(jpg) or info.get('adler32') != zlib.adler32(jpg) & 0xffffffff):
        raise FTPError('Camera metadata does not match JPEG')
    import io
    with Image.open(io.BytesIO(jpg)) as frame:
        frame.verify()
    return info


def sync_pairs(client, destination, on_saved=None, max_pairs=2300):
    """Import only completed pairs, atomically; never delete originals on the FC."""
    destination = Path(destination)
    entries = client.listing()
    ids = sorted({int(m.group(1)) for n in entries if (m := NAME.fullmatch(n)) and m.group(2) == 'json'})
    imported = []
    for sequence in ids[-max_pairs:]:
        stem = f'FG_{sequence:06d}'
        jpg_name, json_name = stem+'.jpg', stem+'.json'
        if jpg_name not in entries:
            continue
        jpg_path, json_path = destination/jpg_name, destination/json_name
        metadata = client.download(json_name, entries[json_name], MAX_JSON)
        info = json.loads(metadata)
        if info.get('complete') is not True:
            continue
        if jpg_path.exists() and json_path.exists() and json_path.read_bytes() == metadata:
            verified_pair(jpg_path.read_bytes(), metadata, sequence)
            continue
        jpg = client.download(jpg_name, entries[jpg_name], MAX_IMAGE)
        verified_pair(jpg, metadata, sequence)
        if jpg_path.exists() or json_path.exists():
            suffix=hashlib.sha256(jpg+metadata).hexdigest()[:16]
            jpg_path, json_path = destination/(stem+'_'+suffix+'.jpg'), destination/(stem+'_'+suffix+'.json')
            if jpg_path.exists() and json_path.exists():
                verified_pair(jpg_path.read_bytes(),json_path.read_bytes(),sequence)
                continue
        destination.mkdir(parents=True, exist_ok=True)
        # A partial transfer is never presented as a completed photo.
        for path, data in ((jpg_path, jpg), (json_path, metadata)):
            if path.exists() and path.read_bytes() != data:
                raise FTPError(f'Local collision: {path.name}')
            temporary = path.with_suffix(path.suffix+'.partial')
            with temporary.open('wb') as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        imported.append({'name': jpg_name, 'metadata': info})
        if on_saved:
            on_saved(jpg_path, info)
    return imported
