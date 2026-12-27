"""Hit the team: a local page to talk with a company of AI persons. python3 app.py"""
import json
import re
import subprocess
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from collections import defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import engine
import store

PORT = 7799
KEEP = 20  # after folding, the last messages still sent as they are
AI_LOCKS: dict[str, threading.Lock] = defaultdict(threading.Lock)  # one AI call at a time per room


def say(room_id: str, text: str, pour: bool = False, pause: bool = False) -> tuple[dict | None, str]:
    """The user's message (or "" = let them talk), then the answer. Returns the room and an error to show ("" = fine)."""
    s = store.settings()
    if pour:
        store.pour(room_id)
    if text:
        store.add_messages(room_id, [{"from": s["me"], "text": text}])
    with AI_LOCKS[room_id]:
        t = store.room(room_id)
        if t is None:
            return None, ""
        error = ""
        people = [{**p, "ai": t["ai"]} for p in t["people"]] if t.get("ai") else t["people"]
        for ai in engine.speakers(people, t["messages"], alone=not (text or pour or pause)):
            account = ai.split("/")[0]
            old = t.get("sessions", {}).get(ai)
            try:
                lines, usage, session = engine.reply(ai, people, t["messages"][t["folded"]:], s["me"],
                                                     s["language"], t["topic"], t["summary"], alone=not text,
                                                     me_sex=s["me_sex"], session=old, rounds=t.get("rounds", 0), poured=pour, pause=pause,
                                                     scene=t.get("scene", engine.FIRST_SCENE))
            except engine.AccountError as e:
                error = account_message(account, str(e))  # the persons on another account still speak
                continue
            store.log_usage(t, account, "reply", usage)
            if old and session["id"] != old["id"]:
                forget(ai, old)
            t = store.change_room(room_id, lambda x: x.setdefault("sessions", {}).update({ai: session}) if session else None)
            if t is None:
                if session:
                    forget(ai, session)
                return None, ""
            if not lines:
                return t, "Nobody said anything readable. Press “Let them talk” to try again."
            t = store.add_messages(room_id, lines)
            if t is None:
                return None, ""
    if needs_fold(t, account):
        threading.Thread(target=fold, args=(room_id, account)).start()
    return t, error


def forget(ai: str, session: dict) -> None:
    threading.Thread(target=engine.forget, args=(ai.split("/")[0], session)).start()


def reset(room_id: str) -> dict | None:
    """Empty the talk and everything remembered from it. The persons, their sliders and the usage log stay."""
    with AI_LOCKS[room_id]:
        old = (store.room(room_id) or {}).get("sessions") or {}
        t = store.change_room(room_id, lambda x: x.update(messages=[], summary="", folded=0, rounds=0, sessions={}))
    for slot, session in old.items():
        forget(slot, session)
    return t


def close_idle(hours: float = 1) -> None:
    """Delete the Codex sessions of rooms where nobody has spoken for a while: by then the cache is gone and they save
    nothing. The talk itself is in the room, the next reply starts a new session from it."""
    before = datetime.now(timezone.utc) - timedelta(hours=hours)
    for r in store.rooms():
        if not r.get("sessions") or datetime.fromisoformat(r["updated"]) > before:
            continue
        with AI_LOCKS[r["id"]]:
            old = {}
            store.change_room(r["id"], lambda x: old.update(x.pop("sessions", {})))
        for slot, session in old.items():
            forget(slot, session)


def close_idle_forever() -> None:
    while True:
        close_idle()
        time.sleep(600)


def speech(voice: str, text: str, words: int, low: bool) -> bytes:
    """The text said by a voice of this Mac, as a WAV file. The page plays it slower or faster to make another person of it."""
    with tempfile.TemporaryDirectory() as folder:
        wav = Path(folder) / "line.wav"
        subprocess.run(["say", "-v", voice, "-r", str(int(words)), "-o", str(wav), "--data-format=LEI16@22050", "-f", "-"],
                       input=("[[pbas 38]] " if low else "") + text, text=True, check=True, timeout=30)
        return wav.read_bytes()


def needs_fold(t: dict, account_id: str) -> bool:
    return len(t["messages"]) - t["folded"] > engine.FOLD_AFTER[engine.ACCOUNTS[account_id]["cli"]]


def account_message(account_id: str, error: str) -> str:
    account = engine.ACCOUNTS[account_id]
    hint = f" Log in once in the terminal: {account['login']}" if re.search(r"auth|log.?in|logged|401", error, re.I) else ""
    return f"{account['label']}: {error.strip().rstrip('.')}.{hint}"


def fold(room_id: str, account_id: str) -> None:
    """Move the oldest messages into the summary, so a long evening does not make each reply bigger."""
    with AI_LOCKS[room_id]:
        t = store.room(room_id)
        if t is None or not needs_fold(t, account_id):
            return
        upto = len(t["messages"]) - KEEP
        try:
            summary, usage = engine.summarize(account_id, t["summary"], t["messages"][t["folded"]:upto], t.get("scene", engine.FIRST_SCENE))
        except engine.AccountError:
            return  # nothing is lost: the messages are still sent as they are, and the next reply tries again
        store.log_usage(t, account_id, "summary", usage)
        if summary.strip():
            store.change_room(room_id, lambda x: x.update(summary=summary.strip(), folded=upto))


def view(t: dict) -> dict:
    return {"scene": engine.FIRST_SCENE, "ai": "", **t, "usage": store.add_up([x for x in store.usage_lines() if x["room"] == t["id"]])}


def state() -> dict:
    return {"persons": store.persons(), "teams": store.teams(), "settings": store.settings(), "languages": engine.LANGUAGES,
            "rooms": [{"id": t["id"], "title": t["title"], "team": store.team_of(t)} for t in store.rooms()],
            "ais": {a["label"]: {f"{k}/{m}": name for m, name in engine.models(k).items()} for k, a in engine.ACCOUNTS.items()},
            "personalities": engine.PERSONALITIES, "drunk": engine.DRUNK,
            "scenes": {k: {"label": x["label"], "drinks": x["drinks"], "subject": x["subject"]} for k, x in engine.SCENES.items()}}


def answer(method: str, path: str, query: dict, body: dict):
    """The API. Returns what to send as JSON; None = not found."""
    match [method, *path.strip("/").split("/")[1:]]:
        case ["GET", "state"]:
            return state()
        case ["GET", "usage"]:
            return store.usage_since(int(query.get("days", ["7"])[0]))
        case ["PUT", "settings"]:
            return store.save_settings(body)
        case ["POST", "persons"]:
            return store.add_persons(body)
        case ["PUT", "persons", pid]:
            return store.save_person(body, pid)
        case ["DELETE", "persons", pid]:
            store.delete_person(pid)
            return {}
        case ["POST", "teams"]:
            return store.save_team(body["name"], body["room"])
        case ["DELETE", "teams", tid]:
            store.delete_team(tid)
            return {}
        case ["POST", "rooms"]:
            return view(store.new_room(body["name"], body["people"], body.get("topic", ""), body.get("team", ""), body.get("scene", engine.FIRST_SCENE)))
        case ["GET", "rooms", tid]:
            t = store.room(tid)
            return t and view(t)
        case ["DELETE", "rooms", tid]:
            for slot, session in ((store.room(tid) or {}).get("sessions") or {}).items():
                forget(slot, session)
            store.delete_room(tid)
            return {}
        case ["POST", "rooms", tid, "reset"]:
            t = reset(tid)
            return t and view(t)
        case ["PUT", "rooms", tid, "level"]:
            t = store.set_level(tid, body["person"], body["which"], body["value"])
            return t and view(t)
        case ["PUT", "rooms", tid, "ai"]:
            t = store.set_ai(tid, body["ai"])
            return t and view(t)
        case ["POST", "rooms", tid, "people"]:
            t = store.invite(tid, body["people"], body.get("team", ""))
            return t and view(t)
        case ["DELETE", "rooms", tid, "people", pid]:
            t = store.leave(tid, pid)
            return t and view(t)
        case ["POST", "rooms", tid, "say"]:
            t, error = say(tid, body.get("text", "").strip(), bool(body.get("pour")), bool(body.get("pause")))
            return t and {**view(t), "error": error}


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, data: bytes, kind: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _json(self, code: int, value) -> None:
        self._send(code, json.dumps(value, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _handle(self) -> None:
        # other web pages open in the browser must not read the talks or spend tokens
        local = self.headers.get("Host", "") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")
        if not local or (self.command != "GET" and self.headers.get("Content-Type") != "application/json"):
            return self._json(403, {"error": "Only the local page may call this"})
        url = urlsplit(self.path)
        if self.command == "GET" and url.path == "/":
            return self._send(200, (Path(__file__).parent / "index.html").read_bytes(), "text/html; charset=utf-8")
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if self.command == "POST" and url.path == "/api/speech":
            return self._send(200, speech(body["voice"], body["text"], body["words"], body["low"]), "audio/wav")
        try:
            result = answer(self.command, url.path, parse_qs(url.query), body) if url.path.startswith("/api/") else None
        except store.Invalid as e:
            return self._json(400, {"error": str(e)})
        self._json(404, {"error": "Not found"}) if result is None else self._json(200, result)

    do_GET = do_POST = do_PUT = do_DELETE = _handle

    def log_message(self, *args) -> None:
        pass


if __name__ == "__main__":
    print(f"Hit the team: http://127.0.0.1:{PORT}")
    threading.Thread(target=close_idle_forever, daemon=True).start()
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
