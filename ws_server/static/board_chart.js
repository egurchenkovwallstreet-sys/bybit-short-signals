/* Общий график досок: свечи, объём, стакан по цене, prefetch свечей. */

window.boardChart = {
  TF: [
    ["1", "1m"],
    ["3", "3m"],
    ["5", "5m"],
    ["15", "15m"],
    ["30", "30m"],
    ["60", "1H"],
    ["240", "4H"],
    ["D", "1D"],
  ],
  FETCH_DAYS: 30,
  FETCH_BARS: 300,
  /** Параллельный коридор: SMA25 (H+L+C)/3 + второй проход для более гладкой оси. */
  AVG_SMA_PERIOD: 25,
  AVG_SMA_SMOOTH_PASS: 8,
  AVG_SMA_RANGE_HALF_FACTOR: 2.2,
  /** Доп. множитель полуширины (ещё +20% к прежнему 1.1 → 1.32). */
  AVG_SMA_WIDTH_SCALE: 1.32,
  AVG_SMA_UPPER_COLOR: "#ff5d73",
  AVG_SMA_LOWER_COLOR: "#3dd68c",
  AVG_SMA_FILL_UPPER: "rgba(255, 93, 115, 0.05)",
  AVG_SMA_FILL_LOWER: "rgba(61, 214, 140, 0.05)",
  EMA_PERIOD: 60,
  /** Второй проход SMA по EMA для более гладкой линии (не 333). */
  EMA_SMOOTH_PASS: 12,
  EMA_LINE_COLOR: "#58a6ff",
  /** 333: полосы EMA60 ± доля от значения центральной EMA60. */
  EMA_333_OFFSET_PCT: 0.02,
  EMA_333_UPPER_COLOR: "#ff5d73",
  EMA_333_LOWER_COLOR: "#3dd68c",
  /** Заливка mid→upper зелёная, mid→lower красная; 92% прозрачности → alpha 0.08. */
  EMA_333_FILL_UPPER: "rgba(61, 214, 140, 0.08)",
  EMA_333_FILL_LOWER: "rgba(255, 93, 115, 0.08)",
  INTERVAL_MINUTES: { 1: 1, 5: 5, 15: 15, 30: 30, 60: 60, 240: 240, D: 1440 },
  INTERVAL_SEC: {
    1: 60,
    3: 180,
    5: 300,
    15: 900,
    30: 1800,
    60: 3600,
    240: 14400,
    D: 86400,
  },
  /** Подписи оси времени: Москва (UTC+3, без DST). Данные биржи — UTC. */
  CHART_MSK_OFFSET_SEC: 3 * 3600,
  PREFETCH_CONCURRENCY: 1,
  PREFETCH_COOLDOWN_MS: 90_000,
  _assetCache: new Map(),
  _prefetchQueue: [],
  _prefetchActive: 0,
  _prefetchInflight: new Set(),
  /** Стакан: глубина ±30% от mid в обе стороны. */
  BOOK_DEPTH_PCT: 0.3,
  /** Стакан на графике — те же ±30% и бины, что в панели справа. */
  BOOK_CHART: {
    depthPct: 0.3,
    binTicks: 5,
  },
  /** Оценочные зоны ликвидации на графике (слева). */
  LIQ_CHART: {
    depthPct: 0.35,
    refreshMs: 45_000,
    /** Макс. ширина полоски — доля ширины графика от левого края. */
    widthPct: 0.3,
  },
  /** Суммы ликвидаций у свечей (Buy=long, Sell=short). */
  LIQ_CANDLE: {
    minUsd: 500,
    /** Иконки ликвидаций на последних N свечах (минимум 5). */
    recentBars: 5,
    barFetchMs: 8_000,
  },
  _liqBarFetch: new Map(),
  _liqZonesFetch: new Map(),
  BOOK_PANEL: {
    maxGridRowsPerSide: 320,
    /** Объединение уровней: N тиков цены в одну строку (сумма объёма). */
    binTicks: 5,
  },
  _bookFetch: new Map(),

  normalizeBookSide(side) {
    const out = [];
    if (!side) return out;
    if (Array.isArray(side)) {
      for (const row of side) {
        if (Array.isArray(row) && row.length >= 2) {
          out.push([Number(row[0]), Number(row[1])]);
        } else if (row && typeof row === "object") {
          const p = Number(row.price ?? row[0]);
          const s = Number(row.size ?? row[1] ?? row.qty);
          if (p > 0 && s > 0) out.push([p, s]);
        }
      }
      return out;
    }
    if (typeof side === "object") {
      for (const [p, s] of Object.entries(side)) {
        const price = Number(p);
        const size = Number(s);
        if (price > 0 && size > 0) out.push([price, size]);
      }
    }
    return out;
  },

  inferPriceTick(price) {
    const p = Math.abs(Number(price));
    if (!p || Number.isNaN(p)) return 0.0001;
    const exp = Math.floor(Math.log10(p));
    return 10 ** (exp - 4);
  },

  bookMidPrice(book, refPrice) {
    const bids = window.boardChart.normalizeBookSide(book?.bids);
    const asks = window.boardChart.normalizeBookSide(book?.asks);
    const bestBid = bids.length ? Math.max(...bids.map(([p]) => p)) : 0;
    const bestAsk = asks.length ? Math.min(...asks.map(([p]) => p)) : 0;
    const mid = Number(refPrice);
    if (bestBid > 0 && bestAsk > 0) return (bestBid + bestAsk) / 2;
    if (mid > 0 && !Number.isNaN(mid)) return mid;
    if (bestBid > 0) return bestBid;
    if (bestAsk > 0) return bestAsk;
    return 0;
  },

  wallTag(wall) {
    if (!wall) return "";
    const kind =
      wall.kind === "holding"
        ? "стена"
        : wall.kind === "building"
          ? "нарастает"
          : wall.kind === "spoof"
            ? "сняли"
            : "";
    if (!kind) return "";
    return `<span class="psc-book-wall psc-book-wall--${wall.kind}">${kind}</span>`;
  },

  bookBinSize(refPrice, binTicks) {
    const tick = window.boardChart.inferPriceTick(refPrice);
    const n = Math.max(1, Number(binTicks ?? window.boardChart.BOOK_PANEL.binTicks) || 10);
    return tick * n;
  },

  bucketPrice(price, step) {
    if (!(step > 0)) return price;
    const idx = Math.floor(Number(price) / step + 1e-12);
    return idx * step;
  },

  aggregateBookLevels(pairs, isBid, refPrice, binTicks) {
    const BC = window.boardChart;
    const n = Math.max(1, Number(binTicks) || 1);
    if (n <= 1) return BC.mergeBookLevels(pairs, isBid);
    const step = BC.bookBinSize(refPrice, n);
    const m = new Map();
    for (const [priceRaw, sizeRaw] of pairs) {
      const price = Number(priceRaw);
      const size = Number(sizeRaw);
      if (!(price > 0) || !(size > 0)) continue;
      const bucket = BC.bucketPrice(price, step);
      m.set(bucket, (m.get(bucket) || 0) + size);
    }
    const out = [...m.entries()].map(([price, size]) => ({ price, size, bid: isBid, step }));
    if (isBid) out.sort((a, b) => b.price - a.price);
    else out.sort((a, b) => a.price - b.price);
    return out;
  },

  /** Все ценовые бины в ±band от mid (в т.ч. без заявок — объём 0). */
  fillBookSideGrid(mid, lo, hi, step, isBid, sizeByPrice) {
    const BC = window.boardChart;
    const rows = [];
    if (!(step > 0) || !(mid > 0)) return rows;
    const cap = BC.BOOK_PANEL.maxGridRowsPerSide ?? 320;
    const eps = step * 1e-6;
    if (isBid) {
      let p = BC.bucketPrice(mid - step, step);
      while (p >= mid - eps) p = BC.bucketPrice(p - step, step);
      while (p >= lo - eps && rows.length < cap) {
        rows.push({ price: p, size: sizeByPrice.get(p) || 0, step, bid: true });
        p = BC.bucketPrice(p - step, step);
      }
    } else {
      let p = BC.bucketPrice(mid + step, step);
      while (p <= mid + eps) p = BC.bucketPrice(p + step, step);
      while (p <= hi + eps && rows.length < cap) {
        rows.push({ price: p, size: sizeByPrice.get(p) || 0, step, bid: false });
        p = BC.bucketPrice(p + step, step);
      }
    }
    return rows;
  },

  mergeBookLevels(pairs, isBid) {
    const m = new Map();
    for (const [priceRaw, sizeRaw] of pairs) {
      const price = Number(priceRaw);
      const size = Number(sizeRaw);
      if (!(price > 0) || !(size > 0)) continue;
      m.set(price, (m.get(price) || 0) + size);
    }
    const out = [...m.entries()].map(([price, size]) => ({ price, size, bid: isBid }));
    if (isBid) out.sort((a, b) => b.price - a.price);
    else out.sort((a, b) => a.price - b.price);
    return out;
  },

  prepareBookDepth(book, refPrice, depthPct, binTicksOverride) {
    const BC = window.boardChart;
    const band = depthPct ?? BC.BOOK_DEPTH_PCT;
    const mid = BC.bookMidPrice(book, refPrice);
    if (!mid || mid <= 0) {
      return { mid: 0, lo: 0, hi: 0, asks: [], bids: [], depthPct: band, walls: new Map() };
    }
    const lo = mid * (1 - band);
    const hi = mid * (1 + band);
    const inBand = (p) => p >= lo - 1e-12 && p <= hi + 1e-12;
    const bidsRaw = BC.normalizeBookSide(book?.bids).filter(([p]) => inBand(p));
    const asksRaw = BC.normalizeBookSide(book?.asks).filter(([p]) => inBand(p));
    const cap = BC.BOOK_PANEL.maxGridRowsPerSide ?? 320;
    let binTicks = binTicksOverride ?? BC.BOOK_PANEL.binTicks ?? 10;
    if (band >= 0.25) binTicks = Math.max(binTicks, 12);
    let step = BC.bookBinSize(mid, binTicks);
    const span = mid * band * 2;
    let estRows = step > 0 ? Math.ceil(span / step) : cap;
    while (estRows > cap && binTicks < 240) {
      binTicks += 6;
      step = BC.bookBinSize(mid, binTicks);
      estRows = step > 0 ? Math.ceil(span / step) : cap;
    }
    const bidsAgg = BC.aggregateBookLevels(bidsRaw, true, mid, binTicks);
    const asksAgg = BC.aggregateBookLevels(asksRaw, false, mid, binTicks);
    const bidMap = new Map(bidsAgg.map((r) => [r.price, r.size]));
    const askMap = new Map(asksAgg.map((r) => [r.price, r.size]));
    let bids = BC.fillBookSideGrid(mid, lo, hi, step, true, bidMap);
    let asks = BC.fillBookSideGrid(mid, lo, hi, step, false, askMap);
    const walls = new Map();
    for (const w of book?.walls || []) {
      const p = Number(w.price);
      if (p > 0) walls.set(p, w);
    }
    return { mid, lo, hi, asks, bids, depthPct: band, walls, binTicks };
  },

  bookPaneHtml(data) {
    const BC = window.boardChart;
    const { mid, lo, hi, asks, bids, depthPct, walls, binTicks } = data;
    const pct = Math.round((depthPct ?? BC.BOOK_DEPTH_PCT) * 100);
    const bin = Number(binTicks ?? BC.BOOK_PANEL.binTicks) || 20;
    if (!asks.length && !bids.length) {
      return `<p class="quiet">Нет заявок в ±${pct}% от ${BC.formatBookPrice(mid) || "цены"}. Загрузка с биржи…</p>`;
    }
    const step = asks[0]?.step || bids[0]?.step || BC.bookBinSize(mid, bin);
    const wallAt = (price) => {
      const hiP = price + (bin > 1 ? step : 0);
      for (const [p, w] of walls.entries()) {
        if (bin > 1) {
          if (p >= price - 1e-12 && p < hiP + 1e-12) return w;
        } else if (Math.abs(p - price) <= Math.max(price, p) * 0.00003) return w;
      }
      return null;
    };
    const maxAsk = Math.max(...asks.map((r) => r.size), 1);
    const maxBid = Math.max(...bids.map((r) => r.size), 1);
    const rowHtml = (r, side, maxVol) => {
      const empty = !(r.size > 0);
      const tag = empty ? "" : BC.wallTag(wallAt(r.price));
      const priceLabel = BC.formatBookPrice(r.price);
      const barPct = empty ? 0 : Math.max(4, Math.round((r.size / maxVol) * 100));
      return `<tr class="psc-book-tr ${side}${empty ? " psc-book-tr--empty" : ""}">
        <td class="psc-book-price">${priceLabel}</td>
        <td class="psc-book-vol">
          <span class="psc-book-vol-wrap">
            <span class="psc-book-vol-bar ${side}" style="width:${barPct}%"></span>
            <span class="psc-book-vol-text">${empty ? "—" : BC.formatBookSize(r.size)}${tag}</span>
          </span>
        </td>
      </tr>`;
    };
    const askRows = [...asks].reverse().map((r) => rowHtml(r, "ask", maxAsk)).join("");
    const bidRows = bids.map((r) => rowHtml(r, "bid", maxBid)).join("");
    const binOpts = [1, 5, 10, 20, 50]
      .map((t) => `<option value="${t}"${t === bin ? " selected" : ""}>${t} тик${t === 1 ? "" : "ов"}</option>`)
      .join("");
    return `<div class="psc-book-toolbar">
      <label class="quiet">Объединение</label>
      <select class="psc-book-bin" title="Сумма объёма за N шагов цены">${binOpts}</select>
      <span class="quiet psc-book-toolbar-hint">±${pct}% от mid · шкала = доля объёма</span>
    </div>
    <div class="psc-book-scroll">
      <div class="psc-book-scroll-pad">
        <table class="psc-book-table psc-book-table--dense">
          <thead><tr><th>Цена</th><th>Объём</th></tr></thead>
          <tbody class="psc-book-asks">${askRows || `<tr><td colspan="2" class="quiet">нет ask</td></tr>`}</tbody>
          <tbody class="psc-book-mid-body"><tr class="psc-book-mid-row" data-book-mid="1">
            <td colspan="2"><span class="psc-book-mid-tag">MID</span> <strong>${BC.formatBookPrice(mid)}</strong>
            <span class="quiet psc-book-mid-range">${BC.formatBookPrice(lo)} – ${BC.formatBookPrice(hi)}</span></td>
          </tr></tbody>
          <tbody class="psc-book-bids">${bidRows || `<tr><td colspan="2" class="quiet">нет bid</td></tr>`}</tbody>
        </table>
      </div>
    </div>`;
  },

  bookChartIdForPane(paneId) {
    const map = {
      "pump-scan-book-pane": "pump-scan-candle-chart",
      "x2-book-pane": "x2-candle-chart",
      "psc-book-pane": "psc-candle-chart",
    };
    return map[paneId] || null;
  },

  overlayHost(chartEl) {
    return chartEl?.closest?.(".psc-chart-wrap") || chartEl || null;
  },

  attachOverlayToHost(overlayEl, host, beforeEl) {
    if (!overlayEl || !host) return;
    if (overlayEl.parentElement !== host) {
      host.insertBefore(overlayEl, beforeEl || null);
    } else if (beforeEl && overlayEl.nextElementSibling !== beforeEl) {
      host.insertBefore(overlayEl, beforeEl);
    }
  },

  overlayPlotOffsetX(runtime) {
    const chartEl = runtime?._chartContainer;
    const host = runtime?.liqOverlayEl?.parentElement;
    if (!chartEl || !host) return 0;
    return chartEl.getBoundingClientRect().left - host.getBoundingClientRect().left;
  },

  clearLiqPriceLines(runtime) {
    if (!runtime?.series || !runtime._liqPriceLines?.length) return;
    for (const pl of runtime._liqPriceLines) {
      try {
        runtime.series.removePriceLine(pl);
      } catch (_e) {
        /* ignore */
      }
    }
    runtime._liqPriceLines = [];
  },

  syncLiqPriceLines(runtime, list) {
    const BC = window.boardChart;
    if (!runtime?.series) return;
    BC.clearLiqPriceLines(runtime);
    if (!list?.length) return;
    runtime._liqPriceLines = [];
    for (const z of list.slice(0, 16)) {
      const pending = Number(z.notional_pending_usd) || 0;
      if (pending <= 0) continue;
      const price = Number(z.price);
      if (!price || Number.isNaN(price)) continue;
      const color = z.side === "short" ? "rgba(255, 93, 115, 0.35)" : "rgba(61, 214, 140, 0.35)";
      runtime._liqPriceLines.push(
        runtime.series.createPriceLine({
          price,
          color,
          lineWidth: 1,
          lineStyle: 0,
          axisLabelVisible: false,
          title: "",
        }),
      );
    }
  },

  /** Pan/zoom по времени и цене; оверлеи синхронизируются в ensureBookOverlayHooks. */
  chartInteractionDefaults() {
    return {
      handleScroll: {
        mouseWheel: true,
        pressedMouseMove: true,
        horzTouchDrag: true,
        vertTouchDrag: true,
      },
      handleScale: {
        axisPressedMouseMove: { time: true, price: true },
        axisDoubleClickReset: { time: true, price: true },
        mouseWheel: true,
        pinch: true,
      },
      timeScale: {
        timeVisible: true,
        secondsVisible: false,
        rightOffset: 8,
        barSpacing: 7,
        fixLeftEdge: false,
        fixRightEdge: false,
      },
      rightPriceScale: { borderColor: "#2c3544", autoScale: true },
    };
  },

  markUserChartView(runtime) {
    if (!runtime?.series || runtime._programmaticChartView) return;
    runtime._userChartView = true;
    runtime.series.priceScale().applyOptions({ autoScale: false });
  },

  /** Горизонталь последней (формирующейся) свечи — правый край max-полоски liq. */
  lastCandleAnchorX(runtime) {
    const chart = runtime?.chart;
    const t = runtime._lastCandleTime;
    if (!chart || t == null) return null;
    const x = chart.timeScale().timeToCoordinate(t);
    if (x == null || Number.isNaN(x) || x <= 4) return null;
    return x;
  },

  syncChartOverlays(runtime) {
    const BC = window.boardChart;
    if (!runtime) return;
    if (runtime._syncOverlayRaf) return;
    runtime._syncOverlayRaf = requestAnimationFrame(() => {
      runtime._syncOverlayRaf = 0;
      BC.syncChartOverlaysNow(runtime);
    });
  },

  syncChartOverlaysNow(runtime) {
    const BC = window.boardChart;
    if (!runtime) return;
    const ctx = runtime._lastBookOverlay;
    if (ctx) BC.renderBookChartOverlay(runtime, ctx.book, ctx.refPrice, ctx.symbol, { skipLiqFetch: true });
    const liq = runtime._lastLiqCtx;
    if (liq) BC.renderLiqChartOverlay(runtime, liq.zones, liq.mark);
    BC.renderLiqCandleLabels(runtime);
    BC.syncAvgCorridorOverlay(runtime);
  },

  syncAvgCorridorOverlay(runtime) {
    const has333 = runtime?._maOverlayMode === "333" && runtime._ema333Bands?.length;
    const hasAvg = runtime?._avgCorridorBands?.length;
    if (!has333 && !hasAvg) return;
    if (runtime._corridorSyncRaf) return;
    runtime._corridorSyncRaf = requestAnimationFrame(() => {
      runtime._corridorSyncRaf = 0;
      const BC = window.boardChart;
      if (runtime._maOverlayMode === "333" && runtime._ema333Bands?.length) {
        BC.renderEma333BandOverlay(runtime);
      } else {
        BC.renderAvgCorridorOverlay(runtime);
      }
    });
  },

  scheduleThrottledOverlaySync(runtime) {
    const BC = window.boardChart;
    if (!runtime) return;
    const minMs = 72;
    const now = performance.now();
    const last = runtime._lastOverlaySyncMs || 0;
    if (now - last >= minMs) {
      runtime._lastOverlaySyncMs = now;
      runtime._overlaySyncTrailing = 0;
      BC.syncChartOverlaysNow(runtime);
      return;
    }
    if (runtime._overlaySyncTrailing) return;
    runtime._overlaySyncTrailing = window.setTimeout(() => {
      runtime._overlaySyncTrailing = 0;
      runtime._lastOverlaySyncMs = performance.now();
      BC.syncChartOverlaysNow(runtime);
    }, minMs);
  },

  resetChartSession(runtime, symbol) {
    const BC = window.boardChart;
    if (!runtime) return;
    runtime._activeSymbol = symbol || "";
    runtime._chartSymbol = symbol || "";
    runtime._lastBookOverlay = null;
    runtime._lastLiqCtx = null;
    runtime._liquidations = [];
    runtime._liqByBar = null;
    runtime._lastBars = [];
    runtime._liqFetchGen = (runtime._liqFetchGen || 0) + 1;
    if (runtime._bookOverlayTimer) clearTimeout(runtime._bookOverlayTimer);
    runtime._bookOverlayTimer = 0;
    if (runtime._liqBarLoadTimer) clearTimeout(runtime._liqBarLoadTimer);
    runtime._liqBarLoadTimer = 0;
    if (runtime.bookOverlayEl) runtime.bookOverlayEl.innerHTML = "";
    if (runtime.liqOverlayEl) runtime.liqOverlayEl.innerHTML = "";
    if (runtime.liqCandleOverlayEl) runtime.liqCandleOverlayEl.innerHTML = "";
    if (runtime.liqCandleTipEl) runtime.liqCandleTipEl.hidden = true;
    BC.clearLiqPriceLines(runtime);
    if (runtime.series) {
      runtime.series.setData([]);
      runtime.volumeSeries?.setData([]);
      runtime._avgCorridorBands = null;
      runtime._ema333Bands = null;
      if (runtime.avgCorridorOverlayEl) runtime.avgCorridorOverlayEl.innerHTML = "";
      runtime.ema50Series?.setData([]);
      runtime.ema60UpperSeries?.setData([]);
      runtime.ema60LowerSeries?.setData([]);
    }
  },

  patchLiveLastBar(bars, livePrice) {
    const p = Number(livePrice);
    if (!p || !bars?.length) return;
    const last = bars[bars.length - 1];
    last.close = p;
    last.high = Math.max(last.high, p);
    last.low = Math.min(last.low, p);
  },

  /** Если live-цена вне видимой шкалы — вернуть autoScale (пока пользователь не зумил вручную). */
  maybeFitLivePriceScale(runtime, livePrice) {
    const series = runtime?.series;
    const host = runtime?._chartContainer;
    if (!series || !host || runtime._userChartView) return;
    const p = Number(livePrice);
    if (!p || p <= 0) return;
    const y = series.priceToCoordinate(p);
    const plotH = Math.max(1, host.clientHeight * 0.76);
    if (y == null || Number.isNaN(y) || y < 8 || y > plotH - 8) {
      series.priceScale().applyOptions({ autoScale: true });
    }
  },

  chartOverlayReady(runtime, symbol) {
    if (!runtime?._lastBars?.length) return false;
    if (symbol && runtime._activeSymbol && symbol !== runtime._activeSymbol) return false;
    return true;
  },

  barTimeKey(time) {
    return typeof time === "object" ? JSON.stringify(time) : String(time);
  },

  barTimeToSec(time) {
    if (typeof time === "object") {
      return Math.floor(Date.UTC(time.year, time.month - 1, time.day) / 1000);
    }
    return Number(time) || 0;
  },

  liqEventMs(raw) {
    const n = Number(raw);
    if (!n || Number.isNaN(n)) return 0;
    return n > 1e12 ? n : n * 1000;
  },

  barUtcStartMs(bar, interval) {
    const BC = window.boardChart;
    if (bar._utcSec) return bar._utcSec * 1000;
    const sec = BC.barTimeToSec(bar.time);
    if (interval !== "D" && typeof bar.time !== "object") {
      return (sec - BC.CHART_MSK_OFFSET_SEC) * 1000;
    }
    return sec * 1000;
  },

  aggregateLiqByBar(bars, liquidations, interval) {
    const BC = window.boardChart;
    const stepMs = (BC.INTERVAL_SEC[interval] || 3600) * 1000;
    const meta = (bars || []).map((b, idx) => {
      const startMs = BC.barUtcStartMs(b, interval);
      const next = bars[idx + 1];
      const endMs = next ? BC.barUtcStartMs(next, interval) : startMs + stepMs;
      return { key: BC.barTimeKey(b.time), time: b.time, startMs, endMs };
    });
    const map = new Map();
    for (const m of meta) {
      map.set(m.key, { longUsd: 0, shortUsd: 0, events: [], time: m.time });
    }
    for (const ev of liquidations || []) {
      const ts = BC.liqEventMs(ev.time ?? ev.timestamp);
      if (!ts) continue;
      const price = Number(ev.price);
      const size = Number(ev.size);
      if (!price || !size) continue;
      const usd = price * size;
      const side = String(ev.side || "");
      let bucket = null;
      if (meta.length) {
        let lo = 0;
        let hi = meta.length - 1;
        let idx = -1;
        while (lo <= hi) {
          const mid = (lo + hi) >> 1;
          if (meta[mid].startMs <= ts) {
            idx = mid;
            lo = mid + 1;
          } else hi = mid - 1;
        }
        if (idx >= 0) {
          const m = meta[idx];
          if (ts < m.endMs || idx === meta.length - 1) bucket = map.get(m.key);
        }
      }
      if (!bucket) continue;
      const row = {
        side,
        price,
        size,
        usd,
        time: ts,
        position: side === "Buy" ? "long" : side === "Sell" ? "short" : ev.position || "",
      };
      bucket.events.push(row);
      if (side === "Buy") bucket.longUsd += usd;
      else if (side === "Sell") bucket.shortUsd += usd;
    }
    return map;
  },

  setChartLiquidations(runtime, liquidations) {
    const BC = window.boardChart;
    if (!runtime) return;
    runtime._liquidations = Array.isArray(liquidations) ? liquidations : [];
    if (!runtime._lastBars?.length) return;
    BC.scheduleLoadLiqBarSums(runtime);
  },

  scheduleLoadLiqBarSums(runtime) {
    const BC = window.boardChart;
    if (!runtime) return;
    if (runtime._liqBarLoadTimer) clearTimeout(runtime._liqBarLoadTimer);
    runtime._liqBarLoadTimer = setTimeout(() => {
      runtime._liqBarLoadTimer = 0;
      const sym = runtime._activeSymbol || runtime._chartSymbol;
      void BC.loadLiqBarSums(runtime, sym, runtime._chartInterval);
    }, 280);
  },

  applyLiqBarSums(runtime, barRows, interval) {
    const BC = window.boardChart;
    const iv = interval || runtime._chartInterval || "60";
    const map = new Map();
    for (const row of barRows || []) {
      const time = BC.candleTime(row.time, iv);
      if (!time) continue;
      map.set(BC.barTimeKey(time), {
        longUsd: Number(row.long_usd) || 0,
        shortUsd: Number(row.short_usd) || 0,
        events: [],
        time,
      });
    }
    const bars = runtime._lastBars || [];
    if (runtime._liquidations?.length && bars.length) {
      const lastBar = bars[bars.length - 1];
      const lastKey = BC.barTimeKey(lastBar.time);
      const liveMap = BC.aggregateLiqByBar([lastBar], runtime._liquidations, iv);
      const live = liveMap.get(lastKey);
      if (live && (live.longUsd > 0 || live.shortUsd > 0)) {
        map.set(lastKey, { longUsd: live.longUsd, shortUsd: live.shortUsd, events: [], time: lastBar.time });
      }
    }
    runtime._liqByBar = map;
    BC.renderLiqCandleLabels(runtime);
  },

  async loadLiqBarSums(runtime, symbol, interval) {
    const BC = window.boardChart;
    const sym = String(symbol || "").toUpperCase();
    const iv = interval || runtime?._chartInterval || "60";
    if (!sym || !runtime?._lastBars?.length) return;
    if (runtime._activeSymbol && sym !== runtime._activeSymbol) return;
    const n = BC.LIQ_CANDLE.recentBars || 10;
    const key = `${sym}|${iv}|${n}`;
    const now = Date.now();
    const hit = BC._liqBarFetch.get(key);
    if (hit?.bars && now - hit.ts < BC.LIQ_CANDLE.barFetchMs) {
      BC.applyLiqBarSums(runtime, hit.bars, iv);
      return;
    }
    if (hit?.pending) return;
    const job = fetch(
      `/api/liquidations-by-bar/${encodeURIComponent(sym)}?interval=${encodeURIComponent(iv)}&bars=${n}`,
    )
      .then((r) => (r.ok ? r.json() : null))
      .then((body) => {
        const rows = body?.bars;
        if (!Array.isArray(rows)) return;
        BC._liqBarFetch.set(key, { bars: rows, ts: Date.now(), pending: null });
        if (!runtime._activeSymbol || runtime._activeSymbol === sym) {
          BC.applyLiqBarSums(runtime, rows, iv);
        }
      })
      .catch(() => {})
      .finally(() => {
        const c = BC._liqBarFetch.get(key);
        if (c) c.pending = null;
      });
    BC._liqBarFetch.set(key, { ...(hit || {}), pending: job });
    await job;
  },

  ensureLiqCandleOverlay(runtime, chartEl) {
    const BC = window.boardChart;
    if (!runtime || !chartEl) return;
    const host = BC.overlayHost(chartEl);
    if (!host) return;
    if (!runtime.liqCandleOverlayEl) {
      const ov = document.createElement("div");
      ov.className = "psc-liq-candle-overlay";
      ov.setAttribute("aria-hidden", "true");
      runtime.liqCandleOverlayEl = ov;
    }
    if (!runtime.liqCandleTipEl) {
      const tip = document.createElement("div");
      tip.className = "psc-liq-candle-tip";
      tip.hidden = true;
      runtime.liqCandleTipEl = tip;
    }
    BC.attachOverlayToHost(runtime.liqCandleOverlayEl, host, runtime.bookOverlayEl || null);
    if (runtime.liqCandleTipEl.parentElement !== host) {
      host.appendChild(runtime.liqCandleTipEl);
    }
    BC.bindLiqCandleIconPopup(runtime, host);
  },

  bindLiqCandleIconPopup(runtime, host) {
    const BC = window.boardChart;
    if (!runtime || !host || runtime._liqIconPopupBound) return;
    runtime._liqIconPopupBound = true;
    let hideTimer = 0;
    const hide = () => {
      if (runtime.liqCandleTipEl) runtime.liqCandleTipEl.hidden = true;
    };
    const showFromBtn = (btn) => {
      const tip = runtime.liqCandleTipEl;
      if (!tip || !btn) return;
      const shortUsd = Number(btn.dataset.short) || 0;
      const longUsd = Number(btn.dataset.long) || 0;
      tip.innerHTML = `<div class="psc-liq-candle-tip-head"><span class="short">Short $${BC.formatBookSize(shortUsd)}</span> · <span class="long">Long $${BC.formatBookSize(longUsd)}</span></div>`;
      tip.hidden = false;
      const hostEl = tip.parentElement;
      if (!hostEl) return;
      const hostR = hostEl.getBoundingClientRect();
      const r = btn.getBoundingClientRect();
      const left = r.left - hostR.left + r.width / 2;
      const top = r.top - hostR.top - 6;
      tip.style.left = `${Math.round(left)}px`;
      tip.style.top = `${Math.round(top)}px`;
      tip.style.transform = "translate(-50%, -100%)";
    };
    host.addEventListener(
      "click",
      (e) => {
        const btn = e.target instanceof Element ? e.target.closest(".psc-liq-candle-icon") : null;
        if (!btn || !runtime.liqCandleOverlayEl?.contains(btn)) return;
        e.stopPropagation();
        showFromBtn(btn);
      },
      true,
    );
    host.addEventListener(
      "mouseover",
      (e) => {
        const btn = e.target instanceof Element ? e.target.closest(".psc-liq-candle-icon") : null;
        if (!btn || !runtime.liqCandleOverlayEl?.contains(btn)) return;
        if (hideTimer) clearTimeout(hideTimer);
        showFromBtn(btn);
      },
      true,
    );
    host.addEventListener(
      "mouseout",
      (e) => {
        const rel = e.relatedTarget;
        if (rel instanceof Element && (rel.closest(".psc-liq-candle-icon") || rel.closest(".psc-liq-candle-tip"))) {
          return;
        }
        hideTimer = window.setTimeout(hide, 220);
      },
      true,
    );
  },

  ensureLiqCandleHooks(runtime) {
    if (!runtime?.chart || runtime._liqCandleHooks) return;
    runtime._liqCandleHooks = true;
  },

  formatLiqUsd(usd) {
    const BC = window.boardChart;
    const n = Number(usd);
    if (!n || n < BC.LIQ_CANDLE.minUsd) return "";
    return BC.formatBookSize(n);
  },

  renderLiqCandleLabels(runtime) {
    const BC = window.boardChart;
    const el = runtime?.liqCandleOverlayEl;
    const chart = runtime?.chart;
    const series = runtime?.series;
    const bars = runtime._lastBars;
    const map = runtime._liqByBar;
    if (!el || !chart || !series || !bars?.length || !map) {
      if (el) el.innerHTML = "";
      return;
    }
    const range = chart.timeScale().getVisibleLogicalRange();
    if (!range) {
      el.innerHTML = "";
      return;
    }
    const offX = BC.overlayPlotOffsetX(runtime);
    const recentN = Math.max(5, BC.LIQ_CANDLE.recentBars || 5);
    const from = Math.max(0, bars.length - recentN);
    const to = bars.length - 1;
    const parts = [];
    for (let i = from; i <= to; i++) {
      const bar = bars[i];
      const key = BC.barTimeKey(bar.time);
      const agg = map.get(key) || { shortUsd: 0, longUsd: 0 };
      const shortUsd = Number(agg.shortUsd) || 0;
      const longUsd = Number(agg.longUsd) || 0;
      if (shortUsd <= 0 && longUsd <= 0) continue;
      const x = chart.timeScale().timeToCoordinate(bar.time);
      if (x == null || Number.isNaN(x)) continue;
      const anchorY = series.priceToCoordinate(Math.max(bar.high, bar.open, bar.close));
      if (anchorY == null || Number.isNaN(anchorY)) continue;
      const xPx = Math.round(x + offX);
      const yPx = Math.round(anchorY - 6);
      const title = `Short $${BC.formatBookSize(shortUsd)} · Long $${BC.formatBookSize(longUsd)}`;
      parts.push(
        `<button type="button" class="psc-liq-candle-icon" style="left:${xPx}px;top:${yPx}px" data-short="${shortUsd}" data-long="${longUsd}" title="${title}" aria-label="Ликвидации за свечу"><span aria-hidden="true">⚡</span></button>`,
      );
    }
    el.innerHTML = parts.join("");
  },

  scheduleBookChartOverlay(runtime, book, refPrice, symbol) {
    const BC = window.boardChart;
    if (!runtime) return;
    runtime._pendingBookOverlay = { book, refPrice, symbol };
    if (runtime._bookOverlayTimer) return;
    runtime._bookOverlayTimer = setTimeout(() => {
      runtime._bookOverlayTimer = 0;
      const p = runtime._pendingBookOverlay;
      runtime._pendingBookOverlay = null;
      if (p) BC.renderBookChartOverlay(runtime, p.book, p.refPrice, p.symbol, { skipLiqFetch: true });
    }, 320);
  },

  ensureBookOverlay(runtime, chartEl) {
    const BC = window.boardChart;
    if (!runtime || !chartEl) return;
    chartEl._boardRuntime = runtime;
    const host = BC.overlayHost(chartEl);
    if (!host) return;
    if (!runtime.bookOverlayEl) {
      const ov = document.createElement("div");
      ov.className = "psc-book-chart-overlay";
      ov.setAttribute("aria-hidden", "true");
      runtime.bookOverlayEl = ov;
    }
    BC.attachOverlayToHost(runtime.bookOverlayEl, host, null);
    BC.ensureLiqOverlay(runtime, chartEl);
    BC.ensureBookOverlayHooks(runtime);
  },

  ensureLiqOverlay(runtime, chartEl) {
    const BC = window.boardChart;
    if (!runtime || !chartEl) return;
    const host = BC.overlayHost(chartEl);
    if (!host) return;
    if (!runtime.liqOverlayEl) {
      const ov = document.createElement("div");
      ov.className = "psc-liq-chart-overlay";
      ov.setAttribute("aria-hidden", "true");
      runtime.liqOverlayEl = ov;
    }
    BC.attachOverlayToHost(runtime.liqOverlayEl, host, runtime.bookOverlayEl || null);
    BC.ensureLiqCandleOverlay(runtime, chartEl);
  },

  ensureBookOverlayHooks(runtime) {
    const BC = window.boardChart;
    if (!runtime?.chart || runtime._bookOverlayHooks) return;
    runtime._bookOverlayHooks = true;
    let rangeTimer = 0;
    const redraw = () => {
      if (rangeTimer) clearTimeout(rangeTimer);
      rangeTimer = setTimeout(() => {
        rangeTimer = 0;
        BC.syncChartOverlays(runtime);
      }, 150);
    };
    runtime.chart.timeScale().subscribeVisibleLogicalRangeChange(redraw);
    if (typeof runtime.chart.timeScale().subscribeSizeChange === "function") {
      runtime.chart.timeScale().subscribeSizeChange(redraw);
    }
    BC.ensureLiqCandleHooks(runtime);
    const host = runtime.chart?.chartElement?.() || runtime.bookOverlayEl?.parentElement;
    if (host && !runtime._chartInputHooks) {
      runtime._chartInputHooks = true;
      const mark = () => BC.markUserChartView(runtime);
      for (const ev of ["wheel", "mousedown", "touchstart"]) {
        host.addEventListener(ev, mark, { passive: true });
      }
    }
  },

  renderBookChartOverlay(runtime, book, refPrice, symbol, options) {
    const BC = window.boardChart;
    const el = runtime?.bookOverlayEl;
    const series = runtime?.series;
    if (!el || !series) return;
    const sym = symbol || runtime._lastBookOverlay?.symbol || "";
    if (sym && runtime._activeSymbol && sym !== runtime._activeSymbol) return;
    if (!BC.chartOverlayReady(runtime, sym)) {
      runtime._lastBookOverlay = { book, refPrice, symbol: sym };
      el.innerHTML = "";
      return;
    }
    if (sym) runtime._chartSymbol = sym;
    runtime._lastBookOverlay = { book, refPrice, symbol: sym };
    const chartCfg = BC.BOOK_CHART;
    const data = BC.prepareBookDepth(
      book,
      refPrice,
      chartCfg.depthPct ?? BC.BOOK_DEPTH_PCT,
      chartCfg.binTicks ?? BC.BOOK_PANEL.binTicks,
    );
    const { mid, asks, bids } = data;
    if (!mid) {
      el.innerHTML = "";
      if (sym && !options?.skipLiqFetch) BC.refreshLiqZonesOverlay(runtime, sym, refPrice);
      return;
    }
    runtime._overlayProbePrice = mid;
    const withVol = [
      ...asks.filter((r) => r.size > 0).map((r) => ({ ...r, side: "ask" })),
      ...bids.filter((r) => r.size > 0).map((r) => ({ ...r, side: "bid" })),
    ];
    const maxVol = Math.max(...withVol.map((r) => r.size), 1);
    const parts = [];
    const midY = series.priceToCoordinate(mid);
    if (midY != null) {
      parts.push(`<div class="psc-book-chart-mid" style="top:${Math.round(midY)}px"></div>`);
    }
    if (midY == null) {
      el.innerHTML = "";
      return;
    }
    for (const r of withVol) {
      const y = series.priceToCoordinate(r.price);
      if (y == null) continue;
      const yPx = Math.round(y);
      const bar = Math.min(100, Math.max(12, Math.round((r.size / maxVol) * 50) * 2));
      parts.push(`<div class="psc-book-chart-row ${r.side}" style="top:${yPx}px" title="${BC.formatBookPrice(r.price)} · ${BC.formatBookSize(r.size)}">
        <span class="psc-book-chart-bar" style="width:${bar}%"></span>
      </div>`);
    }
    el.innerHTML = parts.join("");
    if (sym && !options?.skipLiqFetch) BC.refreshLiqZonesOverlay(runtime, sym, refPrice);
  },

  async fetchLiqZones(symbol, interval) {
    const BC = window.boardChart;
    const iv = interval || "60";
    const key = `${symbol}|${iv}`;
    const bucket = BC.getAssetBucket(symbol);
    const now = Date.now();
    if (bucket.liq?.zones?.length && now - bucket.liqAt < BC.LIQ_CHART.refreshMs) return bucket.liq;
    const cached = BC._liqZonesFetch.get(key);
    if (cached?.data?.zones?.length && now - cached.ts < BC.LIQ_CHART.refreshMs) return cached.data;
    if (cached?.pending) return cached.pending;
    const job = BC._fetchLiqZonesRaw(symbol, iv)
      .catch(() => null)
      .finally(() => {
        const c = BC._liqZonesFetch.get(key);
        if (c) c.pending = null;
      });
    BC._liqZonesFetch.set(key, { ...(cached || {}), pending: job });
    let data = await job;
    if (data && !data.zones?.length) {
      data = await BC._fetchLiqZonesRaw(symbol, iv);
    }
    if (data?.zones?.length) {
      bucket.liq = data;
      bucket.liqAt = now;
      BC._liqZonesFetch.set(key, { data, ts: now, pending: null });
    }
    return data;
  },

  renderLiqChartOverlay(runtime, zones, mark) {
    const BC = window.boardChart;
    const el = runtime?.liqOverlayEl;
    const series = runtime?.series;
    if (!el || !series || !mark) return;
    if (!BC.chartOverlayReady(runtime, runtime._chartSymbol)) {
      el.innerHTML = "";
      return;
    }
    runtime._overlayProbePrice = Number(mark) || runtime._overlayProbePrice;
    BC.clearLiqPriceLines(runtime);
    const pendingOnly = (zones || [])
      .map((z) => {
        const pending = Number(z.notional_pending_usd) || 0;
        const total = Number(z.notional_usd) || 0;
        const vol = pending > 0 ? pending : total;
        return { ...z, _vol: vol };
      })
      .filter((z) => z._vol > 0);
    if (!pendingOnly.length) {
      el.innerHTML = "";
      return;
    }
    const maxVol = Math.max(...pendingOnly.map((z) => z._vol), 1);
    const parts = [];
    for (const z of pendingOnly) {
      const y = series.priceToCoordinate(Number(z.price));
      if (y == null) continue;
      const yPx = Math.round(y);
      const barPct = Math.min(100, Math.max(10, Math.round((z._vol / maxVol) * 100)));
      const side = z.side === "short" ? "short" : "long";
      const src = z.source === "hist" ? "факт" : z.source === "model" ? "модель" : "смесь";
      parts.push(`<div class="psc-liq-chart-row ${side}" style="top:${yPx}px" title="${BC.formatBookPrice(z.price)} · ~$${BC.formatBookSize(z._vol)} · ${src}">
        <span class="psc-liq-chart-bar" style="width:${barPct}%"></span>
      </div>`);
    }
    el.innerHTML = parts.join("");
  },

  refreshLiqZonesOverlay(runtime, symbol, refPrice) {
    const BC = window.boardChart;
    if (!symbol || !runtime) return;
    if (runtime._activeSymbol && symbol !== runtime._activeSymbol) return;
    const interval = runtime._chartInterval || "60";
    const fetchGen = runtime._liqFetchGen || 0;
    void BC.fetchLiqZones(symbol, interval).then((data) => {
      if (fetchGen !== runtime._liqFetchGen) return;
      if (runtime._activeSymbol && symbol !== runtime._activeSymbol) return;
      if (!data?.zones?.length) return;
      const mark = Number(data.mark) || Number(refPrice);
      if (!mark) return;
      runtime._lastLiqCtx = { zones: data.zones, mark };
      BC.renderLiqChartOverlay(runtime, data.zones, mark);
    });
  },

  syncBookOverlayForChart(chartElId) {
    const BC = window.boardChart;
    const chartEl = document.getElementById(chartElId);
    const runtime = chartEl?._boardRuntime;
    if (runtime) BC.syncChartOverlays(runtime);
  },

  bookSectionHtml(paneId) {
    return `<div class="psc-book-section">
      <div class="psc-book-head">
        <h3 class="psc-info-subhead">Стакан ±30%</h3>
        <div class="psc-book-head-actions">
          <button type="button" class="psc-toggle-meta">Скрыть метрики</button>
          <button type="button" class="psc-book-fullscreen" title="Стакан на весь экран" aria-pressed="false">⛶</button>
        </div>
      </div>
      <div class="psc-book-pane" id="${paneId}"></div>
    </div>`;
  },

  setBookFullscreen(section, on) {
    if (!section) return;
    section.classList.toggle("psc-book-section--fullscreen", on);
    const btn = section.querySelector(".psc-book-fullscreen");
    if (btn) {
      btn.setAttribute("aria-pressed", on ? "true" : "false");
      btn.textContent = on ? "✕" : "⛶";
      btn.title = on ? "Вернуть стакан на место" : "Стакан на весь экран";
    }
    document.body.classList.toggle("psc-book-fs-active", on);
    const pane = section.querySelector(".psc-book-pane");
    if (pane) window.boardChart.scrollBookToMid(pane);
  },

  bookScrollEl(paneEl) {
    return paneEl?.querySelector(".psc-book-scroll") || paneEl;
  },

  ensureBookPaneScroll(paneEl) {
    if (!paneEl || paneEl._bookScrollHook) return;
    paneEl._bookScrollHook = true;
    paneEl.addEventListener(
      "scroll",
      (e) => {
        if (e.target.classList?.contains("psc-book-scroll")) paneEl._bookUserScrolled = true;
      },
      true,
    );
  },

  scrollBookToMid(paneEl) {
    const scrollEl = window.boardChart.bookScrollEl(paneEl);
    const midRow = scrollEl?.querySelector(".psc-book-mid-row");
    if (!scrollEl || !midRow) return;
    const apply = () => {
      const elRect = scrollEl.getBoundingClientRect();
      const rowRect = midRow.getBoundingClientRect();
      const rowCenter = rowRect.top - elRect.top + scrollEl.scrollTop + rowRect.height / 2;
      const top = rowCenter - scrollEl.clientHeight / 2;
      scrollEl.scrollTop = Math.max(0, Math.min(top, scrollEl.scrollHeight - scrollEl.clientHeight));
    };
    requestAnimationFrame(() => requestAnimationFrame(apply));
  },

  bookLevelCount(book) {
    const BC = window.boardChart;
    return BC.normalizeBookSide(book?.bids).length + BC.normalizeBookSide(book?.asks).length;
  },

  getAssetBucket(symbol) {
    const BC = window.boardChart;
    if (!symbol) return { intervals: new Map(), book: null, liq: null };
    let bucket = BC._assetCache.get(symbol);
    if (!bucket) {
      bucket = { intervals: new Map(), intervalAt: new Map(), book: null, bookAt: 0, liq: null, liqAt: 0 };
      BC._assetCache.set(symbol, bucket);
    }
    return bucket;
  },

  getCachedCandles(symbol, interval) {
    return window.boardChart.getAssetBucket(symbol).intervals.get(interval) || [];
  },

  paintCandlesFromCache(runtime, symbol, interval, resetScale, chartElId) {
    const BC = window.boardChart;
    const candles = BC.getCachedCandles(symbol, interval);
    if (candles.length < 24 || !runtime?.series) return false;
    BC.drawCandles(runtime, candles, interval, resetScale, chartElId);
    return true;
  },

  scheduleAssetsPrefetch(symbols, options) {
    const BC = window.boardChart;
    const list = [...new Set((symbols || []).filter(Boolean))];
    if (!list.length) return;
    const ivList =
      options?.intervals === undefined ? ["15", "60"] : Array.isArray(options.intervals) ? options.intervals : ["15", "60"];
    const priority = options?.priority === "high" ? 0 : 1;
    const wantBook = options?.book !== false;
    const wantLiq = options?.liq !== false;
    for (const symbol of list) {
      for (const interval of ivList) {
        BC._enqueueAssetJob({ kind: "klines", symbol, interval, priority, key: `k:${symbol}:${interval}` });
      }
      if (wantBook) BC._enqueueAssetJob({ kind: "book", symbol, priority, key: `b:${symbol}` });
      if (wantLiq && ivList.length) {
        const iv = ivList[0] || "60";
        BC._enqueueAssetJob({ kind: "liq", symbol, interval: iv, priority, key: `l:${symbol}:${iv}` });
      }
    }
    BC._drainAssetPrefetch();
  },

  _enqueueAssetJob(job) {
    const BC = window.boardChart;
    if (BC._prefetchInflight.has(job.key)) return;
    const bucket = BC.getAssetBucket(job.symbol);
    const now = Date.now();
    if (job.kind === "klines") {
      const candles = bucket.intervals.get(job.interval) || [];
      const at = bucket.intervalAt.get(job.interval) || 0;
      const need = BC.FETCH_BARS || 300;
      if (candles.length >= Math.min(need, 120) && now - at < BC.PREFETCH_COOLDOWN_MS) return;
      if (BC._prefetchQueue.some((j) => j.key === job.key)) return;
    } else if (job.kind === "book") {
      if (bucket.book && BC.bookLevelCount(bucket.book) >= 3 && now - bucket.bookAt < BC.PREFETCH_COOLDOWN_MS) return;
      if (BC._prefetchQueue.some((j) => j.key === job.key)) return;
    } else if (job.kind === "liq") {
      if (bucket.liq && now - bucket.liqAt < BC.LIQ_CHART.refreshMs) return;
      if (BC._prefetchQueue.some((j) => j.key === job.key)) return;
    }
    if (job.priority === 0) BC._prefetchQueue.unshift(job);
    else BC._prefetchQueue.push(job);
  },

  _drainAssetPrefetch() {
    const BC = window.boardChart;
    while (BC._prefetchActive < BC.PREFETCH_CONCURRENCY && BC._prefetchQueue.length) {
      const job = BC._prefetchQueue.shift();
      if (!job) break;
      BC._prefetchActive += 1;
      BC._prefetchInflight.add(job.key);
      void BC._runPrefetchJob(job)
        .catch(() => {})
        .finally(() => {
          BC._prefetchInflight.delete(job.key);
          BC._prefetchActive -= 1;
          BC._drainAssetPrefetch();
        });
    }
  },

  async _runPrefetchJob(job) {
    const BC = window.boardChart;
    const bucket = BC.getAssetBucket(job.symbol);
    if (job.kind === "klines") {
      const candles = await BC._fetchKlines(job.symbol, job.interval, false);
      if (candles.length) {
        bucket.intervals.set(job.interval, candles);
        bucket.intervalAt.set(job.interval, Date.now());
        if (typeof BC._notifyKlines === "function") BC._notifyKlines(job.symbol, job.interval);
      }
      return;
    }
    if (job.kind === "book") {
      const book = await BC.fetchBookFromApi(job.symbol, false);
      if (book && BC.bookLevelCount(book) >= 3) {
        bucket.book = book;
        bucket.bookAt = Date.now();
      }
      return;
    }
    if (job.kind === "liq") {
      const data = await BC._fetchLiqZonesRaw(job.symbol, job.interval || "60");
      if (data) {
        bucket.liq = data;
        bucket.liqAt = Date.now();
      }
    }
  },

  async fetchBookFromApi(symbol, refresh) {
    const force = refresh === true;
    try {
      const q = force ? "?refresh=1" : "";
      const res = await fetch(`/api/orderbook/${encodeURIComponent(symbol)}${q}`);
      if (!res.ok) return null;
      const payload = await res.json();
      const book = payload.book || null;
      if (book && window.boardChart.bookLevelCount(book) >= 3) {
        const bucket = window.boardChart.getAssetBucket(symbol);
        bucket.book = book;
        bucket.bookAt = Date.now();
      }
      return book;
    } catch (_e) {
      return null;
    }
  },

  async _fetchLiqZonesRaw(symbol, interval) {
    try {
      const res = await fetch(
        `/api/liquidation-zones/${encodeURIComponent(symbol)}?interval=${encodeURIComponent(interval || "60")}`,
      );
      if (!res.ok) return null;
      return await res.json();
    } catch (_e) {
      return null;
    }
  },

  renderBookPane(containerId, book, refPrice, symbol, options) {
    const el = document.getElementById(containerId);
    if (!el) return;
    const sym = symbol || "";
    const BC = window.boardChart;
    const paint = (b) => {
      const scrollEl = BC.bookScrollEl(el);
      const prevScroll = scrollEl.scrollTop;
      const centerKey = `${sym}|${containerId}`;
      const isNewOpen = Boolean(sym) && el._bookCenterKey !== centerKey;
      if (isNewOpen) {
        el._bookCenterKey = centerKey;
        el._bookUserScrolled = false;
      }
      const data = BC.prepareBookDepth(b, refPrice);
      el.innerHTML = BC.bookPaneHtml(data);
      el._bookCtx = { book: b, refPrice, symbol: sym };
      const chartId = BC.bookChartIdForPane(containerId);
      const chartEl = chartId ? document.getElementById(chartId) : null;
      if (chartEl?._boardRuntime) {
        if (sym) chartEl._boardRuntime._chartSymbol = sym;
        if (isNewOpen || options?.centerMid) {
          BC.renderBookChartOverlay(chartEl._boardRuntime, b, refPrice, sym, { skipLiqFetch: true });
        } else {
          BC.scheduleBookChartOverlay(chartEl._boardRuntime, b, refPrice, sym);
        }
      }
      BC.ensureBookPaneScroll(el);
      const sc = BC.bookScrollEl(el);
      if (options?.centerMid || isNewOpen) BC.scrollBookToMid(el);
      else if (el._bookUserScrolled) sc.scrollTop = prevScroll;
    };
    const cached = sym ? BC.getAssetBucket(sym).book : null;
    if ((!book || BC.bookLevelCount(book) < 3) && cached && BC.bookLevelCount(cached) >= 3) {
      book = cached;
    }
    if (book && BC.bookLevelCount(book) >= 3) {
      paint(book);
      BC.scheduleAssetsPrefetch([sym], { intervals: [], book: true, liq: false, priority: "low" });
      return;
    }
    el.innerHTML = '<p class="quiet">Загрузка стакана…</p>';
    if (!sym) return;
    const pending = BC._bookFetch.get(sym);
    if (pending) {
      void pending.then((b) => b && paint(b));
      return;
    }
    const job = BC.fetchBookFromApi(sym, false)
      .then((b) => b || BC.fetchBookFromApi(sym, true))
      .finally(() => {
        BC._bookFetch.delete(sym);
      });
    BC._bookFetch.set(sym, job);
    void job.then((b) => {
      if (b) paint(b);
      else el.innerHTML = '<p class="quiet">Стакан пока недоступен — идёт фоновая загрузка.</p>';
    });
  },

  createRuntime() {
    return {
      chart: null,
      series: null,
      volumeSeries: null,
      avgCorridorOverlayEl: null,
      _avgCorridorBands: null,
      ema50Series: null,
      ema60UpperSeries: null,
      ema60LowerSeries: null,
      _maOverlayMode: "default",
      priceRange: { min: 0, max: 0 },
      chartGen: 0,
    };
  },

  barAvgPrice(bar) {
    const b = bar || {};
    return (Number(b.high) + Number(b.low) + Number(b.close)) / 3;
  },

  smaRollingValues(values, period, skipNull) {
    const p = period;
    const out = new Array(values.length).fill(null);
    if (p < 1 || !values.length) return out;
    if (skipNull) {
      for (let i = 0; i < values.length; i++) {
        let sum = 0;
        let count = 0;
        const start = Math.max(0, i - p + 1);
        for (let j = start; j <= i; j++) {
          const v = values[j];
          if (v == null || Number.isNaN(v)) continue;
          sum += v;
          count++;
        }
        if (count >= p) out[i] = sum / count;
      }
      return out;
    }
    let sum = 0;
    for (let i = 0; i < values.length; i++) {
      sum += values[i];
      if (i >= p) sum -= values[i - p];
      if (i >= p - 1) out[i] = sum / p;
    }
    return out;
  },

  emaRollingValues(values, period) {
    const p = period;
    const out = new Array(values?.length || 0).fill(null);
    if (p < 1 || !values?.length) return out;
    const k = 2 / (p + 1);
    let ema = null;
    for (let i = 0; i < values.length; i++) {
      const v = Number(values[i]);
      if (Number.isNaN(v)) continue;
      if (ema == null) {
        if (i < p - 1) continue;
        let sum = 0;
        for (let j = i - p + 1; j <= i; j++) sum += Number(values[j]);
        ema = sum / p;
        out[i] = ema;
        continue;
      }
      ema = v * k + ema * (1 - k);
      out[i] = ema;
    }
    return out;
  },

  ema60RawValues(bars) {
    const BC = window.boardChart;
    const closes = (bars || []).map((b) => Number(b.close));
    return BC.emaRollingValues(closes, BC.EMA_PERIOD);
  },

  /** Длительность бара в мс (как в движке 333: ts + barMs <= now). */
  barDurationMs(interval) {
    const BC = window.boardChart;
    const min = BC.INTERVAL_MINUTES[interval] ?? 5;
    return min * 60 * 1000;
  },

  /** Закрытые свечи — как _closed_bars_before в paper (333 / EMA60). */
  closedBarsForEngine(bars, interval, nowMs) {
    const BC = window.boardChart;
    const barMs = BC.barDurationMs(interval);
    const now = Number(nowMs) > 0 ? Number(nowMs) : Date.now();
    return (bars || []).filter((b) => {
      const startMs = Number(b._utcSec) * 1000;
      return startMs > 0 && startMs + barMs <= now;
    });
  },

  /**
   * Локальные swing high/low на закрытых барах (как h1_extreme_trend_lines).
   * Возвращает последние maxExtremes точек по времени.
   */
  swingExtremesFromBars(bars, interval, { pivot = 2, maxExtremes = 10, nowMs } = {}) {
    const BC = window.boardChart;
    const closed = BC.closedBarsForEngine(bars, interval, nowMs);
    const n = closed.length;
    const p = Math.max(1, Math.min(Number(pivot) || 2, 5));
    const cap = Math.max(1, Number(maxExtremes) || 10);
    if (n < p * 2 + 1) return [];
    const points = [];
    for (let i = p; i < n - p; i += 1) {
      const b = closed[i];
      const hi = Number(b.high ?? b.close);
      const lo = Number(b.low ?? b.close);
      let isHigh = true;
      let isLow = true;
      for (let j = 1; j <= p; j += 1) {
        const hL = Number(closed[i - j].high ?? closed[i - j].close);
        const hR = Number(closed[i + j].high ?? closed[i + j].close);
        const lL = Number(closed[i - j].low ?? closed[i - j].close);
        const lR = Number(closed[i + j].low ?? closed[i + j].close);
        if (!(hi > hL && hi > hR)) isHigh = false;
        if (!(lo < lL && lo < lR)) isLow = false;
      }
      if (isHigh) points.push({ index: i, time: b.time, price: hi, kind: "high" });
      if (isLow) points.push({ index: i, time: b.time, price: lo, kind: "low" });
    }
    points.sort((a, b) => a.index - b.index || (a.kind < b.kind ? -1 : 1));
    return points.slice(-cap);
  },

  /** EMA60 только по закрытым барам — тот же алгоритм, что signal_engine.indicators.ema. */
  ema333EngineLineData(bars, { interval = "5", nowMs } = {}) {
    const BC = window.boardChart;
    const closed = BC.closedBarsForEngine(bars, interval, nowMs);
    const period = BC.EMA_PERIOD;
    const closes = closed.map((b) => Number(b.close));
    const ema = BC.emaRollingValues(closes, period);
    const center = [];
    const upper = [];
    const lower = [];
    const off = BC.EMA_333_OFFSET_PCT;
    for (let i = 0; i < closed.length; i++) {
      const v = ema[i];
      if (v == null) continue;
      const t = closed[i].time;
      const d = v * off;
      center.push({ time: t, value: v });
      upper.push({ time: t, value: v + d });
      lower.push({ time: t, value: v - d });
    }
    const last = bars?.[bars.length - 1];
    const lastClosed = closed[closed.length - 1];
    if (last && lastClosed && last !== lastClosed && center.length) {
      const v = center[center.length - 1].value;
      const d = v * off;
      const t = last.time;
      center.push({ time: t, value: v });
      upper.push({ time: t, value: v + d });
      lower.push({ time: t, value: v - d });
    }
    return { center, upper, lower };
  },

  ema50LineData(bars, { raw } = {}) {
    const BC = window.boardChart;
    const ema1 = BC.ema60RawValues(bars);
    const smoothPass = raw ? 0 : BC.EMA_SMOOTH_PASS;
    const ema =
      smoothPass > 1 ? BC.smaRollingValues(ema1, smoothPass, true) : ema1;
    const out = [];
    for (let i = 0; i < (bars?.length || 0); i++) {
      if (ema[i] != null) out.push({ time: bars[i].time, value: ema[i] });
    }
    return out;
  },

  ema333BandLineData(bars, opts) {
    return window.boardChart.ema333EngineLineData(bars, opts);
  },

  ensureEma50Series(runtime) {
    const BC = window.boardChart;
    if (!runtime?.chart || runtime.ema50Series) return;
    runtime.ema50Series = runtime.chart.addLineSeries({
      color: BC.EMA_LINE_COLOR,
      lineWidth: 2,
      priceLineVisible: false,
      lastValueVisible: true,
      crosshairMarkerVisible: false,
      title: "EMA60",
    });
  },

  ensureEma333BandSeries(runtime) {
    const BC = window.boardChart;
    if (!runtime?.chart) return;
    BC.ensureEma50Series(runtime);
    if (!runtime.ema60UpperSeries) {
      runtime.ema60UpperSeries = runtime.chart.addLineSeries({
        color: BC.EMA_333_UPPER_COLOR,
        lineWidth: 1.5,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
        title: "EMA60+2%",
      });
    }
    if (!runtime.ema60LowerSeries) {
      runtime.ema60LowerSeries = runtime.chart.addLineSeries({
        color: BC.EMA_333_LOWER_COLOR,
        lineWidth: 1.5,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
        title: "EMA60−2%",
      });
    }
    runtime.ema50Series?.applyOptions({ title: "EMA60", lineWidth: 2 });
  },

  hideEma333BandSeries(runtime) {
    runtime?.ema60UpperSeries?.setData([]);
    runtime?.ema60LowerSeries?.setData([]);
    runtime._ema333Bands = null;
  },

  updateEma50(runtime, bars, opts) {
    const BC = window.boardChart;
    if (!runtime?.chart) return;
    BC.ensureEma50Series(runtime);
    runtime.ema50Series?.setData(BC.ema50LineData(bars, opts));
  },

  updateEma333Band(runtime, bars) {
    const BC = window.boardChart;
    if (!runtime?.chart) return;
    BC.ensureEma333BandSeries(runtime);
    const interval = runtime._chartInterval || "5";
    const { center, upper, lower } = BC.ema333BandLineData(bars, {
      interval,
      nowMs: Date.now(),
    });
    runtime.ema50Series?.setData(center);
    runtime.ema60UpperSeries?.setData(upper);
    runtime.ema60LowerSeries?.setData(lower);
    runtime._avgCorridorBands = null;
    runtime._ema333Bands = center.map((c, i) => ({
      time: c.time,
      mid: c.value,
      upper: upper[i].value,
      lower: lower[i].value,
    }));
    if (runtime._chartContainer) BC.ensureAvgCorridorOverlay(runtime, runtime._chartContainer);
    BC.syncAvgCorridorOverlay(runtime);
  },

  renderEma333BandOverlay(runtime) {
    const BC = window.boardChart;
    const el = runtime?.avgCorridorOverlayEl;
    const chart = runtime?.chart;
    const series = runtime?.series;
    const bands = runtime._ema333Bands;
    if (!el || !chart || !series || !bands?.length) {
      if (el) el.innerHTML = "";
      return;
    }
    const chartEl = runtime._chartContainer;
    if (!chartEl) return;
    const w = chartEl.clientWidth;
    const h = Math.round(chartEl.clientHeight * 0.78) || chartEl.clientHeight;
    if (w <= 0 || h <= 0) return;
    const offX = el.parentElement === chartEl ? 0 : BC.overlayPlotOffsetX(runtime);
    const y = (price) => series.priceToCoordinate(price);
    const x = (time) => chart.timeScale().timeToCoordinate(time);
    const upperPaths = [];
    const lowerPaths = [];
    for (let i = 0; i < bands.length - 1; i++) {
      const a = bands[i];
      const b = bands[i + 1];
      const x0 = x(a.time);
      const x1 = x(b.time);
      if (x0 == null || x1 == null || Number.isNaN(x0) || Number.isNaN(x1)) continue;
      const x0p = x0 + offX;
      const x1p = x1 + offX;
      const yMid0 = y(a.mid);
      const yMid1 = y(b.mid);
      const yUp0 = y(a.upper);
      const yUp1 = y(b.upper);
      const yLo0 = y(a.lower);
      const yLo1 = y(b.lower);
      if ([yMid0, yMid1, yUp0, yUp1, yLo0, yLo1].some((v) => v == null || Number.isNaN(v))) continue;
      upperPaths.push(`M ${x0p} ${yUp0} L ${x1p} ${yUp1} L ${x1p} ${yMid1} L ${x0p} ${yMid0} Z`);
      lowerPaths.push(`M ${x0p} ${yLo0} L ${x1p} ${yLo1} L ${x1p} ${yMid1} L ${x0p} ${yMid0} Z`);
    }
    el.innerHTML = `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" xmlns="http://www.w3.org/2000/svg">
      <path fill="${BC.EMA_333_FILL_UPPER}" d="${upperPaths.join(" ")}"/>
      <path fill="${BC.EMA_333_FILL_LOWER}" d="${lowerPaths.join(" ")}"/>
    </svg>`;
  },

  computeAvgCorridorBands(bars) {
    const BC = window.boardChart;
    if (!bars?.length) return [];
    const period = BC.AVG_SMA_PERIOD;
    const smoothPass = BC.AVG_SMA_SMOOTH_PASS;
    const avg = bars.map((b) => BC.barAvgPrice(b));
    const mid1 = BC.smaRollingValues(avg, period);
    const mid =
      smoothPass > 1
        ? BC.smaRollingValues(mid1, smoothPass, true)
        : mid1;
    let rangeSum = 0;
    for (const b of bars) rangeSum += Math.max(0, Number(b.high) - Number(b.low));
    let halfW = (rangeSum / bars.length) * BC.AVG_SMA_RANGE_HALF_FACTOR * BC.AVG_SMA_WIDTH_SCALE;
    const lastMid = mid[mid.length - 1];
    if (lastMid != null && lastMid > 0) {
      halfW = Math.max(halfW, lastMid * 0.016 * BC.AVG_SMA_WIDTH_SCALE);
    }
    const bands = [];
    for (let i = 0; i < bars.length; i++) {
      const m = mid[i];
      if (m == null) continue;
      bands.push({
        time: bars[i].time,
        mid: m,
        upper: m + halfW,
        lower: m - halfW,
      });
    }
    return bands;
  },

  ensureAvgCorridorOverlay(runtime, chartEl) {
    const BC = window.boardChart;
    if (!runtime || !chartEl) return;
    if (!runtime.avgCorridorOverlayEl) {
      const ov = document.createElement("div");
      ov.className = "psc-avg-corridor-overlay";
      ov.setAttribute("aria-hidden", "true");
      runtime.avgCorridorOverlayEl = ov;
    }
    const ov = runtime.avgCorridorOverlayEl;
    if (ov.parentElement !== chartEl) chartEl.appendChild(ov);
    BC.ensureAvgCorridorHooks(runtime);
  },

  ensureAvgCorridorHooks(runtime) {
    const BC = window.boardChart;
    if (!runtime?.chart || runtime._avgCorridorHooks) return;
    runtime._avgCorridorHooks = true;
    const paint = () => BC.syncAvgCorridorOverlay(runtime);
    runtime.chart.timeScale().subscribeVisibleLogicalRangeChange(paint);
    if (typeof runtime.chart.timeScale().subscribeSizeChange === "function") {
      runtime.chart.timeScale().subscribeSizeChange(paint);
    }
    const ps = runtime.series?.priceScale?.();
    if (ps?.subscribeVisiblePriceRangeChange) {
      ps.subscribeVisiblePriceRangeChange(paint);
    } else if (ps?.subscribeSizeChange) {
      ps.subscribeSizeChange(paint);
    }
    const chartEl = runtime._chartContainer || runtime.chart.chartElement?.();
    if (chartEl && !runtime._corridorResizeObs) {
      runtime._corridorResizeObs = new ResizeObserver(paint);
      runtime._corridorResizeObs.observe(chartEl);
    }
  },

  renderAvgCorridorOverlay(runtime) {
    const BC = window.boardChart;
    const el = runtime?.avgCorridorOverlayEl;
    const chart = runtime?.chart;
    const series = runtime?.series;
    const bands = runtime._avgCorridorBands;
    if (!el || !chart || !series || !bands?.length) {
      if (el) el.innerHTML = "";
      return;
    }
    const host = el.parentElement;
    const chartEl = runtime._chartContainer;
    if (!host || !chartEl) return;
    const w = chartEl.clientWidth;
    const h = Math.round(chartEl.clientHeight * 0.78) || chartEl.clientHeight;
    if (w <= 0 || h <= 0) return;
    const offX = el.parentElement === chartEl ? 0 : BC.overlayPlotOffsetX(runtime);
    const y = (price) => series.priceToCoordinate(price);
    const x = (time) => chart.timeScale().timeToCoordinate(time);
    const upperPaths = [];
    const lowerPaths = [];
    const upperPts = [];
    const lowerPts = [];
    const toPath = (pts) => pts.map((p, idx) => `${idx ? "L" : "M"} ${p[0]} ${p[1]}`).join(" ");
    for (let i = 0; i < bands.length - 1; i++) {
      const a = bands[i];
      const b = bands[i + 1];
      const x0 = x(a.time);
      const x1 = x(b.time);
      if (x0 == null || x1 == null || Number.isNaN(x0) || Number.isNaN(x1)) continue;
      const x0p = x0 + offX;
      const x1p = x1 + offX;
      const yMid0 = y(a.mid);
      const yMid1 = y(b.mid);
      const yUp0 = y(a.upper);
      const yUp1 = y(b.upper);
      const yLo0 = y(a.lower);
      const yLo1 = y(b.lower);
      if ([yMid0, yMid1, yUp0, yUp1, yLo0, yLo1].some((v) => v == null || Number.isNaN(v))) continue;
      upperPaths.push(`M ${x0p} ${yUp0} L ${x1p} ${yUp1} L ${x1p} ${yMid1} L ${x0p} ${yMid0} Z`);
      lowerPaths.push(`M ${x0p} ${yLo0} L ${x1p} ${yLo1} L ${x1p} ${yMid1} L ${x0p} ${yMid0} Z`);
      if (!upperPts.length) upperPts.push([x0p, yUp0]);
      upperPts.push([x1p, yUp1]);
      if (!lowerPts.length) lowerPts.push([x0p, yLo0]);
      lowerPts.push([x1p, yLo1]);
    }
    el.innerHTML = `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" xmlns="http://www.w3.org/2000/svg">
      <path fill="${BC.AVG_SMA_FILL_UPPER}" d="${upperPaths.join(" ")}"/>
      <path fill="${BC.AVG_SMA_FILL_LOWER}" d="${lowerPaths.join(" ")}"/>
      <path fill="none" stroke="${BC.AVG_SMA_UPPER_COLOR}" stroke-width="1.5" d="${toPath(upperPts)}"/>
      <path fill="none" stroke="${BC.AVG_SMA_LOWER_COLOR}" stroke-width="1.5" d="${toPath(lowerPts)}"/>
    </svg>`;
  },

  updateAvgPriceCorridor(runtime, bars) {
    const BC = window.boardChart;
    if (!runtime?.chart) return;
    if (runtime._maOverlayMode === "333") {
      BC.updateEma333Band(runtime, bars);
      return;
    }
    BC.hideEma333BandSeries(runtime);
    if (runtime._chartContainer) BC.ensureAvgCorridorOverlay(runtime, runtime._chartContainer);
    runtime._avgCorridorBands = BC.computeAvgCorridorBands(bars);
    BC.syncAvgCorridorOverlay(runtime);
    BC.updateEma50(runtime, bars);
  },

  createPrefetchStore() {
    return { map: window.boardChart._assetCache, queue: [], active: 0 };
  },

  minBarsForDays(interval, days) {
    const d = days ?? window.boardChart.FETCH_DAYS;
    const minutes = window.boardChart.INTERVAL_MINUTES[interval] || 60;
    return Math.max(24, Math.ceil((d * 24 * 60) / minutes));
  },

  formatOiChange(pct) {
    if (pct === null || pct === undefined || Number.isNaN(Number(pct))) {
      return { text: "нет данных", cls: "psc-muted" };
    }
    const n = Number(pct);
    const sign = n > 0 ? "+" : "";
    const cls = n > 0 ? "psc-up" : n < 0 ? "psc-down" : "";
    return { text: `${sign}${n.toFixed(2)}%`, cls };
  },

  oiChangeFromSeries(points, lookbackMin) {
    if (!points || points.length < 2) return null;
    const sorted = [...points]
      .map((p) => ({
        ts: Number(p.timestamp ?? p.time ?? 0),
        val: Number(p.open_interest ?? p.value ?? 0),
      }))
      .filter((p) => p.ts > 0 && p.val > 0)
      .sort((a, b) => a.ts - b.ts);
    if (sorted.length < 2) return null;
    const latest = sorted[sorted.length - 1];
    const cutoff = latest.ts - lookbackMin * 60 * 1000;
    let reference = sorted[0].val;
    for (const p of sorted) {
      if (p.ts <= cutoff) reference = p.val;
      else break;
    }
    if (reference <= 0) return null;
    return ((latest.val - reference) / reference) * 100;
  },

  resolveOi1h4h(row, detail) {
    const r = row || {};
    let h1 = r.oi_change_1h_pct;
    let h4 = r.oi_change_4h_pct;
    const series = detail?.oi;
    if (h1 == null && series?.length) {
      h1 = window.boardChart.oiChangeFromSeries(series, 60);
    }
    if (h4 == null && series?.length) {
      h4 = window.boardChart.oiChangeFromSeries(series, 240);
    }
    return { h1, h4 };
  },

  formatFunding(rate) {
    if (rate == null || Number.isNaN(Number(rate))) return "—";
    return `${(Number(rate) * 100).toFixed(4)}%`;
  },

  fundingFrom(row, detail) {
    const rate = detail?.funding_rate ?? row?.funding_rate;
    return window.boardChart.formatFunding(rate);
  },

  bindInfoPane(paneId, onClose, onDismiss) {
    const key = `__boardInfoBound_${paneId}`;
    if (window[key]) return;
    window[key] = true;
    document.getElementById(paneId)?.addEventListener("click", (event) => {
      const target = event.target instanceof Element ? event.target : null;
      if (target?.closest(".psc-close-chart")) {
        event.preventDefault();
        onClose();
        return;
      }
      const dismiss = target?.closest("[data-dismiss-board]");
      if (dismiss?.dataset.dismissBoard && dismiss.dataset.symbol) {
        onDismiss(dismiss.dataset.dismissBoard, dismiss.dataset.symbol);
      }
    });
  },

  bindTfRow(rowId, getInterval, setInterval) {
    const row = document.getElementById(rowId);
    if (!row || row.dataset.bound) return;
    row.dataset.bound = "1";
    row.innerHTML = window.boardChart.TF.map(
      ([code, label]) =>
        `<button type="button" class="tf psc-tf${code === getInterval() ? " active" : ""}" data-board-tf="${code}">${label}</button>`,
    ).join("");
    row.addEventListener("click", (event) => {
      const btn = event.target instanceof Element ? event.target.closest("[data-board-tf]") : null;
      if (!btn?.dataset.boardTf) return;
      setInterval(btn.dataset.boardTf);
      window.boardChart.syncTfButtons(getInterval, rowId);
    });
  },

  syncTfButtons(getInterval, rowId) {
    const iv = getInterval();
    const root = rowId ? document.getElementById(rowId) : document;
    if (!root) return;
    root.querySelectorAll("[data-board-tf]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.boardTf === iv);
    });
  },

  schedulePrefetch(_store, symbols, intervals) {
    window.boardChart.scheduleAssetsPrefetch(symbols, {
      intervals: intervals?.length ? intervals : ["15", "60"],
      book: true,
      liq: true,
      priority: "low",
    });
  },

  async _fetchKlines(symbol, interval, refresh) {
    try {
      const q = new URLSearchParams({
        interval,
        bars: String(window.boardChart.FETCH_BARS || 300),
      });
      if (refresh) q.set("refresh", "1");
      const res = await fetch(`/api/klines/${encodeURIComponent(symbol)}?${q}`);
      if (!res.ok) return [];
      const payload = await res.json();
      return payload.candles || [];
    } catch (_e) {
      return [];
    }
  },

  async ensureCandles(_store, symbol, interval, detail, options) {
    const BC = window.boardChart;
    const need = BC.FETCH_BARS || 300;
    const bucket = BC.getAssetBucket(symbol);
    let cached = bucket.intervals.get(interval) || [];
    if (detail?.candles?.length && detail.interval === interval) {
      cached = detail.candles;
      bucket.intervals.set(interval, cached);
      bucket.intervalAt.set(interval, Date.now());
    }
    if (cached.length >= need) return cached;
    if (cached.length >= 24) return cached;
    let candles = await BC._fetchKlines(symbol, interval, false);
    if (candles.length) {
      bucket.intervals.set(interval, candles);
      bucket.intervalAt.set(interval, Date.now());
      return candles;
    }
    if (options?.refreshFallback) {
      candles = await BC._fetchKlines(symbol, interval, true);
      if (candles.length) {
        bucket.intervals.set(interval, candles);
        bucket.intervalAt.set(interval, Date.now());
        return candles;
      }
    }
    if (cached.length) return cached;
    if (detail?.candles?.length && detail.interval === interval) return detail.candles;
    return [];
  },

  mount(runtime, chartElId) {
    const BC = window.boardChart;
    const container = document.getElementById(chartElId);
    if (!container || !window.LightweightCharts) return;
    if (runtime.chart && runtime._chartContainer !== container) {
      try {
        runtime.chart.remove();
      } catch (_e) {
        /* ignore */
      }
      runtime.chart = null;
      runtime.series = null;
      runtime.volumeSeries = null;
      runtime.avgCorridorOverlayEl = null;
      runtime._avgCorridorBands = null;
      runtime._ema333Bands = null;
      runtime.ema50Series = null;
      runtime.ema60UpperSeries = null;
      runtime.ema60LowerSeries = null;
      runtime._maOverlayMode = "default";
      runtime._avgCorridorHooks = false;
      runtime._corridorSyncRaf = 0;
      if (runtime._corridorResizeObs) {
        runtime._corridorResizeObs.disconnect();
        runtime._corridorResizeObs = null;
      }
    }
    runtime._chartContainer = container;
    if (runtime.chart) {
      BC.ensureBookOverlay(runtime, container);
      requestAnimationFrame(() => {
        if (!runtime.chart || container.clientWidth <= 0) return;
        runtime.chart.resize(container.clientWidth, container.clientHeight || 420);
      });
      return;
    }
    runtime.chart = LightweightCharts.createChart(container, {
      layout: { background: { color: "#10141b" }, textColor: "#c5d0de" },
      grid: { vertLines: { color: "#222a36" }, horzLines: { color: "#222a36" } },
      localization: { locale: "ru-RU" },
      ...BC.chartInteractionDefaults(),
    });
    runtime.series = runtime.chart.addCandlestickSeries({
      upColor: "#3dd68c",
      downColor: "#ff5d73",
      borderVisible: true,
      wickUpColor: "#3dd68c",
      wickDownColor: "#ff5d73",
    });
    runtime.series.priceScale().applyOptions({ scaleMargins: { top: 0.06, bottom: 0.22 } });
    runtime.volumeSeries = runtime.chart.addHistogramSeries({
      priceFormat: { type: "volume" },
      priceScaleId: "vol",
    });
    runtime.chart.priceScale("vol").applyOptions({ scaleMargins: { top: 0.78, bottom: 0 } });
    BC.ensureAvgCorridorOverlay(runtime, container);
    window.boardChart.ensureBookOverlay(runtime, container);
    const resize = () => {
      if (!runtime.chart || container.clientWidth <= 0) return;
      runtime.chart.resize(container.clientWidth, container.clientHeight || 420);
      window.boardChart.syncBookOverlayForChart(chartElId);
    };
    new ResizeObserver(resize).observe(container);
    requestAnimationFrame(resize);
  },

  utcSecFromRaw(raw) {
    const n = Number(raw);
    if (!n || Number.isNaN(n)) return 0;
    return n > 1e12 ? Math.floor(n / 1000) : Math.floor(n);
  },

  /** UTC timestamp → time для lightweight-charts (ось в MSK для intraday). */
  candleTime(raw, interval) {
    const BC = window.boardChart;
    const sec = BC.utcSecFromRaw(raw);
    if (!sec) return 0;
    if (interval === "D") {
      const d = new Date(sec * 1000);
      return { year: d.getUTCFullYear(), month: d.getUTCMonth() + 1, day: d.getUTCDate() };
    }
    return sec + BC.CHART_MSK_OFFSET_SEC;
  },

  drawCandles(runtime, candles, interval, resetScale, chartElId, livePrice) {
    const BC = window.boardChart;
    if (!runtime.series) return;
    runtime._chartInterval = interval;
    if (resetScale) {
      runtime._programmaticChartView = true;
      runtime._userChartView = false;
      runtime.series.priceScale().applyOptions({ autoScale: true });
    } else if (runtime._userChartView) {
      runtime.series.priceScale().applyOptions({ autoScale: false });
    }
    const byTime = new Map();
    for (const candle of candles || []) {
      const raw = candle.timestamp ?? candle.time;
      const sec = BC.utcSecFromRaw(raw);
      const time = BC.candleTime(raw, interval);
      if (!time || !sec) continue;
      const close = Number(candle.close);
      if (Number.isNaN(close)) continue;
      byTime.set(typeof time === "object" ? JSON.stringify(time) : String(time), {
        time,
        _utcSec: sec,
        open: Number(candle.open),
        high: Number(candle.high),
        low: Number(candle.low),
        close,
        volume: Number(candle.volume ?? 0),
      });
    }
    const bars = [...byTime.values()].sort((a, b) => {
      const ta = typeof a.time === "object" ? Date.UTC(a.time.year, a.time.month - 1, a.time.day) : a.time;
      const tb = typeof b.time === "object" ? Date.UTC(b.time.year, b.time.month - 1, b.time.day) : b.time;
      return ta - tb;
    });
    BC.patchLiveLastBar(bars, livePrice);
    BC.maybeFitLivePriceScale(runtime, livePrice);
    runtime.series.setData(bars);
    if (runtime.volumeSeries) {
      runtime.volumeSeries.setData(
        bars.map((b) => ({
          time: b.time,
          value: b.volume,
          color: b.close >= b.open ? "rgba(61, 214, 140, 0.45)" : "rgba(255, 93, 115, 0.45)",
        })),
      );
    }
    BC.updateAvgPriceCorridor(runtime, bars);
    runtime._lastBars = bars;
    if (bars.length) {
      runtime._lastCandleTime = bars[bars.length - 1].time;
      runtime.priceRange = {
        min: Math.min(...bars.map((b) => b.low)),
        max: Math.max(...bars.map((b) => b.high)),
      };
    } else {
      runtime._lastCandleTime = null;
    }
    const container = document.getElementById(chartElId);
    if (container && runtime.chart && container.clientWidth > 0) {
      runtime.chart.resize(container.clientWidth, container.clientHeight || 420);
    }
    if (resetScale && bars.length && runtime.chart) {
      const step = BC.INTERVAL_SEC[interval] || 3600;
      const last = bars[bars.length - 1].time;
      const to = typeof last === "object" ? last : last + step;
      runtime.chart.timeScale().setVisibleRange({ from: bars[0].time, to });
    }
    if (resetScale) {
      queueMicrotask(() => {
        runtime._programmaticChartView = false;
      });
    }
    BC.syncChartOverlaysNow(runtime);
    if (runtime._chartSymbol && runtime.liqOverlayEl && runtime._activeSymbol === runtime._chartSymbol) {
      const ref = bars.length ? bars[bars.length - 1].close : runtime._overlayProbePrice;
      BC.refreshLiqZonesOverlay(runtime, runtime._chartSymbol, ref);
    }
    BC.scheduleLoadLiqBarSums(runtime);
  },

  renderWalls(containerId, book) {
    const walls = document.getElementById(containerId);
    if (!walls) return;
    const items = book?.walls || [];
    if (!items.length) {
      walls.innerHTML = '<p class="quiet">Крупные стены в стакане появятся при потоке данных.</p>';
      return;
    }
    walls.innerHTML = items
      .map((w) => {
        const kind = w.kind === "holding" ? "Holding" : w.kind === "spoof" ? "Spoof" : "Building";
        return `<span class="wall ${w.kind}">${kind} ${window.boardChart.formatBookPrice(w.price)} · ${window.boardChart.formatBookSize(w.size)}</span>`;
      })
      .join("");
  },

  formatBookPrice(p) {
    const n = Number(p);
    if (n >= 1000) return n.toFixed(1);
    if (n >= 1) return n.toFixed(4);
    return n.toPrecision(4);
  },

  formatBookSize(s) {
    const n = Number(s);
    if (n >= 1e6) return `${(n / 1e6).toFixed(2)}M`;
    if (n >= 1e3) return `${(n / 1e3).toFixed(1)}K`;
    return n.toFixed(1);
  },

  tfLabel(interval) {
    return window.boardChart.TF.find(([c]) => c === interval)?.[1] || interval;
  },

  initBookPaneUi() {
    const BC = window.boardChart;
    try {
      const saved = Number(localStorage.getItem("psc-book-bin"));
      if ([1, 5, 10, 20, 50].includes(saved)) BC.BOOK_PANEL.binTicks = saved;
    } catch (_e) {
      /* ignore */
    }
    if (BC._bookUiReady) return;
    BC._bookUiReady = true;
    document.addEventListener("change", (e) => {
      const sel = e.target.closest(".psc-book-bin");
      if (!sel) return;
      const ticks = Number(sel.value) || 5;
      BC.BOOK_PANEL.binTicks = ticks;
      try {
        localStorage.setItem("psc-book-bin", String(ticks));
      } catch (_e2) {
        /* ignore */
      }
      const pane = sel.closest(".psc-book-pane");
      const ctx = pane?._bookCtx;
      if (pane?.id && ctx?.book) {
        pane._bookUserScrolled = false;
        BC.renderBookPane(pane.id, ctx.book, ctx.refPrice, ctx.symbol, { centerMid: true });
      }
    });
    document.addEventListener("click", (e) => {
      const fsBtn = e.target.closest(".psc-book-fullscreen");
      if (fsBtn) {
        const section = fsBtn.closest(".psc-book-section");
        if (!section) return;
        const on = !section.classList.contains("psc-book-section--fullscreen");
        document.querySelectorAll(".psc-book-section--fullscreen").forEach((s) => {
          if (s !== section) BC.setBookFullscreen(s, false);
        });
        BC.setBookFullscreen(section, on);
        return;
      }
      const btn = e.target.closest(".psc-toggle-meta");
      if (!btn) return;
      const info = btn.closest(".psc-info-pane");
      const meta = info?.querySelector(".psc-info-meta");
      if (!meta) return;
      const hidden = meta.classList.toggle("psc-info-meta--hidden");
      btn.textContent = hidden ? "Метрики ▾" : "Скрыть метрики";
    });
    document.addEventListener("keydown", (e) => {
      if (e.key !== "Escape") return;
      document.querySelectorAll(".psc-book-section--fullscreen").forEach((s) => BC.setBookFullscreen(s, false));
    });
  },
};

window.boardChart.initBookPaneUi();
