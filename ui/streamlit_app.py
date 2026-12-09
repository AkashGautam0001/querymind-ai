import streamlit as st

import api

st.set_page_config(page_title="QueryMind AI", page_icon=":material/manage_search:", layout="wide")

_STATUS_DOT = {True: ":green[●]", False: ":red[●]"}


@st.cache_data(ttl=15, show_spinner=False)
def _cached_health(api_url: str, api_key: str) -> dict | str:
    # api_url / api_key are only cache keys, so changing settings re-checks.
    try:
        return api.health()
    except api.APIError as exc:
        return str(exc)


with st.sidebar:
    st.title("QueryMind AI")
    st.caption("Ask questions about your documents.")

    with st.expander("API settings", icon=":material/settings:"):
        st.text_input("API URL", value=api.DEFAULT_API_URL, key="api_url")
        st.text_input(
            "API key",
            value=api.DEFAULT_API_KEY,
            key="api_key",
            type="password",
            help="Only needed if the server sets API_KEY.",
        )

    status = _cached_health(st.session_state.api_url, st.session_state.api_key)
    if isinstance(status, str):
        st.error(status, icon=":material/cloud_off:")
    else:
        checks = status.get("checks", {})
        if status.get("status") == "ready":
            st.success("API connected", icon=":material/check_circle:")
        else:
            st.warning("Some services are down", icon=":material/warning:")
        st.caption("  ".join(f"{_STATUS_DOT[ok]} {name}" for name, ok in checks.items()))

pages = st.navigation(
    [
        st.Page("views/chat.py", title="Chat", icon=":material/chat:", default=True),
        st.Page("views/documents.py", title="Documents", icon=":material/description:"),
        st.Page("views/evaluation.py", title="Evaluation", icon=":material/fact_check:"),
    ]
)
pages.run()
