"""Load the JSON files, clean them, and log data problems for staff.

Every tool reads the cleaned data from here. The JSON files are never written to,
so /reset only has to call load() again.
"""
import json
import logging
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

log = logging.getLogger("alcovia")

DATA_DIR = Path(__file__).parent.parent / "data"
IST = timezone(timedelta(hours=5, minutes=30))
WINTER_BREAK = (date(2026, 12, 30), date(2027, 1, 3))  # FAQ F016: no sessions in this range


def parse_time(text):
    """Any ISO time -> IST. 'Z' or another offset is converted; no offset is read as IST."""
    t = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))  # Python < 3.11 can't read "Z"
    if t.tzinfo is None:
        t = t.replace(tzinfo=IST)
    return t.astimezone(IST)


def parse_date(text):
    """'2026-12-17' or '17/12/2026' -> date. DD/MM is day-first: L006 is 17/12/2026."""
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(text.strip(), fmt).date()
        except ValueError:
            pass
    raise ValueError(f"unrecognised date: {text!r}")


def clean_name(name):
    """' aarav khanna' -> 'Aarav Khanna'. Names already capitalised are left alone."""
    name = name.strip()
    return name.title() if name.islower() else name


def dedupe_sessions(rows):
    """One record per session_id. Identical copies are merged; differing copies are
    isolated (neither is loaded), because picking one would be a guess."""
    sessions, conflicting = {}, set()
    for row in rows:
        sid = row["session_id"]
        if sid not in sessions:
            sessions[sid] = row          # first time we see this id: keep it
        elif sessions[sid] != row:
            conflicting.add(sid)         # seen before with different content
        # else: an identical copy (S057), nothing to do
    for sid in conflicting:
        del sessions[sid]                # load neither copy
    return sessions, conflicting


def newest_faqs(rows):
    """Same question asked twice (F002/F017, F003/F018): keep only the newest answer."""
    newest = {}
    for f in rows:
        key = f["question"].strip().lower()
        if key not in newest or f["updated_at"] > newest[key]["updated_at"]:
            newest[key] = f
    return sorted(newest.values(), key=lambda f: f["faq_id"])


def in_winter_break(t):
    return WINTER_BREAK[0] <= t.date() <= WINTER_BREAK[1]


def done_milestones_mentioned(d, p):
    """Titles of milestones marked done that a NEWER progress note mentions (L057 vs ST002)."""
    roadmap = d["roadmaps"].get(p["student_id"])
    if roadmap is None or p["date"] <= parse_date(roadmap["updated_at"]):
        return []
    milestones = [m for goal in roadmap["goals"] for m in goal["milestones"]]
    return [m["title"] for m in milestones if m["status"] == "done" and m["title"] in p["text"]]


def find_warnings(d):
    """Data problems staff should fix at the source. Logged at startup, never sent to callers."""
    warnings = []
    for sid in sorted(d["conflicting_sessions"]):
        warnings.append(f"{sid}: two different records with this id, isolated until fixed")

    for s in d["sessions"].values():
        if s["status"] != "scheduled":
            continue
        if s["start"] < d["now"]:
            warnings.append(f"{s['session_id']}: in the past but still marked scheduled")
        if in_winter_break(s["start"]):
            warnings.append(f"{s['session_id']}: booked inside the winter break (F016)")

    for p in d["progress"]:
        for title in done_milestones_mentioned(d, p):
            warnings.append(f"{p['student_id']}: roadmap says '{title}' is done, "
                            f"but newer progress log {p['log_id']} mentions it")
    return warnings


def load(data_dir=DATA_DIR):
    def read(name):
        return json.loads((data_dir / f"{name}.json").read_text(encoding="utf-8"))

    students = {}
    for s in read("students"):
        s["student_id"] = s["student_id"].strip().upper()
        s["name"] = clean_name(s["name"])
        students[s["student_id"]] = s

    sessions, conflicting = dedupe_sessions(read("sessions"))
    for s in sessions.values():
        s["student_id"] = s["student_id"].strip().upper()
        s["start"] = parse_time(s["start"])

    progress = []
    for p in read("progress_logs"):
        p["student_id"] = p["student_id"].strip().upper()  # L010 has 'st003'
        p["date"] = parse_date(p["date"])
        progress.append(p)
    progress.sort(key=lambda p: (p["date"], p["log_id"]))

    d = {
        "now": parse_time(read("meta")["now"]),
        "students": students,
        "parents": {p["parent_id"]: p for p in read("parents")},
        "coaches": {c["coach_id"]: c for c in read("coaches")},
        "roadmaps": {r["student_id"].strip().upper(): r for r in read("roadmaps")},
        "sessions": sessions,
        "conflicting_sessions": conflicting,
        "progress": progress,
        "faqs": newest_faqs(read("faqs")),
    }
    d["warnings"] = find_warnings(d)
    for w in d["warnings"]:
        log.warning("Data warning: %s", w)
    return d
