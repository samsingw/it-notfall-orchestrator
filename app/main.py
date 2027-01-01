from threading import RLock
from .dagu import APIError, TITLES
from . import checklist as guide, handover
from pydantic import BaseModel, ConfigDict, Field
import os
from html import escape
import json
from hashlib import sha256
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
from uuid import uuid4
from urllib.parse import parse_qsl
from starlette.concurrency import run_in_threadpool

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, FileResponse

app = FastAPI(title="IT-Notfall Orchestrator")

# Single-user PoC. The local launcher injects a private REST client and store.
lock = RLock()
CHECKLIST_DIR = Path(__file__).resolve().parents[1] / "checklists/generated"


@app.middleware("http")
async def local_only(request: Request, call_next):
    host = getattr(app.state, "host", None)
    if not host or request.headers.get("host") != host or (
        request.method == "POST" and request.headers.get("origin") != "http://" + host
    ):
        return HTMLResponse("Nur lokaler Testbetrieb", status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; connect-src 'self'; script-src 'self'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'"
    return response


@app.exception_handler(APIError)
async def unavailable(request: Request, exc: APIError):
    return HTMLResponse(
        '<meta charset="utf-8"><p>Dagu oder Laufdaten nicht verfügbar. Ergebnis ungeprüft.</p>'
        '<a href="/">Zum Incident-Verzeichnis</a>', status_code=503)


def page(title: str, body: str, status_code: int = 200) -> HTMLResponse:
    return HTMLResponse(
        f"""<!doctype html>
<html lang="de">
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>{escape(title)}</title>
    <style>
      body {{
        font-family: system-ui, sans-serif;
        max-width: 48rem;
        margin: 2rem auto;
        padding: 0 1rem;
        line-height: 1.5;
      }}
      button, .button {{
        font: inherit;
        display: inline-block;
        padding: .8rem 1rem;
        margin: .25rem .25rem .25rem 0;
        text-decoration: none;
        border: 1px solid #666;
        border-radius: .4rem;
        background: #f5f5f5;
        color: #111;
      }}
      .primary-action {{
        display: block;
        width: fit-content;
        font-weight: 700;
        padding: 1rem 1.25rem;
        margin: 1rem 0 1.25rem 0;
      }}
      .step {{
        border-top: 1px solid #bbb;
        padding-top: 1rem;
        margin-top: 1.5rem;
      }}
      .expected {{
        margin-left: 1rem;
      }}
      .result-actions {{
        margin-top: 1.5rem;
        padding-top: 1rem;
        border-top: 1px solid #bbb;
      }}
      .incident-table {{
        width: 100%;
        border-collapse: collapse;
        margin: 1rem 0 1.25rem 0;
      }}
      .incident-table th,
      .incident-table td {{
        text-align: left;
        vertical-align: top;
        padding: .55rem .6rem;
        border: 1px solid #bbb;
      }}
      .incident-table th {{
        width: 10rem;
        background: #f3f3f3;
      }}
      code {{
        overflow-wrap: anywhere;
      }}
      {guide.STYLE}
    </style>
  </head>
  <body>
    {body}
  </body>
</html>""", status_code=status_code
    )


def load_checklist(checklist_id: str) -> dict:
    path = getattr(app.state, "checklists", CHECKLIST_DIR) / f"{checklist_id}.json"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Checkliste nicht gefunden")
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def checklist_digest(data):
    return sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def get_incident(incident_id: str) -> dict[str, str | None]:
    with lock:
        if not app.state.store.exists(incident_id):
            raise HTTPException(status_code=404, detail="Incident nicht gefunden")
        return app.state.store.read(incident_id)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


def workflows():
    if os.environ.get("HELPDESK_SUBFLOWS") == "1":
        return {"fault": "smarttag-fault", "warning": "smarttag-warning"}
    return {"legacy": "smarttag"}


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    forms = ""
    for choice, name in workflows().items():
        suffix = "" if choice == "legacy" else "&amp;case=" + choice
        forms += (f'<form method="post" action="/incidents?key={uuid4().hex}{suffix}">'
                  f'<button type="submit">Incident „{TITLES[name]}“ anlegen</button></form>')
    with lock:
        links = "".join(
            f'<li><a href="/incidents/{escape(key)}">'
            f'{escape(TITLES[app.state.store.workflow(key)])} · {escape(key)}</a></li>'
            for key in app.state.store.keys()
        )
    return page(
        "IT-Notfall Orchestrator",
        f"""
        <h1>IT-Notfall Orchestrator</h1>
        <p>Walking Skeleton · Dagu-Testbetrieb</p>
        {forms}
        <ul>{links}</ul>
        """,
    )


@app.post("/incidents")
def create_incident(key: str, case: str = "legacy"):
    workflow = workflows().get(case)
    if not workflow:
        raise HTTPException(status_code=400, detail="Unbekannter Ablauf")
    if len(key) != 32 or any(c not in "0123456789abcdef" for c in key):
        raise HTTPException(status_code=400, detail="Ungültiger Schlüssel")
    incident_id = "INC-" + key.upper()
    with lock:
        try:
            app.state.store.create(incident_id, checklist_digest(load_checklist("M-ST-001")), workflow)
        except ValueError:
            raise HTTPException(status_code=409, detail="Vorgang gehört zu einem anderen Ablauf")
        except APIError:
            return page("Start ungeklärt", f"""
                <p>Start ungeklärt. Bitte denselben Vorgang erneut prüfen.</p>
                <form method="post" action="/incidents?key={key}&amp;case={case}">
                  <button type="submit">Prüfen und bei fehlendem Lauf starten</button>
                </form>""", status_code=503)
    return RedirectResponse(url=f"/incidents/{incident_id}", status_code=303)


@app.get("/incidents/{incident_id}", response_class=HTMLResponse)
def show_incident(incident_id: str) -> HTMLResponse:
    incident = get_incident(incident_id)
    task = incident["task"]
    technical = str(incident["technical"])
    checklist_status_label = str(incident["prompt"] or "")
    action = ""
    if task == "confirm":
        with lock:
            _, done, _ = app.state.store.progress(incident_id, incident["revision"], incident["ticket"] or "")
        checklist_status_label = f"{len(done)} Punkte abgehakt" if done else "Bereit zum Start"
        label = "Checkliste fortsetzen" if done else "Jetzt Checkliste öffnen und Schritt für Schritt durchführen"
        action = f"""
        <a class="button primary-action"
           href="/incidents/{escape(incident_id)}/checklist">
          {label}
        </a>"""
    elif technical in ("queued", "running", "not_started"):
        action = '<meta http-equiv="refresh" content="2"><p>Verarbeitung läuft …</p>'
    elif incident["result"]:
        checklist_status_label = "Checkliste abgeschlossen"
    elif task != "outcome":
        action = "<p>Technische Prüfung nötig. Kein bestätigtes Ergebnis.</p>"

    result = incident.get("result")
    result_label = {
        "SOLVED": "Gelöst",
        "UNRESOLVED": "Nicht gelöst",
    }.get(result, "Noch nicht festgelegt")

    result_actions = ""
    if task == "outcome":
        checklist_status_label = "Checkliste abgeschlossen"
        result_actions = f"""
        <div class="result-actions">
          <h2>Ergebnis</h2>
          <p>{escape(incident["prompt"])}</p>

          <form method="post"
                action="/incidents/{escape(incident_id)}/result/solved"
                style="display:inline">
            <button type="submit">Gelöst</button>
          </form>

          <form method="get" action="/incidents/{escape(incident_id)}/result/unresolved"
                style="display:inline">
            <button type="submit">Nicht gelöst</button>
          </form>
        </div>
        """

    return page(
        str(incident["id"]),
        f"""
        <h1>{escape(str(incident["title"]))}</h1>

        <table class="incident-table">
          <tr>
            <th>Incident-ID</th>
            <td><code>{escape(str(incident["id"]))}</code></td>
          </tr>
          <tr>
            <th>Dagu-Run</th><td><code>{escape(str(incident["run"]))}</code></td>
          </tr>
          <tr>
            <th>Technischer Status</th><td>{escape(technical)}</td>
          </tr>
          <tr>
            <th>Status</th>
            <td>{escape(str(incident["status"]))}</td>
          </tr>
          <tr>
            <th>Checkliste</th>
            <td>{escape(checklist_status_label)}</td>
          </tr>
          <tr>
            <th>Ergebnis</th>
            <td>{escape(result_label)}</td>
          </tr>
          <tr>
            <th>Angelegt</th>
            <td>{datetime.fromisoformat(incident["created_at"]).astimezone(ZoneInfo("Europe/Vienna")).strftime("%d.%m.%Y %H:%M")}</td>
          </tr>
        </table>

        {action}
        {result_actions}
        <p><a href="/incidents/{escape(incident_id)}/handover">Verlauf und Expertenübergabe</a></p>

        <p><a href="/">Zurück</a></p>
        """,
    )


@app.get("/incidents/{incident_id}/handover", response_class=HTMLResponse)
def show_handover(incident_id: str) -> HTMLResponse:
    with lock:
        incident = get_incident(incident_id)
        events = app.state.store.history(incident_id)
        comment = app.state.store.comment(incident_id)
        done = app.state.store.handover_progress(incident, events)
    try:
        data = current_guide(incident)
    except (APIError, HTTPException, OSError, json.JSONDecodeError):
        data = None
    return page("Expertenübergabe", handover.render(incident, events, data, done, comment))


@app.get("/checklist.js", include_in_schema=False)
def checklist_script():
    return FileResponse(Path(__file__).with_name("checklist.js"), media_type="text/javascript")


def current_guide(incident):
    data = load_checklist(incident["checklist_id"])
    if incident["revision"] != checklist_digest(data):
        raise APIError("Checklistenstand geändert")
    return data


@app.get("/incidents/{incident_id}/photos/{name}", include_in_schema=False)
def photo(incident_id: str, name: str):
    incident = get_incident(incident_id)
    if incident["task"] == "confirm":
        data = current_guide(incident)
        if name in {ref["file"] for ref in guide.photos(data)}:
            path = guide.photo_file(os.environ.get("HELPDESK_PHOTO_DIR"), name)
            if path:
                return FileResponse(path, media_type="image/jpeg")
    raise HTTPException(status_code=404, detail="Foto nicht verfügbar")


@app.get("/incidents/{incident_id}/checklist", response_class=HTMLResponse)
def show_checklist(incident_id: str) -> HTMLResponse:
    with lock:
        incident = get_incident(incident_id)
        if incident["task"] != "confirm":
            return show_incident(incident_id)
        data = current_guide(incident)
        progress = app.state.store.progress(incident_id, incident["revision"], incident["ticket"] or "")
    return page(
        f"{data['id']} – {data['title']}",
        guide.render(incident, data, os.environ.get("HELPDESK_PHOTO_DIR"), progress),
    )


class Checkmark(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    index: int = Field(ge=0)
    checked: bool
    version: int = Field(ge=0)
    ticket: str = Field(max_length=64)


@app.post("/incidents/{incident_id}/checklist/progress")
def save_checkmark(incident_id: str, change: Checkmark):
    with lock:
        incident = get_incident(incident_id)
        if incident["task"] != "confirm" or (incident["ticket"] or "") != change.ticket:
            raise HTTPException(status_code=409, detail="Aufgabe nicht mehr offen")
        actions = [a for step in current_guide(incident)["steps"] for a in step["actions"]]
        total = len(actions)
        if change.index >= total:
            raise HTTPException(status_code=422, detail="Ungültiger Prüfpunkt")
        if not app.state.store.save_progress(
            incident_id, incident["revision"], change.ticket, change.version,
            change.index, change.checked, total, actions[change.index],
        ):
            raise HTTPException(status_code=409, detail="Stand geändert. Bitte neu laden.")
    return {"version": change.version + 1}


def submit(incident_id: str, task: str, value: str, ticket: str | None = None, version: int | None = None, comment: str = "") -> RedirectResponse:
    with lock:
        if not app.state.store.exists(incident_id):
            raise HTTPException(status_code=404, detail="Incident nicht gefunden")
        if task == "confirm" and app.state.store.revision(incident_id) != (
            checklist_digest(load_checklist("M-ST-001"))
        ):
            raise APIError("Checklistenstand geändert")
        if task == "confirm":
            stored, _, _ = app.state.store.progress(
                incident_id, app.state.store.revision(incident_id), ticket or ""
            )
            if stored != (0 if version is None else version):
                raise HTTPException(status_code=409, detail="Checkliste wurde geändert. Bitte neu öffnen.")
        if not app.state.store.complete(incident_id, task, value, ticket, comment):
            raise HTTPException(status_code=409, detail="Aufgabe nicht mehr offen")
    return RedirectResponse(url=f"/incidents/{incident_id}", status_code=303)


@app.post("/incidents/{incident_id}/checklist/complete")
def complete_checklist(incident_id: str, ticket: str | None = None, version: int | None = None) -> RedirectResponse:
    return submit(incident_id, "confirm", "done", ticket, version)


@app.post("/incidents/{incident_id}/result/solved")
def mark_solved(incident_id: str) -> RedirectResponse:
    return submit(incident_id, "outcome", "solved")


@app.get("/incidents/{incident_id}/result/unresolved", response_class=HTMLResponse)
def ask_comment(incident_id: str):
    if get_incident(incident_id)["task"] != "outcome":
        return RedirectResponse(f"/incidents/{incident_id}", status_code=303)
    base = "/incidents/" + escape(incident_id)
    return page("Nicht gelöst", f"""
    <main>
      <a href="{base}">Zurück zum Fall</a>
      <h1>Nicht gelöst</h1>
      <form method="post" action="{base}/result/unresolved">
        <label for="comment"><strong>Was hat nicht funktioniert?</strong> (optional)</label>
        <p id="hint">Wo bist du hängen geblieben? Welche Fehlermeldung wurde angezeigt?
        Bitte keine Passwörter oder Zugangsdaten eingeben. Maximal 2000 Zeichen.</p>
        <textarea id="comment" name="comment" rows="6" maxlength="2000"
          autocomplete="off" aria-describedby="hint"
          style="width:100%;box-sizing:border-box;font:inherit;padding:.6rem"></textarea>
        <p>Der Kommentar bleibt beim Fall in der privaten Expertenansicht.
        Es wird keine Nachricht verschickt.</p>
        <button type="submit">An Experten übergeben</button>
      </form>
    </main>""")


@app.post("/incidents/{incident_id}/result/unresolved")
async def mark_unresolved(incident_id: str, request: Request):
    # Limit the encoded body before decoding. Older clients send an empty POST.
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > 25000:
            raise HTTPException(413, "Eingabe zu lang")
        raw.extend(chunk)
    comment = ""
    if raw:
        if request.headers.get("content-type", "").split(";")[0] != "application/x-www-form-urlencoded":
            raise HTTPException(415, "Formulardaten erwartet")
        try:
            [(name, value)] = parse_qsl(raw.decode("ascii"), keep_blank_values=True,
                                        strict_parsing=True, errors="strict", max_num_fields=1)
        except ValueError:
            raise HTTPException(422, "Ungültige Eingabe") from None
        value = value.replace("\r\n", "\n").replace("\r", "\n")
        if name != "comment" or len(value) > 2000 or "\x00" in value:
            raise HTTPException(422, "Ungültiger Kommentar oder mehr als 2000 Zeichen")
        comment = value.strip()
    return await run_in_threadpool(submit, incident_id, "outcome", "unresolved", comment=comment)
