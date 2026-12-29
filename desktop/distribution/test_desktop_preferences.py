"""Regression coverage for 1.5.3 desktop settings (mock hardware, no flight)."""
import json
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.request import urlopen, Request
from test_micoair_integration import State
from forestguard import FieldMission, mission_distance_limit, serve

class Preferences(unittest.TestCase):
    def test_distance_bounds(self):
        for v in (1,100,5000):
            self.assertEqual(mission_distance_limit(v),v)
        for v in (0,-1,5001,float('nan'),float('inf'),True,None):
            with self.assertRaises(ValueError):mission_distance_limit(v)

    def test_settings_persist_without_dispatch(self):
        with tempfile.TemporaryDirectory() as root:
            a=State(Path(root));self.addCleanup(a.shutdown)
            d=a.save_mission_defaults(dict(altitude_m=18,resolution=5,chunk=384,count=12,scope='all',max_distance_m=5000))
            self.assertFalse(a.flight_enabled)
            self.assertEqual(d['max_distance_m'],5000)
            with self.assertRaises(ValueError):a.save_mission_defaults({'max_distance_m':5001})
            b=State(Path(root));self.addCleanup(b.shutdown)
            for k in ('altitude_m','resolution','chunk','count','scope','max_distance_m'):
                self.assertEqual(b.settings['mission_defaults'][k],d[k])
            self.assertFalse(b.flight_enabled)

    def test_credential_roundtrip_and_removal(self):
        with tempfile.TemporaryDirectory() as root:
            a=State(Path(root));self.addCleanup(a.shutdown)
            token='synthetic-test-secret-0123456789'
            # Mock DPAPI only; the real Windows API must be verified on Windows.
            with patch('forestguard._camera_key_dpapi',side_effect=lambda data,protect: b'protected:'+data[::-1] if protect else data[10:][::-1]):
                a.save_wifi_token(token)
                self.assertNotIn(token.encode(),a.wifi_token_path().read_bytes())
                b=State(Path(root));self.addCleanup(b.shutdown)
                self.assertEqual(b.load_wifi_token(),token)
                self.assertNotIn(token,json.dumps(b.settings))
                b.forget_wifi_token()
                self.assertFalse(b.wifi_token_path().exists())
                with self.assertRaises(ValueError):b.load_wifi_token()

    def test_actual_dispatch_checks_current_origin_and_configured_limit(self):
        o=Mock();o.armed=False;o.active=False;o.hb_at=o.gps_at=o.global_at=o.camera_ready_at=100
        o.gps=3;o.real_gps_ok=True;o.global_pos=(45.,21.);o.relative_alt=0
        o.parameters=dict(ARMING_CHECK=1,AUTO_OPTIONS=2,FS_GCS_ENABLE=1,FS_THR_ENABLE=1,RTL_ALT_FINAL=0,RALLY_TOTAL=0,SCR_ENABLE=1,SERIAL4_PROTOCOL=28,SERIAL4_BAUD=230)
        o.c.mode_mapping.return_value={'GUIDED':4,'AUTO':3,'RTL':6}
        f=FieldMission(o,SimpleNamespace())
        target=(45.002,21.)
        plan=dict(resolution=3,chunk=512,count=1,base=100,token=123)
        f.start(100,target=target,camera_plan=plan,max_distance_m=100)
        o.c.mav.mission_count_send.assert_not_called()
        f.start(100,target=target,camera_plan=plan,max_distance_m=5001)
        o.c.mav.mission_count_send.assert_not_called()
        f.start(100,target=target,camera_plan=plan,max_distance_m=500)
        o.c.mav.mission_count_send.assert_called_once()
        o.c.mav.command_long_send.assert_not_called()

    def test_ui_error_persisted_through_authenticated_endpoint(self):
        with tempfile.TemporaryDirectory() as root:
            a=State(Path(root));self.addCleanup(a.shutdown)
            server=serve(a);self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
            base='http://127.0.0.1:'+str(server.server_port)
            with urlopen(base) as r:page=r.read().decode()
            token=re.search(r"const apiToken='([^']+)'",page).group(1)
            req=Request(base+'/api/ui/notice',data=json.dumps({'message':'Opening fg_camera_sd.lua failed','error':True}).encode(),headers={'X-FG-Token':token,'Content-Type':'application/json'})
            with urlopen(req) as r:self.assertEqual(r.status,200)
            result=a.rows("SELECT kind,detail FROM app_events WHERE kind='ui_error'")
            self.assertEqual(result,[{'kind':'ui_error','detail':'Opening fg_camera_sd.lua failed'}])

if __name__=='__main__':unittest.main()
