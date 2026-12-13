import unittest

from devices.smart_bin import SmartBin


class LidTimerTests(unittest.TestCase):
    def test_lid_closure_is_due_at_30_seconds(self):
        bin_01 = SmartBin("BIN-01")
        bin_01.open_lid(now=0)

        self.assertFalse(bin_01.lid_closure_due(now=29))
        self.assertTrue(bin_01.lid_closure_due(now=30))
