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


DIRECTORY = '/APM/scripts'
NAME = re.compile(r'FG_([0-9]{6})\.(jpg|json)\Z', re.ASCII | re.I)
MAX_IMAGE = 1_500_000
MAX_JSON = 16_384


class FTPError(RuntimeError):
    pass


class FTPClient:
    """Stop-and-wait MAVFTP client; transport callbacks are serviced by MAVLink owner."""
    def __init__(self, send, permitted, directory=DIRECTORY, on_recovery=None):
        self.send = send
        self.directory=directory
        self.permitted = permitted
        self.replies = queue.Queue(maxsize=32)
        self.seq = int(time.monotonic() * 1000) & 65535
        self.session = 0
        self.wire_sent = 0
        self.foreign_replies = 0
        self.last_foreign = ''
        self.reply_timeout = 2.5
        self.list_timeout = 4.0
        self.on_recovery = on_recovery

    def note_wire_send(self):
        self.wire_sent += 1

    def note_foreign_reply(self, message):
        self.foreign_replies += 1
        self.last_foreign = f'{message.get_srcSystem()}/{message.get_srcComponent()}'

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
        sent_before = self.wire_sent
        foreign_before = self.foreign_replies
        received = rejected = 0
        last_rejected = ''
        attempts = 4 if opcode == 3 else 3
        for attempt in range(attempts):
            if not self.permitted():
                raise FTPError('Aircraft armed or disconnected; photo sync stopped')
            self.send(packet.ljust(251, b'\0'))
            end = time.monotonic() + (self.list_timeout if opcode == 3 else self.reply_timeout)
            while time.monotonic() < end:
                if not self.permitted():
                    raise FTPError('Aircraft armed or disconnected; photo sync stopped')
                try:
                    raw = self.replies.get(timeout=min(.2, max(.001, end-time.monotonic())))
                except queue.Empty:
                    continue
                received += 1
                if len(raw) < 12:
                    rejected += 1
                    last_rejected = f'short reply ({len(raw)} bytes)'
                    continue
                number, response_sid, response_op, count, req_op, _, _, reply_offset = struct.unpack_from('<HBBBBBBI', raw)
                if number != (seq + 1) & 65535 or req_op != opcode or response_op not in (128, 129):
                    rejected += 1
                    last_rejected = f'seq={number}, req={req_op}, op={response_op}'
                    continue
                if count > 239 or len(raw) < 12 + count:
                    raise FTPError('Malformed FTP reply')
                body = raw[12:12+count]
                if response_op == 129:
                    return response_sid, None, body[0] if body else -1, reply_offset
                return response_sid, body, 0, reply_offset
        detail = (f'FTP op={opcode} path={self.directory} offset={offset} seq={seq}; '
                  f'wire sent={self.wire_sent-sent_before}, received={received}, rejected={rejected}, '
                  f'foreign={self.foreign_replies-foreign_before}')
        if last_rejected:
            detail += f'; last rejected {last_rejected}'
        if self.foreign_replies != foreign_before:
            detail += f'; foreign source={self.last_foreign}'
        raise FTPError(f'No FTP reply after {attempt+1} attempts ({detail})')

    def listing(self):
        entries = {}
        offset = 0
        for _ in range(10000):
            _, body, error, _ = self.request(3, self.directory.encode('ascii'), offset=offset)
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
                    if NAME.fullmatch(filename) or filename.lower() == 'fg_camera_sd.lua':
                        entries[filename] = int(size)
                except (ValueError, UnicodeDecodeError):
                    continue
            offset += len(names)
        raise FTPError('Directory listing exceeds page limit')

    def _reset_read_session(self, session, reason):
        """ArduCopter 4.6.2 closes an open file only for a matching session ID."""
        _, body, error, _ = self.request(2, session=session)
        if error or body != b'':
            raise FTPError(f'FTP session reset failed: {error}; {reason}')
        self.session = 0
        if self.on_recovery is not None:
            self.on_recovery(f'FTP session {session} reset: {reason}')

    def _close_read_session(self):
        session = self.session
        try:
            _, body, error, _ = self.request(1, session=session)
            if error or body != b'':
                raise FTPError(f'TerminateSession failed: {error}')
        except FTPError as exc:
            # Do not send cleanup packets if armed or no longer connected.
            if not self.permitted():
                raise
            self._reset_read_session(session, str(exc))

    def download(self, name, expected_size, max_size, progress=None):
        if not (NAME.fullmatch(name) or name.lower() == 'fg_camera_sd.lua') or not 0 < expected_size <= max_size:
            raise FTPError('Invalid remote photo or size')
        remote = (self.directory + '/' + name).encode('ascii')
        sid, body, error, _ = self.request(4, remote, session=0)
        if error == 1:
            # Copter 4.6.2's OpenFileRO returns Fail (1) when a file is still
            # open. Directory listing replies can keep that session alive.
            # Reset matching session 0, then issue exactly one fresh open.
            self._reset_read_session(0, f'OpenFileRO rejected for {name} (1)')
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
                if progress:
                    progress(len(output), length)
            return bytes(output)
        finally:
            try:
                self._close_read_session()
            finally:
                self.session = 0


def verified_pair(jpg, metadata, sequence):
    if len(jpg) < 4 or len(jpg) > MAX_IMAGE or not jpg.startswith(b'\xff\xd8') or not jpg.endswith(b'\xff\xd9'):
        raise FTPError('Invalid JPEG markers or size')
    if not 0 < len(metadata) <= MAX_JSON:
        raise FTPError('Invalid JSON size')
    info = json.loads(metadata)
    if (not isinstance(info, dict) or info.get('schema') != 'forestguard.camera.v1' or info.get('complete') is not True
            or info.get('capture_sequence') != sequence or info.get('image') != f'FG_{sequence:06d}.jpg'
            or info.get('bytes') != len(jpg) or info.get('adler32') != zlib.adler32(jpg) & 0xffffffff):
        raise FTPError('Camera metadata does not match JPEG')
    import io
    with Image.open(io.BytesIO(jpg)) as frame:
        if frame.format != 'JPEG' or frame.width * frame.height > 12_000_000:
            raise FTPError('Invalid JPEG dimensions or format')
        frame.load()
        if 'width_px' in info or 'height_px' in info:
            if (info.get('width_px'),info.get('height_px')) != frame.size:
                raise FTPError('JPEG dimensions disagree with JSON')
    return info


def check_camera_script(client, entries):
    """Require an exact known bridge; flight dispatch requires the arrival version."""
    name = next((n for n in entries if n.lower() == 'fg_camera_sd.lua'), None)
    if name:
        script = client.download(name, entries[name], 32768)
        normalized = script.replace(b'\r\n', b'\n').strip()
        digest=hashlib.sha256(normalized).hexdigest()
        if digest in ('406fb4a4141f16e7b82fb9ced3e12173e42c3035fbaac03a4ecc9fa89191b54e', 'ee998ae7cd3b7eac57bbd1601d6da2a8337ccfa3b33ac20ff4d099f949a3359a', '4c97e192eeecbc5d2ad7d96cf3a4a66da3a6fa1a894aa6020da35c109a7d3fb0'):return 'flight'
        if digest == '196313533fad821cade0e80151aa303806eeb6478239030dd365a790a1b5a695':return 'bench'
    raise FTPError('DYN2 Lua version not confirmed. No trigger sent. Archive download is still available.')


def next_sequence(entries, destination, current):
    ids = [int(m[1]) for n in entries if (m := NAME.fullmatch(n))]
    ids.extend(int(m[1]) for f in Path(destination).glob('FG_*')
               if (m := re.match(r'FG_([0-9]{6})[_.]', f.name)))
    if not 0 <= current < 999999 or int(current) != current or max(ids, default=0) >= 999999:
        raise FTPError('Cannot allocate a fresh SCR_USER1 photo ID')
    return max([int(current), *ids]) + 1


def sync_pairs(client, destination, on_saved=None, max_pairs=2300, *,
               on_status=None, on_issue=None, only=None):
    """Verify whole pairs before publishing. Report gaps without assuming capture failure."""
    destination = Path(destination)
    entries = client.listing()
    names = {n.lower(): n for n in entries if NAME.fullmatch(n)}
    ids = sorted({int(n[3:9]) for n in names})[-max_pairs:] if only is None else [only]
    previous = None
    imported = []
    for index, sequence in enumerate(ids, 1):
        if on_issue and previous is not None and sequence > previous + 1:
            gap = str(previous + 1) if sequence == previous + 2 else f'{previous+1}-{sequence-1}'
            on_issue(f'ID {gap}: absent from SD listing')
        previous = sequence
        stem = f'FG_{sequence:06d}'
        jpg_name, json_name = stem+'.jpg', stem+'.json'
        remote_jpg, remote_json = names.get(jpg_name.lower()), names.get(json_name.lower())
        if not remote_jpg or not remote_json:
            reason = 'missing JSON' if remote_jpg else ('missing JPG' if remote_json else 'absent from SD listing')
            if on_issue:
                on_issue(f'{stem}: {reason}')
            continue
        label = f'[{index}/{len(ids)}] {stem}'
        if on_status:
            on_status(label + ' checking metadata')
        jpg_path, json_path = destination/jpg_name, destination/json_name
        if not (0 < entries[remote_json] <= MAX_JSON and 0 < entries[remote_jpg] <= MAX_IMAGE):
            if not on_issue:
                raise FTPError('Invalid remote photo or size')
            on_issue(f'{stem}: invalid file size')
            continue
        metadata = client.download(remote_json, entries[remote_json], MAX_JSON)
        try:
            info = json.loads(metadata)
            if not isinstance(info, dict):
                raise ValueError('invalid JSON object')
            if info.get('complete') is not True:
                if on_issue:
                    on_issue(f'{stem}: JSON not marked complete')
                continue
            if info.get('bytes') != entries[remote_jpg]:
                raise FTPError('JPG size differs from JSON')
            if jpg_path.exists() and json_path.exists() and json_path.read_bytes() == metadata:
                verified_pair(jpg_path.read_bytes(), metadata, sequence)
                continue
        except (ValueError, FTPError, OSError, Image.DecompressionBombError) as exc:
            if not on_issue:
                raise
            on_issue(f'{stem}: {exc}')
            continue

        def progress(done, total):
            if on_status:
                on_status(f'{label} downloading {done*100//total}% ({done}/{total} B)')

        jpg = client.download(remote_jpg, entries[remote_jpg], MAX_IMAGE, progress=progress)
        try:
            verified_pair(jpg, metadata, sequence)
        except (ValueError, FTPError, OSError, Image.DecompressionBombError) as exc:
            if not on_issue:
                raise
            on_issue(f'{stem}: {exc}')
            continue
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
            if on_status:
                on_status(label + ' verified, importing')
            on_saved(jpg_path, info)
    return imported
