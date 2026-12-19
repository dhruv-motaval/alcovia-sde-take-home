"""Who may act for which student. Every tool goes through here, so privacy is enforced in one place."""
import logging

log = logging.getLogger("alcovia")

ROLES = {"teen", "parent", "coach"}


class ToolError(Exception):
    """A refusal the caller sees as {"ok": false, "error": {"code", "message"}}."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def scope(d, caller_id, role):
    """The student ids this caller may act for. A link counts only if both files agree."""
    if role not in ROLES:
        raise ToolError("invalid_request", "role must be teen, parent or coach.")
    students = d["students"]

    if role == "teen" and caller_id in students:
        return {caller_id}
    if role == "parent" and caller_id in d["parents"]:
        return {sid for sid in d["parents"][caller_id]["student_ids"]
                if sid in students and caller_id in students[sid]["parent_ids"]}
    if role == "coach" and caller_id in d["coaches"]:
        return {sid for sid in d["coaches"][caller_id]["student_ids"]
                if sid in students and students[sid]["coach_id"] == caller_id}

    log.warning("Access denied: unknown caller %r with role %r", caller_id, role)
    raise ToolError("forbidden", "This caller is not recognised for that role.")


def check_student(d, caller_id, role, student_id):
    """Return the student if this caller may act for them, otherwise raise."""
    allowed = scope(d, caller_id, role)
    if not isinstance(student_id, str) or not student_id.strip():
        raise ToolError("invalid_request", "student_id is required, e.g. 'ST001'.")
    sid = student_id.strip().upper()

    if sid not in d["students"]:
        log.warning("Access denied: %s %s asked for %s (does not exist)", role, caller_id, sid)
        raise ToolError("not_found", f"No student with id {sid}.")
    if sid not in allowed:
        log.warning("Access denied: %s %s asked for %s (not linked)", role, caller_id, sid)
        raise ToolError("forbidden", f"Student {sid} is not linked to your account.")
    return d["students"][sid]
