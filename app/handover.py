"""Private case summary from verified run state and locally observed events."""

from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo


RESULTS = {"solved": "Gelöst", "unresolved": "Nicht gelöst"}
LABELS = {
    "created": "App · Fall angelegt",
    "started": "Dagu · Lauf bestätigt",
    "checked": "Person · Abgehakt",
    "unchecked": "Person · Häkchen entfernt",
    "confirm": "Person · Abschluss der Checkliste bestätigt",
    "outcome": "Person · Antwort übermittelt",
    "result": "App · Ergebnis bei Dagu festgestellt",
}


def local_time(value):
    return datetime.fromisoformat(value).astimezone(ZoneInfo("Europe/Vienna")).strftime(
        "%d.%m.%Y %H:%M:%S %Z"
    )


def checklist(data, done):
    if data is None:
        return "<p>Checklistenstand unbekannt. Die passende Fassung ist nicht verfügbar.</p>"
    actions = [action for step in data["steps"] for action in step["actions"]]
    if done is None or not done.issubset(range(len(actions))):
        status = "Checklistenstand unbekannt · ? = nicht dokumentiert"
        done = None
    else:
        state = "vollständig" if len(done) == len(actions) else "unvollständig"
        status = f"Checkliste {state} abgearbeitet ({len(done)} von {len(actions)} Punkten)"
    rows = []
    for i, action in enumerate(actions):
        mark, label, color = ("?", "Unbekannt", "#555") if done is None else (
            ("✓", "Abgehakt", "#116345") if i in done else ("✗", "Nicht abgehakt", "#992c22")
        )
        rows.append(f'<li style="display:flex;gap:.7rem;padding:.55rem 0;border-bottom:1px solid #ddd">'
                    f'<strong role="img" aria-label="{label}" style="color:{color}">{mark}</strong>'
                    f'<span>{escape(action)}</span></li>')
    return f"""<p><strong>{status}</strong></p>
      <p>✓ Abgehakt · ✗ Nicht abgehakt</p>
      <ul style="padding:0;list-style:none">{"".join(rows)}</ul>"""


def render(case, events, data, done, comment):
    result = (case["result"] or "").lower()
    if result == "unresolved":
        pending = "Anliegen weiterhin offen. Fachliche Prüfung erforderlich."
    elif result == "solved":
        pending = "Als gelöst gemeldet. Keine weitere Aufgabe im Ablauf."
    elif case["task"] == "confirm":
        pending = "Bestätigung der Checkliste steht aus."
    elif case["task"] == "outcome":
        pending = "Antwort zum Ergebnis steht aus."
    elif case["technical"] in ("running", "queued", "not_started"):
        pending = "Verarbeitung läuft. Ergebnis später prüfen."
    else:
        pending = "Laufstatus technisch prüfen. Kein bestätigtes Ergebnis."

    attempts = {}
    rows = []
    for observed, kind, detail, ticket in events:
        label = LABELS[kind]
        if ticket:
            label += f" · Versuch {attempts.setdefault(ticket, len(attempts) + 1)}"
        if kind in ("checked", "unchecked"):
            label += " · " + detail
        elif kind in ("outcome", "result"):
            label += " · " + RESULTS[detail]
        rows.append(f"<li><small>{local_time(observed)}</small><br>{escape(label)}</li>")
    gap = ""
    if not events or events[0][1] != "created":
        gap = "<p>Altfall. Frühere Einzelschritte sind nicht vollständig protokolliert.</p>"
    timeline = "<ol>" + "".join(rows) + "</ol>" if rows else "<p>Keine Ereignisse erfasst.</p>"
    note = ""
    if comment:
        note = ("<h2>Kommentar zu „Nicht gelöst“</h2>"
                f'<p style="white-space:pre-wrap">{escape(comment)}</p>')
    elif result == "unresolved":
        note = "<p>Kein Kommentar hinterlegt.</p>"
    key = escape(case["id"])
    return f"""
    <main style="overflow-wrap:anywhere">
      <a href="/incidents/{key}">Zurück zum Fall</a>
      <h1>Expertenübergabe</h1>
      <p>{escape(case["title"])}</p>
      <p><strong>{RESULTS.get(result, "Ergebnis offen")}</strong> · {pending}</p>
      {note}
      <h2>{escape(case["checklist_id"])} · Batteriewechsel</h2>
      {checklist(data, done)}
      <h2>Falldaten</h2>
      <p>Fall <code>{key}</code><br>Angelegt {local_time(case["created_at"])}<br>
      Dagu <code>{escape(case["workflow"])} / {escape(case["run"])}</code>
      · {escape(case["technical"])}</p>
      <p>Checklistenfassung <code>{escape(case["revision"] or "unbekannt")}</code></p>
      <details><summary style="padding:.8rem 0;cursor:pointer"><strong>Verlauf</strong></summary>{gap}
      <p>Zeitpunkte der Erfassung. Häkchen dokumentieren Eingaben.
      Versuche sind in der Reihenfolge ihrer ersten Erfassung nummeriert.</p>
      {timeline}
      </details>
      <p>Diese Ansicht versendet keine Daten.</p>
    </main>"""
