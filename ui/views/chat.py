import streamlit as st

import api

USER_AVATAR = ":material/person:"
ASSISTANT_AVATAR = ":material/auto_awesome:"
SUGGESTIONS = [
    "Summarize the key points",
    "What are the main recommendations?",
    "List the practical next steps it suggests",
    "What topics does it cover?",
]
_INTERRUPTED = (
    "_No answer shown: this question was interrupted by the next one. "
    "Ask it again to see the answer._"
)

if "messages" not in st.session_state:
    st.session_state.messages = []  # [{"role", "content", "citations", "error"}]
    st.session_state.conversation_id = None


def _short(name: str, limit: int = 38) -> str:
    return name if len(name) <= limit else name[: limit - 1] + "…"


def _render_extras(message: dict) -> None:
    if message.get("error"):
        st.error(message["error"], icon=":material/error:")
    citations = message.get("citations") or []
    if citations:
        badges = []
        for c in citations:
            page = f" · p. {c['page_number']}" if c.get("page_number") else ""
            # Square brackets would break the badge syntax, so no [n] here.
            label = f"{c['index']} · {_short(c['filename'])}{page}"
            badges.append(f":violet-badge[:material/description: {label}]")
        st.markdown(" ".join(badges), help="Sources used for this answer")


def _load_completed_documents() -> list[dict]:
    try:
        docs = api.list_documents(limit=100)["documents"]
    except api.APIError:
        return []
    return [d for d in docs if d["status"] == "completed"]


def _queue_suggestion() -> None:
    # Runs before the next script run: move the clicked suggestion into the
    # prompt queue and reset the pills so the same one can be clicked again.
    choice = st.session_state.get("suggestion")
    if choice:
        st.session_state.pending_prompt = choice
    st.session_state.suggestion = None


# Top bar

documents = _load_completed_documents()
doc_options = {None: "All documents", **{d["id"]: d["filename"] for d in documents}}

scope_col, new_col = st.columns([5, 1], vertical_alignment="bottom")
document_id = scope_col.selectbox(
    "Search in",
    options=list(doc_options),
    format_func=lambda d: ("📚 " if d is None else "📄 ") + doc_options[d],
    help="Limit answers to one document, or search everything you've uploaded.",
)
if new_col.button("New chat", icon=":material/add_comment:", width="stretch"):
    st.session_state.messages = []
    st.session_state.conversation_id = None
    st.rerun()

# Empty state

if not st.session_state.messages:
    st.space("large")
    with st.container(horizontal_alignment="center"):
        st.markdown(
            "<h1 style='text-align:center;margin-bottom:0'>What would you like to know?</h1>",
            unsafe_allow_html=True,
        )
        if documents:
            count = len(documents)
            st.markdown(
                f"<p style='text-align:center;opacity:.65;margin-top:.4rem'>"
                f"Ask anything about your {count} document{'s' if count != 1 else ''}. "
                f"Every answer cites its sources.</p>",
                unsafe_allow_html=True,
            )
            st.space("small")
            st.pills(
                "Try asking",
                SUGGESTIONS,
                key="suggestion",
                on_change=_queue_suggestion,
                label_visibility="collapsed",
                width="content",
            )
        else:
            st.markdown(
                "<p style='text-align:center;opacity:.65;margin-top:.4rem'>"
                "Upload a PDF, Word file or web page on the <b>Documents</b> page to get started.</p>",
                unsafe_allow_html=True,
            )
            st.space("small")
            st.page_link(
                "views/documents.py", label="Add documents", icon=":material/upload_file:"
            )

# Conversation

for message in st.session_state.messages:
    avatar = USER_AVATAR if message["role"] == "user" else ASSISTANT_AVATAR
    with st.chat_message(message["role"], avatar=avatar):
        st.markdown(message["content"])
        _render_extras(message)

typed = st.chat_input("Ask a question about your documents", disabled=not documents)
prompt = typed or st.session_state.pop("pending_prompt", None)

if prompt:
    # Sending a message while an answer is still streaming restarts this
    # script, which abandons the unfinished answer. Say so instead of
    # leaving the earlier question with no reply.
    if st.session_state.messages and st.session_state.messages[-1]["role"] == "user":
        st.session_state.messages.append({"role": "assistant", "content": _INTERRUPTED})
        with st.chat_message("assistant", avatar=ASSISTANT_AVATAR):
            st.markdown(_INTERRUPTED)

    st.session_state.messages.append({"role": "user", "content": prompt})
    if typed is None:
        # A suggestion was clicked: the empty state above was already drawn,
        # so rerun to clear it before showing the conversation.
        st.session_state.pending_answer = True
        st.rerun()
    with st.chat_message("user", avatar=USER_AVATAR):
        st.markdown(prompt)

if prompt or st.session_state.pop("pending_answer", False):
    question = st.session_state.messages[-1]["content"]
    with st.chat_message("assistant", avatar=ASSISTANT_AVATAR):
        result: dict = {"citations": [], "error": None}
        status = st.empty()
        status.caption(
            ":material/hourglass_top: Searching your documents… "
            "(the very first question can take a few minutes while the AI models load)"
        )

        def _tokens():
            first_event = True
            for event, data in api.stream_chat(
                question,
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
