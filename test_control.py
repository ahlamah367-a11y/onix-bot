import unittest
from unittest.mock import Mock
from types import SimpleNamespace
from onix_control import Control
from control_schema import validate_control


class Controls(unittest.TestCase):
    def test_delivery(self):
        guild=SimpleNamespace(id=11)
        bridge=Control({})
        original={"anti_links":False,"anti_invite":False,"spam":True,"limit":5,"window":8}
        bridge.snapshot=Mock(return_value={"config":{"protection":original}})
        bridge.write=Mock()
        job=dict(id="first",section="protection",before=original,value=dict(original,anti_links=True))
        bridge.apply(guild,job)
        bridge.apply(guild,job)
        bridge.write.assert_called_once()
        self.assertTrue(bridge.receipts["11"]["ok"])
        for bad in [dict(before={}),dict(value=dict(original,limit=1)),dict(section="unknown")]:
            bridge.apply(guild,dict(job,id=str(bad),**bad))
            self.assertFalse(bridge.receipts["11"]["ok"])
        bridge.write.assert_called_once()

    def test_log_visibility(self):
        value={"member":"21","mod":"","command":"","message":""}
        with self.assertRaises(ValueError):
            validate_control("logs",value,{"private":[]})
        validate_control("logs",value,{"private":["21"]})
