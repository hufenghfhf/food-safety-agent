"""FoodSeek page for the user's frozen beverage sensory neural network."""
import hashlib
import json

import pandas as pd
import streamlit as st

from . import sensory_model as sensory


def render():
    st.subheader('深度学习 · 猴头菇饮料综合感官预测')
    st.caption('使用已训练的5→8→4→1 Tanh神经网络；从原PyTorch文件导出权重，在本机执行相同网络计算，不重新训练、不调用大语言模型。')
    try:
        info, manifest = sensory.metadata()
    except (OSError, ValueError) as exc:
        st.error('无法加载已训练的感官模型：' + str(exc))
        return
    cols = st.columns(3)
    cols[0].metric('训练配方组数', info['training_recipe_count'])
    cols[1].metric('五折验证MAE（分）', f"{info['cross_validation_mae']:.3f}")
    cols[2].metric('中位数基准MAE（分）', f"{info['cross_validation_baseline_mae']:.3f}")
    st.warning('这是同一论文内的小样本探索模型，尚无独立实测验证；中心高分配方存在约3.85分低估。预测分不能代替感官试验，也不能用于通用饮料的定量逆向配方。')
    with st.expander('查看适用范围、单位和来源', expanded=True):
        for note in sensory.LIMITATIONS:
            st.write('• ' + note)
        st.dataframe(pd.DataFrame({'输入字段': sensory.FEATURES, '最小体积_mL': info['input_min'],
                                  '最大体积_mL': info['input_max']}), hide_index=True)
        st.write('论文：' + manifest['source_title'])
        st.link_button('查看原论文', manifest['source_url'])
        st.caption('数据位置：' + manifest['source_locator'])
    st.subheader('输入配方，预测综合感官分')
    st.caption('预填的是中心配方演示值。五项体积均沿用原论文试验尺度；不会按五项之和自动补水或换算为每升配方。')
    with st.form('sensory_single'):
        values = {}
        for i, field in enumerate(sensory.FEATURES):
            values[field] = st.number_input(field, min_value=float(info['input_min'][i]),
                max_value=float(info['input_max'][i]), value=float(info['x_mean'][i]),
                step=0.01, format='%.3f', key='sensory_' + field)
        confirmed = st.checkbox('我已了解原料液规格、mL试验尺度和模型适用范围', key='sensory_confirm')
        submit = st.form_submit_button('运行深度学习预测', type='primary')
    if submit:
        st.session_state.pop('sensory_result', None)
        if not confirmed:
            st.error('请先确认原料规格、单位和适用范围。')
        else:
            try:
                st.session_state['sensory_result'] = sensory.predict_sensory(values)
            except (ValueError, OSError) as exc:
                st.error(str(exc))
    result = st.session_state.get('sensory_result')
    if result:
        st.metric('预测综合感官分（100分制）', f"{result['predicted_sensory_score']:.2f}")
        st.caption('以下是本次提交的输入；修改表单后需再次点击预测。MAE 1.121分不是本次结果的±误差范围。')
        st.dataframe(pd.DataFrame([result['inputs']]), hide_index=True)
        st.download_button('下载本次预测与模型说明', json.dumps(result, ensure_ascii=False, indent=2).encode('utf-8'),
                           '感官预测与适用范围.json', 'application/json')
    st.subheader('批量预测')
    st.caption('CSV只保留模板五列，所有数值须在训练范围内；最多10000行、10 MB。批量输出均为预测值。')
    template = pd.DataFrame([dict(zip(sensory.FEATURES, info['x_mean']))])
    st.download_button('下载感官模型输入模板', template.to_csv(index=False).encode('utf-8-sig'), '感官模型输入模板.csv', 'text/csv')
    upload = st.file_uploader('上传感官预测CSV', type=['csv'], max_upload_size=10, key='sensory_csv')
    batch_confirm = st.checkbox('批量数据也符合上述原料规格、单位和适用范围', key='sensory_batch_confirm')
    if st.button('运行深度学习批量预测', disabled=upload is None):
        st.session_state.pop('sensory_batch_result', None)
        if not batch_confirm:
            st.error('请先确认批量数据的单位和适用范围。')
        else:
            try:
                raw = upload.getvalue()
                output = sensory.predict(sensory.read_prediction_csv(raw))
                st.session_state['sensory_batch_result'] = (hashlib.sha256(raw).hexdigest(), output)
            except (ValueError, OSError) as exc:
                st.error(str(exc))
    saved = st.session_state.get('sensory_batch_result')
    if upload is not None and saved and hashlib.sha256(upload.getvalue()).hexdigest() == saved[0]:
        st.dataframe(saved[1], hide_index=True)
        st.download_button('下载感官批量预测结果', saved[1].to_csv(index=False).encode('utf-8-sig'), '感官批量预测结果.csv', 'text/csv')
