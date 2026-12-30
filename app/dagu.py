"""Backend probe. Only incident identity and business result are durable here."""

import sqlite3

from datetime import datetime, timezone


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

    def create(self, key, revision="legacy"):
        run = "hd-" + key
        with self.db:
            new = self.db.execute(
                "INSERT OR IGNORE INTO incident VALUES (?,?,NULL,?)",
                (key, run, datetime.now(timezone.utc).isoformat()),
            ).rowcount
            if new:
                self.db.execute("INSERT INTO revision (id,digest) VALUES (?,?)", (key, revision))
        if not new:
            if not self.db.execute(
                "SELECT 1 FROM revision WHERE id=? AND started=0", (key,)
            ).fetchone():
                return run
            # Recover a lost start response without blindly starting another run.
            try:
                self.api("dag-runs/smarttag/" + run)
                self.mark_started(key)
                return run
            except APIError as exc:
                if exc.args != (404,):
                    raise
            if self.revision(key) != revision:
                raise APIError("Checklistenstand geändert")
        response = self.api(
            "dags/smarttag/start", {"dagRunId": run, "params": "INCIDENT=" + key}
        )
        if response.get("dagRunId") != run:
            raise APIError("Run-ID")
        self.mark_started(key)
        return run

    def mark_started(self, key):
        with self.db:
            self.db.execute("UPDATE revision SET started=1 WHERE id=? AND started=0", (key,))

    def revision(self, key):
        row = self.db.execute("SELECT digest FROM revision WHERE id=?", (key,)).fetchone()
        return row[0] if row else None

    def read(self, key):
        run, created = self.db.execute(
            "SELECT run,created FROM incident WHERE id=?", (key,)
        ).fetchone()
        path = "dag-runs/smarttag/" + run
        d = self.api(path)["dagRunDetails"]
        if (d["name"], d["dagRunId"], d["params"]) != (
            "smarttag",
            run,
            "INCIDENT=" + key,
        ):
            raise APIError("Identität")
        self.mark_started(key)
        status = d["statusLabel"]
        task = result = prompt = None
        approval = False
        if status == "waiting":
            nodes = [n for n in d["nodes"] if n["statusLabel"] == "waiting"]
            if len(nodes) == 1 and "humanTask" in nodes[0]["step"]:
                step = nodes[0]["step"]
                task, prompt = step["id"], step["humanTask"]["prompt"]
            elif len(nodes) == 1 and "approval" in nodes[0]["step"]:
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
                self.db.execute(
                    "UPDATE incident SET result=? WHERE id=?", (result, key)
                )
        return dict(
            id=key,
            run=run,
            revision=self.revision(key),
            created_at=created,
            title="SmartTag funktioniert nicht",
            checklist_id="M-ST-001",
            technical=status,
            approval=approval,
            task=task,
            prompt=prompt,
            result=result.upper() if result else None,
            status=result.upper() if result else "OPEN",
        )

    def complete(self, key, task, value):
        if (task, value) not in (
            ("confirm", "done"),
            ("outcome", "solved"),
            ("outcome", "unresolved"),
        ):
            raise ValueError
        current = self.read(key)
        if current["task"] != task:
            return False
        if current["approval"]:
            run = current["run"]
            reply = self.api(f"dag-runs/smarttag/{run}/steps/confirm/approve", {})
            if reply.get("dagRunId") != run or reply.get("stepName") != "confirm":
                raise APIError("Freigabe")
            return True
        self.api(
            f"dag-runs/smarttag/hd-{key}/human-tasks/{task}/complete",
            {} if task == "confirm" else {"result": value},
        )
        return True
