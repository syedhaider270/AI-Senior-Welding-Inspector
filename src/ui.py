"""Styling and small HTML components. All dynamic text is escaped."""
from collections import Counter
from html import escape

import plotly.graph_objects as go
import streamlit as st

from .annotate import COLOURS
from .schemas import SEVERITIES, Finding, label

VERDICT_STYLE = {
    "Acceptable (visual)": ("#30A46C", "✔"),
    "Rejectable": ("#E5484D", "✖"),
    "Measurement required": ("#F5A524", "📏"),
    "NDE required": ("#8E7CFF", "🔬"),
    "Pending verification": ("#8A9BB5", "⏳"),
}

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Barlow+Condensed:wght@600;700&family=Inter:wght@400;500;600&display=swap');
html, body, .stApp, p, label, input, textarea { font-family: 'Inter', sans-serif; }
.stApp { background: radial-gradient(1200px 500px at 85% -10%, #1d3358 0%, #0B1220 60%); }
[data-testid="stSidebar"] { border-right: 1px solid #22314f; }
.hero { border:1px solid #27395d; border-left:6px solid #F5A524; border-radius:14px; padding:22px 26px;
        background:linear-gradient(110deg,#132240,#0f1a30 70%,#2a2016); margin-bottom:16px; }
.hero .title { font-family:'Barlow Condensed','Inter',sans-serif; font-weight:700; font-size:2.6rem; color:#F4F7FB; }
.hero .title span { color:#F5A524; }
.hero p { margin:4px 0 0; color:#A9B8D1; }
.steps { display:flex; flex-wrap:wrap; gap:8px; margin-bottom:14px; }
.step { flex:1 1 130px; padding:9px 12px; border-radius:10px; border:1px solid #27395d; color:#8A9BB5;
        font-weight:600; font-size:.9rem; }
.step.done { border-color:#30A46C; color:#7FD9AE; }
.step.now { border-color:#F5A524; color:#0B1220; background:#F5A524; }
.cards { display:flex; flex-wrap:wrap; gap:12px; margin:8px 0 16px; }
.card { flex:1 1 150px; background:#121D33; border:1px solid #27395d; border-radius:12px; padding:14px 16px; }
.card small { color:#8A9BB5; text-transform:uppercase; letter-spacing:.06em; }
.card b { display:block; font-family:'Barlow Condensed',sans-serif; font-size:1.9rem; color:#F4F7FB; }
.badge { display:inline-block; padding:2px 10px; border-radius:999px; font-size:.78rem; font-weight:600;
         color:#0B1220; margin-right:6px; }
.finding { background:#121D33; border:1px solid #27395d; border-radius:12px; padding:12px 16px; margin-bottom:10px; }
.verdict { border-radius:12px; padding:14px 18px; border:2px solid; font-size:1.25rem; font-weight:600; margin-bottom:10px; }
.empty { text-align:center; padding:48px 16px; border:1px dashed #34496f; border-radius:14px; color:#A9B8D1; }
.stButton button, .stDownloadButton button { border-radius:10px; font-weight:600; }
</style>
"""


def header(step: int) -> None:
    st.markdown(CSS, unsafe_allow_html=True)
    st.markdown('<div class="hero"><div class="title">WeldInspect <span>AI</span></div>'
                "<p>Visual weld screening with inspector review and ASME-referenced reporting</p></div>",
                unsafe_allow_html=True)
    names = ["Upload", "Analyse", "Review", "Report"]
    cells = "".join(
        f'<div class="step {"done" if i < step else "now" if i == step else ""}">'
        f'{"✓" if i < step else i + 1} · {name}</div>' for i, name in enumerate(names))
    st.markdown(f'<div class="steps">{cells}</div>', unsafe_allow_html=True)


def empty(icon: str, text: str) -> None:
    st.markdown(f'<div class="empty"><div style="font-size:2.2rem">{icon}</div>{escape(text)}</div>',
                unsafe_allow_html=True)


def cards(values: list[tuple[str, str]]) -> None:
    body = "".join(f'<div class="card"><small>{escape(k)}</small><b>{escape(v)}</b></div>'
                   for k, v in values)
    st.markdown(f'<div class="cards">{body}</div>', unsafe_allow_html=True)


def verdict_banner(verdict: str) -> None:
    colour, icon = VERDICT_STYLE[verdict]
    st.markdown(f'<div class="verdict" style="border-color:{colour};color:{colour}">'
                f"{icon} {escape(verdict)}</div>", unsafe_allow_html=True)


def finding_card(finding: Finding, verdict: str, basis: str) -> None:
    colour, icon = VERDICT_STYLE[verdict]
    confidence = (f"Model estimate {finding.confidence}%" if finding.source == "AI"
                  else "Added by inspector")
    st.markdown(
        f'<div class="finding"><span class="badge" style="background:{COLOURS[finding.severity]}">'
        f"{finding.severity.upper()}</span><b>{finding.id}. {escape(label(finding.type))}</b>"
        f" · {escape(finding.location)}<br><span style='color:#A9B8D1'>{escape(finding.evidence)}"
        f"</span><br><span style='color:{colour}'>{icon} {escape(verdict)}</span>: {escape(basis)}"
        f" · <small>{confidence}</small></div>", unsafe_allow_html=True)


def defect_chart(findings: list[Finding]) -> go.Figure:
    counts = Counter((f.type, f.severity) for f in findings)
    types = sorted({f.type for f in findings})
    figure = go.Figure([
        go.Bar(name=s.capitalize(), y=[label(t) for t in types], orientation="h",
               x=[counts[(t, s)] for t in types], marker_color=COLOURS[s])
        for s in SEVERITIES])
    figure.update_layout(
        barmode="stack", height=max(240, 46 * len(types) + 110), margin=dict(l=8, r=8, t=30, b=8),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#D8E1F0"), legend=dict(orientation="h", y=1.15),
        xaxis=dict(dtick=1, gridcolor="#22314f", title="Count"))
    return figure
