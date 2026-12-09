import streamlit as st

import api

if "messages" not in st.session_state:
    st.session_state.messages = []  # [{"role", "content", "citations", "error"}]
    st.session_state.conversation_id = None


def _format_sources(citations: list[dict]) -> str:
    parts = []
    for c in citations:
        page = f", p. {c['page_number']}" if c.get("page_number") else ""
        parts.append(f"**[{c['index']}]** {c['filename']}{page}")
    return "  \n".join(parts)


def _render_extras(message: dict) -> None:
    if message.get("error"):
        st.error(message["error"], icon=":material/error:")
    if message.get("citations"):
        with st.expander(f"Sources ({len(message['citations'])})", icon=":material/link:"):
            st.markdown(_format_sources(message["citations"]))


def _load_completed_documents() -> list[dict]:
    try:
        docs = api.list_documents(limit=100)["documents"]
    except api.APIError:
        return []
    return [d for d in docs if d["status"] == "completed"]


# Header

title_col, button_col = st.columns([4, 1], vertical_alignment="bottom")
title_col.header("Chat")
if button_col.button("New chat", icon=":material/add:", width="stretch"):
    st.session_state.messages = []
    st.session_state.conversation_id = None
    st.rerun()

documents = _load_completed_documents()
doc_options = {None: "All documents", **{d["id"]: d["filename"] for d in documents}}
document_id = st.selectbox(
    "Search in",
    options=list(doc_options),
    format_func=doc_options.get,
    help="Limit answers to one document, or search everything you've uploaded.",
)

if not documents:
    st.info(
        "No processed documents yet. Upload one on the **Documents** page first.",
        icon=":material/info:",
    )

# Conversation

for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])
        _render_extras(message)

if prompt := st.chat_input("Ask a question about your documents"):
    # Sending a message while an answer is still streaming restarts this
    # script, which abandons the unfinished answer. Say so instead of
    # leaving the earlier question with no reply.
    if st.session_state.messages and st.session_state.messages[-1]["role"] == "user":
        note = {
            "role": "assistant",
            "content": "_No answer shown: this question was interrupted by the next one. "
            "Ask it again to see the answer._",
        }
        st.session_state.messages.append(note)
        with st.chat_message("assistant"):
            st.markdown(note["content"])
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        result: dict = {"citations": [], "error": None}
        status = st.empty()
        status.caption(
            ":material/hourglass_top: Searching your documents… "
            "(the very first question can take a few minutes while the AI models load)"
        )

        def _tokens():
            first_event = True
            for event, data in api.stream_chat(
                prompt,
                conversation_id=st.session_state.conversation_id,
                document_id=document_id,
            ):
                if first_event:
                    status.empty()
                    first_event = False
                if event == "token":
                    yield data["text"]
                elif event == "no_context":
                    yield data["message"]
                elif event == "citations":
                    result["citations"] = data["citations"]
                elif event == "error":
                    result["error"] = data["message"]
                elif event == "done":
                    st.session_state.conversation_id = data["conversation_id"]

        try:
            answer = st.write_stream(_tokens())
        except api.APIError as exc:
            answer, result["error"] = "", str(exc)
        status.empty()

        reply = {
            "role": "assistant",
            "content": answer if isinstance(answer, str) else "".join(map(str, answer)),
            "citations": result["citations"],
            "error": result["error"],
        }
        _render_extras(reply)
        st.session_state.messages.append(reply)
