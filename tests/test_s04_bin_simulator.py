import unittest

from devices.smart_bin import SmartBin
from gateway.bin_mqtt import BinMQTT
from tools.bin_simulator import load_fixture


class TestSmartBin(unittest.TestCase):

    def test_compaction(self):
        b = SmartBin("BIN-01")
        self.assertTrue(b.compact())
        self.assertEqual(b.fill_level, 65)
        self.assertEqual(b.compactor, "on")

    def test_unsafe_compaction(self):
        b = SmartBin("BIN-01", weight=110)
        self.assertFalse(b.compact())
        self.assertEqual(b.fill_level, 90)

    def test_temperature_alarm(self):
        b = SmartBin("BIN-01", temperature=65)
        self.assertTrue(b.activate_alarm())
        self.assertEqual(b.alarm, "on")

    def test_normal_temperature(self):
        b = SmartBin("BIN-01", temperature=35)
        self.assertFalse(b.activate_alarm())
        self.assertEqual(b.alarm, "off")

    def test_weight_lock(self):
        b = SmartBin("BIN-01", weight=110)
        self.assertTrue(b.lock_deposits())
        self.assertEqual(b.lock_status, "locked")

    def test_locked_deposit(self):
        b = SmartBin("BIN-01", weight=110)
        b.lock_deposits()
        self.assertFalse(b.deposit(5, 10))

    def test_lid_timer(self):
        b = SmartBin("BIN-01")
        b.open_lid(0)
        self.assertFalse(b.lid_closure_due(29))
        self.assertTrue(b.lid_closure_due(30))

    def test_close_lid(self):
        b = SmartBin("BIN-01")
        b.open_lid()
        b.close_lid()
        self.assertEqual(b.lid_status, "closed")
        self.assertIsNone(b.lid_opened_at)

    def test_collection(self):
        b = SmartBin("BIN-01")
        b.collect()
        self.assertEqual(b.fill_level, 0)
        self.assertEqual(b.weight, 0)
        self.assertEqual(b.lock_status, "unlocked")

    def test_invalid_deposit(self):
        b = SmartBin("BIN-01")
        self.assertFalse(b.deposit(-5, 10))
        self.assertFalse(b.deposit(5, -10))


class TestBinMQTT(unittest.TestCase):
    
    def test_auto_lid_closure(self):
        m = BinMQTT("lidtest01")
        b = m.bins["BIN-01"]

        b.open_lid(0)

        m.check_lid_timers(29)
        self.assertEqual(b.lid_status, "open")

        m.check_lid_timers(30)
        self.assertEqual(b.lid_status, "closed")
        self.assertIsNone(b.lid_opened_at)

    def test_lid_fixture_x08(self):
        m = BinMQTT("lidtest02")
        load_fixture(m, "S04-X08")

        b = m.bins["BIN-01"]

        self.assertEqual(b.lid_status, "open")
        self.assertGreaterEqual(b.lid_open_duration(), 30)

        m.check_lid_timers()

        self.assertEqual(b.lid_status, "closed")
    def setUp(self):
        self.simulator = BinMQTT("unittest01")

    def test_telemetry_count(self):
        events = self.simulator.generate_telemetry("BIN-01")
        self.assertEqual(len(events), 4)

    def test_unique_event_ids(self):
        events = self.simulator.generate_telemetry("BIN-01")
        ids = [event["event_id"] for event in events]
        self.assertEqual(len(ids), len(set(ids)))

    def test_topic_format(self):
        self.assertEqual(
            self.simulator.telemetry_topic("BIN-01"),
            "128-354/s04/unittest01/telemetry/BIN-01"
        )

    def test_reset(self):
        self.simulator.bins["BIN-01"].compact()
        self.simulator.reset()
        self.assertEqual(
            self.simulator.bins["BIN-01"].fill_level, 90
        )
        self.assertEqual(
            self.simulator.processed_commands, {}
        )

    def test_fixture_loading(self):
        self.simulator.bins["BIN-01"].fill_level = 10
        load_fixture(self.simulator, "S04-X01")
        self.assertEqual(
            self.simulator.bins["BIN-01"].fill_level, 90
        )


if __name__ == "__main__":
    unittest.main()
