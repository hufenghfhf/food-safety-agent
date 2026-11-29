"""Frozen 5→8→4→1 sensory MLP, evaluated locally with its trained weights."""
from pathlib import Path
import csv
import hashlib
import io
import json
import numbers

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
ARTIFACTS = ROOT / 'data' / 'sensory_model'
FEATURES = ['猴头菇水提液_mL', '山楂水提液_mL', '陈皮水提液_mL',
            '30%木糖醇溶液_mL', '1%柠檬酸与柠檬酸钠混合液_mL']
LIMITATIONS = [
    '仅适用于原论文的猴头菇、山楂、陈皮饮料背景；原料规格和工艺须与原研究一致。部分原料浓度、百分比基准及终体积未完整明确，当前仅作公开数据模型研究。',
    '输入是五项原料液的原文试验添加体积（mL），不是每升添加量；不自动换算成克、百分比或放大生产配方。',
    '输出是100分制综合感官预测分，不是实测分、准确率、甜度或酸度，也不预测pH、营养成分、加工条件或食品安全。',
    '41组配方的五折折外MAE约1.121分，仅为同一论文内评价；尚无独立小试或跨研究验证。MAE不是单次预测的置信区间。',
    '模型在中心高分配方存在明显低估：该配方原文均分约98.82，最终模型约94.97，差约3.85分。候选排序仍需实测确认；位于各列范围内也不等于组合已获验证。',
]


def _checked_bytes(name, manifest):
    raw = (ARTIFACTS / name).read_bytes()
    if hashlib.sha256(raw).hexdigest() != manifest['files'][name]:
        raise ValueError('感官模型文件校验失败：' + name)
    return raw


def metadata():
    manifest = json.loads((ARTIFACTS / 'manifest.json').read_text())
    info = json.loads(_checked_bytes('model_info.json', manifest))
    if info['architecture'] != [5, 8, 4, 1] or info['feature_columns'] != FEATURES or info['hidden_activation'] != 'Tanh':
        raise ValueError('感官模型结构或输入字段不兼容。')
    for key in ['x_mean', 'x_scale', 'input_min', 'input_max']:
        value = np.asarray(info[key], dtype=float)
        if value.shape != (5,) or not np.isfinite(value).all():
            raise ValueError('感官模型预处理参数无效。')
    if min(info['x_scale']) <= 0 or info['y_scale'][0] <= 0:
        raise ValueError('感官模型缩放参数无效。')
    return info, manifest


def _weights(manifest):
    with np.load(io.BytesIO(_checked_bytes('weights.npz', manifest)), allow_pickle=False) as archive:
        shapes = {'0_weight': (8, 5), '0_bias': (8,), '2_weight': (4, 8),
                  '2_bias': (4,), '4_weight': (1, 4), '4_bias': (1,)}
        if set(archive.files) != set(shapes):
            raise ValueError('感官模型权重字段不兼容。')
        weights = {key: archive[key].astype(np.float32) for key in shapes}
        if any(weights[key].shape != shape or not np.isfinite(weights[key]).all()
               for key, shape in shapes.items()):
            raise ValueError('感官模型权重无效。')
    return weights


def predict(frame, unit='mL'):
    """Return validated input rows plus predicted score; never fit on requests."""
    if unit != 'mL':
        raise ValueError('只接受原文试验添加体积mL，不能自动转换质量、百分比或每升添加量。')
    if not isinstance(frame, pd.DataFrame) or not 1 <= len(frame) <= 10000:
        raise ValueError('预测数据须为1至10000行的表格。')
    if frame.columns.duplicated().any() or set(frame.columns) != set(FEATURES):
        raise ValueError('须完整提供五项原料液体积，且只能包含模板中的五列。')
    info, manifest = metadata()
    x = frame[FEATURES].copy()
    for i, col in enumerate(FEATURES):
        if x[col].map(lambda v: isinstance(v, (bool, np.bool_))).any():
            raise ValueError(col + '不能使用布尔值。')
        try:
            x[col] = pd.to_numeric(x[col], errors='raise').astype(float)
        except (ValueError, TypeError) as exc:
            raise ValueError(col + '必须是有限数值，不能缺失。') from exc
        if not np.isfinite(x[col]).all():
            raise ValueError(col + '必须是有限数值，不能缺失。')
        lo, hi = info['input_min'][i], info['input_max'][i]
        if not x[col].between(lo, hi).all():
            raise ValueError(f'{col}超出训练范围 {lo:g}–{hi:g} mL，本模型不执行外推。')
    weights = _weights(manifest)
    hidden = ((x.to_numpy() - np.asarray(info['x_mean'])) / np.asarray(info['x_scale'])).astype(np.float32)
    for layer in [0, 2, 4]:
        hidden = hidden @ weights[f'{layer}_weight'].T + weights[f'{layer}_bias']
        if layer != 4:
            hidden = np.tanh(hidden)
    score = hidden[:, 0] * info['y_scale'][0] + info['y_mean'][0]
    if not np.isfinite(score).all() or ((score < 0) | (score > 100)).any():
        raise ValueError('网络输出超出有效评分范围，请核对模型文件。')
    result = x.copy()
    result['预测综合感官分'] = score
    return result


def predict_sensory(volumes, unit='mL'):
    """Structured callable for Agent integration; includes provenance and limits."""
    if not isinstance(volumes, dict) or set(volumes) != set(FEATURES):
        raise ValueError('须提供五项原料液体积的完整字典。')
    if any(isinstance(v, (bool, np.bool_)) or not isinstance(v, numbers.Real) for v in volumes.values()):
        raise ValueError('每项添加体积必须是数值，不能为布尔值或文字。')
    score = float(predict(pd.DataFrame([volumes]), unit=unit)['预测综合感官分'].iloc[0])
    info, manifest = metadata()
    return {'model_id': manifest['model_id'], 'inputs': volumes, 'input_unit': unit,
            'predicted_sensory_score': score, 'score_scale': '0–100综合感官评分',
            'validation_mae': info['cross_validation_mae'],
            'source_doi': manifest['source_doi'], 'source_locator': manifest['source_locator'],
            'checkpoint_sha256': manifest['original_checkpoint_sha256'],
            'limitations': LIMITATIONS}


def read_prediction_csv(raw):
    if not raw or len(raw) > 10_000_000:
        raise ValueError('CSV不能为空，最大10 MB。')
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError as exc:
        raise ValueError('请使用UTF-8编码的CSV模板。') from exc
    header = next(csv.reader(io.StringIO(text)), [])
    if len(header) != len(set(header)):
        raise ValueError('CSV存在重复列名。')
    frame = pd.read_csv(io.StringIO(text), nrows=10001)
    if len(frame) > 10000:
        raise ValueError('最多预测10000行。')
    return frame


def validation_data():
    _, manifest = metadata()
    return _checked_bytes('41组配方_交叉验证预测.csv', manifest)
