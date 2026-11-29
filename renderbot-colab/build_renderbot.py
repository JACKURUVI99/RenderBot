"""Builds RenderBot.ipynb at the repository root: the notebook users open in Colab.

Edit notebook/step2_file.py, notebook/step3_render.py or render_job.py, then run this.
"""
import json
import textwrap
from pathlib import Path

HERE = Path(__file__).parent
phase2 = json.loads((HERE / "RenderBot_Phase2.ipynb").read_text("utf-8"))
gpu, install, libraries = ["".join(c["source"]) for c in phase2["cells"] if c["cell_type"] == "code"][:3]

install = install.replace('  #@param {type:"string"}', "")
setup = "\n".join([
    '#@title 1. Set up (a few minutes, once per session) { display-mode: "form" }',
    gpu,
    install,
    "# 3. Graphics libraries for EEVEE and Workbench (skipped if already added)",
    'LIBS = "/content/nvgl"',
    'if not os.path.exists(f"{LIBS}/10_nvidia.json"):',
    textwrap.indent(libraries, "    "),
    "# 4. Save the render script",
    f'open("/content/render_job.py", "w", encoding="utf-8").write({(HERE / "render_job.py").read_text("utf-8")!r})',
    'print("Ready. Run step 2.")',
])

intro = """# RenderBot
Render Blender files on a free Colab GPU.

1. **Runtime > Change runtime type > T4 GPU**, then **Save**
2. Run **step 1** (▶), once per session
3. Run **step 2**, choose your `.blend`, then adjust the settings
4. Run **step 3**. Your browser may ask to allow multiple downloads: click **Allow**

Supports Cycles, EEVEE and Workbench. Pack textures into the `.blend` and bake simulations first.
"""


def cell(kind, text):
    data = {"cell_type": kind, "metadata": {}, "source": text.strip("\n").splitlines(keepends=True)}
    if kind == "code":
        data.update(execution_count=None, outputs=[], metadata={"cellView": "form"})
    return data


notebook = {
    "nbformat": 4,
    "nbformat_minor": 0,
    "metadata": {
        "accelerator": "GPU",
        "colab": {"provenance": [], "gpuType": "T4"},
        "kernelspec": {"name": "python3", "display_name": "Python 3"},
    },
    "cells": [cell("markdown", intro), cell("code", setup),
              cell("code", (HERE / "notebook" / "step2_file.py").read_text("utf-8")),
              cell("code", (HERE / "notebook" / "step3_render.py").read_text("utf-8"))],
}
(HERE.parent / "RenderBot.ipynb").write_text(json.dumps(notebook, indent=1), encoding="utf-8")
print("Built RenderBot.ipynb")
