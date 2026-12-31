import io
import json

import numpy as np
import pytest
from docx import Document
from google.genai import _api_client, types
from PIL import Image
from streamlit.testing.v1 import AppTest

from src import agent, rules
from src.annotate import annotate, to_pixels
from src.image_check import ImageRejected, check_image
from src.report import ReportData, to_docx, to_pdf
from src.schemas import DEFECT_TYPES, Advisory, DefectAdvice, Finding, JobInfo


def finding(kind="undercut", mm=None, **extra):
    return Finding(id=1, type=kind, location="toe <left> & root", severity="high",
                   confidence=70, evidence="groove", measured_mm=mm, **extra)


def verified(rule):
    return {"code": "TEST", "edition": "0",
            "rules": {"undercut": {"paragraph": "P", "verified": True, **rule}}}


def jpeg(array):
    out = io.BytesIO()
    Image.fromarray(array).save(out, "JPEG", quality=95)
    return out.getvalue()


NOISE = np.random.default_rng(1).integers(60, 200, (600, 800, 3), dtype=np.uint8)


def test_shipped_rules_are_all_unverified():
    shipped = rules.load_rules()
    assert set(shipped["rules"]) == set(DEFECT_TYPES)
    for name in DEFECT_TYPES:
        item = rules.assess(finding(name, 0.1), JobInfo(thickness_mm=10), shipped)
        assert item.verdict == "Pending verification"


def test_critical_defect_is_held_even_when_unverified():
    result = rules.evaluate([finding("crack")], JobInfo(), rules.load_rules(), True)
    assert result.items[0].hold and result.notes[0].startswith("HOLD")


@pytest.mark.parametrize("mm,expected", [
    (None, "Measurement required"), (0.5, "Acceptable (visual)"), (0.51, "Rejectable")])
def test_stricter_limit_applies(mm, expected):
    # Invented numbers, for testing the arithmetic only.
    rule_set = verified({"kind": "max_value", "max_mm": 2, "max_pct_thickness": 5})
    assert rules.assess(finding(mm=mm), JobInfo(thickness_mm=10), rule_set).verdict == expected


def test_percentage_needs_thickness_and_quoted_false_is_not_verified():
    rule_set = verified({"kind": "max_value", "max_pct_thickness": 5})
    assert rules.assess(finding(mm=1), JobInfo(), rule_set).verdict == "Measurement required"
    rule_set["rules"]["undercut"]["verified"] = "false"
    assert rules.assess(finding(mm=1), JobInfo(), rule_set).verdict == "Pending verification"


def test_thickness_table():
    rule_set = verified({"kind": "by_thickness", "table": [
        {"max_thickness_mm": 10, "max_mm": 1}, {"max_thickness_mm": 20, "max_mm": 2}]})
    assert rules.assess(finding(mm=1.5), JobInfo(thickness_mm=15), rule_set).verdict == "Acceptable (visual)"
    assert rules.assess(finding(mm=1.5), JobInfo(thickness_mm=8), rule_set).verdict == "Rejectable"
    assert rules.assess(finding(mm=1.5), JobInfo(thickness_mm=30), rule_set).verdict == "Pending verification"


def test_overall_verdicts():
    empty = rules.load_rules()
    assert rules.evaluate([], JobInfo(), empty, False).overall == "Pending verification"
    assert rules.evaluate([], JobInfo(), empty, True).overall == "Acceptable (visual)"
    assert rules.evaluate([], JobInfo(volumetric_required="Full"), empty, True).overall == "NDE required"


def test_image_gate():
    assert check_image(jpeg(NOISE)).jpeg
    for bad in (b"not an image", jpeg(NOISE[:100, :100]), jpeg(NOISE // 8),
                jpeg(np.full((600, 800, 3), 128, np.uint8))):
        with pytest.raises(ImageRejected):
            check_image(bad)


def test_boxes():
    assert to_pixels([100, 200, 500, 600], 1000, 500) == (200, 50, 600, 250)
    assert to_pixels([1, 2, 3], 10, 10) is None
    assert annotate(jpeg(NOISE), [finding(box_2d=[900, 900, 100, 100])])


@pytest.mark.parametrize("signed", [False, True])
def test_reports(signed):
    findings = [finding()]
    job = JobInfo(inspector="A. Inspector", material="SA-516 <70> \u0007")
    data = ReportData("WI-1", job, findings, rules.evaluate(findings, job, rules.load_rules(), True),
                      Advisory(executive_summary="ok", defects=[DefectAdvice(
                          type="undercut", probable_causes=["a<b"], repair_actions=["r"],
                          prevention_actions=["p"])]), jpeg(NOISE), signed)
    assert to_pdf(data).startswith(b"%PDF")
    document = Document(io.BytesIO(to_docx(data)))
    assert ("DRAFT" in document.paragraphs[0].text) is (not signed)


def test_retry_backs_off_then_succeeds():
    calls, waits = [], []

    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise RuntimeError("429 RESOURCE_EXHAUSTED")
        return "ok"

    assert agent.with_retry(flaky, sleep=waits.append) == "ok" and waits == [2, 4]
    with pytest.raises(agent.AgentError, match="API key"):
        agent.with_retry(lambda: (_ for _ in ()).throw(RuntimeError("403 API key")),
                         sleep=waits.append)


@pytest.fixture
def fake_gemini(monkeypatch):
    """Replace only the HTTP call, so CrewAI and the SDK still build the real request."""
    sent = []
    reply = {"is_weld": True, "surface_summary": "Bead with visible undercut.", "findings": [
        {"type": "undercut", "location": "lower toe", "box_2d": [100, 100, 400, 400],
         "severity": "high", "confidence": 80, "evidence": "groove at toe"}]}

    def request(self, method, path, body, http_options=None):
        sent.append(body)
        config = body.get("generationConfig", {})
        schema = json.dumps(config, default=str)
        if "is_weld" in schema:
            text = json.dumps(reply)
        elif "executive_summary" in schema:
            text = json.dumps({"executive_summary": "Summary.", "defects": [],
                               "nde_recommendations": []})
        else:
            text = "An answer."
        response = types.GenerateContentResponse(candidates=[types.Candidate(
            content=types.Content(role="model", parts=[types.Part(text=text)]),
            finish_reason="STOP")])
        return types.HttpResponse(body=response.model_dump_json(by_alias=True, exclude_none=True))

    monkeypatch.setattr(_api_client.BaseApiClient, "request", request)
    return sent


def test_agent_sends_image_and_parses_all_three_calls(fake_gemini):
    result = agent.inspect_image("test-key", jpeg(NOISE))
    assert result.findings[0].type == "undercut"
    assert "image/jpeg" in str(fake_gemini[0])
    assert agent.advise("test-key", {}).executive_summary == "Summary."
    assert agent.answer("test-key", "Why {this}?", {}, []) == "An answer."


def test_app_empty_state(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    app = AppTest.from_file("../app.py", default_timeout=60).run()
    assert not app.exception and len(app.tabs) == 4
