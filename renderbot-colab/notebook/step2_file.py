#@title 2. Choose your .blend file { display-mode: "form" }
#@markdown Choose where your file is, then run this cell.
SOURCE = "Upload from this PC"  #@param ["Upload from this PC", "Google Drive"]
#@markdown For Google Drive only: the file's path inside **My Drive**
DRIVE_FILE = "RenderBot/my_scene.blend"  #@param {type:"string"}
#@markdown Keep frames in Drive, so a render can continue after a disconnect
SAVE_TO_DRIVE = True  #@param {type:"boolean"}

import html
import json
import os
import re
import shutil
import subprocess

import ipywidgets as w
from IPython.display import HTML, display

if "BLENDER" not in globals():
    raise SystemExit("Run step 1 first.")

MY_DRIVE = "/content/drive/MyDrive"
UPLOADS = "/content/uploads"
WORK_DIR = "/content/work"

# ---- get the file ----
if SOURCE == "Google Drive" or SAVE_TO_DRIVE:
    from google.colab import drive
    if not os.path.isdir(MY_DRIVE):
        drive.mount("/content/drive")

if SOURCE == "Google Drive":
    # Accept "shots/a.blend", "/MyDrive/shots/a.blend" or "/content/drive/MyDrive/shots/a.blend"
    relative = DRIVE_FILE.strip().replace("\\", "/").lstrip("/")
    for prefix in ("content/drive/MyDrive/", "My Drive/", "MyDrive/"):
        if relative.startswith(prefix):
            relative = relative[len(prefix):]
            break
    SOURCE_PATH = f"{MY_DRIVE}/{relative}"
    if not relative.lower().endswith(".blend") or not os.path.isfile(SOURCE_PATH):
        raise SystemExit(f"No .blend file at My Drive/{relative}")
else:
    from google.colab import files
    shutil.rmtree(UPLOADS, ignore_errors=True)
    os.makedirs(UPLOADS)
    os.chdir(UPLOADS)  # the uploader saves into the current folder
    try:
        uploaded = files.upload()
    finally:
        os.chdir("/content")
    names = [name for name in uploaded if name.lower().endswith(".blend")]
    if not names:
        raise SystemExit("Choose a .blend file.")
    SOURCE_PATH = f"{UPLOADS}/{names[0]}"

NAME = re.sub(r"[^\w-]+", "_", os.path.splitext(os.path.basename(SOURCE_PATH))[0]).strip("_")[:60] or "render"
JOB_DIR = f"{MY_DRIVE}/RenderBot/{NAME}" if SAVE_TO_DRIVE else f"/content/renders/{NAME}"
os.makedirs(JOB_DIR, exist_ok=True)
os.makedirs(WORK_DIR, exist_ok=True)
BLEND = f"{WORK_DIR}/scene.blend"
shutil.copyfile(SOURCE_PATH, BLEND)  # render from the fast local disk, not from Drive

# ---- read scenes and cameras ----
env = dict(os.environ)
env["LD_LIBRARY_PATH"] = LIBS + ":" + env.get("LD_LIBRARY_PATH", "")
env["__EGL_VENDOR_LIBRARY_FILENAMES"] = f"{LIBS}/10_nvidia.json"


def blender(command):
    return [BLENDER, "-b", "--gpu-backend", "opengl", BLEND, "--python-exit-code", "1",
            "--python", "/content/render_job.py", "--", command, "--job", JOB_DIR, "--work", WORK_DIR]


done = subprocess.run(blender("inspect"), env=env, capture_output=True, text=True,
                      encoding="utf-8", errors="replace", timeout=900)
if done.returncode:
    raise SystemExit("Blender could not read this file:\n" + done.stdout[-1500:] + done.stderr[-1500:])
info = json.load(open(f"{JOB_DIR}/scene_info.json", encoding="utf-8"))
scenes = {s["name"]: s for s in info["scenes"]}

# ---- settings panel ----
ENGINE_NAMES = {"CYCLES": "Cycles", "BLENDER_EEVEE": "EEVEE", "BLENDER_EEVEE_NEXT": "EEVEE",
                "BLENDER_WORKBENCH": "Workbench"}
SAMPLE_STEPS = {"Cycles": [2 ** n for n in range(13)], "EEVEE": [2 ** n for n in range(13)],
                "Workbench": [1, 5, 8, 11, 16, 32]}  # Workbench has fixed anti-aliasing levels
DEFAULT_SAMPLES = {"Cycles": 128, "EEVEE": 64, "Workbench": 8}
label = {"description_width": "80px"}
small = w.Layout(width="210px")

scene_box = w.Dropdown(options=list(scenes), description="Scene", style=label)
camera_box = w.Dropdown(description="Camera", style=label)
width_box = w.BoundedIntText(min=4, max=32768, description="Width", style=label, layout=small)
height_box = w.BoundedIntText(min=4, max=32768, description="Height", style=label, layout=small)
fps_box = w.BoundedFloatText(min=1, max=240, description="FPS", style=label, layout=small)
start_box = w.BoundedIntText(min=0, max=1048574, description="Start", style=label, layout=small)
end_box = w.BoundedIntText(min=0, max=1048574, description="End", style=label, layout=small)
engine_box = w.ToggleButtons(options=["Cycles", "EEVEE", "Workbench"], description="Engine", style=label)
samples_box = w.SelectionSlider(options=SAMPLE_STEPS["Cycles"], description="Samples", style=label,
                                layout=w.Layout(width="440px"))
format_box = w.ToggleButtons(options=["PNG", "EXR"], description="Format", style=label)
denoise_box = w.Checkbox(value=True, description="Denoise (Cycles)")
mp4_box = w.Checkbox(value=True, description="Make MP4 (PNG only)")
each_box = w.Checkbox(value=True, description="Download each frame when it finishes")
zip_box = w.Checkbox(value=False, description="Download all frames as ZIP at the end")
restart_box = w.Checkbox(value=False, description="Start over (render every frame again)")


def on_engine(change=None):
    samples_box.options = SAMPLE_STEPS[engine_box.value]
    samples_box.value = DEFAULT_SAMPLES[engine_box.value]
    denoise_box.disabled = engine_box.value != "Cycles"


def on_scene(change=None):
    scene = scenes[scene_box.value]
    default = "Default" + (f" ({scene['camera']})" if scene["camera"] else "")
    # An empty value keeps the file's own camera, including cameras switched by markers
    camera_box.options = [(default, "")] + [(name, name) for name in scene["cameras"]]
    camera_box.value = ""
    width_box.value, height_box.value = scene["width"], scene["height"]
    fps_box.value = scene["fps"]
    start_box.value, end_box.value = scene["frame_start"], scene["frame_end"]
    engine_box.value = ENGINE_NAMES.get(scene["engine"], "Cycles")
    on_engine()


def on_format(change=None):
    mp4_box.disabled = format_box.value == "EXR"


scene_box.observe(on_scene, "value")
engine_box.observe(on_engine, "value")
format_box.observe(on_format, "value")
scene_box.value = info["active_scene"]
on_scene()

if info["missing_files"]:
    shown = "<br>".join(html.escape(p) for p in info["missing_files"][:20])
    display(HTML("<b style='color:#f28b82'>Missing files.</b> In Blender, use "
                 f"File &gt; External Data &gt; Pack Resources, then upload again:<br>{shown}"))
display(w.VBox([
    w.HTML(f"<b>{html.escape(os.path.basename(SOURCE_PATH))}</b>"),
    scene_box, camera_box,
    w.HBox([width_box, height_box, fps_box]),
    w.HBox([start_box, end_box]),
    engine_box, samples_box, format_box,
    denoise_box, mp4_box, each_box, zip_box, restart_box,
]))
print("Adjust the settings, then run step 3.")
