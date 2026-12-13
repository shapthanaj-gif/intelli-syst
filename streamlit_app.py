import streamlit as st
import requests
import json

API = "http://127.0.0.1:8000"

st.set_page_config(
    page_title="AXIO Deep Research",
    page_icon="🔎",
    layout="wide"
)

st.title("AXIO Universal Deep Research")
st.caption("V9 | Autonomous Research Engine")

PHASES = [
    "Research Planning",
    "Live Web Search",
    "Web Crawling and Extraction",
    "Evidence Retrieval",
    "Evidence Verification",
    "Report Generation"
]

with st.sidebar:
    st.header("System Status")

    try:
        response = requests.get(
            f"{API}/health", timeout=5
        )
        response.raise_for_status()
        st.success("Backend connected")
    except requests.RequestException:
        st.error("Backend offline")

    st.info("Local FastAPI + Ollama")
    if st.button("Refresh active jobs"):
        st.rerun()
    try:
        active=requests.get(f"{API}/research",timeout=5)
        active.raise_for_status()
        for job in active.json().get("jobs",[]):
            jid=job["research_id"]
            st.caption(f"{job['status'].upper()}: {job['topic']}")
            if st.button("View job",key="view_"+jid):
                st.session_state.research_id=jid
                st.rerun()
            if job["status"] in ("queued","running") and st.button("Cancel job",key="cancel_"+jid):
                result=requests.post(f"{API}/research/{jid}/cancel",timeout=10)
                result.raise_for_status()
                st.rerun()
    except requests.RequestException as exc:
        st.caption(f"Active jobs unavailable: {exc}")

with st.form("research_form"):
    topic = st.text_area(
        "Enter research topic",
        placeholder="Residential property prices in Bringelly NSW Australia",
        height=100
    )

    depth = st.selectbox("Research depth", ["quick", "standard", "deep"], index=0)

    allow_partial = st.checkbox("Allow partial report with cited source excerpts and limitations", value=False)

    submit = st.form_submit_button(
        "Start Deep Research",
        type="primary",
        use_container_width=True
    )

if submit:
    if not topic.strip():
        st.warning("Please enter a research topic.")
    else:
        try:
            response = requests.post(
                f"{API}/research",
                json={"topic": topic.strip(), "research_depth": depth, "allow_partial_report": allow_partial},
                timeout=30
            )
            response.raise_for_status()

            data = response.json()
            st.session_state.research_id = data["research_id"]
        except Exception as e:
            st.error(str(e))

@st.fragment(run_every=3)
def monitor():
    rid = st.session_state.get("research_id")

    if not rid:
        return

    st.divider()
    st.subheader("Live Research Progress")
    st.code(rid)

    try:
        response = requests.get(
            f"{API}/research/{rid}",
            timeout=15
        )
        response.raise_for_status()
        data = response.json()

        status = data.get("status", "unknown")
        current = data.get("current_phase", 0)
        phases = data.get("phases", {})

        completed = sum(
            1 for p in phases.values()
            if p.get("status") in [
                "completed",
                "completed_with_warnings"
            ]
        )

        a, b, c = st.columns(3)

        a.metric("Status", status.upper())
        b.metric("Current Phase", f"{current}/6")
        c.metric("Completed", f"{completed}/6")

        st.progress(min(completed / 6, 1.0))
        if status=="queued":
            st.info("Waiting for a local execution slot. Check active jobs in the sidebar; cancel obsolete jobs if needed.")
        if status in ("cancelled","blocked"):
            st.warning("Research ended: "+status)

        for i, name in enumerate(PHASES, 1):
            info = phases.get(str(i), {})
            state = info.get("status", "pending")

            label = f"Phase {i}: {name}"

            if state == "completed":
                st.success(f"{label} - Completed")
            elif state == "completed_with_warnings":
                st.warning(f"{label} - Completed with warnings")
            elif state == "running":
                st.info(f"{label} - Running")
            elif state in ["failed", "insufficient"]:
                st.error(f"{label} - {state}")
            else:
                st.write(f"{label} - {state}")

        with st.expander("Research diagnostics"):
            st.json(data)

        if status == "failed":
            st.error("Research failed. Check backend logs.")

        if status in [
            "completed",
            "completed_with_warnings",
            "partial", "partially_completed",
            "insufficient"
        ]:
            result = requests.get(
                f"{API}/research/{rid}/results",
                timeout=30
            )

            if result.status_code == 200:
                output = result.json()

                st.divider()
                st.subheader("Research Results")

                report = (
                    output.get("report_markdown")
                    or output.get("markdown")
                    or output.get("report")
                ) if isinstance(output, dict) else None

                if isinstance(report, dict):
                    body = report.get("report", report)
                    if isinstance(body, dict) and "chapters" in body:
                        if report.get("report_status") == "partially_completed":
                            st.warning("Partial report: unresolved evidence requirements.")
                        from app.answer_view import consolidated_rows
                        st.subheader("Research answer — source comparison")
                        rows=consolidated_rows(output)
                        if not rows:
                            st.warning("No eligible cited observations were obtained. No factual answer can be verified.")
                        if rows:
                            st.dataframe(rows, column_config={"URL":st.column_config.LinkColumn("Source link")},use_container_width=True,hide_index=True)
                            st.caption("Different observations may use different definitions, periods or populations. No common value is inferred without supporting evidence.")
                        st.subheader("Answer")
                        from app.answer_view import answer_summary
                        for group in answer_summary(output):
                            st.markdown("**" + group[0]["Source"] + "**")
                            for row in group:
                                st.text(row["Observation"])
                                st.caption(row["Status"])
                            st.link_button("Open source", group[0]["URL"])
                        with st.expander("Evidence limitations"):
                            for chapter in body["chapters"]:
                                for section in chapter.get("sections", []):
                                    for limitation in section.get("limitations", []):
                                        st.text(limitation)
                        report = None
                    else:
                        report = report.get("markdown") or report.get("content")

                if isinstance(report, str):
                    st.markdown(report)

                    st.download_button(
                        "Download Report",
                        report,
                        file_name=f"{rid}.md"
                    )

                with st.expander("Which sources were used? — claim citations"):
                    from app.answer_view import claim_sources_view
                    ledger=claim_sources_view(output)
                    st.dataframe([{"Claim":c['text'],"Status":c['status'],"Sources":" | ".join(r['url'] for r in c['sources'])} for c in ledger['claims']],use_container_width=True)

                with st.expander("Complete Research JSON"):
                    st.json(output)

                st.download_button(
                    "Download JSON",
                    json.dumps(output, indent=2),
                    file_name=f"{rid}.json",
                    mime="application/json"
                )

            elif result.status_code == 409:
                st.info("Results not yet available.")
            else:
                st.error(f"Results API: {result.status_code}")

    except Exception as e:
        st.error(f"Monitoring error: {e}")

monitor()

