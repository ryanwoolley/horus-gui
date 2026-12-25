# Project Horus Telemetry Decoder GUI

Telemetry demodulator for the following modems in use by Project Horus
* Horus Binary Modes (4FSK)
  * v1 - Legacy 22 byte mode, Golay(23,12) FEC
  * v2 - 32-byte mode, Golay(23,12) FEC
  * v3 - 32/48/64/96/128-byte mode with ASN.1 encoding, Golay(23,12) FEC
* RTTY (7N1, 7N2 and 8N2, standard [UKHAS sentences](https://ukhas.org.uk/communication:protocol) with CRC16 only)

This project serves as a graphical front-end to [horusdemodlib](https://github.com/projecthorus/horusdemodlib/wiki) a Python/C library of telemetry demodulators based off the [codec2](https://github.com/drowe67/codec2) FSK modem. The core modem used in this library is very well tested, and performs in line with incoherent FSK demodulator theory. The RTTY decoder is approximately [2dB better](http://www.rowetel.com/?p=5906) than dl-fldigi, and the Horus Binary modem approximately 7 dB better again. The Horus Binary v2 mode provides some additional flexibility over the v1 mode, allowing the addition of custom telemetry fields.

A short guide on how to receive a Horus Binary payload using Horus-GUI is [available here](https://github.com/projecthorus/horusdemodlib/wiki/1.1-Horus-GUI-Reception-Guide-(Windows-Linux-OSX)).

### Audio Sources
In addition to sound card inputs, Horus-GUI supports:
* **UDP Audio (127.0.0.1:7355)** - 48 kHz mono, signed 16-bit audio from Gqrx or SDR++.
* **UDP I/Q (127.0.0.1:7355)** - 48 kS/s interleaved, signed 16-bit I/Q. Use this input to follow a drifting signal on either side of the SDR dial.
* **Icom Network (LAN/WLAN)** - Receives the RX audio stream directly from the network interface of an Icom IC-705 (and other radios using the Icom 'RS-BA1' network protocol). Configure the radio's address, control port (default 50001), and a Network User ID/password under the 'Radio' tab (only visible when this audio device is selected). On the radio, 'Network Control' must be enabled (MENU -> SET -> Connectors -> Network), and the radio power-cycled after enabling it. When you click **Start**, Horus-GUI checks the radio’s LAN/WLAN output against the **Audio Output** selection. If they differ, it offers to change the radio’s LAN/WLAN output, then reads the setting back before decoding. For **AF (Demodulated Audio)**, use USB mode and tune below the signal. For **IF (24 kHz Span)**, tune near the transmitter frequency. Horus-GUI searches the received passband on both sides of the dial so it can follow a drifting signal. Enable **Manual Estim. Limits** and drag the spectrum selection to narrow that search, or to select a single transmitter if there are multiple within the passband (otherwise the strongest transmitter will 'win'). Network reception has been tested on the IC-705, IC-905, IC-9700, and IC-R8600.

#### Receiving UDP I/Q

Tune the SDR to the expected transmitter frequency. Send stereo UDP to
`127.0.0.1:7355` at 48,000 samples per second, with I on the left and Q on the right.

* **SDR++** — Select **RAW** in Radio. In the Network sink, select UDP, enable **Stereo** and click **Start**.
* **Gqrx** — Select **Raw I/Q**, choose the **Wide** filter and enable stereo UDP streaming.

Select **UDP I/Q** in Horus GUI. The spectrum shows ±24 kHz around the dial.
The decoder searches ±23.9 kHz by default, but the SDR's filter determines
how much of that span reaches Horus. For example, Gqrx's Wide preset passes
about ±15 kHz. Use **Manual Estim. Limits** to isolate one transmitter.

#### Reading the receiver dial with UDP Audio or UDP I/Q

In SDR++, use USB for 48 kHz mono audio or RAW for stereo I/Q as described
above. Send UDP to `127.0.0.1:7355`. In **Rigctl Server**, select the same
Radio under **Controlled VFO** and start the server.
Disconnect any test client from Rigctl Server so Horus GUI can connect.
Horus GUI only reads the VFO, so SDR++'s **Tuning** permission can stay off.

In Horus GUI, select the matching UDP input, check **Use SDR Dial Frequency** on the
**SondeHub** tab and select a **Rigctl Port**. Use **4532 (SDR++)** for
SDR++ or SDRangel, **7356 (gqrx)** for Gqrx, or **Other** to enter a custom
TCP port. Enable the receiver's rigctl server (called **Remote control** in
Gqrx), then click **Start** in Horus. The connection uses `127.0.0.1`.
The **Radio** field holds your station's radio description. **Radio Dial Freq
(MHz)** shows the receiver's live frequency in grey. Turning **Use SDR Dial
Frequency** off gives you a blank field for optional manual entry.

The UDP audio destination for Horus is `127.0.0.1:7355`. SDR++ Network Sink
and Gqrx default to that port. In SDRangel, select the USB SSB Demodulator
channel in **RigCtl Server**. On that channel's audio output device, enable
**Copy audio to UDP**, change the destination port from `9998` to `7355`,
and use 48 kHz mono L16 with RTP off.

Horus polls the dial about once per second. A packet received during a retune
can use the preceding dial reading. Horus adds the mean tone offset to the
dial for each packet. With UDP I/Q, offsets below the dial are negative.
Packets omit the frequency unless a fresh reading confirms USB for mono
audio or RAW for I/Q. If the connection drops, the dial clears and decoding
continues.

### Important Performance Notes
The FSK demodulator at the core of this application expects the transmitter to behave like a modem. That is, it should:
* Have a symbol rate which is close to the desired symbol rate (within +/- 1000 ppm).
* Maintain that symbol rate throughout a transmission (i.e. not drift in symbol rate across a transmission)
* Not have gaps between transmitted bytes.
* Not drift a lot in frequency during a transmission (a few Hz/sec is probably OK - this needs to be tested further)

All of the above are achievable from a small microcontroller such as an Arduino. The use of [interrupts](https://ukhas.org.uk/guides:interrupt_driven_rtty) (instead of sleep statements) to control symbol timing is recommended. Raspberry Pi UARTs (in particular the 'mini-UART') are known to have gaps between transmitter bytes, so be warned!

If you are having issues decoding telemetry from your payload, then carefully investigate the above points. If you are still having issues, then please contact me with a recording via the e-mail address below.

### Authors

Written by: 
* Python Library - Mark Jessop <vk5qi@rfhead.net>
* FSK Modem - [David Rowe](http://rowetel.com)
* FSK Modem Python Wrapper - [XSSFox](https://sprocketfox.io)

![Screenshot](doc/horusgui_screenshot.png)

### Known Issues
* Queue events not always processed on OSX when the application is running in the background.

### TODO LIST
* Extras
  * Waterfall Display  (? Need something GPU accelerated if possible...)

## Usage

### Binary Builds
Binary builds for some platforms are available on the releases page: https://github.com/projecthorus/horus-gui/releases

Please let me know if you have issues!

### Grab this Repo
```console
$ git clone https://github.com/projecthorus/horus-gui.git
$ cd horus-gui
```

### (Optional) Create a Virtual Environment

Create a virtual environment and install dependencies.
```console
$ python3 -m venv venv
$ source venv/bin/activate
(venv) $ pip install pip -U       (Optional - this updates pip)
```

If not using a venv, you may need to replace `pip` with `pip3`, and `python` with `python3` below to ensure you are using Python3. Older linux distributions will likely have both Python 2.7 and Python 3 installed - this software only supports Python 3.9 or newer. On linux distros you may need to install `python3-venv`.

### Install Python Dependencies
```console
$ pip install -r requirements.txt
```

NOTE: Under linux based distros, you may also need to install `python3-distutils` and `python-setuptools`. If you get errors relating to pyaudio when trying to install into a venv, make sure that portaudio is installed (`libportaudio-dev` or `portaudio19-dev` under Linux distros, or `portaudio` under Macports), and then install pyaudio pointing to the portaudio lib by running:

On Linux:
```
$ export CFLAGS="-I/usr/include"
$ export LDFLAGS="-L/usr/lib"
(venv) $ pip install pyaudio
```

On OSX using Macports:
```
$ export CFLAGS="-I/opt/local/include"
$ export LDFLAGS="-L/opt/local/lib"
(venv) $ pip install pyaudio
```

On OSX using Homebrew
```
$ export CFLAGS="-I/opt/homebrew/include" 
$ export LDFLAGS="-L/opt/homebrew/lib"
(venv) $ pip install pyaudio
```

You should then be able to re-run the install requirements command above.

### Install Package

Install package in a editable state. This type of installation allows a
developer to make changes to the source code while retaining the installation
entry points so it can be used like a normal install.

```console
(venv) $ pip install .
```

### Run
```console
$ (venv) python -m horusgui.gui
```

Or run the helper startup script:
```console
$ (venv) python horus-gui.py
```

Pass `--autostart` to start decoding automatically with your saved settings:

```console
$ (venv) python -m horusgui.gui --autostart
```

### Updating
As this repository is under regular development, you will likely need to update frequently. For those using the binary builds, this just means downloading a new file and running it. If you're running from source, this means updating both this repository, and horusdemodlib, on which it depends.

```console
$ cd ~/horus-gui
# git pull
$ . venv/bin/activate  (if using a venv)
$ pip install horusdemodlib --upgrade
```

You should then be OK to run horusgui.
