from __future__ import annotations

import concurrent.futures
import html
import re
import xml.etree.ElementTree as ET
from urllib.parse import urlencode, urlsplit

from bs4 import BeautifulSoup

from .network import client, get_public
from .store import now

TRANSLATIONS = {
    "玉米": "maize", "小麦": "wheat", "稻谷": "paddy rice", "大米": "rice",
    "油料": "oilseed", "食用油": "edible oil", "花生": "peanut",
    "粮油": "grain oilseed", "粮食": "grain", "仓储": "storage", "储藏": "storage",
    "毒素": "mycotoxin", "黄曲霉": "aflatoxin", "脱氧雪腐": "deoxynivalenol",
    "数字孪生": "digital twin", "机器学习": "machine learning",
    "预警": "prediction", "通风": "aeration", "干燥": "drying",
    "水分": "moisture", "含水率": "moisture", "温度": "temperature", "温湿度": "temperature humidity", "产后": "postharvest", "霉变": "fungal spoilage",
    "品质": "quality", "检测": "detection", "氧化": "oxidation",
}


def english_query(question: str) -> str:
    if not re.search(r"[\u4e00-\u9fff]", question):
        return question[:240]
    terms = [value for key, value in TRANSLATIONS.items() if key in question]
    if not any(term in terms for term in ("maize", "wheat", "paddy rice", "rice", "peanut", "grain", "grain oilseed", "oilseed", "edible oil")):
        terms.insert(0, "grain")
    return " ".join(dict.fromkeys(terms))[:240]


def clean_markup(value: str) -> str:
    return BeautifulSoup(value or "", "html.parser").get_text(" ", strip=True)


def _record(title, url, text, provider, kind="搜索摘要", published="") -> dict:
    return {"title": clean_markup(title), "url": url, "text": clean_markup(text),
            "provider": provider, "kind": kind, "published": str(published), "retrieved": now(), "source_ref": url}


def bing_search(query: str, limit: int = 6) -> list[dict]:
    with client() as session:
        response = session.get("https://www.bing.com/search", params={"q": query, "format": "rss"})
        response.raise_for_status()
    root = ET.fromstring(response.content)
    results = []
    for item in root.findall(".//item")[:limit]:
        url = item.findtext("link", "")
        if url.startswith(("https://", "http://")):
            results.append(_record(item.findtext("title", ""), url, item.findtext("description", ""), "Bing 网页检索"))
    return results


def crossref_search(query: str, limit: int = 5) -> list[dict]:
    with client() as session:
        response = session.get("https://api.crossref.org/works", params={"query.bibliographic": query, "rows": limit, "filter":"type:journal-article"})
        response.raise_for_status()
    results = []
    for item in response.json().get("message", {}).get("items", []):
        title = " ".join(item.get("title", []))
        doi = item.get("DOI", "")
        if not doi or not title:
            continue
        abstract = clean_markup(item.get("abstract", ""))
        venue = "; ".join(item.get("container-title", []))
        date = item.get("published", {}).get("date-parts", [[]])[0]
        text = abstract or f"论文标题：{title}。期刊：{venue}。DOI：{doi}。仅取得目录元数据，未读取研究结果。"
        results.append(_record(title, "https://doi.org/"+doi, text, "Crossref", "论文摘要" if abstract else "论文目录", "-".join(map(str, date))))
    return results


def pmc_search(query: str, limit: int = 5) -> list[dict]:
    words=re.findall(r"[A-Za-z][A-Za-z-]*",query)
    stopwords={"a","an","the","and","or","of","for","in","on","with","what","how","does","is","are","to","can"}
    search_terms=[word for word in words if word.lower() not in stopwords][:12]
    structured_query="("+" AND ".join(search_terms)+")" if search_terms else query
    with client() as session:
        response = session.get("https://www.ebi.ac.uk/europepmc/webservices/rest/search",
            params={"query": structured_query, "format": "json", "pageSize": limit, "resultType": "core"})
        response.raise_for_status()
    results = []
    for item in response.json().get("resultList", {}).get("result", []):
        abstract = clean_markup(item.get("abstractText", ""))
        doi, pmcid = item.get("doi"), item.get("pmcid")
        url = "https://doi.org/"+doi if doi else ("https://europepmc.org/articles/"+pmcid if pmcid else f"https://europepmc.org/article/{item.get('source','MED')}/{item.get('id','')}")
        text = abstract or f"论文标题：{item.get('title', '')}。仅取得目录元数据，未读取研究结果。"
        results.append(_record(item.get("title", ""), url, text, "Europe PMC", "论文摘要" if abstract else "论文目录", item.get("firstPublicationDate", "")))
    return results


def fetch_page(url: str) -> dict:
    data, final_url, _ = get_public(url)
    soup = BeautifulSoup(data, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else urlsplit(final_url).hostname
    for tag in soup(["script", "style", "nav", "footer", "header", "form", "noscript", "aside"]):
        tag.decompose()
    body = soup.find("article") or soup.find("main") or soup.body or soup
    text = re.sub(r"\n{3,}", "\n\n", body.get_text("\n", strip=True)).strip()
    if len(text) < 120:
        raise ValueError("未取得足够正文，页面可能需要登录或依赖脚本。")
    if any(signal in text[:3000].lower() for signal in ("verify you are human", "checking your browser", "enable javascript and cookies", "access denied", "captcha")):
        raise ValueError("网站返回访问验证页面，未将其作为正文保存。")
    return _record(title, final_url, text[:24000], "公开网页", "网页正文（截取）" if len(text)>24000 else "网页正文")


def rank_sources(records: list[dict], question: str) -> list[dict]:
    en_terms = set(re.findall(r"[a-z]{3,}", english_query(question).lower()))
    cn_terms = {key for key in TRANSLATIONS if key in question}
    def score(record):
        text = (record["title"]+" "+record["text"]).lower()
        matched = sum(bool(re.search(r"\b"+re.escape(term)+r"\b", text)) for term in en_terms) + sum(term in text for term in cn_terms)
        domain = urlsplit(record["url"]).hostname or ""
        authority = domain.endswith((".gov", ".gov.cn", ".edu")) or any(domain == name or domain.endswith("."+name) for name in ("fao.org", "who.int", "efsa.europa.eu"))
        title_matched=sum(term in record['title'].lower() for term in en_terms|cn_terms)
        substantive=record['kind'] not in {'论文目录','搜索摘要'}
        return matched*3 + int(authority)*6 + int(substantive)*5 + title_matched*2
    seen, results = set(), []
    for record in sorted(records, key=score, reverse=True):
        if not record['title'].strip():
            continue
        key = record["url"].lower().rstrip("/").split("#")[0]
        if key in seen:
            continue
        text=(record['title']+' '+record['text']).lower()
        if any(term in question.lower() for term in ('毒素','mycotoxin','aflatoxin')) and not any(term in text for term in ('毒素','mycotoxin','aflatoxin','deoxynivalenol')):
            continue
        commodity_groups=[('玉米','maize','corn'),('小麦','wheat'),('稻谷','paddy','rice'),('花生','peanut','groundnut')]
        specific=[group for group in commodity_groups if any(term in question.lower() for term in group)]
        other_only=specific and not any(term in text for group in specific for term in group) and any(term in record['title'].lower() for group in commodity_groups if group not in specific for term in group)
        if other_only or score(record) < 5:
            continue
        seen.add(key)
        results.append(record)
    return results


def authoritative_references(question: str) -> list[dict]:
    """Fetch selected public institutional background pages when relevant."""
    urls=[]
    if any(term in question.lower() for term in ('毒素','mycotoxin','aflatoxin')):
        urls.extend(['https://www.who.int/news-room/fact-sheets/detail/mycotoxins','https://www.fao.org/4/x5008e/X5008e01.htm'])
    elif any(term in question.lower() for term in ('仓储','储藏','aeration','grain storage')):
        urls.append('https://www.canada.ca/en/grain-commission/services/grain-quality/manage-stored-grain/monitor-grain-temperature.html')
    results=[]
    for url in urls:
        try:
            doc=fetch_page(url)
            doc['provider']='权威机构参考（WHO / FAO / 加拿大谷物委员会）'
            results.append(doc)
        except Exception:
            continue
    return results


def collect(question: str, *, academic: bool = True, read_pages: bool = True) -> tuple[list[dict], list[str], list[str]]:
    english = english_query(question)
    jobs = [("网页检索", bing_search, question)]
    if english != question:
        jobs.append(("英文网页检索", bing_search, english))
    if academic:
        jobs.extend([("Crossref", crossref_search, english), ("Europe PMC", pmc_search, english)])
    if read_pages:
        jobs.append(("权威机构参考",authoritative_references,question))
    records, warnings, trace = [], [], [f"检索词：{question}", f"学术检索词：{english}"]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        tasks = {pool.submit(function, query): name for name, function, query in jobs}
        for task in concurrent.futures.as_completed(tasks):
            name = tasks[task]
            try:
                found = task.result()
                records.extend(found)
                trace.append(f"{name}：取得 {len(found)} 条候选资料")
            except Exception as exc:
                warnings.append(f"{name}未完成（{type(exc).__name__}），可稍后重试。")
    selected = rank_sources(records, question)[:8]
    if read_pages:
        candidates = [record for record in selected if record["kind"] == "搜索摘要"][:3]
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            tasks = {pool.submit(fetch_page, record["url"]): record for record in candidates}
            for task in concurrent.futures.as_completed(tasks):
                original = tasks[task]
                try:
                    fetched = task.result()
                    original.update(text=fetched["text"], kind=fetched["kind"], source_ref=fetched["url"])
                    trace.append(f"已读取正文：{original['title'][:50]}")
                except Exception as exc:
                    warnings.append(f"《{original['title'][:35]}》保留搜索摘要，正文未读取（{type(exc).__name__}）。")
    trace.append(f"去重与相关性筛选后保留 {len(selected)} 条资料")
    return selected, warnings, trace


def excerpt(text: str, question: str, max_chars: int = 900) -> str:
    """Select relevant paragraphs without claiming to have read the entire source."""
    paragraphs = re.split(r"(?<=[。.!?])\s+|\n+", text)
    terms = list(re.findall(r"[a-z]{3,}", english_query(question).lower()))
    terms.extend(key for key in TRANSLATIONS if key in question)
    scored = sorted(enumerate(paragraphs), key=lambda pair: sum(term in pair[1].lower() for term in terms), reverse=True)
    chosen, length = [], 0
    for index, paragraph in scored:
        if not paragraph.strip():
            continue
        remaining = max_chars-length
        if remaining < 50:
            break
        value = paragraph[:remaining]
        chosen.append((index, value))
        length += len(value)
    return "\n".join(value for _,value in sorted(chosen))[:max_chars]
