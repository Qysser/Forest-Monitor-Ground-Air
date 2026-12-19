"""Ground to air dispatch regressions with no real serial port or aircraft."""
import tempfile
import time
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from test_desktop_psram import appmod
from test_field_mission import FakeM, msg


class FlightIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.app = appmod.State(Path(self.tmp.name), fetch=lambda *a: {'status': 'STORED'})
        self.addCleanup(self.app.shutdown)
        self.app.registry.set('S1',45.746251,21.228425,source='test')
        self.app.wireless = (object(),)
        self.app.aircraft_worker = Mock()
        self.app.aircraft_worker.is_alive.return_value = True
        self.app.flight_owner = SimpleNamespace(hb_at=time.monotonic(),armed=False)
        self.app.flight_field = SimpleNamespace(state='IDLE')

    def test_authentic_new_motion_queues_once_and_copies_registered_location(self):
        with patch.object(self.app,'camera_key',return_value='local-key'):
            self.app.enable_flight(dict(altitude_m=15,hold_seconds=25,duration=120,
                                        interval=10,camera='10.41.66.50'))
        self.assertTrue(self.app.sensor('S1','MOTION','Wi-Fi','aabbccdd',1))
        action,options=self.app.flight_requests.get_nowait()
        self.assertEqual(action,'START')
        self.assertEqual(options['target'],(45.746251,21.228425))
        self.assertEqual(options['altitude_m'],15)
        self.assertFalse(self.app.sensor('S1','MOTION','Wi-Fi','aabbccdd',1))
        self.assertTrue(self.app.flight_requests.empty())

    def test_serial_motion_cannot_command_and_invalid_camera_budget_refused(self):
        with patch.object(self.app,'camera_key',return_value='local-key'):
            with self.assertRaises(ValueError):
                self.app.enable_flight(dict(altitude_m=15,hold_seconds=25,duration=180,
                                            interval=10,camera='10.41.66.50'))
            self.app.enable_flight(dict(altitude_m=15,hold_seconds=25,duration=120,
                                        interval=10,camera='10.41.66.50'))
        self.app.sensor('S1','MOTION','Serial')
        self.assertTrue(self.app.flight_requests.empty())

    def test_accepted_mission_defaults_persist_without_saving_readiness_confirmation(self):
        with patch.object(self.app,'camera_key',return_value='local-key'):
            self.app.enable_flight(dict(altitude_m=18,hold_seconds=20,duration=110,
                                        interval=9,camera='10.41.66.50',analyse=False))
        saved=json.loads((Path(self.tmp.name)/'settings.json').read_text(encoding='utf-8'))
        self.assertEqual(saved['mission_defaults'],dict(altitude_m=18.0,hold_seconds=20.0,
                                                        duration=110,interval=9,analyse=False))
        self.assertEqual(saved['camera'],'10.41.66.50')
        self.assertNotIn('ready',saved)
        reopened=appmod.State(Path(self.tmp.name),fetch=lambda *a:{'status':'STORED'})
        self.addCleanup(reopened.shutdown)
        self.assertEqual(reopened.settings['mission_defaults'],saved['mission_defaults'])

    def test_pending_photo_sync_survives_restart_and_clears_after_verified_transfer(self):
        self.app.flight_options={'camera':'10.41.66.50','analyse':False}
        self.app.mark_photo_sync_pending()
        reopened=appmod.State(Path(self.tmp.name),fetch=lambda *a:{'status':'STORED'})
        self.addCleanup(reopened.shutdown)
        self.assertIsNotNone(reopened.photo_sync_pending)
        with patch.object(reopened,'camera_psram_sync',return_value={'transferred':2}) as sync:
            reopened.schedule_photo_sync()
            for _ in range(100):
                if not reopened.flight_syncing:break
                time.sleep(.01)
            self.assertFalse(reopened.flight_syncing)
        sync.assert_called_once()
        self.assertIsNone(reopened.photo_sync_pending)
        self.assertFalse((Path(self.tmp.name)/'pending_photo_sync.json').exists())

    def test_empty_camera_archive_does_not_clear_pending_sync(self):
        self.app.flight_options={'camera':'10.41.66.50','analyse':False}
        self.app.mark_photo_sync_pending()
        with patch.object(self.app,'camera_psram_sync',return_value={'transferred':0}), \
             patch.object(self.app.stop,'wait',return_value=True):
            self.app.schedule_photo_sync()
            for _ in range(100):
                if not self.app.flight_syncing:break
                time.sleep(.01)
        self.assertIsNotNone(self.app.photo_sync_pending)
        self.assertTrue((Path(self.tmp.name)/'pending_photo_sync.json').is_file())

    def test_unplanned_telemetry_loss_retries_without_enabling_dispatch(self):
        with patch.object(self.app.stop,'wait',return_value=False), \
             patch.object(self.app,'start_aircraft') as reconnect:
            self.app.schedule_aircraft_reconnect()
            for _ in range(100):
                if reconnect.called:break
                time.sleep(.01)
            reconnect.assert_called_once_with({})
            self.assertFalse(self.app.flight_enabled)
            self.app.aircraft_stop.set()
            self.app.schedule_aircraft_reconnect()
            time.sleep(.02)
            reconnect.assert_called_once()

    def test_camera_timer_failure_after_readback_prevents_arming(self):
        c=Mock()
        c.mode_mapping.return_value={'GUIDED':4,'AUTO':3,'RTL':6}
        stamp=time.monotonic()
        owner=SimpleNamespace(c=c,system=1,component=1,active=False,armed=False,
            hb_at=stamp,gps=3,real_gps_ok=True,gps_at=stamp,
            global_pos=(45.7464,21.228425),global_at=stamp,relative_alt=0,
            parameters={'ARMING_CHECK':1,'AUTO_OPTIONS':2,'FS_OPTIONS':18,
                        'FS_GCS_ENABLE':5,'FS_THR_ENABLE':1,'RTL_ALT_FINAL':0,'RALLY_TOTAL':0},
            prepare_camera=Mock(side_effect=RuntimeError('camera offline')),
            log=Mock(),event=Mock(),emit=Mock())
        mission=appmod.FieldMission(owner,FakeM)
        mission.start(stamp,target=(45.746251,21.228425),hold_seconds=25,altitude_m=15)
        for i in range(len(mission.items)):
            mission.handle(msg('MISSION_REQUEST_INT',seq=i,mission_type=0),stamp)
        mission.handle(msg('MISSION_ACK',type=0,mission_type=0),stamp)
        mission.handle(msg('MISSION_COUNT',count=len(mission.items),mission_type=0),stamp)
        for i in range(1,len(mission.items)):
            kind,point,alt=mission.items[i]
            command={'TAKEOFF':22,'WAYPOINT':16,'HOLD':19,'RTL':20}[kind]
            mission.handle(msg('MISSION_ITEM_INT',seq=i,mission_type=0,command=command,
                               x=round(point[0]*1e7),y=round(point[1]*1e7),z=alt,
                               param1=25 if kind=='HOLD' else 0),stamp)
        for _ in range(50):
            mission.tick(time.monotonic())
            if mission.state=='IDLE':break
            time.sleep(.01)
        self.assertEqual(mission.state,'IDLE')
        c.mav.mission_count_send.assert_called_once()
        c.mav.command_long_send.assert_not_called()

    def test_verified_mission_and_camera_ack_precede_arm_command(self):
        c=Mock()
        c.mode_mapping.return_value={'GUIDED':4,'AUTO':3,'RTL':6}
        stamp=time.monotonic()
        owner=SimpleNamespace(c=c,system=1,component=1,active=False,armed=False,mode='',
            hb_at=stamp,gps=3,real_gps_ok=True,gps_at=stamp,
            global_pos=(45.7464,21.228425),global_at=stamp,relative_alt=0,
            parameters={'ARMING_CHECK':1,'AUTO_OPTIONS':2,'FS_OPTIONS':18,
                        'FS_GCS_ENABLE':5,'FS_THR_ENABLE':1,'RTL_ALT_FINAL':0,'RALLY_TOTAL':0},
            prepare_camera=Mock(),log=Mock(),event=Mock(),emit=Mock())
        mission=appmod.FieldMission(owner,FakeM)
        mission.start(stamp,target=(45.746251,21.228425),hold_seconds=25,altitude_m=15)
        for i in range(len(mission.items)):
            mission.handle(msg('MISSION_REQUEST_INT',seq=i,mission_type=0),stamp)
        mission.handle(msg('MISSION_ACK',type=0,mission_type=0),stamp)
        mission.handle(msg('MISSION_COUNT',count=len(mission.items),mission_type=0),stamp)
        for i in range(1,len(mission.items)):
            kind,point,alt=mission.items[i]
            mission.handle(msg('MISSION_ITEM_INT',seq=i,mission_type=0,
                command={'TAKEOFF':22,'WAYPOINT':16,'HOLD':19,'RTL':20}[kind],
                x=round(point[0]*1e7),y=round(point[1]*1e7),z=alt,
                param1=25 if kind=='HOLD' else 0),stamp)
        self.assertEqual(mission.state,'CAMERA_PREPARE')
        c.mav.command_long_send.assert_not_called()
        for _ in range(50):
            mission.tick(time.monotonic())
            if mission.state=='WAIT_CURRENT':break
            time.sleep(.01)
        self.assertEqual(mission.state,'WAIT_CURRENT')
        owner.prepare_camera.assert_called_once()
        c.mav.command_long_send.assert_not_called()
        mission.handle(msg('MISSION_CURRENT',seq=1),time.monotonic())
        self.assertEqual(mission.state,'WAIT_GUIDED')
        owner.mode='GUIDED'
        mission.tick(time.monotonic())
        c.mav.command_long_send.assert_called_once()


if __name__ == '__main__':
    unittest.main()
