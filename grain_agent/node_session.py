"""A dedicated, authenticated Streamlit session on the same public app."""
import hashlib
import hmac
import json
import os
from pathlib import Path
import streamlit as st
from .relay import broker


def dispatch(key, operation, message):
    expected=os.getenv("FOODSEEK_NODE_SHA256") or (Path(__file__).resolve().parents[1]/"node-key.sha256").read_text().strip()
    if not key or not hmac.compare_digest(hashlib.sha256(key.encode()).hexdigest(),expected):
        raise ValueError("节点认证失败。")
    if operation=="pull":
        return broker.poll({"models":message.get("models",[]),"graph":bool(message.get("graph")),
                            "library":message.get("library",{})})
    if operation=="result":
        broker.finish(message)
        return {"ok":True}
    raise ValueError("未知节点操作。")


def render():
    key=st.text_input("节点配对密钥",type="password",key="node_auth")
    body=st.text_area("节点消息",max_chars=1000000,key="node_request")
    if body:
        try:
            msg=json.loads(body)
            seq=msg["seq"]
            last=st.session_state.get("node_last_reply",{})
            if last.get("seq")!=seq:
                last={"seq":seq,"result":dispatch(key,msg["op"],msg["body"])}
                st.session_state.node_last_reply=last
            st.text(json.dumps(last,ensure_ascii=False))
        except (ValueError,KeyError,TypeError):
            st.text('{"error":"节点认证或消息格式不正确。"}')
