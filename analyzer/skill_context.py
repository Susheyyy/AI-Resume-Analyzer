"""Classify English resume claims without changing job-description matching.

Plain skill lists count as demonstrated. An affirmative mention anywhere wins
over historical or conflicting evidence. Otherwise the last mention supplies
the display status. All mentions retain their original character offsets.
"""

import re

_BOUNDARY = re.compile(
    r"[\n;!?\u2022|]+|\.(?=\s|$)|\b(?:but|however|whereas|although|instead)\b"
    r"|(?:,|\band\b|\byet\b)\s*(?=(?:I\s+)?(?:now\s+)?(?:built|developed|deployed|implemented|"
    r"used|managed|worked|experienced|proficient|skilled|have|am|use|know)\b)",
    re.I,
)
_CUE = re.compile(
    r"\b(?P<negated>no(?!\s+(?:downtime|issues?|errors?|problems?)\b)|never|without|"
    r"not(?!\s+(?:only|just|merely)\b)|cannot|(?:do|does|did|have|has|had|is|was|ca|could|would|wo)n['’]t|"
    r"yet\s+to|lack(?:s|ing)?|unfamiliar|inexperienced|neither|nor|zero\s+experience)\b"
    r"|\b(?P<aspirational>planning|plans?\s+to|hop(?:e|ing)|want(?:ing)?|aim(?:ing)?|"
    r"intend(?:ing)?|interested\s+in|looking\s+(?:to|forward)|eager\s+to|"
    r"aspir(?:e|ing)|would\s+(?:like|love)|goals?\s*(?=:)|to\s+learn)\b"
    r"|\b(?P<hypothetical>if|could|would|might|hypothetically|suppose|assuming)\b"
    r"|\b(?P<learning>learning(?!\s+(?:platform|system|app|management|model|portal)s?\b)|studying|exploring|training\s+in|beginner\s+in)\b",
    re.I,
)
_AFTER = re.compile(
    r"^\s*(?:[-:(]\s*|(?:is|are|was|were)\s+)"
    r"(?:(?P<negated>not\s+(?:used|known|familiar)|no\s+experience|never\s+used)"
    r"|(?P<learning>(?:currently\s+)?learning)|(?P<aspirational>planned|to\s+learn))\b",
    re.I,
)


def _status(before, after):
    suffix = _AFTER.match(after)
    if suffix:
        return suffix.lastgroup
    cues = list(_CUE.finditer(before))
    if not cues:
        return "demonstrated"
    last = cues[-1]
    if last.lastgroup == "learning" and len(cues) > 1:
        previous = cues[-2]
        if not re.search(r",|\band\b", before[previous.end():last.start()], re.I):
            return previous.lastgroup
    return last.lastgroup


def classify_skills(text, patterns):
    """Return canonical skills in dictionary order, with evidence in source order."""
    if not isinstance(text, str) or not text.strip():
        return {}
    evidence = {}
    mentions = []
    for skill, variants in patterns:
        evidence.setdefault(skill, [])
        for pattern in variants:
            for match in pattern.finditer(text):
                # Ambiguous-term patterns also consume a leading delimiter.
                prefix = re.match(r"^(?:[,;:|/(&-]|\b(?:in|of|with|using|and|or)\s+)\s*",
                                  match.group(), re.I)
                start = match.start() + (prefix.end() if prefix else 0)
                mentions.append((start, match.end(), skill))
    if not mentions:
        return {}

    # Skill names such as Machine Learning are not cues for adjacent skills.
    words = list(text)
    for start, end, _ in mentions:
        words[start:end] = " " * (end - start)
    cues = "".join(words)
    # A parenthesized qualifier belongs to the preceding skill only.
    cues = re.sub(r"\(\s*(?:currently\s+)?(?:learning|planned|no experience)\s*\)",
                  lambda m: " " * len(m.group()), cues, flags=re.I)
    boundaries = list(_BOUNDARY.finditer(cues))
    index = left = 0
    for start, end, skill in sorted(mentions, key=lambda row: (row[0], -row[1])):
        hits = evidence[skill]
        if hits and hits[-1]["end"] >= end:
            continue
        while index < len(boundaries) and boundaries[index].end() <= start:
            left = boundaries[index].end()
            index += 1
        right = boundaries[index].start() if index < len(boundaries) else len(text)
        before = cues[max(left, start - 300):start]
        after = text[end:min(right, end + 100)]
        hits.append({
            "status": _status(before, after),
            "start": start,
            "end": end,
            "context": text[max(left, start - 100):min(right, end + 60)].strip(),
        })

    result = {}
    for skill, hits in evidence.items():
        if hits:
            positive = any(hit["status"] == "demonstrated" for hit in hits)
            result[skill] = {"status": "demonstrated" if positive else hits[-1]["status"],
                             "evidence": hits}
    return result


def demonstrated_skills(context):
    return [skill for skill, claim in context.items() if claim["status"] == "demonstrated"]


def mask_unsupported(text, context):
    """Remove uncredited mentions from semantic inputs without shifting offsets."""
    if not text or not context:
        return text
    chars = list(text)
    for claim in context.values():
        for hit in claim["evidence"]:
            if hit["status"] != "demonstrated":
                start, end = hit["start"], hit["end"]
                chars[start:end] = " " * (end - start)
    return "".join(chars)
