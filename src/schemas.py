"""Data models shared by the agent, rules engine, UI and reports."""
from typing import Literal, Optional, get_args

from pydantic import BaseModel, Field

DefectType = Literal[
    "crack", "porosity", "undercut", "overlap", "spatter", "underfill",
    "excess_reinforcement", "burn_through", "arc_strike",
    "incomplete_fusion", "incomplete_penetration",
]
Severity = Literal["low", "medium", "high", "critical"]
Verdict = Literal[
    "Acceptable (visual)", "Rejectable", "Measurement required",
    "NDE required", "Pending verification",
]

DEFECT_TYPES: tuple[str, ...] = get_args(DefectType)
SEVERITIES: tuple[str, ...] = get_args(Severity)
JOINT_TYPES = ["Butt - longitudinal", "Butt - circumferential", "Fillet", "Nozzle / branch", "Other"]
PROCESSES = ["SMAW", "GTAW", "GMAW", "FCAW", "SAW", "Other"]
VOLUMETRIC = ["None", "Spot", "Full"]


def label(defect_type: str) -> str:
    return defect_type.replace("_", " ").capitalize()


class Detection(BaseModel):
    """One defect as reported by the model."""

    type: DefectType
    location: str = Field(description="Where on the weld, in words")
    box_2d: Optional[list[int]] = Field(
        default=None, description="[ymin, xmin, ymax, xmax], normalised 0-1000"
    )
    severity: Severity
    confidence: int = Field(description="Model's own estimate, 0-100")
    evidence: str = Field(description="What is visible that supports this finding")


class InspectionResult(BaseModel):
    """Agent call 1."""

    is_weld: bool
    rejection_reason: str = ""
    surface_summary: str = ""
    findings: list[Detection] = Field(default_factory=list)


class Finding(Detection):
    """A detection after inspector review."""

    id: int
    source: Literal["AI", "Inspector"] = "AI"
    measured_mm: Optional[float] = None


class DefectAdvice(BaseModel):
    type: DefectType
    probable_causes: list[str]
    repair_actions: list[str]
    prevention_actions: list[str]


class Advisory(BaseModel):
    """Agent call 2."""

    executive_summary: str
    defects: list[DefectAdvice] = Field(default_factory=list)
    nde_recommendations: list[str] = Field(default_factory=list)


class JobInfo(BaseModel):
    job_no: str = ""
    joint_type: str = JOINT_TYPES[0]
    material: str = ""
    thickness_mm: Optional[float] = None
    process: str = PROCESSES[0]
    wps_no: str = ""
    pqr_no: str = ""
    welder_id: str = ""
    inspector: str = ""
    volumetric_required: str = VOLUMETRIC[0]
    volumetric_accepted: bool = False


class Assessment(BaseModel):
    """Result of the rules engine for one finding."""

    finding_id: int
    verdict: Verdict
    reference: str
    basis: str
    hold: bool = False


class Evaluation(BaseModel):
    overall: Verdict
    items: list[Assessment]
    nde: list[str]
    notes: list[str]
