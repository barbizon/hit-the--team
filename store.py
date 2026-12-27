"""Persons, rooms, settings and the usage log: JSON files in data/."""
import json
import os
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import engine

DATA = Path(__file__).parent / "data"
LOCK = threading.RLock()  # every read-change-write of a file; never held during an AI call
FIELDS = ("name", "sex", "emoji", "speciality", "age", "education", "family", "hobbies", "personality", "details", "photo", "ai", "drunk", "serious", "speech")
LEVELS = ("serious", "speech")  # the sliders: 0..10, also set per room and saved in teams
FIRST = {"id": "vic", "name": "Vic", "sex": "man", "emoji": "🍻", "speciality": "drinking buddy", "personality": "storyteller", "ai": engine.DEFAULT_AI, "drunk": "gets sentimental", "serious": 2, "speech": 2,
         "details": "An old friend, simple and warm, knows a hundred stories, loves toasts and teasing."}
EVENT = "Room"  # who "says" that somebody joined or left
SETTINGS = {"me": "Ilia", "me_sex": "", "me_photo": "", "language": "English"}


class Invalid(ValueError):
    """What the user entered cannot be saved; the text is shown to them."""


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _read(name: str, default):
    path = DATA / name
    return json.loads(path.read_text()) if path.exists() else default


def _write(name: str, value) -> None:
    path = DATA / name
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=1))
    os.replace(tmp, path)


def settings() -> dict:
    return {**SETTINGS, **_read("settings.json", {})}


def save_settings(change: dict) -> dict:
    if change.get("language", "English") not in engine.LANGUAGES:
        raise Invalid("Unknown language")
    with LOCK:
        _write("settings.json", {**settings(), **{k: v for k, v in change.items() if k in SETTINGS}})
        return settings()


# ---- persons ----

def persons() -> list[dict]:
    return _read("persons.json", [FIRST])


def _level(value) -> int:
    return max(0, min(10, int(value)))


def _levels(p: dict) -> dict:
    return {k: p.get(k, 5) for k in LEVELS}


def save_person(raw: dict, person_id: str = "") -> dict:
    """Create or change a person. A change also reaches the rooms they are in; their slider there stays."""
    p = {k: str(raw.get(k, "")).strip() for k in FIELDS}
    for k in LEVELS:
        p[k] = _level(raw.get(k, 5))
    p["emoji"] = p["emoji"] or "🙂"
    if not p["name"] or not p["speciality"]:
        raise Invalid("A person needs a name and a speciality")
    if ":" in p["name"]:
        raise Invalid("A name cannot have a colon")
    if p["photo"] and not p["photo"].startswith("data:image/jpeg;base64,"):
        raise Invalid("The photo must be a picture")
    if p["sex"] not in engine.SEXES:
        raise Invalid("Choose man or woman")
    p["ai"] = p["ai"] or engine.DEFAULT_AI
    if not engine.known(p["ai"]):
        raise Invalid("Choose a model")
    p["drunk"] = p["drunk"] or "holds it well"
    if p["drunk"] not in engine.DRUNK:
        raise Invalid("Choose how the person gets drunk")
    if p["personality"] not in engine.PERSONALITIES:
        raise Invalid("Choose a personality")
    with LOCK:
        everyone = persons()
        taken = {x["name"].lower() for x in everyone if x["id"] != person_id} | {settings()["me"].lower(), EVENT.lower()}
        if p["name"].lower() in taken:
            raise Invalid(f"The name {p['name']} is taken")
        p["id"] = person_id or uuid.uuid4().hex[:8]
        _write("persons.json", [p if x["id"] == p["id"] else x for x in everyone] if person_id else everyone + [p])
        for t in rooms() if person_id else []:
            for i, seat in enumerate(t["people"]):
                if seat["id"] == person_id:
                    for m in t["messages"]:
                        if m["from"] == seat["name"]:
                            m["from"] = p["name"]
                    t["people"][i] = {**p, **_levels(seat)}
                    save_room(t)
    return p


def add_persons(raw: dict) -> list[dict]:
    """One new person per name ("Kolya, Misha, Gena"), all with the same settings. A taken name: nobody is added."""
    names = [n.strip() for n in str(raw.get("name", "")).split(",") if n.strip()] or [""]
    with LOCK:
        before = persons()
        try:
            return [save_person({**raw, "name": n}) for n in names]
        except Invalid:
            _write("persons.json", before)
            raise


def delete_person(person_id: str) -> None:
    """Rooms keep their own copy, so a saved evening still opens."""
    with LOCK:
        _write("persons.json", [p for p in persons() if p["id"] != person_id])
        for t in (left := teams()):
            t["people"].pop(person_id, None)
        _write("teams.json", [t for t in left if t["people"]])


# ---- teams: persons saved together, each with their sliders ----

def teams() -> list[dict]:
    return _read("teams.json", [])


def save_team(name: str, room_id: str) -> dict:
    """The company of a room as a team. The same name again updates that team."""
    name = name.strip()
    if not name:
        raise Invalid("Give the team a name")
    with LOCK:
        known, everyone = {p["id"] for p in persons()}, teams()
        people = {p["id"]: _levels(p) for p in room(room_id)["people"] if p["id"] in known}
        if not people:
            raise Invalid("These persons were deleted, so there is nobody to save")
        old = next((t for t in everyone if t["name"].lower() == name.lower()), None)
        team = {"id": old["id"] if old else uuid.uuid4().hex[:8], "name": name, "people": people,
                "scene": room(room_id).get("scene", engine.FIRST_SCENE)}
        _write("teams.json", [team if t is old else t for t in everyone] if old else everyone + [team])
        change_room(room_id, lambda r: r.update(team=team["id"]))
        return team


def team_of(r: dict) -> str:
    """The team a room belongs to: the one it was opened with, or the one with exactly these persons. "" = none."""
    here = {p["id"] for p in r["people"]}
    return next((t["id"] for t in teams() if t["id"] == r.get("team")), "") or next((t["id"] for t in teams() if set(t["people"]) == here), "")


def delete_team(team_id: str) -> None:
    with LOCK:
        _write("teams.json", [t for t in teams() if t["id"] != team_id])


# ---- rooms ----

def rooms() -> list[dict]:
    found = [json.loads(p.read_text()) for p in (DATA / "rooms").glob("*.json")]
    return sorted(found, key=lambda t: t["updated"], reverse=True)


def room(room_id: str) -> dict | None:
    return _read(f"rooms/{room_id}.json", None)


def save_room(t: dict) -> None:
    _write(f"rooms/{t['id']}.json", t)


def _guests(person_ids: list[str], team_id: str) -> list[dict]:
    """The chosen persons; those of the team come with the sliders saved in it."""
    sliders = next((t["people"] for t in teams() if t["id"] == team_id), {})
    return [{**p, **sliders.get(p["id"], {})} for p in persons() if p["id"] in person_ids]


def new_room(name: str, person_ids: list[str], topic: str, team_id: str = "", scene: str = engine.FIRST_SCENE) -> dict:
    people = _guests(person_ids, team_id)
    if not name.strip():
        raise Invalid("Give the room a name")
    if scene not in engine.SCENES:
        raise Invalid("Choose a kind of room")
    if engine.SCENES[scene]["subject"] and not topic.strip():
        raise Invalid("What is the subject of this meeting?")
    if not people:
        raise Invalid("Invite at least one person")
    r = {"id": uuid.uuid4().hex[:8], "title": name.strip(), "topic": topic.strip(), "scene": scene, "team": team_id,
         "people": people, "messages": [], "summary": "", "folded": 0, "updated": now()}
    save_room(r)
    return r


def change_room(room_id: str, change) -> dict | None:
    """Apply `change(room)` to the room as it is on disk now. None: it was deleted meanwhile."""
    with LOCK:
        t = room(room_id)
        if t is None:
            return None
        change(t)
        save_room(t)
        return t


def set_level(room_id: str, person_id: str, which: str, value) -> dict | None:
    if which not in LEVELS:
        raise Invalid("Unknown slider")

    def change(t):
        for p in t["people"]:
            if p["id"] == person_id:
                p[which] = _level(value)
    return change_room(room_id, change)


def set_ai(room_id: str, ai: str) -> dict | None:
    """One AI for everybody in the room; "" = each person on their own."""
    if ai and not engine.known(ai):
        raise Invalid("Unknown model")
    return change_room(room_id, lambda t: t.update(ai=ai))


def _event(r: dict, text: str) -> None:
    if r["messages"]:  # before the first word there is nobody to notice it
        r["messages"].append({"from": EVENT, "text": text, "at": now()})


def invite(room_id: str, person_ids: list[str], team_id: str = "") -> dict | None:
    def change(r):
        here = {p["id"] for p in r["people"]}
        for p in _guests(person_ids, team_id):
            if p["id"] not in here:
                r["people"].append(p)
                _event(r, f"{p['name']} joined")
    return change_room(room_id, change)


def leave(room_id: str, person_id: str) -> dict | None:
    def change(r):
        if len(r["people"]) == 1:
            raise Invalid("The last person stays; delete the room instead")
        for p in [p for p in r["people"] if p["id"] == person_id]:
            r["people"].remove(p)
            _event(r, f"{p['name']} left")
    return change_room(room_id, change)


def pour(room_id: str) -> dict | None:
    def change(r):
        r["rounds"] = r.get("rounds", 0) + 1
        r["messages"].append({"from": EVENT, "text": f"Round {r['rounds']} is poured", "at": now()})
    return change_room(room_id, change)


def add_messages(room_id: str, messages: list[dict]) -> dict | None:
    def change(t):
        t["messages"] += [{**m, "at": now()} for m in messages]
        t["updated"] = now()
    return change_room(room_id, change)


def delete_room(room_id: str) -> None:
    with LOCK:
        (DATA / "rooms" / f"{room_id}.json").unlink(missing_ok=True)


# ---- AI usage: one line per call; deleting a room keeps its lines ----

def log_usage(t: dict, account: str, kind: str, usage: dict) -> None:
    line = {"at": now(), "room": t["id"], "title": t["title"], "account": account, "kind": kind, **usage}
    with LOCK:
        DATA.mkdir(exist_ok=True)
        with open(DATA / "usage.jsonl", "a") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")


def usage_lines() -> list[dict]:
    path = DATA / "usage.jsonl"
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def add_up(lines: list[dict]) -> dict:
    out = {k: sum(x[k] for x in lines) for k in ("input", "cached", "output")}
    return {**out, "calls": len(lines), "cost_usd": sum(x.get("cost_usd") or 0 for x in lines)}


def usage_since(days: int) -> dict:
    """days: 1 = today, 0 = all. The total, then by account and by room."""
    lines = usage_lines()
    if days:
        midnight = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
        since = midnight - timedelta(days=days - 1)
        lines = [x for x in lines if datetime.fromisoformat(x["at"]) >= since]

    def group(key, label) -> list[dict]:
        ids = dict.fromkeys(key(x) for x in lines)
        rows = [{"label": label(part[-1]), **add_up(part)} for part in ([x for x in lines if key(x) == i] for i in ids)]
        return sorted(rows, key=lambda r: r["input"] + r["output"], reverse=True)

    return {"total": add_up(lines), "accounts": group(lambda x: (x["account"], x["model"]), lambda x: f"{engine.ACCOUNTS[x['account']]['label']} · {x['model']}"),
            "rooms": group(lambda x: x["room"], lambda x: x["title"])}
