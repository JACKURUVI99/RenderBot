"""File storage for RenderBot: Google Drive, or a local folder used for testing.

Both classes offer the same methods. A file is described as
{"id": ..., "name": ..., "size": int, "md5": str or None, "folder": bool}.
"""
import hashlib
import io
import shutil
import threading
from pathlib import Path

# Full Drive access is needed to see files that the Colab notebook creates
SCOPES = ["https://www.googleapis.com/auth/drive"]
FOLDER = "application/vnd.google-apps.folder"


def file_md5(path):
    digest = hashlib.md5()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


class LocalDrive:
    """A folder on this PC that behaves like Drive. For tests only."""

    root = "."

    def __init__(self, base):
        self.base = Path(base)
        self.base.mkdir(parents=True, exist_ok=True)

    def signed_in(self):
        return True

    def has_client(self):
        return True

    def sign_in(self):
        pass

    def _meta(self, path):
        folder = path.is_dir()
        return {"id": path.relative_to(self.base).as_posix(), "name": path.name, "folder": folder,
                "size": 0 if folder else path.stat().st_size, "md5": None if folder else file_md5(path)}

    def list(self, parent):
        return [self._meta(p) for p in (self.base / parent).iterdir()]

    def find(self, parent, name):
        path = self.base / parent / name
        return self._meta(path) if path.exists() else None

    def folder(self, parent, name):
        path = self.base / parent / name
        path.mkdir(exist_ok=True)
        return path.relative_to(self.base).as_posix()

    def upload(self, parent, name, source, progress=None):
        shutil.copyfile(source, self.base / parent / name)
        if progress:
            progress(1.0)
        return (Path(parent) / name).as_posix()

    def write_text(self, parent, name, text):
        (self.base / parent / name).write_text(text, encoding="utf-8")
        return (Path(parent) / name).as_posix()

    def read_text(self, file_id):
        return (self.base / file_id).read_text(encoding="utf-8")

    def download(self, file_id, target):
        shutil.copyfile(self.base / file_id, target)


class GoogleDrive:
    """The signed-in user's Google Drive."""

    root = "root"

    def __init__(self, config_dir):
        self.client_file = Path(config_dir) / "client_secret.json"
        self.token_file = Path(config_dir) / "token.json"
        self._service = None
        self._lock = threading.RLock()  # the Google client is not thread safe

    def has_client(self):
        return self.client_file.exists()

    def signed_in(self):
        try:
            return self._connect(interactive=False)
        except Exception:
            return False

    def sign_in(self):
        if not self.has_client():
            raise RuntimeError(f"Add client_secret.json to {self.client_file.parent}")
        self._connect(interactive=True)

    def _connect(self, interactive):
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build

        with self._lock:
            if self._service:
                return True
            credentials = None
            if self.token_file.exists():
                credentials = Credentials.from_authorized_user_file(str(self.token_file), SCOPES)
                if not credentials.valid and credentials.refresh_token:
                    try:
                        credentials.refresh(Request())
                    except Exception:
                        credentials = None  # expired or revoked: sign in again
            if not credentials or not credentials.valid:
                if not interactive:
                    return False
                flow = InstalledAppFlow.from_client_secrets_file(str(self.client_file), SCOPES)
                # Opens the user's own browser; the password never passes through RenderBot
                credentials = flow.run_local_server(port=0, timeout_seconds=300)
            self.token_file.write_text(credentials.to_json(), encoding="utf-8")
            self._service = build("drive", "v3", credentials=credentials, cache_discovery=False)
            return True

    def _files(self):
        if not self._service and not self._connect(interactive=False):
            raise RuntimeError("Sign in again")
        return self._service.files()

    @staticmethod
    def _quote(text):
        return text.replace("\\", "\\\\").replace("'", "\\'")

    @staticmethod
    def _meta(item):
        return {"id": item["id"], "name": item["name"], "size": int(item.get("size", 0)),
                "md5": item.get("md5Checksum"), "folder": item["mimeType"] == FOLDER}

    def _query(self, query):
        """Matching files, newest first."""
        results, token = [], None
        with self._lock:
            while True:
                page = self._files().list(
                    q=query + " and trashed = false", orderBy="modifiedTime desc", pageSize=1000,
                    pageToken=token, fields="nextPageToken, files(id,name,size,md5Checksum,mimeType)",
                ).execute(num_retries=3)
                results += [self._meta(item) for item in page.get("files", [])]
                token = page.get("nextPageToken")
                if not token:
                    return results

    def list(self, parent):
        return self._query(f"'{self._quote(parent)}' in parents")

    def find(self, parent, name):
        found = self._query(f"'{self._quote(parent)}' in parents and name = '{self._quote(name)}'")
        return found[0] if found else None

    def folder(self, parent, name):
        found = self.find(parent, name)
        if found and found["folder"]:
            return found["id"]
        body = {"name": name, "mimeType": FOLDER, "parents": [parent]}
        with self._lock:
            return self._files().create(body=body, fields="id").execute(num_retries=3)["id"]

    def _send(self, parent, name, media, progress=None):
        existing = self.find(parent, name)
        with self._lock:
            if existing:
                request = self._files().update(fileId=existing["id"], media_body=media, fields="id")
            else:
                request = self._files().create(body={"name": name, "parents": [parent]},
                                               media_body=media, fields="id")
            if not media.resumable():
                return request.execute(num_retries=3)["id"]
            response = None
            while response is None:
                status, response = request.next_chunk(num_retries=5)
                if status and progress:
                    progress(status.progress())
        if progress:
            progress(1.0)
        return response["id"]

    def upload(self, parent, name, source, progress=None):
        from googleapiclient.http import MediaFileUpload

        media = MediaFileUpload(str(source), mimetype="application/octet-stream",
                                chunksize=8 * 1024 * 1024, resumable=True)
        return self._send(parent, name, media, progress)

    def write_text(self, parent, name, text):
        from googleapiclient.http import MediaIoBaseUpload

        media = MediaIoBaseUpload(io.BytesIO(text.encode("utf-8")), mimetype="text/plain", resumable=False)
        return self._send(parent, name, media)

    def read_text(self, file_id):
        with self._lock:
            return self._files().get_media(fileId=file_id).execute(num_retries=3).decode("utf-8")

    def download(self, file_id, target):
        from googleapiclient.http import MediaIoBaseDownload

        with self._lock, open(target, "wb") as handle:
            loader = MediaIoBaseDownload(handle, self._files().get_media(fileId=file_id))
            done = False
            while not done:
                _, done = loader.next_chunk(num_retries=3)
