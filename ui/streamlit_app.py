from pathlib import Path

import streamlit as st

import api

ASSETS = Path(__file__).parent / "assets"

st.set_page_config(
    page_title="QueryMind AI",
    page_icon=str(ASSETS / "icon.svg"),
    layout="wide",
)
st.logo(str(ASSETS / "logo.svg"), size="large", icon_image=str(ASSETS / "icon.svg"))


@st.cache_data(ttl=15, show_spinner=False)
def _cached_health(api_url: str, api_key: str) -> dict | str:
    # api_url / api_key are only cache keys, so changing settings re-checks.
    try:
        return api.health()
    except api.APIError as exc:
        return str(exc)


pages = st.navigation(
    [
        st.Page("views/chat.py", title="Chat", icon=":material/forum:", default=True),
        st.Page("views/documents.py", title="Documents", icon=":material/folder_open:"),
        st.Page("views/evaluation.py", title="Evaluation", icon=":material/insights:"),
    ]
)

with st.sidebar:
    st.space("small")
    status = _cached_health(
        st.session_state.get("api_url", api.DEFAULT_API_URL),
        st.session_state.get("api_key", api.DEFAULT_API_KEY),
    )
    if isinstance(status, str):
        st.markdown(":red-badge[:material/cloud_off: API offline]")
        st.caption(status)
    else:
        checks = status.get("checks", {})
        if status.get("status") == "ready":
            st.markdown(":green-badge[:material/check_circle: All systems operational]")
        else:
            st.markdown(":orange-badge[:material/warning: Some services are down]")
        st.caption(
            " · ".join(
                f":{'green' if ok else 'red'}[●] {name.capitalize()}" for name, ok in checks.items()
            )
        )

    with st.expander("API settings", icon=":material/tune:"):
        st.text_input("API URL", value=api.DEFAULT_API_URL, key="api_url")
        st.text_input(
            "API key",
            value=api.DEFAULT_API_KEY,
            key="api_key",
            type="password",
            help="Only needed if the server sets API_KEY.",
        )

pages.run()
