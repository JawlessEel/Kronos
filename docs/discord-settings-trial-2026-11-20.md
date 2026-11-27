# Discord settings trial — 2026-11-20

Owner requested a new setup after several days of flat projected charts.

## Applied trial

Live TITAN `.env`: lookback **400 → 256**, temperature **1.0 → 0.8**. Five independent paths and 25% model / 75% last-close blend remain. Code defaults remain 400/1.0; the deployment override is reversible.

The 25% blend was damping 75% of the raw mean move. Charts now show the unblended model mean as a dashed gold diagnostic line, retain the blended/scored candles and their blue band, and disclose effective weight in two-line panel titles. A flat model output is still allowed. No directional move is fabricated.

Fixed blend weights now also apply during calibration warm-up, instead of silently reverting to raw 100% weight. Sample spreads are transformed consistently and explicitly labeled uncalibrated; empirical residual bands still require 12 compatible matured origins. Existing histories are retained, and the changed context receives an isolated series key.

## Exploratory comparison

Real installed Kronos-small weights; actual completed Polygon REST bars with current all-session equity calendars; unchanged production horizons. Four model settings (lookbacks 400/256 × temperatures 1.0/0.8), five paths per origin, paired deterministic seeds, tested at weights 25%/50%. There were 12 exact-calendar, non-overlapping windows per ticker/timeframe. The first eight selected the candidate; the final four were reserved for checking it. Windows from different timeframes/assets are correlated. This is a small exploratory replay, not a profitability or reliable-accuracy claim.

Selection metric: equally weighted mean of each series’ percentage endpoint MAE divided by its own no-change MAE. The selected 256/0.8/25% candidate scored 1.0323 versus 1.0537 for the old setup on selection windows. On reserved windows these were 1.0254 versus 1.2113. Thus the candidate improved on the old setup but still did not beat no-change overall. Daily forecasts and BTC five-minute forecasts regressed; the owner-requested deployment is a trial, not a general accuracy promotion.

Reserved-window endpoint MAE (% of input close):

| Ticker | Candle interval | Old setup | New trial | No change |
|---|---:|---:|---:|---:|
| SPY | 5m | 0.4085 | 0.1903 | 0.2007 |
| X:BTCUSD | 5m | 0.9464 | 0.9827 | 0.9326 |
| SPY | 15m | 1.4509 | 1.1930 | 1.1190 |
| X:BTCUSD | 15m | 1.6348 | 1.4431 | 1.5141 |
| SPY | 60m | 1.6469 | 1.5659 | 1.5992 |
| X:BTCUSD | 60m | 2.7145 | 2.3315 | 2.2855 |
| SPY | 1440m | 2.3046 | 2.3923 | 2.1394 |
| X:BTCUSD | 1440m | 6.5887 | 7.2392 | 6.7995 |

Local replay artifacts (excluded from Git): `outputs/reliability/settings_trial_2026-11-20.json`, `settings_trial_2026-11-20.py`, and `settings_trial_score_2026-11-20.py`. No replay was seeded into production calibration history.

## Verification and operational impact

- 65 Kronos tests passed across forecast rendering, calibration, settings, feed, and scheduled replay; after the final title/warm-up assertions, the 18 directly affected tests passed again. One existing Plotly/pandas deprecation warning remains.
- `scripts/verify_setup.py` passed using the existing live interpreter/site-packages: real model loading and 120 predicted/actual timestamp-aligned rows on MPS. The known broken `.venv/bin/python` launcher was bypassed using the existing documented production interpreter; no environment or dependency changes.
- TITAN’s 57 targeted Kronos tests passed. Preflight passed both before and after the local setting change. No full bot suite or manual DB mutation/migration was run.
- Scheduled BTC post at 16:01:09 UTC was independently retrieved from Discord with its image (message `1573367607179083837`). This verified the new raw-line display under the old settings; title crowding seen in that image was then fixed.
- Both tickers generated fresh four-panel forecasts with the final 256/0.8/25% setup through the bot service and actual runner; both images were inspected. Validation used a temporary calibration-state copy, without sending a message or modifying production calibration.
- TITAN stopped gracefully and restarted with 103 active plugins, zero failed (new PID 44536). Final-preset scheduled Discord delivery has not yet occurred; the next normal slot will use it. Prepared delivery snapshots retain their original settings and charts.
- Schedules, horizons, ledger schema, order-placement disable, and options WebSocket prohibition are unchanged.

## Rollback

Restore `KRONOS_PREDICTIONS_LOOKBACK=400` and `KRONOS_PREDICTIONS_TEMPERATURE=1.0` in TITAN’s local `.env`, then follow its graceful restart procedure. Retain calibration/delivery histories and immutable chart artifacts. The old context histories remain available. Warm-up now honors explicit model weight; the raw diagnostic overlay can remain with either preset.

After enough new-context endpoints mature, use `!kronos_outcomes` and the recorded configuration fingerprints to evaluate live behavior. Do not interpret narrow uncalibrated sample spreads as reliable prediction intervals.
