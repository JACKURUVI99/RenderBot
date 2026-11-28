"""Builds RenderBot_Phase2.ipynb, reusing the tested GPU setup cells."""
import json
from pathlib import Path

HERE = Path(__file__).parent
source = json.loads((HERE / "RenderBot_EEVEE_GPU.ipynb").read_text("utf-8"))
reused = ["".join(c["source"]) for c in source["cells"] if c["cell_type"] == "code"]
gpu_cell, install_cell, libraries_cell = reused[0], reused[1], reused[3]

intro = """# RenderBot: render an animation
1. **Runtime > Change runtime type > T4 GPU**
2. Set your options in cell 6
3. **Runtime > Run all**, then allow Google Drive access

Frames are saved in **My Drive > RenderBot > _job name_ > frames**.
For your own file, upload it there as **scene.blend** and set `JOB` to that folder name.
The first run of a new job name without a file uses a 24 frame test animation.

After a disconnect, **Run all** again with the same settings. Finished frames are skipped.
"""

script = "%%writefile /content/render_job.py\n" + (HERE / "render_job.py").read_text(encoding="utf-8")

drive = """# 5. Connect Google Drive
from google.colab import drive
drive.mount("/content/drive")
ROOT = "/content/drive/MyDrive/RenderBot"
"""

settings = """# 6. Settings  (0 or empty = use the value saved in your file)
JOB = "test"  #@param {type:"string"}
ENGINE = "CYCLES"  #@param ["CYCLES", "EEVEE", "WORKBENCH"]
SAMPLES = 64  #@param {type:"integer"}
SCENE = ""  #@param {type:"string"}
CAMERA = ""  #@param {type:"string"}
WIDTH = 0  #@param {type:"integer"}
HEIGHT = 0  #@param {type:"integer"}
START_FRAME = -1  #@param {type:"integer"}
END_FRAME = -1  #@param {type:"integer"}
FPS = 0  #@param {type:"number"}
FORMAT = "PNG"  #@param ["PNG", "EXR"]
DENOISE = True  #@param {type:"boolean"}
RESTART = False  #@param {type:"boolean"}
"""

prepare = """# 7. Read the .blend file
import json, os, re, shutil, subprocess

if not re.fullmatch(r"[\\w\\- ]+", JOB):
    raise SystemExit("JOB may only use letters, numbers, spaces, - and _")
JOB_DIR = f"{ROOT}/{JOB}"
WORK_DIR = "/content/work"
os.makedirs(JOB_DIR, exist_ok=True)
os.makedirs(WORK_DIR, exist_ok=True)

env = dict(os.environ)
env["LD_LIBRARY_PATH"] = LIBS + ":" + env.get("LD_LIBRARY_PATH", "")
env["__EGL_VENDOR_LIBRARY_FILENAMES"] = f"{LIBS}/10_nvidia.json"

def blender(command, blend=None):
    args = [BLENDER, "-b", "--gpu-backend", "opengl"] + ([blend] if blend else [])
    return args + ["--python-exit-code", "1", "--python", "/content/render_job.py", "--",
                   command, "--job", JOB_DIR, "--work", WORK_DIR]

def run_quietly(command, blend=None):
    done = subprocess.run(blender(command, blend), env=env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=900)
    if done.returncode:
        raise SystemExit(done.stdout[-2000:] + done.stderr[-2000:])

if not os.path.exists(f"{JOB_DIR}/scene.blend"):
    if JOB != "test":
        raise SystemExit(f"Upload your file as My Drive > RenderBot > {JOB} > scene.blend")
    run_quietly("make-test")

# Render from the fast local disk, not from Drive
BLEND = f"{WORK_DIR}/scene.blend"
shutil.copyfile(f"{JOB_DIR}/scene.blend", BLEND)
run_quietly("inspect", BLEND)
info = json.load(open(f"{JOB_DIR}/scene_info.json"))
for s in info["scenes"]:
    print(f"Scene '{s['name']}': cameras {s['cameras']}, {s['width']}x{s['height']}, "
          f"{s['fps']} fps, frames {s['frame_start']}-{s['frame_end']}")
if info["missing_files"]:
    print("\\nWARNING: missing files. In Blender use File > External Data > Pack Resources:")
    print("\\n".join(info["missing_files"]))
"""

render = """# 8. Render
job = dict(scene=SCENE, camera=CAMERA, engine=ENGINE, samples=max(0, SAMPLES), width=max(0, WIDTH),
           height=max(0, HEIGHT), frame_start=START_FRAME, frame_end=END_FRAME, fps=FPS,
           format=FORMAT, denoise=DENOISE, restart=RESTART)
with open(f"{JOB_DIR}/job.json", "w") as f:
    json.dump(job, f, indent=1)

times, outcome = [], None
log_path = f"{WORK_DIR}/render_log.txt"
process = subprocess.Popen(blender("render", BLEND), env=env, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
try:
    with open(log_path, "w", encoding="utf-8") as log:
        for line in process.stdout:
            log.write(line)
            if not line.startswith("RB "):
                continue
            event = json.loads(line[3:])
            if event["type"] == "start":
                print(f"{event['total']} frames, {event['skipped']} already done")
            elif event["type"] == "frame":
                times.append(event["seconds"])
                left = (event["total"] - event["done"]) * sum(times[-5:]) / len(times[-5:])
                print(f"{event['done'] / event['total']:6.1%}  frame {event['frame']}  "
                      f"{event['seconds']}s  about {int(left // 60)}m {int(left % 60)}s left")
            elif event["type"] == "end":
                outcome = event["state"]
            elif event["type"] == "error":
                outcome = "error: " + event["message"]
    process.wait()
finally:
    if process.poll() is None:
        process.kill()
    shutil.copyfile(log_path, f"{JOB_DIR}/render_log.txt")

if outcome is None:
    outcome = f"error: Blender stopped unexpectedly (code {process.returncode}). See render_log.txt"
print("\\nResult:", outcome)
"""

save = """# 9. Finish saving to Drive
from google.colab import drive
drive.flush_and_unmount()
print("Saved to Drive.")
"""


def cell(kind, text):
    data = {"cell_type": kind, "metadata": {}, "source": text.strip("\n").splitlines(keepends=True)}
    if kind == "code":
        data.update(execution_count=None, outputs=[])
    return data


source["cells"] = [cell("markdown", intro)] + [cell("code", c) for c in (
    gpu_cell, install_cell, libraries_cell.replace("# 4.", "# 3."),
    script, drive, settings, prepare, render, save)]
(HERE / "RenderBot_Phase2.ipynb").write_text(json.dumps(source, indent=1), encoding="utf-8")
print("Built RenderBot_Phase2.ipynb")
