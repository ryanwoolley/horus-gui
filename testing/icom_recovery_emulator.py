"""Loopback radio for the packaged application recovery test."""

import threading

from ic9700_emulator import IcomEmulator


class RecoveryEmulator(IcomEmulator):
    def __init__(self, wav_file, control_port=50001, *, dial_hz=434650000,
                 model="IC-905", output="IF"):
        super().__init__(wav_file, control_port, model=model, output=output,
                         dial_hz=dial_hz, bind_host="127.0.0.1")
        self.drop_civ = threading.Event()
        self.blocked_probe = threading.Event()
        self.control_logins = 0
        self.audio_starts = 0
        self.worker_error = None
        self._worker = threading.Thread(target=self._serve, name="Icom emulator", daemon=True)

    def __enter__(self):
        self._worker.start()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.running = False
        self._worker.join(timeout=5)
        if self._worker.is_alive():
            raise RuntimeError("The emulator failed to stop")
        if self.worker_error is not None:
            raise RuntimeError("The emulator failed during the test") from self.worker_error

    def _serve(self):
        try:
            self.run()
        except Exception as error:
            self.worker_error = error
        finally:
            for sock in self.socks:
                sock.close()

    def handle(self, sock, name, data, addr):
        if name == "civ" and self.drop_civ.is_set():
            # Forget the CI-V peer on the emulator thread. After the interruption
            # only a new CI-V handshake can restore the destination for replies.
            self.peers.pop(name, None)
            # Packet type 3 is the client's CI-V reconnect handshake.
            if len(data) == 16 and data[4:6] == b"\x03\x00":
                self.blocked_probe.set()
            return
        was_streaming = self.audio_streaming
        super().handle(sock, name, data, addr)
        if not was_streaming and self.audio_streaming:
            self.audio_starts += 1

    def send(self, sock, name, data):
        # Also suppress unsolicited CI-V pings during the interruption.
        if name == "civ" and self.drop_civ.is_set():
            return
        super().send(sock, name, data)

    def handle_login(self, sock, name, data):
        self.control_logins += 1
        super().handle_login(sock, name, data)
