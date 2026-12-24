"""Run the packaged GUI against the local IC-905 emulator and check its JSON telemetry."""

import argparse
from contextlib import contextmanager
from importlib.metadata import distribution
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from PyQt6.QtCore import QSettings

from icom_recovery_emulator import RecoveryEmulator
from horusgui import __version__
from horusgui.icomlan import ICOM_LAN_DEVICE_NAME, ICOM_WIDE_IF_LABEL


DIAL_HZ = 10_489_650_000
# The bundled IF recording has four tones centred around dial + 1.7 kHz.
TONE_OFFSET_HZ = 1700


@contextmanager
def gui_settings(result_dir, port):
    settings = QSettings("Project Horus", "Horus-GUI")
    # Only check Horus's own preferences. macOS also exposes global defaults.
    settings.setFallbacksEnabled(False)
    if settings.allKeys():
        raise RuntimeError("Use a fresh runner or test account: this profile already has Horus-GUI settings.")
    values = {
        "version": __version__,
        "audio_device": ICOM_LAN_DEVICE_NAME,
        "icom_lan_host": "127.0.0.1",
        "icom_lan_port": port,
        "icom_lan_output": ICOM_WIDE_IF_LABEL,
        "habitat_call": "CI-TEST",
        "habitat_upload_enabled": False,
        "horus_udp_enabled": False,
        "ozimux_enabled": False,
        "logging_enabled": True,
        "log_format": "JSON",
        "log_directory": str(result_dir),
    }
    try:
        for key, value in values.items():
            settings.setValue(key, value)
        settings.sync()
        if settings.status() != QSettings.Status.NoError:
            raise RuntimeError("Could not write the smoke-test settings")
        yield
    finally:
        settings.clear()
        settings.sync()


@contextmanager
def package_executable(path):
    if path.suffix.lower() != ".dmg":
        yield path
        return

    with tempfile.TemporaryDirectory(prefix="horus-dmg-") as folder:
        subprocess.run(["hdiutil", "attach", "-readonly", "-nobrowse", "-mountpoint", folder,
                        str(path)], check=True)
        try:
            mount = Path(folder)
            # hdiutil -srcfolder can place the app bundle or its contents at the root.
            roots = [mount, *mount.glob("*.app")]
            executables = [r / "Contents/MacOS/horus-gui" for r in roots]
            matches = [exe for exe in executables if exe.is_file()]
            if len(matches) != 1:
                raise RuntimeError(f"Expected one Horus app executable inside {path}, found {matches}")
            yield matches[0]
        finally:
            subprocess.run(["hdiutil", "detach", folder], check=True)


@contextmanager
def packaged_gui(executable, result_dir):
    package = distribution("horusdemodlib")
    arguments = [str(executable), "--autostart"]
    for option, filename in [("--payload-id-list", "payload_id_list.txt"),
                             ("--custom-field-list", "custom_field_list.json")]:
        path = Path(package.locate_file(filename)).resolve(strict=True)
        arguments.extend([option, str(path)])

    # The uploader starts its station-information thread before autostart applies
    # the saved upload checkbox. Keep even that startup request on loopback.
    env = os.environ.copy()
    for key in ("http_proxy", "https_proxy", "all_proxy", "no_proxy"):
        value = "127.0.0.1,localhost" if key == "no_proxy" else "http://127.0.0.1:9"
        env[key] = env[key.upper()] = value
    with (result_dir / "gui.log").open("wb") as log:
        process = subprocess.Popen(arguments, cwd=result_dir, env=env, stdout=log, stderr=log)
        try:
            yield process
        finally:
            if process.poll() is None:
                if os.name == "nt":
                    # The single-file Windows bootloader launches the GUI as a child.
                    subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], check=True)
                else:
                    process.terminate()
                process.wait(timeout=15)


def decoded_packets(result_dir):
    packets = []
    for path in sorted(result_dir.glob("*.json")):
        # Each line is one complete decoded packet. The writer may still be
        # finishing its last line when we open the file on a polling tick.
        for line in path.read_bytes().splitlines(keepends=True):
            if line.endswith(b"\n"):
                packets.append(json.loads(line))
    return packets


def has_frequency(packet, dial):
    return abs(packet.get("f_centre", 0) - (dial + TONE_OFFSET_HZ)) < 150


def check_recovery(process, radio, result_dir):
    def wait_for(description, predicate, first=0):
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"GUI exited with {process.returncode} during {description}")
            if radio.worker_error:
                raise RuntimeError("Emulator failed") from radio.worker_error
            packets = decoded_packets(result_dir)
            if predicate(packets[first:]):
                print(f"PASS: {description} ({len(packets)} decoded packets so far)", flush=True)
                return len(packets)
            time.sleep(0.2)
        raise TimeoutError(f"Timed out waiting for {description}; see {result_dir}")

    before = wait_for("packets at the original dial",
                      lambda packets: any(has_frequency(p, DIAL_HZ) for p in packets))

    radio.drop_civ.set()

    def decoding_without_civ(packets):
        missing = {p["sequence_number"] for p in packets if "f_centre" not in p}
        return radio.blocked_probe.is_set() and len(missing) >= 2

    during = wait_for("CI-V reopen attempted and two distinct packets decoded without frequency",
                      decoding_without_civ, before)

    new_dial = DIAL_HZ + 25_000
    radio.dial_hz = new_dial
    radio.drop_civ.clear()
    wait_for("packets at the new dial after CI-V restored",
             lambda packets: any(has_frequency(p, new_dial) for p in packets), during)
    if (radio.control_logins, radio.audio_starts) != (1, 1):
        raise AssertionError(f"Expected one session, got {radio.control_logins} logins and "
                             f"{radio.audio_starts} audio stream starts")
    print("PASS: same login and audio stream throughout", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path, help="Built executable or macOS DMG")
    parser.add_argument("--output-dir", type=Path, default=Path("icom-smoke-results"))
    parser.add_argument("--port", type=int, default=50001, help="First of three local UDP ports")
    args = parser.parse_args()
    package = args.package.resolve(strict=True)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    result_dir = Path(tempfile.mkdtemp(prefix="icom-", dir=args.output_dir.resolve()))
    print(f"GUI console and decoded JSON: {result_dir}", flush=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")

    if sys.platform.startswith("linux"):
        os.environ["XDG_CONFIG_HOME"] = str(result_dir / "config")
    wav = Path(__file__).with_name("ic9700_sample.wav")
    with gui_settings(result_dir, args.port), RecoveryEmulator(str(wav), args.port, dial_hz=DIAL_HZ) as radio:
        with package_executable(package) as executable, packaged_gui(executable, result_dir) as process:
            check_recovery(process, radio, result_dir)


if __name__ == "__main__":
    main()
