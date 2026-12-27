"""Camera-specific integration tests with mock MAVLink, no real vehicle."""
import unittest
from unittest.mock import Mock,call
from types import SimpleNamespace
import time
from test_micoair_integration import State
from forestguard import FieldMission

class TestArrivalDispatch(unittest.TestCase):
 def setUp(self):
  self.o=Mock()
  self.o.armed=False;self.o.system=1;self.o.component=1
  self.M=SimpleNamespace(MAV_PARAM_TYPE_REAL32=9)
  self.f=FieldMission(self.o,self.M)
  self.f.camera_plan={'resolution':3,'chunk':512,'count':2,'base':100,'token':123}
 def msg(self,kind,**kw):
  return SimpleNamespace(get_type=lambda:kind,**kw)
 def apply_config(self,ack=True):
  self.f.begin_camera_config(10)
  expected=[('SCR_USER2',512),('SCR_USER3',3),('SCR_USER4',2),('SCR_USER6',100),('SCR_USER5',123)]
  for name,val in expected:
   self.assertEqual(self.f.state,'CAM_CONFIG')
   self.f.handle(self.msg('PARAM_VALUE',param_id=name,param_value=val),11)
   if name=='SCR_USER5' and ack:self.f.handle(self.msg('STATUSTEXT',text='FGCAM: PLAN 123 2 3 512 100'),11)
   self.f.handle(self.msg('PARAM_VALUE',param_id=name,param_value=val),12)
  self.assertEqual([x.args[2:] for x in self.o.c.mav.param_set_send.call_args_list],
                   [(n.encode(),float(v),9) for n,v in expected])
  self.assertEqual(self.o.c.mav.param_request_read_send.call_count,5)
 def test_waits_for_matching_plan_and_readback(self):
  self.apply_config()
  self.assertEqual(self.f.state,'WAIT_CURRENT')
  self.o.c.mav.mission_set_current_send.assert_called_once_with(1,1,1)
  self.o.c.mav.command_long_send.assert_not_called()
 def test_wrong_ack_does_not_arm(self):
  self.apply_config(False)
  self.f.handle(self.msg('STATUSTEXT',text='FGCAM: PLAN 124 2 3 512 100'),13)
  self.assertEqual(self.f.state,'WAIT_PLAN')
  self.o.c.mav.mission_set_current_send.assert_not_called()
 def test_mismatch_refused(self):
  self.f.begin_camera_config(10)
  self.f.handle(self.msg('PARAM_VALUE',param_id='SCR_USER2',param_value=192),11)
  self.assertEqual(self.f.state,'IDLE')
  self.o.c.mav.mission_set_current_send.assert_not_called()
 def test_hold_scope(self):
  self.assertEqual([self.f.hold_for(i) for i in range(3,16,2)],[90,0,0,0,0,0,0])
  self.f.camera_plan['count']=-2
  self.assertEqual([self.f.hold_for(i) for i in range(3,16,2)],[90]*7)
 def test_arrival_provenance(self):
  self.f.state='MONITOR';self.f.target=(45.,21.)
  self.f.handle(self.msg('MISSION_ITEM_REACHED',seq=2),10)
  self.o.emit.assert_not_called()
  self.f.handle(self.msg('STATUSTEXT',text='FGCAM: ARRIVED 124 3'),11)
  self.o.emit.assert_not_called()
  self.f.handle(self.msg('STATUSTEXT',text='FGCAM: ARRIVED 123 3'),12)
  self.o.emit.assert_called_once_with('sensor_arrival',{'sensor':'S1','hold':3,'target':(45.,21.)})

if __name__=='__main__':unittest.main()
