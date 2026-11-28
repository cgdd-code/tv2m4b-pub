"""Gemeinsame Test-Hilfen."""

import math
import shutil
import struct
import subprocess
import wave
from pathlib import Path

import pytest


@pytest.fixture
def m4b_file(tmp_path: Path) -> Path:
    """Kurze HE-AAC-v2-M4B-Datei (90 s Ton) – erzeugt mit afconvert wie im Programm."""
    if not shutil.which("afconvert"):
        pytest.skip("afconvert nur unter macOS verfügbar")
    wav = tmp_path / "tone.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(48000)
        period = b"".join(struct.pack("<hh", int(4000 * math.sin(i / 48 * 2 * math.pi)), 0) for i in range(48))
        w.writeframes(period * (1000 * 90))
    out = tmp_path / "tone.m4b"
    subprocess.run(["afconvert", str(wav), "-o", str(out), "-f", "m4bf", "-d", "aacp", "-b", "48000", "-s", "3"],
                   check=True)
    return out
