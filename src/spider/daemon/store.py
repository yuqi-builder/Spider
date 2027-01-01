"""SQLite persistence for flows, rules, marks, baseline, and WebSocket messages."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from .. import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS flows (
  seq           INTEGER PRIMARY KEY,
  id            TEXT UNIQUE NOT NULL,
  ts_start      REAL NOT NULL,
  ts_end        REAL,
  method        TEXT,
  scheme        TEXT,
  host          TEXT,
  port          INTEGER,
  path          TEXT,
  query         TEXT,
  http_version  TEXT,
  req_headers   TEXT,
  req_body      BLOB,
  req_body_file TEXT,
  req_size      INTEGER DEFAULT 0,
  status        INTEGER,
  resp_headers  TEXT,
  resp_body     BLOB,
  resp_body_file TEXT,
  resp_size     INTEGER DEFAULT 0,
  content_type  TEXT,
  duration_ms   REAL,
  error         TEXT,
  mocked_by     TEXT,
  session       TEXT DEFAULT 'default',
  is_websocket  INTEGER DEFAULT 0,
  ws_count      INTEGER DEFAULT 0,
  mapped_to     TEXT,
  llm_meta      TEXT
);
CREATE INDEX IF NOT EXISTS idx_flows_ts ON flows(ts_start DESC);
CREATE INDEX IF NOT EXISTS idx_flows_host_path ON flows(host, path);
CREATE INDEX IF NOT EXISTS idx_flows_mocked ON flows(mocked_by);

CREATE TABLE IF NOT EXISTS rules (
  seq         INTEGER PRIMARY KEY,
  id          TEXT UNIQUE NOT NULL,
  name        TEXT,
  rule_group  TEXT,
  session     TEXT,
  priority    INTEGER DEFAULT 0,
  match       TEXT NOT NULL,
  action      TEXT NOT NULL,
  times       INTEGER,
  hits        INTEGER DEFAULT 0,
  expires_at  REAL,
  enabled     INTEGER DEFAULT 1,
  source      TEXT DEFAULT 'cli',
  created_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS marks (
  seq       INTEGER PRIMARY KEY,
  id        TEXT UNIQUE NOT NULL,
  name      TEXT NOT NULL,
  session   TEXT DEFAULT 'default',
  flow_seq  INTEGER NOT NULL,
  ts        REAL NOT NULL,
  meta      TEXT
);

CREATE TABLE IF NOT EXISTS baseline (
  signature  TEXT PRIMARY KEY,
  method     TEXT NOT NULL,
  host       TEXT NOT NULL,
  path       TEXT NOT NULL,
  session    TEXT DEFAULT 'default',
  created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS ws_messages (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  flow_id     TEXT NOT NULL,
  seq         INTEGER NOT NULL,
  ts          REAL NOT NULL,
  from_client INTEGER NOT NULL,
  is_text     INTEGER NOT NULL,
  content     BLOB,
  size        INTEGER DEFAULT 0,
  dropped     INTEGER DEFAULT 0,
  mocked_by   TEXT
);
CREATE INDEX IF NOT EXISTS idx_ws_flow ON ws_messages(flow_id, seq);

CREATE TABLE IF NOT EXISTS breakpoints (
  seq         INTEGER PRIMARY KEY,
  id          TEXT UNIQUE NOT NULL,
  name        TEXT,
  match       TEXT NOT NULL,
  on_request  INTEGER DEFAULT 1,
  on_response INTEGER DEFAULT 0,
  enabled     INTEGER DEFAULT 1,
  hits        INTEGER DEFAULT 0,
  source      TEXT DEFAULT 'web',
  created_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS scripts (
  seq        INTEGER PRIMARY KEY,
  id         TEXT UNIQUE NOT NULL,
  name       TEXT NOT NULL,
  lang       TEXT DEFAULT 'python',
  match      TEXT NOT NULL,
  code       TEXT NOT NULL,
  enabled    INTEGER DEFAULT 1,
  hits       INTEGER DEFAULT 0,
  last_error TEXT,
  source     TEXT DEFAULT 'web',
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""

SUMMARY_COLS = (
    "seq, id, ts_start, ts_end, method, scheme, host, port, path, query, status, "
    "req_size, resp_size, content_type, duration_ms, error, mocked_by, "
    "session, is_websocket, ws_count, mapped_to, llm_meta"
)


class Store:
    def __init__(self, path: Path | None = None, bodies: Path | None = None):
        self.path = path or config.db_path()
        self.bodies = bodies or config.bodies_dir()
        self.bodies.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.executescript(SCHEMA)
        self._migrate()
        self._flow_seq = self._load_seq("flow_seq", "flows")
        self._rule_seq = self._load_seq("rule_seq", "rules")
        self._mark_seq = self._load_seq("mark_seq", "marks")
        self._bp_seq = self._load_seq("bp_seq", "breakpoints")
        self._script_seq = self._load_seq("script_seq", "scripts")

    def _migrate(self) -> None:
        rule_cols = {r[1] for r in self.conn.execute("PRAGMA table_info(rules)").fetchall()}
        if "rule_group" not in rule_cols:
            self.conn.execute("ALTER TABLE rules ADD COLUMN rule_group TEXT")
        if "session" not in rule_cols:
            self.conn.execute("ALTER TABLE rules ADD COLUMN session TEXT")

        flow_cols = {r[1] for r in self.conn.execute("PRAGMA table_info(flows)").fetchall()}
        if "session" not in flow_cols:
            self.conn.execute("ALTER TABLE flows ADD COLUMN session TEXT DEFAULT 'default'")
        if "is_websocket" not in flow_cols:
            self.conn.execute("ALTER TABLE flows ADD COLUMN is_websocket INTEGER DEFAULT 0")
        if "ws_count" not in flow_cols:
            self.conn.execute("ALTER TABLE flows ADD COLUMN ws_count INTEGER DEFAULT 0")
        if "mapped_to" not in flow_cols:
            self.conn.execute("ALTER TABLE flows ADD COLUMN mapped_to TEXT")
        if "llm_meta" not in flow_cols:
            self.conn.execute("ALTER TABLE flows ADD COLUMN llm_meta TEXT")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_flows_session ON flows(session)")

    # ---------- sequences ----------
    def _load_seq(self, key: str, table: str) -> int:
        row = self.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        stored = int(row[0]) if row else 0
        mx = self.conn.execute(f"SELECT COALESCE(MAX(seq), 0) FROM {table}").fetchone()[0]
        return max(stored, mx)

    def _next(self, key: str) -> int:
        attr_map = {
            "flow_seq": "_flow_seq",
            "rule_seq": "_rule_seq",
            "mark_seq": "_mark_seq",
            "bp_seq": "_bp_seq",
            "script_seq": "_script_seq",
        }
        attr = attr_map[key]
        val = getattr(self, attr) + 1
        setattr(self, attr, val)
        self.conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", (key, str(val)))
        return val

    def current_flow_seq(self) -> int:
        with self.lock:
            return self._flow_seq

    def next_flow_id(self) -> tuple[int, str]:
        with self.lock:
            n = self._next("flow_seq")
        return n, f"f{n}"

    def next_rule_id(self) -> tuple[int, str]:
        with self.lock:
            n = self._next("rule_seq")
        return n, f"m{n}"

    def next_mark_id(self) -> tuple[int, str]:
        with self.lock:
            n = self._next("mark_seq")
        return n, f"mk{n}"

    def next_breakpoint_id(self) -> tuple[int, str]:
        with self.lock:
            n = self._next("bp_seq")
        return n, f"bp{n}"

    def next_script_id(self) -> tuple[int, str]:
        with self.lock:
            n = self._next("script_seq")
        return n, f"s{n}"

    # ---------- bodies ----------
    def _store_body(self, flow_id: str, side: str, body: bytes | None) -> tuple[bytes | None, str | None]:
        if not body:
            return None, None
        if len(body) <= config.INLINE_BODY_LIMIT:
            return body, None
        p = self.bodies / f"{flow_id}.{side}"
        p.write_bytes(body)
        return None, str(p)

    def read_body(self, row: sqlite3.Row | dict, side: str) -> bytes:
        inline = row[f"{side}_body"]
        if inline is not None:
            return bytes(inline)
        f = row[f"{side}_body_file"]
        if f:
            try:
                return Path(f).read_bytes()
            except OSError:
                return b""
        return b""

    def cleanup_orphan_bodies(self) -> int:
        """Delete files in bodies/ that are no longer referenced by any row in flows."""
        with self.lock:
            rows = self.conn.execute(
                "SELECT req_body_file, resp_body_file FROM flows "
                "WHERE req_body_file IS NOT NULL OR resp_body_file IS NOT NULL"
            ).fetchall()
        referenced = set()
        for r in rows:
            if r[0]:
                referenced.add(Path(r[0]).name)
            if r[1]:
                referenced.add(Path(r[1]).name)
        removed = 0
        for p in self.bodies.glob("f*.*"):
            if p.name not in referenced:
                try:
                    p.unlink()
                    removed += 1
                except OSError:
                    pass
        return removed

    # ---------- flows ----------
    def insert_flow(self, rec: dict[str, Any], max_flows: int = 0) -> None:
        rec = dict(rec)
        seq = rec.pop("seq")
        req_body, req_file = self._store_body(rec["id"], "req", rec.pop("req_body_bytes", None))
        resp_body, resp_file = self._store_body(rec["id"], "resp", rec.pop("resp_body_bytes", None))
        rec.setdefault("session", config.DEFAULT_SESSION)
        rec.setdefault("is_websocket", 0)
        rec.setdefault("ws_count", 0)
        rec.setdefault("mapped_to", None)
        llm_meta = rec.get("llm_meta")
        if isinstance(llm_meta, dict):
            rec["llm_meta"] = json.dumps(llm_meta, ensure_ascii=False)
        else:
            rec.setdefault("llm_meta", None)
        rec.update(
            seq=seq,
            req_body=req_body,
            req_body_file=req_file,
            resp_body=resp_body,
            resp_body_file=resp_file,
            req_headers=json.dumps(rec.get("req_headers") or []),
            resp_headers=json.dumps(rec.get("resp_headers") or []) if rec.get("resp_headers") is not None else None,
        )
        cols = ", ".join(rec.keys())
        qs = ", ".join("?" for _ in rec)
        with self.lock:
            self.conn.execute(f"INSERT INTO flows ({cols}) VALUES ({qs})", tuple(rec.values()))
        if max_flows > 0:
            self.prune_flows(max_flows)

    def prune_flows(self, max_flows: int) -> int:
        if max_flows <= 0:
            return 0
        files_to_delete: list[str] = []
        with self.lock:
            count = self.conn.execute("SELECT COUNT(*) FROM flows").fetchone()[0]
            excess = count - max_flows
            if excess <= 0:
                return 0
            old_rows = self.conn.execute(
                "SELECT id, req_body_file, resp_body_file FROM flows ORDER BY seq ASC LIMIT ?",
                (excess,),
            ).fetchall()
            ids = [r[0] for r in old_rows]
            for r in old_rows:
                if r[1]:
                    files_to_delete.append(r[1])
                if r[2]:
                    files_to_delete.append(r[2])
            if ids:
                qs = ",".join("?" for _ in ids)
                self.conn.execute(f"DELETE FROM flows WHERE id IN ({qs})", ids)
                self.conn.execute(f"DELETE FROM ws_messages WHERE flow_id IN ({qs})", ids)
        for fp in files_to_delete:
            try:
                Path(fp).unlink(missing_ok=True)
            except OSError:
                pass
        return len(old_rows)

    def get_flow(self, flow_id: str) -> sqlite3.Row | None:
        with self.lock:
            return self.conn.execute("SELECT * FROM flows WHERE id=?", (flow_id,)).fetchone()

    def get_flow_summary(self, flow_id: str) -> dict | None:
        with self.lock:
            row = self.conn.execute(f"SELECT {SUMMARY_COLS} FROM flows WHERE id=?", (flow_id,)).fetchone()
        return dict(row) if row else None

    def query_flows(
        self,
        where: list[str],
        params: list[Any],
        limit: int = 20,
        offset: int = 0,
        order: str = "DESC",
    ) -> tuple[int, list[dict]]:
        w = (" WHERE " + " AND ".join(where)) if where else ""
        with self.lock:
            total = self.conn.execute(f"SELECT COUNT(*) FROM flows{w}", params).fetchone()[0]
            rows = self.conn.execute(
                f"SELECT {SUMMARY_COLS} FROM flows{w} ORDER BY seq {order} LIMIT ? OFFSET ?",
                [*params, limit, offset],
            ).fetchall()
        return total, [dict(r) for r in rows]

    def query_flows_full(
        self,
        where: list[str],
        params: list[Any],
        limit: int = 200,
        offset: int = 0,
        order: str = "ASC",
    ) -> list[sqlite3.Row]:
        w = (" WHERE " + " AND ".join(where)) if where else ""
        with self.lock:
            return self.conn.execute(
                f"SELECT * FROM flows{w} ORDER BY seq {order} LIMIT ? OFFSET ?",
                [*params, limit, offset],
            ).fetchall()

    def clear_flows(self, session: str | None = None) -> int:
        files_to_delete: list[str] = []
        with self.lock:
            if session:
                rows = self.conn.execute(
                    "SELECT id, req_body_file, resp_body_file FROM flows WHERE session=?", (session,)
                ).fetchall()
                n = len(rows)
                ids = [r[0] for r in rows]
                for r in rows:
                    if r[1]:
                        files_to_delete.append(r[1])
                    if r[2]:
                        files_to_delete.append(r[2])
                if ids:
                    qs = ",".join("?" for _ in ids)
                    self.conn.execute(f"DELETE FROM ws_messages WHERE flow_id IN ({qs})", ids)
                self.conn.execute("DELETE FROM flows WHERE session=?", (session,))
            else:
                n = self.conn.execute("SELECT COUNT(*) FROM flows").fetchone()[0]
                self.conn.execute("DELETE FROM flows")
                self.conn.execute("DELETE FROM ws_messages")
        if session:
            for fp in files_to_delete:
                try:
                    Path(fp).unlink(missing_ok=True)
                except OSError:
                    pass
        else:
            for p in self.bodies.glob("f*.*"):
                try:
                    p.unlink()
                except OSError:
                    pass
        return n

    def count_flows(self, session: str | None = None) -> int:
        with self.lock:
            if session:
                return self.conn.execute("SELECT COUNT(*) FROM flows WHERE session=?", (session,)).fetchone()[0]
            return self.conn.execute("SELECT COUNT(*) FROM flows").fetchone()[0]

    def flows_for_rule(self, rule_id: str, limit: int = 50) -> list[str]:
        with self.lock:
            rows = self.conn.execute(
                "SELECT id FROM flows WHERE mocked_by=? ORDER BY seq DESC LIMIT ?", (rule_id, limit)
            ).fetchall()
        return [r[0] for r in rows]

    def list_sessions(self) -> list[str]:
        with self.lock:
            s1 = {r[0] for r in self.conn.execute("SELECT DISTINCT session FROM flows WHERE session IS NOT NULL").fetchall()}
            s2 = {r[0] for r in self.conn.execute("SELECT DISTINCT session FROM rules WHERE session IS NOT NULL").fetchall()}
        s = s1 | s2 | {config.DEFAULT_SESSION}
        return sorted(s)

    # ---------- websocket messages ----------
    def insert_ws_message(
        self,
        flow_id: str,
        seq: int,
        ts: float,
        from_client: bool,
        is_text: bool,
        content: bytes,
        dropped: bool = False,
        mocked_by: str | None = None,
    ) -> dict[str, Any]:
        size = len(content)
        stored = content if size <= config.INLINE_BODY_LIMIT else content[: config.INLINE_BODY_LIMIT]
        with self.lock:
            self.conn.execute(
                "INSERT INTO ws_messages (flow_id, seq, ts, from_client, is_text, content, size, dropped, mocked_by) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (flow_id, seq, ts, int(from_client), int(is_text), stored, size, int(dropped), mocked_by),
            )
            self.conn.execute(
                "UPDATE flows SET is_websocket=1, ws_count=ws_count+1 WHERE id=?",
                (flow_id,),
            )
        return {
            "flow_id": flow_id,
            "seq": seq,
            "ts": round(ts, 3),
            "direction": "client" if from_client else "server",
            "is_text": is_text,
            "text": stored.decode("utf-8", errors="replace") if is_text else None,
            "size": size,
            "truncated": size > len(stored),
            "dropped": dropped,
            "mocked_by": mocked_by,
        }

    def get_ws_messages(self, flow_id: str, limit: int = 200, offset: int = 0) -> tuple[int, list[dict[str, Any]]]:
        with self.lock:
            total = self.conn.execute("SELECT COUNT(*) FROM ws_messages WHERE flow_id=?", (flow_id,)).fetchone()[0]
            rows = self.conn.execute(
                "SELECT * FROM ws_messages WHERE flow_id=? ORDER BY seq ASC LIMIT ? OFFSET ?",
                (flow_id, limit, offset),
            ).fetchall()
        items = []
        for r in rows:
            raw = bytes(r["content"] or b"")
            is_text = bool(r["is_text"])
            item: dict[str, Any] = {
                "seq": r["seq"],
                "ts": round(r["ts"], 3),
                "direction": "client" if r["from_client"] else "server",
                "is_text": is_text,
                "size": r["size"],
                "dropped": bool(r["dropped"]),
            }
            if r["mocked_by"]:
                item["mocked_by"] = r["mocked_by"]
            if is_text:
                item["text"] = raw.decode("utf-8", errors="replace")
            else:
                import base64

                item["base64"] = base64.b64encode(raw).decode()
            if r["size"] > len(raw):
                item["truncated"] = True
            items.append(item)
        return total, items

    # ---------- marks ----------
    def create_mark(self, name: str, session: str = config.DEFAULT_SESSION, meta: dict | None = None) -> dict[str, Any]:
        seq, mid = self.next_mark_id()
        now_ts = time.time()
        fseq = self.current_flow_seq()
        with self.lock:
            self.conn.execute(
                "INSERT INTO marks (seq, id, name, session, flow_seq, ts, meta) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (seq, mid, name, session, fseq, now_ts, json.dumps(meta) if meta else None),
            )
        return {
            "id": mid,
            "name": name,
            "session": session,
            "flow_seq": fseq,
            "ts": round(now_ts, 3),
            "meta": meta,
        }

    def list_marks(self, session: str | None = None) -> list[dict[str, Any]]:
        with self.lock:
            if session:
                rows = self.conn.execute(
                    "SELECT * FROM marks WHERE session=? ORDER BY seq DESC", (session,)
                ).fetchall()
            else:
                rows = self.conn.execute("SELECT * FROM marks ORDER BY seq DESC").fetchall()
        out = []
        for r in rows:
            out.append(
                {
                    "id": r["id"],
                    "name": r["name"],
                    "session": r["session"],
                    "flow_seq": r["flow_seq"],
                    "ts": round(r["ts"], 3),
                    "meta": json.loads(r["meta"]) if r["meta"] else None,
                }
            )
        return out

    def get_mark(self, ref: str, session: str | None = None) -> dict[str, Any] | None:
        with self.lock:
            row = self.conn.execute("SELECT * FROM marks WHERE id=?", (ref,)).fetchone()
            if not row:
                if session:
                    row = self.conn.execute(
                        "SELECT * FROM marks WHERE name=? AND session=? ORDER BY seq DESC LIMIT 1",
                        (ref, session),
                    ).fetchone()
                else:
                    row = self.conn.execute(
                        "SELECT * FROM marks WHERE name=? ORDER BY seq DESC LIMIT 1", (ref,)
                    ).fetchone()
        if not row:
            return None
        return {
            "id": row["id"],
            "name": row["name"],
            "session": row["session"],
            "flow_seq": row["flow_seq"],
            "ts": round(row["ts"], 3),
            "meta": json.loads(row["meta"]) if row["meta"] else None,
        }

    def delete_mark(self, ref: str) -> bool:
        with self.lock:
            cur = self.conn.execute("DELETE FROM marks WHERE id=? OR name=?", (ref, ref))
            return cur.rowcount > 0

    def clear_marks(self, session: str | None = None) -> int:
        with self.lock:
            if session:
                cur = self.conn.execute("DELETE FROM marks WHERE session=?", (session,))
            else:
                cur = self.conn.execute("DELETE FROM marks")
            return cur.rowcount

    # ---------- baseline ----------
    @staticmethod
    def flow_signature(method: str, host: str, path: str) -> str:
        return f"{(method or '').upper()} {(host or '').lower()} {path or '/'}"

    def record_baseline(
        self,
        entries: list[tuple[str, str, str]],
        session: str = config.DEFAULT_SESSION,
    ) -> list[str]:
        now_ts = time.time()
        added: list[str] = []
        with self.lock:
            for method, host, path in entries:
                sig = self.flow_signature(method, host, path)
                self.conn.execute(
                    "INSERT OR REPLACE INTO baseline (signature, method, host, path, session, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (sig, method.upper(), host.lower(), path or "/", session, now_ts),
                )
                added.append(sig)
        return sorted(set(added))

    def list_baseline(self, session: str | None = None) -> list[dict[str, Any]]:
        with self.lock:
            if session:
                rows = self.conn.execute(
                    "SELECT * FROM baseline WHERE session=? ORDER BY signature", (session,)
                ).fetchall()
            else:
                rows = self.conn.execute("SELECT * FROM baseline ORDER BY signature").fetchall()
        return [dict(r) for r in rows]

    def baseline_signatures(self, session: str | None = None) -> set[str]:
        return {r["signature"] for r in self.list_baseline(session=session)}

    def clear_baseline(self, session: str | None = None) -> int:
        with self.lock:
            if session:
                cur = self.conn.execute("DELETE FROM baseline WHERE session=?", (session,))
            else:
                cur = self.conn.execute("DELETE FROM baseline")
            return cur.rowcount

    # ---------- rules ----------
    def load_rules(self) -> list[dict]:
        with self.lock:
            rows = self.conn.execute("SELECT * FROM rules ORDER BY seq").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["group"] = d.pop("rule_group", None)
            d["match"] = json.loads(d["match"])
            d["action"] = json.loads(d["action"])
            d["enabled"] = bool(d["enabled"])
            out.append(d)
        return out

    def save_rule(self, rule: dict) -> None:
        row = dict(rule)
        row["rule_group"] = row.pop("group", None)
        row.setdefault("session", None)
        row["match"] = json.dumps(row["match"])
        row["action"] = json.dumps(row["action"])
        row["enabled"] = int(bool(row["enabled"]))
        cols = ", ".join(row.keys())
        qs = ", ".join("?" for _ in row)
        with self.lock:
            self.conn.execute(f"INSERT OR REPLACE INTO rules ({cols}) VALUES ({qs})", tuple(row.values()))

    def update_hits(self, rule_id: str, hits: int) -> None:
        with self.lock:
            self.conn.execute("UPDATE rules SET hits=? WHERE id=?", (hits, rule_id))

    def delete_rule(self, rule_id: str) -> None:
        with self.lock:
            self.conn.execute("DELETE FROM rules WHERE id=?", (rule_id,))

    def delete_all_rules(self, session: str | None = None) -> None:
        with self.lock:
            if session:
                self.conn.execute("DELETE FROM rules WHERE session=?", (session,))
            else:
                self.conn.execute("DELETE FROM rules")

    # ---------- breakpoints ----------
    def load_breakpoints(self) -> list[dict]:
        with self.lock:
            rows = self.conn.execute("SELECT * FROM breakpoints ORDER BY seq").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["match"] = json.loads(d["match"])
            d["on_request"] = bool(d["on_request"])
            d["on_response"] = bool(d["on_response"])
            d["enabled"] = bool(d["enabled"])
            out.append(d)
        return out

    def save_breakpoint(self, bp: dict) -> None:
        row = {
            "seq": bp["seq"],
            "id": bp["id"],
            "name": bp.get("name"),
            "match": json.dumps(bp["match"]),
            "on_request": int(bool(bp.get("on_request", True))),
            "on_response": int(bool(bp.get("on_response", False))),
            "enabled": int(bool(bp.get("enabled", True))),
            "hits": int(bp.get("hits") or 0),
            "source": bp.get("source") or "web",
            "created_at": bp["created_at"],
        }
        cols = ", ".join(row.keys())
        qs = ", ".join("?" for _ in row)
        with self.lock:
            self.conn.execute(f"INSERT OR REPLACE INTO breakpoints ({cols}) VALUES ({qs})", tuple(row.values()))

    def delete_breakpoint(self, bp_id: str) -> None:
        with self.lock:
            self.conn.execute("DELETE FROM breakpoints WHERE id=?", (bp_id,))

    def delete_all_breakpoints(self) -> None:
        with self.lock:
            self.conn.execute("DELETE FROM breakpoints")

    # ---------- scripts ----------
    def load_scripts(self) -> list[dict]:
        with self.lock:
            rows = self.conn.execute("SELECT * FROM scripts ORDER BY seq").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["match"] = json.loads(d["match"])
            d["enabled"] = bool(d["enabled"])
            out.append(d)
        return out

    def save_script(self, script: dict) -> None:
        row = {
            "seq": script["seq"],
            "id": script["id"],
            "name": script["name"],
            "lang": script.get("lang") or "python",
            "match": json.dumps(script["match"]),
            "code": script["code"],
            "enabled": int(bool(script.get("enabled", True))),
            "hits": int(script.get("hits") or 0),
            "last_error": script.get("last_error"),
            "source": script.get("source") or "web",
            "created_at": script["created_at"],
            "updated_at": script["updated_at"],
        }
        cols = ", ".join(row.keys())
        qs = ", ".join("?" for _ in row)
        with self.lock:
            self.conn.execute(f"INSERT OR REPLACE INTO scripts ({cols}) VALUES ({qs})", tuple(row.values()))

    def delete_script(self, script_id: str) -> None:
        with self.lock:
            self.conn.execute("DELETE FROM scripts WHERE id=?", (script_id,))

    def close(self) -> None:
        with self.lock:
            self.conn.close()


def now() -> float:
    return time.time()
