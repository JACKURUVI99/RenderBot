"""Builds RenderBot_Phase1.ipynb, embedding render_test.py."""
import json
from pathlib import Path

HERE = Path(__file__).parent

intro = """# RenderBot: Phase 1 test
1. **Runtime > Change runtime type > GPU**
2. **Runtime > Run all**
3. Download `renderbot_phase1.zip` at the end
"""

gpu = """# 1. Check the GPU
import shutil, subprocess
if not shutil.which("nvidia-smi"):
    raise SystemExit("No GPU. Use Runtime > Change runtime type > GPU, then Run all.")
GPU = subprocess.check_output(
    ["nvidia-smi", "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader"], text=True).strip()
print(GPU)
"""

install = """# 2. Install Blender (a few minutes)
import hashlib, os, subprocess, urllib.request

BLENDER_VERSION = "5.0.1"  #@param {type:"string"}

subprocess.run("apt-get -qq update && apt-get -qq install -y libegl1 libgl1 libvulkan1 libxi6 libxxf86vm1 "
               "libxfixes3 libxrender1 libxkbcommon0 libsm6 xvfb xauth > /dev/null", shell=True, check=True)

series = ".".join(BLENDER_VERSION.split(".")[:2])
name = f"blender-{BLENDER_VERSION}-linux-x64"
mirrors = ["https://download.blender.org/release", "https://mirror.blender.org/release",
           "https://ftp.nluug.nl/pub/graphics/blender/release"]

def fetch(url, path):
    subprocess.run(["wget", "-q", "-O", path, url], check=True)

BLENDER = f"/content/{name}/blender"
if not os.path.exists(BLENDER):
    for mirror in mirrors:
        try:
            base = f"{mirror}/Blender{series}"
            fetch(f"{base}/{name}.tar.xz", "/content/blender.tar.xz")
            fetch(f"{base}/blender-{BLENDER_VERSION}.sha256", "/content/blender.sha256")
        except subprocess.CalledProcessError:
            print("Failed:", mirror)
            continue
        expected = next(l.split()[0] for l in open("/content/blender.sha256") if l.strip().endswith(name + ".tar.xz"))
        digest = hashlib.sha256()
        with open("/content/blender.tar.xz", "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                digest.update(block)
        if digest.hexdigest() != expected:
            raise SystemExit("Checksum mismatch. Download stopped.")
        subprocess.run(["tar", "-xf", "/content/blender.tar.xz", "-C", "/content"], check=True)
        break
    else:
        raise SystemExit("Blender download failed on every mirror.")
print(subprocess.check_output([BLENDER, "--version"], text=True).splitlines()[0])
"""

script = "%%writefile /content/render_test.py\n" + (HERE / "render_test.py").read_text(encoding="utf-8")

upload = """# 4. Optional: test your own file (leave unticked for the built-in scene)
USE_MY_FILE = False  #@param {type:"boolean"}
SAMPLES = 64  #@param {type:"integer"}

BLEND = None
if USE_MY_FILE:
    from google.colab import files
    os.makedirs("/content/input", exist_ok=True)
    os.chdir("/content/input")
    uploaded = files.upload()
    os.chdir("/content")
    BLEND = next((f"/content/input/{n}" for n in uploaded if n.lower().endswith(".blend")), None)
    if not BLEND:
        raise SystemExit("Choose a .blend file.")
"""

run = """# 5. Render with all three engines
import json, shutil, subprocess

OUT = "/content/renderbot_phase1"
shutil.rmtree(OUT, ignore_errors=True)
SOFTWARE = ("llvmpipe", "softpipe", "swiftshader", "software")

def attempt(engine, mode):
    folder = f"{OUT}/{engine.lower()}/{mode}"
    os.makedirs(folder)
    command = [BLENDER, "-b"]
    if mode == "vulkan":
        command += ["--gpu-backend", "vulkan"]
    if mode == "xvfb":  # virtual display: Blender runs with a window instead of -b
        command = ["xvfb-run", "-a", "-s", "-screen 0 1280x720x24", BLENDER]
    if BLEND:
        command.append(BLEND)
    command += ["--python-exit-code", "1", "--python", "/content/render_test.py"]
    if mode == "xvfb":
        command += ["--python-expr", "import os; os._exit(0)"]  # close the window afterwards
    command += ["--", "--engine", engine, "--out", folder, "--samples", str(SAMPLES)]

    code, log = None, ""
    with open(f"{folder}/log.txt", "w") as f:
        try:
            code = subprocess.run(command, stdout=f, stderr=subprocess.STDOUT, timeout=600).returncode
        except subprocess.TimeoutExpired:
            log = "Timed out after 10 minutes"
    path = f"{folder}/{engine.lower()}.json"
    if os.path.exists(path):
        result = json.load(open(path))
    else:
        tail = open(f"{folder}/log.txt", errors="replace").read()[-600:]
        result = {"engine": engine, "ok": False, "error": log or f"Blender exited with code {code}: {tail}"}
    result["mode"] = mode
    result["software"] = any(s in result.get("device", "").lower() for s in SOFTWARE)
    return result

results = []
for engine in ("CYCLES", "EEVEE", "WORKBENCH"):
    for mode in (["default"] if engine == "CYCLES" else ["default", "vulkan", "xvfb"]):
        result = attempt(engine, mode)
        results.append(result)
        status = "FAILED" if not result["ok"] else "CPU ONLY" if result["software"] else "OK"
        print(f"{engine:10} {mode:8} {status:9} {result.get('seconds', '-')}s  {result.get('device', result.get('error', ''))}")
        if result["ok"] and not result["software"]:
            break

with open(f"{OUT}/results.json", "w") as f:
    json.dump({"gpu": GPU, "blender": BLENDER_VERSION, "own_file": bool(BLEND), "results": results}, f, indent=2)
"""

report = """# 6. Show the images and download the report
from IPython.display import Image, display
from google.colab import files

for result in results:
    if result["ok"]:
        print(result["engine"], result["mode"])
        display(Image(result["image"]))

shutil.make_archive("/content/renderbot_phase1", "zip", OUT)
files.download("/content/renderbot_phase1.zip")
"""


def cell(kind, text):
    data = {"cell_type": kind, "metadata": {}, "source": text.strip("\n").splitlines(keepends=True)}
    if kind == "code":
        data.update(execution_count=None, outputs=[])
    return data


notebook = {
    "nbformat": 4,
    "nbformat_minor": 0,
    "metadata": {
        "accelerator": "GPU",
        "colab": {"provenance": []},
        "kernelspec": {"name": "python3", "display_name": "Python 3"},
    },
    "cells": [cell("markdown", intro)] + [cell("code", c) for c in (gpu, install, script, upload, run, report)],
}
(HERE / "RenderBot_Phase1.ipynb").write_text(json.dumps(notebook, indent=1), encoding="utf-8")
print("Built RenderBot_Phase1.ipynb")
