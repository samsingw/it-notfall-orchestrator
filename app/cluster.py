"""Private, single-worker test deployment. No credentials in the browser."""
import json
import os
import re
from contextlib import asynccontextmanager
from http.client import HTTPConnection, HTTPSConnection, HTTPException
from pathlib import Path
from urllib.parse import urlsplit

from .dagu import APIError, Incidents
from .main import app


class Client:
    def __init__(self, base, key_file):
        url = urlsplit(base)
        if (url.scheme not in ("http", "https") or not url.hostname or url.username
                or url.password or url.path not in ("", "/") or url.query or url.fragment):
            raise ValueError("Invalid Dagu origin")
        self.connect = HTTPSConnection if url.scheme == "https" else HTTPConnection
        self.host, self.port = url.hostname, url.port
        self.key_file = Path(key_file)

    def api(self, path, body=None):
        conn = self.connect(self.host, self.port, timeout=8)
        try:
            token = self.key_file.read_text().strip()
            if not re.fullmatch(r"dagu_[A-Za-z0-9_-]{32,67}", token):
                raise APIError("Dienstkonto")
            conn.request("GET" if body is None else "POST", "/api/v1/" + path,
                         None if body is None else json.dumps(body),
                         {"Content-Type": "application/json", "Authorization": "Bearer " + token})
            response = conn.getresponse()
            if not 200 <= response.status < 300:
                raise APIError(response.status)
            data = json.load(response)
            if not isinstance(data, dict):
                raise APIError("Antwortformat")
            return data
        except (OSError, HTTPException, ValueError):
            raise APIError("Dagu nicht erreichbar") from None
        finally:
            conn.close()


@asynccontextmanager
async def startup(app):
    host = os.environ["HELPDESK_HOST"]
    if not re.fullmatch(r"127\.0\.0\.1:[0-9]{1,5}", host):
        raise ValueError("Loopback host required")
    app.state.host = host
    app.state.checklists = Path(os.environ["CHECKLIST_DIR"])
    client = Client(os.environ["HELPDESK_DAGU_URL"], os.environ["HELPDESK_KEY_FILE"])
    app.state.store = Incidents(client, os.environ["HELPDESK_DB"])
    try:
        yield
    finally:
        app.state.store.db.close()


app.router.lifespan_context = startup
