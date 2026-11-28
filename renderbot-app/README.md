# RenderBot desktop app

Windows. Needs Python 3.12 and Blender (used on your PC only to read scenes and cameras).

## 1. Install (once)

From the repository folder:

```powershell
python -m venv .venv
```

```powershell
.\.venv\Scripts\python -m pip install -r renderbot-app\requirements.txt
```

## 2. Google sign-in setup (once)

1. Open <https://console.cloud.google.com> and create a project named `RenderBot`.
2. **APIs & Services > Library**: enable **Google Drive API**.
3. **Google Auth Platform** (OAuth consent screen): choose **External**, and add your own address as a **test user**.
4. **Clients > Create client**: type **Desktop app**. Download the JSON file.
5. Rename it to `client_secret.json` and put it in `%APPDATA%\RenderBot`.

Never commit or share `client_secret.json` or `token.json`.

The app asks for full Google Drive access, because it must read the files that Colab creates.
It only works inside `My Drive/RenderBot`. While the project is in testing mode, expect to sign
in again about every 7 days.

## 3. Run

```powershell
.\.venv\Scripts\python renderbot-app\app.py
```

1. Sign in, choose a `.blend` and a save folder, then press **Render**.
2. Press **Colab**, select a **T4 GPU**, and choose **Runtime > Run all**.
3. Frames are saved to `your folder\job name` as they finish.

Pack external textures into the `.blend` and bake simulations before rendering.

## Development

| File | Purpose |
|---|---|
| `app.py` | Window and the calls it makes |
| `backend.py` | Upload, progress, downloads, MP4 |
| `drive.py` | Google Drive, plus a local folder version for tests |
| `ui.js` | Window logic |
| `build.py` | Creates `ui.html`, `render_job.py` and `RenderBot.ipynb`; edit their sources, not them |

```powershell
python renderbot-app\build.py
```

```powershell
python tests\test_flow.py
```

The test needs Blender and an NVIDIA GPU. To try the window without Google, set
`RENDERBOT_LOCAL_DRIVE` to an empty folder.
