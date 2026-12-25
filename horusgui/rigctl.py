"""Read the receiver dial with rigctl without blocking the UDP audio or GUI threads."""

import logging
import math
import socket
import threading
import time


DEFAULT_RIGCTL_HOST = "127.0.0.1"
DEFAULT_RIGCTL_PORT = 4532
GQRX_RIGCTL_PORT = 7356
_POLL_INTERVAL = 1.0
_REPLY_TIMEOUT = 0.75
_RETRY_INTERVAL = 2.0


class _RigctlConnection:
    """Read one frequency and mode sample at a time from a connected server."""

    def __init__(self, sock):
        self.sock = sock
        self.buffer = bytearray()
        self.separate_bandwidth = None

    def _line(self, deadline):
        while b"\n" not in self.buffer:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Rigctl reply timed out")
            self.sock.settimeout(remaining)
            chunk = self.sock.recv(128)
            if not chunk:
                raise ConnectionError("Rigctl connection closed")
            self.buffer.extend(chunk)
            if len(self.buffer) > 128:
                raise ValueError("Oversized rigctl reply")
        line, _, rest = self.buffer.partition(b"\n")
        self.buffer = rest
        return bytes(line).strip()

    def _mode(self, deadline):
        self.sock.sendall(b"m\n")
        line = self._line(deadline)
        fields = line.split()
        if len(fields) == 1 and self.separate_bandwidth is None:
            # SDR++ and Gqrx send a bandwidth line. SDRangel can omit it.
            # If it hasn't arrived yet, a second mode query delimits the first
            # response without guessing from TCP packet boundaries or timing.
            if self.buffer:
                self.separate_bandwidth = True
            else:
                self.sock.sendall(b"m\n")
                following = self._line(deadline)
                if following.isdigit():
                    self.separate_bandwidth = True
                    fields = self._line(deadline).split()
                elif following == line:
                    self.separate_bandwidth = False
                else:
                    raise ValueError("Inconsistent rigctl mode reply")

        # Hamlib's ENIMPL and ENAVAIL still leave us with a valid dial reading.
        if fields in ([b"RPRT", b"-4"], [b"RPRT", b"-11"]):
            return None, None
        if len(fields) == 1 and self.separate_bandwidth:
            fields.append(self._line(deadline))
        if len(fields) not in (1, 2):
            raise ValueError("Invalid rigctl mode reply")
        mode = fields[0]
        if mode == b"RPRT" or not mode[:1].isalpha() or not mode.replace(b"_", b"").isalnum():
            raise ValueError("Invalid rigctl mode")
        if len(fields) == 2 and not fields[1].isdigit():
            raise ValueError("Invalid rigctl bandwidth")
        bandwidth = int(fields[1]) if len(fields) == 2 else None
        return mode.decode("ascii"), bandwidth

    def read_vfo(self):
        deadline = time.monotonic() + _REPLY_TIMEOUT
        self.sock.settimeout(_REPLY_TIMEOUT)
        self.sock.sendall(b"f\n")
        frequency = self._line(deadline)
        if not frequency.isdigit() or self.buffer:
            raise ValueError("Invalid rigctl frequency reply")
        # Some servers process one command per socket notification.
        mode, bandwidth = self._mode(deadline)
        if self.buffer:
            raise ValueError("Unexpected data after rigctl mode reply")
        hz = int(frequency)
        if hz <= 0 or (mode == "RAW" and not bandwidth):
            # With no controlled VFO, SDR++ reports the waterfall centre and RAW/0.
            return None, None
        return hz, mode


class RigctlDial(threading.Thread):
    """One background reader per decoding session. on_change receives Hz or None."""

    def __init__(self, on_change, host=DEFAULT_RIGCTL_HOST, port=DEFAULT_RIGCTL_PORT, iq_tones=None):
        super().__init__(name="Rigctl", daemon=True)
        self._endpoint = (host, port)
        self._iq_tones = iq_tones
        self._on_change = on_change
        self._stopping = threading.Event()
        self._lock = threading.Lock()
        self._socket = None
        self._sample = (None, None, 0.0)

    def stop(self):
        self._stopping.set()
        # Interrupt a pending read so a single-client server is available
        # immediately for another decoding session.
        with self._lock:
            if self._socket is not None:
                try:
                    self._socket.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass  # The peer may already have closed the socket.

    def _publish(self, hz, mode):
        with self._lock:
            previous_hz = self._sample[0]
            self._sample = (hz, mode, time.monotonic() + _POLL_INTERVAL + _REPLY_TIMEOUT)
        if previous_hz != hz and not self._stopping.is_set():
            self._on_change(hz)

    def run(self):
        reported_failure = False
        while not self._stopping.is_set():
            try:
                with socket.create_connection(self._endpoint, timeout=_REPLY_TIMEOUT) as sock:
                    with self._lock:
                        self._socket = sock
                    reader = _RigctlConnection(sock)
                    while not self._stopping.is_set():
                        self._publish(*reader.read_vfo())
                        if reported_failure:
                            logging.info("Rigctl connection restored.")
                            reported_failure = False
                        self._stopping.wait(_POLL_INTERVAL)
            except (OSError, ValueError) as exc:
                self._publish(None, None)
                if not reported_failure and not self._stopping.is_set():
                    logging.warning("Rigctl unavailable (%s). Retrying.", exc)
                    reported_failure = True
            finally:
                with self._lock:
                    self._socket = None
            self._stopping.wait(_RETRY_INTERVAL)

    def packet_frequency_hz(self, frame):
        with self._lock:
            hz, mode, valid_until = self._sample
        if self._stopping.is_set() or hz is None or time.monotonic() >= valid_until:
            return None
        if mode != ("RAW" if self._iq_tones else "USB"):
            return None
        stats = frame.extended_stats
        if stats is None:
            return None
        if self._iq_tones:
            # I/Q offsets are signed. A tone on the dial (0 Hz) is valid.
            tones = stats.f_est[0:self._iq_tones]
            if len(tones) != self._iq_tones or not all(map(math.isfinite, tones)):
                return None
            return hz + sum(tones) / len(tones)
        tones = [tone for tone in stats.f_est if tone > 0 and math.isfinite(tone)]
        return hz + sum(tones) / len(tones) if tones else None
