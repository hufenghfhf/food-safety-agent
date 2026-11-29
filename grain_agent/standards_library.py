"""Page-traceable local national-standard corpus and filtered lexical retrieval."""
from __future__ import annotations

import hashlib
import base64
import json
import re
import sqlite3
import unicodedata
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .library_paths import local_library_directory

ROOT=(local_library_directory() or Path(__file__).resolve().parent.parent/'data')/'standards'
DB_PATH=ROOT/'standards.sqlite3'
SCHEMA_VERSION=1
FEATURE_VERSION=2
INDEX_CONFIG={'schema':SCHEMA_VERSION,'tokenizer':'zh-bigram-topics-v1','chunk_chars':1800,'overlap_lines':2,'page_raster':'original-page-jpeg-v1'}
CONFIG_HASH=hashlib.sha256(json.dumps(INDEX_CONFIG,sort_keys=True).encode()).hexdigest()
TOPICS={
 'aflatoxin':['黄曲霉毒素','黄曲霉素','afb1','afb2','afg1','afg2','aft'],
 'don':['脱氧雪腐镰刀菌烯醇','呕吐毒素','don'],
 'ota':['赭曲霉毒素','赭曲霉素','ota'],
 'zen':['玉米赤霉烯酮','赤霉烯酮','zen','zea'],
 'fumonisin':['伏马菌素','伏马毒素','fumonisin'],
 't2':['t-2','t2毒素','ht-2'],
 'citrinin':['桔青霉素','橘青霉素','citrinin'],
 'bongkrekic':['米酵菌酸'], 'sterigmatocystin':['杂色曲霉素'],
 'lead':['铅'], 'cadmium':['镉'], 'arsenic':['砷'], 'mercury':['汞'], 'chromium':['铬'], 'nickel':['镍'],
 'benzo':['苯并','苯并芘','苯并[a]芘','苯并(a)芘'],
 'mcpd':['氯丙醇','缩水甘油'], 'nitrosamine':['亚硝胺'],
 'nitrite':['亚硝酸盐','硝酸盐'], 'acrylamide':['丙烯酰胺'], 'phthalate':['邻苯二甲酸'],
 'salmonella':['沙门氏菌','沙门菌'], 'staph':['金黄色葡萄球菌','金葡菌','肠毒素'],
 'bacillus':['蜡样芽孢杆菌','蜡样芽胞杆菌','蜡样芽胞菌'],
 'mould':['霉菌','酵母'], 'coliform':['大肠菌群'], 'ecoli':['大肠埃希氏菌','大肠杆菌'],
 'listeria':['李斯特'], 'bacterialcount':['菌落总数'], 'burkholderia':['伯克霍尔德','椰毒假单胞菌'],
}

def normalized(text):
    return unicodedata.normalize('NFKC',text).replace('—','-').replace('–','-').lower()

def tokens(text):
    values=[]
    for word in re.findall(r'[a-z0-9]+|[\u4e00-\u9fff]+',normalized(text)):
        values.extend(word[i:i+2] for i in range(max(1,len(word)-1))) if re.search('[\u4e00-\u9fff]',word) else values.append(word)
    return ' '.join(values)

def topics(text):
    value=normalized(text)
    return [key for key,names in TOPICS.items() if any((re.search(r'(?<![a-z])'+re.escape(name)+r'(?![a-z])',value) if name.isascii() else name in value) for name in names)]

def constraints(query):
    """Explicit identifiers and dates are constraints, not ranking hints."""
    value=normalized(query)
    matches=re.findall(r'(?<![\d.])(?:gb\s*(?:/t\s*)?)?((?:5009|4789)\.\d+|2761|2762|29921|31607|2715|2716|31653|31664)(?:\s*-\s*(\d{4}))?(?![\d.])',value)
    codes=list(dict.fromkeys(('GB '+base,year) for base,year in matches))
    today=datetime.now(ZoneInfo('Asia/Shanghai')).date()
    found=re.search(r'(?:截至|截止|按|到|在)\s*(\d{4})[年/-](\d{1,2})[月/-](\d{1,2})日?',value)
    as_of=today
    if found:
        try:as_of=date(*(int(v) for v in found.groups()))
        except ValueError:raise ValueError('标准检索日期无效，请使用有效的年月日。')
    future=bool(re.search(r'尚未|未实施|即将|新旧|新版|新标准|未来|2027|2028',value)) and not found
    limit=bool(re.search('限量|限值|超标|最大允许|是否合格',value)) and not re.search('检出限|定量限',value)
    method=bool(re.search('方法|如何检|怎么检|怎么测|如何测|检出限|定量限|计数|测定|适用范围',value))
    return {'codes':codes,'as_of':as_of.isoformat(),'include_future':future,'limit_only':limit and not method,'method_only':method and not limit}

def _connect():
    if not DB_PATH.is_file():return None
    if (ROOT/'.building').exists():raise ValueError('标准资料库正在更新，请稍后再试。')
    con=sqlite3.connect(DB_PATH.as_uri()+'?mode=ro',uri=True,timeout=5)
    con.row_factory=sqlite3.Row
    try:
        if con.execute('PRAGMA user_version').fetchone()[0]!=SCHEMA_VERSION:raise ValueError('标准索引版本不兼容，需要重新导入。')
        row=con.execute("SELECT value FROM metadata WHERE key='config_hash'").fetchone()
        if not row or row[0]!=CONFIG_HASH:raise ValueError('标准索引配置不一致，需要重新导入。')
    except Exception:
        con.close();raise
    return con

def summary():
    con=_connect()
    if con is None:return {'files':0,'pages':0,'chunks':0,'ocr_pages':0}
    try:return json.loads(con.execute("SELECT value FROM metadata WHERE key='summary'").fetchone()[0])
    finally:con.close()

def list_files():
    con=_connect()
    if con is None:return []
    try:return [dict(r) for r in con.execute('SELECT * FROM files ORDER BY base_no,effective_date')]
    finally:con.close()

def status_for(row,as_of=None):
    current=as_of or datetime.now(ZoneInfo('Asia/Shanghai')).date().isoformat()
    return '尚未实施' if row['effective_date']>current else '已实施'

def pdf_bytes(file_id):
    con=_connect()
    if con is None:raise ValueError('标准资料库尚未导入。')
    try:row=con.execute('SELECT * FROM files WHERE id=?',(file_id,)).fetchone()
    finally:con.close()
    if row is None:raise ValueError('未找到标准原文。')
    path=(ROOT/row['local_file']).resolve()
    if not path.is_relative_to(ROOT.resolve()):raise ValueError('标准原文路径无效。')
    data=path.read_bytes()
    if hashlib.sha256(data).hexdigest()!=row['id']:raise ValueError('标准PDF已变化，请重新导入，避免使用过期索引。')
    return data, row['standard_no']+' '+row['title']+'.pdf'


def page_image(file_id,pdf_page):
    con=_connect()
    if con is None:return None
    try:row=con.execute('SELECT image_file,image_sha256 FROM pages WHERE file_id=? AND pdf_page=?',(file_id,int(pdf_page))).fetchone()
    finally:con.close()
    if not row or not row['image_file']:return None
    path=(ROOT/row['image_file']).resolve()
    if not path.is_relative_to(ROOT.resolve()):raise ValueError('标准页图路径无效。')
    data=path.read_bytes()
    if hashlib.sha256(data).hexdigest()!=row['image_sha256']:raise ValueError('标准原文页图已变化，请重新导入。')
    return 'data:image/jpeg;base64,'+base64.b64encode(data).decode()

def _doc(row,as_of):
    item=dict(row)
    if hashlib.sha256(item['text'].encode()).hexdigest()!=item['text_sha256']:raise ValueError('标准索引文字校验失败，请重新导入。')
    effective=item['amendment_date'] or item['effective_date']
    source_status={'effective_date':effective}
    printed='，印刷页码 '+item['printed_page'] if item['printed_page'] else ''
    meta={'standard_no':item['standard_no'],'standard_title':item['standard_title'],'pdf_page':item['pdf_page'],'printed_page':item['printed_page'],'section':item['section'],'implementation_date':effective,'base_implementation_date':item['effective_date'],'version_status':status_for(source_status),'as_of_status':status_for(source_status,as_of),'extraction':item['method'],'ocr_confidence':item['ocr_confidence'],'file_id':item['file_id'],'file_sha256':item['file_id'],'text_sha256':item['text_sha256'],'is_amendment':bool(item['is_amendment'])}
    return {'id':item['id'],'title':item['standard_no']+' · '+item['standard_title']+' · PDF第'+str(item['pdf_page'])+'页','url':item['pdf_url'].split('#')[0]+'#page='+str(item['pdf_page']),'text':item['text'],'kind':'国家标准原文','provider':'国标PDF资料库','published':item['issue_date'],'retrieved':item['imported_at'],'sha256':item['text_sha256'],'source_ref':item['original_name']+'；PDF第'+str(item['pdf_page'])+'页'+printed,'standard':meta}

BASE_SELECT='''SELECT c.id,c.text,c.text_sha256,c.section,c.file_id,p.pdf_page,p.printed_page,p.method,p.ocr_confidence,p.is_amendment,p.amendment_date,f.standard_no,f.title AS standard_title,f.base_no,f.issue_date,f.effective_date,f.pdf_url,f.original_name,f.imported_at FROM chunks c JOIN pages p ON p.id=c.page_id JOIN files f ON f.id=c.file_id'''

def search(query,limit=4):
    limit=max(1,min(int(limit),30));spec=constraints(query);detected=topics(query)
    if not detected and not spec['codes'] and not re.search('标准|国标|检测|检验|粮食|植物油|污染物|微生物',query):return []
    con=_connect()
    if con is None:return []
    try:
        conditions=[];params=[]
        date_sql="f.effective_date<=? AND NOT EXISTS(SELECT 1 FROM files f2 WHERE f2.base_no=f.base_no AND f2.effective_date<=? AND (f2.effective_date>f.effective_date OR (f2.effective_date=f.effective_date AND f2.issue_date>f.issue_date)))"
        def date_args():return [spec['as_of'],spec['as_of']]
        if spec['codes']:
            code_parts=[]
            for base,year in spec['codes']:
                if year:code_parts.append('f.standard_no=?');params.append(base+'-'+year)
                elif spec['include_future']:code_parts.append('f.base_no=?');params.append(base)
                else:code_parts.append('(f.base_no=? AND '+date_sql+')');params.append(base);params.extend(date_args())
            conditions.append('('+' OR '.join(code_parts)+')')
        elif not spec['include_future']:
            conditions.append('('+date_sql+')');params.extend(date_args())
        if not spec['include_future']:
            conditions.append('(p.amendment_date IS NULL OR p.amendment_date<=?)');params.append(spec['as_of'])
        if spec['limit_only'] and not spec['codes']:conditions.append("f.base_no IN ('GB 2761','GB 2762','GB 29921','GB 31607','GB 2715','GB 2716')")
        if spec['method_only'] and not spec['codes']:conditions.append("f.category IN ('01_毒素检测','02_微生物检验','03_污染物检测')")
        if detected and spec['method_only'] and not spec['codes']:
            eligible=[]
            metals={'lead','cadmium','arsenic','mercury','chromium','nickel'}
            mycotoxins={'aflatoxin','don','ota','zen','fumonisin','t2','citrinin','sterigmatocystin'}
            for file in con.execute('SELECT id,title,base_no FROM files'):
                matches=set(topics(file['title'])) & set(detected)
                multi_element=file['base_no']=='GB 5009.268' and bool(set(detected)&metals)
                multi_toxin=file['base_no']=='GB 5009.312' and bool(set(detected)&mycotoxins)
                if matches or multi_element or multi_toxin:
                    if '计数' in query and '计数' not in file['title']:continue
                    eligible.append(file['id'])
            if not eligible:return []
            conditions.append('f.id IN ('+','.join('?' for _ in eligible)+')');params.extend(eligible)
        if not re.search('发布|实施|代替|修订|前言|版本|编号|名称|生效|标准号',query):conditions.append("p.page_kind='正文'")
        terms=list(dict.fromkeys(tokens(query).split()))[:35]
        # Noise words do not override a detected analyte or organism.
        focus=' OR '.join('"topic'+t+'"' for t in detected)
        word_match=' OR '.join('"'+t+'"' for t in terms)
        if focus:match='('+focus+')'+(' AND ('+word_match+')' if word_match and spec['codes'] else '')
        elif word_match:match=word_match
        else:return []
        sql=BASE_SELECT+" JOIN chunks_fts ft ON ft.chunk_id=c.id WHERE chunks_fts MATCH ? AND "+' AND '.join(conditions or ['1=1'])+' ORDER BY bm25(chunks_fts,0,5,3,1),c.id LIMIT 120'
        found=list(con.execute(sql,[match]+params))
        if not found and spec['codes']:
            # Exact identifiers may ask about fields absent from page text.
            found=list(con.execute(BASE_SELECT+' WHERE '+' AND '.join(conditions or ['1=1'])+' ORDER BY p.pdf_page,c.ordinal LIMIT 120',params))
        # Question words break ties within the topic-matched candidates.
        qterms=[t for t in terms if t not in {'标准','什么','如何','怎么','可以','食品','进行','需要','我国','国家','检测','方法','限量','测定'}]
        is_scope=bool(re.search('范围|适用|适合|怎么测|如何测|如何检测',query));is_lod=bool(re.search('检出限|定量限',query))
        def relevance(row):
            value=normalized(row['text']);title=normalized(row['standard_title'])
            title_boost=0 if spec['limit_only'] else 200*sum(t in topics(row['standard_title']) for t in detected)
            commodities=['花生油','玉米油','大米','稻谷','小麦','玉米','菜籽油','花生','米粉','小麦粉','面粉','植物油']
            commodity_boost=sum(60 for word in commodities if word in query and word in value)
            table_boost=200 if spec['limit_only'] and re.search(r'表\s*[1-9]',value) and '限量' in value else 0
            scope_boost=120 if is_scope and (re.search(r'^1\s*范围',row['section']) or re.search(r'1\s*范围\s*本标准',value)) else 0
            return title_boost+commodity_boost+table_boost+scope_boost+sum(value.count(t)*min(2,len(t)) for t in qterms)+sum(6 for t in qterms if t in title)+(80 if is_lod and ('检出限' in value or '定量限' in value) else 0)
        found.sort(key=relevance,reverse=True)
        picked=[];seen=set();per_file={}
        for cap in (1,2):
            for row in found:
                page_key=(row['file_id'],row['pdf_page'])
                if page_key in seen or per_file.get(row['file_id'],0)>=cap:continue
                picked.append(row);seen.add(page_key);per_file[row['file_id']]=per_file.get(row['file_id'],0)+1
                if len(picked)>=limit:break
            if len(picked)>=limit:break
        # A modifying sheet must accompany the original text of that standard.
        amendments=[]
        for file_id in {r['file_id'] for r in picked}:
            extra=con.execute(BASE_SELECT+" WHERE c.file_id=? AND p.is_amendment=1 AND p.amendment_date<=? ORDER BY p.pdf_page,c.ordinal",(file_id,spec['as_of'])).fetchall()
            if extra and not any(r['file_id']==file_id and r['is_amendment'] for r in picked):amendments.append(extra[0])
        if amendments:
            picked=picked[:max(1,limit-len(amendments))]+amendments[:max(0,limit-1)]
        for file_id in {row['file_id'] for row in picked[:limit]}:pdf_bytes(file_id)
        return [_doc(row,spec['as_of']) for row in picked[:limit]]
    finally:con.close()
