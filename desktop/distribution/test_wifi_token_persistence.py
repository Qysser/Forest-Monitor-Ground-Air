"""Credential persistence independent of listener; Windows encryption mocked."""
import json,re,tempfile,unittest
from pathlib import Path
from unittest.mock import patch,Mock
from urllib.request import urlopen,Request
from test_micoair_integration import State
from forestguard import serve

def simulated_dpapi(data,protect):
    return b'enc:'+data[::-1] if protect else data[4:][::-1]

class WifiToken(unittest.TestCase):
    def test_api_save_without_listener_restart_and_port_failure(self):
        with tempfile.TemporaryDirectory() as root:
            a=State(Path(root));self.addCleanup(a.shutdown)
            server=serve(a)
            try:
                base=f'http://127.0.0.1:{server.server_port}'
                with urlopen(base) as r:token=re.search(r"const apiToken='([^']+)'",r.read().decode()).group(1)
                def post(path,data):
                    req=Request(base+'/api/'+path,data=json.dumps(data).encode(),headers={'X-FG-Token':token,'Content-Type':'application/json'})
                    with urlopen(req) as r:return json.loads(r.read())
                secret='test-credential-0123456789-abc'
                with patch('forestguard._camera_key_dpapi',side_effect=simulated_dpapi):
                    with patch('forestguard.ThreadingHTTPServer',side_effect=OSError('port already used')):
                        self.assertTrue(post('wifi/token',{'token':secret})['saved'])
                        self.assertIsNone(a.wireless)
                        with self.assertRaises(OSError):a.start_wifi()
                    self.assertTrue(a.wifi_token_saved())
                    b=State(Path(root))
                    try:
                        self.assertEqual(b.load_wifi_token(),secret)
                        self.assertNotIn(secret,a.wifi_token_path().read_bytes().decode())
                        self.assertNotIn(secret,json.dumps(a.settings))
                        self.assertNotIn(secret,json.dumps(a.rows('SELECT * FROM app_events')))
                    finally:b.shutdown()
            finally:server.shutdown();server.server_close();a.shutdown()

    def test_windows_store_and_legacy_migration_replacement_forgetting(self):
        with tempfile.TemporaryDirectory() as root:
            app=State(Path(root)/'app');self.addCleanup(app.shutdown)
            system=Path(root)/'profile'/'ForestGuard'/'credentials'/'sensor_wifi_token.dpapi'
            old='test-previous-secret-0123456789';new='test-replacement-secret-0123456'
            with patch('forestguard._camera_key_dpapi',side_effect=simulated_dpapi):
                app.save_wifi_token(old)
                with patch.object(app,'wifi_token_path',return_value=system):
                    self.assertTrue(app.wifi_token_saved())
                    self.assertEqual(app.load_wifi_token(),old)
                    self.assertTrue(system.exists())
                    app.save_wifi_token(new)
                    self.assertEqual(app.load_wifi_token(),new)
                    self.assertEqual(simulated_dpapi(app.legacy_wifi_token_path().read_bytes(),False).decode(),new)
                    app.forget_wifi_token()
                    self.assertFalse(app.wifi_token_saved())
                    self.assertFalse(system.exists())
                    self.assertFalse(app.legacy_wifi_token_path().exists())

    def test_active_listener_prevents_replacing_credential(self):
        with tempfile.TemporaryDirectory() as root:
            app=State(Path(root));self.addCleanup(app.shutdown)
            with patch('forestguard._camera_key_dpapi',side_effect=simulated_dpapi):
                app.save_wifi_token('test-original-secret-0123456789')
                app.wireless=(Mock(),Mock())
                try:
                    with self.assertRaises(ValueError):app.save_wifi_token('test-replacement-0123456789')
                    with self.assertRaises(ValueError):app.forget_wifi_token()
                finally:app.wireless=None
                self.assertEqual(app.load_wifi_token(),'test-original-secret-0123456789')

if __name__=='__main__':unittest.main()
