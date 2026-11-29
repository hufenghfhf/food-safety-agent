import json
import streamlit as st
from . import neo4j_graph as graph

def settings_panel(settings):
    st.divider()
    st.subheader('Neo4j知识图谱')
    st.caption('读取部署者配置的 '+settings['database']+' 图谱。')
    if st.button('测试知识图谱连接',key='kg_test_connection'):
        try:
            counts=graph.check_connection(settings)
            st.session_state['kg_connection_check']={'fingerprint':graph.fingerprint(settings),'counts':counts}
            st.success('已读取数据库 '+settings['database']+'。')
        except ValueError as exc:
            st.session_state.pop('kg_connection_check',None);st.error(str(exc))
    checked=st.session_state.get('kg_connection_check',{})
    if checked.get('fingerprint')==graph.fingerprint(settings):
        c=checked['counts']
        st.write('微生物三份资料：'+str(c.get('microbe_blocks',0))+'块；BAM-4整理记录：'+str(c.get('bam04_records',0))+'；BAM-4全文块：'+str(c.get('bam04_fulltext_blocks',0)))
        st.write('新增FS-CHUNK资料：'+str(c.get('fs_chunks',0))+'条（主体/归档 '+str(c.get('fs_primary',0))+'；派生 '+str(c.get('fs_derived',0))+'）；文档 '+str(len(c.get('fs_documents') or []))+'份')
        st.write('可选择的图谱文档 '+str(len(graph.document_options(c))-1)+' 份')
        with st.expander('测试知识图谱检索'):
            options=graph.document_options(c)
            document=st.selectbox('测试文档',list(options),format_func=options.__getitem__,key='kg_preview_doc')
            query=st.text_input('测试问题',key='kg_preview_query',placeholder='例如 21 CFR 101.7 的包装净含量标示')
            if st.button('检索原文证据',key='kg_test_retrieval',disabled=not query.strip()):
                try:
                    result=graph.retrieve(query,settings,{'document':document})
                    for entry in result['sources']:
                        info=entry['knowledge_graph']
                        st.markdown('**['+entry['source_id']+'] '+info['filename']+'**')
                        render_source(info,'preview_'+entry['source_id'])
                        st.text(info['text'])
                    if not result['sources']:st.info('本次没有返回原文证据。')
                    for note in result['notes']:st.caption(note)
                except ValueError as exc:st.error(str(exc))
        st.caption('其中需跟进 '+str(c.get('fs_requires_followup',0))+'条。检索会排除目录、页眉、纯定位节点及参考文献记录；统计总数不等于可独立采用的监管要求数量。')
    st.caption('填写后返回研究助手，勾选“参考Neo4j知识图谱”。默认包含待审核证据；可在提问前限定文档或仅使用已审核证据。')

def chat_controls(settings):
    use=st.checkbox('参考Neo4j知识图谱',key='chat_use_graph',value=False,
                    help='读取图中原文、脚注及上下文，交给当前选择的模型回答。')
    filters={}
    if use:
        if not settings.get('relay') and not settings.get('password'):st.info('请先在连接设置中测试 Neo4j 连接。')
        with st.expander('知识图谱范围与证据状态',expanded=True):
            checked=st.session_state.get('kg_connection_check',{})
            options=graph.document_options(checked.get('counts',{}) if checked.get('fingerprint')==graph.fingerprint(settings) else {})
            filters['document']=st.selectbox('图谱文档范围',list(options),format_func=options.__getitem__,key='kg_document')
            filters['approved_only']=st.checkbox('仅使用已核对原版或已审核的证据',value=False,key='kg_approved_only')
            filters['include_followup']=st.checkbox('包含需跟进的证据（存在识别或范围疑点）',value=False,key='kg_include_followup')
            if filters['document']=='FDA-EAM-4.10':
                filters['method_part']=st.selectbox('EAM 4.10适用部分',['','fruit_juice','wine'],format_func=lambda x:{'':'按问题识别或全部','fruit_juice':'果汁正文','wine':'葡萄酒附录'}[x],key='kg_method_part')
            filters['keywords']=st.text_input('图谱检索词（可留空）',key='kg_keywords',help='例如lead action level、inorganic arsenic、coagulase clot；支持英文术语和法规编号。留空时按问题检索。')
            st.caption('当前图谱为美国资料。默认跳过requires_followup疑点证据；EAM 4.11为原文草案版。verified_against_source只表示与原版一致，版次和核对状态均不等于法定适用性。')
    return use,filters

def render_source(info,key):
    pages=info.get('pdf_pages') or ([info['page']] if info.get('page') else [])
    location='PDF 第 '+'、'.join(map(str,pages))+' 页' if pages else '原文位置见章节与来源定位'
    st.caption(str(info['filename'])+' · '+location+' · '+str(info.get('section') or ''))
    st.caption('版本：'+str(info.get('edition') or '未知')+'；审核状态：'+str(info.get('review_status') or '未知'))
    st.caption('证据编号：'+info['evidence_id'])
    if info.get('document_status')=='draft_as_printed':st.warning('本证据来自原文标注的草案（Draft），请核对适用版本。')
    if info.get('issue_flags'):st.warning('原文复核事项：'+'；'.join(info['issue_flags']))
    if info.get('source_spans'):
        with st.expander('原文位置与脚注关联'):
            st.json({'source_spans':info['source_spans'],'source_xpaths':info.get('source_xpaths'),'footnotes':info.get('footnotes'),'context_refs':info.get('context_refs')})
    st.download_button('下载完整图谱证据',json.dumps(info,ensure_ascii=False,indent=2),
                       '图谱证据.json','application/json',key='kg_download_'+key)
