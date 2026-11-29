import streamlit as st
from grain_agent.relay import routes

app = st.App("workspace_ui.py", routes=routes)
