# Third-party components in the exe

| Component | License | Source |
|---|---|---|
| turing-smart-screen-python 3.10.0 | GPL-3.0 | https://github.com/mathoudebine/turing-smart-screen-python (copy attached to each release) |
| Roboto fonts | see `res/fonts/roboto/LICENSE.txt` in that source | same |
| PyQt6 | GPL-3.0 | https://pypi.org/project/PyQt6/ |
| Qt 6 | LGPL-3.0 / GPL-3.0 | https://download.qt.io/ |
| psutil | BSD-3-Clause | https://pypi.org/project/psutil/ |
| tinytuya | MIT | https://pypi.org/project/tinytuya/ |
| Pillow | MIT-CMU | https://pypi.org/project/pillow/ |
| pyserial | BSD-3-Clause | https://pypi.org/project/pyserial/ |
| NumPy | BSD-3-Clause | https://pypi.org/project/numpy/ |

The Smart Screen output uses the library unchanged; `hub.py` only replaces its port-opening method at run time.
