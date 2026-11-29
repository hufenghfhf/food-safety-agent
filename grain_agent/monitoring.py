from __future__ import annotations

from io import BytesIO

import numpy as np
import pandas as pd
from scipy.integrate import solve_ivp
from sklearn.linear_model import LinearRegression

ALIASES = {"时间": "timestamp", "采集时间": "timestamp", "温度": "temperature_c", "粮温": "temperature_c",
           "相对湿度": "relative_humidity_pct", "湿度": "relative_humidity_pct", "含水率": "moisture_pct",
           "传感器": "sensor_id", "传感器编号": "sensor_id", "批次": "batch_id"}


def demo_data() -> pd.DataFrame:
    rng = np.random.default_rng(19)
    time = pd.date_range("2026-01-01", periods=168, freq="h")
    rows = []
    for sensor in ("A-01", "A-02"):
        for hour, instant in enumerate(time):
            anomaly = max(0, hour-115)*0.11 if sensor == "A-02" else 0
            rows.append({"timestamp": instant, "sensor_id": sensor, "batch_id": "DEMO-001",
                "temperature_c": round(22+1.3*np.sin(hour/24*2*np.pi)+anomaly+rng.normal(0,.25),2),
                "relative_humidity_pct": round(58+3*np.cos(hour/24*2*np.pi)+anomaly*.8+rng.normal(0,.4),2),
                "moisture_pct": round(13.5+anomaly*.04+rng.normal(0,.03),2)})
    return pd.DataFrame(rows)


def read_csv(data: bytes) -> tuple[pd.DataFrame, list[str]]:
    if len(data) > 10_000_000:
        raise ValueError("CSV 超过 10 MB 上限。")
    try:
        frame = pd.read_csv(BytesIO(data), encoding="utf-8-sig")
    except UnicodeDecodeError:
        frame = pd.read_csv(BytesIO(data), encoding="gb18030")
    frame = frame.rename(columns={column: ALIASES.get(str(column).strip(), str(column).strip()) for column in frame.columns})
    if frame.columns.duplicated().any():
        raise ValueError("映射后存在重名列，请保留每个指标的一列。")
    if not {"timestamp", "temperature_c"}.issubset(frame.columns):
        raise ValueError("至少需要 timestamp（时间）和 temperature_c（粮温，℃）两列。")
    if len(frame) > 100000:
        raise ValueError("初步版本最多读取 100000 行。")
    warnings = []
    def local_time(value):
        try:
            instant=pd.Timestamp(value)
            return instant.tz_convert('Asia/Shanghai').tz_localize(None) if instant.tzinfo is not None else instant
        except (ValueError,TypeError):
            return pd.NaT
    frame["timestamp"] = pd.to_datetime(frame["timestamp"].map(local_time),errors='coerce')
    for column in ("temperature_c", "relative_humidity_pct", "moisture_pct"):
        if column in frame:
            frame[column] = pd.to_numeric(frame[column], errors="coerce").replace([np.inf, -np.inf], np.nan)
    for column in ("sensor_id", "batch_id"):
        if column not in frame:
            frame[column] = "未提供"
        frame[column] = frame[column].fillna("未提供").astype(str)
    bad = frame["timestamp"].isna() | frame["temperature_c"].isna()
    if bad.any():
        warnings.append(f"已排除 {int(bad.sum())} 行时间或温度缺失的数据。")
        frame = frame.loc[~bad].copy()
    for column in ("relative_humidity_pct", "moisture_pct"):
        if column in frame:
            bad_range = frame[column].notna() & ~frame[column].between(0,100)
            if bad_range.any():
                raise ValueError(f"{column} 必须使用百分数 0—100，请检查单位和异常值。")
            if frame[column].isna().any():
                warnings.append(f"{column} 有 {int(frame[column].isna().sum())} 个缺失值，未按零处理。")
    if frame.empty:
        raise ValueError("没有有效监测记录。")
    duplicate = frame.duplicated(["timestamp", "sensor_id", "batch_id"])
    if duplicate.any():
        raise ValueError("同批次、同传感器、同时间存在重复记录，请先核对。")
    return frame.sort_values("timestamp"), warnings


def forecast_temperature(frame: pd.DataFrame, hours: int = 24) -> tuple[pd.DataFrame, dict]:
    if frame[["sensor_id", "batch_id"]].drop_duplicates().shape[0] != 1:
        raise ValueError("预测一次只能选择同一批次的一个传感器。")
    frame = frame.sort_values("timestamp").tail(72)
    if len(frame)<12:
        raise ValueError("至少需要 12 条有效记录才能运行趋势基线。")
    start = frame["timestamp"].iloc[0]
    x = ((frame["timestamp"]-start).dt.total_seconds()/3600).to_numpy()
    if x[-1]-x[0]<6:
        raise ValueError("记录需覆盖至少 6 小时。")
    y = frame["temperature_c"].to_numpy()
    cutoff = max(6, int(len(frame)*.8))
    holdout_model = LinearRegression().fit(x[:cutoff,None],y[:cutoff])
    baseline_error = float(np.mean(np.abs(holdout_model.predict(x[cutoff:,None])-y[cutoff:])))
    persistence_error = float(np.mean(np.abs(y[cutoff:]-y[cutoff-1])))
    fitted = LinearRegression().fit(x[:,None], y)
    future = np.arange(1,hours+1)
    estimates = fitted.predict((x[-1]+future)[:,None])
    result = pd.DataFrame({"timestamp": frame["timestamp"].iloc[-1]+pd.to_timedelta(future,unit="h"), "temperature_c": estimates, "series": "线性趋势外推（未验证预警模型）"})
    return result, {"holdout_mae_c": baseline_error, "persistence_mae_c":persistence_error, "training_rows":len(frame), "slope_c_per_h":float(fitted.coef_[0])}


def twin_scenarios(initial_temp: float, ambient_temp: float, initial_moisture: float,
                   equilibrium_moisture: float, duration: int, exchange_rate: float) -> pd.DataFrame:
    """Illustrative lumped heat/moisture model; coefficients require calibration."""
    frames = []
    for label, multiplier in (("维持当前条件", 0.25), ("候选通风 A", 1.0), ("候选通风 B", 1.7)):
        heat_rate = exchange_rate*multiplier
        moisture_rate = heat_rate*.25
        solution = solve_ivp(lambda t,y: [-heat_rate*(y[0]-ambient_temp), -moisture_rate*(y[1]-equilibrium_moisture)],
            (0,duration), [initial_temp,initial_moisture], t_eval=np.arange(duration+1))
        frames.append(pd.DataFrame({"小时":solution.t,"温度（℃）":solution.y[0],"含水率（%）":solution.y[1],"方案":label}))
    return pd.concat(frames, ignore_index=True)
