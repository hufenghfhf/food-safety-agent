from base64 import b64encode
from functools import lru_cache
from pathlib import Path

import streamlit as st


@lru_cache(maxsize=1)
def cover_image():
    path = Path(__file__).resolve().parents[1] / "assets" / "grain-samples.jpg"
    return b64encode(path.read_bytes()).decode("ascii")


def open_page(page):
    st.session_state.workspace_page = page


def render():
    st.html("""
<style>
.st-key-home_workspace {
    width: 100%; max-width: 71rem; margin: 0 auto; gap: 1.2rem;
}
.st-key-home_cover {
    min-height: clamp(18rem, 30vw, 24rem); justify-content: center;
    padding: clamp(1.5rem, 4vw, 3.75rem); border-radius: 1.25rem;
    background-color: #183c30; background-image: linear-gradient(90deg, rgba(14,41,30,.85),
    rgba(14,41,30,.54) 46%, transparent 77%), var(--grain-cover);
    background-size: cover; background-position: center; color: #fff;
}
.st-key-home_cover h1 {
    color: #fffcf3 !important; font-family: 'Songti SC','Noto Serif CJK SC',serif;
    font-size: clamp(2.65rem,5.3vw,4.6rem); font-weight: 700; letter-spacing: .04em;
    line-height: 1.15; margin: 0 0 .75rem; padding: 0;
}
.st-key-home_cover .home-intro {
    color: #f1ede0; max-width: 24em; margin: 0; line-height: 1.65;
    font-size: clamp(.98rem,1.45vw,1.15rem); text-wrap: pretty;
}
.st-key-home_cover button[kind=primary] {
    background: #faf3d6; border: 1px solid #faf3d6; color: #173e30;
    border-radius: .65rem; margin-top: .35rem; padding: .55rem 1.2rem;
}
.st-key-home_cover button[kind=primary]:hover { background: white; color: #123428; }
.st-key-home_workspace [class*=st-key-home_card_] {
    padding: clamp(1rem,2vw,1.65rem);
    background-color: #fffdf8; border: 1px solid #d7dfd3; border-radius: 1rem;
    gap: .75rem; height: 100%;
}
.st-key-home_workspace h2 {
    font-size: clamp(1.2rem,2.2vw,1.55rem); margin: 0; padding: 0; color: #1d4636;
}
.st-key-home_workspace .home-detail { color: #4c6256; line-height: 1.7; margin: .4rem 0 0; }
.st-key-home_workspace [class*=st-key-home_card_] button {
    padding: .4rem 0; color: #20543b; font-weight: 600;
}
@media (max-width: 640px) {
    .st-key-home_cover {
        min-height: 14rem; background-position: 58% center;
        background-image: linear-gradient(90deg,rgba(14,41,30,.93),rgba(14,41,30,.67) 58%,rgba(14,41,30,.32)),var(--grain-cover);
    }
    .st-key-home_cover .home-intro { max-width: 15em; }
    .st-key-home_workspace [data-testid=stHorizontalBlock] { flex-direction: column; gap: .75rem; }
    .st-key-home_workspace [data-testid=stColumn] { width: 100%; flex: auto; }
}
</style>""" +
            "<style>.st-key-home_cover{--grain-cover:url(data:image/jpeg;base64," + cover_image() + ")}</style>")
    with st.container(key="home_workspace"):
        with st.container(key="home_cover"):
            st.html('<h1>食安智研</h1><p class="home-intro">食品安全研究助手，帮你查阅标准、核对条款、解读检测报告。</p>')
            st.button("向研究助手提问", type="primary", icon=":material/arrow_forward:",
                      icon_position="right", on_click=open_page, args=("研究助手",))

        tools = [
            ("standards", "标准资料库", "按标准号或关键词查找国标、国外法规和条款出处。", "查标准原文", "资料库"),
            ("reports", "检测报告", "上传报告，提取样品、检测结果和单位，逐项复核。", "解析检测报告", "检测报告解析"),
        ]
        for column, (key, title, detail, action, page) in zip(st.columns(2), tools):
            with column.container(key="home_card_" + key):
                st.html(f'<h2>{title}</h2><p class="home-detail">{detail}</p>')
                st.button(action, type="tertiary", icon=":material/arrow_forward:",
                          icon_position="right", on_click=open_page, args=(page,))
