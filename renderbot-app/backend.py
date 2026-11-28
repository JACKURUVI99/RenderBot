"""RenderBot logic: read the .blend, send the job to Drive, follow progress, download frames."""
import json
import os
import re
import subprocess
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

from drive import file_md5

HERE = Path(__file__).parent
FRAME_NAME = re.compile(r"frame_\d{5,}\.(png|exr)")
ENGINES = ("CYCLES", "EEVEE", "WORKBENCH")


def find_blender():
    """The newest Blender installed on this PC, or None."""
    override = os.environ.get("RENDERBOT_BLENDER")
    if override:
        return override
    base = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Blender Foundation"
    found = list(base.glob("Blender */blender.exe"))
    version = lambda p: [int(n) for n in re.findall(r"\d+", p.parent.name)]
    return str(max(found, key=version)) if found else None


def inspect_blend(blender, blend):
    """Read scenes and cameras with the local Blender. Nothing is rendered."""
    with tempfile.TemporaryDirectory() as folder:
        command = [blender, "-b", "--factory-startup", "--disable-autoexec", str(blend),
                   "--python-exit-code", "1", "--python", str(HERE / "render_job.py"),
                   "--", "inspect", "--job", folder]
        done = subprocess.run(command, capture_output=True, timeout=300,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        info = Path(folder) / "scene_info.json"
        if done.returncode or not info.exists():
            raise RuntimeError("Blender could not read this file")
        return json.loads(info.read_text(encoding="utf-8"))


def clean_settings(raw):
    """Check what the window sent. 0 or -1 means: use the value saved in the file."""
    def number(key, default, low, high):
        value = raw.get(key)
        if value in (None, ""):
            return default
        value = int(float(value))
        if not low <= value <= high:
            raise ValueError(f"Check {key}")
        return value

    if raw.get("engine") not in ENGINES:
        raise ValueError("Choose an engine")
    if raw.get("format") not in ("PNG", "EXR"):
        raise ValueError("Choose a format")
    settings = {
        "engine": raw["engine"], "format": raw["format"],
        "scene": str(raw.get("scene") or ""), "camera": str(raw.get("camera") or ""),
        "samples": number("samples", 0, 0, 4096),
        "width": number("width", 0, 0, 32768), "height": number("height", 0, 0, 32768),
        "frame_start": number("start", -1, 0, 1048574), "frame_end": number("end", -1, 0, 1048574),
        "fps": float(raw.get("fps") or 0), "denoise": True, "restart": False,
    }
    if 0 <= settings["frame_end"] < settings["frame_start"]:
        raise ValueError("End is before Start")
    return settings


class Renderer:
    """One render job at a time. The window calls status() to follow it."""

    def __init__(self, drive, config_dir, interval=5.0):
        self.drive = drive
        self.interval = interval
        self.state_file = Path(config_dir) / "state.json"
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._thread = None
        self.job = None
        self._status = {"phase": "idle"}

    # ---- state shared with the window ----
    def status(self):
        with self._lock:
            return dict(self._status)

    def _set(self, **values):
        with self._lock:
            self._status.update(values)

    def _reset(self, **values):
        with self._lock:
            self._status = dict(values)

    # ---- actions ----
    def start(self, blend, out, settings, mp4):
        if self._thread and self._thread.is_alive():
            raise RuntimeError("A render is already running")
        blend, out = Path(blend), Path(out)
        if not blend.is_file():
            raise RuntimeError("The .blend file is missing")
        if not out.is_dir():
            raise RuntimeError("The save folder is missing")
        stem = re.sub(r"[^A-Za-z0-9_-]+", "_", blend.stem).strip("_")[:40] or "render"
        job_id = f"{stem}-{datetime.now():%Y%m%d-%H%M%S}"
        self.job = None
        mp4 = bool(mp4) and settings["format"] == "PNG"
        self._reset(phase="uploading", upload=0, job=job_id, folder=str(out / job_id),
                    engine=settings["engine"], frames=[], done=0, total=0)
        self._launch(self._submit, blend, out, job_id, settings, mp4)

    def resume(self):
        """Continue following the last job after the app was closed."""
        try:
            job = json.loads(self.state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        self.job = job
        self._reset(phase="waiting", job=job["job"], folder=job["folder"], engine=job["engine"],
                    frames=[], done=0, total=0)
        self._launch(self._monitor)
        return True

    def stop(self):
        if self.job:
            self.drive.write_text(self.job["drive_id"], "STOP", "stop")
        self._cancel.set()
        if self._thread:
            self._thread.join(timeout=30)  # so a late update cannot undo "stopped"
        self.state_file.unlink(missing_ok=True)
        self._set(phase="stopped", note="")

    def clear(self):
        self._cancel.set()
        if self._thread:
            self._thread.join(timeout=30)
        self.job = None
        self.state_file.unlink(missing_ok=True)
        self._reset(phase="idle")

    def _launch(self, target, *args):
        self._cancel = threading.Event()
        self._thread = threading.Thread(target=target, args=args, daemon=True)
        self._thread.start()

    # ---- background work ----
    def _submit(self, blend, out, job_id, settings, mp4):
        try:
            base = self.drive.folder(self.drive.root, "RenderBot")
            folder = self.drive.folder(base, job_id)

            def progress(part):
                if self._cancel.is_set():
                    raise InterruptedError
                self._set(upload=int(part * 100))

            self.drive.upload(folder, "scene.blend", blend, progress)
            job = dict(settings, source="app", created=time.time(), blend_size=blend.stat().st_size)
            # Written last: it tells the notebook that the upload is complete
            self.drive.write_text(folder, "job.json", json.dumps(job, indent=1))
            self.job = {"job": job_id, "drive_id": folder, "folder": str(out / job_id),
                        "engine": settings["engine"], "mp4": mp4}
            self.state_file.write_text(json.dumps(self.job), encoding="utf-8")
            if self._cancel.is_set():
                self.drive.write_text(folder, "STOP", "stop")
                return
            self._set(phase="waiting")
            self._monitor()
        except InterruptedError:
            self._set(phase="stopped")
        except Exception as error:
            self._set(phase="error", error=str(error))

    def _monitor(self):
        verified = {}  # frame number -> checksum already saved on this PC
        while not self._cancel.is_set():
            try:
                if self._poll(verified):
                    return
                self._set(note="")
            except Exception as error:  # network trouble: try again
                self._set(note=f"Retrying · {error}"[:140])
            self._cancel.wait(self.interval)

    def _poll(self, verified):
        """Read progress and fetch new frames. True once nothing more will happen."""
        folder = self.job["drive_id"]
        found = self.drive.find(folder, "progress.json")
        if not found:
            return False
        try:
            progress = json.loads(self.drive.read_text(found["id"]))
        except ValueError:
            return False  # still being written
        records = progress.get("frames", {})
        state = progress.get("state")
        total = progress.get("total", 0)
        first = progress.get("frame_start", 0)
        times = [r["seconds"] for r in list(records.values())[-5:]]
        eta = (total - len(records)) * sum(times) / len(times) if times else None

        def publish():
            self._set(
                phase="error" if state == "error" else "stopped" if state == "stopped" else "rendering",
                total=total, rendered=len(records), done=len(verified), current=progress.get("current"),
                sample=progress.get("sample"), eta=eta, error=progress.get("error"),
                frames=[{"n": n, "state": "saved" if n in verified else "rendered" if str(n) in records
                         else "now" if n == progress.get("current") else "todo"}
                        for n in range(first, first + min(total, 2000))])

        publish()
        waiting = [(int(n), r) for n, r in records.items() if verified.get(int(n)) != r["md5"]]
        if waiting:
            frames = self.drive.find(folder, "frames")
            listing = {}
            for item in (self.drive.list(frames["id"]) if frames else []):
                listing.setdefault(item["name"], item)  # newest first
            target_dir = Path(self.job["folder"])
            target_dir.mkdir(parents=True, exist_ok=True)
            for number, record in sorted(waiting):
                if self._cancel.is_set():
                    return True
                if self._fetch(listing, target_dir, record):
                    verified[number] = record["md5"]
                    publish()

        if state == "done" and total and len(verified) >= total:
            video_error = self._make_mp4(first, progress.get("fps") or 24) if self.job["mp4"] else None
            self._set(phase="done", eta=0, note=video_error or "")
            return True
        return state == "stopped" and len(verified) >= len(records)

    def _fetch(self, listing, target_dir, record):
        name = record["file"]
        if not FRAME_NAME.fullmatch(name):  # never let a Drive file choose another path
            raise RuntimeError("Unexpected frame name")
        target = target_dir / name
        if target.exists() and file_md5(target) == record["md5"]:
            return True
        item = listing.get(name)
        if not item or item["md5"] != record["md5"]:
            return False  # Drive has not finished syncing this frame
        part = target.with_name(name + ".part")
        self.drive.download(item["id"], part)
        if file_md5(part) != record["md5"]:
            part.unlink()
            return False
        os.replace(part, target)
        return True

    def _make_mp4(self, first, fps):
        """Join the PNG frames into a video. Returns an error text, or None."""
        self._set(note="MP4")
        try:
            import imageio_ffmpeg

            folder = Path(self.job["folder"])
            command = [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-framerate", str(fps),
                       "-start_number", str(first), "-i", str(folder / "frame_%05d.png"),
                       "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-c:v", "libx264", "-crf", "18",
                       "-pix_fmt", "yuv420p", str(folder / f"{self.job['job']}.mp4")]
            done = subprocess.run(command, capture_output=True,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return "MP4 failed" if done.returncode else None
        except Exception as error:
            return f"MP4 failed · {error}"[:140]
