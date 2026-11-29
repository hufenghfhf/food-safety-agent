"""Single-deployment job queue. Visitor payloads exist only until completion or expiry."""
from collections import deque
from dataclasses import dataclass, field
from threading import Condition, Event
from time import monotonic
from uuid import uuid4

CAPABILITY = {
    "chat": "models",
    "graph_info": "graph",
    "graph_search": "graph",
    "library_search": "library",
    "library_catalog": "library",
    "library_excerpt": "library",
}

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
        self.busy_until = 0

    def status(self):
        with self.lock:
            if monotonic() - self.seen > 50 and monotonic()>self.busy_until:
                return {}
            return dict(self.capabilities)

    def request(self, action, payload, timeout=110):
        with self.lock:
            caps = self.status()
            if not caps.get(CAPABILITY[action]):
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
            self.lock.notify_all()
            self.lock.wait_for(lambda: bool(self.waiting), timeout=12)
            self.seen = monotonic()
            while self.waiting:
                job = self.jobs.get(self.waiting.popleft())
                if job and job.deadline > monotonic():
                    self.busy_until=job.deadline
                    return {"id": job.id, "action":job.action, "payload":job.payload}
            return {}

    def finish(self, message):
        with self.lock:
            self.seen=monotonic()
            self.busy_until=0
            job = self.jobs.get(message.get("id"))
            if job and not job.done.is_set():
                job.result = message.get("result")
                job.error = message.get("error", "")
                job.done.set()


broker = Broker()
