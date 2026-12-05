import queue
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from engine import Controller
from field_mission import FieldMission, S1, build_plan, distance_m


class FakeM:
    MAV_CMD_COMPONENT_ARM_DISARM=400
    MAV_CMD_REQUEST_MESSAGE=512
    MAV_CMD_NAV_TAKEOFF=22
    MAV_CMD_NAV_WAYPOINT=16
    MAV_CMD_NAV_LOITER_TIME=19
    MAV_CMD_NAV_RETURN_TO_LAUNCH=20
    MAV_FRAME_GLOBAL_RELATIVE_ALT_INT=6
    MAV_FRAME_GLOBAL_RELATIVE_ALT=3
    MAV_MISSION_ACCEPTED=0
    MAVLINK_MSG_ID_HOME_POSITION=242


def msg(kind, **kw):
    return SimpleNamespace(get_type=lambda:kind, **kw)


class FieldTests(unittest.TestCase):
    def setUp(self):
        self.o=Controller(False,queue.Queue(),'.')
        self.o.c=Mock()
        self.o.c.mode_mapping.return_value={'GUIDED':4,'AUTO':3,'RTL':6}
        self.o.system=self.o.component=1
        self.o.event=Mock()
        self.o.hb_at=self.o.gps_at=self.o.global_at=100
        self.o.gps=3;self.o.real_gps_ok=True
        self.o.global_pos=(S1[0]+0.00015,S1[1])
        self.o.relative_alt=0
        self.o.parameters={'ARMING_CHECK':1,'AUTO_OPTIONS':2,'FS_OPTIONS':18,
                           'FS_GCS_ENABLE':5,'FS_THR_ENABLE':1,
                           'RTL_ALT_FINAL':0,'RALLY_TOTAL':0}
        self.f=self.o.field=FieldMission(self.o,FakeM)

    def test_plan_ends_in_onboard_return(self):
        items=build_plan(self.o.global_pos)
        self.assertEqual(items[0][0],'HOME')
        self.assertEqual(items[1][0],'TAKEOFF')
        self.assertEqual(items[2][1],S1)
        self.assertEqual(items[-1][0],'RTL')
        self.assertTrue(all(distance_m(self.o.global_pos,p)<100 for k,p,_ in items if k!='RTL'))

    def test_registered_target_and_optional_hold_are_uploaded(self):
        target=(S1[0]+0.00005,S1[1]+0.00002)
        self.f.start(100,target,18)
        self.assertEqual(self.f.target,target)
        self.assertEqual(self.f.items[2],('WAYPOINT',target,8.0))
        self.assertEqual(self.f.items[3],('HOLD',target,8.0))
        self.f.handle(msg('MISSION_REQUEST_INT',seq=0,mission_type=0),100)
        for i in range(1,4):
            self.f.handle(msg('MISSION_REQUEST_INT',seq=i,mission_type=0),100)
        args=self.o.c.mav.mission_item_int_send.call_args.args
        self.assertEqual(args[4],19)
        self.assertEqual(args[7],18)

    def test_arrival_event_fires_at_sensor_waypoint(self):
        self.f.start(100,hold_seconds=18)
        self.f.state='MONITOR'
        self.f.handle(msg('MISSION_ITEM_REACHED',seq=2),102)
        self.o.event.assert_called_once()  # mission start is the only persisted event
        self.assertIn(('sensor_arrival',{'sensor':'S1','target':S1}),
                      list(self.o.output.queue))

    def test_hold_readback_mismatch_blocks_arming(self):
        self.f.start(100,hold_seconds=10)
        for i in range(len(self.f.items)):
            self.f.handle(msg('MISSION_REQUEST_INT',seq=i,mission_type=0),100)
        self.f.handle(msg('MISSION_ACK',type=0,mission_type=0),100)
        self.f.handle(msg('MISSION_COUNT',count=len(self.f.items),mission_type=0),100)
        for i in (1,2):
            kind,point,alt=self.f.items[i]
            self.f.handle(msg('MISSION_ITEM_INT',seq=i,mission_type=0,
                              command=22 if kind=='TAKEOFF' else 16,
                              x=round(point[0]*1e7),y=round(point[1]*1e7),z=alt),100)
        point=self.f.items[3][1]
        self.f.handle(msg('MISSION_ITEM_INT',seq=3,mission_type=0,command=19,
                          x=round(point[0]*1e7),y=round(point[1]*1e7),z=8,param1=3),100)
        self.assertEqual(self.f.state,'IDLE')
        self.o.c.mav.set_mode_send.assert_not_called()

    def test_reject_unprotected_radio_or_gcs_link(self):
        self.o.parameters['FS_OPTIONS']=16
        self.f.start(100)
        self.assertEqual(self.f.state,'IDLE')
        self.o.c.mav.mission_count_send.assert_not_called()
        self.o.parameters['FS_OPTIONS']=18
        self.o.parameters['FS_THR_ENABLE']=0
        self.f.start(100)
        self.o.c.mav.mission_count_send.assert_not_called()

    def test_reject_more_than_100_m_or_missing_land_home_setting(self):
        self.o.global_pos=(S1[0]+0.002,S1[1])
        self.f.start(100)
        self.assertEqual(self.f.state,'IDLE')
        self.o.global_pos=(S1[0]+0.00015,S1[1])
        self.o.parameters['RTL_ALT_FINAL']=100
        self.f.start(100)
        self.o.c.mav.mission_count_send.assert_not_called()

    def test_full_control_sequence_and_simulation_timer_is_not_called(self):
        self.f.start(100)
        self.assertEqual(self.f.state,'UPLOAD')
        self.o.tick(100)  # Regression for the old missing self.until crash.
        for i in range(len(self.f.items)):
            self.f.handle(msg('MISSION_REQUEST_INT',seq=i,mission_type=0),100)
        self.f.handle(msg('MISSION_ACK',type=0,mission_type=0),100)
        self.assertEqual(self.f.state,'VERIFY_COUNT')
        self.f.handle(msg('MISSION_COUNT',count=len(self.f.items),mission_type=0),100)
        for i in range(1,len(self.f.items)):
            kind,p,alt=self.f.items[i]
            cmd={'TAKEOFF':22,'WAYPOINT':16,'RTL':20}[kind]
            self.f.handle(msg('MISSION_ITEM_INT',seq=i,mission_type=0,command=cmd,
                              x=round(p[0]*1e7),y=round(p[1]*1e7),z=alt),100)
        self.assertEqual(self.f.state,'WAIT_CURRENT')
        self.f.handle(msg('MISSION_CURRENT',seq=1),100)
        self.assertEqual(self.f.state,'WAIT_GUIDED')
        self.o.mode='GUIDED';self.f.tick(101)
        self.assertEqual(self.f.state,'WAIT_ARM')
        self.o.armed=True;self.f.tick(102)
        self.assertEqual(self.f.state,'WAIT_HOME')
        self.f.handle(msg('HOME_POSITION',latitude=round(self.o.global_pos[0]*1e7),
                          longitude=round(self.o.global_pos[1]*1e7)),103)
        self.assertEqual(self.f.state,'WAIT_AUTO')
        self.o.mode='AUTO';self.f.tick(104)
        self.assertEqual(self.f.state,'MONITOR')
        self.o.tick(104)
        self.o.c.mav.set_position_target_global_int_send.assert_not_called()
        self.f.handle(msg('MISSION_CURRENT',seq=len(self.f.items)-1),105)
        self.o.armed=False;self.f.tick(106)
        self.assertEqual(self.f.state,'IDLE')

    def test_no_arm_without_upload_ack(self):
        self.f.start(100)
        self.f.handle(msg('MISSION_ACK',type=1,mission_type=0),101)
        self.assertEqual(self.f.state,'IDLE')
        self.o.c.mav.set_mode_send.assert_not_called()

    def test_readback_difference_blocks_arming(self):
        self.f.start(100)
        for i in range(len(self.f.items)):
            self.f.handle(msg('MISSION_REQUEST_INT',seq=i,mission_type=0),100)
        self.f.handle(msg('MISSION_ACK',type=0,mission_type=0),100)
        self.f.handle(msg('MISSION_COUNT',count=len(self.f.items),mission_type=0),100)
        self.f.handle(msg('MISSION_ITEM_INT',seq=1,mission_type=0,command=20,
                          x=0,y=0,z=8),100)
        self.assertEqual(self.f.state,'IDLE')
        self.o.c.mav.set_mode_send.assert_not_called()


if __name__=='__main__':unittest.main()
