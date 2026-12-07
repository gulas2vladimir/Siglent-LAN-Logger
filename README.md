Siglent LAN Logger 1.1 for macOS
================================

LAN (Local Area Network) is a local computer network. This program
communicates with a Siglent SDS1104X-E oscilloscope over Ethernet.

Screenshots
-----------

Live logging in demo mode, with a simulated dropout on CH2:

![Logger window in demo mode](docs/screenshots/logger-demo.png)

The same recording in the analysis viewer:

![Recording analysis window](docs/screenshots/analysis-demo.png)

Getting started
---------------

1. Extract the archive. Use Python 3.10 or newer with the Tkinter GUI
   library. The command `python3 -m tkinter` should open a test window.
2. In Terminal, type `cd` followed by a space, drag the extracted folder
   into Terminal and press Enter. Then run these commands:

   ```sh
   python3 -m venv .venv
   source .venv/bin/activate
   python -m pip install -r requirements.txt
   python logger.py
   ```

   Pillow is used for exporting images and documents. Measuring and
   viewing work without it. On the next start, activate the environment
   again and run `python logger.py`. For long measurements you can use
   `caffeinate -i python logger.py` so the Mac does not go to sleep.

Oscilloscope IP address
-----------------------

The oscilloscope's network address can be passed on the command line.
It pre-fills the IP field in the window, where it can still be changed:

```sh
python logger.py 192.168.0.187
python logger.py --ip 192.168.0.187
```

Without an argument the default address `192.168.0.187` is used.
A hostname is also accepted. Run `python logger.py --help` for usage.

Live measurement
----------------

Try Demo (no scope), select the first two channels and click Start.
A simulated dropout appears on the second channel after about 12 seconds.
Stop ends the recording. Analyze last recording opens the finished
recording.

For a real measurement, turn off Demo, enter the oscilloscope's network
address in the IP field (Internet Protocol, the device's address on the
network) or pass it on the command line, and select the channels.
On the oscilloscope, enable the corresponding channels, start the
measurement and set a suitable range, probe attenuation and trigger.
The default duration is 60 minutes and the interval is 0.5 seconds.
The actual interval depends on the oscilloscope's response time. Channels
are read one after another. A short dropout between two readings can be
missed.

CSV (Comma-Separated Values) is a text file with values separated by
commas. The program continuously writes measured values to a .csv file.
Next to it, it saves a file with the `_events.csv` name suffix. Keep the
files together and keep the same base name when renaming them.

The probe ground clips are connected to each other and to protective
earth. Before connecting to a speaker output, verify the circuit's
reference. For a floating output, use a suitable differential probe.
Keep the powered-on combo amplifier under supervision during the test.

Viewing and comparing recordings
--------------------------------

- Analyze recordings opens the viewer. Use Open CSV to select a
  measurement from version 1.0 or 1.1. The oscilloscope can be
  disconnected.
- CH1 to CH4 means Channel 1 to Channel 4, i.e. input channels 1 to 4.
  Check the channels you want to see.
- Vpp (Voltage peak-to-peak) is the difference between the upper and
  lower voltage peaks. RMS (Root Mean Square) is the effective voltage.
  The selector changes the displayed quantity. The file contains both.
- Scrolling over the chart zooms the time axis around the cursor.
  Dragging the chart pans the time window. Reset zoom shows the whole
  recording.
- Compare CSV adds a second file. The thick line belongs to the first
  recording A, the thin lighter line to the second recording B. Each
  measurement uses its own elapsed time since start. Clear comparison
  removes B.
- Minimum, maximum and mean are calculated from the valid values of the
  whole recording for the displayed channels and the selected quantity.
  Valid is the number of valid values and Missing the number of invalid
  or empty values.
- Drops counts the starts of DROP dropouts from the companion event
  file, even when RMS is displayed. If the event file is missing, it
  shows N/A (Not Available). Zero means the companion file contains no
  recorded dropout start for that channel. The detector uses a baseline
  from the first ten positive Vpp values and the configured threshold,
  50 percent of the baseline by default. Start with a stable signal.
  RECOVERY marks the signal being restored.

Export
------

Export PNG (Portable Network Graphics, an image) and Export PDF
(Portable Document Format, a document for viewing or printing) save the
current time window and the selected traces. Below the chart are the
statistics of the whole displayed recordings. The image is 2240 pixels
wide. The PDF document contains the chart and the table as an image.
