import io
import unittest
from unittest.mock import patch

from analyzer.job_matcher import match_resume_to_job
from analyzer.resume_scorer import calculate_resume_score
from analyzer.skill_gap_analyzer import analyze_skill_gap
from analyzer.skills_extractor import extract_skill_context, extract_skills

RESUME = (
    "No experience with Docker or Kubernetes. Currently learning AWS. "
    "Planning to explore TensorFlow. "
    "Developed production applications using Python and Flask."
)


class SkillContextTests(unittest.TestCase):
    def test_example_and_scoring(self):
        context = extract_skill_context(RESUME)
        self.assertEqual({name: claim["status"] for name, claim in context.items()}, {
            "Docker": "negated", "Kubernetes": "negated", "AWS": "learning",
            "TensorFlow": "aspirational", "Python": "demonstrated", "Flask": "demonstrated",
        })
        self.assertEqual(extract_skills(RESUME), ["Python", "Flask"])
        score = calculate_resume_score(RESUME)
        self.assertEqual(score, calculate_resume_score(RESUME, skill_context=context))
        self.assertEqual(score["breakdown"]["Technical Skills"], 4)
        self.assertEqual(score["detected_skills"], ["Python", "Flask"])

    def test_negation_scope(self):
        for text in (
            "No professional experience with Docker, AWS or K8s; used Python.",
            "Never used Docker and AWS, but developed in Python.",
            "I don't know Docker or Java. Python",
            "Not yet familiar with Docker, proficient in Python.",
            "Without Docker\nSkills: Python",
            "No AWS and deployed Python.",
            "Docker (learning), Python",
            "Built a learning platform using Python.",
            "I haven\u2019t worked with Docker; Python.",
        ):
            with self.subTest(text=text):
                self.assertEqual(extract_skills(text), ["Python"])

    def test_skill_lists_and_nonnegative_expressions(self):
        self.assertEqual(extract_skills("Not only Python but also Java"), ["Python", "Java"])
        self.assertCountEqual(extract_skills("Skills: Machine Learning, Deep Learning, Python, JS, C++"),
                              ["Machine Learning", "Deep Learning", "Python", "JavaScript", "C++"])

    def test_intentions_and_hypotheticals(self):
        for text, expected in (
            ("I would use Docker if required", "hypothetical"),
            ("If selected, I could use Docker", "hypothetical"),
            ("I would like to learn Docker", "aspirational"),
            ("Interested in Docker", "aspirational"),
            ("Currently studying Docker", "learning"),
            ("Docker (currently learning)", "learning"),
            ("Docker is not used", "negated"),
        ):
            with self.subTest(text=text):
                self.assertEqual(extract_skill_context(text)["Docker"]["status"], expected)
                self.assertEqual(extract_skills(text), [])

    def test_evidence_and_aliases(self):
        text = "Previously had no experience with K8s. Subsequently deployed Kubernetes."
        claim = extract_skill_context(text)["Kubernetes"]
        self.assertEqual(claim["status"], "demonstrated")
        self.assertEqual([hit["status"] for hit in claim["evidence"]], ["negated", "demonstrated"])
        self.assertEqual([text[h["start"]:h["end"]] for h in claim["evidence"]], ["K8s", "Kubernetes"])
        self.assertEqual(extract_skills("Used JS. Currently learning JavaScript."), ["JavaScript"])
        self.assertEqual(extract_skills("No experience with JS. Learning JavaScript."), [])

    def test_custom_dictionary(self):
        custom = {"Tools": {"CustomTool": ["ctool"]}}
        self.assertEqual(extract_skills("Learning ctool", custom), [])
        self.assertEqual(extract_skills("Used ctool", custom), ["CustomTool"])
        self.assertEqual(extract_skill_context(None), {})

    def test_job_match_cannot_restore_unsupported_skills(self):
        with patch("analyzer.job_matcher.calculate_semantic_job_match", return_value={
            "semantically_related_skills": [{"required_skill": "Docker", "similarity": 99}]
        }) as semantic:
            result = match_resume_to_job(
                ["Docker", "K8s", "AWS", "Python", "Flask"],
                "Required: Docker, Kubernetes, AWS, Python and Flask.",
                resume_text=RESUME, resume_sections={"skills": "Learning AWS"},
            )
        self.assertCountEqual(result["matching_skills"], ["Python", "Flask"])
        self.assertCountEqual(result["missing_skills"], ["AWS", "Docker", "Kubernetes"])
        self.assertEqual(result["keyword_match_percentage"], 40)
        self.assertNotIn("Docker", semantic.call_args.kwargs["resume_text"])
        self.assertNotIn("AWS", semantic.call_args.kwargs["resume_sections"]["skills"])

    def test_gap_consistency(self):
        for source in (RESUME, extract_skills(RESUME), extract_skill_context(RESUME)):
            gap = analyze_skill_gap(source, "Backend Developer")
            self.assertIn("Docker", [row["skill"] for row in gap["missing_skills"]])
            self.assertIn("Python", [row["skill"] for row in gap["matching_skills"]])

    def test_html_and_api_evidence(self):
        from app import app
        from tests.extraction_helpers import mock_resume_document

        for route in ("/analyze", "/api/analyze"):
            with mock_resume_document(RESUME + " No experience with Docker <script>x</script>."):
                response = app.test_client().post(route, data={
                    "resume": (io.BytesIO(b"%PDF-1.4 mock"), "example.pdf"),
                })
            self.assertEqual(response.status_code, 200)
            if route == "/api/analyze":
                self.assertEqual(response.json["skills"], ["Python", "Flask"])
                self.assertEqual(response.json["skill_context"]["Docker"]["status"], "negated")
            else:
                self.assertIn(b"Skill evidence", response.data)
                self.assertIn(b"&lt;script&gt;x&lt;/script&gt;", response.data)
                self.assertNotIn(b"<script>x</script>", response.data)
