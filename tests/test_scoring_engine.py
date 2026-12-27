import io
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import MagicMock

from docx import Document

from analyzer.report_generator import _score_section, build_txt_report
from analyzer.resume_comparison import compare_versions
from analyzer.resume_scorer import calculate_resume_score
from analyzer.roadmap_generator import generate_roadmap
from analyzer.scoring_engine import load_scoring_rules, validate_rules
from analyzer.scoring_profiles import score_with_profile
from app import app
from tests.extraction_helpers import mock_resume_document


SAMPLE = "Education\nBachelor\nProjects\nPython Flask Docker\nSkills\nSQL"


class ScoringEngineTests(unittest.TestCase):
    def setUp(self):
        self.config = load_scoring_rules()

    def test_default_parity(self):
        result = calculate_resume_score(SAMPLE, {"emails": ["test@example.org"]})
        self.assertEqual(
            result["breakdown"],
            {
                "Contact Information": 5,
                "Professional Summary": 0,
                "Technical Skills": 8,
                "Education": 15,
                "Experience": 0,
                "Projects": 20,
                "Readability": 5,
            },
        )
        self.assertEqual(result["score"], 53)
        self.assertEqual(calculate_resume_score(None)["score"], 0)
        for n, points in [(99, 0), (100, 5)]:
            self.assertEqual(
                calculate_resume_score("word " * n)["breakdown"]["Readability"], points
            )

    def test_profile_overrides_and_reproduction(self):
        custom = deepcopy(self.config["profiles"]["default"])
        custom["weights"].update({"Technical Skills": 30, "Education": 5})
        custom["rules"].update(
            skill_target=4,
            min_words=5,
            min_headings=2,
            summary_keywords=["introduction"],
        )
        self.config["profiles"]["specialist"] = custom
        result = calculate_resume_score(
            SAMPLE, profile_key="specialist", config=self.config
        )
        self.assertEqual(result["breakdown"]["Technical Skills"], 30)
        self.assertEqual(result["breakdown"]["Readability"], 10)
        self.assertIn("4 distinct", result["category_formulas"]["Technical Skills"])
        self.assertIn(
            "introduction",
            result["category_details"]["Professional Summary"]["improvement"],
        )
        snapshot = json.loads(json.dumps(result["scoring_profile"]))
        custom["weights"]["Technical Skills"] = 1
        self.assertEqual(snapshot, result["scoring_profile"])
        replay = load_scoring_rules()
        replay["profiles"]["specialist"] = {
            k: snapshot[k] for k in ("label", "description", "weights", "rules")
        }
        self.assertEqual(
            result,
            calculate_resume_score(SAMPLE, profile_key="specialist", config=replay),
        )

    def test_duplicate_keys(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "rules.json"
            path.write_text(
                '{"profiles":{"default":{}, "default":{}}}', encoding="utf-8"
            )
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                load_scoring_rules(path)

    def test_invalid_definitions(self):
        for change in (
            lambda c: c.pop("version"),
            lambda c: c["profiles"].pop("default"),
            lambda c: c["profiles"]["default"]["weights"].pop("Projects"),
            lambda c: c["profiles"]["default"]["weights"].update(Projects=-1),
            lambda c: c["profiles"]["default"]["weights"].update(Projects=19),
            lambda c: c["rules"].update(min_words=True),
            lambda c: c["rules"].update(min_headings=999),
            lambda c: c["rules"].update(headings=["skills", "Skills"]),
            lambda c: c["rules"].update(skill_target=0),
            lambda c: c["profiles"]["senior_lead"]["rules"]["depth"].update(base=30),
            lambda c: c["profiles"]["default"]["rules"].update(typo=4),
        ):
            config = deepcopy(self.config)
            change(config)
            with self.assertRaises(ValueError):
                validate_rules(config)
        with self.assertRaises(ValueError):
            calculate_resume_score(SAMPLE, profile_key="unknown")

    def test_limits_and_determinism(self):
        for key in self.config["profiles"]:
            for text in ("", SAMPLE, (SAMPLE + " Senior lead experience 30% ") * 50):
                result = calculate_resume_score(text, profile_key=key)
                self.assertEqual(result, calculate_resume_score(text, profile_key=key))
                self.assertEqual(result["score"], sum(result["breakdown"].values()))
                self.assertTrue(0 <= result["score"] <= 100)
                for category, points in result["breakdown"].items():
                    self.assertTrue(
                        0 <= points <= result["scoring_profile"]["weights"][category]
                    )
                self.assertEqual(
                    sum(i["points_lost"] for i in result["improvement_areas"]),
                    100 - result["score"],
                )

    def test_report_and_roadmap_use_active_profile(self):
        result = calculate_resume_score(SAMPLE, profile_key="student_fresher")
        self.assertIn("Experience: 5 / 5", build_txt_report(result))
        pdf = MagicMock()
        pdf.get_x.return_value = pdf.get_y.return_value = 1
        _score_section(pdf, result)
        self.assertTrue(any("5 / 5" in call.args for call in pdf.cell.call_args_list))
        roadmap = generate_roadmap(
            result["score"],
            result["breakdown"],
            scoring_profile=result["scoring_profile"],
        )
        self.assertNotIn(
            "Experience", [task["category"] for task in roadmap["all_tasks"]]
        )

    def test_api_profile_and_validation(self):
        def analyze(key):
            with mock_resume_document(SAMPLE):
                return app.test_client().post(
                    "/api/analyze",
                    data={
                        "resume": (io.BytesIO(b"%PDF-1.4 mock"), "example.pdf"),
                        "scoring_profile": key,
                    },
                )

        self.assertEqual(analyze("invalid").status_code, 400)
        for key in ("student_fresher", "auto"):
            expected = score_with_profile(SAMPLE, key)
            response = analyze(key)
            self.assertEqual(response.status_code, 200)
            data = response.get_json()
            self.assertEqual(data["score"], expected["calibrated_score"])
            self.assertEqual(data["score_breakdown"], expected["calibrated_breakdown"])
            self.assertEqual(
                data["scoring_profile"], data["roadmap"]["scoring_profile"]
            )

    def test_shared_docx_comparison(self):
        def upload():
            stream = io.BytesIO()
            doc = Document()
            doc.add_paragraph(SAMPLE)
            doc.save(stream)
            stream.seek(0)
            return stream, "resume.docx"

        response = app.test_client().post(
            "/compare",
            data={
                "before_resume": upload(),
                "after_resume": upload(),
                "job_description": "Required: Python",
                "scoring_profile": "student_fresher",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Both resumes use Student / Fresher", response.data)
        self.assertIn(b"<td>5/5</td>", response.data)
        with self.assertRaises(ValueError):
            compare_versions(
                {"score": calculate_resume_score(SAMPLE)},
                {"score": calculate_resume_score(SAMPLE, profile_key="senior_lead")},
            )
