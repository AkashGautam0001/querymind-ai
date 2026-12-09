from datetime import datetime

import streamlit as st

import api

STRATEGIES = {
    "parent_child": "Parent–child (recommended)",
    "fixed": "Fixed size",
    "semantic": "Semantic (slower, uses extra embeddings)",
}
_STRATEGY_SHORT = {"parent_child": "Parent–child", "fixed": "Fixed size", "semantic": "Semantic"}
_STATUS_LABEL = {
    "pending": "⏳ Waiting",
    "processing": "⚙️ Processing",
    "completed": "✅ Ready",
    "failed": "❌ Failed",
}


def _human_size(num_bytes: int | None) -> str:
    if not num_bytes:
        return "—"
    for unit in ("B", "KB", "MB"):
        if num_bytes < 1024:
            return f"{num_bytes:.0f} {unit}"
        num_bytes /= 1024
    return f"{num_bytes:.1f} GB"


def _show_result(result: dict, name: str) -> None:
    if result.get("duplicate"):
        st.info(
            f"**{name}** was already added (status: {result['status']}). "
            "Tick *Re-process if already added* to process it again.",
            icon=":material/content_copy:",
        )
    else:
        st.success(f"**{name}** added. Processing has started.", icon=":material/check:")
    if result["status"] in ("pending", "processing"):
        # Turn on live status updates now, before the table renders, so it
        # doesn't have to rerun the whole page (which would wipe this message).
        st.session_state.documents_in_progress = True


st.header("Documents")
st.caption("Add the files and web pages you want to ask questions about.")

upload_tab, url_tab = st.tabs(
    [":material/upload_file: Upload files", ":material/language: Add a web page"]
)

with upload_tab, st.form("upload_form", clear_on_submit=True):
    files = st.file_uploader(
        "PDF or Word files", type=["pdf", "docx"], accept_multiple_files=True
    )
    col1, col2 = st.columns(2)
    strategy = col1.selectbox("Chunking strategy", list(STRATEGIES), format_func=STRATEGIES.get)
    force = col2.checkbox("Re-process if already added", help="Ignore duplicate detection.")
    if st.form_submit_button("Upload", icon=":material/upload:", type="primary"):
        if not files:
            st.warning("Choose at least one file first.")
        for f in files or []:
            try:
                _show_result(api.upload_document(f.name, f.getvalue(), strategy, force), f.name)
            except api.APIError as exc:
                st.error(f"**{f.name}**: {exc}", icon=":material/error:")

with url_tab, st.form("url_form", clear_on_submit=True):
    url = st.text_input("Page URL", placeholder="https://example.com/article")
    col1, col2 = st.columns(2)
    url_strategy = col1.selectbox(
        "Chunking strategy", list(STRATEGIES), format_func=STRATEGIES.get, key="url_strategy"
    )
    url_force = col2.checkbox("Re-process if already added", key="url_force")
    if st.form_submit_button("Add page", icon=":material/add_link:", type="primary"):
        if not url.strip():
            st.warning("Enter a URL first.")
        else:
            try:
                _show_result(api.ingest_url(url.strip(), url_strategy, url_force), url.strip())
            except api.APIError as exc:
                st.error(str(exc), icon=":material/error:")

st.space("small")


def _document_table() -> bool:
    """Renders the summary and table; returns True while any document is
    still being processed."""
    try:
        data = api.list_documents(limit=100)
    except api.APIError as exc:
        st.error(str(exc), icon=":material/error:")
        return False

    docs = data["documents"]
    ready = [d for d in docs if d["status"] == "completed"]
    c1, c2, c3 = st.columns(3)
    c1.metric("Documents", data["total"], border=True)
    c2.metric("Ready to search", len(ready), border=True)
    c3.metric("Searchable chunks", f"{sum(d['chunk_count'] for d in ready):,}", border=True)

    st.subheader("Your documents")
    if not docs:
        st.caption("Nothing here yet. Upload a file or add a web page above.")
        return False

    rows = [
        {
            "Name": d["filename"],
            "Type": d["source_type"].upper(),
            "Status": _STATUS_LABEL.get(d["status"], d["status"]),
            "Chunks": d["chunk_count"],
            "Size": _human_size(d["file_size_bytes"]),
            "Chunking": _STRATEGY_SHORT.get(d["chunking_strategy"], d["chunking_strategy"]),
            "Added": datetime.fromisoformat(d["created_at"]),
        }
        for d in docs
    ]
    st.dataframe(
        rows,
        hide_index=True,
        width="stretch",
        column_config={"Added": st.column_config.DatetimeColumn(format="D MMM YYYY, HH:mm")},
    )
    if data["total"] > len(docs):
        st.caption(f"Showing the {len(docs)} most recent of {data['total']} documents.")

    for d in docs:
        if d["status"] == "failed" and d.get("error_message"):
            with st.expander(f"Why did {d['filename']} fail?", icon=":material/error:"):
                st.code(d["error_message"], language=None, wrap_lines=True)

    return any(d["status"] in ("pending", "processing") for d in docs)


# Poll every few seconds only while something is still processing, so the
# status updates on its own without hammering the API when idle.
_poll = st.session_state.get("documents_in_progress", False)


@st.fragment(run_every=3 if _poll else None)
def _live_table() -> None:
    in_progress = _document_table()
    if in_progress != st.session_state.get("documents_in_progress", False):
        st.session_state.documents_in_progress = in_progress
        st.rerun()  # switch polling on or off
    if in_progress:
        st.caption(":material/autorenew: Updating automatically while documents are processed…")


_live_table()
