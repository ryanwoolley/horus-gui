"""Offline regression tests for the SondeHub controls."""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
with patch.object(sys, "argv", [sys.argv[0]]):
    from horusgui import gui


class SondeHubUploadTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = gui.QApplication.instance() or gui.QApplication([])

    def open_window(self, enabled, callsign):
        def restore(widgets):
            widgets["sondehubUploadSelector"].setChecked(enabled)
            widgets["userCallEntry"].setText(callsign)
            widgets["audioDeviceSelector"].addItem("UDP Audio (127.0.0.1:7355)")
            widgets["horusUploadSelector"].setChecked(False)

        self.uploader = Mock(side_effect=lambda **settings: Mock(**settings))
        self.dialog = Mock()
        # Avoid network, hardware and saved settings while exercising the real buttons.
        stubs = patch.multiple(
            gui, read_config=restore, save_config=Mock(), init_audio=Mock(),
            QThreadPool=Mock(), HorusLib=Mock(), MacIdleSleepAssertion=Mock(), QTimer=Mock(),
            TelemetryLogger=Mock(), SondehubAmateurUploader=self.uploader, QMessageBox=self.dialog,
        )
        stubs.start()
        self.addCleanup(stubs.stop)
        with patch.object(gui.logging.getLogger(), "addHandler"):
            self.window = gui.MainWindow()
        self.addCleanup(self.window.cleanup)
        self.window.widgets["startDecodeButton"].setEnabled(True)
        return self.window.widgets

    def test_start_with_uploads_enabled_requires_callsign(self):
        widgets = self.open_window(True, "N0CALL")
        self.dialog.warning.assert_not_called()
        widgets["startDecodeButton"].click()
        self.assertFalse(self.window.running)
        self.dialog.warning.assert_called_once()
        self.uploader.assert_not_called()

        widgets["userCallEntry"].setText("Horus test station")
        widgets["startDecodeButton"].click()
        self.assertTrue(self.window.running)
        self.assertEqual(self.window.sondehub_uploader.user_callsign, "Horus test station")

    def test_toggle_uploads_while_decoding(self):
        widgets = self.open_window(False, "Saved station")
        upload = widgets["sondehubUploadSelector"]
        reupload = widgets["habitatUploadPosition"]
        self.assertFalse(reupload.isEnabled())
        self.uploader.assert_not_called()

        widgets["userCallEntry"].setText("N0CALL")
        widgets["startDecodeButton"].click()
        self.assertTrue(self.window.running)
        self.dialog.warning.assert_not_called()
        upload.click()
        self.assertFalse(upload.isChecked())
        self.dialog.warning.assert_called_once()
        self.uploader.assert_not_called()

        widgets["userCallEntry"].setText("Horus test station")
        upload.click()
        worker = self.window.sondehub_uploader
        self.assertEqual(worker.user_callsign, "Horus test station")
        self.assertTrue(reupload.isEnabled())
        widgets["userAntennaEntry"].setText("Vertical")
        reupload.click()
        self.assertIs(self.window.sondehub_uploader, worker)
        self.assertEqual(worker.user_antenna, "Vertical")

        widgets["snrPlotSNR"] = [10.0]
        frame = SimpleNamespace(data="$$HORUS,6,06:43:16,0.000000,0.000000,0,0,0,1801,20*1DA2", crc_pass=True)
        self.window.handle_new_packet((frame, False, None))
        worker.add.assert_called_once()
        upload.click()
        self.assertFalse(reupload.isEnabled())
        worker.close.assert_called_once()
        widgets["latestPacketCallsignValue"].clear()
        self.window.handle_new_packet((frame, False, None))
        self.assertEqual(widgets["latestPacketCallsignValue"].text(), "HORUS")
        worker.add.assert_called_once()
        self.assertTrue(self.window.running)

        upload.click()
        self.assertIsNot(worker, self.window.sondehub_uploader)
        self.window.sondehub_uploader.add.assert_not_called()

    def test_iq_packets_follow_the_dial_and_survive_rigctl_loss(self):
        import numpy as np
        from horusdemodlib.demod import HorusLib
        from horusdemodlib.encoder import Encoder

        w = self.open_window(False, "Horus test station")
        w["audioDeviceSelector"].addItem(gui.UDP_IQ_DEVICE_NAME)
        w["audioDeviceSelector"].setCurrentText(gui.UDP_IQ_DEVICE_NAME)
        self.assertFalse(w["sdrppRigctlSelector"].isHidden())
        w["dialFreqEntry"].setText("433.000")
        w["sdrppRigctlSelector"].setChecked(True)
        enc = Encoder()
        signal_hz = 432500000
        # Use the real modem and packet callback, with no sockets or real uploads.
        for offset in (-9500, 0, 6700):
            with self.subTest(offset=offset), patch.object(gui, "HorusLib", HorusLib), \
                    patch.object(gui.RigctlDial, "start"):
                w["startDecodeButton"].click()
                self.assertTrue(self.window.running)
                w["snrPlotSNR"] = [12.0]
                dial = self.window.rigctl_dial
                dial._publish(signal_hz - offset, "RAW")
                self.assertEqual(self.window.live_dial_display.text(), f"{(signal_hz-offset)/1e6:.6f}")
                w["sondehubUploadSelector"].setChecked(True)
                upload = self.window.sondehub_uploader.add
                symbols = enc.bytes_to_4fsk_symbols(enc.create_horus_v2_packet(hours=12, minutes=59, seconds=1), preamble=32)
                # 48 ksps, 100 baud, 270 Hz tone spacing, continuous phase.
                tones = offset + (np.asarray(symbols * 3) - 1.5) * 270
                phase = np.cumsum(np.repeat(tones, 480)) * (2 * np.pi / 48000)
                iq = np.rint(3500 * np.exp(1j * phase).view(np.float64)).astype("<i2")
                self.window.audio_stream.handle_samples(iq.tobytes(), len(iq) // 2)
                self.assertTrue(upload.called)
                self.assertAlmostEqual(upload.call_args.args[0]["f_centre"], signal_hz, delta=20)

                dial._publish(None, None)
                self.assertEqual(self.window.live_dial_display.text(), "")
                upload.reset_mock()
                self.window.audio_stream.handle_samples(iq.tobytes(), len(iq) // 2)
                self.assertTrue(upload.called)
                self.assertNotIn("f_centre", upload.call_args.args[0])
                w["sondehubUploadSelector"].setChecked(False)
                w["startDecodeButton"].click()
