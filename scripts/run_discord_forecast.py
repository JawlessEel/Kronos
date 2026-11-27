#!/usr/bin/env python3
"""Generate Kronos multi-timeframe (5m, 15m, 60m, 1d) forecasts and dark-theme
EMA63/EMA200 charts for Discord delivery."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any
from uuid import uuid4

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
import numpy as np
import pandas as pd
import torch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from model import Kronos, KronosPredictor, KronosTokenizer  # noqa: E402
from webui.polygon_feed import PolygonFeed, future_timestamps, is_crypto  # noqa: E402
from webui.forecast_calibration import adjust_forecast, calibrate_forecast  # noqa: E402
from webui.calibration_store import (append_forecast, artifact_signature, future_availability, load_calibration,
                                     save_calibration, series_key, update_actuals)  # noqa: E402

EMA63_COLOR = "#ec4899"
EMA200_COLOR = "#ff9800"

TIMEFRAME_LABELS: dict[int, str] = {
    5: "5m",
    15: "15m",
    60: "1h",
    1440: "1d",
}

DEFAULT_PRED_LEN: dict[int, int] = {
    5: 24,
    15: 24,
    60: 18,
    1440: 10,
}


def _select_device() -> str:
    if torch.cuda.is_available():
        return "cuda:0"
    if hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
        return "mps"
    return "cpu"


def _load_predictor(model_dir: Path, tokenizer_dir: Path, max_context: int = 512) -> tuple[KronosPredictor, str]:
    device = _select_device()
    tokenizer = KronosTokenizer.from_pretrained(str(tokenizer_dir))
    model = Kronos.from_pretrained(str(model_dir))
    predictor = KronosPredictor(model, tokenizer, device=device, max_context=max_context)
    return predictor, device


def _display_ticker(ticker: str) -> str:
    if ticker == "X:BTCUSD":
        return "BTC-USD"
    if ticker.startswith("X:"):
        return ticker[2:]
    return ticker


def aggregate_forecast_paths(paths: list[pd.DataFrame]) -> tuple[pd.DataFrame, np.ndarray, np.ndarray]:
    """Mean paths and uncalibrated 10–90% close spread; fix OHLC bounds."""
    if len(paths) < 2:
        raise ValueError("At least two model paths are required for sample spread")
    columns = ["open", "high", "low", "close", "volume", "amount"]
    index = paths[0].index
    if any(not p.index.equals(index) or list(p.columns) != columns for p in paths):
        raise ValueError("Forecast paths must have matching timestamps and columns")
    values = np.stack([p[columns].to_numpy(dtype=float) for p in paths])
    if not np.isfinite(values).all() or (values[:, :, :4] <= 0).any():
        raise ValueError("Forecast paths contain nonfinite or nonpositive prices")
    center = pd.DataFrame(values.mean(axis=0), columns=columns, index=index)
    raw_prices = center[["open", "high", "low", "close"]]
    center["high"] = raw_prices.max(axis=1)
    center["low"] = raw_prices.min(axis=1)
    closes = values[:, :, 3]
    return center, np.quantile(closes, 0.10, axis=0), np.quantile(closes, 0.90, axis=0)


def _plot_panel(
    ax: plt.Axes,
    hist_df: pd.DataFrame,
    pred_df: pd.DataFrame,
    ticker: str,
    interval: int,
    sample_low: np.ndarray,
    sample_high: np.ndarray,
    sample_count: int,
    visible_bars: int = 96,
    *,
    forecast_low: np.ndarray | None = None,
    forecast_high: np.ndarray | None = None,
    calibration: dict[str, Any] | None = None,
    model_weight: float = 1.0,
    raw_mean_close: np.ndarray | None = None,
) -> dict[str, Any]:
    tf_label = TIMEFRAME_LABELS.get(interval, f"{interval}m")

    # Compute 63 EMA and 200 EMA on the full input history before cropping.
    hist = hist_df.copy().reset_index(drop=True)
    hist["ema63"] = hist["close"].ewm(span=63, adjust=False).mean()
    hist["ema200"] = hist["close"].ewm(span=200, adjust=False).mean()

    # Continue EMAs smoothly through the forecast horizon for visual context.
    combined_close = pd.concat([hist["close"], pred_df["close"].reset_index(drop=True)], ignore_index=True)
    ema63_all = combined_close.ewm(span=63, adjust=False).mean()
    ema200_all = combined_close.ewm(span=200, adjust=False).mean()

    hist_tail = hist.tail(visible_bars).reset_index(drop=True)
    n_hist = len(hist_tail)
    n_pred = len(pred_df)

    pred_ema63 = ema63_all.iloc[len(hist) :].reset_index(drop=True)
    pred_ema200 = ema200_all.iloc[len(hist) :].reset_index(drop=True)

    # Use sequential integer x-axis so market-closed gaps don't distort candles.
    x_hist = np.arange(n_hist, dtype=float)
    x_pred = np.arange(n_hist, n_hist + n_pred, dtype=float)

    ax.set_facecolor("#161b22")
    ax.grid(True, color="#262c36", linestyle="--", linewidth=0.6, alpha=0.75)

    # Shade forecast region
    ax.axvspan(n_hist - 0.5, n_hist + n_pred - 0.5, color="#1f2937", alpha=0.45, zorder=0)
    ax.axvline(n_hist - 0.5, color="#64748b", linestyle="--", linewidth=1.0, zorder=2)
    empirical = bool(calibration and calibration.get("ready"))
    band_low = sample_low if forecast_low is None else forecast_low
    band_high = sample_high if forecast_high is None else forecast_high
    band_label = (f"Historical residual band, 80% target (n={calibration['endpoint_count']})"
                  if empirical else f"Uncalibrated sample spread 10–90% (n={sample_count})")
    ax.fill_between(x_pred, band_low, band_high, color="#60a5fa", alpha=0.24,
                    label=band_label, zorder=1)

    # Plot historical candlesticks
    bar_w = 0.62
    for idx, row in hist_tail.iterrows():
        o, h, l, c = float(row["open"]), float(row["high"]), float(row["low"]), float(row["close"])
        color = "#26a69a" if c >= o else "#ef5350"
        ax.plot([idx, idx], [l, h], color=color, linewidth=0.9, zorder=3)
        body_bottom = min(o, c)
        body_h = max(abs(c - o), (h - l) * 0.02 or 1e-6)
        ax.add_patch(
            Rectangle((idx - bar_w / 2, body_bottom), bar_w, body_h, facecolor=color, edgecolor=color, linewidth=0.6, zorder=4)
        )

    # Plot Kronos forecast candlesticks
    pred_reset = pred_df.reset_index(drop=True)
    for j, row in pred_reset.iterrows():
        x = n_hist + j
        o, h, l, c = float(row["open"]), float(row["high"]), float(row["low"]), float(row["close"])
        color = "#38bdf8" if c >= o else "#a855f7"
        ax.plot([x, x], [l, h], color=color, linewidth=0.9, alpha=0.95, zorder=3)
        body_bottom = min(o, c)
        body_h = max(abs(c - o), (h - l) * 0.02 or 1e-6)
        ax.add_patch(
            Rectangle((x - bar_w / 2, body_bottom), bar_w, body_h, facecolor=color, edgecolor=color, linewidth=0.6, alpha=0.9, zorder=4)
        )

    # Show how much blending dampens the model without replacing the scored path.
    if raw_mean_close is not None and model_weight < 1.0:
        ax.plot(x_pred, raw_mean_close, color="#fbbf24", linestyle="--",
                linewidth=1.2, alpha=0.85, label="Raw model mean (unblended)", zorder=4)

    # Plot 63 EMA and 200 EMA
    last_ema63 = float(hist_tail["ema63"].iloc[-1])
    last_ema200 = float(hist_tail["ema200"].iloc[-1])
    ax.plot(x_hist, hist_tail["ema63"], color=EMA63_COLOR, linewidth=1.6, label=f"63 EMA ({last_ema63:,.2f})", zorder=5)
    ax.plot(x_hist, hist_tail["ema200"], color=EMA200_COLOR, linewidth=1.6, label=f"200 EMA ({last_ema200:,.2f})", zorder=5)

    # Dashed continuation of EMAs across forecast window
    ax.plot(
        np.concatenate([[x_hist[-1]], x_pred]),
        np.concatenate([[last_ema63], pred_ema63.to_numpy()]),
        color=EMA63_COLOR,
        linewidth=1.2,
        linestyle=":",
        alpha=0.85,
        zorder=5,
    )
    ax.plot(
        np.concatenate([[x_hist[-1]], x_pred]),
        np.concatenate([[last_ema200], pred_ema200.to_numpy()]),
        color=EMA200_COLOR,
        linewidth=1.2,
        linestyle=":",
        alpha=0.85,
        zorder=5,
    )

    last_close = float(hist_tail["close"].iloc[-1])
    pred_end_close = float(pred_reset["close"].iloc[-1])
    pct_delta = ((pred_end_close - last_close) / last_close) * 100.0 if last_close else 0.0
    delta_sign = "+" if pct_delta >= 0 else ""

    ema_bias = "Bullish (63 > 200)" if last_ema63 > last_ema200 else "Bearish (63 < 200)"
    ax.set_title(
        f"{_display_ticker(ticker)} · {tf_label}  |  Last: {last_close:,.2f} → {'Blend' if model_weight < 1 else 'Mean'}: {pred_end_close:,.2f} ({delta_sign}{pct_delta:.2f}%)\n"
        f"Model weight: {model_weight:.0%}  |  {ema_bias}",
        color="#e6edf3",
        fontsize=10.5,
        fontweight="bold",
        loc="left",
        pad=8,
    )

    # Sparse readable time ticks
    all_ts = list(hist_tail["timestamps"]) + list(pred_df.index)
    tick_step = max(1, len(all_ts) // 6)
    tick_positions = list(range(0, len(all_ts), tick_step))
    if (n_hist - 1) not in tick_positions:
        # Keep the last actual candle visible without overlapping nearby labels.
        tick_positions = [p for p in tick_positions if abs(p - (n_hist - 1)) >= max(1, tick_step // 2)]
        tick_positions.append(n_hist - 1)
    tick_positions = sorted(set(tick_positions))
    fmt = "%m-%d" if interval >= 1440 else "%m-%d %H:%M"
    tick_labels = [pd.Timestamp(all_ts[i]).strftime(fmt) for i in tick_positions]

    ax.set_xticks(tick_positions)
    ax.set_xticklabels(tick_labels, color="#9ca3af", fontsize=8)
    ax.set_xlabel("Time (UTC)" if is_crypto(ticker) else "Time (ET)", color="#9ca3af", fontsize=8)
    ax.tick_params(axis="y", colors="#9ca3af", labelsize=8.5)
    for spine in ax.spines.values():
        spine.set_color("#30363d")

    leg = ax.legend(loc="upper left", frameon=True, facecolor="#0d1117", edgecolor="#30363d", fontsize=8.5)
    for text in leg.get_texts():
        text.set_color("#e6edf3")

    return {
        "timeframe": tf_label,
        "interval_minutes": interval,
        "last_candle": pd.Timestamp(hist_tail["timestamps"].iloc[-1]).isoformat(),
        "last_close": round(last_close, 4),
        "pred_end_time": pd.Timestamp(pred_df.index[-1]).isoformat(),
        "pred_end_close": round(pred_end_close, 4),
        "pred_delta_pct": round(pct_delta, 3),
        "pred_high": round(float(pred_reset["high"].max()), 4),
        "pred_low": round(float(pred_reset["low"].min()), 4),
        "ema63": round(last_ema63, 4),
        "ema200": round(last_ema200, 4),
        "ema_cross_state": "above" if last_ema63 > last_ema200 else "below",
        "pred_len": n_pred,
        "close_sample_p10": round(float(sample_low[-1]), 4),
        "close_sample_p90": round(float(sample_high[-1]), 4),
        "sample_count": sample_count,
        "forecast_band_lower": round(float(band_low[-1]), 4),
        "forecast_band_upper": round(float(band_high[-1]), 4),
        "uncertainty_method": "empirical" if empirical else "sample",
        "calibration_count": int(calibration.get("endpoint_count", 0)) if calibration else 0,
        "calibration_through": calibration.get("through") if empirical else None,
        "model_weight": model_weight,
    }


def generate_ticker_forecast(
    feed: PolygonFeed,
    predictor: KronosPredictor,
    ticker: str,
    intervals: list[int],
    out_dir: Path,
    lookback: int,
    slot_label: str,
    sample_count: int = 5,
    temperature: float = 1.0,
    model_weight: float = 0.25,
    calibration_state: dict[str, Any] | None = None,
    model_name: str = "Kronos-small",
    tokenizer_name: str = "Kronos-Tokenizer-base",
    model_signature: str = "unverified",
    equity_session: str = "all",
) -> dict[str, Any]:
    fig, axes = plt.subplots(2, 2, figsize=(16, 10), dpi=150)
    fig.patch.set_facecolor("#0d1117")
    flat_axes = list(axes.flat)

    summaries: list[dict[str, Any]] = []
    for idx, interval in enumerate(intervals[:4]):
        pred_len = DEFAULT_PRED_LEN.get(interval, 24)
        fetch_count = lookback
        if calibration_state is not None and is_crypto(ticker):
            fetch_count = max(lookback, 2000 if interval == 5 else 800 if interval == 15 else lookback)
        feed_kwargs = {} if is_crypto(ticker) else {"equity_session": equity_session}
        all_history, info = feed.candles(ticker, interval, count=fetch_count, **feed_kwargs)
        model_df = all_history.tail(lookback).reset_index(drop=True)
        hist_df = model_df
        decision = pd.Timestamp.now(tz="UTC")
        records = None
        fit = {"ready": False, "endpoint_count": 0, "weight": model_weight}
        if calibration_state is not None:
            # A changed equity session also changes candle alignment/horizons.
            # RTH residuals must never calibrate the new all-session series.
            calibration_signature = (f"{model_signature}:equity-all-v1"
                                     if not is_crypto(ticker) and interval != 1440 and equity_session == "all"
                                     else model_signature)
            key = series_key(ticker, interval, lookback, sample_count, model_name, tokenizer_name, calibration_signature)
            records = calibration_state["series"].setdefault(key, [])
            update_actuals(records, all_history)
            fit = calibrate_forecast(records, decision, temperature, pred_len, fixed_weight=model_weight)
        future = future_timestamps(hist_df["timestamps"].iloc[-1], interval, pred_len, ticker, equity_session)
        available = future_availability(future, ticker, interval, equity_session)
        if pd.Timestamp(available[-1]) <= decision:
            raise RuntimeError(f"{ticker} {interval}m history is too stale for a future forecast horizon")
        paths = predictor.predict_batch(
            df_list=[model_df.drop(columns="timestamps")] * sample_count,
            x_timestamp_list=[model_df["timestamps"]] * sample_count,
            y_timestamp_list=[future] * sample_count,
            pred_len=pred_len, T=temperature, top_p=0.9, sample_count=1,
            verbose=False,
        )
        if len(paths) != sample_count:
            raise RuntimeError("Model returned an incomplete forecast-path batch")
        if any(not pd.DatetimeIndex(path.index).equals(pd.DatetimeIndex(future)) for path in paths):
            raise RuntimeError("Model returned timestamps that do not match the forecast calendar")
        pred_df, sample_low, sample_high = aggregate_forecast_paths(paths)
        raw_mean_close = pred_df.close.to_numpy(dtype=float).copy()
        pred_df, band_low, band_high, effective_weight, method = adjust_forecast(
            pred_df, sample_low, sample_high, float(model_df.close.iloc[-1]), fit)
        if effective_weight != 1.0:
            sample_low = float(model_df.close.iloc[-1]) + effective_weight * (sample_low - float(model_df.close.iloc[-1]))
            sample_high = float(model_df.close.iloc[-1]) + effective_weight * (sample_high - float(model_df.close.iloc[-1]))
        panel_summary = _plot_panel(flat_axes[idx], hist_df, pred_df, ticker, interval,
                                    sample_low, sample_high, sample_count, forecast_low=band_low,
                                    forecast_high=band_high, calibration=fit, model_weight=effective_weight,
                                    raw_mean_close=raw_mean_close)
        if records is not None:
            record = {"decision": decision.isoformat(), "asof": model_df.timestamps.iloc[-1].isoformat(),
                      "start": float(model_df.close.iloc[-1]), "future": [pd.Timestamp(t).isoformat() for t in future],
                      "available": available, "actual": [None] * pred_len,
                      "temperature_paths": {str(float(temperature)): [p.close.astype(float).tolist() for p in paths]}}
            append_forecast(records, record)
        panel_summary["provider_status"] = info.get("provider_status") or "UNKNOWN"
        panel_summary.update({
            "reference_at": pd.Timestamp(hist_df.timestamps.iloc[-1]).isoformat(),
            "reference_available_at": future_availability(hist_df.timestamps.tail(1), ticker, interval, equity_session)[0],
            "decision_at": decision.isoformat(),
            "forecast_end_at": pd.Timestamp(future.iloc[-1]).isoformat(),
            "forecast_available_at": available[-1],
            "forecast_bars": pred_len,
            "data_session": info.get("data_session", "crypto_24_7" if is_crypto(ticker) else "equity_daily_provider" if interval == 1440 else f"equity_{equity_session}"),
            "session_description": info.get("session", ""),
            "observed_hours": info.get("observed_hours", []),
            "provider_timezone": info.get("timezone", "UTC" if is_crypto(ticker) else "America/New_York"),
            "provider": info.get("provider", "Polygon/Massive REST aggregates"),
            "history_start_at": pd.Timestamp(hist_df.timestamps.iloc[0]).isoformat(),
            "model_fingerprint": model_signature,
            "configuration_fingerprint": hashlib.sha256(json.dumps({
                "ticker": ticker, "interval": interval, "lookback": lookback,
                "samples": sample_count, "temperature": temperature,
                "configured_model_weight": model_weight, "effective_model_weight": effective_weight,
                "equity_session": equity_session if not is_crypto(ticker) else "crypto_24_7",
                "model": model_name, "tokenizer": tokenizer_name, "signature": model_signature,
            }, sort_keys=True).encode()).hexdigest(),
            "forecast_path": [
                {"timestamp": pd.Timestamp(stamp).isoformat(), "available_at": available[j],
                 **{col: round(float(pred_df.iloc[j][col]), 4) for col in ("open", "high", "low", "close")},
                 "band_lower": round(float(band_low[j]), 4), "band_upper": round(float(band_high[j]), 4)}
                for j, stamp in enumerate(future)
            ],
        })
        summaries.append(panel_summary)

    now_et = pd.Timestamp.now(tz="America/New_York")
    disp = _display_ticker(ticker)
    fig.suptitle(
        f"Kronos Multi-Timeframe Forecast · {disp} ({slot_label}) · {now_et:%Y-%m-%d %H:%M ET}",
        color="#f0f6fc",
        fontsize=14,
        fontweight="bold",
        y=0.97,
    )
    fig.text(
        0.5,
        0.012,
        "Candles: Green/Red = Completed Polygon Bars | Cyan/Purple = Forecast | Blue band = sample spread or historical residual range (see legend; coverage not guaranteed).",
        ha="center",
        color="#8b949e",
        fontsize=9,
    )
    plt.tight_layout(rect=[0.01, 0.03, 0.99, 0.94])

    out_dir.mkdir(parents=True, exist_ok=True)
    safe_name = disp.replace(":", "-")
    # The delivery ledger retains this exact artifact across pre-send retries.
    # A later inference must not overwrite an earlier forecast's chart.
    chart_path = out_dir / f"{safe_name}_kronos_multi_tf_{uuid4().hex}.png"
    fig.savefig(chart_path, facecolor=fig.get_facecolor(), edgecolor="none")
    plt.close(fig)

    return {
        "ticker": ticker,
        "display_ticker": disp,
        "chart_path": str(chart_path),
        "timeframes": summaries,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Kronos multi-timeframe forecasts for Discord")
    parser.add_argument("--tickers", default="SPY,X:BTCUSD", help="Comma-separated tickers")
    parser.add_argument("--intervals", default="5,15,60,1440", help="Comma-separated intervals in minutes")
    parser.add_argument("--lookback", type=int, default=400, help="Historical candle lookback (min 200 for EMA200)")
    parser.add_argument("--samples", type=int, default=5, help="Independent model paths (2–20)")
    parser.add_argument("--temperature", type=float, default=1.0, help="Sampling temperature (0.1–2)")
    parser.add_argument("--model-weight", type=float, default=0.25, help="Model weight in blend with last close (0–1; also applied during calibration warm-up)")
    parser.add_argument("--equity-session", choices=("regular", "all"), default="all", help="Equity history: all available provider sessions (default) or regular hours only; never invents overnight data")
    parser.add_argument("--calibration-state", type=Path, default=None, help="Optional local outcome-history state file")
    parser.add_argument("--slot", default="Scheduled", help="Schedule slot label")
    parser.add_argument("--model-dir", default=str(ROOT / "models" / "Kronos-small"), help="Kronos model path")
    parser.add_argument("--tokenizer-dir", default=str(ROOT / "models" / "Kronos-Tokenizer-base"), help="Kronos tokenizer path")
    parser.add_argument("--out-dir", default=str(ROOT / "outputs" / "discord"), help="Output directory for PNG charts")
    args = parser.parse_args()
    if not 2 <= args.samples <= 20 or not np.isfinite(args.temperature) or not 0.1 <= args.temperature <= 2 or not np.isfinite(args.model_weight) or not 0 <= args.model_weight <= 1:
        parser.error("samples must be 2–20, temperature 0.1–2 and model weight 0–1")
    calibration_state = load_calibration(args.calibration_state) if args.calibration_state else None
    model_signature = artifact_signature(Path(args.model_dir), Path(args.tokenizer_dir))

    tickers = [t.strip().upper() for t in args.tickers.split(",") if t.strip()]
    intervals = [int(x.strip()) for x in args.intervals.split(",") if x.strip()]
    out_dir = Path(args.out_dir)

    predictor, device = _load_predictor(Path(args.model_dir), Path(args.tokenizer_dir), max_context=512)
    feed = PolygonFeed()

    results = []
    for ticker in tickers:
        results.append(
            generate_ticker_forecast(
                feed=feed,
                predictor=predictor,
                ticker=ticker,
                intervals=intervals,
                out_dir=out_dir,
                lookback=max(args.lookback, 250),
                slot_label=args.slot,
                sample_count=args.samples,
                temperature=args.temperature,
                model_weight=args.model_weight,
                calibration_state=calibration_state,
                model_name=Path(args.model_dir).name,
                tokenizer_name=Path(args.tokenizer_dir).name,
                model_signature=model_signature,
                equity_session=args.equity_session,
            )
        )

    if args.calibration_state and calibration_state is not None:
        save_calibration(args.calibration_state, calibration_state)

    payload = {
        "success": True,
        "generated_at": pd.Timestamp.now(tz="UTC").isoformat(),
        "device": device,
        "model": Path(args.model_dir).name,
        "sample_count": args.samples,
        "temperature": args.temperature,
        "configured_model_weight": args.model_weight,
        "equity_session": args.equity_session,
        "provider": "Polygon/Massive REST aggregates",
        "model_fingerprint": model_signature,
        "configuration_fingerprint": hashlib.sha256(json.dumps({
            "tickers": tickers, "intervals": intervals, "lookback": max(args.lookback, 250),
            "samples": args.samples, "temperature": args.temperature,
            "model_weight": args.model_weight, "equity_session": args.equity_session,
            "model_signature": model_signature,
        }, sort_keys=True).encode()).hexdigest(),
        "slot": args.slot,
        "results": results,
    }
    print(json.dumps(payload))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
