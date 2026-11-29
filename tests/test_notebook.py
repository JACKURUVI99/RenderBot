"""Runs steps 2 and 3 of RenderBot.ipynb on this PC, with Colab replaced by stand-ins.

Needs Blender, an NVIDIA GPU and ipywidgets:
  python tests/test_notebook.py [folder with ipywidgets]
"""
import contextlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import types
from pathlib import Path

if len(sys.argv) > 1:
    sys.path.insert(0, sys.argv[1])
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "renderbot-app"))
from backend import find_blender  # noqa: E402

import imageio_ffmpeg  # noqa: E402  (stands in for Colab's ffmpeg)

failures = []


def check(label, condition, detail=""):
    print("PASS" if condition else "FAIL", label, "" if condition else str(detail)[-1500:])
    if not condition:
        failures.append(label)


content = Path(tempfile.mkdtemp(prefix="rb-colab-"))
blender = find_blender()
shutil.copyfile(ROOT / "renderbot-colab" / "render_job.py", content / "render_job.py")
subprocess.run([blender, "-b", "--factory-startup", "--python-exit-code", "1", "--python",
                str(content / "render_job.py"), "--", "make-test", "--job", str(content)],
               check=True, capture_output=True)
test_blend = content / "turn table.blend"
shutil.move(content / "scene.blend", test_blend)

# ---- stand-ins for google.colab ----
downloads, mounts = [], []


def upload():
    shutil.copyfile(test_blend, Path.cwd() / test_blend.name)
    return {test_blend.name: b""}


def mount(path):
    mounts.append(path)
    (content / "drive" / "MyDrive").mkdir(parents=True, exist_ok=True)


colab = types.ModuleType("google.colab")
colab.files = types.SimpleNamespace(upload=upload, download=lambda p: downloads.append(Path(p).name))
colab.drive = types.SimpleNamespace(mount=mount)
sys.modules.setdefault("google", types.ModuleType("google"))
sys.modules["google.colab"] = colab

cells = ["".join(c["source"]) for c in json.loads((ROOT / "RenderBot.ipynb").read_text("utf-8"))["cells"]
         if c["cell_type"] == "code"]
for number, source in enumerate(cells, 1):
    compile(source, f"step{number}", "exec")
check("notebook has 3 steps that compile", len(cells) == 3)
check("render script is embedded", (ROOT / "renderbot-colab" / "render_job.py").read_text("utf-8")[:200]
      in eval(cells[0].split(".write(", 1)[1].rsplit(")", 1)[0].rsplit(")", 1)[0]))


def local(source):
    source = source.replace('os.chdir("/content")', f"os.chdir({str(content)!r})")
    source = source.replace("/content/", content.as_posix() + "/")
    return source.replace('FFMPEG = "ffmpeg"', f"FFMPEG = {imageio_ffmpeg.get_ffmpeg_exe()!r}")


def run(step, scope, **params):
    source = local(cells[step - 1])
    for name, value in params.items():
        source = "\n".join(f"{name} = {value!r}" if line.startswith(f"{name} = ") else line
                           for line in source.splitlines())
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        exec(source, scope)
    return output.getvalue()


scope = {"BLENDER": blender, "LIBS": str(content / "libs"), "display": lambda *a: None}
run(2, scope)
job_dir = Path(scope["JOB_DIR"])
check("upload goes to Drive job folder", mounts and job_dir == content / "drive/MyDrive/RenderBot/turn_table",
      job_dir)
check("settings filled from file", (scope["width_box"].value, scope["end_box"].value, scope["engine_box"].value,
                                    scope["camera_box"].value) == (640, 24, "EEVEE", ""),  # Blender 5 default
      (scope["width_box"].value, scope["end_box"].value, scope["engine_box"].value))
scope["engine_box"].value = "Workbench"
check("Workbench sample levels", list(scope["samples_box"].options) == [1, 5, 8, 11, 16, 32]
      and scope["denoise_box"].disabled)
scope["engine_box"].value = "EEVEE"
scope["samples_box"].value = 4
scope["width_box"].value, scope["height_box"].value = 160, 90
scope["start_box"].value, scope["end_box"].value = 3, 8

run(3, scope)
frames = sorted(p.name for p in (job_dir / "frames").iterdir())
check("6 frames rendered", frames == [f"frame_{n:05d}.png" for n in range(3, 9)], scope["status"].value)
check("each frame downloaded, then MP4", downloads == frames + ["turn_table.mp4"], downloads)
check("MP4 made", (job_dir / "turn_table.mp4").stat().st_size > 1000, scope["status"].value)
check("progress shows done", scope["frame_bar"].value == 6 and scope["status"].value.startswith("<b>Done"))

downloads.clear()
scope["end_box"].value = 10
run(3, scope)
check("resume renders only new frames", downloads[:2] == ["frame_00009.png", "frame_00010.png"]
      and "6 already done" not in scope["status"].value, downloads)

scope["samples_box"].value = 8
run(3, scope)
check("changed settings ask to start over", "Start over" in scope["status"].value, scope["status"].value)
scope["restart_box"].value = True
scope["each_box"].value, scope["mp4_box"].value, scope["zip_box"].value = False, False, True
downloads.clear()
run(3, scope)
check("start over renders again, ZIP download", scope["status"].value.startswith("<b>Done")
      and downloads == ["turn_table_frames.zip"] and not scope["restart_box"].value, (downloads, scope["status"].value))

scope["format_box"].value = "EXR"
check("MP4 disabled for EXR", scope["mp4_box"].disabled)

# Google Drive source, saved only in the session
drive_file = content / "drive/MyDrive/shots/turn table.blend"
drive_file.parent.mkdir(parents=True)
shutil.copyfile(test_blend, drive_file)
second = {"BLENDER": blender, "LIBS": str(content / "libs"), "display": lambda *a: None}
run(2, second, SOURCE="Google Drive", DRIVE_FILE="/MyDrive/shots/turn table.blend", SAVE_TO_DRIVE=False)
check("Drive source, local output", Path(second["JOB_DIR"]) == content / "renders/turn_table", second["JOB_DIR"])
try:
    run(2, dict(second), SOURCE="Google Drive", DRIVE_FILE="missing.blend")
    check("missing Drive file is reported", False)
except SystemExit as error:
    check("missing Drive file is reported", "No .blend file" in str(error))
second["start_box"].value, second["end_box"].value = 5, 2
try:
    run(3, second)
    check("end before start is refused", False)
except SystemExit as error:
    check("end before start is refused", "End is before Start" in str(error))

shutil.rmtree(content, ignore_errors=True)
print("FAILURES:", failures or "none")
sys.exit(1 if failures else 0)
