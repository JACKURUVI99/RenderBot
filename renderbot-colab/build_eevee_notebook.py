"""Builds RenderBot_EEVEE_GPU.ipynb, reusing cells from the Phase 1 notebook."""
import json
from pathlib import Path

HERE = Path(__file__).parent
phase1 = json.loads((HERE / "RenderBot_Phase1.ipynb").read_text("utf-8"))
reused = ["".join(c["source"]) for c in phase1["cells"] if c["cell_type"] == "code"]
gpu_cell, install_cell, script_cell = reused[:3]

intro = """# RenderBot: EEVEE on GPU test
1. **Runtime > Change runtime type > GPU**
2. **Runtime > Run all**
3. Download `renderbot_eevee.zip` at the end

This adds NVIDIA's graphics libraries to this temporary Colab session only, from nvidia.com.
"""

libraries = r"""# 4. Get NVIDIA's graphics libraries, matching the Colab driver
import glob, hashlib, json, os, re, shutil, subprocess

version = GPU.splitlines()[0].split(",")[1].strip()
if not re.fullmatch(r"[0-9.]+", version):
    raise SystemExit(f"Unexpected driver version: {version}")
package = f"NVIDIA-Linux-x86_64-{version}.run"
url = f"https://us.download.nvidia.com/XFree86/Linux-x86_64/{version}/{package}"
WORK, LIBS = "/content/nvwork", "/content/nvgl"
os.makedirs(WORK, exist_ok=True)

subprocess.run("apt-get -qq install -y mesa-utils-extra vulkan-tools > /dev/null", shell=True, check=True)
for target, source in ((package, url), (package + ".sha256sum", url + ".sha256sum")):
    if subprocess.run(["wget", "-q", "-O", f"{WORK}/{target}", source]).returncode:
        raise SystemExit(f"Could not download {source}")
expected = open(f"{WORK}/{package}.sha256sum").read().split()[0]
digest = hashlib.sha256()
with open(f"{WORK}/{package}", "rb") as f:
    for block in iter(lambda: f.read(1 << 20), b""):
        digest.update(block)
if digest.hexdigest() != expected:
    raise SystemExit("Checksum mismatch. Stopped.")

# Unpack only. Nothing is installed and the kernel driver is not touched.
extracted = f"{WORK}/extracted"
shutil.rmtree(extracted, ignore_errors=True)
subprocess.run(["sh", f"{WORK}/{package}", "--extract-only", "--target", extracted], check=True, cwd=WORK)

# Copy only the libraries Colab is missing, so its own CUDA libraries stay in use
present = subprocess.check_output(["ldconfig", "-p"], text=True)
shutil.rmtree(LIBS, ignore_errors=True)
os.makedirs(LIBS)
copied = []
for path in glob.glob(f"{extracted}/*.so*"):
    name = os.path.basename(path)
    if not name.startswith(("libEGL_nvidia", "libGLX_nvidia", "libGLESv1_CM_nvidia", "libGLESv2_nvidia", "libnvidia-")):
        continue
    stem = name.split(".so")[0] + ".so"
    if re.search(re.escape(stem) + r"[.0-9]* ", present):
        continue
    shutil.copy(path, f"{LIBS}/{name}")
    copied.append(name)
    # Create the short names that programs look for, such as libEGL_nvidia.so.0
    header = subprocess.run(["readelf", "-d", path], capture_output=True, text=True).stdout
    soname = re.search(r"SONAME.*\[(.+?)\]", header)
    if soname and soname.group(1) != name and not os.path.lexists(f"{LIBS}/{soname.group(1)}"):
        os.symlink(name, f"{LIBS}/{soname.group(1)}")
print(len(copied), "libraries added")

# Tell EGL and Vulkan where the NVIDIA driver is
def write_json(path, library, **extra):
    with open(path, "w") as f:
        json.dump({"file_format_version": "1.0.0", "ICD": {"library_path": library, **extra}}, f)

write_json(f"{LIBS}/10_nvidia.json", f"{LIBS}/libEGL_nvidia.so.0")
for kind in ("EGL", "GLX"):
    write_json(f"{LIBS}/vulkan_{kind}.json", f"{LIBS}/lib{kind}_nvidia.so.0", api_version="1.3.0")
"""

run = """# 5. Render EEVEE and Workbench on the GPU
OUT = "/content/renderbot_eevee"
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)
SOFTWARE = ("llvmpipe", "softpipe", "swiftshader", "software")

def environment(vulkan):
    env = dict(os.environ)
    env["LD_LIBRARY_PATH"] = LIBS + ":" + env.get("LD_LIBRARY_PATH", "")
    env["__EGL_VENDOR_LIBRARY_FILENAMES"] = f"{LIBS}/10_nvidia.json"
    env["VK_DRIVER_FILES"] = env["VK_ICD_FILENAMES"] = f"{LIBS}/vulkan_{vulkan}.json"
    return env

# Save facts about the graphics setup, in case the render still fails
checks = {
    "devices.txt": "ls -l /dev/nvidia* /dev/dri; env | grep -i nvidia; ls " + LIBS,
    "eglinfo.txt": "eglinfo -B",
    "vulkan_EGL.txt": "vulkaninfo --summary",
    "vulkan_GLX.txt": "vulkaninfo --summary",
}
for filename, command in checks.items():
    with open(f"{OUT}/{filename}", "w") as f:
        try:
            subprocess.run(command, shell=True, stdout=f, stderr=subprocess.STDOUT, timeout=60,
                           env=environment("GLX" if "GLX" in filename else "EGL"))
        except subprocess.TimeoutExpired:
            f.write("Timed out")

MODES = {"opengl": ("opengl", "EGL"), "vulkan-egl": ("vulkan", "EGL"), "vulkan-glx": ("vulkan", "GLX")}
results = []
for engine in ("EEVEE", "WORKBENCH"):
    for mode, (backend, vulkan) in MODES.items():
        folder = f"{OUT}/{engine.lower()}/{mode}"
        os.makedirs(folder)
        command = [BLENDER, "-b", "--gpu-backend", backend, "--python-exit-code", "1",
                   "--python", "/content/render_test.py", "--",
                   "--engine", engine, "--out", folder, "--samples", "64"]
        error = None
        with open(f"{folder}/log.txt", "w") as f:
            try:
                code = subprocess.run(command, stdout=f, stderr=subprocess.STDOUT,
                                      timeout=600, env=environment(vulkan)).returncode
                error = f"Blender exited with code {code}"
            except subprocess.TimeoutExpired:
                error = "Timed out after 10 minutes"
        path = f"{folder}/{engine.lower()}.json"
        result = json.load(open(path)) if os.path.exists(path) else {"engine": engine, "ok": False, "error": error}
        result["mode"] = mode
        result["software"] = any(s in result.get("device", "").lower() for s in SOFTWARE)
        results.append(result)
        status = "FAILED" if not result["ok"] else "CPU ONLY" if result["software"] else "GPU OK"
        print(f"{engine:10} {mode:11} {status:9} {result.get('seconds', '-')}s  {result.get('device', result.get('error', ''))}")
        if status == "GPU OK":
            break

with open(f"{OUT}/results.json", "w") as f:
    json.dump({"gpu": GPU, "blender": BLENDER_VERSION, "added": copied, "results": results}, f, indent=2)
"""

report = """# 6. Show the images and download the report
from IPython.display import Image, display
from google.colab import files

for result in results:
    if result["ok"]:
        print(result["engine"], result["mode"], "CPU" if result["software"] else "GPU")
        display(Image(result["image"]))

shutil.make_archive("/content/renderbot_eevee", "zip", OUT)
files.download("/content/renderbot_eevee.zip")
"""


def cell(kind, text):
    data = {"cell_type": kind, "metadata": {}, "source": text.strip("\n").splitlines(keepends=True)}
    if kind == "code":
        data.update(execution_count=None, outputs=[])
    return data


phase1["cells"] = [cell("markdown", intro)] + [
    cell("code", c) for c in (gpu_cell, install_cell, script_cell, libraries, run, report)]
(HERE / "RenderBot_EEVEE_GPU.ipynb").write_text(json.dumps(phase1, indent=1), encoding="utf-8")
print("Built RenderBot_EEVEE_GPU.ipynb")
