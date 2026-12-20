"""Bounded local outbox; a slow or ambiguous remote response never blocks the graph."""

import contextlib
import json
import logging
import os
import sqlite3
import threading
import time
import uuid
from pathlib import Path

import httpx
from pydantic import SecretStr

from . import export
from .policy import ExportText, Recording, Settings, load
from .trace import Segment, stable

log = logging.getLogger(__name__)


def identity(dest, target, tier):
    return stable(dest, target.url, export.project(target, tier))


class Hub:
    def __init__(self, core, directory: Path, fixture=False, *, config=None):
        try:
            self.settings = config or load(core)
        except Exception:
            log.error("Invalid observability configuration; export disabled")
            self.settings = Settings()
        self.fixture = fixture
        keys = [v.get_secret_value() for v in vars(core).values() if isinstance(v, SecretStr)]
        for t in self.settings.targets.values():
            keys.extend(v.get_secret_value() for v in vars(t).values() if isinstance(v, SecretStr))
        if self.settings.team_token:
            keys.append(self.settings.team_token.get_secret_value())
        self.text = ExportText(tuple(keys))
        self.path = directory / "outbox.sqlite"
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.worker = None
        if self.settings.targets:
            try:
                directory.mkdir(mode=0o700, parents=True, exist_ok=True)
                with self.db() as db:
                    db.executescript("""
                    CREATE TABLE IF NOT EXISTS imports(id TEXT PRIMARY KEY, dest TEXT, target TEXT, tier TEXT, expires REAL, state TEXT, receipt TEXT);
                    CREATE TABLE IF NOT EXISTS traces(trace TEXT, dest TEXT, target TEXT, tier TEXT, case_id TEXT,
                        segment TEXT, created REAL, expires REAL, status TEXT, PRIMARY KEY(trace,dest));
                    CREATE INDEX IF NOT EXISTS by_case ON traces(case_id,created);
                    CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, dest TEXT, trace TEXT, action TEXT, payload TEXT,
                        created REAL, ready REAL, state TEXT);
                    """)
                os.chmod(self.path, 0o600)
                self.worker = threading.Thread(target=self._loop, name="observation-export", daemon=True)
                self.worker.start()
            except (OSError, sqlite3.Error):
                log.warning("Observability storage unavailable; export disabled")
                self.settings = Settings()

    @contextlib.contextmanager
    def db(self):
        with contextlib.closing(sqlite3.connect(self.path, timeout=2)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA secure_delete=ON")
            with db:
                yield db

    def policy(self, config=None):
        return (
            Recording.model_validate(config)
            if config is not None
            else (Recording() if self.fixture else self.settings.service)
        )

    def begin(self, case):
        try:
            policy = self.policy(case.meta.get("observability"))
            if policy.level != "off" and any(d in self.settings.targets for d in policy.destinations):
                return Segment(self, case, policy)
        except Exception:
            log.warning("Observability segment unavailable")
        return None

    def submit(self, segment, case, policy, tags, start, end, rows, status, dropped=0):
        if not self.worker:
            return
        try:
            for dest in set(policy.destinations):
                target = self.settings.targets.get(dest)
                if not target or policy.level == "off":
                    continue
                canonical = stable(segment, "basic")
                for tier in (
                    ["basic", "detail"] if policy.level == "detail" and target.detail_project else ["basic"]
                ):
                    trace = stable(segment, tier)
                    root = dict(
                        id="root",
                        parent=None,
                        kind="CHAIN",
                        name="PrivFrame",
                        start=start,
                        end=end,
                        meta={"status": status, "dropped": dropped},
                        error=status == "FAILED",
                    )
                    selected = []
                    for r in rows:
                        if tier == "basic" and r.get("detailOnly"):
                            continue
                        if tier == "detail" and r["kind"] == "LLM":
                            continue  # the accounting observation lives only in the canonical project
                        row = {k: v for k, v in r.items() if k not in {"input", "output", "detailOnly"}}
                        if tier == "detail":
                            row.update({k: r[k] for k in ("input", "output") if k in r})
                        selected.append(row)
                    ids = {r["id"] for r in selected}
                    for row in selected:
                        if row["parent"] not in ids:
                            row["parent"] = "root"
                    doc = dict(
                        trace=trace,
                        case=case,
                        tags=tags,
                        tier=tier,
                        rows=[root, *selected],
                        canonical=export.link(dest, target, "basic", canonical),
                    )
                    if tier == "basic" and policy.level == "detail" and target.detail_project:
                        root["meta"]["detailTrace"] = export.link(
                            dest, target, "detail", stable(segment, "detail")
                        )
                    now = time.time()
                    days = self.settings.basic_days if tier == "basic" else self.settings.detail_days
                    with self.db() as db:
                        db.execute("BEGIN IMMEDIATE")
                        if db.execute(
                            "INSERT OR IGNORE INTO traces VALUES (?,?,?,?,?,?,?,?,?)",
                            (
                                trace,
                                dest,
                                identity(dest, target, tier),
                                tier,
                                case,
                                segment,
                                now,
                                now + days * 86400,
                                "queued",
                            ),
                        ).rowcount:
                            self._enqueue(db, dest, trace, "trace", doc, trace)
            self.wake.set()
        except Exception:
            log.warning("Could not queue observation")

    def _enqueue(self, db, dest, trace, action, doc, key):
        payload = json.dumps(doc, ensure_ascii=False)
        used = db.execute("SELECT coalesce(sum(length(cast(payload AS blob))),0) FROM jobs").fetchone()[0]
        if used + len(payload.encode()) > self.settings.queue_bytes:
            if action == "trace":
                db.execute("UPDATE traces SET status='queue_full' WHERE dest=? AND trace=?", (dest, trace))
            return
        now = time.time()
        db.execute(
            "INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload, state='ready',ready=excluded.ready",
            (stable(dest, action, key), dest, trace, action, payload, now, now, "ready"),
        )

    def scores(self, case, scores, at):
        if not self.worker or not case or not at:
            return
        try:
            with self.db() as db:
                db.execute("BEGIN IMMEDIATE")
                rows = db.execute(
                    "SELECT * FROM traces WHERE case_id=? AND tier='basic' ORDER BY created DESC", (case,)
                ).fetchall()
                seen = set()
                for r in rows:
                    dest, trace = r["dest"], r["trace"]
                    if dest in seen:
                        continue
                    seen.add(dest)
                    for s in scores:
                        name = (
                            s["evaluator"]
                            + "/"
                            + s["metric"]
                            + ("/" + s["section"] if s.get("section") else "")
                        )
                        sid = str(uuid.UUID(hex=stable(trace, name)))
                        doc = dict(
                            trace=trace, tier="basic", score=dict(id=sid, name=name, value=s["value"], at=at)
                        )
                        self._enqueue(db, dest, trace, "score", doc, sid)
            self.wake.set()
        except Exception:
            log.warning("Could not queue scores")

    def links(self, case):
        if not self.worker:
            return []
        with self.db() as db:
            return [
                dict(
                    destination=r["dest"],
                    level=r["tier"],
                    trace=r["trace"],
                    status=r["status"],
                    url=export.link(r["dest"], t, r["tier"], r["trace"]),
                )
                for r in db.execute("SELECT * FROM traces WHERE case_id=? ORDER BY created DESC", (case,))
                if (t := self.settings.targets.get(r["dest"]))
                and identity(r["dest"], t, r["tier"]) == r["target"]
            ]

    def maintain(self, db, now):
        stale = now - self.settings.queue_hours * 3600
        db.execute(
            """UPDATE traces SET status='expired' WHERE status='queued' AND EXISTS
                   (SELECT 1 FROM jobs WHERE jobs.trace=traces.trace AND jobs.dest=traces.dest AND jobs.created<? AND action='trace')""",
            (stale,),
        )
        # A process could have died between remote acceptance and receipt. Never replay that trace.
        db.execute(
            """UPDATE traces SET status='unknown' WHERE EXISTS
                   (SELECT 1 FROM jobs WHERE jobs.trace=traces.trace AND jobs.dest=traces.dest AND action='trace'
                   AND state='sending' AND ready<?)""",
            (now - 120,),
        )
        db.execute(
            "DELETE FROM jobs WHERE (action NOT IN ('delete','verify_delete') AND created<?) OR (action='trace' AND state='sending' AND ready<?)",
            (stale, now - 120),
        )
        db.execute(
            "UPDATE jobs SET state='ready' WHERE action!='trace' AND state='sending' AND ready<?",
            (now - 120,),
        )
        for r in db.execute(
            "SELECT * FROM traces WHERE expires<? AND status IN ('sent','unknown','delete_pending')", (now,)
        ).fetchall():
            if not db.execute(
                "SELECT 1 FROM jobs WHERE trace=? AND dest=? AND action='delete'", (r["trace"], r["dest"])
            ).fetchone():
                self._enqueue(
                    db, r["dest"], r["trace"], "delete", dict(tier=r["tier"], trace=r["trace"]), r["trace"]
                )
            db.execute(
                "UPDATE traces SET status='delete_pending' WHERE trace=? AND dest=?", (r["trace"], r["dest"])
            )
        db.execute(
            "DELETE FROM traces WHERE expires<? AND status IN ('expired','rejected','queue_full','deleted')",
            (now,),
        )

    def _next(self, client):
        now = time.time()
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            self.maintain(db, now)
            row = db.execute(
                """SELECT j.*,t.tier,t.target FROM jobs j JOIN traces t ON t.dest=j.dest AND t.trace=j.trace
                   WHERE j.state='ready' AND j.ready<=? AND (j.action!='score' OR t.status='sent')
                   ORDER BY j.created LIMIT 1""",
                (now,),
            ).fetchone()
            if row is None:
                return False
            db.execute("UPDATE jobs SET state='sending',ready=? WHERE id=?", (now, row["id"]))
        dest, action = row["dest"], row["action"]
        target = self.settings.targets.get(dest)
        result = "sent"
        retry = False
        try:
            if not target or identity(dest, target, row["tier"]) != row["target"]:
                raise ValueError("destination changed")
            if action == "verify_delete":
                retry = export.has_root(client, dest, target, row["tier"], row["trace"])
            else:
                export.deliver(client, dest, target, json.loads(row["payload"]), action)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            retry = True  # connection never established
        except httpx.HTTPStatusError as err:
            status = err.response.status_code
            retry = status == 429 or (
                action != "trace" and (status >= 500 or (action == "score" and status == 404))
            )
            result = "unknown" if status >= 500 else "rejected"
        except Exception:
            retry = action != "trace" and target is not None
            result = "unknown"
        with self.db() as db:
            if retry or (action in {"delete", "verify_delete"} and result != "sent"):
                db.execute(
                    "UPDATE jobs SET ready=?,state='ready' WHERE id=? AND state='sending'",
                    (time.time() + 30, row["id"]),
                )
            else:
                db.execute("DELETE FROM jobs WHERE id=? AND state='sending'", (row["id"],))
                if action == "delete":
                    self._enqueue(
                        db, dest, row["trace"], "verify_delete", json.loads(row["payload"]), row["trace"]
                    )
                    db.execute(
                        "UPDATE traces SET status='deleting' WHERE dest=? AND trace=?", (dest, row["trace"])
                    )
                if action in ("trace", "verify_delete"):
                    db.execute(
                        "UPDATE traces SET status=? WHERE dest=? AND trace=?",
                        ("deleted" if action == "verify_delete" else result, dest, row["trace"]),
                    )
                if action == "score" and result != "sent":
                    log.warning("Score export %s to %s", result, dest)
        return True

    def reconcile(self, client):
        with self.db() as db:
            pending = db.execute(
                "SELECT * FROM traces WHERE status='unknown' AND expires>? ORDER BY created DESC LIMIT 16",
                (time.time(),),
            ).fetchall()
        for row in pending:
            dest, tier, trace = row["dest"], row["tier"], row["trace"]
            target = self.settings.targets.get(dest)
            if not target or identity(dest, target, tier) != row["target"]:
                continue
            try:
                if export.has_root(client, dest, target, tier, trace):
                    with self.db() as db:
                        db.execute(
                            "UPDATE traces SET status='sent' WHERE trace=? AND dest=? AND status='unknown'",
                            (trace, dest),
                        )
            except (ValueError, httpx.HTTPError):
                continue

    def _loop(self):
        next_cleanup = 0.0
        with httpx.Client(timeout=8, trust_env=False) as client:
            while not self.stop.is_set():
                try:
                    if time.monotonic() >= next_cleanup:
                        from .archive import expire_one

                        next_cleanup = time.monotonic() + 30
                        try:
                            expire_one(client, self)
                            self.reconcile(client)
                        except Exception:
                            log.warning("Historical import retention pending")
                    if self._next(client):
                        continue
                except Exception:
                    log.warning("Observability worker unavailable")
                self.wake.wait(5)
                self.wake.clear()

    def close(self):
        self.stop.set()
        self.wake.set()
        if self.worker:
            self.worker.join(timeout=1)
