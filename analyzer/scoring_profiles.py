"""Role-Specific Resume Scoring Profiles & Dynamic Weight Redistribution (Issue #161).

Calibrates resume evaluation weights to match target career stages and roles:
- default: Standard baseline weights (identical to calculate_resume_score)
- student_fresher: Emphasizes Projects, Education, and Technical Skills; Work Experience optional
- backend_fullstack: Emphasizes Technical Skills, Experience/Projects impact, and architecture signals
- data_ml_engineer: Prioritizes ML/Data stack, quantitative metrics, and Research/Projects
- senior_lead: Prioritizes Work Experience depth and Leadership/scale metrics; Projects optional

All profile weight matrices deterministically sum to 100 points.
"""

import re
from typing import Any, Dict, List, Optional, Tuple

from analyzer.resume_scorer import calculate_resume_score
from analyzer.scoring_engine import CATEGORIES, installed_profiles, selection_rules
from analyzer.skills_extractor import extract_skill_context, extract_skills

SCORING_PROFILES = {
    key: dict(profile, key=key) for key, profile in installed_profiles().items()
}
DEFAULT_WEIGHTS = dict(SCORING_PROFILES["default"]["weights"])
ML_SKILLS = set(
    SCORING_PROFILES.get("data_ml_engineer", {})
    .get("rules", {})
    .get("stack", {})
    .get("skills", [])
)
BACKEND_FULLSTACK_SKILLS = set(
    SCORING_PROFILES.get("backend_fullstack", {})
    .get("rules", {})
    .get("stack", {})
    .get("skills", [])
)

YEARS_EXP_RE = re.compile(r"\b(\d{1,2})\+?\s*(?:years?|yrs?)\b", re.IGNORECASE)


def get_profile_weights(profile_key: str) -> Dict[str, int]:
    """Return validated 100-point weight matrix for a scoring profile."""
    if profile_key not in SCORING_PROFILES:
        raise ValueError(f"Unknown scoring profile: {profile_key!r}")
    weights = dict(SCORING_PROFILES[profile_key]["weights"])
    if sum(weights.values()) != 100:
        raise ValueError(f"Profile {profile_key!r} weights do not sum to 100.")
    return weights


def detect_best_profile(
    resume_text: Optional[str],
    job_description: Optional[str] = None,
    found_skills: Optional[List[str]] = None,
) -> Tuple[str, str]:
    """Auto-select the most fitting scoring profile from resume and JD cues."""
    resume_low = (resume_text or "").lower()
    jd_low = (job_description or "").lower()
    combined = f"{jd_low}\n{resume_low}".strip()

    if not combined:
        return "default", "Empty input defaulted to standard baseline."

    skills = (
        set(found_skills)
        if found_skills is not None
        else set(extract_skills(resume_text or ""))
    )

    thresholds = selection_rules()
    max_years = 0
    for m in YEARS_EXP_RE.findall(combined):
        try:
            max_years = max(max_years, int(m))
        except ValueError:
            pass

    has_senior_title = bool(
        re.search(
            r"\b(?:senior|sr\.?|staff\s+engineer|principal|tech\s+lead|engineering\s+manager|architect)\b",
            combined,
        )
    )
    has_exp_section = bool(
        re.search(
            r"\b(?:work\s+experience|professional\s+experience|employment\s+history)\b",
            resume_low,
        )
    )
    has_student_cues = bool(
        re.search(
            r"\b(?:b\.?tech|b\.?e\.?|undergraduate|fresher|student|cgpa|gpa|internship|intern|expected\s+202[5-9]|semester)\b",
            combined,
        )
    )

    ml_hits = len(skills & ML_SKILLS) + (
        thresholds["keyword_bonus"]
        if re.search(
            r"\b(?:machine\s+learning|data\s+scientist|ml\s+engineer|deep\s+learning|publications)\b",
            combined,
        )
        else 0
    )
    backend_hits = len(skills & BACKEND_FULLSTACK_SKILLS) + (
        thresholds["keyword_bonus"]
        if re.search(
            r"\b(?:backend|full[- ]stack|microservices|rest\s+api)\b", combined
        )
        else 0
    )

    # 1. Senior / Lead detection takes priority when strong senior/multi-year signals appear
    if (has_senior_title or max_years >= thresholds["senior_years"]) and not re.search(
        r"\b(?:intern(?:ship)?|fresher|entry[- ]level)\b", jd_low
    ):
        return (
            "senior_lead",
            "Detected senior/lead role cues or the configured years of experience.",
        )

    # 2. Student / Fresher detection when academic/internship cues exist without senior experience
    if (
        has_student_cues
        and (not has_exp_section or "intern" in resume_low)
        and max_years < thresholds["student_years_limit"]
    ):
        return (
            "student_fresher",
            "Detected student/fresher or internship cues with early-career experience.",
        )

    # 3. Data / ML Engineer detection
    if ml_hits >= thresholds["specialist_hits"] and ml_hits >= backend_hits:
        return (
            "data_ml_engineer",
            "Detected strong Data Science / Machine Learning focus.",
        )

    # 4. Backend / Full Stack detection
    if backend_hits >= thresholds["specialist_hits"]:
        return (
            "backend_fullstack",
            "Detected Backend / Full Stack architecture and framework stack.",
        )

    # 5. If no work experience heading exists alongside Projects & Education, lean student_fresher
    if not has_exp_section and "projects" in resume_low and "education" in resume_low:
        return (
            "student_fresher",
            "Detected academic Projects and Education without formal Work Experience.",
        )

    return (
        "default",
        "No strong role specialization detected; using standard baseline weights.",
    )


def score_with_profile(
    resume_text: Optional[str],
    profile_key: str = "auto",
    job_description: Optional[str] = None,
    found_skills: Optional[List[str]] = None,
    *,
    extracted_links=None,
    skill_context=None,
) -> Dict[str, Any]:
    """Score a resume using a specified or auto-detected profile and compute baseline deltas."""
    text = resume_text or ""
    if skill_context is None:
        skill_context = extract_skill_context(text)
    baseline = calculate_resume_score(
        text, extracted_links, skill_context=skill_context
    )
    baseline_score = baseline["score"] or 0
    baseline_breakdown = dict(baseline["breakdown"])

    req_key = (profile_key or "auto").strip().lower()
    if req_key == "auto":
        resolved_key, auto_reason = detect_best_profile(
            text,
            job_description=job_description,
            found_skills=found_skills,
        )
        if resolved_key not in SCORING_PROFILES:
            resolved_key, auto_reason = (
                "default",
                "Detected profile unavailable. Using default.",
            )
        selection_mode = "auto"
    elif req_key in SCORING_PROFILES:
        resolved_key = req_key
        auto_reason = (
            f"Explicitly selected '{SCORING_PROFILES[resolved_key]['label']}' profile."
        )
        selection_mode = "explicit"
    else:
        resolved_key = "default"
        auto_reason = (
            f"Unrecognized profile '{profile_key}'; reverted to Standard Baseline."
        )
        selection_mode = "fallback"

    profile_meta = SCORING_PROFILES[resolved_key]
    weights = get_profile_weights(resolved_key)
    result = (
        baseline
        if resolved_key == "default"
        else calculate_resume_score(
            text, extracted_links, skill_context=skill_context, profile_key=resolved_key
        )
    )
    calibrated_breakdown = result["breakdown"]
    calibrated_score = sum(calibrated_breakdown.values())
    score_delta = calibrated_score - baseline_score

    category_deltas: Dict[str, Dict[str, Any]] = {}
    explanations: List[str] = []

    for cat in CATEGORIES:
        w_shift = weights[cat] - DEFAULT_WEIGHTS[cat]
        m_delta = calibrated_breakdown[cat] - baseline_breakdown[cat]
        category_deltas[cat] = {
            "baseline_marks": baseline_breakdown[cat],
            "baseline_max": DEFAULT_WEIGHTS[cat],
            "calibrated_marks": calibrated_breakdown[cat],
            "calibrated_max": weights[cat],
            "weight_shift": w_shift,
            "marks_delta": m_delta,
        }
        if w_shift > 0:
            explanations.append(
                f"{cat} max weight increased (+{w_shift} pts: {DEFAULT_WEIGHTS[cat]} → {weights[cat]})."
            )
        elif w_shift < 0:
            explanations.append(
                f"{cat} max weight reduced ({w_shift} pts: {DEFAULT_WEIGHTS[cat]} → {weights[cat]})."
            )

    explanations.append(profile_meta["description"])

    return {
        "score_data": result,
        "profile_key": resolved_key,
        "profile_label": profile_meta["label"],
        "profile_description": profile_meta["description"],
        "selection_mode": selection_mode,
        "selection_reason": auto_reason,
        "weights": weights,
        "baseline_weights": dict(DEFAULT_WEIGHTS),
        "baseline_score": baseline_score,
        "baseline_breakdown": baseline_breakdown,
        "calibrated_score": calibrated_score,
        "calibrated_breakdown": calibrated_breakdown,
        "score_delta": score_delta,
        "category_deltas": category_deltas,
        "explanations": explanations,
    }
