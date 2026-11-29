"""Run on the Mac hosting llama-server and Neo4j. Only outbound HTTPS is needed."""
import argparse
import getpass
import hashlib
import secrets
import json
import os
from pathlib import Path
import tempfile
import threading
import time
from urllib.parse import urlsplit

import httpx
from grain_agent import neo4j_graph, services
from grain_agent.model import DEFAULT_MODEL

ROOT = Path(__file__).resolve().parent
PRIVATE = ROOT / "runtime"
GRAPH = PRIVATE / "node-graph.json"
KEY = PRIVATE / "node.key"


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


def run_job(job):
    action, body = job["action"], job["payload"]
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
    url = base.rstrip("/") + "/api/foodseek/node/"
    slots=threading.BoundedSemaphore(2)
    inference=threading.Lock()
    script_files=[Path(__file__),ROOT/"grain_agent/neo4j_graph.py",ROOT/"grain_agent/services.py"]
    original=[p.stat().st_mtime_ns for p in script_files]
    with httpx.Client(headers={"X-Foodseek-Node":token},timeout=25,follow_redirects=False) as client:
        def execute(job):
            try:
                if job["action"] == "chat":
                    with inference:
                        result=run_job(job)
                else:
                    result=run_job(job)
                msg={"id":job["id"],"result":result}
            except Exception as exc:
                msg={"id":job["id"],"error":str(exc) if isinstance(exc,ValueError) else "本机服务未完成本轮请求，请稍后再试。"}
            try:
                for delay in (0,1,3):
                    time.sleep(delay)
                    try:
                        client.post(url+"result",json=msg).raise_for_status()
                        break
                    except httpx.HTTPError:
                        continue
            finally:
                slots.release()

        next_check=0
        while True:
            if [p.stat().st_mtime_ns for p in script_files] != original:
                # Wait until pending responses have been delivered before reloading local code.
                slots.acquire()
                slots.acquire()
                import sys
                os.execv(sys.executable,[sys.executable,*sys.argv])
            if time.monotonic() >= next_check:
                settings=graph_config()
                try:
                    graph=bool(settings and neo4j_graph.check_connection(settings))
                except ValueError:
                    graph=False
                caps={"models":[m for m in services.local_models() if m==DEFAULT_MODEL],"graph":graph}
                next_check=time.monotonic()+25
            slots.acquire()
            try:
                response=client.post(url+"pull",json=caps)
                response.raise_for_status()
                job=response.json()
            except (ValueError,httpx.HTTPError):
                slots.release()
                time.sleep(4)
                continue
            if job.get("id"):
                threading.Thread(target=execute,args=(job,),daemon=True).start()
            else:
                slots.release()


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
