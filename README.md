# RenderBot

Render Blender animations on a free Google Colab GPU. No install, no setup.

[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/JACKURUVI99/RenderBot/blob/main/RenderBot.ipynb)

1. Click **Open in Colab** above, then **Runtime > Change runtime type > T4 GPU**
2. Run **step 1** (set up), then **step 2** and choose your `.blend`
3. Adjust the settings, run **step 3**, and allow downloads when your browser asks

**Settings:** scene, camera, resolution, FPS, frame range, Cycles / EEVEE / Workbench,
samples up to 4096, PNG or EXR, denoise, MP4, per-frame downloads, ZIP.
With "Keep frames in Drive", a render continues where it stopped after a disconnect.

Pack textures into the `.blend` (File > External Data > Pack Resources) and bake simulations first.

## Repository

| Path | Contents |
|---|---|
| `RenderBot.ipynb` | The notebook users open. Built by `renderbot-colab/build_renderbot.py` |
| `renderbot-colab/` | Render script, notebook steps, and the earlier test notebooks |
| `renderbot-ui/` | Dark theme design demo |
| `renderbot-app/` | Desktop app (paused: needs Google sign-in setup). [Setup](renderbot-app/README.md) |
| `tests/` | Local tests; they need Blender and an NVIDIA GPU |

RenderMan is not supported: its free licence does not allow cloud use.
