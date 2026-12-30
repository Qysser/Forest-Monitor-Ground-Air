import io
import json
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

from PIL import Image

try:
    from .micoair_photos import FTPClient, FTPError, sync_pairs, verified_pair
except ImportError:
    from micoair_photos import FTPClient, FTPError, sync_pairs, verified_pair


class MockMAVFTP:
    def __init__(self, files):
        self.files = files
        self.active = None
        self.client = FTPClient(self.send, lambda: True)
        self.requests = []
        self.reset_error = 0
        self.terminate_error = 0
        self.force_open_error = 0
        self.recoveries = []
        self.client.on_recovery = self.recoveries.append

    def send(self, raw):
        seq, sid, opcode, count, _, _, _, offset = struct.unpack_from('<HBBBBBBI', raw)
        self.requests.append(opcode)
        if opcode == 3:
            records = [f'F{k}\t{len(v)}'.encode() for k,v in sorted(self.files.items())]
            if offset >= len(records):
                payload, kind = b'\x06', 129
            else:
                payload, kind = b'\0'.join(records[offset:offset+2])+b'\0', 128
        elif opcode == 4:
            if self.force_open_error or self.active is not None:
                payload, kind = bytes([self.force_open_error or 1]), 129
            else:
                self.active = self.files[raw[12:12+count].decode().split('/')[-1]]
                payload, kind = struct.pack('<I', len(self.active)), 128
        elif opcode == 5:
            payload, kind = self.active[offset:offset+count], 128
        elif opcode == 1:
            if self.terminate_error:
                payload, kind = bytes([self.terminate_error]), 129
            else:
                self.active = None
                payload, kind = b'', 128
        elif opcode == 2:
            if self.reset_error:
                payload, kind = bytes([self.reset_error]), 129
            else:
                self.active = None
                payload, kind = b'', 128
        reply = struct.pack('<HBBBBBBI', (seq+1)&65535, sid, kind, len(payload), opcode, 0, 0, offset)+payload
        self.client.receive(type('Reply', (), {'payload':reply})())


def pair():
    raw=io.BytesIO()
    Image.new('RGB',(16,16),(50,100,150)).save(raw,format='JPEG')
    jpg=raw.getvalue()
    info={'schema':'forestguard.camera.v1','complete':True,'capture_sequence':7,
          'image':'FG_000007.jpg','bytes':len(jpg),'adler32':zlib.adler32(jpg)&0xffffffff}
    return jpg,json.dumps(info).encode()


class PhotoTests(unittest.TestCase):
    def test_arrival_candidate_exact_fingerprint(self):
        from forestguard import check_camera_script as inline_check, FTPError as InlineFTPError
        from micoair_photos import check_camera_script
        here=Path(__file__).resolve().parent
        candidates=[here/'firmware'/'fg_camera_sd.lua',
                    here.parent.parent/'firmware'/'camera-dyn2-flight'/'fg_camera_sd.lua']
        path=next((p for p in candidates if p.is_file()),None)
        self.assertIsNotNone(path, "New Lua fixture must exist")
        script=path.read_bytes()
        for check, error in ((inline_check,InlineFTPError),(check_camera_script,FTPError)):
            for data in (script,script.replace(b'\n',b'\r\n')):
                remote=MockMAVFTP({'fg_camera_sd.lua':data})
                self.assertEqual(check(remote.client,{'fg_camera_sd.lua':len(data)}),'flight')
            altered=script+b'\n-- unrecognized edit\n'
            remote=MockMAVFTP({'fg_camera_sd.lua':altered})
            with self.assertRaises(error):
                check(remote.client,{'fg_camera_sd.lua':len(altered)})

    def test_open_error_one_stale_file_recovery(self):
        remote=MockMAVFTP({'FG_000007.json':b'{}'})
        remote.active=b'stale terminated application read'
        self.assertEqual(remote.client.download('FG_000007.json',2,100),b'{}')
        self.assertEqual(remote.requests,[4,2,4,5,1])
        self.assertEqual(len(remote.recoveries),1)
        self.assertIsNone(remote.active)

    def test_open_error_one_reset_refused_stops(self):
        remote=MockMAVFTP({'FG_000007.json':b'{}'})
        remote.active=b'stale'
        remote.reset_error=1
        with self.assertRaisesRegex(FTPError,'session reset failed'):
            remote.client.download('FG_000007.json',2,100)
        self.assertEqual(remote.requests,[4,2])
        self.assertEqual(remote.active,b'stale')

    def test_persistent_open_error_one_retries_once_only(self):
        remote=MockMAVFTP({'FG_000007.json':b'{}'})
        remote.force_open_error=1
        with self.assertRaisesRegex(FTPError,'Opening FG_000007.json failed: 1'):
            remote.client.download('FG_000007.json',2,100)
        self.assertEqual(remote.requests,[4,2,4])

    def test_terminate_nak_resets_instead_of_leaking_session(self):
        remote=MockMAVFTP({'FG_000007.json':b'{}'})
        remote.terminate_error=1
        self.assertEqual(remote.client.download('FG_000007.json',2,100),b'{}')
        self.assertEqual(remote.requests,[4,5,1,2])
        self.assertIsNone(remote.active)
        self.assertEqual(len(remote.recoveries),1)

    def test_other_open_error_does_not_reset(self):
        remote=MockMAVFTP({'FG_000007.json':b'{}'})
        remote.force_open_error=10
        with self.assertRaisesRegex(FTPError,'Opening FG_000007.json failed: 10'):
            remote.client.download('FG_000007.json',2,100)
        self.assertEqual(remote.requests,[4])

    def test_no_session_reset_if_aircraft_armed_or_link_lost(self):
        remote=MockMAVFTP({'FG_000007.json':b'{}'})
        remote.active=b'stale'
        remote.client.permitted=lambda:False
        with self.assertRaisesRegex(FTPError,'armed or disconnected'):
            remote.client.download('FG_000007.json',2,100)
        self.assertEqual(remote.requests,[])

    def test_absolute_sd_path_and_retry(self):
        requests = []
        def send(raw):
            client.note_wire_send()
            requests.append(raw)
            seq, sid, op, count, _, _, _, offset = struct.unpack_from('<HBBBBBBI', raw)
            self.assertEqual(raw[12:12+count], b'/APM/scripts')
            if len(requests) == 1:
                return
            body = b'\x06'
            reply = struct.pack('<HBBBBBBI', (seq+1)&65535, sid, 129, len(body), op, 0, 0, offset)+body
            client.receive(type('Reply', (), {'payload':reply})())
        client = FTPClient(send, lambda: True)
        client.list_timeout = .01
        self.assertEqual(client.listing(), {})
        self.assertEqual(len(requests), 2)
        self.assertEqual(requests[0], requests[1])

    def test_timeout_diagnostics_distinguish_rejected_replies(self):
        def send(raw):
            client.note_wire_send()
            seq, sid, op, count, _, _, _, offset = struct.unpack_from('<HBBBBBBI', raw)
            reply = struct.pack('<HBBBBBBI', (seq+2)&65535, sid, 128, 0, op, 0, 0, offset)
            client.receive(type('Reply', (), {'payload':reply})())
        client = FTPClient(send, lambda: True)
        client.list_timeout = .01
        with self.assertRaisesRegex(FTPError, r'wire sent=4, received=4, rejected=4'):
            client.listing()

    def test_timeout_diagnostics_distinguish_no_replies(self):
        client = FTPClient(lambda raw: client.note_wire_send(), lambda: True)
        client.list_timeout = .01
        with self.assertRaisesRegex(FTPError, r'wire sent=4, received=0, rejected=0'):
            client.listing()

    def test_roundtrip_idempotent_and_no_remote_deletion(self):
        jpg,meta=pair()
        remote=MockMAVFTP({'FG_000007.jpg':jpg,'FG_000007.json':meta,'other':b'ignored'})
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(len(sync_pairs(remote.client,root)),1)
            self.assertEqual(Path(root,'FG_000007.jpg').read_bytes(),jpg)
            self.assertEqual(sync_pairs(remote.client,root),[])
            self.assertEqual(set(remote.requests),{1,3,4,5})

    def test_mismatch_refused_without_presenting_photo(self):
        jpg,meta=pair()
        with self.assertRaises(FTPError):
            verified_pair(jpg[:-3]+b'bad',meta,7)
        bad=MockMAVFTP({'FG_000007.jpg':jpg[:-3]+b'bad','FG_000007.json':meta})
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(FTPError):sync_pairs(bad.client,root)
            self.assertFalse(Path(root,'FG_000007.json').exists())

    def test_rotated_remote_slot_preserves_earlier_local_copy(self):
        jpg,meta=pair()
        remote=MockMAVFTP({'FG_000007.jpg':jpg,'FG_000007.json':meta})
        with tempfile.TemporaryDirectory() as root:
            sync_pairs(remote.client,root)
            original=Path(root,'FG_000007.jpg').read_bytes()
            buf=io.BytesIO()
            Image.new('RGB',(16,16),(200,20,50)).save(buf,format='JPEG')
            new_jpg=buf.getvalue()
            info=json.loads(meta);info['bytes']=len(new_jpg);info['adler32']=zlib.adler32(new_jpg)&0xffffffff
            remote.files['FG_000007.jpg']=new_jpg
            remote.files['FG_000007.json']=json.dumps(info).encode()
            changed=sync_pairs(remote.client,root)
            self.assertEqual(len(changed),1)
            self.assertEqual(Path(root,'FG_000007.jpg').read_bytes(),original)
            self.assertEqual(changed[0]['name'],'FG_000007.jpg')
            self.assertEqual(len(list(Path(root).glob('FG_000007*.jpg'))),2)


    def test_sparse_archive_bad_pair_does_not_block_good_pair(self):
        jpg,meta=pair()
        remote=MockMAVFTP({'FG_000003.json':meta,'FG_000004.JPG':jpg,
                           'FG_000006.jpg':jpg,'FG_000006.json':b'{',
                           'FG_000007.JPG':jpg,'FG_000007.JSON':meta})
        notices,status=[],[]
        with tempfile.TemporaryDirectory() as root:
            saved=sync_pairs(remote.client,root,on_issue=notices.append,on_status=status.append)
            self.assertEqual([x['name'] for x in saved],['FG_000007.jpg'])
            self.assertTrue(any('100%' in msg for msg in status))
            self.assertEqual(len(notices),4)
            self.assertIn('missing JPG',notices[0])
            self.assertIn('missing JSON',notices[1])
            self.assertIn('ID 5: absent',notices[2])
            self.assertIn('FG_000006',notices[3])

if __name__=='__main__':unittest.main()
