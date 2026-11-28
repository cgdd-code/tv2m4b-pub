"""Startskript (wird auch von PyInstaller als Einstiegspunkt verwendet)."""

import multiprocessing
import sys

from tv2m4b.gui.app import main

if __name__ == "__main__":
    multiprocessing.freeze_support()  # nötig für gebündelte Apps
    sys.exit(main())
