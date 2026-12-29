# Operations Command Center

A Windows dashboard that starts, stops and monitors your local servers and scripts, with a web view,
optional Turing Smart Screen output and room temperature/humidity history.

## Features
- Start, stop and watch processes, with live logs and optional auto-restart
- Shared panels: two services in one spot, without logs
- Room sensor (Smart Life / Tuya) with hourly, per-day and continuous graphs
- Web dashboard, plus a `/screen` page to switch the Smart Screen on and off
- Minecraft client status and CPU temperature (via HWiNFO64)

## Download the exe
Open the **Actions** tab, pick the latest successful **Build Windows exe** run and download
`OperationsCommandCenter-windows` (you need to be signed in to GitHub). Pushing a tag such as `v1.0`
also creates a release with the exe.

Put the exe in its own folder. Settings, logs and sensor history are stored next to it.
The exe is not code-signed, so Windows SmartScreen may warn you the first time.

## Run from source
```
pip install -r requirements.txt
python hub.py
```

## Setup
- **Services:** click *Add Process*.
- **Smart Screen:** download [turing-smart-screen-python](https://github.com/mathoudebine/turing-smart-screen-python)
  next to the app, or choose its folder in Settings, then restart.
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
