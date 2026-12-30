"""Private photo references and the mobile checklist view."""

from html import escape
from pathlib import Path
import re


def photos(data):
    return [
        *data.get("images", []),
        *(s["image"] for s in data["steps"] if s.get("image")),
    ]


def photo_file(folder, name):
    if folder and re.fullmatch(r"[a-z0-9-]+\.jpg", name):
        path = Path(folder) / name
        if path.is_file() and path.resolve().is_relative_to(Path(folder).resolve()):
            return path
    return None


def count(data):
    return sum(len(s["actions"]) for s in data["steps"])


def render(incident, data, folder, progress):
    version, done, resume = progress
    total = count(data)
    base = "/incidents/" + escape(incident["id"])
    ticket = incident["ticket"] or ""
    suffix = "?ticket=" + ticket if ticket else ""

    def image(ref):
        caption = escape(ref["caption"])
        name = ref["file"]
        if not photo_file(folder, name):
            return f"<p>Foto nicht verfügbar · {caption}</p>"
        return f"""<a class="photo" href="{base}/photos/{name}">
              <img src="{base}/photos/{name}" alt="{caption}">
              <span>{caption} · Vergrößern</span></a>"""

    def items(values):
        return "<ul>" + "".join(f"<li>{escape(v)}</li>" for v in values) + "</ul>"

    body = [f"""
    <main id="guide" data-version="{version}" data-ticket="{ticket}" data-resume="{resume}">
      <a href="{base}">Zurück zum Fall</a>
      <p>{escape(incident['title'])} · {escape(data['id'])}</p>
      <h1>{escape(data['title'])}</h1>
      <div class="summary">
        <div><strong id="counter">{len(done)} von {total} erledigt</strong>
        <a id="next" href="#actions">Zum nächsten Punkt</a></div>
        <progress value="{len(done)}" max="{total}" aria-label="Bearbeitungsstand"></progress>
        <small id="save" role="status">Häkchen werden automatisch gespeichert.</small>
        <a hidden id="reload" href="{base}/checklist">Stand neu laden</a>
      </div>
      <noscript>Zum Speichern der Häkchen bitte JavaScript aktivieren.</noscript>
      <h2>Benötigt</h2>{items(data['needed'])}
      <h2>Werkzeugstandort</h2>
      <p>{" → ".join(map(escape, data['tool_location']))}</p>
      <div class="tools">{"".join(image(ref) for ref in data.get("images", []))}</div>
      <h2 id="actions">Checkliste</h2>"""]
    number = 0
    for step in data["steps"]:
        body.append(
            f'<section class="step"><h3>{step["number"]} – {escape(step["title"])}</h3>'
        )
        for action in step["actions"]:
            checked = " checked" if number in done else ""
            body.append(
                f'<label class="action" id="item-{number}"><input type="checkbox" disabled{checked}>'
                f"<span>{escape(action)}</span></label>"
            )
            number += 1
        if step.get("image"):
            body.append(image(step["image"]))
        if step.get("expected"):
            body.append(
                '<div class="expected"><strong>Erwartet</strong>'
                + items(step["expected"])
                + "</div>"
            )
        body.append("</section>")
    body.append(f"""
      <section id="finish" class="step">
        <h2>Batteriewechsel abschließen</h2>
        <p>Bestätige den Abschluss, wenn der Batteriewechsel erledigt ist.
        Danach folgt die Frage zu deinem Anliegen.</p>
        <form method="post" action="{base}/checklist/complete{suffix}">
          <button type="submit">Checkliste abgeschlossen</button>
        </form>
        <a href="{base}">Zurück zum Fall</a>
      </section>
      <dialog aria-label="Vergrößertes Foto">
        <form method="dialog"><button type="button" id="zoom">Vergrößern</button>
          <button>Schließen</button></form>
        <div class="detail"><img alt=""></div><p></p>
      </dialog>
    </main>
    <script defer src="/checklist.js"></script>""")
    return "".join(body)


STYLE = """
body { overflow-wrap:anywhere; color:#152e38; }
#guide h1 { font-size:clamp(1.45rem,5vw,2rem); line-height:1.2; }
#guide a {color:#075b67; text-underline-offset:.2em}
#guide button {background:#075b67;color:white;border:0;font-weight:600;cursor:pointer}
.summary {position:sticky;top:0;background:white;z-index:1;padding:.55rem 0;border-bottom:1px solid #aac4c5}
.summary div {display:flex;justify-content:space-between;align-items:center;gap:.45rem;flex-wrap:wrap}
.summary a {font-size:.92rem}
.summary progress {display:block;width:100%;height:.65rem;accent-color:#087764;margin:.25rem 0}
#guide .step {margin-top:1rem;padding-top:0}
#guide .action,#finish,#actions {scroll-margin-top:9rem}
.action {display:flex;gap:.8rem;align-items:flex-start;min-height:3rem;padding:.85rem .65rem;
box-sizing:border-box;border:1px solid #bfd2d4;border-radius:.65rem;margin:.5rem 0;cursor:pointer}
.action:has(:checked) {background:#e8f6f1;border-color:#629a89}
.action input {width:1.5rem;height:1.5rem;flex:none;margin:0;accent-color:#087764}
.action:focus-within {outline:3px solid #067688}
.tools {display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:.75rem}
.photo {display:block;margin:1rem 0;font-size:.95rem}
.photo img {display:block;width:100%;max-height:18rem;object-fit:contain;background:#f1f5f6;
border-radius:.65rem;margin-bottom:.3rem;cursor:zoom-in}
.tools img {aspect-ratio:3/2}
#guide .expected {padding:.7rem 1rem;margin:1rem 0;background:#f1f5f6;border-left:3px solid #63939b}
.expected ul {padding-left:1.2rem;margin:.25rem 0}
dialog {width:min(92vw,55rem);padding:.6rem;box-sizing:border-box;border:0;border-radius:.7rem}
dialog::backdrop {background:#0b1e29dc}
.detail {overflow:auto;max-height:65dvh}
dialog img {display:block;width:100%;max-height:65dvh;object-fit:contain}
dialog.zoomed img {width:max(180%,840px);max-height:none}
#guide dialog button {font-size:1rem;padding:.65rem}
@media (max-width:360px) {#guide dialog button {padding:.6rem .45rem}}
dialog form {text-align:right}
dialog p {margin:.3rem}
"""
