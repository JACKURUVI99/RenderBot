"""Checks the installed packages: Google libraries load, and MP4 creation works.

Run with the app's Python:  .venv\\Scripts\\python tests\\test_parts.py
"""
import struct
import sys
import tempfile
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "renderbot-app"))
from backend import Renderer  # noqa: E402
from drive import GoogleDrive, LocalDrive  # noqa: E402

failures = []


def check(label, condition, detail=""):
    print("PASS" if condition else "FAIL", label, "" if condition else detail)
    if not condition:
        failures.append(label)


def png(path, shade):
    """A tiny solid grey 33x17 PNG (odd size, to test padding)."""
    width, height = 33, 17
    rows = b"".join(b"\x00" + bytes([shade] * 3 * width) for _ in range(height))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


with tempfile.TemporaryDirectory() as folder:
    folder = Path(folder)
    google = GoogleDrive(folder)
    check("Google libraries load", google.signed_in() is False and not google.has_client())

    frames = folder / "job"
    frames.mkdir()
    for n in range(5, 17):
        png(frames / f"frame_{n:05d}.png", n * 15)
    renderer = Renderer(LocalDrive(folder / "drive"), folder / "config")
    renderer.job = {"job": "job", "folder": str(frames)}
    error = renderer._make_mp4(5, 24)
    video = frames / "job.mp4"
    check("MP4 is created", error is None and video.exists() and video.stat().st_size > 500, error)

print("FAILURES:", failures or "none")
sys.exit(1 if failures else 0)
