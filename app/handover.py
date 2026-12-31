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


def render(case, events):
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
    key = escape(case["id"])
    return f"""
    <main style="overflow-wrap:anywhere">
      <a href="/incidents/{key}">Zurück zum Fall</a>
      <h1>Expertenübergabe</h1>
      <p>{escape(case["title"])}</p>
      <p><strong>{RESULTS.get(result, "Ergebnis offen")}</strong> · {pending}</p>
      <h2>Fall und Maßnahme</h2>
      <p>Fall <code>{key}</code><br>Angelegt {local_time(case["created_at"])}<br>
      Dagu <code>{escape(case["workflow"])} / {escape(case["run"])}</code>
      · {escape(case["technical"])}</p>
      <p>{escape(case["checklist_id"])} · Batteriewechsel<br>
      Checklistenstand <code>{escape(case["revision"] or "unbekannt")}</code></p>
      <h2>Verlauf</h2>{gap}
      <p>Zeitpunkte der Erfassung. Häkchen dokumentieren Eingaben.
      Versuche sind in der Reihenfolge ihrer ersten Erfassung nummeriert.</p>
      {timeline}
      <p>Keine zusätzlichen Beobachtungen erfasst. Diese Ansicht versendet keine Daten.</p>
    </main>"""
