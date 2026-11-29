"""Streamlit pages for report review and clause-based checks."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
import pandas as pd
import streamlit as st
from . import reports, compliance, standards_library, model

FEATURE_VERSION = 1


def _reset_rows(rows):
    st.session_state['report_draft_rows'] = rows
    st.session_state['report_editor_version'] = st.session_state.get('report_editor_version', 0)+1
    st.session_state.pop('report_reviewed', None)
    st.session_state.pop('compliance_result', None)


def render_reports(config):
    st.title('检测报告解析')
    st.caption('上传报告 → 提取数据 → 对照原文编辑 → 确认后用于标准核对。报告只保留在当前页面会话，下载时才导出。')
    file = st.file_uploader('上传实验室报告或清晰照片（单份最多100 MB，PDF最多30页）',
                            type=['pdf', 'png', 'jpg', 'jpeg', 'webp', 'txt', 'csv', 'docx', 'xlsx'],
                            max_upload_size=100, key='laboratory_report_upload_'+str(st.session_state.get('report_upload_version', 0)))
    st.caption('PDF扫描件和照片先进行OCR；点击AI提取时，会把识别文字发送给连接设置中当前选择的模型。不会自动保存到资料库。')
    force_ocr = st.checkbox('PDF文字错乱时，强制OCR重新识别', key='report_force_ocr')
    if st.button('读取报告', disabled=file is None, type='primary'):
        try:
            with st.spinner('正读取报告，扫描件逐页识别…'):
                report = reports.read_report(file.name, file.getvalue(), force_ocr=force_ocr)
            st.session_state['laboratory_report'] = report
            st.session_state['laboratory_original'] = file.getvalue()
            _reset_rows([reports.blank_row()])
            st.success('已读取报告。请点击AI提取，或直接在下方手工录入。')
        except Exception as exc:
            st.error(str(exc) if isinstance(exc, ValueError) else '报告读取失败，请检查文件。')
    report = st.session_state.get('laboratory_report')
    if report:
        st.caption('当前报告：'+report['name']+'；'+str(len(report['pages']))+'页；SHA256：'+report['sha256'])
        with st.expander('对照报告原文 / 识别文字', expanded=False):
            page = st.selectbox('查看原文页', report['pages'], format_func=lambda p: '第'+str(p['page'])+'页 · '+p['method'], key='report_text_page_'+report['sha256'])
            raw = st.session_state.get('laboratory_original')
            if raw:
                if report['name'].lower().endswith('.pdf'):
                    try:
                        cache_key = report['sha256']+'_'+str(page['page'])
                        preview = st.session_state.get('report_preview', {})
                        if preview.get('key') != cache_key:
                            preview = {'key': cache_key, 'bytes': reports.render_pdf_page(raw, page['page'])}
                            st.session_state['report_preview'] = preview
                        st.image(preview['bytes'], width='stretch')
                    except ValueError as exc:
                        st.caption(str(exc))
                elif Path(report['name']).suffix.lower() in {'.png', '.jpg', '.jpeg', '.webp'}:
                    st.image(raw, width='stretch')
                st.download_button('下载当前报告原件', raw, report['name'], key='report_original_download')
            st.text(page['text'])
            if page['method'] == 'OCR':
                st.warning('OCR可能误识别小数点、上下标和单位，请对照报告原件核实。')
        cfg = model.chat_configuration(config)
        if not cfg['ready']:
            st.info(cfg['notice']+' 也可直接手工录入。')
        if st.button('AI提取检测项目', disabled=not cfg['ready'], key='extract_laboratory_report'):
            bar = st.progress(0, text='正在提取…')
            try:
                rows = reports.extract_report(report, config, lambda done, total: bar.progress(done/total, text=f'正在提取第{min(done+1,total)}/{total}段'))
                _reset_rows(rows)
                st.success('提取完成；每项仍需人工核对。多样品报告请逐行确认归属，缺失字段可直接补充。')
            except Exception as exc:
                st.error(str(exc) if isinstance(exc, ValueError) else model.describe_model_error(exc))
            finally:
                bar.empty()
    st.subheader('人工核对表')
    st.caption('双击单元格修改；可增删行。日期统一填写YYYY-MM-DD，检出限/定量限填写与结果同单位的纯数值。微生物多单元报告逐行填写不同“采样单元”。食品类别按拟采用标准的类别填写。')
    st.caption('标准核对采用上一次点击确认时的数据快照；修改表格后，请再次确认。')
    version = st.session_state.get('report_editor_version', 0)
    draft = st.session_state.setdefault('report_draft_rows', [reports.blank_row()])
    frame = pd.DataFrame(draft).reindex(columns=reports.ROW_FIELDS, fill_value='').fillna('').astype(str)
    edited = st.data_editor(frame, num_rows='dynamic', hide_index=True, width='stretch',
                            key='report_editor_'+str(version), column_config={key: st.column_config.TextColumn(key) for key in reports.ROW_FIELDS})
    reviewed = st.checkbox('我已对照原报告核对以上数据，补充或纠正了缺失字段', key='report_human_confirmation_'+str(version))
    if st.button('确认并送往标准核对', type='primary', disabled=not reviewed):
        rows = [{k: str(v or '').strip() for k, v in row.items()} for row in edited.fillna('').to_dict('records')]
        rows = [r for r in rows if any(r.get(k) for k in reports.FIELDS)]
        if not rows:
            st.error('请至少填写一个检测项目。')
        else:
            st.session_state['report_reviewed'] = {'rows': rows, 'report': {k: report[k] for k in ['name', 'sha256']} if report else {'name': '人工录入'}, 'confirmed_at': datetime.now(ZoneInfo('Asia/Shanghai')).isoformat()}
            st.session_state['report_draft_rows'] = rows
            st.session_state['report_editor_version'] = version+1
            st.session_state.pop('compliance_result', None)
            st.session_state['report_review_notice'] = '已确认 '+str(len(rows))+' 行。请在左侧打开“标准符合性核对”。修改表格后需再次确认才会更新。'
            st.rerun()
    if st.session_state.get('report_review_notice'):
        st.success(st.session_state.pop('report_review_notice'))
    confirmed = st.session_state.get('report_reviewed')
    if confirmed:
        st.download_button('导出已确认的报告数据JSON', reports.export_review(confirmed['rows'], confirmed['report']),
                           '检测报告_人工核对数据.json', 'application/json', key='report_json_export')
    if st.button('清空报告及核对数据', key='clear_laboratory_report'):
        for key in ['laboratory_report', 'laboratory_original', 'report_reviewed', 'compliance_result', 'report_preview']:
            st.session_state.pop(key, None)
        _reset_rows([reports.blank_row()])
        st.session_state['report_upload_version'] = st.session_state.get('report_upload_version', 0)+1
        st.rerun()


def render_compliance(config):
    st.title('标准符合性核对')
    st.caption('根据已确认的检测数据查找标准原文，人工确认适用条件后计算。仅核对所选项目，不判定整批食品安全。')
    reviewed = st.session_state.get('report_reviewed')
    if not reviewed:
        st.info('先到左侧“检测报告解析”上传报告或手工录入，核对表格后点击“确认并送往标准核对”。')
        return
    rows = reviewed['rows']
    st.caption('数据来源：'+reviewed['report'].get('name', '人工录入')+'；已确认 '+str(len(rows))+' 行。')
    selected = st.selectbox('选择需要核对的项目', list(range(len(rows))), format_func=lambda i: f"第{i+1}行 · {rows[i].get('样品编号','')} · {rows[i].get('食品类别','')} · {rows[i].get('检测项目','')} · {rows[i].get('结果','')} {rows[i].get('单位','')}", key='compliance_selected_row')
    row = rows[selected]
    today = datetime.now(ZoneInfo('Asia/Shanghai')).date()
    as_of = st.date_input('标准适用日期', value=today, key='compliance_as_of')
    st.caption('适用日期需结合生产日期、抽检要求和过渡安排确认，不自动采用报告日期。资料库按所收集版本和实施日期筛选，不保证覆盖之后的全部修订。')
    if not row.get('食品类别') or not row.get('检测项目'):
        st.warning('请回到报告核对表补充食品类别和检测项目，再次确认。')
    candidates = []
    try:
        candidates = standards_library.search(f"截至{as_of.isoformat()} {row.get('食品类别','')} {row.get('检测项目','')} 限量", limit=5)
    except (ValueError, OSError) as exc:
        st.error(str(exc))
    with st.expander('检索到的候选条款（相似结果需核对适用范围）'):
        if not candidates:
            st.info('未找到对应限量条款；可手动选择资料库标准。不能将无结果理解为没有限量要求。')
        for doc in candidates:
            st.markdown('**'+doc['title']+'**')
            st.text(doc['text'])
    drafts = compliance.drafts_for(row)
    draft = drafts[0] if drafts else {}
    if draft:
        st.info('已匹配常见粮油项目的限值草稿。请核对食品类别、可食用部分、表格与脚注后确认；草稿不会自动形成结论。')
    else:
        st.info('此项目暂无预设限值草稿。请从下方原文选择适用标准页并录入规则，缺少依据时保持待核对。')
    try:
        files = compliance.eligible_files(as_of.isoformat())
    except ValueError as exc:
        st.error(str(exc)); return
    if not files:
        st.warning('资料库中没有该适用日期的可用标准版本。'); return
    signature = hashlib.sha256(json.dumps([reviewed, selected, as_of.isoformat()], ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:12]
    def key(name):
        return 'compliance_'+signature+'_'+name
    chosen_no = draft.get('standard') or (candidates[0]['standard']['standard_no'] if candidates else '')
    default = next((i for i, f in enumerate(files) if f['standard_no'] == chosen_no), 0)
    file = st.selectbox('选择标准版本', files, index=default, format_func=lambda f: f['standard_no']+' '+f['title']+'（实施 '+f['effective_date']+'）', key=key('file'))
    is_draft = file['standard_no'] == draft.get('standard')
    default_page = draft.get('page', 3) if is_draft else next((d['standard']['pdf_page'] for d in candidates if d['standard']['file_id'] == file['id']), 3)
    # Use file-dependent keys so a previous standard's clause never carries over silently.
    prefix = file['id'][:12]
    page = st.number_input('依据PDF页号（含封面、前言，从1开始）', min_value=1, max_value=300, value=default_page, step=1, key=key(prefix+'_page'))
    try:
        evidence = compliance.page_evidence(file['id'], page)
        with st.expander('查看所选标准原文页与适用范围', expanded=True):
            st.caption(file['standard_no']+' · PDF第'+str(page)+'页 · '+evidence['method']+' · 页面SHA256：'+evidence['text_sha256'])
            uri = standards_library.page_image(file['id'], page)
            if uri:
                st.image(uri, width='stretch')
            st.text(evidence['text'])
            pdf, name = standards_library.pdf_bytes(file['id'])
            st.download_button('下载本次依据标准原文PDF', pdf, name, 'application/pdf', key=key('pdf'))
            st.link_button('打开标准原始来源', file['pdf_url'].split('#')[0]+'#page='+str(page))
            try:
                scope = compliance.page_evidence(file['id'], 3)
                st.caption('PDF第3页（范围与应用原则，完整要求请查看原PDF）')
                st.text(scope['text'])
            except ValueError:
                pass
    except (ValueError, OSError) as exc:
        st.warning(str(exc)); return
    edit_key = prefix+'_'+str(page)
    use_draft = is_draft and page == draft.get('page')
    cfg = model.chat_configuration(config)
    if st.button('AI整理本页适用条款草稿', disabled=not cfg['ready'], key=key(edit_key+'_suggest')):
        try:
            with st.spinner('正在整理当前原文页，仍需人工核对…'):
                proposal = compliance.propose_rule(row, evidence, config)
            for field in ['kind', 'clause', 'quote', 'value', 'unit', 'm', 'M', 'portion']:
                target = 'micro_unit' if field == 'unit' and proposal['kind'] == '微生物n/c/m/M' else field
                st.session_state[key(edit_key+'_'+target)] = proposal[field]
            if proposal['kind'] != '数值上限':
                n, c = int(proposal['n']), int(proposal['c'])
                if not 1 <= n <= 100 or not 0 <= c < n:
                    raise ValueError('模型采样参数超出范围，请手工核对。')
                st.session_state[key(edit_key+'_n')] = n
                st.session_state[key(edit_key+'_c')] = c
            st.success('草稿已填入，请逐项核对后勾选确认。')
        except Exception as exc:
            st.error(str(exc) if isinstance(exc, ValueError) else model.describe_model_error(exc))
    st.caption('AI整理只发送本页标准文字、可用页图及食品类别/检测项目；未配置模型时仍可手工填写。科学计数法请保留原表写法，如10³、1×10^3。')
    kind = st.selectbox('核对规则类型', ['数值上限', '微生物n/c/m/M', '不得检出（n/c）'], key=key(edit_key+'_kind'))
    clause = st.text_input('条款/表号', value=draft.get('clause', '') if use_draft else '', key=key(edit_key+'_clause'))
    quote = st.text_area('从本页逐字摘录适用行及必要表头/脚注（须包含限值或采样参数）', value=draft.get('quote', '') if use_draft else '', height=120, key=key(edit_key+'_quote'))
    rule = {'file_id': file['id'], 'page': page, 'as_of': as_of.isoformat(), 'food': row.get('食品类别', ''), 'analyte': row.get('检测项目', ''), 'kind': kind, 'clause': clause, 'quote': quote}
    if kind == '数值上限':
        a, b = st.columns(2)
        rule['value'] = a.text_input('限值（纯数值）', value=draft.get('value', '') if use_draft else '', key=key(edit_key+'_value'))
        rule['unit'] = b.text_input('限值单位', value=draft.get('unit', '') if use_draft else '', key=key(edit_key+'_unit'))
        chosen_rows = [row]
    else:
        same = [i for i, r in enumerate(rows) if r.get('食品类别') == row.get('食品类别') and r.get('检测项目') == row.get('检测项目')]
        picks = st.multiselect('选择同批次各采样单元（须与条款n一致）', same, default=same, format_func=lambda i: f"第{i+1}行 · {rows[i].get('样品编号','')} · 单元{rows[i].get('采样单元','')} · {rows[i].get('结果','')}", key=key(edit_key+'_units'))
        chosen_rows = [rows[i] for i in picks]
        a, b = st.columns(2)
        rule['n'] = int(a.number_input('n（采样单元数）', min_value=1, max_value=100, value=5, step=1, key=key(edit_key+'_n')))
        rule['c'] = int(b.number_input('c（允许超出m/阳性的单元数）', min_value=0, max_value=99, value=0, step=1, key=key(edit_key+'_c')))
        if kind == '微生物n/c/m/M':
            a, b, c = st.columns(3)
            rule['m'] = a.text_input('m', key=key(edit_key+'_m'))
            rule['M'] = b.text_input('M', key=key(edit_key+'_M'))
            rule['unit'] = c.text_input('计数单位（如CFU/g）', key=key(edit_key+'_micro_unit'))
        else:
            rule['portion'] = st.text_input('检样量单位（如/25g、/25mL）', key=key(edit_key+'_portion'))
        st.caption('请在报告核对表填写同一批次编号和不同采样单元编号，并确认对应检验方法和检样量。CFU与MPN不可直接互换。')
    # Bind confirmations to every condition, not just the selected row.
    fingerprint = hashlib.sha256(json.dumps([chosen_rows, rule], ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    confirmations = {label: st.checkbox(label, key='check_'+fingerprint+'_'+str(i)) for i, label in enumerate(compliance.CONFIRMATIONS)}
    if st.button('执行标准核对', type='primary', key='run_'+fingerprint):
        try:
            result = compliance.check(chosen_rows, rule, confirmations)
            result['report'] = reviewed['report']
            result['checked_at'] = datetime.now(ZoneInfo('Asia/Shanghai')).isoformat()
            st.session_state['compliance_result'] = {'fingerprint': fingerprint, 'confirmations': confirmations, 'data': result}
        except Exception:
            st.error('核对未完成，请检查数据和标准资料库。')
    saved = st.session_state.get('compliance_result')
    if saved and saved['fingerprint'] == fingerprint and saved['confirmations'] == confirmations:
        result = saved['data']
        if result['status'] == '待补充/核对':
            st.warning(result['status'])
        elif '不符合' in result['status'] or '超过所核对' in result['status']:
            st.error(result['status'])
        else:
            st.success(result['status'])
        for reason in result['reasons']:
            st.write('• '+reason)
        for line in result['calculation']:
            st.code(line, language=None)
        st.caption(result['scope'])
        st.download_button('导出本次核对记录JSON（含条款、数据和计算过程）', json.dumps(result, ensure_ascii=False, indent=2), '标准符合性核对记录.json', 'application/json', key='compliance_export_'+fingerprint)
