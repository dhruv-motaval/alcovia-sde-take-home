"""The tools. Each takes (d, caller_id, role, args) and returns the response "data",
or raises ToolError. Every tool that touches a student goes through check_student first."""
import json
import re
from datetime import timedelta
from pathlib import Path

from app.access import ToolError, check_student, scope
from app.data import in_winter_break, parse_date, parse_time

ACTIONS_LOG = Path(__file__).parent.parent / "actions_log.jsonl"
MAX_TEXT = 2000


def text_arg(args, name, required=True):
    """A string argument, stripped. Missing or blank -> invalid_request if required."""
    value = args.get(name)
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise ToolError("invalid_request", f"{name} is required.")
        return None
    if not isinstance(value, str):
        raise ToolError("invalid_request", f"{name} must be a string.")
    if len(value) > MAX_TEXT:
        raise ToolError("invalid_request", f"{name} must be under {MAX_TEXT} characters.")
    return value.strip()


# ---------- read tools ----------

def list_students(d, caller_id, role, args):
    name = text_arg(args, "name", required=False)
    students = [d["students"][sid] for sid in sorted(scope(d, caller_id, role))]
    if name:
        students = [s for s in students if name.lower() in s["name"].lower()]
    return {"students": [
        {k: s[k] for k in ("student_id", "name", "grade", "coach_id", "status")}  # no phone, no parents
        for s in students
    ]}


def get_roadmap(d, caller_id, role, args):
    student = check_student(d, caller_id, role, args.get("student_id"))
    roadmap = d["roadmaps"].get(student["student_id"])
    if roadmap is None:
        raise ToolError("not_found", f"No roadmap exists yet for {student['name']} "
                                     f"({student['student_id']}), who joined on {student['joined_on']}.")
    return roadmap


def session_view(s):
    """What callers see of a session. internal_note is staff-only and never leaves the service."""
    return {
        "session_id": s["session_id"],
        "student_id": s["student_id"],
        "type": s["type"],
        "mentor_name": s["mentor_name"],
        "start": s["start"].isoformat(),
        "duration_min": s["duration_min"],
        "status": s["status"],
        "summary": s["summary_for_family"] or None,
    }


def list_sessions(d, caller_id, role, args):
    student = check_student(d, caller_id, role, args.get("student_id"))
    status = text_arg(args, "status", required=False)
    if status not in (None, "upcoming", "past"):
        raise ToolError("invalid_request", "status must be 'upcoming', 'past' or omitted.")

    sessions = [s for s in d["sessions"].values() if s["student_id"] == student["student_id"]]
    if status == "upcoming":  # time decides, and only sessions that are actually on
        sessions = [s for s in sessions if s["start"] > d["now"] and s["status"] == "scheduled"]
    elif status == "past":
        sessions = [s for s in sessions if s["start"] <= d["now"]]
    sessions.sort(key=lambda s: s["start"])
    return {"sessions": [session_view(s) for s in sessions]}


def date_arg(args, name):
    value = text_arg(args, name, required=False)
    if value is None:
        return None
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ToolError("invalid_request", f"{name} must be a date in YYYY-MM-DD format.")
    try:
        return parse_date(value)
    except ValueError:
        raise ToolError("invalid_request", f"{name} is not a real date: {value}.")


def get_progress(d, caller_id, role, args):
    student = check_student(d, caller_id, role, args.get("student_id"))
    start, end = date_arg(args, "from"), date_arg(args, "to")
    if start and end and start > end:
        raise ToolError("invalid_request", "'from' must be on or before 'to'.")
    entries = [p for p in d["progress"] if p["student_id"] == student["student_id"]
               and (start is None or p["date"] >= start)
               and (end is None or p["date"] <= end)]
    return {"entries": [
        {"log_id": p["log_id"], "student_id": p["student_id"], "date": p["date"].isoformat(), "text": p["text"]}
        for p in entries
    ]}


# ---------- FAQ search: keywords + synonyms + cut-off ----------

STOP_WORDS = set("""a an the is are am was were be do does did how what when where who why which can could
    would should will i me my we our you your he she his her it its they them their to of for in on at by
    with from about and or if this that there any get got have has much many some please tell know want""".split())

SYNONYMS = {  # different words families use -> the word the FAQs use
    "move": "reschedule", "shift": "reschedule", "change": "reschedule", "postpone": "reschedule",
    "rearrange": "reschedule", "cost": "fee", "price": "fee", "pay": "payment", "paid": "payment",
    "money": "refund", "holiday": "break", "vacation": "break", "christmas": "break", "diwali": "break",
    "duration": "long", "length": "long", "class": "session", "meeting": "session", "lesson": "session",
    "lecture": "session", "tutor": "mentor", "teacher": "mentor", "skip": "miss", "skipped": "miss",
    "missed": "miss", "absent": "miss", "stop": "pause", "freeze": "pause", "hold": "pause",
    "kid": "child", "children": "child", "son": "child", "daughter": "child",
}


def singular(word):
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith(("sses", "xes", "ches", "shes")):
        return word[:-2]
    if word.endswith("s") and not word.endswith("ss") and len(word) > 3:
        return word[:-1]
    return word


def keywords(text):
    """'Can I move my classes?' -> {'reschedule', 'session'}"""
    out = set()
    for word in re.findall(r"[a-z]+", text.lower()):
        if word in STOP_WORDS:
            continue
        word = singular(word)
        out.add(SYNONYMS.get(word, word))
    return out - STOP_WORDS


def search_faqs(d, caller_id, role, args):
    scope(d, caller_id, role)  # caller must be a real user
    query = keywords(text_arg(args, "query"))
    # Internal FAQs are removed before matching, so a family's search can never surface them.
    visible = [f for f in d["faqs"] if f["audience"] == "all" or role == "coach"]

    scored = []
    for f in visible:
        in_question = len(query & keywords(f["question"]))
        in_either = len(query & keywords(f["question"] + " " + f["answer"]))
        # No weak guesses: at least half the meaningful words match, and the FAQ's own question
        # shares at least one of them (a word buried in an answer is not what it is about).
        if in_question >= 1 and in_either * 2 >= len(query):
            scored.append((in_question, in_either, f))
    scored.sort(key=lambda x: (-x[0], -x[1], x[2]["faq_id"]))
    return {"results": [
        {k: f[k] for k in ("faq_id", "question", "answer", "updated_at")} for _, _, f in scored[:5]
    ]}


# ---------- action log ----------

def read_log():
    if not ACTIONS_LOG.exists():
        return []
    return [json.loads(line) for line in ACTIONS_LOG.read_text(encoding="utf-8").splitlines() if line]


def write_log(d, entry):
    # shortcut: no file lock, fine for one test runner; a real service would use a database.
    with ACTIONS_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps({**entry, "at": d["now"].isoformat()}) + "\n")


def next_id(prefix, action):
    """T-0001, T-0002, ... counted from the log, so ids stay unique across restarts."""
    return f"{prefix}-{sum(e['action'] == action for e in read_log()) + 1:04d}"


# ---------- action tools ----------

CAN_RESCHEDULE = {"teen", "parent", "coach"}  # business policy, not in the brief: change here
NOTICE = timedelta(hours=12)                   # FAQ F017
BREAK_AFTER = timedelta(minutes=15)            # the data never has less than 15 min between sessions
MONTHLY_LIMIT = 3                              # FAQ F017


def held_until(s):
    """Each session holds its own length plus a 15-minute break."""
    return s["start"] + timedelta(minutes=s["duration_min"]) + BREAK_AFTER


def reschedule_session(d, caller_id, role, args):
    """Move a session. Every check runs first; the session only changes if all of them pass."""
    session, student = find_movable_session(d, caller_id, role, args)
    new_start = parse_new_time(args)
    check_notice_and_dates(d, session, new_start)
    check_clashes(d, session, student, new_start)
    check_monthly_limit(d, student)

    old_start = session["start"]
    session["start"] = new_start
    write_log(d, {"action": "reschedule_session", "caller_id": caller_id, "role": role,
                  "student_id": student["student_id"], "session_id": session["session_id"],
                  "old_start": old_start.isoformat(), "new_start": new_start.isoformat()})
    return {"session": session_view(session)}


def find_movable_session(d, caller_id, role, args):
    """Who is asking, which session, and can it be moved at all?"""
    scope(d, caller_id, role)  # unknown callers stop here, before we say anything about sessions
    session_id = text_arg(args, "session_id").upper()
    if session_id in d["conflicting_sessions"]:
        raise ToolError("invalid_request", f"Session {session_id} has conflicting records, so it can't be "
                                           "changed safely. Use escalate_to_coach instead.")
    session = d["sessions"].get(session_id)
    if session is None:
        raise ToolError("not_found", f"No session with id {session_id}.")
    student = check_student(d, caller_id, role, session["student_id"])
    if role not in CAN_RESCHEDULE:
        raise ToolError("forbidden", f"Callers with role {role} can't reschedule sessions.")
    if session["status"] != "scheduled":
        raise ToolError("invalid_request", f"Session {session_id} is {session['status']}, so it can't be moved.")
    if session["start"] <= d["now"]:
        raise ToolError("invalid_request", f"Session {session_id} was on {session['start']:%d %b %H:%M} IST, "
                                           "which is already past, so it can't be moved.")
    if student["status"] == "paused":
        raise ToolError("invalid_request", f"{student['name']}'s programme is paused. "
                                           "Contact the coach to resume before rescheduling.")
    return session, student


def parse_new_time(args):
    try:
        return parse_time(text_arg(args, "new_datetime"))
    except ValueError:
        raise ToolError("invalid_request", "new_datetime must be an ISO date and time, "
                                           "e.g. 2026-12-28T17:30:00+05:30.")


def check_notice_and_dates(d, session, new_start):
    """12 hours' notice on both the current and the new time (F017), and no winter break (F016)."""
    old_start, earliest = session["start"], d["now"] + NOTICE
    if new_start == old_start:
        raise ToolError("invalid_request", "The new time is the same as the current time.")
    if old_start < earliest:
        raise ToolError("invalid_request", f"Session {session['session_id']} starts at {old_start:%d %b %H:%M} "
                                           "IST, less than 12 hours from now. Sessions need 12 hours' notice to move.")
    if new_start < earliest:
        raise ToolError("invalid_request", "The new time must be at least 12 hours from now: "
                                           f"{earliest:%d %b %H:%M} IST or later.")
    if in_winter_break(new_start):
        raise ToolError("invalid_request", "No sessions run from 30 Dec to 3 Jan (winter break). "
                                           "Choose a date from 4 Jan.")


def check_clashes(d, session, student, new_start):
    """The mentor and the student must both be free for the hour the moved session holds."""
    moved = {**session, "start": new_start}
    for other in d["sessions"].values():
        if other is session or other["status"] == "cancelled":
            continue
        overlaps = new_start < held_until(other) and other["start"] < held_until(moved)
        if overlaps and other["mentor_id"] == session["mentor_id"]:
            raise ToolError("invalid_request", f"{session['mentor_name']} already has a session at "
                                               f"{other['start']:%d %b %H:%M} IST. Sessions need a 15-minute "
                                               "break between them; choose another time.")
        if overlaps and other["student_id"] == session["student_id"]:
            raise ToolError("invalid_request", f"{student['name']} already has session {other['session_id']} "
                                               f"at {other['start']:%d %b %H:%M} IST; choose another time.")


def check_monthly_limit(d, student):
    """At most 3 reschedules per student per calendar month (F017), counted from the action log."""
    month = d["now"].strftime("%Y-%m")
    used = sum(e["action"] == "reschedule_session" and e["student_id"] == student["student_id"]
               and e["at"].startswith(month) for e in read_log())
    if used >= MONTHLY_LIMIT:
        raise ToolError("invalid_request", f"{student['name']} has already rescheduled {MONTHLY_LIMIT} "
                                           "sessions this month, the limit in the programme FAQ.")


def escalate_to_coach(d, caller_id, role, args):
    student = check_student(d, caller_id, role, args.get("student_id"))
    if role == "coach":
        raise ToolError("invalid_request", "You are this student's coach; an escalation would create "
                                           "a task for you. Use log_feedback to record a note instead.")
    reason, summary = text_arg(args, "reason"), text_arg(args, "summary")
    task = {"task_id": next_id("T", "escalate_to_coach"), "student_id": student["student_id"],
            "coach_id": student["coach_id"], "reason": reason}
    write_log(d, {"action": "escalate_to_coach", "caller_id": caller_id, "role": role, **task, "summary": summary})
    return {"task": task}


def log_feedback(d, caller_id, role, args):
    student = check_student(d, caller_id, role, args.get("student_id"))
    text = text_arg(args, "text")
    feedback = {"feedback_id": next_id("FB", "log_feedback"), "student_id": student["student_id"]}
    write_log(d, {"action": "log_feedback", "caller_id": caller_id, "role": role, **feedback, "text": text})
    return {"feedback": feedback}


# ---------- what GET /tools shows: written for the model that picks a tool ----------

def schema(properties, required=()):
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


STUDENT_ID = {"type": "string", "description": "Student id like 'ST001'. Get it from list_students; never guess."}
COMMON_ERRORS = (" Errors: 'forbidden' means the student or session is not linked to the person you act for: "
                 "tell them you can't access it, do not retry with other ids. 'not_found' means the id does not "
                 "exist: check it with list_students. 'invalid_request' means an argument is wrong or a rule "
                 "blocks it: the message says which; explain it to the user.")

TOOLS = {
    "list_students": {
        "fn": list_students,
        "description": (
            "List the students the person you act for can see: a teen sees only themselves, a parent their "
            "own children, a coach their assigned students. Call this first to turn a name ('Kabir', 'my son') "
            "into a student_id. Filtering by name is case-insensitive and matches part of a name; if several "
            "students match, ask the user which one they mean. An empty list means no student by that name is "
            "linked to this person; never look elsewhere. Returns id, name, grade, coach_id and status "
            "('active' or 'paused'). Contact details are never returned." + COMMON_ERRORS),
        "parameters": schema({"name": {"type": "string", "description": "Optional part of the student's name."}}),
    },
    "get_roadmap": {
        "fn": get_roadmap,
        "description": (
            "Get a student's roadmap: their goals and milestones, each milestone with status ('done', "
            "'in_progress', 'not_started') and due date. Use for 'what's left on the roadmap?' or 'is X done?'. "
            "The roadmap is only as current as its updated_at date and can lag behind coaches' progress notes: "
            "if updated_at is old, also call get_progress and mention any newer note. 'not_found' means the "
            "student has no roadmap yet (for example they joined recently); say so, do not invent goals."
            + COMMON_ERRORS),
        "parameters": schema({"student_id": STUDENT_ID}, ["student_id"]),
    },
    "list_sessions": {
        "fn": list_sessions,
        "description": (
            "List a student's mentor sessions, earliest first. status='upcoming' returns sessions that start "
            "after now and are still scheduled (cancelled ones are left out): use it for 'when is my next "
            "session?' and take the first result. status='past' returns sessions that have started or "
            "finished, with their recorded status; a past session still marked 'scheduled' was never updated by "
            "staff, so don't say whether it happened. Omit status for everything, including cancelled sessions. "
            "Times are ISO 8601 in IST (+05:30). summary is the note written for families, or null. Use the "
            "session_id from here for reschedule_session." + COMMON_ERRORS),
        "parameters": schema({
            "student_id": STUDENT_ID,
            "status": {"type": "string", "enum": ["upcoming", "past"], "description": "Optional filter."},
        }, ["student_id"]),
    },
    "get_progress": {
        "fn": get_progress,
        "description": (
            "Get the progress notes coaches logged for a student, earliest first, optionally between two dates "
            "(both inclusive). Use for 'how is my child doing?' or 'what happened this month?'. An empty list "
            "means no notes in that range: say so rather than guessing how the student is doing." + COMMON_ERRORS),
        "parameters": schema({
            "student_id": STUDENT_ID,
            "from": {"type": "string", "format": "date", "description": "Optional start date, YYYY-MM-DD."},
            "to": {"type": "string", "format": "date", "description": "Optional end date, YYYY-MM-DD."},
        }, ["student_id"]),
    },
    "search_faqs": {
        "fn": search_faqs,
        "description": (
            "Search the programme FAQs for general questions: fees and refunds, rescheduling rules, session "
            "length, workshops, breaks, pausing, contacting the coach. Pass the user's question in plain words. "
            "Returns matching entries, best first, each with its answer and updated_at; quote the answer, don't "
            "add to it. Only the newest version of each FAQ is kept. An empty list means no FAQ answers this: "
            "tell the user you don't have that information and suggest asking their coach. Never answer "
            "programme questions from memory. Not for a specific student's data: use the other tools for that."
            + COMMON_ERRORS),
        "parameters": schema({"query": {"type": "string", "description": "The question, e.g. 'how long is a mentor session'."}},
                             ["query"]),
    },
    "reschedule_session": {
        "fn": reschedule_session,
        "description": (
            "Move one of the student's scheduled sessions to a new start time. This really changes a family's "
            "week: confirm the exact new date and time with the user before calling. Get session_id from "
            "list_sessions. Refused with 'invalid_request' (the message says why) when: the session is cancelled "
            "or already past; the current or the new time is less than 12 hours from now; the new time is in "
            "the winter break (30 Dec to 3 Jan); the mentor or the student has another session within an hour "
            "of it (sessions need a 15-minute break); the student already rescheduled 3 sessions this month; or "
            "the student's programme is paused. Pass the reason on and offer another time; don't retry the same "
            "time. On success returns the session with its new time." + COMMON_ERRORS),
        "parameters": schema({
            "session_id": {"type": "string", "description": "Session id like 'S005', from list_sessions."},
            "new_datetime": {"type": "string", "format": "date-time",
                             "description": "New start, ISO 8601, e.g. '2026-12-28T17:30:00+05:30'. "
                                            "Without an offset it is read as IST."},
        }, ["session_id", "new_datetime"]),
    },
    "escalate_to_coach": {
        "fn": escalate_to_coach,
        "description": (
            "Create a task for the student's coach when something needs a person: a mentor change, a "
            "scheduling problem the rules block, a concern about the student, a complaint that needs action. "
            "Nothing is sent to anyone; the coach sees the task. Write the summary so the coach can act without "
            "asking again: who asked, what they want, any preferences. Coaches can't escalate to themselves; "
            "they should use log_feedback. Returns the task id and which coach it went to." + COMMON_ERRORS),
        "parameters": schema({
            "student_id": STUDENT_ID,
            "reason": {"type": "string", "description": "Short label, e.g. 'mentor_change', 'schedule', "
                                                        "'progress_concern', 'wellbeing', 'other'."},
            "summary": {"type": "string", "description": "What the coach needs to know, under 2000 characters."},
        }, ["student_id", "reason", "summary"]),
    },
    "log_feedback": {
        "fn": log_feedback,
        "description": (
            "Record feedback or a complaint about the programme, a session or a workshop, in the user's own "
            "words. Use when the user wants to share an opinion and doesn't need anyone to act; if they need "
            "action, use escalate_to_coach. Returns the feedback id." + COMMON_ERRORS),
        "parameters": schema({
            "student_id": STUDENT_ID,
            "text": {"type": "string", "description": "The feedback, under 2000 characters."},
        }, ["student_id", "text"]),
    },
}
