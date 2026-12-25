"""Entry of the packaged app's window (ACRMapGenerator.exe): gui/app.py imports relatively, so it cannot be the script."""

import os
import sys
from pathlib import Path

from acr_map_generator.gui.app import main

# A project file opened with a double click starts the app in the project's folder, and Windows would not let that
# folder be moved or deleted while the app is open: go to the program's own, as from the Start menu.
sys.argv[1:] = [os.path.abspath(a) for a in sys.argv[1:]]
os.chdir(Path(sys.executable).parent)
main()
