"""Incident identity, pinned workflow and checklist, and verified business result."""

from datetime import datetime, timezone
import json
import sqlite3
import re
from hashlib import sha256

TITLES = {
    "smarttag": "SmartTag funktioniert nicht",
    "smarttag-fault": "SmartTag funktioniert nicht",
    "smarttag-warning": "SmartTag meldet eine schwache Batterie",
}


class APIError(Exception):
    pass


class Incidents:
    def __init__(self, runtime, db):
        self.api = runtime.api
        self.db = sqlite3.connect(db, check_same_thread=False)
        self.db.execute(
            """CREATE TABLE IF NOT EXISTS incident (
            id TEXT PRIMARY KEY, run TEXT UNIQUE NOT NULL, result TEXT, created TEXT NOT NULL)"""
        )

        self.db.execute(
            "CREATE TABLE IF NOT EXISTS revision (id TEXT PRIMARY KEY, digest TEXT NOT NULL, started INTEGER DEFAULT 0)"
        )

        columns = {row[1] for row in self.db.execute("PRAGMA table_info(revision)")}
        if "workflow" not in columns:
            with self.db:
                self.db.execute(
                    "ALTER TABLE revision ADD COLUMN workflow TEXT NOT NULL DEFAULT 'smarttag'"
                )

        self.db.execute("""CREATE TABLE IF NOT EXISTS checklist_progress (
                incident TEXT NOT NULL, digest TEXT NOT NULL, ticket TEXT NOT NULL,
                version INTEGER NOT NULL, done TEXT NOT NULL, resume INTEGER NOT NULL,
                PRIMARY KEY (incident, digest, ticket))""")

        self.db.execute("""CREATE TABLE IF NOT EXISTS incident_event (
            seq INTEGER PRIMARY KEY, incident TEXT NOT NULL, observed TEXT NOT NULL,
            kind TEXT NOT NULL, detail TEXT NOT NULL, ticket TEXT NOT NULL)""")
        self.db.execute("""CREATE INDEX IF NOT EXISTS incident_event_order
            ON incident_event(incident, seq)""")

        self.db.execute("""CREATE TABLE IF NOT EXISTS incident_comment (
            event INTEGER PRIMARY KEY REFERENCES incident_event(seq), body TEXT NOT NULL)""")

    def comment(self, key):
        row = self.db.execute(
            """SELECT c.body FROM incident_event e LEFT JOIN incident_comment c ON c.event=e.seq
               WHERE e.incident=? AND e.kind='outcome' ORDER BY e.seq DESC LIMIT 1""", (key,)
        ).fetchone()
        return row[0] if row else None

    def handover_progress(self, case, events):
        key, digest = case["id"], case["revision"]
        if case["task"] == "confirm":
            ticket = case["ticket"] or ""
        else:
            ticket = next((e[3] for e in reversed(events) if e[1] == "confirm"), None)
            if ticket is None:
                # Earlier versions did not record confirmations.
                rows = self.db.execute(
                    "SELECT ticket FROM checklist_progress WHERE incident=? AND digest=? LIMIT 2",
                    (key, digest),
                ).fetchall()
                if len(rows) != 1:
                    return None
                ticket = rows[0][0]
        return self.progress(key, digest, ticket)[1]

    def _record(self, key, kind, detail="", ticket=""):
        return self.db.execute(
            "INSERT INTO incident_event(incident,observed,kind,detail,ticket) VALUES (?,?,?,?,?)",
            (key, datetime.now(timezone.utc).isoformat(), kind, detail, ticket),
        ).lastrowid

    def history(self, key):
        return self.db.execute(
            "SELECT observed,kind,detail,ticket FROM incident_event WHERE incident=? ORDER BY seq",
            (key,),
        ).fetchall()

    def progress(self, key, digest, ticket):
        row = self.db.execute(
            "SELECT version,done,resume FROM checklist_progress WHERE incident=? AND digest=? AND ticket=?",
            (key, digest, ticket),
        ).fetchone()
        return (row[0], set(json.loads(row[1])), row[2]) if row else (0, set(), 0)

    def save_progress(self, key, digest, ticket, version, index, checked, total, action=None):
        with self.db:
            current, done, _ = self.progress(key, digest, ticket)
            if version != current:
                return False
            if checked:
                done.add(index)
            else:
                done.discard(index)
            resume = next((i for i in range(index, total) if i not in done), None)
            if resume is None:
                resume = next((i for i in range(index) if i not in done), total)
            changed = self.db.execute(
                """INSERT INTO checklist_progress VALUES (?,?,?,?,?,?)
                ON CONFLICT(incident,digest,ticket) DO UPDATE SET
                    version=excluded.version, done=excluded.done, resume=excluded.resume
                WHERE checklist_progress.version=?""",
                (
                    key,
                    digest,
                    ticket,
                    version + 1,
                    json.dumps(sorted(done)),
                    resume,
                    version,
                ),
            ).rowcount
            if changed:
                label = f"Punkt {index + 1}"
                if action:
                    label += " – " + action
                self._record(key, "checked" if checked else "unchecked", label, ticket)
            return changed == 1

    def workflow(self, key):
        row = self.db.execute(
            "SELECT workflow FROM revision WHERE id=?", (key,)
        ).fetchone()
        if not row or row[0] not in TITLES:
            raise APIError("Unbekannter Ablauf")
        return row[0]

    def keys(self):
        return [
            row[0]
            for row in self.db.execute("SELECT id FROM incident ORDER BY rowid DESC")
        ]

    def exists(self, key):
        return (
            self.db.execute("SELECT 1 FROM incident WHERE id=?", (key,)).fetchone()
            is not None
        )

    def create(self, key, revision="legacy", workflow="smarttag"):
        if workflow not in TITLES:
            raise ValueError("Unbekannter Ablauf")
        run = "hd-" + key
        with self.db:
            new = self.db.execute(
                "INSERT OR IGNORE INTO incident (id,run,result,created) VALUES (?,?,NULL,?)",
                (key, run, datetime.now(timezone.utc).isoformat()),
            ).rowcount
            if new:
                self.db.execute(
                    "INSERT INTO revision (id,digest,workflow) VALUES (?,?,?)",
                    (key, revision, workflow),
                )
                self._record(key, "created")
        if not new:
            if self.workflow(key) != workflow:
                raise ValueError("Abweichender Ablauf")
            if not self.db.execute(
                "SELECT 1 FROM revision WHERE id=? AND started=0", (key,)
            ).fetchone():
                return run
            # Recover a lost start response without blindly starting another run.
            try:
                self.api(f"dag-runs/{workflow}/{run}")
                self.mark_started(key)
                return run
            except APIError as exc:
                if exc.args != (404,):
                    raise
            if self.revision(key) != revision:
                raise APIError("Checklistenstand geändert")
        response = self.api(
            f"dags/{workflow}/start", {"dagRunId": run, "params": "INCIDENT=" + key}
        )
        if response.get("dagRunId") != run:
            raise APIError("Run-ID")
        self.mark_started(key)
        return run

    def mark_started(self, key):
        with self.db:
            if self.db.execute(
                "UPDATE revision SET started=1 WHERE id=? AND started=0", (key,)
            ).rowcount:
                self._record(key, "started")

    def revision(self, key):
        row = self.db.execute(
            "SELECT digest FROM revision WHERE id=?", (key,)
        ).fetchone()
        return row[0] if row else None

    def read(self, key):
        run, created = self.db.execute(
            "SELECT run,created FROM incident WHERE id=?", (key,)
        ).fetchone()
        workflow = self.workflow(key)
        path = f"dag-runs/{workflow}/{run}"
        d = self.api(path)["dagRunDetails"]
        if (d["name"], d["dagRunId"], d["params"]) != (
            workflow,
            run,
            "INCIDENT=" + key,
        ):
            raise APIError("Identität")
        self.mark_started(key)
        status = d["statusLabel"]
        task = result = prompt = None
        approval = False
        child_id = ticket = None
        if status == "waiting":
            nodes = [n for n in d["nodes"] if n["statusLabel"] == "waiting"]
            if (
                workflow != "smarttag"
                and len(nodes) == 1
                and nodes[0]["step"]["id"] == "battery"
            ):
                refs = nodes[0].get("subRuns") or []
                if len(refs) != 1 or refs[0].get("dagName") != "m-st-001":
                    raise APIError("Unklare Maßnahme")
                child_id = refs[0].get("dagRunId", "")
                if not re.fullmatch(r"[a-zA-Z0-9_-]+", child_id):
                    raise APIError("Kindlauf-ID")
                child = self.api(f"{path}/sub-dag-runs/{child_id}")["dagRunDetails"]
                expected = dict(
                    name="m-st-001",
                    dagRunId=child_id,
                    parentDAGRunId=run,
                    parentDAGRunName=workflow,
                    rootDAGRunId=run,
                    rootDAGRunName=workflow,
                )
                if any(child.get(k) != v for k, v in expected.items()):
                    raise APIError("Falscher Kindlauf")
                gates = [
                    n["step"] for n in child["nodes"] if n["statusLabel"] == "waiting"
                ]
                if (
                    child["statusLabel"] == "waiting"
                    and len(gates) == 1
                    and gates[0]["id"] == "confirm"
                    and "approval" in gates[0]
                ):
                    task, prompt = "confirm", gates[0]["approval"]["prompt"]
                    approval = True
                    ticket = sha256(
                        f"{run}:{child_id}:{child['attemptId']}".encode()
                    ).hexdigest()
            elif len(nodes) == 1 and "humanTask" in nodes[0]["step"]:
                step = nodes[0]["step"]
                if step["id"] == "outcome" or workflow == "smarttag":
                    task, prompt = step["id"], step["humanTask"]["prompt"]
            elif (
                workflow == "smarttag"
                and len(nodes) == 1
                and "approval" in nodes[0]["step"]
            ):
                step = nodes[0]["step"]
                if step["id"] == "confirm":
                    approval = True
                    task, prompt = "confirm", step["approval"]["prompt"]
        if status == "succeeded":
            output = self.api(path + "/steps/outcome/outputs")
            values = [
                o["value"]
                for o in output["outputs"]
                if o["name"] == "result" and not o["truncated"]
            ]
            if len(values) != 1 or values[0] not in ("solved", "unresolved"):
                raise APIError("Ergebnis")
            result = values[0]
            with self.db:
                if self.db.execute(
                    "UPDATE incident SET result=? WHERE id=? AND result IS NOT ?",
                    (result, key, result),
                ).rowcount:
                    self._record(key, "result", result)
        return dict(
            id=key,
            run=run,
            revision=self.revision(key),
            created_at=created,
            title=TITLES[workflow],
            workflow=workflow,
            child_id=child_id,
            ticket=ticket,
            checklist_id="M-ST-001",
            technical=status,
            approval=approval,
            task=task,
            prompt=prompt,
            result=result.upper() if result else None,
            status=result.upper() if result else "OPEN",
        )

    def complete(self, key, task, value, ticket=None, comment=""):
        if (task, value) not in (
            ("confirm", "done"),
            ("outcome", "solved"),
            ("outcome", "unresolved"),
        ):
            raise ValueError
        current = self.read(key)
        if current["task"] != task or current["ticket"] != ticket:
            return False
        path = f"dag-runs/{current['workflow']}/{current['run']}"
        if current["approval"]:
            run = current["run"]
            if current["child_id"]:
                run = current["child_id"]
                path += f"/sub-dag-runs/{run}"
            reply = self.api(path + "/steps/confirm/approve", {})
            if reply.get("dagRunId") != run or reply.get("stepName") != "confirm":
                raise APIError("Freigabe")
        else:
            self.api(
                f"{path}/human-tasks/{task}/complete",
                {} if task == "confirm" else {"result": value},
            )
        with self.db:
            event = self._record(key, task, value, ticket or "")
            if value == "unresolved" and comment:
                self.db.execute("INSERT INTO incident_comment VALUES (?,?)", (event, comment))
        return True
