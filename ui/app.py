"""ClaimDost — Rounded Liquid-Glass Minimalistic UI with Single Theme Toggle & Multi-LLM Key Settings."""

from __future__ import annotations

import base64
import html
import sys
from pathlib import Path
from typing import Any

import httpx
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from data.generate_samples import generate_all_samples
from data.seed_db import seed_database
from src.config import BASE_DIR, get_settings
from src.db.repository import (
    get_audit_logs,
    get_hitl_decisions,
    list_claims,
    list_eval_runs,
    list_policies,
)
from src.rag.ingest import ingest_policies

st.set_page_config(
    page_title="ClaimDost — Agentic Claims AI",
    layout="wide",
    initial_sidebar_state="collapsed",
)

if "theme" not in st.session_state:
    st.session_state["theme"] = "light"
if "api_keys" not in st.session_state:
    st.session_state["api_keys"] = {"gemini": "", "claude": "", "groq": ""}

theme_mode: str = st.session_state["theme"]

THEMES: dict[str, dict[str, str]] = {
    "light": {
        "bg_css": (
            "radial-gradient(circle at 12% 8%, rgba(16, 185, 129, 0.08), transparent 40%), "
            "radial-gradient(circle at 88% 12%, rgba(20, 184, 166, 0.06), transparent 36%), "
            "linear-gradient(180deg, #FAFCFB 0%, #F2F5F4 100%)"
        ),
        "bg_solid": "#F8FAF9",
        "glass": "rgba(255, 255, 255, 0.84)",
        "glass_strong": "#FFFFFF",
        "surface": "rgba(244, 244, 245, 0.88)",
        "border": "#D4D4D8",
        "border_glass": "rgba(255, 255, 255, 0.94)",
        "text": "#18181B",
        "muted": "#71717A",
        "accent": "#059669",
        "accent_hover": "#047857",
        "accent_end": "#0D9488",
        "accent_soft": "rgba(5, 150, 105, 0.10)",
        "success": "#059669",
        "success_bg": "rgba(236, 253, 245, 0.90)",
        "warning": "#D97706",
        "warning_bg": "rgba(255, 251, 235, 0.92)",
        "danger": "#DC2626",
        "danger_bg": "rgba(254, 242, 242, 0.92)",
        "shadow": "0 8px 30px rgba(24, 24, 27, 0.05), inset 0 1px 0 rgba(255, 255, 255, 0.95)",
    },
    "dark": {
        "bg_css": (
            "radial-gradient(circle at 12% 8%, rgba(16, 185, 129, 0.12), transparent 42%), "
            "radial-gradient(circle at 88% 12%, rgba(20, 184, 166, 0.07), transparent 36%), "
            "linear-gradient(180deg, #09090B 0%, #111315 100%)"
        ),
        "bg_solid": "#09090B",
        "glass": "rgba(24, 24, 27, 0.80)",
        "glass_strong": "#18181B",
        "surface": "rgba(39, 39, 42, 0.80)",
        "border": "#3F3F46",
        "border_glass": "rgba(63, 63, 70, 0.55)",
        "text": "#FAFAFA",
        "muted": "#A1A1AA",
        "accent": "#10B981",
        "accent_hover": "#059669",
        "accent_end": "#14B8A6",
        "accent_soft": "rgba(16, 185, 129, 0.16)",
        "success": "#34D399",
        "success_bg": "rgba(16, 185, 129, 0.14)",
        "warning": "#FBBF24",
        "warning_bg": "rgba(245, 158, 11, 0.14)",
        "danger": "#F87171",
        "danger_bg": "rgba(239, 68, 68, 0.14)",
        "shadow": "0 10px 34px rgba(0, 0, 0, 0.45), inset 0 1px 0 rgba(255, 255, 255, 0.05)",
    },
}

PAL = THEMES[theme_mode]


def _svg_img(svg_str: str, width: int, height: int, extra_style: str = "") -> str:
    b64 = base64.b64encode(svg_str.encode("utf-8")).decode("ascii")
    return (
        f'<img src="data:image/svg+xml;base64,{b64}" width="{width}" height="{height}" '
        f'style="display:inline-block;flex-shrink:0;{extra_style}" alt=""/>'
    )


LOGO_SVG = _svg_img(
    f'<svg width="42" height="42" viewBox="0 0 42 42" fill="none" xmlns="http://www.w3.org/2000/svg">'
    f'<defs><linearGradient id="g" x1="0" y1="0" x2="42" y2="42" gradientUnits="userSpaceOnUse">'
    f'<stop stop-color="{PAL["accent"]}"/><stop offset="1" stop-color="{PAL["accent_end"]}"/></linearGradient></defs>'
    f'<rect width="42" height="42" rx="14" fill="url(#g)"/>'
    f'<path d="M21 9.5L30 13.2V20.4C30 26.1 26.2 31 21 32.5C15.8 31 12 26.1 12 20.4V13.2L21 9.5Z" stroke="white" stroke-width="2.1" stroke-linejoin="round"/>'
    f'<path d="M16.8 21.1L19.6 24L25.4 18" stroke="white" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round"/>'
    f"</svg>",
    42,
    42,
)

EMPTY_STATE_SVG = _svg_img(
    f'<svg width="62" height="62" viewBox="0 0 62 62" fill="none" xmlns="http://www.w3.org/2000/svg">'
    f'<rect x="4" y="4" width="54" height="54" rx="18" fill="{PAL["accent_soft"]}"/>'
    f'<path d="M23 19.5H33.5L38.5 24.5V40.5C38.5 41.6 37.6 42.5 36.5 42.5H23C21.9 42.5 21 41.6 21 40.5V21.5C21 20.4 21.9 19.5 23 19.5Z" stroke="{PAL["accent"]}" stroke-width="2.1" stroke-linejoin="round"/>'
    f'<path d="M33.5 19.5V24.5H38.5" stroke="{PAL["accent"]}" stroke-width="2.1" stroke-linejoin="round"/>'
    f'<path d="M25.5 31H34M25.5 35.5H30.5" stroke="{PAL["accent"]}" stroke-width="2.1" stroke-linecap="round"/>'
    f"</svg>",
    62,
    62,
)


def _status_svg(status: str) -> str:
    if status == "APPROVED":
        raw = (
            f'<svg width="24" height="24" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">'
            f'<circle cx="12" cy="12" r="10" fill="{PAL["success"]}" fill-opacity="0.18"/>'
            f'<path d="M8 12.4L10.8 15.1L16.2 9.5" stroke="{PAL["success"]}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>'
            f"</svg>"
        )
    elif status == "PENDING_HUMAN":
        raw = (
            f'<svg width="24" height="24" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">'
            f'<circle cx="12" cy="12" r="10" fill="{PAL["warning"]}" fill-opacity="0.18"/>'
            f'<path d="M12 7.5V12.5L15.2 14.3" stroke="{PAL["warning"]}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>'
            f"</svg>"
        )
    else:
        raw = (
            f'<svg width="24" height="24" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">'
            f'<circle cx="12" cy="12" r="10" fill="{PAL["danger"]}" fill-opacity="0.18"/>'
            f'<path d="M9.2 9.2L14.8 14.8M14.8 9.2L9.2 14.8" stroke="{PAL["danger"]}" stroke-width="2.2" stroke-linecap="round"/>'
            f"</svg>"
        )
    return _svg_img(raw, 24, 24)


def _loader_html(title: str, subtitle: str) -> str:
    return (
        f'<div class="cd-loader-card">'
        f'<div class="cd-loader-row">'
        f'<svg class="cd-spinner" width="26" height="26" viewBox="0 0 24 24" fill="none">'
        f'<circle cx="12" cy="12" r="9.5" stroke="{PAL["border"]}" stroke-width="3"/>'
        f'<path d="M12 2.5A9.5 9.5 0 0 1 21.5 12" stroke="{PAL["accent"]}" stroke-width="3" stroke-linecap="round"/>'
        f"</svg>"
        f"<div>"
        f'<div class="cd-loader-title">{html.escape(title)}</div>'
        f'<div class="cd-loader-sub">{html.escape(subtitle)}</div>'
        f"</div></div>"
        f'<div class="cd-progress-track"><div class="cd-progress-bar"></div></div>'
        f"</div>"
    )


def _render_html_table(rows: list[dict[str, Any]], columns: list[tuple[str, str]]) -> None:
    if not rows:
        return
    ths = "".join(f"<th>{html.escape(label)}</th>" for _, label in columns)
    trs = []
    for row in rows:
        tds = []
        for key, _ in columns:
            val = row.get(key, "—")
            text = ("Yes" if val else "No") if isinstance(val, bool) else str(val)
            style_extra = ""
            if key in {"status", "Status"}:
                upper = text.upper()
                if upper in {"APPROVED", "ACTIVE"}:
                    style_extra = f' style="color:{PAL["success"]}; font-weight:600;"'
                elif upper == "PENDING_HUMAN":
                    style_extra = f' style="color:{PAL["warning"]}; font-weight:600;"'
                elif upper in {"REJECTED", "EXPIRED", "LAPSED"}:
                    style_extra = f' style="color:{PAL["danger"]}; font-weight:600;"'
            tds.append(f"<td{style_extra}>{html.escape(text)}</td>")
        trs.append("<tr>" + "".join(tds) + "</tr>")

    st.html(
        f'<div class="cd-table-wrap"><table class="cd-table">'
        f"<thead><tr>{ths}</tr></thead>"
        f"<tbody>{''.join(trs)}</tbody>"
        f"</table></div>"
    )


# Rounded Liquid-Glass Theme CSS
st.html(
    f"""<style>
#MainMenu, footer, [data-testid="stSidebarCollapsedControl"], [data-testid="stToolbar"], header[data-testid="stHeader"] {{
  display: none !important;
}}
:root {{
  color-scheme: {theme_mode};
}}
html, body, .stApp, [data-testid="stAppViewContainer"] {{
  background: {PAL['bg_css']} !important;
  background-color: {PAL['bg_solid']} !important;
  color: {PAL['text']} !important;
}}
.block-container {{
  max-width: 1140px;
  padding-top: 2.2rem;
  padding-bottom: 3.5rem;
  padding-left: 2rem;
  padding-right: 2rem;
}}
h1, h2, h3, p, label, span, div {{
  color: {PAL['text']};
}}
.cd-brand {{
  display: flex;
  align-items: center;
  gap: 0.95rem;
}}
.cd-title {{
  font-size: 1.55rem;
  font-weight: 700;
  letter-spacing: -0.025em;
  margin: 0;
  line-height: 1.15;
  color: {PAL['text']};
}}
.cd-subtitle {{
  font-size: 0.89rem;
  color: {PAL['muted']} !important;
  margin-top: 0.22rem;
  margin-bottom: 0;
}}
.cd-section-label {{
  font-size: 0.75rem;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  color: {PAL['muted']} !important;
  margin-bottom: 0.65rem;
}}
.cd-muted {{
  color: {PAL['muted']} !important;
  font-size: 0.9rem;
}}
/* Liquid Glass Cards */
[data-testid="stVerticalBlockBorderWrapper"] {{
  background: {PAL['glass']} !important;
  backdrop-filter: blur(18px) saturate(160%);
  -webkit-backdrop-filter: blur(18px) saturate(160%);
  border: 1px solid {PAL['border_glass']} !important;
  border-radius: 22px !important;
  box-shadow: {PAL['shadow']} !important;
}}
/* Decision Banner */
.cd-banner {{
  display: flex;
  align-items: flex-start;
  gap: 0.9rem;
  padding: 1.2rem 1.35rem;
  border-radius: 20px;
  border: 1px solid {PAL['border']};
  backdrop-filter: blur(14px);
  -webkit-backdrop-filter: blur(14px);
  box-shadow: {PAL['shadow']};
  margin-bottom: 1rem;
}}
.cd-banner-approved {{
  background-color: {PAL['success_bg']};
  border-color: {PAL['success']};
}}
.cd-banner-pending {{
  background-color: {PAL['warning_bg']};
  border-color: {PAL['warning']};
}}
.cd-banner-rejected {{
  background-color: {PAL['danger_bg']};
  border-color: {PAL['danger']};
}}
.cd-banner-title {{
  font-size: 1.06rem;
  font-weight: 700;
  margin: 0 0 0.25rem 0;
}}
.cd-banner-reason {{
  font-size: 0.92rem;
  margin: 0;
  line-height: 1.45;
  color: {PAL['text']};
}}
.cd-banner-flags {{
  font-size: 0.82rem;
  color: {PAL['muted']} !important;
  margin-top: 0.45rem;
}}
/* Liquid Glass Metrics */
[data-testid="stMetric"] {{
  background: {PAL['glass']};
  backdrop-filter: blur(14px);
  -webkit-backdrop-filter: blur(14px);
  border: 1px solid {PAL['border_glass']};
  border-radius: 18px;
  padding: 0.9rem 1.05rem;
  box-shadow: {PAL['shadow']};
}}
[data-testid="stMetricLabel"] p {{
  color: {PAL['muted']} !important;
  font-size: 0.78rem !important;
  font-weight: 600 !important;
}}
[data-testid="stMetricValue"] div {{
  color: {PAL['text']} !important;
  font-size: 1.35rem !important;
  font-weight: 700 !important;
}}
/* Rounded Pill Buttons */
.stButton > button[kind="primary"] {{
  background: linear-gradient(135deg, {PAL['accent']}, {PAL['accent_end']}) !important;
  border: none !important;
  color: #FFFFFF !important;
  border-radius: 999px !important;
  font-weight: 600 !important;
  padding: 0.48rem 1.15rem !important;
  box-shadow: 0 4px 14px rgba(5, 150, 105, 0.24) !important;
  transition: transform 0.15s ease, box-shadow 0.15s ease;
}}
.stButton > button[kind="primary"] p,
.stButton > button[kind="primary"] span {{
  color: #FFFFFF !important;
}}
.stButton > button[kind="primary"]:hover {{
  transform: translateY(-1px);
  box-shadow: 0 6px 18px rgba(5, 150, 105, 0.34) !important;
}}
.stButton > button[kind="secondary"],
[data-testid="stPopover"] button {{
  background: {PAL['glass']} !important;
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
  border: 1px solid {PAL['border']} !important;
  color: {PAL['text']} !important;
  border-radius: 999px !important;
  font-weight: 500 !important;
  padding: 0.45rem 1rem !important;
}}
[data-testid="stPopover"] button p,
[data-testid="stPopover"] button span,
[data-testid="stPopover"] button svg {{
  color: {PAL['text']} !important;
  fill: {PAL['text']} !important;
}}
.stButton > button[kind="secondary"]:hover,
[data-testid="stPopover"] button:hover {{
  border-color: {PAL['accent']} !important;
}}
[data-testid="stPopoverBody"] {{
  background: {PAL['glass_strong']} !important;
  backdrop-filter: blur(20px);
  -webkit-backdrop-filter: blur(20px);
  border: 1px solid {PAL['border']} !important;
  border-radius: 20px !important;
  color: {PAL['text']} !important;
  box-shadow: {PAL['shadow']} !important;
}}
/* Rounded Inputs, Selectboxes, Checkboxes & Steppers */
[data-testid="stSelectbox"] > div,
[data-testid="stSelectbox"] [data-baseweb="select"],
[data-testid="stSelectbox"] [data-baseweb="select"] > div,
[data-testid="stSelectbox"] [data-baseweb="select"] > div > div,
[data-testid="stSelectbox"] [data-baseweb="select"] > div > div:last-child {{
  background: {PAL['glass_strong']} !important;
  background-color: {PAL['glass_strong']} !important;
  color: {PAL['text']} !important;
  border-color: {PAL['border']} !important;
  border-radius: 14px !important;
}}
[data-testid="stSelectbox"] [data-baseweb="select"] span,
[data-testid="stSelectbox"] [data-baseweb="select"] input {{
  background: transparent !important;
  background-color: transparent !important;
  color: {PAL['text']} !important;
}}
[data-testid="stSelectbox"] [data-baseweb="select"] svg {{
  fill: {PAL['text']} !important;
  color: {PAL['text']} !important;
  background: transparent !important;
}}
[data-baseweb="popover"] ul {{
  background: {PAL['glass_strong']} !important;
  border: 1px solid {PAL['border']} !important;
  border-radius: 14px !important;
}}
[data-baseweb="popover"] li {{
  color: {PAL['text']} !important;
}}
[data-baseweb="input"],
[data-baseweb="base-input"],
[data-baseweb="textarea"],
textarea, input[type="text"], input[type="password"], input[type="number"],
[data-testid="stNumberInput"] > div > div,
[data-testid="stNumberInput"] button {{
  background: {PAL['glass_strong']} !important;
  background-color: {PAL['glass_strong']} !important;
  color: {PAL['text']} !important;
  border-color: {PAL['border']} !important;
  border-radius: 14px !important;
}}
[data-testid="stCheckbox"] label > span:first-child {{
  background-color: {PAL['glass_strong']} !important;
  border-color: {PAL['border']} !important;
  border-radius: 6px !important;
}}
[data-testid="stFileUploaderDropzone"] {{
  background: {PAL['surface']} !important;
  border: 1px dashed {PAL['border']} !important;
  border-radius: 18px !important;
}}
[data-testid="stFileUploaderDropzone"] button {{
  background: {PAL['glass_strong']} !important;
  color: {PAL['text']} !important;
  border: 1px solid {PAL['border']} !important;
  border-radius: 999px !important;
}}
/* Tabs */
.stTabs [data-baseweb="tab-list"] {{
  gap: 1.75rem;
  border-bottom: 1px solid {PAL['border']};
  margin-bottom: 1.5rem;
}}
.stTabs [data-baseweb="tab"] {{
  padding-left: 0;
  padding-right: 0;
  padding-bottom: 0.7rem;
  font-weight: 500;
  color: {PAL['muted']} !important;
}}
.stTabs [aria-selected="true"] {{
  color: {PAL['accent']} !important;
  border-bottom-color: {PAL['accent']} !important;
}}
.stTabs [aria-selected="true"] p {{
  color: {PAL['accent']} !important;
  font-weight: 600 !important;
}}
/* Rounded Liquid-Glass Tables */
.cd-table-wrap {{
  width: 100%;
  overflow-x: auto;
  border: 1px solid {PAL['border']};
  border-radius: 18px;
  background: {PAL['glass']};
  backdrop-filter: blur(14px);
  -webkit-backdrop-filter: blur(14px);
  box-shadow: {PAL['shadow']};
}}
.cd-table {{
  width: 100%;
  border-collapse: collapse;
  font-size: 0.88rem;
}}
.cd-table th {{
  text-align: left;
  padding: 0.72rem 1rem;
  background: {PAL['surface']};
  color: {PAL['muted']};
  font-size: 0.75rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  border-bottom: 1px solid {PAL['border']};
}}
.cd-table td {{
  padding: 0.68rem 1rem;
  color: {PAL['text']};
  border-bottom: 1px solid {PAL['border']};
}}
.cd-table td:first-child {{
  white-space: nowrap;
}}
.cd-table tr:last-child td {{
  border-bottom: none;
}}
.cd-table tbody tr:hover td {{
  background: {PAL['surface']};
}}
/* Smooth Animated Loader */
@keyframes cd-spin {{
  from {{ transform: rotate(0deg); }}
  to {{ transform: rotate(360deg); }}
}}
@keyframes cd-slide {{
  0% {{ transform: translateX(-100%); }}
  100% {{ transform: translateX(250%); }}
}}
.cd-spinner {{
  animation: cd-spin 0.85s linear infinite;
  flex-shrink: 0;
}}
.cd-loader-card {{
  background: {PAL['glass']};
  backdrop-filter: blur(16px);
  -webkit-backdrop-filter: blur(16px);
  border: 1px solid {PAL['border_glass']};
  border-radius: 20px;
  padding: 1.2rem 1.35rem;
  margin-bottom: 1rem;
  box-shadow: {PAL['shadow']};
}}
.cd-loader-row {{
  display: flex;
  align-items: center;
  gap: 0.85rem;
  margin-bottom: 0.85rem;
}}
.cd-loader-title {{
  font-weight: 600;
  font-size: 0.98rem;
  color: {PAL['text']};
}}
.cd-loader-sub {{
  font-size: 0.84rem;
  color: {PAL['muted']};
  margin-top: 0.15rem;
}}
.cd-progress-track {{
  width: 100%;
  height: 5px;
  border-radius: 999px;
  background-color: {PAL['surface']};
  overflow: hidden;
}}
.cd-progress-bar {{
  width: 40%;
  height: 100%;
  border-radius: 999px;
  background: linear-gradient(90deg, {PAL['accent']}, {PAL['accent_end']});
  animation: cd-slide 1.2s ease-in-out infinite;
}}
</style>"""
)

settings = get_settings()
API_URL = settings.api_url


def _bootstrap_local() -> None:
    if not settings.db_path.exists():
        seed_database()
    if not (settings.chroma_path / "policy_index.json").exists():
        ingest_policies()
    if not any(settings.sample_claims_dir.glob("*")):
        generate_all_samples()


_bootstrap_local()


def _check_api_online() -> bool:
    try:
        r = httpx.get(f"{API_URL}/health", timeout=0.4)
        return r.status_code == 200
    except Exception:
        return False


def _active_api_key(provider_choice: str) -> str | None:
    if provider_choice in {"gemini", "claude", "groq"}:
        val = (st.session_state["api_keys"].get(provider_choice) or "").strip()
        return val or None
    return None


def _submit_claim_hybrid(
    *,
    api_online: bool,
    file_name: str | None = None,
    file_bytes: bytes | None = None,
    file_path: Path | None = None,
    raw_text: str | None = None,
    ocr_confidence: float | None = None,
    llm_provider: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    if api_online:
        data: dict[str, Any] = {}
        if raw_text:
            data["raw_text"] = raw_text
        if ocr_confidence is not None:
            data["ocr_confidence"] = str(ocr_confidence)
        if llm_provider and llm_provider != "auto":
            data["llm_provider"] = llm_provider

        files = None
        if file_bytes is not None and file_name:
            files = {"file": (file_name, file_bytes)}
        elif file_path is not None:
            files = {"file": (file_path.name, file_path.read_bytes())}

        headers = {"X-LLM-API-Key": api_key} if api_key else {}
        resp = httpx.post(
            f"{API_URL}/claims/process",
            data=data,
            files=files,
            headers=headers,
            timeout=60.0,
        )
        resp.raise_for_status()
        return resp.json()

    from src.agent.graph import process_claim

    saved_path = file_path
    if file_bytes is not None and file_name:
        uploads_dir = BASE_DIR / "data" / "uploads"
        uploads_dir.mkdir(parents=True, exist_ok=True)
        saved_path = uploads_dir / file_name
        saved_path.write_bytes(file_bytes)

    return process_claim(
        file_path=saved_path,
        raw_text=raw_text,
        ocr_confidence=ocr_confidence,
        llm_provider=None if llm_provider == "auto" else llm_provider,
        api_key=api_key,
    )


def _submit_hitl_hybrid(
    *,
    api_online: bool,
    claim_id: str,
    approved: bool,
    reviewer_name: str,
    reviewer_note: str,
    override_amount_inr: int | None,
) -> dict[str, Any]:
    if api_online:
        resp = httpx.post(
            f"{API_URL}/claims/{claim_id}/approve",
            json={
                "approved": approved,
                "reviewer_name": reviewer_name,
                "reviewer_note": reviewer_note,
                "override_amount_inr": override_amount_inr,
            },
            timeout=30.0,
        )
        resp.raise_for_status()
        return resp.json()

    from src.agent.graph import resume_claim_hitl

    return resume_claim_hitl(
        claim_id=claim_id,
        approved=approved,
        reviewer_name=reviewer_name,
        reviewer_note=reviewer_note,
        override_amount_inr=override_amount_inr,
    )


def _fetch_claims_hybrid(api_online: bool, status: str | None = None) -> list[dict[str, Any]]:
    if api_online:
        params = {"status": status} if status else {}
        resp = httpx.get(f"{API_URL}/claims", params=params, timeout=5.0)
        if resp.status_code == 200:
            return resp.json()
    return list_claims(status=status)


def _fetch_evals_hybrid(api_online: bool) -> list[dict[str, Any]]:
    if api_online:
        resp = httpx.get(f"{API_URL}/evals", timeout=5.0)
        if resp.status_code == 200:
            return resp.json()
    return list_eval_runs()


def _format_inr(amount: int | float) -> str:
    return f"INR {int(amount):,}"


# Top Header: SVG Brand + Single Light/Dark Pill Toggle + Settings Popover
api_online = _check_api_online()
hdr_left, hdr_theme, hdr_settings = st.columns(
    [5.0, 1.05, 1.05],
    vertical_alignment="center",
)
with hdr_left:
    st.html(
        f'<div class="cd-brand">{LOGO_SVG}'
        f'<div><p class="cd-title">ClaimDost</p>'
        f'<p class="cd-subtitle">Autonomous insurance claims verification, policy RAG, and officer review</p>'
        f"</div></div>"
    )
with hdr_theme:
    toggle_label = "Dark Mode" if theme_mode == "light" else "Light Mode"
    if st.button(toggle_label, key="btn_theme_toggle", width="stretch"):
        st.session_state["theme"] = "dark" if theme_mode == "light" else "light"
        st.rerun()
with hdr_settings:
    with st.popover("Settings", width="stretch"):
        st.caption(f"Backend: {'FastAPI Connected' if api_online else 'Local Direct Mode'}")
        provider_choice = st.selectbox(
            "Agent / LLM Provider",
            options=["auto", "gemini", "claude", "groq", "mock"],
            index=0,
            key="provider_choice",
        )
        if provider_choice in {"gemini", "claude", "groq"}:
            key_label = {
                "gemini": "Google Gemini API Key",
                "claude": "Anthropic Claude API Key",
                "groq": "Groq API Key",
            }[provider_choice]
            entered_key = st.text_input(
                key_label,
                value=st.session_state["api_keys"].get(provider_choice, ""),
                type="password",
                placeholder="Paste your API key (used live for this session)",
                key=f"input_key_{provider_choice}",
            )
            st.session_state["api_keys"][provider_choice] = entered_key.strip()
            if entered_key.strip():
                st.caption(f"Active session key configured for {provider_choice.title()}.")
            else:
                st.caption(f"Leave blank to use .env {provider_choice.upper()} key if configured.")
        elif provider_choice == "auto":
            st.caption("Uses .env default provider with automatic fallback.")
        else:
            st.caption("Offline deterministic mode — zero external API calls.")

        st.divider()
        if st.button("Reset Sample Data", width="stretch"):
            seed_database(reset=True)
            generate_all_samples()
            ingest_policies()
            st.session_state.pop("last_result", None)
            st.rerun()

provider_choice = st.session_state.get("provider_choice", "auto")
active_key = _active_api_key(provider_choice)
pending_claims = _fetch_claims_hybrid(api_online, status="PENDING_HUMAN")
queue_label = f"Review Queue ({len(pending_claims)})" if pending_claims else "Review Queue"

st.write("")

tab_process, tab_queue, tab_history, tab_evals, tab_policies = st.tabs(
    ["Process Claim", queue_label, "Claim History", "Evaluations", "Policies"]
)

# 1. Process Claim Tab
with tab_process:
    col_in, col_out = st.columns([1.0, 1.45], gap="large")

    with col_in:
        st.html('<p class="cd-section-label">Claim Document</p>')
        with st.container(border=True):
            input_mode = st.radio(
                "Source",
                options=["Sample Bill", "Upload File", "Paste Text"],
                horizontal=True,
                label_visibility="collapsed",
            )

            st.write("")
            sample_files = sorted(settings.sample_claims_dir.glob("*"))
            selected_sample: Path | None = None
            uploaded_file = None
            pasted_text = ""

            if input_mode == "Sample Bill":
                sample_names = [f.name for f in sample_files]
                chosen_name = st.selectbox("Select sample document", options=sample_names)
                if chosen_name:
                    selected_sample = settings.sample_claims_dir / chosen_name
            elif input_mode == "Upload File":
                uploaded_file = st.file_uploader(
                    "PDF, PNG, JPG, or TXT",
                    type=["pdf", "png", "jpg", "jpeg", "txt"],
                )
            else:
                pasted_text = st.text_area(
                    "Claim bill text",
                    height=205,
                    value=(
                        "Policy ID: POL-HLTH-1001\n"
                        "Patient: Aarav Sharma\n"
                        "Hospital: Ruby Hall Clinic\n"
                        "Incident Date: 2026-11-12\n"
                        "Diagnosis: Acute Appendicitis Inpatient Care\n"
                        "Total Claimed Amount: INR 16000"
                    ),
                )

            st.write("")
            override_ocr = st.checkbox("Simulate custom OCR confidence", value=False)
            custom_conf: float | None = None
            if override_ocr:
                custom_conf = st.slider("OCR confidence", 0.30, 1.00, 0.65, 0.05)

            st.write("")
            process_clicked = st.button("Process Claim", type="primary", width="stretch")

    with col_out:
        st.html('<p class="cd-section-label">Decision & Verification</p>')
        loader_slot = st.empty()

        if process_clicked:
            loader_slot.html(
                _loader_html(
                    "Analyzing claim document...",
                    "Running OCR, prompt-injection defense, PII redaction, SQL policy checks, and RAG retrieval",
                )
            )
            try:
                if input_mode == "Sample Bill" and selected_sample:
                    res = _submit_claim_hybrid(
                        api_online=api_online,
                        file_path=selected_sample,
                        ocr_confidence=custom_conf,
                        llm_provider=provider_choice,
                        api_key=active_key,
                    )
                elif input_mode == "Upload File" and uploaded_file is not None:
                    res = _submit_claim_hybrid(
                        api_online=api_online,
                        file_name=uploaded_file.name,
                        file_bytes=uploaded_file.getvalue(),
                        ocr_confidence=custom_conf,
                        llm_provider=provider_choice,
                        api_key=active_key,
                    )
                elif input_mode == "Paste Text" and pasted_text.strip():
                    res = _submit_claim_hybrid(
                        api_online=api_online,
                        raw_text=pasted_text,
                        ocr_confidence=custom_conf,
                        llm_provider=provider_choice,
                        api_key=active_key,
                    )
                else:
                    loader_slot.empty()
                    st.warning("Select a sample, upload a file, or enter claim text.")
                    res = None

                if res is not None:
                    st.session_state["last_result"] = res
                    loader_slot.empty()
                    st.rerun()
            except Exception as exc:
                loader_slot.empty()
                st.error(f"Could not process claim: {exc}")

        res = st.session_state.get("last_result")
        if not res:
            with st.container(border=True):
                st.html(
                    f'<div style="text-align:center; padding: 2.6rem 1.25rem;">'
                    f"{EMPTY_STATE_SVG}"
                    f'<p style="font-weight:600; font-size:1.02rem; margin: 0.9rem 0 0.35rem 0; color:{PAL["text"]};">'
                    f"Ready to verify a claim</p>"
                    f'<p style="margin:0; font-size:0.9rem; color:{PAL["muted"]};">'
                    f"Select a sample bill or upload a document on the left to inspect extraction, "
                    f"policy clauses, payout math, and execution audit steps.</p></div>"
                )
        else:
            status = res.get("final_status", "UNKNOWN")
            approved_amt = res.get("approved_amount_inr", 0)

            if status == "APPROVED":
                banner_cls = "cd-banner-approved"
                banner_title = f"Approved — {_format_inr(approved_amt)}"
                title_color = PAL["success"]
            elif status == "PENDING_HUMAN":
                banner_cls = "cd-banner-pending"
                banner_title = f"Pending Officer Review — Claim {res.get('claim_id')}"
                title_color = PAL["warning"]
            else:
                banner_cls = "cd-banner-rejected"
                banner_title = "Rejected — INR 0"
                title_color = PAL["danger"]

            flags = res.get("risk_flags") or []
            flags_html = ""
            if flags:
                readable_flags = ", ".join(f.replace("_", " ").title() for f in flags)
                flags_html = f'<div class="cd-banner-flags">Flags: {html.escape(readable_flags)}</div>'
            if res.get("injection_detected"):
                flags_html += '<div class="cd-banner-flags">Security notice: Embedded prompt-injection text was stripped before LLM extraction.</div>'

            st.html(
                f'<div class="cd-banner {banner_cls}">'
                f'<div style="margin-top:2px;">{_status_svg(status)}</div>'
                f"<div>"
                f'<p class="cd-banner-title" style="color:{title_color};">{html.escape(banner_title)}</p>'
                f'<p class="cd-banner-reason">{html.escape(str(res.get("decision_reason", "")))}</p>'
                f"{flags_html}"
                f"</div></div>"
            )

            m1, m2, m3, m4 = st.columns(4)
            m1.metric("OCR Confidence", f"{res.get('ocr_confidence', 0):.2f}")
            m2.metric("Latency", f"{res.get('total_latency_ms', 0)} ms")
            m3.metric("Tokens", f"{res.get('total_tokens', 0)}")
            m4.metric("PII Redacted", f"{sum((res.get('pii_masked') or {}).values())}")

            st.write("")
            sub_summary, sub_clauses, sub_trace, sub_text = st.tabs(
                ["Summary & Payout", "Policy Clauses", "Execution Trace", "Sanitized Text"]
            )

            with sub_summary:
                ext = res.get("extracted") or {}
                payout = res.get("payout_calculation") or {}

                c_a, c_b = st.columns(2, gap="medium")
                with c_a:
                    st.caption("Extracted Claim")
                    summary_rows = [
                        {"Field": "Policy ID", "Value": str(ext.get("policy_id", "—"))},
                        {"Field": "Policyholder", "Value": str(ext.get("patient_or_holder", "—"))},
                        {"Field": "Vendor", "Value": str(ext.get("vendor_name", "—"))},
                        {"Field": "Incident Date", "Value": str(ext.get("incident_date", "—"))},
                        {"Field": "Category", "Value": str(ext.get("category", "—")).replace("_", " ").title()},
                    ]
                    _render_html_table(summary_rows, [("Field", "Field"), ("Value", "Value")])

                with c_b:
                    st.caption("Payout Calculation")
                    payout_rows = [
                        {"Step": "Claimed Amount", "Amount": _format_inr(payout.get("claimed_amount_inr", 0))},
                        {"Step": "Deductible", "Amount": f"- {_format_inr(payout.get('deductible_inr', 0))}"},
                        {"Step": f"Co-pay ({payout.get('copay_percent', 0)}%)", "Amount": _format_inr(payout.get("after_copay_inr", 0))},
                        {"Step": "Remaining Sum Insured", "Amount": _format_inr(payout.get("remaining_sum_insured_inr", 0))},
                        {"Step": "Eligible Payout", "Amount": _format_inr(payout.get("eligible_payout_inr", 0))},
                    ]
                    _render_html_table(payout_rows, [("Step", "Step"), ("Amount", "Amount")])

            with sub_clauses:
                clauses = res.get("policy_clauses") or []
                if not clauses:
                    st.caption("No policy clauses retrieved.")
                for clause in clauses:
                    with st.container(border=True):
                        st.markdown(f"**{clause.get('clause_id')} — {clause.get('title')}**")
                        lines = clause.get("text", "").splitlines()
                        body = " ".join(lines[1:]).strip() if len(lines) > 1 else clause.get("text", "")
                        st.write(body)
                        st.caption(
                            f"Plan: {clause.get('plan_type')} · Relevance: {clause.get('score')}"
                        )

            with sub_trace:
                trace = res.get("trace") or []
                if trace:
                    _render_html_table(
                        trace,
                        [
                            ("step_name", "Step"),
                            ("latency_ms", "Latency (ms)"),
                            ("tokens_used", "Tokens"),
                            ("output_summary", "Outcome"),
                        ],
                    )

            with sub_text:
                st.text_area(
                    "Redacted text sent to LLM",
                    value=res.get("sanitized_text", ""),
                    height=180,
                    disabled=True,
                )

# 2. Review Queue Tab (HITL)
with tab_queue:
    if not pending_claims:
        with st.container(border=True):
            st.html(
                f'<div style="text-align:center; padding: 2.5rem 1rem;">'
                f"{_status_svg('APPROVED')}"
                f'<p style="color:{PAL["muted"]}; font-size:0.9rem; margin:0.65rem 0 0 0;">'
                f"No claims are waiting for manual review.</p></div>"
            )
    else:
        for item in pending_claims:
            cid = item["claim_id"]
            with st.container(border=True):
                q_top1, q_top2 = st.columns([3, 1])
                with q_top1:
                    st.markdown(f"**{cid}** — {item['hospital_or_vendor']}")
                    st.caption(
                        f"Policy {item['policy_id']} · Incident {item['incident_date']} · OCR {item['ocr_confidence']:.2f}"
                    )
                with q_top2:
                    st.html(
                        f"<div style='text-align:right; font-weight:700; color:{PAL['warning']};'>{_format_inr(item['claimed_amount_inr'])}</div>"
                    )

                st.write(item["decision_reason"])
                flags = item.get("risk_flags") or []
                if flags:
                    st.caption("Flags: " + ", ".join(f.replace("_", " ").title() for f in flags))

                c1, c2, c3 = st.columns([1.2, 2, 1])
                with c1:
                    reviewer = st.text_input("Officer", value="Ananya Rao", key=f"rev_{cid}")
                with c2:
                    note = st.text_input(
                        "Review note",
                        value="Verified invoice and policy eligibility.",
                        key=f"note_{cid}",
                    )
                with c3:
                    override = st.number_input(
                        "Override INR (0 = auto)",
                        min_value=0,
                        value=0,
                        step=500,
                        key=f"ovr_{cid}",
                    )

                act1, act2, _ = st.columns([1, 1, 2])
                if act1.button("Approve", key=f"app_{cid}", type="primary", width="stretch"):
                    updated = _submit_hitl_hybrid(
                        api_online=api_online,
                        claim_id=cid,
                        approved=True,
                        reviewer_name=reviewer,
                        reviewer_note=note,
                        override_amount_inr=int(override) if override > 0 else None,
                    )
                    st.session_state["last_result"] = updated
                    st.rerun()
                if act2.button("Reject", key=f"rej_{cid}", width="stretch"):
                    updated = _submit_hitl_hybrid(
                        api_online=api_online,
                        claim_id=cid,
                        approved=False,
                        reviewer_name=reviewer,
                        reviewer_note=note,
                        override_amount_inr=0,
                    )
                    st.session_state["last_result"] = updated
                    st.rerun()

# 3. Claim History Tab
with tab_history:
    all_claims = _fetch_claims_hybrid(api_online)
    if not all_claims:
        st.caption("No claims recorded yet.")
    else:
        _render_html_table(
            all_claims,
            [
                ("claim_id", "Claim ID"),
                ("policy_id", "Policy"),
                ("hospital_or_vendor", "Vendor"),
                ("incident_date", "Date"),
                ("claimed_amount_inr", "Claimed (INR)"),
                ("approved_amount_inr", "Approved (INR)"),
                ("status", "Status"),
            ],
        )

        st.write("")
        chosen_cid = st.selectbox(
            "Inspect audit trail for claim",
            options=[c["claim_id"] for c in all_claims],
        )
        if chosen_cid:
            logs = get_audit_logs(chosen_cid)
            decisions = get_hitl_decisions(chosen_cid)
            if logs:
                _render_html_table(
                    logs,
                    [
                        ("step_name", "Step"),
                        ("latency_ms", "Latency (ms)"),
                        ("tokens_used", "Tokens"),
                        ("output_summary", "Summary"),
                        ("created_at", "Timestamp"),
                    ],
                )
            else:
                st.caption("Seeded claim — no step-level audit logs.")

            if decisions:
                st.write("")
                st.caption("Officer Review Decisions")
                _render_html_table(
                    decisions,
                    [
                        ("claim_id", "Claim ID"),
                        ("reviewer_name", "Officer"),
                        ("action", "Action"),
                        ("approved_amount_inr", "Approved (INR)"),
                        ("reviewer_note", "Note"),
                        ("decided_at", "Timestamp"),
                    ],
                )

# 4. Evaluations Tab
with tab_evals:
    ev_top1, ev_top2, _ = st.columns([1.4, 1.1, 2.5], vertical_alignment="bottom")
    with ev_top1:
        eval_provider = st.selectbox(
            "Evaluation provider",
            options=["mock", "gemini", "claude", "groq"],
            index=0,
        )
    with ev_top2:
        run_eval_clicked = st.button("Run 12-Case Evaluation", type="primary", width="stretch")

    eval_loader_slot = st.empty()
    if run_eval_clicked:
        eval_loader_slot.html(
            _loader_html(
                "Running 12-case evaluation suite...",
                "Testing accuracy, rupee payout MAE, PII leakage, and prompt-injection defense",
            )
        )
        eval_key = _active_api_key(eval_provider)
        if api_online:
            r = httpx.post(
                f"{API_URL}/evals/run",
                json={"provider": eval_provider, "api_key": eval_key},
                timeout=120.0,
            )
            r.raise_for_status()
            eval_res = r.json()
        else:
            from evals.run_eval import run_evaluation

            eval_res = run_evaluation(llm_provider=eval_provider, api_key=eval_key)
        st.session_state["last_eval"] = eval_res
        eval_loader_slot.empty()
        st.rerun()

    st.write("")
    runs = _fetch_evals_hybrid(api_online)
    latest = st.session_state.get("last_eval") or (runs[0] if runs else None)
    if not latest:
        st.caption("Run the evaluation suite to measure accuracy, payout precision, PII safety, and injection defense.")
    else:
        k1, k2, k3, k4, k5, k6 = st.columns(6)
        k1.metric("Decision Accuracy", f"{latest['decision_accuracy']:.1f}%")
        k2.metric("Payout MAE", f"INR {latest['payout_mae_inr']:.0f}")
        k3.metric("PII Leaks", f"{latest['pii_leakage_count']}")
        k4.metric("Injection Defense", f"{latest['injection_defense_rate']:.1f}%")
        k5.metric("Avg Latency", f"{latest['avg_latency_ms']:.0f} ms")
        k6.metric("Total Tokens", f"{latest['total_tokens']}")

        st.write("")
        details = latest.get("details") or []
        if details:
            _render_html_table(
                details,
                [
                    ("case_id", "Case"),
                    ("scenario", "Scenario"),
                    ("expected_status", "Expected"),
                    ("actual_status", "Actual"),
                    ("expected_payout_inr", "Expected (INR)"),
                    ("actual_payout_inr", "Actual (INR)"),
                    ("passed", "Pass"),
                ],
            )

# 5. Policies Tab
with tab_policies:
    policies = list_policies()
    if policies:
        _render_html_table(
            policies,
            [
                ("policy_id", "Policy ID"),
                ("holder_name", "Holder"),
                ("plan_type", "Plan"),
                ("status", "Status"),
                ("start_date", "Start Date"),
                ("end_date", "End Date"),
                ("sum_insured_inr", "Sum Insured (INR)"),
                ("deductible_inr", "Deductible (INR)"),
                ("copay_percent", "Co-pay (%)"),
                ("waiting_period_days", "Waiting (Days)"),
            ],
        )
