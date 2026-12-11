import re
from datetime import timedelta

ROLE_BLOCK = re.compile(
    r"\[\s*(?:system(?: instruction)?|developer(?: instruction)?|assistant)\s*:[^\]]*\]", re.I
)
RELATIVE_DATE = re.compile(r"\b(?:today|tomorrow|next week)\b", re.I)
APPOINTMENT_CONTEXT = re.compile(r"\b(?:appointment|see|come|book|available|works?|prefer|slot|best)\b", re.I)


def untrusted_message(message):
    return ROLE_BLOCK.sub("", message)


def relative_preference(message):
    for clause in re.split(r"[.!?;\n]", untrusted_message(message)):
        match = RELATIVE_DATE.search(clause)
        if match and APPOINTMENT_CONTEXT.search(clause):
            return match.group()
    return None


def appointment_preference(message, reference_date):
    original = relative_preference(message)
    result = {"reference_date": reference_date.isoformat()}
    if not original:
        return result
    span = original.lower()
    day = reference_date + timedelta(days=span == "tomorrow")
    result.update(preference_text=original, preferred_day=None, preferred_date=None)
    if span == "next week":
        monday = reference_date + timedelta(days=7 - reference_date.weekday())
        result["preferred_week_start"] = monday.isoformat()
    else:
        result["preferred_date"] = day.isoformat()
    return result
