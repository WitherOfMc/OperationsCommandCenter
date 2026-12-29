"""Keeps Windows from going to sleep while this script runs. The display may still turn off."""
import ctypes
import time

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001

if not ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED):
    raise SystemExit("Windows refused the keep-awake request.")

# Windows drops the request automatically when this process is stopped.
while True:
    time.sleep(3600)
