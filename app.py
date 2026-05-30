"""
app.py — Streamlit Frontend for the AI Code Debugging Assistant

Provides a polished, professional UI for submitting Python code to the
FastAPI backend and displaying severity-ranked review findings with
colour-coded badges, expandable cards, and syntax-highlighted fix
suggestions.
"""

from __future__ import annotations

import os

import requests
import streamlit as st

# ── page config ──────────────────────────────────────────────────────

st.set_page_config(
    page_title="AI Code Debugger",
    page_icon="🐛",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── custom CSS ───────────────────────────────────────────────────────

st.markdown(
    """
    <style>
    /* ── global ─────────────────────────────────────── */
    .block-container { max-width: 1100px; }

    /* ── severity badges ────────────────────────────── */
    .badge {
        display: inline-block;
        padding: 2px 10px;
        border-radius: 12px;
        font-size: 0.82rem;
        font-weight: 600;
        color: #fff;
        margin-right: 6px;
    }
    .badge-critical { background: #e74c3c; }
    .badge-warning  { background: #f39c12; }
    .badge-info     { background: #3498db; }

    /* ── summary cards ──────────────────────────────── */
    .summary-card {
        border-radius: 12px;
        padding: 18px 22px;
        text-align: center;
        color: #fff;
        font-weight: 700;
        font-size: 1.35rem;
    }
    .summary-card small {
        display: block;
        font-size: 0.82rem;
        font-weight: 400;
        opacity: 0.85;
        margin-top: 4px;
    }

    /* ── issue card ─────────────────────────────────── */
    .issue-card {
        border-left: 4px solid;
        padding: 12px 16px;
        margin-bottom: 8px;
        border-radius: 6px;
        background: rgba(255,255,255,0.03);
    }
    .issue-card.critical { border-color: #e74c3c; }
    .issue-card.warning  { border-color: #f39c12; }
    .issue-card.info     { border-color: #3498db; }
    </style>
    """,
    unsafe_allow_html=True,
)

# ── constants ────────────────────────────────────────────────────────

DEFAULT_API_URL = os.getenv("API_URL", "http://localhost:8000")

SEVERITY_COLOURS = {
    "Critical": "#e74c3c",
    "Warning": "#f39c12",
    "Info": "#3498db",
}

BADGE_CLASS = {
    "Critical": "badge-critical",
    "Warning": "badge-warning",
    "Info": "badge-info",
}


# ── sidebar ──────────────────────────────────────────────────────────

with st.sidebar:
    st.image(
        "https://img.icons8.com/fluency/96/bug.png",
        width=64,
    )
    st.title("⚙️ Settings")

    api_url = st.text_input("API URL", value=DEFAULT_API_URL)

    jwt_token = st.text_input(
        "JWT Token",
        type="password",
        help=(
            "Paste a valid Bearer token. You can generate one via "
            "`POST /token` on the API."
        ),
    )

    st.divider()
    st.caption(f"**Model:** Ollama (codellama)")
    st.caption("**Rate limit:** 10 req / min")

    if st.button("🗑️ Clear results"):
        for key in ("review_result", "last_code"):
            st.session_state.pop(key, None)
        st.rerun()

    st.divider()
    st.markdown(
        "**JWT Quick-Start**\n\n"
        "```bash\n"
        "curl -X POST http://localhost:8000/token \\\n"
        '  -H "Content-Type: application/json" \\\n'
        '  -d \'{"sub": "dev"}\'\n'
        "```"
    )


# ── main area ────────────────────────────────────────────────────────

st.title("🐛 AI Code Debugger")
st.markdown(
    "Paste your Python code below and click **Review My Code** to get an "
    "AI-powered code review with severity-ranked findings."
)

col_file, _ = st.columns([1, 2])
with col_file:
    filename = st.text_input("Filename", value="example.py")

code = st.text_area(
    "Python Code",
    height=350,
    placeholder="# Paste your Python code here …",
    key="code_input",
    help="Supports any valid (or broken) Python source.",
)


# ── review logic ─────────────────────────────────────────────────────

def _call_review(api: str, token: str, code: str, filename: str) -> dict:
    """POST to /review and return the JSON response."""
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    resp = requests.post(
        f"{api.rstrip('/')}/review",
        json={"code": code, "filename": filename},
        headers=headers,
        timeout=120,
    )
    if resp.status_code == 401:
        raise PermissionError("Authentication failed — check your JWT token.")
    if resp.status_code == 429:
        raise ConnectionError("Rate limit exceeded — please wait and try again.")
    resp.raise_for_status()
    return resp.json()


if st.button("🔍 Review My Code", type="primary", use_container_width=True):
    # ── validations ─────────────────────────────────────────────────
    if not code or not code.strip():
        st.error("⚠️ Please paste some Python code before reviewing.")
        st.stop()
    if not jwt_token:
        st.error("🔑 Enter a JWT token in the sidebar to authenticate.")
        st.stop()

    # ── call API ────────────────────────────────────────────────────
    with st.spinner("🔬 Analyzing your code …"):
        try:
            result = _call_review(api_url, jwt_token, code, filename)
            st.session_state["review_result"] = result
            st.session_state["last_code"] = code
        except PermissionError as exc:
            st.error(str(exc))
            st.stop()
        except ConnectionError as exc:
            st.warning(str(exc))
            st.stop()
        except requests.exceptions.ConnectionError:
            st.error(
                "🚫 Could not reach the API. Is the backend running at "
                f"`{api_url}`?"
            )
            st.stop()
        except Exception as exc:
            st.error(f"❌ Unexpected error: {exc}")
            st.stop()

# ── display results ──────────────────────────────────────────────────

result = st.session_state.get("review_result")

if result:
    st.divider()

    # ── summary bar ─────────────────────────────────────────────────
    total = result.get("total_issues", 0)
    sb = result.get("severity_breakdown", {})
    critical = sb.get("critical", 0)
    warning = sb.get("warning", 0)
    info = sb.get("info", 0)

    c1, c2, c3, c4 = st.columns(4)

    with c1:
        st.markdown(
            f'<div class="summary-card" style="background:#2c3e50;">'
            f"{total}<small>Total Issues</small></div>",
            unsafe_allow_html=True,
        )
    with c2:
        st.markdown(
            f'<div class="summary-card" style="background:#e74c3c;">'
            f"{critical}<small>Critical</small></div>",
            unsafe_allow_html=True,
        )
    with c3:
        st.markdown(
            f'<div class="summary-card" style="background:#f39c12;">'
            f"{warning}<small>Warning</small></div>",
            unsafe_allow_html=True,
        )
    with c4:
        st.markdown(
            f'<div class="summary-card" style="background:#3498db;">'
            f"{info}<small>Info</small></div>",
            unsafe_allow_html=True,
        )

    st.markdown("")

    # ── issue cards ─────────────────────────────────────────────────
    comments = result.get("comments", [])
    if not comments:
        st.success("🎉 No issues found — your code looks great!")
    else:
        for idx, c in enumerate(comments):
            severity = c.get("severity", "Info")
            badge_cls = BADGE_CLASS.get(severity, "badge-info")
            card_cls = severity.lower()
            line = c.get("line_number", "?")
            issue = c.get("issue", "Unnamed issue")
            explanation = c.get("explanation", "")
            fix = c.get("fix_suggestion", "")

            with st.expander(
                f"{'🔴' if severity == 'Critical' else '🟡' if severity == 'Warning' else '🔵'} "
                f"Line {line} — {issue}",
                expanded=(severity == "Critical"),
            ):
                st.markdown(
                    f'<span class="badge {badge_cls}">{severity}</span> '
                    f"**Line {line}**",
                    unsafe_allow_html=True,
                )
                st.markdown(explanation)

                if fix:
                    st.markdown("**💡 Suggested Fix**")
                    st.code(fix, language="python")

    st.divider()
    st.caption(
        f"Reviewed **{result.get('filename', '')}** · "
        f"{total} issue(s) · Model: GPT-4o"
    )
