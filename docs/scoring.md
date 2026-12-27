# Resume scoring rules

The engine reads `data/scoring_rules.json` at startup and validates the entire file before scoring. Restart the app after editing it. Invalid files fail startup with an error. No scoring formula is evaluated as executable code.

## Select a profile

The analysis form offers automatic selection and every configured profile. For `POST /api/analyze`, pass the optional form field `scoring_profile`. Omitting it uses `default`. The value `auto` resolves to a concrete profile before evaluation. An unknown key returns HTTP 400. The before/after comparison form requires one shared concrete profile and defaults to `default`.

Direct Python callers can supply a configuration without changing process state.

```python
from copy import deepcopy
from analyzer.resume_scorer import calculate_resume_score
from analyzer.scoring_engine import load_scoring_rules

config = load_scoring_rules()
profile = deepcopy(config["profiles"]["default"])
profile["label"] = "Portfolio review"
profile["description"] = "Give additional weight to project work."
profile["weights"].update({"Education": 10, "Projects": 25})
profile["rules"].update({"min_words": 120, "skill_target": 8})
config["profiles"]["portfolio"] = profile
config["version"] += 1
result = calculate_resume_score("Projects\nBuilt APIs with Python", profile_key="portfolio", config=config)
```

## Extend the configuration

1. Copy the entire default profile under a unique lowercase identifier. Use letters, digits and underscores, beginning with a letter. Reserve `auto` for selection.
2. Change the label, description and seven positive integer category maxima. They must total 100. Each profile inherits the shared `rules` and can replace individual fields. Nested blocks replace the whole block.
3. Increment the positive integer `version`. Run `python -m unittest tests.test_scoring_engine tests.test_explainable_scoring tests.test_scoring_profiles` before deployment.
4. Restart the application. New profiles appear in both selectors. Automatic selection uses the existing career and specialization detectors. Adding a new automatic detector requires code.

## Evaluation

- `selection` sets the senior experience threshold, exclusive student experience limit, specialist hit threshold and keyword bonus.
- `email_percent` and `word_percent` allocate the first part of contact and readability points. Python rounds each to the nearest integer, with ties to even. Phone and heading checks receive the remainder. Both parts must be worth at least one point.
- `min_words`, `min_headings` and `headings` control readability. The four keyword lists retain case-insensitive substring matching. Lists must contain unique nonempty terms.
- `skill_target` determines how many distinct demonstrated technical skills earn full credit. The engine rounds proportional credit and caps it at the category maximum. The optional `stack` rule takes the higher of proportional credit and rounded skill count times `per_skill` plus one point per relevant skill up to `bonus_cap`.
- `projects_count_as_experience` and `experience_counts_as_projects` allow alternative credit. The optional `depth` rule awards experience points for presence, metrics and leadership. Its base and two caps must sum to the experience maximum. The `research` rule grants project credit for matching publication terms and metrics.
- `roadmap_percent` controls the overall score and technical skill targets in roadmap recommendations. Each category uses the active profile maximum.

The returned `scoring_profile` contains the resolved key, label, description, version, weights and merged rules. Archive that snapshot with the original input, extracted links, skill dictionary and application revision for reproducibility. To replay, copy the snapshot's label, description, weights and rules into a profile under its original key and use the recorded version. Select that key explicitly. Reports use the recorded limits. Legacy report payloads without profile metadata use default limits.