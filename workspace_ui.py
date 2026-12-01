from __future__ import annotations

import hashlib
import io
import json
from tempfile import TemporaryDirectory
import re
from urllib.parse import urlsplit
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

from grain_agent import model, monitoring, research, store, chat_features, standards_library
from grain_agent import reports, compliance, report_ui
from grain_agent import foreign_library, db_dialog, sensory_ui, services, neo4j_ui, home
from grain_agent.library_paths import local_library_directory

st.set_page_config(page_title="食安智研 · 在线研究助手", page_icon="🌾", layout="wide")
if st.query_params.get("node") == "1":
    from grain_agent.node_session import render
    render()
    st.stop()

default_local = model.DEFAULT_MODEL in services.models()
config=st.session_state.setdefault("config",{"provider":"本地 Qwen" if default_local else "DeepSeek API","model":model.DEFAULT_MODEL if default_local else model.DEEPSEEK_DEFAULT_MODEL,"base_url":model.DEEPSEEK_BASE_URL,"api_key":"","deepseek_key":""})
local_library = local_library_directory()
if local_library is None:
    if 'library_directory' not in st.session_state:
        st.session_state.library_directory = TemporaryDirectory(prefix='foodseek-session-')
    store.use_session_directory(Path(st.session_state.library_directory.name))
else:
    store.use_session_directory(local_library)
library_label = "本机资料库" if local_library else "本次会话资料库"
shared_library = services.shared_library()

graph_settings = services.graph_settings(config.get("graph_password", ""))
graph_ready = bool(graph_settings and (graph_settings.get("relay") or graph_settings.get("password")))

st.markdown("""<style>
.stApp{background:#f7f8f3;color:#183e32;font-family:'Noto Sans SC',sans-serif}
[data-testid=stSidebar]{background:#edf1e8;border-right:1px solid #dbe3d5}
h1,h2,h3{color:#173f32!important;letter-spacing:-.025em}
.eyebrow{font-size:12px;letter-spacing:.18em;color:#6b8068;margin-bottom:12px}
.hero{padding:24px 0 20px;border-bottom:1px solid #dce4d7;margin-bottom:26px}
.hero h1{font-size:38px;margin:0 0 12px}.hero p{color:#637464;line-height:1.8;margin:0}
.stButton>button[kind=primary]{background:#245b43;border-color:#245b43}
[data-testid=stMetric]{background:white;border:1px solid #e2e8dd;border-radius:14px;padding:18px}
.stChatMessage{background:white;border:1px solid #e2e8dd;border-radius:14px}
.note{font-size:13px;color:#718170;line-height:1.8}
#MainMenu{visibility:hidden}footer{visibility:hidden}
</style>""", unsafe_allow_html=True)


def source_cards(evidence, key_prefix="sources"):
    for index, doc in enumerate(evidence):
        with st.expander(f"[{doc.get('source_id', index+1)}] {doc['title']}"):
            st.caption(f"{doc['kind']} · {doc['provider']} · 发布：{doc.get('published') or '未知'} · 获取：{doc.get('retrieved','未知')}")
            if doc['url'].startswith(("https://", "http://")):
                st.link_button("打开原始来源 ↗", doc['url'])
            st.text(doc.get("excerpt") or doc["text"][:2500])
            if doc.get("sha256"):
                st.caption("文字 SHA256："+doc["sha256"])
            if doc.get('standard'):
                render_standard_source(doc['standard'],key_prefix+'_'+str(index))
            if doc.get('foreign_standard'):
                render_foreign_source(doc['foreign_standard'],key_prefix+'_'+str(index))


with st.sidebar:
    st.markdown("## 🌾 食安智研")
    st.caption("食品安全研究助手")
    st.divider()
    page = st.radio("工作空间", ["首页", "研究助手", "资料库", "检测报告解析", "标准符合性核对", "机器学习模型", "孪生试验", "连接设置"],
                    key="workspace_page", label_visibility="collapsed")
    if page != "首页":
        st.divider()
    model_status = st.container()


def connection_fingerprint(settings):
    values=[settings.get(name,"") for name in ("provider","base_url","model","api_key")]
    if settings.get("provider")=="DeepSeek API":
        values=["DeepSeek API",model.DEEPSEEK_BASE_URL,settings.get("model",""),settings.get("deepseek_key","")]
    return hashlib.sha256(json.dumps(values,ensure_ascii=False).encode()).hexdigest()


def hero(kicker, title, subtitle):
    heading = f'<h1>{title}</h1>' if title else ''
    st.markdown(f'<div class="hero"><div class="eyebrow">{kicker}</div>{heading}<p>{subtitle}</p></div>', unsafe_allow_html=True)


def render_standard_source(info,key):
    st.caption(info['standard_no']+' · PDF第'+str(info['pdf_page'])+'页 · '+info['version_status']+' · 实施日期 '+info['implementation_date']+' · '+info['extraction'])
    if info.get('section'):st.caption('页面章节：'+info['section'])
    if info.get('is_amendment'):st.caption('本页为修改单，需与正文配合阅读。')
    if info.get('ocr_confidence') is not None and info['ocr_confidence']<.7:st.caption('本页OCR置信度偏低，数值与单位请以原PDF为准。')
    if info.get('shared'):
        return
    try:
        data,name=standards_library.pdf_bytes(info['file_id'])
        st.download_button('下载标准原文PDF',data,name,'application/pdf',key='standard_pdf_'+key)
    except (ValueError,OSError) as exc:st.caption(str(exc))


def render_answer(message,index):
    st.markdown(message['content'])
    if message.get('notes'):
        for note in message['notes']:st.caption(note)
    if message.get('trace'):
        with st.expander('模型查库过程'):
            for entry in message['trace']:
                st.text(entry)
    if message.get('sources'):
        with st.expander('本轮参考资料（'+str(len(message['sources']))+'）'):
            for source in message['sources']:
                st.markdown('**['+source['source_id']+'] '+source['title']+'**')
                st.caption(source['kind'])
                if source.get('url','').startswith(('https://','http://')):st.link_button('打开来源',source['url'])
                if source.get('standard'):render_standard_source(source['standard'],str(index)+'_'+source['source_id'])
                if source.get('foreign_standard'):render_foreign_source(source['foreign_standard'],str(index)+'_'+source['source_id'])
                if source.get('knowledge_graph'):
                    neo4j_ui.render_source(source['knowledge_graph'],str(index)+'_'+source['source_id'])
                if source.get('record'):
                    meta=source['record']
                    st.caption(f"{meta['record_id']} · 版本 {meta['version_as_of']} · 审核 {meta['current_version_review_status']} · 原文字符 {meta['char_range']}")
                st.text(source['excerpt'])
    st.iframe(chat_features.action_widget(message['content']),height=65,alt="复制回答和系统分享")
    left,right=st.columns(2)
    left.download_button('导出文字',message['content'],'回答.txt','text/plain',key='answer_txt_'+str(index))
    right.download_button('导出转发文件',chat_features.share_html(message['content'],message.get('question','')),'问答分享.html','text/html',key='answer_html_'+str(index))


def render_foreign_source(info,key):
    st.caption(info['country']+' · '+str(info['regulation_number'])+' · '+str(info['section']))
    st.caption('版本快照：'+str(info.get('version_as_of') or '未知')+'；实施日期：'+str(info.get('effective_date') or '未知')+'。快照日期不等于实施日期，需核实实际适用性。')
    if info.get('layout_review'):st.caption('原表布局复核状态：'+str(info['layout_review']))
    st.caption('原文位置：'+info.get('location','')+'；引用来源：'+str(info.get('source_refs',[])))
    if info.get('shared'):
        return
    try:
        doc=foreign_library.get_document(info['doc_id'])
        st.text(doc['text'])
        data,name=foreign_library.original_file(info['doc_id'])
        st.download_button('下载国外条款原文件 / 父记录',data,name,key='foreign_original_'+key)
        st.download_button('下载本条证据与检索条件',json.dumps(doc,ensure_ascii=False,indent=2),'国外条款证据.json','application/json',key='foreign_evidence_'+key)
    except (ValueError,OSError) as exc:st.caption(str(exc))


if page == "首页":
    home.render()
elif page == "研究助手":
    hero("CHAT", "", "日常问答、写作、编程和科研问题，都可以直接提问。")
    chat_config=model.chat_configuration(config)
    if not st.session_state.get('foreign_rag_default_v1'):
        st.session_state['chat_use_library']=False
        st.session_state['foreign_rag_default_v1']=True
    use_library=st.checkbox("查找并参考资料库",key="chat_use_library",help="由当前模型选择检索词、查阅条款及追查原文。回答下方可展开模型查库过程。")
    library_filters=None
    if use_library:
        library=standards_library.summary()
        if library['files']:st.caption('已接入 '+str(library['files'])+' 份国标PDF，按页检索并保留来源。默认使用已实施版本；提问注明完整标准编号可查对应版本。')
        foreign=foreign_library.summary()
        if foreign['chunks']:st.caption('国外知识库：'+str(foreign['chunks'])+' 个原文片段；资料版本依据为2026-11-18来源快照。')
        if shared_library:
            st.caption(f"已连接共享标准资料库 · {shared_library['pdfs']:,} 份国标 PDF · {shared_library['foreign_chunks']:,} 个国外标准检索片段")
        elif not library['files'] and not foreign['chunks'] and local_library is None:
            st.caption("共享标准资料库当前离线。仍可查询当前会话导入的文件。")
        with st.expander('知识库检索范围与版本'):
            scope=st.selectbox('检索范围',['全部资料','中国国标','国外标准'],key='rag_scope')
            countries=st.multiselect('国家或适用地区（留空按问题识别）',list(foreign_library.REGIONS),format_func=lambda c:foreign_library.REGIONS[c],key='rag_countries')
            as_of=st.text_input('适用日期筛选（可留空，YYYY-MM-DD）',key='rag_as_of')
            version=st.text_input('指定版本或快照日期（可留空）',key='rag_version')
            st.caption('国家、编号、版本在检索前筛选；未知实施日期不会被推断为已实施。无结果时不自动换国家或版本。')
            library_filters={'scope':{'全部资料':'all','中国国标':'china','国外标准':'foreign'}[scope],'countries':countries,'as_of':as_of.strip(),'version':version.strip()}
    if graph_ready:
        use_graph, graph_filters = neo4j_ui.chat_controls(graph_settings)
    else:
        use_graph, graph_filters = False, {}
        st.checkbox("参考Neo4j知识图谱", value=False, disabled=True, help="请在连接设置中查看图谱服务状态。")
    if config.get("provider")=="本地 Qwen":
        st.caption("本轮问答由运营者的 Mac 处理；提问及选中的资料会发送给这台 Mac。")
    st.caption("点击输入框旁的附件按钮，支持图片、PDF、Word（DOCX）、Excel（XLSX）、TXT、CSV 等。单份最多 100 MB，每轮最多 5 份、合计 100 MB。远程模型会接收选定资料和附件内容。")
    if not chat_config["ready"]:st.info("在「连接设置」可选择本地 Qwen，或填写自己的 DeepSeek / OpenAI 密钥。也可以直接打开「机器学习模型」试算饮料感官分，或在「孪生试验」模拟粮温。")
    if st.button("新对话"):
        st.session_state["direct_chat_messages"]=[]
        st.session_state["direct_chat_history"]=[]
        st.rerun()
    messages=st.session_state.setdefault("direct_chat_messages",[])
    history=st.session_state.setdefault("direct_chat_history",[])
    for index,message in enumerate(messages):
        with st.chat_message(message["role"]):
            if message["role"]=="assistant":render_answer(message,index)
            else:
                st.markdown(message["content"])
                if message.get('names'):st.caption('附件：'+'、'.join(message['names']))
                for image in message.get('images',[]):st.image(image,width=320)
    submitted=st.chat_input("想问什么？可点击附件按钮上传文件",max_chars=3000 if config.get("provider")=="本地 Qwen" else 6000,disabled=not chat_config["ready"],accept_file="multiple",file_type=chat_features.FILE_TYPES,max_upload_size=100)
    if submitted:
        question=submitted if isinstance(submitted,str) else submitted.text
        files=[] if isinstance(submitted,str) else [(item.name,item.getvalue()) for item in submitted.files]
        question=question.strip() or ('请分析这些附件。' if files else '')
        if question:
            user_message={"role":"user","content":question,"names":[name for name,_ in files]}
            messages.append(user_message)
            with st.chat_message("user"):
                st.markdown(question)
                if files:st.caption('附件：'+'、'.join(name for name,_ in files))
                image_preview=st.container()
            with st.chat_message("assistant"):
                response={"role":"assistant","content":"","question":question}
                try:
                    offset=max((int(s['source_id'][1:]) for m in messages for s in m.get('sources',[]) if re.fullmatch(r'[AKG]\d+',s.get('source_id',''))),default=0)
                    turn=chat_features.prepare_turn(question,files,local=config.get('provider')=='本地 Qwen',source_offset=offset)
                    if turn['images'] and not chat_features.image_support(config):
                        raise ValueError('当前模型未启用图片识别。请切换支持图片的模型；文字附件仍可使用。')
                    if use_library or use_graph:
                        with st.spinner(chat_config["model_name"]+" 正在查询数据库…"):
                            db_dialog.retrieve_turn(turn,question,history,config,use_library,library_filters,
                                                    graph_settings if use_graph else None,graph_filters,offset)
                        response.update(trace=turn['trace'],sources=turn['sources'],notes=turn['notes'])
                    user_message['images']=list(turn['images'])
                    for image in turn['images']:image_preview.image(image,width=320)
                    if use_library and chat_features.image_support(config) and re.search('限量|限值|检出限|定量限|多少|指标|表格|单位|合格|超标',question):
                        attached=set()
                        for source in turn['sources']:
                            info=source.get('standard')
                            if not info or info.get('shared') or len(turn['images'])>=3 or len(attached)>=2:continue
                            key=(info['file_id'],info['pdf_page'])
                            if key in attached:continue
                            uri=standards_library.page_image(*key)
                            if uri:
                                turn['images'].append(uri);attached.add(key)
                                turn['prompt']+='\n随后第'+str(len(turn['images']))+'张图片是参考['+source['source_id']+']：'+info['standard_no']+'，PDF第'+str(info['pdf_page'])+'页的原文页图。请优先结合页图核对表格行列、数字、单位与脚注；无法确认时不要给出确定限值。'
                        if attached:turn.pop('db_answer',None)
                        if attached:turn['notes'].append('已将相关标准原文页图同时发送给当前识图模型，用于核对表格、数值和单位。')
                    with st.spinner(chat_config["model_name"]+" 正在回答…"):
                        options={'history':history,'settings':config}
                        if turn['images']:options['images']=turn['images']
                        answer=turn.get('db_answer') or model.chat_selected(turn['prompt'],**options)
                        if use_library or use_graph:
                            answer = db_dialog.validate_answer_citations(answer, turn, config)
                    if use_library or use_graph:
                        known={source['source_id'] for source in turn['sources']}
                        cited=set(re.findall(r'\[([AKG]\d+)\]',answer))
                        if any(k.startswith(('K','G')) for k in known) and not cited.intersection(k for k in known if k.startswith(('K','G'))):
                            turn['notes'].append('回答未标注本轮数据库原文编号，请展开参考资料核对。')
                    # Keep selected attachment text and images available for follow-up turns.
                    context=turn['prompt']
                    if turn['images']:context=[{'type':'text','text':context}]+[{'type':'image_url','image_url':{'url':uri}} for uri in turn['images']]
                    history.extend([{'role':'user','content':context},{'role':'assistant','content':answer}])
                    by_id={item['source_id']:item for item in turn['sources']}
                    def link_reference(match):
                        source=by_id.get(match.group(1));url=source.get('url','') if source else ''
                        return '['+match.group(1)+']('+url.replace(')','%29')+')' if url.startswith(('https://','http://')) else match.group(0)
                    answer=re.sub(r'\[(K\d+|A\d+)\]',link_reference,answer)
                    response.update(content=answer,sources=turn['sources'],notes=turn['notes'])
                except Exception as exc:
                    response['content']=str(exc) if isinstance(exc,ValueError) else model.describe_model_error(exc)
                render_answer(response,len(messages))
            messages.append(response)

elif page == "检测报告解析":
    report_ui.render_reports(config)

elif page == "标准符合性核对":
    report_ui.render_compliance(config)

elif page == "资料库":
    description = (
        "这里读取本机已有资料。新导入的资料会保存到同一个本机资料库。"
        if local_library else
        "可检索共享的国标和国外标准。上传文字或 PDF 后，也可在当前会话查询自己的文件。"
    )
    hero("EVIDENCE LIBRARY / 02", "让资料成为可追溯的研究积累。", description)
    library=standards_library.summary()
    foreign=foreign_library.summary()
    if shared_library:
        st.success(f"已连接共享标准资料库 · {shared_library['pdfs']:,} 份国标 PDF · {shared_library['foreign_chunks']:,} 个国外标准检索片段")
        st.caption(f"国外资料来源快照 {shared_library['foreign_snapshot'] or '日期未知'}")
        with st.form("shared_standard_lookup"):
            standard_query = st.text_input("查找共享标准原文", placeholder="例如 GB 2716-2018 或美国 21 CFR 101.9", max_chars=350)
            scope_label = st.selectbox("标准范围", ["全部标准", "中国国标", "国外标准"])
            search_standards = st.form_submit_button("查询标准")
        if search_standards and standard_query.strip():
            scope = {"全部标准":"all", "中国国标":"china", "国外标准":"foreign"}[scope_label]
            try:
                shared_matches = services.broker.request(
                    "library_search", {"query": standard_query.strip(), "limit": 8, "filters": {"scope": scope}}
                )
                if not shared_matches:
                    st.info("当前索引没有找到匹配条款。可核对标准编号或所选范围。")
                source_cards(shared_matches, key_prefix="shared")
            except ValueError as exc:
                st.error(str(exc))
    elif not local_library and not library['files'] and not foreign['chunks']:
        st.info("共享标准资料库当前离线，仍可上传和检索本次会话中的文件。")
    if foreign['chunks']:
        st.success('国外标准已接入：'+str(foreign['chunks'])+' 个检索片段，来自 '+str(foreign['indexed_parents'])+' 条父记录。')
        with st.expander('全部国外资料目录（含未进入检索的原始记录）',expanded=True):
            st.caption('完整保留13397条来源记录，包含法规条款、标准、分页和摘录，并非13397份独立标准。目录展示不代表法规已通过现行性审核。')
            a,b=st.columns(2)
            country=a.selectbox('目录国家或地区',['']+list(foreign['regions']),format_func=lambda code:foreign_library.REGIONS.get(code,'全部国家和地区'),key='foreign_catalog_country')
            query=b.text_input('目录标题、法规编号或条款编号',key='foreign_catalog_query')
            total,_=foreign_library.catalog(country,query,limit=1)
            page_count=max(1,(total+99)//100)
            # A filter change starts at the first page.
            filter_id=hashlib.sha256((country+'|'+query).encode()).hexdigest()[:12]
            catalog_page=st.number_input('目录页码（每页100条）',min_value=1,max_value=page_count,value=1,step=1,key='foreign_catalog_page_'+filter_id)
            _,entries=foreign_library.catalog(country,query,offset=(catalog_page-1)*100)
            st.caption('共 '+str(total)+' 条记录 · 第 '+str(catalog_page)+'/'+str(page_count)+' 页')
            if entries:
                st.dataframe(pd.DataFrame([{'国家/地区':foreign_library.REGIONS.get(r['country'],r['country']),'法规编号':r['regulation'],'条款编号':r['section'],'标题':r['title'],'版本标记':r['version'],'已索引片段数':r['indexed_chunks'],'复核状态':r['review']} for r in entries]),hide_index=True,width='stretch')
                chosen=st.selectbox('选择本页记录查看完整原文',entries,format_func=lambda r:str(r['regulation'])+' · '+str(r['section'] or '')+' · '+r['title'],key='foreign_catalog_record_'+filter_id+'_'+str(catalog_page))
                record=foreign_library.parent_record(chosen['id'])
                if not chosen['indexed_chunks']:st.info('该记录已保存，但尚未进入问答检索索引；可在这里查看原文。')
                st.caption('复核状态：'+str(chosen['review'] or '未知')+'；版本标记不一定是实施日期，实际适用性需核实。')
                with st.expander('展开所选记录原文'):
                    st.text(record['full_text'])
                st.download_button('下载所选完整原始记录',json.dumps(record,ensure_ascii=False,indent=2),chosen['id'].replace('/','_')+'.json','application/json',key='foreign_catalog_download')
                source=record.get('source') or {}
                url=source.get('official_text_url') or source.get('pdf_url') or source.get('current_version_url')
                if url and url.startswith(('https://','http://')):st.link_button('打开该记录的来源网页',url)
            else:st.info('该筛选条件下没有目录记录，请修改关键词或国家。')
        with st.expander('国外知识库导入统计与查询'):
            st.dataframe(pd.DataFrame([{'国家/适用地区':foreign_library.REGIONS.get(c,c),'原文片段数':n} for c,n in foreign['regions'].items()]),hide_index=True)
            st.caption('共保留 '+str(foreign['parents'])+' 条父记录及原始文件；待复核材料未作为新增检索片段发布。采用本地关键词检索和中外文术语扩展。')
            fq=st.text_input('查找国外原文条款',placeholder='例如：欧盟 黄曲霉毒素；21 CFR 117.3',key='foreign_library_query')
            if fq:
                try:
                    docs=foreign_library.search(fq,limit=6)
                    if not docs:st.info('未找到匹配条款。请检查国家、编号、版本和术语；无结果不表示没有监管要求。')
                    for i,doc in enumerate(docs):
                        st.markdown('**'+doc['title']+'**')
                        render_foreign_source(doc['foreign_standard'],'library_'+str(i))
                except (ValueError,OSError) as exc:st.error(str(exc))
    if library['files']:
        st.success('国标资料库已接入：'+str(library['files'])+' 份PDF、'+str(library['pages'])+' 页。研究助手勾选“查找并参考资料库”即可调用。')
        with st.expander('查看已导入的国家标准'):
            entries=standards_library.list_files()
            st.dataframe(pd.DataFrame([{'标准编号':item['standard_no'],'名称':item['title'],'实施日期':item['effective_date'],'状态':standards_library.status_for(item)} for item in entries]),hide_index=True,width='stretch')
            picked=st.selectbox('选择标准下载原文',entries,format_func=lambda item:item['standard_no']+' '+item['title'],key='library_standard_file')
            data,name=standards_library.pdf_bytes(picked['id'])
            st.download_button('下载所选标准原文',data,name,'application/pdf',key='library_standard_download')
        st.caption('这批国标已完成文字提取和必要的本机OCR；下方为原有网页及手动导入资料。')
    with st.form("online_lookup"):
        keywords = st.text_input("搜索公开网页和论文摘要", max_chars=240)
        search = st.form_submit_button("联网查找")
    if search and keywords.strip():
        with st.spinner("正在查找公开来源…"):
            records, warnings, _ = research.collect(keywords.strip(), read_pages=False)
        for warning in warnings:
            st.caption(warning)
        for record in records:
            store.save_document(record)
        st.info(f"本轮找到 {len(records)} 条公开来源，可在下方核对。")
    with st.container():
        uploaded=st.file_uploader("导入本地资料（最多 10 MB）",type=["txt","md","pdf"],key="document_upload")
        if uploaded and st.button("保存到"+library_label):
            data=uploaded.getvalue()
            try:
                if len(data)>10_000_000:
                    raise ValueError("文件超过 10 MB 上限。")
                if uploaded.name.lower().endswith(".pdf"):
                    from pypdf import PdfReader
                    reader=PdfReader(io.BytesIO(data))
                    if len(reader.pages)>150:
                        raise ValueError("初步版本每份 PDF 最多 150 页。")
                    pages=[page.extract_text() or "" for page in reader.pages]
                    content="\n\n".join(f"[第{i+1}页]\n"+text for i,text in enumerate(pages))
                    kind="本地 PDF 文字"
                    if len("".join(pages).strip())<100:
                        raise ValueError("PDF 没有足够可提取文字，扫描件请先进行 OCR。")
                else:
                    content=data.decode("utf-8-sig")
                    kind="本地文字资料"
                if len(content)>1_000_000:
                    raise ValueError("文字超过 100 万字处理上限，请拆分文件。")
                identity=hashlib.sha256(data).hexdigest()
                doc={"title":uploaded.name,"url":"local-document:"+identity,"text":content,"kind":kind,"provider":"用户导入","source_ref":uploaded.name}
                store.save_document(doc)
                st.success("已保存到"+library_label+"。")
            except Exception as exc:
                st.error(str(exc) if isinstance(exc,(ValueError,UnicodeError)) else f"文件读取失败（{type(exc).__name__}）。")
    st.divider()
    query=st.text_input("检索"+library_label,placeholder="输入关键词，例如：玉米 黄曲霉毒素")
    docs=store.search_local(query,limit=30) if query else store.list_documents()
    st.caption(f"当前显示 {len(docs)} 条。资料可能包含同一来源在不同时间取得的不同版本。")
    source_cards(docs)

elif page == "机器学习模型":
    sensory_ui.render()

elif page == "孪生试验":
    hero("DIGITAL TWIN SANDBOX / 04", "在虚拟试验中比较候选方案。", "使用简化的集中参数热湿交换模型，观察外界条件与交换速率改变时的响应。")
    st.info("这是未标定的机理演示模型，尚未连接实体仓、在线状态校正或真实设备；不能据此声称已实现完整数字孪生或现场调控。")
    a,b,c=st.columns(3)
    initial_temp=a.number_input("初始粮温（℃）",value=28.0,min_value=-20.0,max_value=70.0)
    ambient_temp=b.number_input("外界温度（℃）",value=18.0,min_value=-20.0,max_value=70.0)
    moisture=c.number_input("初始含水率（%）",value=14.5,min_value=0.1,max_value=50.0)
    a,b,c=st.columns(3)
    equilibrium=a.number_input("假设平衡含水率（%，需实验标定）",value=13.0,min_value=0.1,max_value=50.0)
    exchange=b.number_input("热交换系数（1/h，试验参数）",value=.05,min_value=.001,max_value=1.0,format="%.3f")
    duration=c.slider("模拟时长（小时）",6,96,48)
    result=monitoring.twin_scenarios(initial_temp,ambient_temp,moisture,equilibrium,duration,exchange)
    left,right=st.columns(2)
    left.plotly_chart(px.line(result,x="小时",y="温度（℃）",color="方案"),width="stretch")
    right.plotly_chart(px.line(result,x="小时",y="含水率（%）",color="方案"),width="stretch")
    st.dataframe(result.groupby("方案",sort=False).tail(1).reset_index(drop=True),width="stretch")
    st.caption("方程：dT/dt = −k(T−T外界)；dM/dt = −0.25k(M−M平衡)。三种方案仅用假设系数区分，尚未考虑结露、呼吸热、空间分布、能耗及设备约束。")
    st.download_button("下载试验结果",result.to_csv(index=False).encode("utf-8-sig"),"简化热湿模拟.csv","text/csv")

else:
    hero("CONNECTIONS / 05", "选择你的回答模型。", "研究助手会直接调用这里选择的模型，支持本地 Qwen、DeepSeek 和 OpenAI。问题、选中的资料和近期对话会发送给所选服务商。")
    providers=["DeepSeek API","OpenAI API","本地 Qwen"]
    previous_provider=config["provider"]
    provider=st.selectbox("回答方式",providers,index=providers.index(config["provider"]),key="_provider")
    if provider != previous_provider:
        config.setdefault("provider_models",{})[previous_provider]=config["model"]
        default_name=model.DEEPSEEK_DEFAULT_MODEL if provider=="DeepSeek API" else model.OPENAI_DEFAULT_MODEL if provider=="OpenAI API" else model.DEFAULT_MODEL if provider=="本地 Qwen" else ""
        config["model"]=config.get("provider_models",{}).get(provider,default_name)
        st.session_state.pop("_model_name",None)
    config["provider"]=provider
    if provider=="本地 Qwen":
        config["model"]=model.DEFAULT_MODEL
        st.caption("问题、选定的附件文字和对话历史将发往运营者的 Mac 进行推理。")
        if st.button("测试 Qwen 连接"):
            names=model.list_models()
            if config["model"] in names:
                st.success("已连接 "+config["model"])
            else:
                st.warning("服务离线或模型名称不匹配。")
    elif provider=="DeepSeek API":
        config["model"]=st.text_input("DeepSeek 模型名称",value=config["model"],key="_model_name")
        config["deepseek_key"]=st.text_input("DeepSeek API 密钥（仅当前页面会话）",value=config.get("deepseek_key",""),type="password",key="_deepseek_key")
        st.caption("官方接口：https://api.deepseek.com。返回研究助手即可直接开始对话。")
        st.info("问题和最近的对话历史会发送给 DeepSeek，并按 API 使用量计费。密钥不会写入对话记录。")
        if st.button("测试 DeepSeek 连接（不生成回答）"):
            try:
                model.check_compatible_connection(model.DEEPSEEK_BASE_URL,config["deepseek_key"],config["model"])
                st.session_state["compatible_check"]={"fingerprint":connection_fingerprint(config),"ok":True}
                st.success("DeepSeek 接口与模型已验证。返回研究助手开始对话；实际生成需要可用余额。")
            except Exception as exc:
                st.session_state["compatible_check"]={"fingerprint":connection_fingerprint(config),"ok":False}
                st.error(model.describe_model_error(exc))
    elif provider=="OpenAI API":
        config["model"]=st.text_input("OpenAI 模型名称",value=config["model"],key="_model_name")
        config["openai_key"]=st.text_input("OpenAI API 密钥（仅当前页面会话）",value=config.get("openai_key",""),type="password",key="_openai_key")
        st.caption("通过 OpenAI 官方 Responses API 生成回答；模型是否可用取决于你的 API 账户。")
        st.info("对话时，问题和最近的对话历史会发往 OpenAI。API 计费与 ChatGPT 订阅分开；密钥不写入研究记录。")
        st.link_button("管理 OpenAI API 密钥 ↗","https://platform.openai.com/api-keys")
        if st.button("测试 OpenAI 连接（不生成回答）"):
            try:
                model.check_openai_connection(config.get("openai_key",""),config["model"])
                st.success("已验证 API 密钥与该模型的访问权限。实际生成仍需可用配额。")
            except Exception as exc:
                status=getattr(getattr(exc,"response",None),"status_code",None)
                messages={401:"密钥无效或已失效，请重新填写。",403:"该账户或密钥没有访问权限。",404:"没有找到该模型，或该账户无权使用。",429:"服务限流或额度不足，请查看 API 账户状态。"}
                st.error(str(exc) if isinstance(exc,ValueError) else messages.get(status,"连接未完成，请检查网络和 API 账户状态。"))


    if services.local_mode():
        config["graph_password"]=st.text_input("本机 Neo4j 密码（当前会话）",type="password",value=config.get("graph_password",""),key="_local_graph_password")
    settings=services.graph_settings(config.get("graph_password",""))
    if settings and (settings.get("relay") or settings.get("password")):
        neo4j_ui.settings_panel(settings)
    else:
        st.subheader("Neo4j知识图谱")
        st.info("请填写本机 Neo4j 密码。" if services.local_mode() else "Mac 图谱服务离线，或尚未完成数据库认证。")

# Render after settings widgets so this label reflects the latest selection.
if page == "首页":
    st.stop()
with model_status:
    st.caption("执行引擎" if page=="机器学习模型" else "当前回答模型")
    active_provider=config.get("provider","本地 Qwen")
    active_model=config.get("model","")
    if page=="机器学习模型":
        st.info("饮料感官神经网络")
    elif active_provider=="本地 Qwen":
        local_models=model.list_models()
        if active_model in local_models:
            st.success("本地 Qwen · "+active_model)
        else:
            st.warning("本地模型服务未连接")
    elif active_provider in ("兼容模型接口","DeepSeek API"):
        try:
            host=(urlsplit(config.get("base_url","").strip()).hostname or "").lower()
        except ValueError:
            host=""
        service="DeepSeek" if active_provider=="DeepSeek API" or host=="api.deepseek.com" else "兼容接口"
        checked=st.session_state.get("compatible_check",{})
        verified=checked.get("ok") and checked.get("fingerprint")==connection_fingerprint(config)
        if verified:
            st.success(service+" · "+active_model+"（接口已验证）")
        else:
            st.info("已选择 "+service+" · "+(active_model or "待填写模型")+"（待测试）")
    elif active_provider=="OpenAI API":
        st.info("已选择 OpenAI · "+active_model)
    else:
        st.info("资料摘录模式")
