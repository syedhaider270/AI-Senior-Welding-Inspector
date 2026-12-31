"""Deterministic acceptance engine. No LLM calls belong in this module."""
from pathlib import Path
from typing import Any, Optional

import yaml

from .schemas import Assessment, Evaluation, Finding, JobInfo, label

RULES_PATH = Path(__file__).resolve().parents[1] / "config" / "rules.yaml"

# Highest priority first.
PRIORITY = [
    "Rejectable", "Measurement required", "Pending verification",
    "NDE required", "Acceptable (visual)",
]


def load_rules(path: Path = RULES_PATH) -> dict[str, Any]:
    with open(path, encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        return None
    return float(value)


def assess(finding: Finding, job: JobInfo, rules: dict[str, Any]) -> Assessment:
    rule = rules.get("rules", {}).get(finding.type) or {}
    paragraph = str(rule.get("paragraph") or "").strip()
    reference = (
        f"{rules.get('code', '')}, {rules.get('edition', '')} ed., {paragraph}"
        if paragraph else "No verified reference"
    )
    hold = bool(rule.get("critical"))

    def result(verdict: str, basis: str) -> Assessment:
        return Assessment(finding_id=finding.id, verdict=verdict, reference=reference,
                          basis=basis, hold=hold and verdict != "Acceptable (visual)")

    # `is not True` so that a quoted "false" or "true" never counts as verified.
    if rule.get("verified") is not True or not paragraph:
        return result("Pending verification", "Rule not verified in rules.yaml")

    kind = rule.get("kind")
    if kind == "not_permitted":
        return result("Rejectable", f"{label(finding.type)} is not permitted")
    if kind not in ("max_value", "by_thickness"):
        return result("Pending verification", f"Unknown rule kind: {kind}")

    measure = rule.get("measure", "size")
    if finding.measured_mm is None:
        return result("Measurement required", f"Enter the {measure} in mm")

    thickness = job.thickness_mm
    if kind == "max_value":
        limits = []
        if (fixed := _number(rule.get("max_mm"))) is not None:
            limits.append(fixed)
        if (pct := _number(rule.get("max_pct_thickness"))) is not None:
            if not thickness:
                return result("Measurement required", "Enter the nominal thickness")
            limits.append(thickness * pct / 100)
        if not limits:
            return result("Pending verification", "Rule has no limit value")
        limit = min(limits)
    else:
        if not thickness:
            return result("Measurement required", "Enter the nominal thickness")
        limit = None
        for row in rule.get("table") or []:
            joints = row.get("joints")
            row_t, row_max = _number(row.get("max_thickness_mm")), _number(row.get("max_mm"))
            if row_t is None or row_max is None or (joints and job.joint_type not in joints):
                continue
            if thickness <= row_t:
                limit = row_max
                break
        if limit is None:
            return result("Pending verification", "No table row covers this thickness and joint")

    basis = f"{measure.capitalize()} {finding.measured_mm:g} mm, limit {limit:g} mm"
    ok = finding.measured_mm <= limit + 1e-9
    return result("Acceptable (visual)" if ok else "Rejectable", basis)


def evaluate(findings: list[Finding], job: JobInfo, rules: dict[str, Any],
             visually_confirmed: bool) -> Evaluation:
    items = [assess(f, job, rules) for f in findings]
    nde: list[str] = []
    for finding in findings:
        for entry in (rules.get("rules", {}).get(finding.type) or {}).get("nde", []):
            line = f"{label(finding.type)}: {entry}"
            if line not in nde:
                nde.append(line)

    notes = ["A photograph shows surface conditions only. Internal defects are not ruled out."]
    verdicts = {item.verdict for item in items}
    if not visually_confirmed:
        verdicts.add("Pending verification")
        notes.append("The inspector has not yet confirmed a visual review of the weld.")
    if job.volumetric_required != "None" and not job.volumetric_accepted:
        verdicts.add("NDE required")
        nde.append(f"{job.volumetric_required} RT or UT required by design and not yet accepted")
    if nde and not job.volumetric_accepted and any(
        (rules.get("rules", {}).get(f.type) or {}).get("critical") for f in findings
    ):
        verdicts.add("NDE required")
    if any(item.hold for item in items):
        notes.insert(0, "HOLD: a potentially critical defect is reported. Keep the part on hold "
                        "until a qualified inspector dispositions it.")

    overall = next((v for v in PRIORITY if v in verdicts), "Acceptable (visual)")
    return Evaluation(overall=overall, items=items, nde=nde, notes=notes)
