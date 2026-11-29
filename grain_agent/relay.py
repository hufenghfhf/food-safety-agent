"""Single-deployment job queue. Visitor payloads exist only until completion or expiry."""
import asyncio
from collections import deque
from dataclasses import dataclass, field
import hashlib
import hmac
import json
import os
from pathlib import Path
from threading import Condition, Event
from time import monotonic
from uuid import uuid4

from starlette.responses import JSONResponse
from starlette.routing import Route


@dataclass
class Job:
    action: str
    payload: dict
    deadline: float
    id: str = field(default_factory=lambda: uuid4().hex)
    done: Event = field(default_factory=Event)
    result: object = None
    error: str = ""


class Broker:
    def __init__(self):
        self.lock = Condition()
        self.jobs = {}
        self.waiting = deque()
        self.seen = float("-inf")
        self.capabilities = {}

    def status(self):
        with self.lock:
            if monotonic() - self.seen > 50:
                return {}
            return dict(self.capabilities)

    def request(self, action, payload, timeout=110):
        with self.lock:
            caps = self.status()
            if not caps.get("models" if action == "chat" else "graph"):
                raise ValueError("本机服务尚未连接，请查看连接设置。")
            if len(self.jobs) >= 4:
                raise ValueError("本机服务繁忙，请稍后重试。")
            job = Job(action, payload, monotonic()+timeout)
            self.jobs[job.id] = job
            self.waiting.append(job.id)
            self.lock.notify_all()
        try:
            if not job.done.wait(timeout):
                raise ValueError("本机服务响应超时，请稍后重试。")
            if job.error:
                raise ValueError(job.error)
            return job.result
        finally:
            with self.lock:
                self.jobs.pop(job.id, None)
                if job.id in self.waiting:
                    self.waiting.remove(job.id)

    def poll(self, capabilities):
        with self.lock:
            self.seen = monotonic()
            self.capabilities = capabilities
            self.lock.wait_for(lambda: bool(self.waiting), timeout=12)
            self.seen = monotonic()
            while self.waiting:
                job = self.jobs.get(self.waiting.popleft())
                if job and job.deadline > monotonic():
                    return {"id": job.id, "action":job.action, "payload":job.payload}
            return {}

    def finish(self, message):
        with self.lock:
            job = self.jobs.get(message.get("id"))
            if job and not job.done.is_set():
                job.result = message.get("result")
                job.error = message.get("error", "")
                job.done.set()


broker = Broker()


async def node_endpoint(request):
    token = request.headers.get("x-foodseek-node", "")
    expected = os.getenv("FOODSEEK_NODE_SHA256") or (Path(__file__).resolve().parents[1] / "node-key.sha256").read_text().strip()
    if not token or not hmac.compare_digest(hashlib.sha256(token.encode()).hexdigest(), expected):
        return JSONResponse({"error":"unauthorized"},status_code=401)
    body = bytearray()
    async for chunk in request.stream():
        if len(body)+len(chunk) > 1_000_000:
            return JSONResponse({"error":"too large"},status_code=413)
        body.extend(chunk)
    try:
        msg=json.loads(body)
        if not isinstance(msg,dict):
            raise ValueError()
    except (ValueError, UnicodeError):
        return JSONResponse({"error":"invalid message"},status_code=400)
    if request.path_params["operation"] == "pull":
        result=await asyncio.to_thread(broker.poll, {"models":msg.get("models",[]),"graph":bool(msg.get("graph"))})
    elif request.path_params["operation"] == "result":
        broker.finish(msg)
        result={"ok":True}
    else:
        return JSONResponse({},status_code=404)
    return JSONResponse(result, headers={"Cache-Control":"no-store"})

routes=[Route("/api/foodseek/node/{operation}",node_endpoint,methods=["POST"])]
