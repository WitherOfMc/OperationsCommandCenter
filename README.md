# Operations Command Center

<img src="assets/icon.png" width="96" alt="App icon">

A Windows dashboard that starts, stops and monitors your local servers and scripts, with a web view,
optional Turing Smart Screen output and room temperature/humidity history.

## Features
- Start, stop and watch processes, with live logs and optional auto-restart
- Shared panels: two services in one spot, without logs
- Room sensor (Smart Life / Tuya) with hourly, per-day and continuous graphs
- Web dashboard, plus a `/screen` page to switch the Smart Screen on and off
- Minecraft client status and CPU temperature (via HWiNFO64)

## Download
Get `OperationsCommandCenter-windows.zip` from the [latest release](../../releases/latest) and extract it.
Run `OperationsCommandCenter.exe` inside the folder. Keep the `_internal` folder next to it.

Settings, logs and sensor history are stored in the same folder as the exe. To upgrade, extract the new
zip over the old folder. The app is not code-signed, so Windows may warn you or a virus scanner may
flag it by mistake.

## Run from source
```
pip install -r requirements.txt
python hub.py
```

## Setup
- **Services:** click *Add Process*.
- **Smart Screen:** built into the exe, just plug the screen in. When running from source, download
  [turing-smart-screen-python](https://github.com/mathoudebine/turing-smart-screen-python) next to the app.
- **Room sensor:** create `devices.json` with `python -m tinytuya wizard` and put it next to the app.

## Web access and privacy
The web dashboard listens on `127.0.0.1` (this PC only) on port 3754. To open it from your phone, set
`"web_host": "0.0.0.0"` in `dashboard_config.json` and restart.

**There is no password.** Anyone who can reach it can read your process logs and sensor history and
switch the Smart Screen. Only use `0.0.0.0` on a network you trust, and never forward the port to the internet.

`dashboard_config.json`, `devices.json` (contains device keys), logs and `sensor_history/` are private.
They are listed in `.gitignore`; do not upload them or share them in bug reports.

## Keep the PC awake
`keep_awake.py` stops Windows from sleeping while it runs. Add it with *Add Process* (needs Python installed).

## License
GPL-3.0, see `LICENSE`. Third-party components are listed in `THIRD_PARTY.md`.
