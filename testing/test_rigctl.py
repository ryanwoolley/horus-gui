import socket
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from horusgui.rigctl import RigctlDial, _RigctlConnection


DIAL = b"434650000\n"


def connection(*incoming):
    sock = Mock(spec=socket.socket)
    sock.recv.side_effect = incoming
    return _RigctlConnection(sock)


class RigctlTests(unittest.TestCase):
    def test_fragmented_bandwidth_stays_with_its_mode(self):
        reader = connection(DIAL, b"US", b"B\n", b"27", b"00\nUSB\n", b"2700\n",
                            DIAL, b"RAW\n", b"0\n")
        self.assertEqual(reader.read_vfo(), (434650000, "USB"))
        self.assertEqual(reader.read_vfo(), (None, None))
        self.assertEqual(reader.sock.sendall.call_args_list,
                         [call(b"f\n"), call(b"m\n"), call(b"m\n"), call(b"f\n"), call(b"m\n")])

    def test_sdrangel_with_and_without_bandwidth(self):
        reader = connection(DIAL, b"USB 2800\n", DIAL, b"AM\n", b"AM\n",
                            DIAL, b"LSB\n", DIAL, b"RPRT -4\n")
        for mode in ("USB", "AM", "LSB", None):
            self.assertEqual(reader.read_vfo(), (434650000, mode))

    def test_partial_or_malformed_reply_is_rejected(self):
        reader = connection(DIAL, b"USB\n2700\n", DIAL, b"USB\n", socket.timeout())
        self.assertEqual(reader.read_vfo(), (434650000, "USB"))
        with self.assertRaises(socket.timeout):
            reader.read_vfo()
        for reply in (b"2700 2700\n", b"USB xyz\n", b"RPRT 0\n"):
            with self.subTest(reply=reply), self.assertRaises(ValueError):
                connection(DIAL, reply).read_vfo()

    def test_only_fresh_usb_readings_supply_packet_frequency(self):
        frame = SimpleNamespace(extended_stats=SimpleNamespace(f_est=[1200., 1600., 0., float("nan")]))
        dial = RigctlDial(Mock())
        with patch("horusgui.rigctl.time.monotonic", return_value=10) as clock:
            dial._publish(434650000, None)
            self.assertIsNone(dial.packet_frequency_hz(frame))
            dial._publish(434650000, "USB")
            self.assertEqual(dial.packet_frequency_hz(frame), 434651400)
            clock.return_value = 30
            self.assertIsNone(dial.packet_frequency_hz(frame))

    def test_iq_needs_fresh_raw_vfo_and_uses_only_active_tones(self):
        frame = SimpleNamespace(extended_stats=SimpleNamespace(f_est=[-270., 0., 700., 900.]))
        dial = RigctlDial(Mock(), iq_tones=2)
        with patch("horusgui.rigctl.time.monotonic", return_value=1) as clock:
            for reply in (b"RAW\n0\n", b"USB\n2700\n"):
                dial._publish(*connection(DIAL, reply).read_vfo())
                self.assertIsNone(dial.packet_frequency_hz(frame))
            for reply in (b"RAW\n48000\n", b"RAW\n30000\n"):
                dial._publish(*connection(DIAL, reply).read_vfo())
                self.assertEqual(dial.packet_frequency_hz(frame), 434649865)
            clock.return_value = 5
            self.assertIsNone(dial.packet_frequency_hz(frame))

    def test_stop_releases_a_silent_server(self):
        client, peer = socket.socketpair()
        dial = RigctlDial(Mock())
        with client, peer, patch("horusgui.rigctl._REPLY_TIMEOUT", 30), \
                patch("horusgui.rigctl.socket.create_connection", return_value=client):
            peer.settimeout(2)
            dial.start()
            try:
                with peer.makefile("rb") as stream:
                    self.assertEqual(stream.readline(), b"f\n")
                    dial.stop()
                    self.assertEqual(stream.readline(), b"")
            finally:
                dial.stop()
                peer.close()
                dial.join(2)
            self.assertFalse(dial.is_alive())


if __name__ == "__main__":
    unittest.main()
