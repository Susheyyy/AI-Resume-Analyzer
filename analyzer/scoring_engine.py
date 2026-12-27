"""Validated, data-driven scoring. No executable expressions are read from JSON."""

import json
import math
import re
from copy import deepcopy
from pathlib import Path

from analyzer.skill_context import demonstrated_skills
from analyzer.skills_extractor import (
    extract_skill_context,
    get_skill_dictionary_manager,
)

RULES_PATH = Path(__file__).resolve().parents[1] / "data" / "scoring_rules.json"
CONTACT, SUMMARY, SKILLS, EDUCATION, EXPERIENCE, PROJECTS, READABILITY = CATEGORIES = (
    "Contact Information",
    "Professional Summary",
    "Technical Skills",
    "Education",
    "Experience",
    "Projects",
    "Readability",
)
KEYWORDS = {
    SUMMARY: "summary_keywords",
    EDUCATION: "education_keywords",
    EXPERIENCE: "experience_keywords",
    PROJECTS: "project_keywords",
}
COMMON = {
    "skill_target",
    "min_words",
    "min_headings",
    "email_percent",
    "word_percent",
    "roadmap_percent",
    "headings",
    *KEYWORDS.values(),
}
OPTIONS = {
    "stack",
    "research",
    "depth",
    "projects_count_as_experience",
    "experience_counts_as_projects",
}


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate scoring key {key}")
        result[key] = value
    return result


def _require(condition, field):
    if not condition:
        raise ValueError(f"Invalid scoring configuration for {field}")


def _keys(obj, keys, field):
    _require(isinstance(obj, dict) and set(obj) == set(keys), field)


def _positive(value, field, limit=1000000):
    _require(type(value) is int and 0 < value <= limit, field)


def _terms(items, field):
    _require(
        isinstance(items, list)
        and items
        and all(isinstance(s, str) and s.strip() == s and s for s in items),
        field,
    )
    _require(len({s.casefold() for s in items}) == len(items), field)


def _validate_rules(rules, weights):
    for key in ("skill_target", "min_words", "min_headings"):
        _positive(rules[key], key)
    for key in ("email_percent", "word_percent", "roadmap_percent"):
        _positive(rules[key], key, 100 if key == "roadmap_percent" else 99)
    for key in ("headings", *KEYWORDS.values()):
        _terms(rules[key], key)
    for category, key in ((CONTACT, "email_percent"), (READABILITY, "word_percent")):
        _require(
            0 < round(weights[category] * rules[key] / 100) < weights[category], key
        )
    _require(rules["min_headings"] <= len(rules["headings"]), "min_headings")
    for key in ("projects_count_as_experience", "experience_counts_as_projects"):
        _require(type(rules.get(key, False)) is bool, key)
    if "stack" in rules:
        stack = rules["stack"]
        _keys(stack, {"skills", "per_skill", "bonus_cap"}, "stack")
        _terms(stack["skills"], "stack skills")
        rate = stack["per_skill"]
        _require(
            type(rate) in (int, float) and 0 < rate <= 100 and math.isfinite(rate),
            "per_skill",
        )
        _positive(stack["bonus_cap"], "bonus_cap", weights[SKILLS])
    if "depth" in rules:
        depth = rules["depth"]
        _keys(
            depth,
            {"base", "metric_points", "metric_cap", "lead_points", "lead_cap"},
            "depth",
        )
        for key, value in depth.items():
            _positive(value, key, weights[EXPERIENCE])
        _require(
            depth["base"] + depth["metric_cap"] + depth["lead_cap"]
            == weights[EXPERIENCE],
            "experience depth maximum",
        )
    if "research" in rules:
        research = rules["research"]
        _keys(research, {"terms", "points", "metric_cap"}, "research")
        _terms(research["terms"], "research terms")
        for key in ("points", "metric_cap"):
            _positive(research[key], key, weights[PROJECTS])


def validate_rules(config):
    _keys(config, {"version", "selection", "rules", "profiles"}, "root")
    _positive(config["version"], "version")
    selection = config["selection"]
    _keys(
        selection,
        {"senior_years", "student_years_limit", "specialist_hits", "keyword_bonus"},
        "selection",
    )
    for key, value in selection.items():
        _positive(value, key)
    _require(
        selection["student_years_limit"] <= selection["senior_years"],
        "career thresholds",
    )
    _keys(config["rules"], COMMON, "rules")
    profiles = config["profiles"]
    _require(isinstance(profiles, dict) and "default" in profiles, "default profile")
    for key, profile in profiles.items():
        _require(
            isinstance(key, str)
            and re.fullmatch("[a-z][a-z0-9_]*", key)
            and key != "auto",
            "profile id",
        )
        _keys(profile, {"weights", "label", "description", "rules"}, key)
        for field in ("label", "description"):
            _require(isinstance(profile[field], str) and profile[field].strip(), field)
        weights = profile["weights"]
        _keys(weights, CATEGORIES, "weights")
        for category, weight in weights.items():
            _positive(weight, category, 100)
        _require(sum(weights.values()) == 100, "weight total")
        overrides = profile["rules"]
        _require(
            isinstance(overrides, dict) and set(overrides) <= COMMON | OPTIONS,
            "profile rules",
        )
        _validate_rules({**config["rules"], **overrides}, weights)
    return deepcopy(config)


def load_scoring_rules(path=RULES_PATH):
    with Path(path).open(encoding="utf-8") as stream:
        return validate_rules(json.load(stream, object_pairs_hook=_unique))


_DEFAULT = load_scoring_rules()


def selection_rules():
    return dict(_DEFAULT["selection"])


def installed_profiles():
    return deepcopy(_DEFAULT["profiles"])


def profile_snapshot(profile_key="default", config=None):
    source = _DEFAULT if config is None else validate_rules(config)
    if not isinstance(profile_key, str) or profile_key not in source["profiles"]:
        raise ValueError(f"Unknown scoring profile {profile_key!r}")
    profile = source["profiles"][profile_key]
    return deepcopy(
        {
            **profile,
            "key": profile_key,
            "version": source["version"],
            "rules": {**source["rules"], **profile["rules"]},
        }
    )


def formulas(profile):
    r, w = profile["rules"], profile["weights"]
    criteria = {
        cat: "Match any of " + ", ".join(r[key]) for cat, key in KEYWORDS.items()
    }
    criteria[CONTACT] = (
        f"Email {r['email_percent']}%, phone {100 - r['email_percent']}%"
    )
    criteria[SKILLS] = (
        f"Proportional credit up to {r['skill_target']} distinct technical skills"
    )
    criteria[READABILITY] = (
        f"{r['min_words']} words ({r['word_percent']}%) and "
        f"{r['min_headings']} headings ({100 - r['word_percent']}%)"
    )
    if "stack" in r:
        stack = r["stack"]
        criteria[SKILLS] += (
            f" or {stack['per_skill']} points per skill plus up to {stack['bonus_cap']} stack matches"
        )
    if r.get("projects_count_as_experience"):
        criteria[EXPERIENCE] += " or qualifying projects"
    if r.get("experience_counts_as_projects"):
        criteria[PROJECTS] += " or qualifying experience"
    if "research" in r:
        research = r["research"]
        criteria[PROJECTS] += (
            f" or research ({research['points']} points plus up to {research['metric_cap']} metrics)"
        )
    if "depth" in r:
        d = r["depth"]
        criteria[EXPERIENCE] += (
            f" for {d['base']} points plus {d['metric_points']} per metric "
            f"(up to {d['metric_cap']}) and {d['lead_points']} per leadership cue "
            f"(up to {d['lead_cap']})"
        )
    return {cat: f"{criteria[cat]} (max {w[cat]} points)." for cat in CATEGORIES}


def summary(profile):
    return (
        " + ".join(f"{cat} ({profile['weights'][cat]})" for cat in CATEGORIES)
        + " = 100 points."
    )


METRIC_RE = re.compile(
    r"\b\d+(?:\.\d+)?\s*%|\b\d+(?:\.\d+)?x\b|\b\d+[kKmMbB]\b|"
    r"\b\d{2,}\s*(?:users|requests|clients|queries|students|ms|seconds)\b",
    re.IGNORECASE,
)
LEADERSHIP_RE = re.compile(
    r"\b(?:led|mentored|architected|managed|spearheaded|directed|staff|principal|senior|lead|team\s+of\s+\d+)\b",
    re.IGNORECASE,
)


def evaluate(
    text, profile, extracted_links=None, skill_context=None, include_spans=False
):
    text = text or ""
    lower = text.lower()
    w, r = profile["weights"], profile["rules"]
    links = extracted_links or {}
    email = re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", text)
    phone = re.search(r"(?<!\w)(?:\+?\d[\d\s()-]{8,}\d)(?!\w)", text)
    email_ok = bool(email or links.get("emails"))
    phone_ok = bool(phone or links.get("phone_numbers"))
    context = (
        skill_context if skill_context is not None else extract_skill_context(text)
    )
    technical = {
        name
        for cat, names in get_skill_dictionary_manager().get_categories().items()
        if cat.lower() != "soft skills"
        for name in names
    }
    skills = [name for name in demonstrated_skills(context) if name in technical]
    words = len(text.split())
    headings = [h for h in r["headings"] if h.lower() in lower]
    hits = {
        cat: next((term for term in r[key] if term.lower() in lower), None)
        for cat, key in KEYWORDS.items()
    }
    scores = {cat: w[cat] if hit else 0 for cat, hit in hits.items()}
    email_points = round(w[CONTACT] * r["email_percent"] / 100)
    scores[CONTACT] = email_points * email_ok + (w[CONTACT] - email_points) * phone_ok
    word_points = round(w[READABILITY] * r["word_percent"] / 100)
    scores[READABILITY] = word_points * (words >= r["min_words"]) + (
        w[READABILITY] - word_points
    ) * (len(headings) >= r["min_headings"])
    scores[SKILLS] = round(w[SKILLS] * len(skills) / r["skill_target"])
    if "stack" in r:
        stack = r["stack"]
        bonus = min(stack["bonus_cap"], len(set(skills).intersection(stack["skills"])))
        scores[SKILLS] = max(
            scores[SKILLS], round(len(skills) * stack["per_skill"]) + bonus
        )
    if r.get("projects_count_as_experience") and hits[PROJECTS]:
        scores[EXPERIENCE] = w[EXPERIENCE]
    if r.get("experience_counts_as_projects") and hits[EXPERIENCE]:
        scores[PROJECTS] = w[PROJECTS]
    if "depth" in r and scores[EXPERIENCE]:
        d = r["depth"]
        scores[EXPERIENCE] = (
            d["base"]
            + min(d["metric_cap"], len(METRIC_RE.findall(text)) * d["metric_points"])
            + min(d["lead_cap"], len(LEADERSHIP_RE.findall(text)) * d["lead_points"])
        )
    if "research" in r and not hits[PROJECTS]:
        research = r["research"]
        if any(
            re.search(r"\b" + re.escape(term.lower()) + r"\b", lower)
            for term in research["terms"]
        ):
            scores[PROJECTS] = research["points"] + min(
                research["metric_cap"], len(METRIC_RE.findall(text))
            )

    reasons = {
        cat: f"Found '{term}'." if term else "No configured keyword found."
        for cat, term in hits.items()
    }
    for cat in (PROJECTS, EXPERIENCE):
        if scores[cat] and not hits[cat]:
            reasons[cat] = "Alternative profile criteria met."
    reasons[CONTACT] = " ".join(
        [
            "Email found."
            if email
            else (
                "Found embedded email link."
                if email_ok
                else "No email address was detected."
            ),
            "Phone found."
            if phone
            else (
                "Found embedded phone link."
                if phone_ok
                else "No phone number was detected."
            ),
        ]
    )
    reasons[SKILLS] = f"Detected {len(skills)} technical skills" + (
        f" ({', '.join(skills)})." if skills else "."
    )
    reasons[READABILITY] = f"Found {words} words and {len(headings)} headings."
    if words < r["min_words"]:
        reasons[READABILITY] += " The resume is too brief."
    if len(headings) < r["min_headings"]:
        reasons[READABILITY] += f" Found fewer than {r['min_headings']} headings."
    suggestions = {
        cat: f"Add a {cat} section using a recognized term such as {r[key][0]}."
        for cat, key in KEYWORDS.items()
    }
    suggestions[CONTACT] = (
        "Add "
        + " and ".join(
            label
            for label, present in [
                ("a professional email address", email_ok),
                ("a phone number", phone_ok),
            ]
            if not present
        )
        + " to the header."
    )
    suggestions[READABILITY] = (
        f"Use at least {r['min_words']} words and {r['min_headings']} recognized headings."
    )
    suggestions[SKILLS] = (
        f"Document {max(0, r['skill_target'] - len(skills))} more relevant technical skills."
    )
    if scores[EXPERIENCE] and "depth" in r:
        suggestions[EXPERIENCE] = (
            "Quantify results and describe your leadership responsibilities."
        )
    if scores[PROJECTS] and "research" in r:
        suggestions[PROJECTS] = "Include a project section alongside your research."

    criteria = formulas(profile)
    breakdown, details, improvements = {}, {}, []
    for cat in CATEGORIES:
        points = breakdown[cat] = min(w[cat], max(0, scores[cat]))
        full = points == w[cat]
        explanation = f"{reasons[cat]} {'Earned full credit' if full else 'Earned'} {points}/{w[cat]}."
        details[cat] = dict(
            score=points,
            max=w[cat],
            formula=criteria[cat],
            explanation=explanation,
            status="full" if full else "partial" if points else "missing",
            improvement=None if full else suggestions[cat],
        )
        if not full:
            improvements.append(
                dict(
                    category=cat,
                    points_lost=w[cat] - points,
                    suggestion=suggestions[cat],
                )
            )
    if include_spans:
        details[CONTACT]["text_spans"] = [m.span() for m in (email, phone) if m]
        details[READABILITY]["text_spans"] = [
            m.span() for h in headings if (m := re.search(re.escape(h), text, re.I))
        ]
    total = sum(breakdown.values())
    explanation = ", ".join(
        f"{cat} ({points}/{w[cat]})" for cat, points in breakdown.items()
    )
    return dict(
        score=total,
        breakdown=breakdown,
        category_details=details,
        overall_explanation=f"Overall resume score is {total}/100. {explanation}.",
        scoring_formula=summary(profile),
        category_formulas=criteria,
        improvement_areas=improvements,
        detected_skills=skills,
        word_count=words,
        scoring_profile=profile,
    )
