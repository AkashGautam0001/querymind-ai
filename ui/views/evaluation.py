from datetime import datetime

import streamlit as st

import api

_METRICS = {
    "faithfulness": "Faithfulness",
    "answer_relevancy": "Answer relevancy",
    "context_precision": "Context precision",
    "context_recall": "Context recall",
}
_METRIC_HELP = {
    "faithfulness": "Are the answer's claims backed by the retrieved sources?",
    "answer_relevancy": "Does the answer address the question that was asked?",
    "context_precision": "Were the retrieved chunks useful, with the best ones ranked first?",
    "context_recall": "Did retrieval find everything the expected answer needs?",
}
_SCORE_COLUMN = {
    label: st.column_config.ProgressColumn(
        label, help=_METRIC_HELP[key], min_value=0.0, max_value=1.0, format="%.2f"
    )
    for key, label in _METRICS.items()
}
_RUN_STATUS = {"pending": "⏳ Queued", "running": "⚙️ Running", "completed": "✅ Done", "failed": "❌ Failed"}

st.header("Evaluation")
st.caption(
    "Write test questions with the answer you expect, then run an evaluation. "
    "Claude scores each answer from 0 to 1 on four quality measures."
)

# Questions

try:
    questions = api.list_eval_questions()
    documents = api.list_documents(limit=100)["documents"]
except api.APIError as exc:
    st.error(str(exc), icon=":material/error:")
    st.stop()

doc_names = {d["id"]: d["filename"] for d in documents}
question_text = {q["id"]: q["question"] for q in questions}

st.subheader(f"Test questions ({len(questions)})")

with st.expander("Add a question", icon=":material/add:", expanded=not questions):
    with st.form("question_form", clear_on_submit=True):
        q = st.text_area("Question", placeholder="What is the refund period?")
        expected = st.text_area("Expected answer", placeholder="30 days from purchase, with a receipt.")
        doc_choice = st.selectbox(
            "Document (optional)",
            options=[None, *doc_names],
            format_func=lambda d: "All documents" if d is None else doc_names[d],
        )
        if st.form_submit_button("Save question", type="primary"):
            if len(q.strip()) < 5 or len(expected.strip()) < 5:
                st.warning("The question and expected answer need at least 5 characters each.")
            else:
                try:
                    api.create_eval_question(q.strip(), expected.strip(), doc_choice)
                    st.rerun()
                except api.APIError as exc:
                    st.error(str(exc), icon=":material/error:")

for question in questions:
    with st.container(border=True):
        text_col, delete_col = st.columns([12, 1], vertical_alignment="center")
        scope = doc_names.get(question["document_id"], "All documents")
        text_col.markdown(f"**{question['question']}**  \n{question['expected_answer']}")
        text_col.caption(f"Searches: {scope}")
        if delete_col.button("", icon=":material/delete:", key=f"del-{question['id']}", help="Delete"):
            try:
                api.delete_eval_question(question["id"])
                st.rerun()
            except api.APIError as exc:
                st.error(str(exc), icon=":material/error:")

# Runs

st.subheader("Runs")

if st.button(
    "Run evaluation",
    icon=":material/play_arrow:",
    type="primary",
    disabled=not questions,
    help=None if questions else "Add at least one question first.",
):
    try:
        api.start_eval_run()
        st.session_state.eval_in_progress = True
        st.toast("Evaluation started. It runs in the background.", icon=":material/hourglass_top:")
    except api.APIError as exc:
        st.error(str(exc), icon=":material/error:")

_poll = st.session_state.get("eval_in_progress", False)


@st.fragment(run_every=5 if _poll else None)
def _runs_section() -> None:
    try:
        runs = api.list_eval_runs()
    except api.APIError as exc:
        st.error(str(exc), icon=":material/error:")
        return

    in_progress = any(r["status"] in ("pending", "running") for r in runs)
    if in_progress != st.session_state.get("eval_in_progress", False):
        st.session_state.eval_in_progress = in_progress
        st.rerun()

    if not runs:
        st.caption("No runs yet.")
        return

    finished = [r for r in runs if r["status"] == "completed"]  # newest first
    if finished:
        latest = finished[0]
        previous = finished[1] if len(finished) > 1 else None
        st.caption("Latest completed run" + (" · change since the previous run" if previous else ""))
        for col, (key, label) in zip(st.columns(4), _METRICS.items(), strict=True):
            value = latest[f"mean_{key}"]
            prev = previous[f"mean_{key}"] if previous else None
            delta = f"{value - prev:+.2f}" if value is not None and prev is not None else None
            col.metric(
                label,
                "—" if value is None else f"{value:.2f}",
                delta=delta,
                help=_METRIC_HELP[key],
                border=True,
            )
        st.space("small")

    st.dataframe(
        [
            {
                "Started": datetime.fromisoformat(r["created_at"]),
                "Status": _RUN_STATUS.get(r["status"], r["status"]),
                "Questions": r["question_count"],
                **{label: r[f"mean_{key}"] for key, label in _METRICS.items()},
            }
            for r in runs
        ],
        hide_index=True,
        width="stretch",
        column_config={
            "Started": st.column_config.DatetimeColumn(format="D MMM YYYY, HH:mm"),
            **_SCORE_COLUMN,
        },
    )
    if in_progress:
        st.caption(":material/autorenew: Updating automatically while the run is in progress…")
    for r in runs:
        if r["status"] == "failed" and r.get("error_message"):
            st.error(f"Run failed: {r['error_message']}", icon=":material/error:")
            break

    if not finished:
        return

    st.subheader("Run details")
    run_id = st.selectbox(
        "Run",
        options=[r["id"] for r in finished],
        format_func=lambda rid: next(
            datetime.fromisoformat(r["created_at"]).strftime("%d %b %Y, %H:%M")
            for r in finished
            if r["id"] == rid
        ),
    )
    try:
        detail = api.get_eval_run(run_id)
    except api.APIError as exc:
        st.error(str(exc), icon=":material/error:")
        return

    for result in detail["results"]:
        title = question_text.get(result["question_id"], "(deleted question)")
        with st.expander(title):
            cols = st.columns(4)
            for col, (key, label) in zip(cols, _METRICS.items(), strict=True):
                col.metric(label, f"{result[key]:.2f}", help=_METRIC_HELP[key])
            st.markdown("**Generated answer**")
            st.markdown(result["generated_answer"])
            sources = result.get("retrieved_context") or []
            if sources:
                st.markdown("**Retrieved sources**")
                for i, src in enumerate(sources, 1):
                    page = f", p. {src['page']}" if src.get("page") else ""
                    st.caption(f"[{i}] {src.get('filename', '')}{page}")


_runs_section()
