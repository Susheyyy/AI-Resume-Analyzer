"""Backward-compatible scoring entry point."""

from analyzer.scoring_engine import evaluate, formulas, profile_snapshot, summary

_DEFAULT = profile_snapshot()
CATEGORY_MAX_SCORES = dict(_DEFAULT["weights"])
CATEGORY_FORMULAS = formulas(_DEFAULT)
SCORING_FORMULA_SUMMARY = summary(_DEFAULT)


def calculate_resume_score(
    text,
    extracted_links=None,
    *,
    include_spans=False,
    skill_context=None,
    profile_key="default",
    config=None,
):
    """Evaluate a resume with a named profile from the installed or supplied config."""
    return evaluate(
        text,
        profile_snapshot(profile_key, config),
        extracted_links,
        skill_context,
        include_spans,
    )
