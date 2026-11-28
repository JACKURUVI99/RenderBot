"""RenderBot desktop app. Start with: python app.py"""
import os
import webbrowser
from pathlib import Path

import webview

from backend import Renderer, clean_settings, find_blender, inspect_blend
from drive import GoogleDrive, LocalDrive

HERE = Path(__file__).parent
CONFIG = Path(os.environ.get("APPDATA", Path.home())) / "RenderBot"


def dialog(kind):
    """pywebview renamed its dialog constants in newer versions."""
    modern = getattr(webview, "FileDialog", None)
    return getattr(modern, kind) if modern else getattr(webview, f"{kind}_DIALOG")


class Api:
    """The methods the window can call. Underscore names stay private."""

    def __init__(self):
        CONFIG.mkdir(parents=True, exist_ok=True)
        test_folder = os.environ.get("RENDERBOT_LOCAL_DRIVE")
        self._drive = LocalDrive(test_folder) if test_folder else GoogleDrive(CONFIG)
        self._renderer = Renderer(self._drive, CONFIG)
        self._window = None
        self._blend = None
        self._out = None

    def _safe(self, action):
        try:
            return {"ok": True, **(action() or {})}
        except Exception as error:
            return {"ok": False, "error": str(error)}

    def init(self):
        def action():
            signed_in = self._drive.signed_in()
            if signed_in and not self._renderer.job:
                self._renderer.resume()
            return {"signedIn": signed_in}
        return self._safe(action)

    def sign_in(self):
        def action():
            self._drive.sign_in()
            if not self._renderer.job:
                self._renderer.resume()
        return self._safe(action)

    def pick_file(self):
        def action():
            chosen = self._window.create_file_dialog(dialog("OPEN"), file_types=("Blender (*.blend)",))
            if not chosen:
                return {"cancelled": True}
            self._blend = chosen[0]
            blender = find_blender()
            result = {"name": Path(self._blend).name, "info": None, "note": ""}
            if not blender:
                result["note"] = "Blender not found · using file settings"
            else:
                try:
                    result["info"] = inspect_blend(blender, self._blend)
                except Exception as error:
                    result["note"] = str(error)
            return result
        return self._safe(action)

    def pick_folder(self):
        def action():
            chosen = self._window.create_file_dialog(dialog("FOLDER"))
            if chosen:
                self._out = chosen if isinstance(chosen, str) else chosen[0]
            return {"path": self._out}
        return self._safe(action)

    def start(self, raw):
        def action():
            if not self._blend or not self._out:
                raise RuntimeError("Choose a file and a folder")
            self._renderer.start(self._blend, self._out, clean_settings(raw), raw.get("mp4"))
        return self._safe(action)

    def status(self):
        return self._renderer.status()

    def stop(self):
        return self._safe(self._renderer.stop)

    def clear(self):
        return self._safe(self._renderer.clear)

    def open_folder(self):
        def action():
            folder = Path(self._renderer.status().get("folder", ""))
            if not folder.is_dir():
                raise RuntimeError("No frames saved yet")
            os.startfile(folder)
        return self._safe(action)

    def open_colab(self):
        def action():
            base = self._drive.folder(self._drive.root, "RenderBot")
            existing = self._drive.find(base, "RenderBot.ipynb")
            notebook = HERE / "RenderBot.ipynb"
            # Upload the notebook once, or again after an app update
            from drive import file_md5
            if existing and existing["md5"] == file_md5(notebook):
                file_id = existing["id"]
            else:
                file_id = self._drive.upload(base, "RenderBot.ipynb", notebook)
            webbrowser.open(f"https://colab.research.google.com/drive/{file_id}")
        return self._safe(action)


def main():
    api = Api()
    api._window = webview.create_window("RenderBot", str(HERE / "ui.html"), js_api=api,
                                        width=1100, height=780, min_size=(420, 600),
                                        background_color="#131314")
    webview.start()


if __name__ == "__main__":
    main()
