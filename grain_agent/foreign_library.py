"""Versioned foreign regulations: filtered lexical retrieval and parent-source lookup."""
from __future__ import annotations
import hashlib
import json
import re
import sqlite3
import unicodedata
from pathlib import Path
from datetime import date
from functools import lru_cache

from .library_paths import local_library_directory

ROOT = (local_library_directory() or Path(__file__).resolve().parent.parent/'data')/'foreign_standards'
DB_PATH = ROOT/'index.sqlite3'
FEATURE_VERSION = 2
CONFIG = {'schema': 1, 'tokenizer': 'porter-unicode61-cjk-v1', 'expansion': 'food-terms-v1', 'context': 'parent-block-table-headings-v2'}
CONFIG_HASH = hashlib.sha256(json.dumps(CONFIG,sort_keys=True).encode()).hexdigest()
REGIONS = {'US':'美国','EU':'欧盟','JP':'日本','KR':'韩国','AU':'澳大利亚','NZ':'新西兰','AU_NZ':'澳新共同适用','CN':'中国'}
COUNTRY_TERMS = {'US':['美国','united states','usa'], 'EU':['欧盟','european union'], 'JP':['日本','japan'], 'KR':['韩国','korea'], 'AU':['澳大利亚','australia'], 'NZ':['新西兰','new zealand'], 'AU_NZ':['澳新','australia and new zealand'], 'CN':['中国','我国','国标'], 'CA':['加拿大','canada'], 'GB':['英国','united kingdom'], 'DE':['德国','germany']}
TERMS = {
 'aflatoxin':['黄曲霉毒素','黄曲霉素','aflatoxin','アフラトキシン','아플라톡신'],
 'don':['脱氧雪腐镰刀菌烯醇','呕吐毒素','deoxynivalenol','vomitoxin','デオキシニバレノール'],
 'ota':['赭曲霉毒素','ochratoxin','オクラトキシン'], 'zen':['玉米赤霉烯酮','zearalenone','ゼアラレノン'],
 'fumonisin':['伏马菌素','fumonisin','フモニシン'], 'mycotoxin':['真菌毒素','mycotoxin'],
 'cadmium':['镉','cadmium','カドミウム','카드뮴'], 'lead':['铅','lead','鉛','납'],
 'arsenic':['砷','arsenic','ヒ素','비소'], 'mercury':['汞','mercury','水銀','수은'],
 'salmonella':['沙门氏菌','沙门菌','salmonella','サルモネラ','살모넬라'],
 'listeria':['李斯特','listeria','リステリア'], 'staph':['金黄色葡萄球菌','staphylococcus','黄色ブドウ球菌'],
 'microbial':['微生物','microbiological','microbial','微生物'],
 'pesticide':['农药残留','pesticide','農薬','농약'], 'contaminant':['污染物','contaminant'],
 'rice':['大米','稻米','rice','米穀','쌀'], 'maize':['玉米','maize','corn','とうもろこし'],
 'wheat':['小麦','wheat','밀'], 'peanut':['花生','peanut','groundnut','落花生'],
 'oil':['食用油','植物油','vegetable oil','edible oil','油脂'],
 'cereal':['粮食','谷物','粮油','cereal','grain','穀類'],
 'labelling':['标签','标识','labelling','labeling','表示'],
 'storage':['仓储','储存','storage','保管'], 'sampling':['抽样','采样','sampling'],
}

def norm(text):
    return unicodedata.normalize('NFKC',str(text)).lower().replace('—','-')

def tokens(text):
    values=[]
    for word in re.findall(r'[a-z0-9]+|[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]+',norm(text)):
        if re.search('[\u3040-\ud7af]',word):
            values.extend(word[i:i+2] for i in range(max(1,len(word)-1)))
        else:values.append(word)
    return ' '.join(values)

def topic_keys(text):
    value=norm(text)
    return [key for key,aliases in TERMS.items() if any(
        bool(re.search(r'(?<![a-z])'+re.escape(alias)+r'(?![a-z])',value)) if alias.isascii() else alias in value for alias in aliases)]

def preceding_heading(block_text, start):
    names='Aflatoxins?|Aflatoxin B1|Aflatoxin M1|Cadmium|Lead|Mercury|Arsenic|Ochratoxin A|Deoxynivalenol|Zearalenone|Fumonisins?'
    matches=list(re.finditer(r'(?im)^\s*('+names+r')\s*$',block_text[:start+100]))
    if not matches:return None
    found=matches[-1];begin=max(0,found.start()-15);end=min(len(block_text),found.end()+180)
    return {'text':block_text[begin:end],'topic':topic_keys(found[1]),'start':begin,'end':end}

def constraints(query,filters=None):
    filters=filters or {};value=norm(query)
    detected={code for code,terms in COUNTRY_TERMS.items() if any(t in value for t in terms)}
    detected.update(code for code in REGIONS if re.search(r'\b'+code+r'\b',query))
    if 'AU_NZ' in detected:detected-= {'AU','NZ'}
    chosen=set(filters.get('countries') or [])
    if chosen and detected and not detected <= chosen|({'AU_NZ'} if chosen & {'AU','NZ'} else set()):
        raise ValueError('所选国家与问题中明确的地区不一致，请修改国家选择或问题。')
    selected=chosen or detected
    scope=filters.get('scope','all')
    if '国外' in value or '外国' in value:scope='foreign'
    if scope=='foreign' and 'CN' in selected:raise ValueError('国外资料范围与中国标准条件冲突。')
    if scope=='china' and selected-{'CN'}:raise ValueError('中国资料范围与问题中的国外地区冲突。')
    as_of=filters.get('as_of') or ''
    m=re.search(r'(?:截至|截止|按)\s*(\d{4})[年/-](\d{1,2})[月/-](\d{1,2})日?',value)
    if m:
        explicit=date(*(int(v) for v in m.groups())).isoformat()
        if as_of and as_of!=explicit:raise ValueError('所选日期与问题日期不一致。')
        as_of=explicit
    if as_of:date.fromisoformat(as_of)
    cfr=re.search(r'\b(\d+)\s*cfr\s*(?:§|part|section)?\s*(\d+(?:\.\d+)?)',value)
    eu=re.search(r'(?<!\d)(20\d{2})\s*/\s*(\d+)(?!\d)',value)
    celex=re.search(r'\b([023]20\d{2}[rl]\d{4}(?:-\d{8})?)\b',value)
    anz=re.search(r'\b(?:standard|schedule)\s+([\d.]+)',value)
    identifier=filters.get('identifier','').strip()
    if cfr:identifier=f'{cfr[1]} CFR '+cfr[2]
    elif celex:identifier=celex[1]
    elif eu:identifier='3'+eu[1]+'R'+eu[2].zfill(4)
    elif anz:identifier=anz[0]
    else:
        for law in ['食品表示法','食品衛生法施行規則','食品衛生法施行令','食品衛生法','食品安全基本法']:
            if law in query:identifier=law;break
    version=filters.get('version','').strip()
    identifier_country='US' if cfr else 'EU' if eu or celex else None
    if identifier_country:
        if selected and identifier_country not in selected:raise ValueError('法规编号所属地区与所选国家不一致。')
        selected=selected or {identifier_country}
    return {'countries':sorted(selected),'scope':scope,'as_of':as_of,'identifier':identifier,'version':version}

@lru_cache(maxsize=8)
def _verify_file(path,size,mtime,expected):
    with Path(path).open('rb') as source:actual=hashlib.file_digest(source,'sha256').hexdigest()
    if actual!=expected:raise ValueError('国外标准源文件已变化，请重新导入，避免使用过期索引。')
    return True

def connect():
    if not DB_PATH.exists():return None
    if (ROOT/'.building').exists():raise ValueError('国外标准知识库正在更新，请稍后重试。')
    con=sqlite3.connect(DB_PATH.as_uri()+'?mode=ro',uri=True);con.row_factory=sqlite3.Row
    try:
        meta=dict(con.execute('SELECT key,value FROM metadata'))
        if meta.get('config_hash')!=CONFIG_HASH:raise ValueError('国外标准索引配置已变化，请重新导入。')
        manifest=json.loads((ROOT/'manifest.json').read_text())
        if meta.get('corpus_hash')!=manifest.get('corpus_hash'):raise ValueError('国外标准索引与资料清单不匹配。')
        for row in con.execute("SELECT path,sha256 FROM source_files WHERE path IN ('rag/documents.jsonl','reference/source_records.jsonl')"):
            path=ROOT/'source_pack'/row[0];stat=path.stat()
            _verify_file(str(path),stat.st_size,stat.st_mtime_ns,row[1])
    except Exception:con.close();raise
    return con

def summary():
    con=connect()
    if con is None:return {'chunks':0,'parents':0,'regions':{}}
    try:return json.loads(con.execute("SELECT value FROM metadata WHERE key='summary'").fetchone()[0])
    finally:con.close()

def catalog(country='',query='',offset=0,limit=100):
    con=connect()
    if con is None:return 0,[]
    conditions=[];args=[]
    if country:
        conditions.append("json_extract(p.payload,'$.country_code')=?");args.append(country)
    if query.strip():
        conditions.append("(instr(lower(json_extract(p.payload,'$.title')),lower(?))>0 OR instr(lower(json_extract(p.payload,'$.regulation_number')),lower(?))>0 OR instr(lower(json_extract(p.payload,'$.section_number')),lower(?))>0)")
        args.extend([query.strip()]*3)
    where=' AND '.join(conditions or ['1=1'])
    try:
        total=con.execute('SELECT count(*) FROM parents p WHERE '+where,args).fetchone()[0]
        rows=con.execute("SELECT p.id,json_extract(p.payload,'$.country_code') AS country,json_extract(p.payload,'$.title') AS title,json_extract(p.payload,'$.regulation_number') AS regulation,json_extract(p.payload,'$.section_number') AS section,json_extract(p.payload,'$.version_as_of') AS version,json_extract(p.payload,'$.current_version_review_status') AS review,(SELECT count(*) FROM chunks c WHERE c.record_id=p.id) AS indexed_chunks FROM parents p WHERE "+where+' ORDER BY country,regulation,section,p.id LIMIT ? OFFSET ?',args+[min(200,max(1,int(limit))),max(0,int(offset))]).fetchall()
        return total,[dict(r) for r in rows]
    finally:con.close()

def parent_record(record_id):
    con=connect()
    if con is None:raise ValueError('国外资料尚未导入。')
    try:row=con.execute('SELECT payload FROM parents WHERE id=?',(record_id,)).fetchone()
    finally:con.close()
    if row is None:raise ValueError('未找到该原始记录。')
    record=json.loads(row[0])
    if hashlib.sha256(record['full_text'].encode()).hexdigest()!=record['content_hash'].removeprefix('sha256:'):raise ValueError('原始记录文字校验失败。')
    return record

def search(query,limit=4,filters=None):
    spec=constraints(query,filters)
    if spec['scope']=='china' or spec['countries']==['CN']:return []
    con=connect()
    if con is None:return []
    conditions=[];params=[]
    if spec['countries']:
        codes=set(spec['countries'])-{'CN'}
        if 'AU' in codes or 'NZ' in codes:codes.add('AU_NZ')
        if not codes:con.close();return []
        conditions.append('c.country IN ('+','.join('?' for _ in codes)+')');params.extend(sorted(codes))
    if spec['as_of']:
        conditions.append("((c.effective_date<>'' AND c.effective_date<=?) OR (c.effective_date='' AND c.version_date<>'' AND c.version_date<=?))")
        params.extend([spec['as_of']]*2)
    if spec['version']:
        conditions.append('(c.version_date=? OR c.version_label=?)');params.extend([spec['version']]*2)
    if spec['identifier']:
        ident=norm(spec['identifier']);cfr=re.fullmatch(r'(\d+) cfr (\d+(?:\.\d+)?)',ident)
        if cfr:
            conditions.append("c.regulation=?");params.append(f'{cfr[1]} cfr part {cfr[2].split(".")[0]}')
            if '.' in cfr[2]:conditions.append('c.section=?');params.append(cfr[2])
        else:
            conditions.append('(c.regulation=? OR c.record_id LIKE ?)');params.extend([ident,'%'+ident+'%'])
    topics=topic_keys(query)
    stop={'the','of','in','is','what','are','for','a','an','and','to','eu','usa','us','cfr','standard','please','limit','limits'}
    raw=[t for t in tokens(query).split() if t not in stop and not t.isdigit()]
    meaningful=[t for t in raw if len(t)>1 and t not in {'美国','欧盟','日本','韩国','澳新','中国','标准','规定','要求','多少','什么','国外','查找','查询','现行','食品'}]
    topic_match=' OR '.join('"topic'+t+'"' for t in topics)
    # Focus on analytes before commodity terms; avoid matches to unrelated rice/corn provisions.
    analytes=[t for t in topics if t not in {'rice','maize','wheat','peanut','oil','cereal','sampling','storage','labelling'}]
    match=' OR '.join('"topic'+t+'"' for t in analytes) or topic_match or ' OR '.join('"'+t+'"' for t in dict.fromkeys(meaningful[:25]))
    where=' AND '.join(conditions or ['1=1'])
    try:
        if not match and not spec['identifier']:return []
        select='SELECT c.* FROM chunks c'
        if match:
            found=list(con.execute(select+' JOIN chunks_fts ft ON ft.id=c.id WHERE chunks_fts MATCH ? AND '+where+' ORDER BY bm25(chunks_fts,0,5,2,1) LIMIT 800',[match]+params))
        else:found=[]
        if not found and spec['identifier']:
            found=list(con.execute(select+' WHERE '+where+' ORDER BY c.ordinal LIMIT 100',params))
        def rank(r):
            m=json.loads(r['payload'])['metadata'];body=norm(m.get('source_text',''));title=norm(m.get('title',''))
            score=sum(4 for t in topics if t in topic_keys(title))+sum((7 if t in {'rice','maize','wheat','peanut','oil','cereal'} else 2) for t in topics if t in topic_keys(body))
            if analytes and ('限量' in title or 'maximum level' in title):score+=12
            if any(t in analytes for t in ['aflatoxin','don','ota','zen','fumonisin']) and '真菌毒素' in title:score+=8
            if any(t in analytes for t in ['cadmium','lead','arsenic','mercury']) and '污染物限量' in title:score+=8
            if '限量' in query and '限量' in title:score+=4
            if m.get('content_kind')=='table':score+=1
            return -score
        found.sort(key=rank)
        # Bound duplicate fragments from the same original block.
        results=[];seen=set();per_reg={}
        for r in found:
            m=json.loads(r['payload'])['metadata']
            # Long single-block HTML sources contain many different clauses.
            key=(r['record_id'],m.get('source_block_index'),m['source_char_start']//2000)
            if key in seen:continue
            reg=(r['country'],r['regulation'])
            if not spec['identifier'] and per_reg.get(reg,0)>=2:continue
            seen.add(key);per_reg[reg]=per_reg.get(reg,0)+1
            item=dict(r);item['parent_payload']=con.execute('SELECT payload FROM parents WHERE id=?',(r['record_id'],)).fetchone()[0]
            results.append(_doc(item,spec))
            if len(results)>=max(1,min(limit,30)):break
        return results
    finally:con.close()

def _doc(row,spec):
    doc=json.loads(row['payload']);parent=json.loads(row['parent_payload']);m=doc['metadata']
    if m['country_code']!=row['country'] or parent['country_code']!=row['country'] or doc['record_id']!=row['record_id'] or norm(m.get('regulation_number') or '')!=row['regulation']:
        raise ValueError('国外标准索引属性与源记录不一致，请重新导入。')
    if hashlib.sha256(doc['text'].encode()).hexdigest()!=doc['content_hash'].removeprefix('sha256:'):raise ValueError('国外标准文字校验失败。')
    if hashlib.sha256(parent['full_text'].encode()).hexdigest()!=parent['content_hash'].removeprefix('sha256:'):raise ValueError('国外标准父记录校验失败。')
    blocks={b['block_index']:b for b in parent['content_blocks']}
    idx=m.get('source_block_index');block=blocks.get(idx)
    if not block or block['text'][m['source_char_start']:m['source_char_end']]!=m['source_text']:raise ValueError('国外标准片段无法回查原文。')
    # Preserve the exact retrieved fragment; complete the same block when short enough.
    parts=[m['source_text']];used={idx}
    start,end=m['source_char_start'],m['source_char_end']
    heading=preceding_heading(block['text'],start)
    if heading:parts.append('[同一原文块最近的分析物表头]\n'+heading['text'])
    if start>0 or end<len(block['text']):
        before=block['text'][max(0,start-1700):start]
        after=block['text'][end:end+1700]
        parts=(['[同一原文块最近的分析物表头]\n'+heading['text']] if heading else [])+['[命中条款]\n'+m['source_text'],'[同一原文块的后文]\n'+after,'[同一原文块的前文]\n'+before]
    indices=m.get('context_block_indices') or [idx-1,idx,idx+1]
    for number in indices:
        b=blocks.get(number)
        if b and number not in used and sum(map(len,parts))+len(b['text'])<7000:
            parts.append('[关联原文 '+str(number)+']\n'+b['text']);used.add(number)
    location=m.get('source_locator','')
    source=parent.get('source',{});url=m.get('source_official_text_url') or source.get('official_text_url') or next((s for s in doc['source_refs'] if s.startswith('http')), '')
    info={'doc_id':doc['doc_id'],'record_id':doc['record_id'],'country_code':m['country_code'],'country':REGIONS.get(m['country_code'],m['country_code']), 'regulation_number':m.get('regulation_number',''),'section':m.get('section_number') or location,'location':location,'version_as_of':m.get('version_as_of'), 'effective_date':m.get('effective_date'),'version_date_basis':m.get('version_date_basis'),'status':m.get('current_status'),'source_refs':doc['source_refs'],'text_sha256':doc['content_hash'],'retrieval_filters':spec,'context_blocks':sorted(used),'layout_review':m.get('table_layout_review_status')}
    text='\n\n'.join(parts)
    return {'id':doc['doc_id'],'title':info['country']+' · '+str(info['regulation_number'])+' · '+str(m.get('title','')),'url':url,'text':text,'kind':'国外法规原文','provider':'FoodSeek国外标准知识库','published':m.get('effective_date') or '', 'retrieved':'2026-11-18 来源快照','sha256':hashlib.sha256(text.encode()).hexdigest(),'source_ref':location,'foreign_standard':info}

def get_document(doc_id):
    con=connect()
    if con is None:raise ValueError('国外标准尚未导入。')
    try:
        row=con.execute('SELECT c.*,p.payload AS parent_payload FROM chunks c JOIN parents p ON p.id=c.record_id WHERE c.id=?',(doc_id,)).fetchone()
        if row is None:raise ValueError('未找到该条款。')
        return _doc(row,{})
    finally:con.close()

def original_file(doc_id):
    con=connect()
    if con is None:raise ValueError('国外标准尚未导入。')
    try:
        row=con.execute('SELECT c.payload,p.payload AS parent_payload FROM chunks c JOIN parents p ON p.id=c.record_id WHERE c.id=?',(doc_id,)).fetchone()
        if row is None:raise ValueError('未找到该条款。')
        doc=json.loads(row['payload']);parent=json.loads(row['parent_payload'])
        path=doc['metadata'].get('source_pdf_path') or parent.get('source',{}).get('archive_path')
        if not path:return json.dumps(parent,ensure_ascii=False,indent=2).encode(),doc_id.replace('/','_').replace(':','_')+'.json'
        target=(ROOT/'source_pack'/path).resolve();base=(ROOT/'source_pack').resolve()
        if not target.is_relative_to(base):raise ValueError('原文路径无效。')
        expected=con.execute('SELECT sha256 FROM source_files WHERE path=?',(path,)).fetchone()
        data=target.read_bytes()
        if expected is None or hashlib.sha256(data).hexdigest()!=expected[0]:raise ValueError('原始文件校验失败，请重新导入。')
        return data,target.name
    finally:con.close()
