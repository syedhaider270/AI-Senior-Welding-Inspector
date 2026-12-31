"""WeldInspect AI - Streamlit front end."""
import hashlib
import hmac
import os
import re
from datetime import date

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

from src import agent, rules, ui
from src.annotate import annotate
from src.image_check import ImageRejected, check_image
from src.report import ReportData, to_docx, to_pdf
from src.schemas import (DEFECT_TYPES, JOINT_TYPES, PROCESSES, SEVERITIES, VOLUMETRIC, Advisory,
                         Finding, InspectionResult, JobInfo)

st.set_page_config(page_title="WeldInspect AI", page_icon="🔥", layout="wide")
load_dotenv()


def secret(name: str) -> str:
    try:
        value = st.secrets.get(name, "")
    except Exception:  # no secrets.toml when running locally with .env
        value = ""
    return str(value or os.getenv(name, ""))


@st.cache_data(ttl=3600, max_entries=50, show_spinner=False)
def cached_inspection(image_hash: str, model: str, _key: str, _jpeg: bytes) -> dict:
    return agent.inspect_image(_key, _jpeg).model_dump()


def require_password() -> None:
    password = secret("APP_PASSWORD")
    if not password or st.session_state.get("authorised"):
        return
    entered = st.text_input("App password", type="password")
    if entered and hmac.compare_digest(entered.encode(), password.encode()):
        st.session_state.authorised = True
        st.rerun()
    if entered:
        st.error("Incorrect password.")
    st.stop()


def sidebar() -> JobInfo:
    with st.sidebar:
        st.header("Job and weld details")
        job = JobInfo(
            job_no=st.text_input("Job no."),
            joint_type=st.selectbox("Joint type", JOINT_TYPES),
            material=st.text_input("Material specification"),
            thickness_mm=st.number_input("Nominal thickness (mm)", min_value=0.1, value=None),
            process=st.selectbox("Welding process", PROCESSES),
            wps_no=st.text_input("WPS no."),
            pqr_no=st.text_input("PQR no."),
            welder_id=st.text_input("Welder ID"),
            inspector=st.text_input("Inspector name"),
            volumetric_required=st.selectbox("RT/UT required by design", VOLUMETRIC),
            volumetric_accepted=st.checkbox("Required RT/UT completed and accepted"),
        )
        st.caption("Photos you analyse are sent to Google's Gemini API. Free-tier content may be "
                   "used to improve Google products. Do not upload confidential images without approval.")
    return job


def editor_rows(findings: list[Finding]) -> pd.DataFrame:
    columns = ["include", "type", "severity", "location", "measured_mm", "evidence",
               "confidence", "source", "box"]
    rows = [{"include": True, "type": f.type, "severity": f.severity, "location": f.location,
             "measured_mm": f.measured_mm, "evidence": f.evidence, "confidence": f.confidence,
             "source": f.source, "box": str(f.box_2d or "")} for f in findings]
    frame = pd.DataFrame(rows, columns=columns)
    return frame.astype({"measured_mm": "float64", "confidence": "float64"})


def from_editor(frame: pd.DataFrame) -> list[Finding]:
    findings = []
    for row in frame.to_dict("records"):
        row = {k: (None if pd.isna(v) else v) for k, v in row.items()}
        if row["include"] is False or not row["type"]:
            continue
        box = [int(n) for n in re.findall(r"-?\d+", row["box"] or "")]
        findings.append(Finding(
            id=len(findings) + 1, type=row["type"], severity=row["severity"] or "medium",
            location=row["location"] or "Not stated", evidence=row["evidence"] or "",
            confidence=int(row["confidence"] or 0), source=row["source"] or "Inspector",
            box_2d=box if len(box) == 4 else None, measured_mm=row["measured_mm"]))
    return findings


def analyse(key: str, jpeg: bytes, digest: str) -> None:
    with st.status("Senior Weld Inspection Engineer is examining the photo...") as status:
        try:
            result = InspectionResult.model_validate(
                cached_inspection(digest, agent.load_config()["model"], key, jpeg))
        except agent.AgentError as exc:
            status.update(label="Analysis failed", state="error")
            st.error(str(exc))
            return
        if not result.is_weld:
            status.update(label="Not a weld photo", state="error")
            st.warning(result.rejection_reason or "No weld was recognised in this image.")
            return
        status.update(label="Analysis complete", state="complete")
    st.session_state.result = result
    st.session_state.initial = editor_rows(
        [Finding(id=i, **d.model_dump()) for i, d in enumerate(result.findings, 1)])


def reset_case(digest: str) -> None:
    for name in ("result", "initial", "advisory", "advisory_for", "chat", "confirmed", "signed"):
        st.session_state.pop(name, None)
    st.session_state.digest = digest


require_password()
api_key = secret("GEMINI_API_KEY")
if model_override := secret("GEMINI_MODEL"):
    os.environ["GEMINI_MODEL"] = model_override
job = sidebar()

step_slot = st.container()
tab_inspect, tab_findings, tab_report, tab_ask = st.tabs(
    ["🔍 Inspection", "🧾 Findings", "📄 Report", "💬 Ask the Expert"])

checked = None
with tab_inspect:
    if not api_key:
        st.error("GEMINI_API_KEY is missing. Add it to .streamlit/secrets.toml or .env.")
    upload = st.file_uploader("Weld photo (JPG, PNG or WEBP, up to 8 MB)",
                              type=["jpg", "jpeg", "png", "webp"])
    if upload is None:
        if "digest" in st.session_state:
            reset_case("")
        ui.empty("📷", "Upload a sharp, well-lit close-up of the weld to begin.")
    else:
        raw = upload.getvalue()
        digest = hashlib.sha256(raw).hexdigest()
        if st.session_state.get("digest") != digest:
            reset_case(digest)
        try:
            checked = check_image(raw)
        except ImageRejected as exc:
            st.warning(str(exc))
        if checked:
            if st.button("Analyse weld", type="primary", disabled=not api_key):
                analyse(api_key, checked.jpeg, digest)

result = st.session_state.get("result")
findings: list[Finding] = []
evaluation = None
rule_set = rules.load_rules()
marked = None

with tab_findings:
    if not result or not checked:
        ui.empty("🧾", "No analysis yet. Upload a photo and select Analyse weld.")
    else:
        st.write(result.surface_summary)
        st.subheader("Inspector review")
        st.caption("Edit findings, untick false ones, add missed ones, and enter measurements in mm "
                   "taken with a gauge.")
        edited = st.data_editor(
            st.session_state.initial, num_rows="dynamic", hide_index=True, width="stretch",
            key=f"editor_{st.session_state.digest}",
            column_order=["include", "type", "severity", "location", "measured_mm", "evidence",
                          "confidence"],
            column_config={
                "include": st.column_config.CheckboxColumn("Include", default=True),
                "type": st.column_config.SelectboxColumn("Defect", options=list(DEFECT_TYPES),
                                                         required=True),
                "severity": st.column_config.SelectboxColumn("Severity", options=list(SEVERITIES),
                                                             default="medium"),
                "location": "Location",
                "measured_mm": st.column_config.NumberColumn("Measured (mm)", min_value=0.0),
                "evidence": "Evidence",
                "confidence": st.column_config.NumberColumn("Model estimate %", disabled=True),
            })
        findings = from_editor(edited)
        # Any change to the findings or weld data withdraws the confirmation and sign-off.
        reviewed = repr((findings, job.model_dump(exclude={"inspector"})))
        if st.session_state.get("reviewed") != reviewed:
            # Assign False (not pop) so the browser's checkbox is reset too.
            st.session_state.confirmed = False
            st.session_state.signed = False
            st.session_state.reviewed = reviewed
        confirmed = st.checkbox("I have visually examined the weld and reviewed these findings",
                                key="confirmed")
        evaluation = rules.evaluate(findings, job, rule_set, confirmed)
        marked = annotate(checked.jpeg, findings)

        ui.verdict_banner(evaluation.overall)
        for note in evaluation.notes:
            (st.error if note.startswith("HOLD") else st.info)(note)
        ui.cards([("Findings", str(len(findings))),
                  ("Critical / high", str(sum(f.severity in ("critical", "high") for f in findings))),
                  ("Rejectable", str(sum(i.verdict == "Rejectable" for i in evaluation.items))),
                  ("Awaiting action",
                   str(sum(i.verdict in ("Measurement required", "Pending verification")
                           for i in evaluation.items)))])
        left, right = st.columns(2)
        left.image(checked.jpeg, caption="Original", width="stretch")
        right.image(marked, caption="Annotated", width="stretch")
        if findings:
            st.plotly_chart(ui.defect_chart(findings), width="stretch")
        for finding, item in zip(findings, evaluation.items):
            ui.finding_card(finding, item.verdict, item.basis)
        if evaluation.nde:
            st.markdown("**NDE to consider**")
            for line in evaluation.nde:
                st.markdown(f"- {line}")

case = None
if evaluation:
    case = {
        "job": job.model_dump(exclude={"inspector", "welder_id"}),
        "findings": [f.model_dump(exclude={"box_2d"}) for f in findings],
        "evaluation": evaluation.model_dump(),
    }

signed = False
with tab_report:
    if not evaluation:
        ui.empty("📄", "The report is available after analysis.")
    else:
        fingerprint = hashlib.sha256(repr(case).encode()).hexdigest()
        current = st.session_state.get("advisory_for") == fingerprint
        advisory: Advisory | None = st.session_state.get("advisory") if current else None
        ui.verdict_banner(evaluation.overall)
        if st.button("Draft causes, repairs and NDE advice", type="primary", disabled=not api_key):
            with st.spinner("Drafting advisory..."):
                try:
                    advisory = agent.advise(api_key, case)
                    st.session_state.advisory = advisory
                    st.session_state.advisory_for = fingerprint
                except agent.AgentError as exc:
                    st.error(str(exc))
        if advisory:
            st.write(advisory.executive_summary)
        else:
            st.info("No advisory for the current findings. Draft it before downloading, "
                    "or download the report without it.")
        ready = bool(st.session_state.get("confirmed") and job.inspector.strip())
        if not ready:
            st.session_state.signed = False
        signed = st.checkbox("I sign off this report", key="signed", disabled=not ready,
                             help="Needs the inspector name and the review confirmation.")
        number = f"WI-{date.today():%Y%m%d}-{st.session_state.digest[:6].upper()}"
        data = ReportData(number, job, findings, evaluation, advisory, marked, signed and ready)
        suffix = "" if data.signed_off else "_DRAFT"
        first, second = st.columns(2)
        first.download_button("⬇ PDF report", to_pdf(data), f"{number}{suffix}.pdf",
                              "application/pdf", width="stretch")
        second.download_button(
            "⬇ Word report", to_docx(data), f"{number}{suffix}.docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            width="stretch")


@st.fragment
def chat(data: dict) -> None:
    history = st.session_state.setdefault("chat", [])
    log = st.container()
    with log:
        for message in history:
            with st.chat_message(message["role"]):
                st.markdown(message["content"])
    question = st.chat_input("Ask about these findings", max_chars=1000)
    if not question:
        return
    with log:
        with st.chat_message("user"):
            st.markdown(question)
        with st.chat_message("assistant"):
            try:
                with st.spinner("Thinking..."):
                    reply = agent.answer(api_key, question, data, history)
            except agent.AgentError as exc:
                st.error(str(exc))
                return
            reply = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", reply)  # block remote images
            st.markdown(reply)
        history += [{"role": "user", "content": question},
                    {"role": "assistant", "content": reply}]


with tab_ask:
    if not case or not api_key:
        ui.empty("💬", "Analyse a weld first, then ask about its defects.")
    else:
        chat({**case, "rules": rule_set})

step = 0 if checked is None else 1 if not result else 3 if signed else 2
with step_slot:
    ui.header(step)
