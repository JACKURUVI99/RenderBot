"""End to end test without Google: app logic + app notebook + local Blender.

A local folder stands in for Google Drive.  Run:  python tests/test_flow.py
Needs Blender and an NVIDIA GPU on this PC.
"""
import contextlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "renderbot-app"
sys.path.insert(0, str(APP))

from backend import Renderer, clean_settings, find_blender, inspect_blend  # noqa: E402
from drive import LocalDrive, file_md5  # noqa: E402

work = Path(tempfile.mkdtemp(prefix="renderbot-test-"))
drive_dir, out, config = work / "drive", work / "out", work / "config"
out.mkdir()
blender = find_blender()
failures = []


def check(label, condition, detail=""):
    print("PASS" if condition else "FAIL", label, "" if condition else detail)
    if not condition:
        failures.append(label)


def wait_for(renderer, phases, seconds=120):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if renderer.status()["phase"] in phases:
            return True
        time.sleep(0.2)
    return False


cells = ["".join(c["source"]) for c in json.loads((APP / "RenderBot.ipynb").read_text("utf-8"))["cells"]
         if c["cell_type"] == "code"]
for number, source in enumerate(cells, 1):
    compile(source.split("\n", 1)[1] if source.startswith("%%") else source, f"cell{number}", "exec")
check("notebook cells compile", len(cells) == 8)


def notebook():
    """Run the job cells of the app notebook, as Colab would."""
    scope = {"ROOT": (drive_dir / "RenderBot").as_posix(), "BLENDER": blender, "LIBS": str(work / "libs")}
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        for source in cells[5:7]:
            source = (source.replace("/content/render_job.py", (APP / "render_job.py").as_posix())
                            .replace("/content/work", (work / "colab").as_posix()))
            exec(source, scope)
    return scope, output.getvalue()


# A test .blend, as the user's own file
subprocess.run([blender, "-b", "--factory-startup", "--python-exit-code", "1", "--python",
                str(APP / "render_job.py"), "--", "make-test", "--job", str(work)],
               check=True, capture_output=True)
blend = work / "my shot (v2).blend"
shutil.move(work / "scene.blend", blend)

info = inspect_blend(blender, blend)
scene = info["scenes"][0]
check("file is read locally", scene["cameras"] == ["Camera"] and scene["frame_end"] == 24, info)

raw = {"engine": "EEVEE", "format": "PNG", "samples": 4, "scene": scene["name"], "camera": "",
       "width": 160, "height": 90, "fps": 24, "start": 3, "end": 8}
for label, bad in (("end before start", {"end": 1}), ("unknown engine", {"engine": "X"}),
                   ("too many samples", {"samples": 99999})):
    try:
        clean_settings(dict(raw, **bad))
        check(f"rejects {label}", False)
    except ValueError:
        check(f"rejects {label}", True)

renderer = Renderer(LocalDrive(drive_dir), config, interval=0.2)
renderer.start(blend, out, clean_settings(raw), mp4=False)
check("upload then waits for Colab", wait_for(renderer, ["waiting"]), renderer.status())

scope, text = notebook()
check("notebook renders the job", scope["outcome"] == "done", text)
check("app reaches done", wait_for(renderer, ["done"]), renderer.status())
status = renderer.status()
saved = Path(status["folder"])
frames = sorted(p.name for p in saved.iterdir())
check("6 frames downloaded", frames == [f"frame_{n:05d}.png" for n in range(3, 9)], frames)
records = json.loads((drive_dir / "RenderBot" / status["job"] / "progress.json").read_text())["frames"]
check("checksums match", all(file_md5(saved / r["file"]) == r["md5"] for r in records.values()))

# Reopening the app picks up the same job
second = Renderer(LocalDrive(drive_dir), config, interval=0.2)
check("reopened app resumes", second.resume() and wait_for(second, ["done"]), second.status())

# A half synced frame must not be accepted
renderer.clear()
check("New clears the job", renderer.status() == {"phase": "idle"} and not renderer.resume())
time.sleep(1.1)  # job names contain the time
renderer.start(blend, out, clean_settings(dict(raw, engine="WORKBENCH", end=4)), mp4=False)
wait_for(renderer, ["waiting"])
renderer._cancel.set()
renderer._thread.join()
scope, text = notebook()
job_dir = drive_dir / "RenderBot" / renderer.job["job"]
frame = job_dir / "frames" / "frame_00004.png"
whole = frame.read_bytes()
frame.write_bytes(whole[:100])
renderer._launch(renderer._monitor)
time.sleep(1.5)
local = Path(renderer.job["folder"])
check("partial frame is not saved", not (local / frame.name).exists() and renderer.status()["phase"] != "done",
      renderer.status())
frame.write_bytes(whole)
check("saved once complete", wait_for(renderer, ["done"]) and (local / frame.name).exists(), renderer.status())

# Stop before Colab starts: the notebook must not render it
renderer.clear()
time.sleep(1.1)
renderer.start(blend, out, clean_settings(raw), mp4=False)
wait_for(renderer, ["waiting"])
renderer.stop()
job_dir = drive_dir / "RenderBot" / renderer.job["job"]
sys.modules["time"].sleep(0.1)
source = cells[5].replace("time.time() + 180", "time.time() - 1")
try:
    with contextlib.redirect_stdout(io.StringIO()):
        exec(source, {"ROOT": (drive_dir / "RenderBot").as_posix(), "BLENDER": blender, "LIBS": ""})
    check("stopped job is ignored", False)
except SystemExit:
    check("stopped job is ignored", not (job_dir / "progress.json").exists())

renderer.clear()
shutil.rmtree(work, ignore_errors=True)
print("FAILURES:", failures or "none")
sys.exit(1 if failures else 0)
