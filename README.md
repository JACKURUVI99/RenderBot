# RenderBot

Render Blender animations on a Google Colab GPU and receive each finished frame on your PC.

| Folder | Contents | Status |
|---|---|---|
| `renderbot-colab/` | Colab notebooks and the Blender render script | Cycles, EEVEE and Workbench tested on a Tesla T4; animation render tested |
| `renderbot-ui/` | Dark theme design demo (simulated data) | Working demo |
| `renderbot-app/` | Desktop app: Google sign-in, upload, progress, downloads | Passes a local end to end test; not yet tested with Google or in a real window. [Setup](renderbot-app/README.md) |
| `tests/` | End to end test without Google | Passing |

RenderMan is shown as "Soon" in the design and is not supported.
