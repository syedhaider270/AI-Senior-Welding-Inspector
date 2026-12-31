"""PDF and DOCX reports built from one shared section list."""
import io
import re
from dataclasses import dataclass
from datetime import date
from typing import Optional
from xml.sax.saxutils import escape

from docx import Document
from docx.shared import Inches, Pt, RGBColor
from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .schemas import Advisory, Evaluation, Finding, JobInfo, label


@dataclass
class ReportData:
    number: str
    job: JobInfo
    findings: list[Finding]
    evaluation: Evaluation
    advisory: Optional[Advisory]
    image: bytes
    signed_off: bool = False


def clean(text: object) -> str:
    """Remove control characters and anything the built-in PDF font cannot draw."""
    value = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(text))
    return value.encode("cp1252", "replace").decode("cp1252")


def sections(data: ReportData) -> list[tuple[str, str, list]]:
    """Return (title, kind, rows). kind is 'table', 'bullets' or 'image'."""
    job, evaluation = data.job, data.evaluation
    by_id = {item.finding_id: item for item in evaluation.items}
    out: list[tuple[str, str, list]] = []
    out.append(("Job and weld details", "table", [
        ["Field", "Value"],
        ["Report no.", data.number], ["Date", date.today().isoformat()],
        ["Job no.", job.job_no], ["Joint type", job.joint_type], ["Material", job.material],
        ["Nominal thickness (mm)", "" if job.thickness_mm is None else f"{job.thickness_mm:g}"],
        ["Process", job.process], ["Inspector", job.inspector],
    ]))
    out.append(("Verdict (Section VIII Div. 1 screening)", "bullets",
                [f"Overall: {evaluation.overall}", *evaluation.notes]))
    out.append(("Annotated image", "image", []))
    rows = [["#", "Defect and location", "Severity / model confidence", "Verdict and basis",
             "Reference"]]
    for finding in data.findings:
        item = by_id[finding.id]
        confidence = f"{finding.confidence}%" if finding.source == "AI" else "added by inspector"
        rows.append([str(finding.id), f"{label(finding.type)}: {finding.location}",
                     f"{finding.severity} / {confidence}", f"{item.verdict}: {item.basis}",
                     item.reference])
    if data.findings:
        out.append(("Defect table", "table", rows))
    else:
        out.append(("Defect table", "bullets", ["No visible defects recorded."]))

    if data.advisory:
        out.append(("Summary (AI drafted)", "bullets", [data.advisory.executive_summary]))
        for advice in data.advisory.defects:
            out.append((f"{label(advice.type)}: causes and actions (AI drafted)", "bullets",
                        [f"Cause: {c}" for c in advice.probable_causes]
                        + [f"Repair: {r}" for r in advice.repair_actions]
                        + [f"Prevention: {p}" for p in advice.prevention_actions]))
    nde = list(evaluation.nde) + (data.advisory.nde_recommendations if data.advisory else [])
    out.append(("NDE recommendations", "bullets",
                nde or ["As required by the design and the inspection plan."]))
    out.append(("Section IX qualification record (not assessed by this application)", "table", [
        ["Field", "Value"], ["WPS no.", job.wps_no], ["PQR no.", job.pqr_no],
        ["Welder ID", job.welder_id],
    ]))
    out.append(("Limitations", "bullets", [
        "Screening aid based on one photograph. It is not a code certification.",
        "Internal and subsurface defects cannot be detected from a photograph.",
        "Dimensions are those entered by the inspector. None were estimated from the image.",
        "Defect detection and advisory text are AI generated and can be wrong or incomplete.",
    ]))
    signature = f"{job.inspector} (confirmed in application)" if data.signed_off else ""
    out.append(("Inspector sign-off", "table", [
        ["Field", "Value"], ["Name", job.inspector], ["Sign-off", signature],
        ["Signature", ""], ["Date", ""],
    ]))
    return out


def _title(data: ReportData) -> str:
    return "Weld Visual Inspection Report" + ("" if data.signed_off else " - DRAFT")


def _image_size(data: ReportData, max_w: float, max_h: float) -> tuple[float, float]:
    width, height = PILImage.open(io.BytesIO(data.image)).size
    scale = min(max_w / width, max_h / height)
    return width * scale, height * scale


def to_pdf(data: ReportData) -> bytes:
    styles = getSampleStyleSheet()
    small = styles["BodyText"].clone("small", fontSize=9, leading=12)

    def para(value: object, style=small) -> Paragraph:
        return Paragraph(escape(clean(value)), style)

    def watermark(canvas, _doc):
        canvas.saveState()
        if not data.signed_off:
            canvas.setFillColor(colors.HexColor("#DDDDDD"))
            canvas.setFont("Helvetica-Bold", 90)
            canvas.translate(A4[0] / 2, A4[1] / 2)
            canvas.rotate(45)
            canvas.drawCentredString(0, 0, "DRAFT")
        canvas.restoreState()

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm,
                            title=_title(data))
    story = [para(_title(data), styles["Title"]),
             para(f"Report no. {data.number}", styles["Normal"])]
    for title, kind, rows in sections(data):
        heading = para(title, styles["Heading2"])
        if kind == "image":
            picture = Image(io.BytesIO(data.image), *_image_size(data, 170 * mm, 105 * mm))
            story.append(KeepTogether([heading, picture]))
            story.append(Spacer(1, 3 * mm))
            continue
        story.append(heading)
        if kind == "bullets":
            story += [Paragraph(escape(clean(row)), small, bulletText="\u2022") for row in rows]
        else:
            widths = ([50 * mm, 130 * mm] if len(rows[0]) == 2
                      else [8 * mm, 48 * mm, 32 * mm, 56 * mm, 36 * mm])
            table = Table([[para(c) for c in row] for row in rows], colWidths=widths,
                          repeatRows=1)
            table.setStyle(TableStyle([
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F5A524")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]))
            story.append(table)
        story.append(Spacer(1, 3 * mm))
    doc.build(story, onFirstPage=watermark, onLaterPages=watermark)
    return buffer.getvalue()


def to_docx(data: ReportData) -> bytes:
    doc = Document()
    doc.styles["Normal"].font.size = Pt(10)
    for section in doc.sections:
        section.left_margin = section.right_margin = Inches(0.7)
        if not data.signed_off:
            run = section.header.paragraphs[0].add_run("DRAFT - not signed off")
            run.bold = True
            run.font.color.rgb = RGBColor(0xC0, 0x39, 0x2B)
    doc.add_heading(clean(_title(data)), 0)
    doc.add_paragraph(clean(f"Report no. {data.number}"))
    for title, kind, rows in sections(data):
        doc.add_heading(clean(title), 2)
        if kind == "image":
            width, _ = _image_size(data, 6.5, 4.2)
            doc.add_picture(io.BytesIO(data.image), width=Inches(width))
        elif kind == "bullets":
            for row in rows:
                doc.add_paragraph(clean(row), style="List Bullet")
        else:
            table = doc.add_table(rows=len(rows), cols=len(rows[0]))
            table.style = "Light Grid Accent 1"
            for r, row in enumerate(rows):
                for c, value in enumerate(row):
                    table.cell(r, c).text = clean(value)
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()
