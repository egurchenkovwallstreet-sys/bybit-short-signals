# Топ‑100 индикаторов для анализа движения цены (research)

**Версия:** `indicators-top100-v1` (2026-12-09)  
**Источник данных:** только **открытые** рыночные данные (OHLCV с биржи: klines, turnover/volume).  
**Не входит:** логика НВ, NB1, NW‑smoother прод‑бота, журнал сделок, Redis, внутренние фильтры `em6_*`.

**Единица расчёта:** последняя **закрытая** свеча выбранного TF (M5 / M15 / M30 / 1h / 4h).  
**Прогон:** недельными окнами по монетам; мультитаймфрейм — см. [MTF_OVERLAY.md](./MTF_OVERLAY.md).

Обозначения: `C,H,L,O,V` — close, high, low, open, volume; `n` — период; `dist% = (C - line) / C * 100`; `slope%` — изменение линии за 1 бар в %.

---

## A. Скользящие средние и цена относительно них (20)

| ID | Имя | Кратко |
|----|-----|--------|
| A01 | SMA_20 | Simple MA 20 |
| A02 | SMA_50 | Simple MA 50 |
| A03 | SMA_100 | Simple MA 100 |
| A04 | SMA_200 | Simple MA 200 |
| A05 | EMA_9 | Exponential MA 9 |
| A06 | EMA_20 | EMA 20 |
| A07 | EMA_50 | EMA 50 |
| A08 | EMA_100 | EMA 100 |
| A09 | EMA_200 | EMA 200 |
| A10 | WMA_20 | Weighted MA 20 |
| A11 | HMA_20 | Hull MA 20 |
| A12 | KAMA_30 | Kaufman adaptive MA 30 |
| A13 | DEMA_20 | Double EMA 20 |
| A14 | TEMA_20 | Triple EMA 20 |
| A15 | dist_SMA200_pct | (C − SMA200) / C × 100 |
| A16 | dist_EMA50_pct | (C − EMA50) / C × 100 |
| A17 | dist_EMA200_pct | (C − EMA200) / C × 100 |
| A18 | EMA20_slope_pct | ΔEMA20 / EMA20 × 100 за 1 бар |
| A19 | EMA50_slope_pct | ΔEMA50 / EMA50 × 100 за 1 бар |
| A20 | EMA200_slope_pct | ΔEMA200 / EMA200 × 100 за 1 бар |

---

## B. Тренд: наклон, кроссы, положение цены (12)

| ID | Имя | Кратко |
|----|-----|--------|
| B01 | EMA20_gt_EMA50 | 1 если EMA20 > EMA50, иначе 0 |
| B02 | EMA50_gt_EMA200 | 1 если EMA50 > EMA200 |
| B03 | EMA20_gt_EMA200 | 1 если EMA20 > EMA200 |
| B04 | price_gt_EMA20 | C > EMA20 |
| B05 | price_gt_EMA200 | C > EMA200 |
| B06 | golden_cross_20_50 | EMA20 пересёк EMA50 снизу за 1 бар |
| B07 | death_cross_20_50 | EMA20 пересёк EMA50 сверху за 1 бар |
| B08 | ADX_14 | Average Directional Index 14 |
| B09 | plus_DI_14 | +DI 14 |
| B10 | minus_DI_14 | −DI 14 |
| B11 | Aroon_up_25 | Aroon Up 25 |
| B12 | Aroon_down_25 | Aroon Down 25 |

---

## C. Моментум (18)

| ID | Имя | Кратко |
|----|-----|--------|
| C01 | RSI_7 | RSI 7 |
| C02 | RSI_14 | RSI 14 |
| C03 | RSI_21 | RSI 21 |
| C04 | Stoch_K_14 | Stochastic %K 14 |
| C05 | Stoch_D_14 | Stochastic %D 14 |
| C06 | Stoch_K_21 | Stochastic %K 21 |
| C07 | MACD_line | MACD(12,26) линия |
| C08 | MACD_signal | MACD signal 9 |
| C09 | MACD_hist | MACD histogram |
| C10 | CCI_20 | Commodity Channel Index 20 |
| C11 | Williams_R_14 | Williams %R 14 |
| C12 | ROC_10 | Rate of change 10 баров, % |
| C13 | ROC_20 | Rate of change 20 баров, % |
| C14 | MOM_10 | Momentum 10 (C − C₁₀) |
| C15 | PPO | Percentage Price Oscillator |
| C16 | TSI | True Strength Index |
| C17 | Ultimate_Oscillator | Ultimate Oscillator |
| C18 | Fisher_transform | Fisher transform price (типичный период 10) |

---

## D. Волатильность и каналы (14)

| ID | Имя | Кратко |
|----|-----|--------|
| D01 | ATR_14 | Average True Range 14 |
| D02 | ATR_14_pct | ATR14 / C × 100 |
| D03 | NATR_14 | Normalized ATR 14, % |
| D04 | BB_upper_20 | Bollinger upper 20, 2σ |
| D05 | BB_lower_20 | Bollinger lower 20, 2σ |
| D06 | BB_width_20_pct | (upper − lower) / C × 100 |
| D07 | BB_pos_20 | (C − lower) / (upper − lower), 0–1 |
| D08 | Keltner_width_20 | EMA20 ± 2×ATR10, ширина / C × 100 |
| D09 | Donchian_high_20 | max(H) 20 |
| D10 | Donchian_low_20 | min(L) 20 |
| D11 | dist_Donchian_high_pct | (C − Donchian_high) / C × 100 |
| D12 | dist_Donchian_low_pct | (C − Donchian_low) / C × 100 |
| D13 | squeeze_on | BB inside Keltner (TTM squeeze flag) |
| D14 | HV_20 | Historical volatility 20 (log returns, annualized или % за бар — зафиксировать в коде как `HV_20_pct_bar`) |

---

## E. Объём и поток (12)

| ID | Имя | Кратко |
|----|-----|--------|
| E01 | OBV | On-Balance Volume (уровень) |
| E02 | OBV_slope_5 | ΔOBV за 5 баров |
| E03 | VWAP_session | VWAP (с начала недельного окна или календарной сессии — в коде метка `anchor`) |
| E04 | dist_VWAP_pct | (C − VWAP) / C × 100 |
| E05 | MFI_14 | Money Flow Index 14 |
| E06 | CMF_20 | Chaikin Money Flow 20 |
| E07 | AD_line | Accumulation/Distribution |
| E08 | vol_SMA_20 | SMA volume 20 |
| E09 | vol_ratio_20 | V / vol_SMA_20 |
| E10 | vol_spike | V > 2 × vol_SMA_20 |
| E11 | turnover_proxy | V × C (если turnover нет в API) |
| E12 | VP_poc_dist_pct | Distance to POC объёмного профиля окна (неделя); POC = цена бина с max ΣV |

---

## F. Структура рынка: свинги, диапазон, уровни (14)

| ID | Имя | Кратко |
|----|-----|--------|
| F01 | swing_high_5 | локальный максимум 5 баров |
| F02 | swing_low_5 | локальный минимум 5 баров |
| F03 | HH_flag | higher high vs prev swing |
| F04 | HL_flag | higher low |
| F05 | LH_flag | lower high |
| F06 | LL_flag | lower low |
| F07 | range_24_pct | (max H − min L) / C × 100 за 24 бара TF |
| F08 | range_48_pct | то же за 48 баров |
| F09 | dist_swing_high_pct | (C − last swing high) / C × 100 |
| F10 | dist_swing_low_pct | (C − last swing low) / C × 100 |
| F11 | pivot_PP | Classic pivot point (H+L+C)/3 пред. бар |
| F12 | dist_pivot_pct | (C − PP) / C × 100 |
| F13 | inside_bar | H ≤ H₁, L ≥ L₁ |
| F14 | outside_bar | H > H₁, L < L₁ |

---

## G. Свечной профиль (8)

| ID | Имя | Кратко |
|----|-----|--------|
| G01 | body_pct | \|C−O\| / C × 100 |
| G02 | upper_wick_pct | (H − max(O,C)) / C × 100 |
| G03 | lower_wick_pct | (min(O,C) − L) / C × 100 |
| G04 | range_pct | (H − L) / C × 100 |
| G05 | close_pos_in_range | (C − L) / (H − L) |
| G06 | bullish_bar | C > O |
| G07 | bearish_engulfing | паттерн 2 баров (стандартное определение) |
| G08 | doji | body_pct < 0.1 × range_pct |

---

## H. Статистика и регрессия (8)

| ID | Имя | Кратко |
|----|-----|--------|
| H01 | linreg_slope_20 | наклон линейной регрессии C за 20 баров, %/бар |
| H02 | linreg_r2_20 | R² регрессии 20 |
| H03 | zscore_20 | (C − mean₂₀) / std₂₀ |
| H04 | percentile_rank_50 | перцентиль C в окне 50 |
| H05 | autocorr_lag1_30 | автокорреляция returns lag1, окно 30 |
| H06 | skew_returns_30 | асимметрия лог-доходностей 30 |
| H07 | kurt_returns_30 | эксцесс лог-доходностей 30 |
| H08 | entropy_sign_20 | энтропия знака ΔC за 20 |

---

## I. Циклы и осцилляторы тренда (4)

| ID | Имя | Кратко |
|----|-----|--------|
| I01 | Hilbert_trendmode | HT trend vs cycle (упрощённый/quasi-Hilbert или замена: **R² тренда** vs **ATR%** — в коде alias) |
| I02 | DPO_20 | Detrended Price Oscillator 20 |
| I03 | TRIX_15 | TRIX 15 |
| I04 | Vortex_plus_14 | Vortex Indicator +VI 14 |

---

## J. Сглаживание ядром и альтернативные линии (4) — открытая литература

| ID | Имя | Кратко |
|----|-----|--------|
| J01 | NW_estimate | Nadaraya–Watson kernel regression (bandwidth `h`, window `w` — **фиксировать в research config**, не прод НВ) |
| J02 | dist_NW_pct | (C − NW) / C × 100 |
| J03 | NW_slope_pct | ΔNW / NW × 100 за 1 бар |
| J04 | NW_signal_cross | знак(C − NW) сменился за 1 бар |

---

## Итого: 100

| Блок | Кол-во |
|------|--------|
| A Скользящие | 20 |
| B Тренд | 12 |
| C Моментум | 18 |
| D Волатильность | 14 |
| E Объём | 12 |
| F Структура | 14 |
| G Свечи | 8 |
| H Статистика | 8 |
| I Циклы | 4 |
| J NW (research) | 4 |
| **Σ** | **100** |

---

## Правила фиксации в коде (следующий этап)

1. Каждый ID → одна колонка в `features_{symbol}_{tf}_{week}.parquet` (+ metadata `indicators-top100-v1`).
2. Периоды **не менять** без bump версии (`v2`).
3. Целевые метки для майнинга (отдельно от 100): `fwd_ret_1h`, `fwd_ret_4h`, `fwd_mfe_pct`, `fwd_mae_pct` — на том же TF или младшем.
4. Библиотеки: `numpy`, `pandas`; опционально `pandas-ta` / `ta-lib` только если даёт **то же определение**, иначе — явная формула в коде.

См. наложение старших TF: [MTF_OVERLAY.md](./MTF_OVERLAY.md).