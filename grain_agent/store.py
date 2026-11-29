from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from contextvars import ContextVar
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
_session_db = ContextVar("session_database")

def use_session_directory(directory: Path):
    """Bind this script run to the selected research database directory."""
    _session_db.set(directory / "research.sqlite3")
STANDARDS_SEARCH_VERSION=3


def now() -> str:
    return datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(timespec="seconds")


def tokens(text: str) -> str:
    words = re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]+", text.lower())
    result = []
    for word in words:
        if re.search(r"[\u4e00-\u9fff]", word):
            result.extend(word[i:i+2] for i in range(max(1, len(word)-1)))
        else:
            result.append(word)
    return " ".join(result)


@contextmanager
def connect():
    connection = sqlite3.connect(_session_db.get(), timeout=15)
    connection.row_factory = sqlite3.Row
    connection.executescript("""
      CREATE TABLE IF NOT EXISTS documents(
        id TEXT PRIMARY KEY, title TEXT NOT NULL, url TEXT NOT NULL,
        text TEXT NOT NULL, kind TEXT NOT NULL, provider TEXT NOT NULL,
        published TEXT, retrieved TEXT NOT NULL, sha256 TEXT NOT NULL,
        source_ref TEXT NOT NULL);
      CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5(id UNINDEXED, title, body);
      CREATE TABLE IF NOT EXISTS runs(
        id INTEGER PRIMARY KEY AUTOINCREMENT, created TEXT NOT NULL,
        question TEXT NOT NULL, answer TEXT NOT NULL, evidence TEXT NOT NULL,
        trace TEXT NOT NULL);
    """)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def save_document(doc: dict) -> str:
    content = doc.get("text", "").strip()
    if not content:
        raise ValueError("资料没有可保存的文字。")
    digest = hashlib.sha256(content.encode()).hexdigest()
    identity = hashlib.sha256((doc["url"] + "|" + digest).encode()).hexdigest()[:24]
    reference = doc.get("source_ref") or doc["url"]
    row = (identity, doc["title"], doc["url"], content, doc.get("kind", "网页正文"),
           doc.get("provider", "手动导入"), doc.get("published", ""), doc.get("retrieved", now()), digest, reference)
    with connect() as connection:
        connection.execute("INSERT OR IGNORE INTO documents VALUES(?,?,?,?,?,?,?,?,?,?)", row)
        connection.execute("DELETE FROM documents_fts WHERE id=?", (identity,))
        connection.execute("INSERT INTO documents_fts VALUES(?,?,?)", (identity, tokens(doc["title"]), tokens(content)))
    return identity


def list_documents(limit: int = 200) -> list[dict]:
    with connect() as connection:
        return [dict(row) for row in connection.execute("SELECT * FROM documents ORDER BY retrieved DESC LIMIT ?", (limit,))]


def _search_documents(query: str, limit: int = 6, kinds: list[str] | None = None) -> list[dict]:
    query_tokens = list(dict.fromkeys(tokens(query).split()))[:35]
    if not query_tokens:
        return []
    match = " OR ".join('"' + token.replace('"', '') + '"' for token in query_tokens)
    sql = "SELECT d.* FROM documents_fts f JOIN documents d ON d.id=f.id WHERE documents_fts MATCH ?"
    params: list = [match]
    if kinds:
        sql += " AND d.kind IN (" + ",".join("?" for _ in kinds) + ")"
        params.extend(kinds)
    sql += " ORDER BY bm25(documents_fts) LIMIT ?"
    params.append(limit)
    path = _session_db.get()
    if not path.is_file():
        return []
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as connection:
        connection.row_factory=sqlite3.Row
        return [dict(row) for row in connection.execute(sql, params)]


def search_local(query: str, limit: int = 6, kinds: list[str] | None = None, filters: dict | None = None,
                 *, include_documents: bool = True) -> list[dict]:
    from . import standards_library, foreign_library
    if kinds and not {'国家标准原文','国外法规原文'} & set(kinds):
        return _search_documents(query,limit=limit,kinds=kinds) if include_documents else []
    spec=foreign_library.constraints(query,filters)
    foreign_countries=set(spec['countries'])-{'CN'}
    national_codes=standards_library.constraints(query)['codes']
    cn_query=('截至'+spec['as_of']+' ' if spec['as_of'] else '')+query
    if spec['version'] and (spec['scope']=='china' or spec['countries']==['CN']):
        raise ValueError('中国标准请在问题中填写含年份的完整GB编号；此处版本筛选用于国外资料快照。')
    if foreign_countries or spec['scope']=='foreign':
        if national_codes or 'CN' in spec['countries']:
            if not any(term in query for term in ['比较','对比','差异']):raise ValueError('问题包含多个地区/中国标准编号，请明确比较对象或分开查询。')
            cn=standards_library.search(cn_query,limit=max(1,limit//2))
            other=foreign_library.search(query,max(1,limit-len(cn)),filters)
            return cn+other
        return foreign_library.search(query,limit,filters)
    if spec['version'] and not national_codes:return foreign_library.search(query,limit,filters)
    if not kinds or '国家标准原文' in kinds:
        standards=standards_library.search(cn_query,limit=limit)
        if national_codes or spec['scope']=='china' or spec['countries']==['CN']:
            return standards
        foreign=foreign_library.search(query,limit,filters) if not kinds else []
        if standards and foreign:
            # Keep both sources discoverable; scores from different indexes are not comparable.
            mixed=[]
            for i in range(max(len(standards),len(foreign))):
                if i<len(standards):mixed.append(standards[i])
                if i<len(foreign):mixed.append(foreign[i])
            return mixed[:limit]
        if standards or foreign:return (standards or foreign)[:limit]
    return _search_documents(query,limit=limit,kinds=kinds) if include_documents else []


def save_run(question: str, answer: str, evidence: list, trace: list) -> int:
    with connect() as connection:
        cursor = connection.execute("INSERT INTO runs(created,question,answer,evidence,trace) VALUES(?,?,?,?,?)",
            (now(), question, answer, json.dumps(evidence, ensure_ascii=False), json.dumps(trace, ensure_ascii=False)))
        return cursor.lastrowid


def list_runs(limit: int = 20) -> list[dict]:
    with connect() as connection:
        return [dict(row) for row in connection.execute("SELECT id,created,question,answer FROM runs ORDER BY id DESC LIMIT ?", (limit,))]
