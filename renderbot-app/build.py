"""Builds the app's files: ui.html, render_job.py and RenderBot.ipynb.

Run after changing the design, the window logic or the render script.
"""
import base64
import json
import re
import shutil
from pathlib import Path

HERE = Path(__file__).parent
UI = HERE.parent / "renderbot-ui"
COLAB = HERE.parent / "renderbot-colab"


def replace(text, old, new):
    if old not in text:
        raise SystemExit(f"The design changed; could not find: {old[:60]}")
    return text.replace(old, new, 1)


def data_uri(name):
    return "data:image/png;base64," + base64.b64encode((UI / "assets" / name).read_bytes()).decode()


def build_ui():
    html = (UI / "template.html").read_text(encoding="utf-8")
    html = html.replace("__SPRITE__", data_uri("logo-sprite.png")).replace("__ICON__", data_uri("logo.png"))
    html = replace(html, '<button class="btn filled" id="login">', '<button class="btn filled" id="login" disabled>')
    html = replace(html, '  <span class="chip">Demo</span>\n</section>',
                   '  <span class="chip" id="loginNote" role="status" hidden></span>\n</section>')
    html = replace(html, '    <span class="chip">Demo</span>\n    <div class="avatar" title="Demo account">',
                   '    <div class="avatar" title="Signed in">')
    html = replace(html, '<span id="filename">Drop .blend</span>', '<span id="filename">Choose .blend</span>')
    html = replace(html, 'disabled id="colab" title="Not connected in demo">', 'id="colab">')
    html = replace(html, '<div class="bar">',
                   '<div class="bar">\n        <span class="chip" id="setupNote" role="status" hidden></span>')
    # Blank number boxes mean "use the file's value"
    html = re.sub(r'(<input type="number" id="\w+") value="\d+"([^>]*?) required>', r'\1\2 placeholder="Auto">', html)
    html = replace(html, '<div class="pct" id="pct">0%</div>',
                   '<div id="phase" role="status"></div>\n        <div class="pct" id="pct">0%</div>')
    html = replace(html, '<div class="actions">',
                   '<div class="actions">\n          <button class="btn filled" id="colabRun" hidden>'
                   '<span class="ms">open_in_new</span>Colab</button>')
    html = replace(html, ".frames b.done{", ".frames b.got{background:var(--tonal);color:var(--on-tonal)}\n"
                   ".chip{overflow-wrap:anywhere}\nheader .avatar{margin-left:auto}\n.frames b.done{")
    script = (HERE / "ui.js").read_text(encoding="utf-8")
    html = re.sub(r"<script>.*</script>", lambda _: f"<script>\n{script}</script>", html, flags=re.S)
    (HERE / "ui.html").write_text(html, encoding="utf-8")


PICK = '''# 6. Find the job sent by the app
import json, os, shutil, subprocess, time

def waiting_jobs():
    found = []
    for name in os.listdir(ROOT) if os.path.isdir(ROOT) else []:
        folder = f"{ROOT}/{name}"
        try:
            job = json.load(open(f"{folder}/job.json"))
            if job.get("source") != "app" or os.path.exists(f"{folder}/STOP"):
                continue
            if os.path.getsize(f"{folder}/scene.blend") != job["blend_size"]:
                continue
        except (OSError, ValueError, KeyError):
            continue
        try:
            state = json.load(open(f"{folder}/progress.json")).get("state")
        except (OSError, ValueError):
            state = None
        if state not in ("done", "stopped"):
            found.append((job["created"], folder))
    return sorted(found, reverse=True)

deadline = time.time() + 180  # a new upload can take a moment to appear
while not waiting_jobs():
    if time.time() > deadline:
        raise SystemExit("No job found. In the app, press Render, then Run all here.")
    time.sleep(10)

JOB_DIR = waiting_jobs()[0][1]
WORK_DIR = "/content/work"
shutil.rmtree(WORK_DIR, ignore_errors=True)
os.makedirs(WORK_DIR)
print("Job:", os.path.basename(JOB_DIR))

env = dict(os.environ)
env["LD_LIBRARY_PATH"] = LIBS + ":" + env.get("LD_LIBRARY_PATH", "")
env["__EGL_VENDOR_LIBRARY_FILENAMES"] = f"{LIBS}/10_nvidia.json"

def blender(command, blend=None):
    args = [BLENDER, "-b", "--gpu-backend", "opengl"] + ([blend] if blend else [])
    return args + ["--python-exit-code", "1", "--python", "/content/render_job.py", "--",
                   command, "--job", JOB_DIR, "--work", WORK_DIR]

# Render from the fast local disk, not from Drive
BLEND = f"{WORK_DIR}/scene.blend"
shutil.copyfile(f"{JOB_DIR}/scene.blend", BLEND)
'''

INTRO = """# RenderBot
1. **Runtime > Change runtime type > T4 GPU**
2. **Runtime > Run all**, then allow Google Drive access

This renders the newest unfinished job sent by the RenderBot app. Frames appear in the app as they finish.
After a disconnect, **Run all** again.
"""


def build_notebook():
    source = json.loads((COLAB / "RenderBot_Phase2.ipynb").read_text("utf-8"))
    cells = ["".join(c["source"]) for c in source["cells"] if c["cell_type"] == "code"]
    gpu, install, libraries = cells[:3]
    drive_cell, render, save = cells[4], cells[7], cells[8]
    script = "%%writefile /content/render_job.py\n" + (COLAB / "render_job.py").read_text(encoding="utf-8")
    render = render[:render.index("job = dict(")] + render[render.index("times, outcome"):]

    def cell(kind, text):
        data = {"cell_type": kind, "metadata": {}, "source": text.strip("\n").splitlines(keepends=True)}
        if kind == "code":
            data.update(execution_count=None, outputs=[])
        return data

    code = (gpu, install, libraries, script, drive_cell, PICK,
            render.replace("# 8.", "# 7."), save.replace("# 9.", "# 8."))
    source["cells"] = [cell("markdown", INTRO)] + [cell("code", c) for c in code]
    (HERE / "RenderBot.ipynb").write_text(json.dumps(source, indent=1), encoding="utf-8")


shutil.copyfile(COLAB / "render_job.py", HERE / "render_job.py")
build_ui()
build_notebook()
print("Built ui.html, render_job.py and RenderBot.ipynb")
