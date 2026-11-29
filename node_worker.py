"""Run on the Mac hosting llama-server and Neo4j. Only outbound HTTPS is needed."""
import argparse
import getpass
import hashlib
import secrets
import json
import os
from pathlib import Path
import tempfile
import sys
import websocket
from grain_agent.node_client import NodeSession
import time
from urllib.parse import urlsplit

import httpx
from grain_agent import neo4j_graph, services
from grain_agent.model import DEFAULT_MODEL

ROOT = Path(__file__).resolve().parent
PRIVATE = ROOT / "runtime"
GRAPH = PRIVATE / "node-graph.json"
KEY = PRIVATE / "node.key"
LIBRARY = PRIVATE / "node-library-dir"


def private_write(path, text):
    PRIVATE.mkdir(mode=0o700, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=PRIVATE, mode="w", delete=False) as output:
        output.write(text)
        name = output.name
    os.replace(name, path)


def graph_config():
    if GRAPH.exists():
        return json.loads(GRAPH.read_text())
    settings = neo4j_graph.defaults()
    return settings if settings["password"] else None


def configure_graph():
    print("这个账户用于向公开网页版提供图谱原文检索，推荐使用只读账户。")
    settings = neo4j_graph.defaults()
    settings["database"] = input("数据库名称 [foodseek]：").strip() or "foodseek"
    settings["user"] = input("用户名 [neo4j]：").strip() or "neo4j"
    settings["password"] = getpass.getpass("Neo4j 密码（输入时不显示）：")
    counts = neo4j_graph.check_connection(settings)
    private_write(GRAPH, json.dumps(settings))
    print(f"已验证并保存到此 Mac。检测到 {counts.get('fs_chunks', 0)} 条 FS-CHUNK 记录。")


def library_status():
    if not LIBRARY.is_file():
        return {}
    from grain_agent import foreign_library, standards_library

    domestic = standards_library.summary()
    foreign = foreign_library.summary()
    if not domestic["files"] and not foreign["chunks"]:
        return {}
    return {"pdfs": domestic["files"], "pages": domestic["pages"],
            "foreign_chunks": foreign["chunks"], "foreign_snapshot": foreign.get("source_snapshot", "")}


def library_job(action, body):
    if not LIBRARY.is_file():
        raise ValueError("本机标准资料库尚未连接。")
    from grain_agent import db_dialog, foreign_library, store

    if action == "library_search":
        rows = store.search_local(str(body["query"])[:7000], limit=max(1,min(int(body["limit"]),8)),
                                  filters=body.get("filters"), include_documents=False)
        for row in rows:
            if row.get("standard"):
                row["standard"]["shared"] = True
            if row.get("foreign_standard"):
                info = row["foreign_standard"]
                info["shared"] = True
                info["source_refs"] = [ref for ref in info["source_refs"] if ref.startswith(("https://", "http://"))]
        return rows
    if action == "library_catalog":
        query = str(body["query"])[:350]
        return db_dialog.catalog_rows(query, foreign_library.constraints("", body.get("filters")))
    if action == "library_excerpt":
        return db_dialog.record_excerpt(str(body["record_id"])[:350], str(body["keyword"])[:350], bool(body["compact"]))
    raise ValueError("未知的资料库请求。")


def run_job(job):
    action, body = job["action"], job["payload"]
    if action.startswith("library_"):
        return library_job(action, body)
    if action == "chat":
        messages = body["messages"]
        if (not isinstance(messages,list) or not 1 <= len(messages) <= 40 or
                any(m.get("role") not in {"system","user","assistant"} or
                    not isinstance(m.get("content"), str) for m in messages) or
                len(json.dumps(messages,ensure_ascii=False)) > 90000):
            raise ValueError("本轮文字超过本机模型可处理的范围。")
        payload = {"model": DEFAULT_MODEL, "messages":messages,"stream":False,
                   "temperature":max(0,min(1,float(body.get("temperature",0.3)))),
                   "max_tokens":max(1,min(1400,int(body.get("max_tokens",1400)))),
                   "chat_template_kwargs":{"enable_thinking":False}}
        if body.get("response_format") == {"type":"json_object"}:
            payload["response_format"] = {"type":"json_object"}
        return services.local_chat(payload)
    graph = graph_config()
    if not graph:
        raise ValueError("此 Mac 尚未认证 Neo4j。")
    if action == "graph_info":
        return neo4j_graph.check_connection(graph)
    if action == "graph_search":
        return neo4j_graph.retrieve(str(body["question"])[:6000],graph,body.get("filters"),
            body.get("library_filters"),budget=max(0,min(int(body["budget"]),24000)),
            source_offset=max(0,int(body["source_offset"])))
    raise ValueError("未知的请求类型。")


def worker(base):
    if urlsplit(base).scheme != "https":
        raise ValueError("请使用 HTTPS 网页地址。")
    token = KEY.read_text().strip()
    script_files = [Path(__file__), LIBRARY] + list((ROOT / "grain_agent").glob("*.py"))
    def revisions():
        return [p.stat().st_mtime_ns if p.exists() else None for p in script_files]

    original = revisions()
    if LIBRARY.is_file():
        os.environ["FOODSEEK_LOCAL"] = "1"
        os.environ["FOODSEEK_LIBRARY_DIRECTORY"] = LIBRARY.read_text().strip()
    session=None
    next_check=0
    online=None
    while True:
        if revisions() != original:
            os.execv(sys.executable,[sys.executable,*sys.argv])
        if time.monotonic() >= next_check:
            settings=graph_config()
            try:
                graph=bool(settings and neo4j_graph.check_connection(settings))
            except ValueError:
                graph=False
            try:
                library = library_status()
            except (OSError, ValueError):
                library = {}
            caps={"models":[m for m in services.local_models() if m==DEFAULT_MODEL],"graph":graph,"library":library}
            next_check=time.monotonic()+25
        try:
            if session is None:
                session=NodeSession(base,token)
            job=session.exchange("pull",caps)
            if not online:
                print("已连接网页版。",flush=True)
            online=True
            if not job.get("id"):
                continue
            try:
                result=run_job(job)
                msg={"id":job["id"],"result":result}
            except Exception as exc:
                msg={"id":job["id"],"error":str(exc) if isinstance(exc,ValueError) else "本机服务未完成请求，请稍后再试。"}
            session.exchange("result",msg)
        except (OSError,ValueError,httpx.HTTPError,websocket.WebSocketException) as exc:
            if online is not False:
                print("等待云端，正在重连：",type(exc).__name__,flush=True)
            online=False
            if session:
                session.close()
            session=None
            time.sleep(4)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--pair",action="store_true")
    parser.add_argument("--configure-graph",action="store_true")
    parser.add_argument("--url",default="https://shian-zhiyan.streamlit.app/~/+/")
    args=parser.parse_args()
    if args.pair:
        if not KEY.exists():
            private_write(KEY,secrets.token_urlsafe(48)+"\n")
        print(hashlib.sha256(KEY.read_text().strip().encode()).hexdigest())
    elif args.configure_graph:
        configure_graph()
    else:
        worker(args.url)
