(function () {
  const num = (v) => (v == null || v === "" ? "—" : Number(v).toFixed(2));
  const pct = (v) => (v == null || v === "" ? "—" : `${Number(v).toFixed(2)}%`);
  const ts = (ms) => {
    if (!ms) return "—";
    let n = Number(ms);
    if (!n || Number.isNaN(n)) return "—";
    if (n > 0 && n < 1e12) n *= 1000;
    return new Date(n).toLocaleString("ru-RU", { timeZone: "Europe/Moscow" });
  };

  const closedRowKey = (r) => {
    const oid = String(r.entry_order_id || "");
    if (oid.startsWith("e6b")) return `oid:${oid}`;
    const tid = r.trade_id != null ? String(r.trade_id) : "";
    if (tid) return `${r.symbol}:tid:${tid}`;
    const ep = Number(r.entry_price) || 0;
    const pnl = r.pnl_usd != null && r.pnl_usd !== "" ? Number(r.pnl_usd) : "";
    return `${r.symbol}:${r.closed_at || 0}:${ep}:${pnl}`;
  };

  function dedupeClosedRows(rows) {
    const m = new Map();
    for (const r of rows || []) {
      if (!r?.symbol) continue;
      m.set(closedRowKey(r), r);
    }
    return [...m.values()];
  }

  const pnlClass = (v) => {
    const n = Number(v);
    if (Number.isNaN(n) || v == null || v === "") return "";
    if (n > 0) return "pos";
    if (n < 0) return "neg";
    return "flat";
  };

  function liveEquityFromSummary(summary) {
    const s = summary || {};
    const walletUsdt = Number(s.wallet_usdt ?? 0);
    const unreal = Number(s.total_unrealised_pnl || 0);
    if (walletUsdt > 0) {
      return Math.round((walletUsdt + unreal) * 100) / 100;
    }
    const eq = Number(s.wallet_equity ?? 0);
    return eq > 0 ? eq : 0;
  }

  /** Баланс: зелёный если equity > открытие суток (MSK), красный если ниже. */
  function equityDayHighlightClass(summary) {
    const s = summary || {};
    const equity = liveEquityFromSummary(s);
    const dayBase = Number(s.wallet_equity_day_baseline ?? 0);
    let diff = NaN;
    if (equity > 0 && dayBase > 0) {
      diff = equity - dayBase;
    } else {
      const dayPnl = Number(
        s.wallet_equity_day_delta ?? s.performance?.day?.pnl_usd ?? NaN
      );
      if (Number.isFinite(dayPnl)) diff = dayPnl;
    }
    if (!Number.isFinite(diff)) return "";
    if (diff > 0.004) return "pos";
    if (diff < -0.004) return "neg";
    return "flat";
  }

  function patchEquityBalanceNode(root, summary) {
    if (!root) return;
    const s = summary || {};
    const equity = liveEquityFromSummary(s);
    const eqNode = root.querySelector(".em6b-patch-equity");
    if (!eqNode) return;
    const eqText = equity > 0 ? `$${num(equity)}` : "—";
    const equityCls = `value em6b-patch-equity ${equityDayHighlightClass(s)}`;
    if (eqNode.textContent !== eqText) eqNode.textContent = eqText;
    if (eqNode.className !== equityCls) eqNode.className = equityCls;
  }

  const sideLabel = (side) => {
    if (side === "long") return '<span class="em6b-side em6b-long">LONG</span>';
    if (side === "short") return '<span class="em6b-side em6b-short">SHORT</span>';
    return side || "—";
  };

  let lastData = null;
  const boardListsStable = {};
  const BOARD_STABLE_LIST_KEYS = [
    "candidates",
    "candidate_columns",
    "opposite_candidates",
    "opposite_candidate_columns",
    "m30_ema200_priority_short_candidates",
    "m30_ema200_priority_short_candidate_columns",
    "m30_ema200_priority_long_candidates",
    "m30_ema200_priority_long_candidate_columns",
    "h1_ema200_reclaim_long_candidates",
    "h1_ema200_reclaim_long_candidate_columns",
    "h1_ema200_reclaim_short_candidates",
    "h1_ema200_reclaim_short_candidate_columns",
    "volume_stair_candidates",
    "volume_stair_candidate_columns",
    "amplitude_expand_candidates",
    "amplitude_expand_candidate_columns",
    "amplitude_contract_candidates",
    "amplitude_contract_candidate_columns",
    "triple_stoch_candidates",
    "triple_stoch_columns",
    "quad_stoch_candidates",
    "quad_stoch_columns",
    "open_trades",
    "nb2_candidates",
    "nb2_columns",
    "nb2_open_trades",
    "closed_trades",
    "nb2_closed_trades",
    "nb3_candidates",
    "nb3_candidate_columns",
    "nb3_open_trades",
    "nb3_closed_trades",
  ];

  const H1_EMA200_PANEL_ROW_KEYS = new Set([
    "m30_ema200_priority_short_candidates",
    "m30_ema200_priority_long_candidates",
  ]);
  const H1_EMA200_PANEL_COL_KEYS = new Set([
    "m30_ema200_priority_short_candidate_columns",
    "m30_ema200_priority_long_candidate_columns",
  ]);
  const H1_EMA200_PANEL_KEYS = new Set([
    ...H1_EMA200_PANEL_ROW_KEYS,
    ...H1_EMA200_PANEL_COL_KEYS,
  ]);

  function boardListIsEmpty(key, arr) {
    if (!Array.isArray(arr)) return true;
    if (H1_EMA200_PANEL_COL_KEYS.has(key)) {
      return !arr.some((col) => (col.candidates || []).length > 0);
    }
    return arr.length === 0;
  }

  function isH1Ema200Slope5Candidate(c) {
    if (!c || typeof c !== "object") return false;
    let ej = c.entry_json;
    if (typeof ej === "string") {
      try {
        ej = ej.trim() ? JSON.parse(ej) : {};
      } catch {
        ej = {};
      }
    }
    if (!ej || typeof ej !== "object") ej = {};
    const phase = String(c.phase || "");
    const wm = ej.watch_mode;
    const hit =
      ej.h1_ema200_panel_hit === true ||
      ej.h1_ema200_slope_hit === true ||
      ej.h4_ema200_panel_hit === true;
    if (
      (phase === "h1_ema200_panel" ||
        phase === "h1_ema200_slope5" ||
        phase === "h4_ema200_panel") &&
      (wm === "h1_ema200_panel" ||
        wm === "h1_ema200_slope5" ||
        wm === "h4_ema200_panel") &&
      hit
    ) {
      return true;
    }
    return false;
  }

  function filterH1Ema200PanelRows(rows) {
    return (rows || []).filter(isH1Ema200Slope5Candidate);
  }

  function filterH1Ema200PanelColumns(cols) {
    return (cols || []).map((col) => ({
      ...col,
      candidates: filterH1Ema200PanelRows(col.candidates),
    }));
  }

  function filterH1Ema200PanelPayload(key, value) {
    if (H1_EMA200_PANEL_ROW_KEYS.has(key)) {
      return filterH1Ema200PanelRows(value);
    }
    if (H1_EMA200_PANEL_COL_KEYS.has(key)) {
      return filterH1Ema200PanelColumns(value);
    }
    return value;
  }

  function sanitizeH1Ema200PanelFields(obj) {
    if (!obj || typeof obj !== "object") return;
    for (const k of H1_EMA200_PANEL_KEYS) {
      if (Array.isArray(obj[k])) obj[k] = filterH1Ema200PanelPayload(k, obj[k]);
    }
  }

  function boardListsScanBusy(summary) {
    const s = summary || {};
    return !!(
      s.watch_scan_in_progress ||
      s.entry_scan_in_progress ||
      s.nb2_entry_scan_in_progress ||
      s.nb3_watch_scan_in_progress
    );
  }

  /** Заморозка таблицы открытых — только короткие entry-сканы, не watch NB1/NB3. */
  function boardOpenHoldBusy(summary) {
    const s = summary || {};
    return !!(s.entry_scan_in_progress || s.nb2_entry_scan_in_progress);
  }

  function rowLooksNb3(r) {
    if (!r) return false;
    if (String(r.strategy_line || "") === "nb3") return true;
    if (String(r.source || "") === "nb3_journal") return true;
    if (String(r.entry_order_id || "").startsWith("e6b3-")) return true;
    let ej = r.entry_json;
    if (typeof ej === "string") {
      try {
        ej = ej.trim() ? JSON.parse(ej) : {};
      } catch {
        ej = {};
      }
    }
    return !!(ej && typeof ej === "object" && String(ej.strategy_line || "") === "nb3");
  }

  function parseRowEntryJson(r) {
    let ej = r?.entry_json;
    if (typeof ej === "string") {
      try {
        ej = ej.trim() ? JSON.parse(ej) : {};
      } catch {
        ej = {};
      }
    }
    return ej && typeof ej === "object" ? ej : {};
  }

  function rowMatchesNb2PhysicalLeg(r, leg) {
    if (!r || !leg) return false;
    if (String(r.symbol || "") !== String(leg.symbol || "")) return false;
    if (String(r.side || "") !== String(leg.side || "")) return false;
    const ea = Number(r.entry_price) || 0;
    const eb = Number(leg.entry_price) || 0;
    if (ea > 0 && eb > 0 && Math.abs(ea - eb) / ea > 0.008) return false;
    const ej = parseRowEntryJson(r);
    const ta = Number(ej.entry_fill_ms || r.opened_at || r.closed_at || 0);
    const tb = Number(parseRowEntryJson(leg).entry_fill_ms || leg.opened_at || leg.closed_at || 0);
    if (ta > 0 && tb > 0 && Math.abs(ta - tb) > 3 * 60_000) return false;
    return true;
  }

  function rowLooksNb2(r, nb2Hints) {
    if (!r) return false;
    if (rowLooksNb3(r)) return false;
    const hints = nb2Hints || [];
    for (const leg of hints) {
      if (rowMatchesNb2PhysicalLeg(r, leg)) return true;
    }
    if (String(r.strategy_line || "") === "nb2") return true;
    if (String(r.strategy_line || "") === "nb1") return false;
    if (String(r.source || "") === "nb2_journal") return true;
    if (String(r.entry_order_id || "").startsWith("e6b2-")) return true;
    const ej = parseRowEntryJson(r);
    if (String(ej.strategy_line || "") === "nb2") return true;
    if (String(ej.entry_logic || "").startsWith("nv2_")) return true;
    return false;
  }

  function tradeOpenDedupeKey(r) {
    const id = r.trade_id ?? r.id;
    if (id != null && id !== "") return `id:${id}`;
    return `sym:${String(r.symbol || "")}:${String(r.side || "")}`;
  }

  function filterOpenRowsSupersededByClosed(openRows, closedRows) {
    const latestClose = new Map();
    for (const r of syncedClosedRowsForUi(closedRows)) {
      const sym = String(r.symbol || "");
      const ca = Number(r.closed_at) || 0;
      if (!sym || ca <= 0) continue;
      const prev = latestClose.get(sym) || 0;
      if (ca > prev) latestClose.set(sym, ca);
    }
    if (!latestClose.size) return openRows || [];
    return (openRows || []).filter((o) => {
      const sym = String(o.symbol || "");
      const oa = Number(o.opened_at) || 0;
      const lc = latestClose.get(sym) || 0;
      if (!sym || !lc || !oa) return true;
      return oa > lc;
    });
  }

  function dropOpensSupersededByClosed(out) {
    const closedAll = [
      ...(out.closed_trades || []),
      ...(out.nb2_closed_trades || []),
      ...(out.nb3_closed_trades || []),
    ];
    sanitizeH1Ema200PanelFields(out);
    const exN = expectedOpenCount(out.summary);
    for (const key of ["open_trades", "nb2_open_trades", "nb3_open_trades"]) {
      if (!Array.isArray(out[key])) continue;
      const beforeN = out[key].length;
      const next = filterOpenRowsSupersededByClosed(out[key], closedAll);
      if (exN > 0 && beforeN >= exN && next.length < exN) {
        continue;
      }
      out[key] = next;
      if (boardListsStable[key]) {
        const stableBefore = boardListsStable[key].length;
        const stableNext = filterOpenRowsSupersededByClosed(
          boardListsStable[key],
          closedAll,
        );
        if (exN > 0 && stableBefore >= exN && stableNext.length < exN) {
          continue;
        }
        boardListsStable[key] = stableNext;
      }
    }
  }

  function repartitionTradesByLine(data) {
    if (!data) return;
    const openMap = new Map();
    for (const r of [
      ...(data.open_trades || []),
      ...(data.nb2_open_trades || []),
      ...(data.nb3_open_trades || []),
    ]) {
      if (!r) continue;
      openMap.set(tradeOpenDedupeKey(r), r);
    }
    const nb1Open = [];
    const nb2Open = [];
    const nb3Open = [];
    const nb2Hints = [
      ...(data.nb2_open_trades || []),
      ...(data.nb2_closed_trades || []),
    ];
    for (const r of openMap.values()) {
      if (rowLooksNb3(r)) nb3Open.push(r);
      else if (rowLooksNb2(r, nb2Hints)) nb2Open.push(r);
      else nb1Open.push(r);
    }
    data.open_trades = nb1Open;
    data.nb2_open_trades = nb2Open;
    data.nb3_open_trades = nb3Open;

    const closedMap = new Map();
    for (const r of [
      ...(data.closed_trades || []),
      ...(data.nb2_closed_trades || []),
      ...(data.nb3_closed_trades || []),
    ]) {
      if (!r) continue;
      closedMap.set(closedRowKey(r), r);
    }
    const nb1Closed = [];
    const nb2Closed = [];
    const nb3Closed = [];
    const nb2ClosedHints = [
      ...nb2Hints,
      ...(data.nb2_open_trades || []),
    ];
    for (const r of closedMap.values()) {
      if (rowLooksNb3(r)) nb3Closed.push(r);
      else if (rowLooksNb2(r, nb2ClosedHints)) {
        const row = { ...r };
        if (!row.strategy_line) row.strategy_line = "nb2";
        nb2Closed.push(row);
      } else nb1Closed.push(r);
    }
    data.closed_trades = nb1Closed;
    data.nb2_closed_trades = nb2Closed;
    data.nb3_closed_trades = nb3Closed;
  }

  function shouldHoldStableList(key, next, prev, summary) {
    if (!boardListIsEmpty(key, next)) return false;
    if (boardListIsEmpty(key, prev)) return false;
    if (key === "closed_trades" || key.endsWith("_closed_trades")) {
      return shouldHoldClosedTradesList(next, prev, summary, key);
    }
    const s = summary || {};
    if (boardListsScanBusy(s)) return true;
    if (s.watch_list_stale) return true;
    const candKeys = new Set([
      "candidates",
      "candidate_columns",
      "triple_stoch_candidates",
      "triple_stoch_columns",
      "quad_stoch_candidates",
      "quad_stoch_columns",
      "nb2_candidates",
      "nb2_columns",
      "nb3_candidates",
      "nb3_candidate_columns",
    ]);
    // NB1 watch_count не должен залипать пустым списком NB3 во время общего watch-scan.
    if (
      candKeys.has(key) &&
      !key.startsWith("nb3_") &&
      Number(s.watch_count ?? prev.length) > 0
    ) {
      return true;
    }
    if (
      (key === "nb3_candidates" || key === "nb3_candidate_columns") &&
      Number(prev?.length ?? 0) > 0 &&
      (boardListsScanBusy(s) || s.nb3_watch_scan_in_progress)
    ) {
      return true;
    }
    if (H1_EMA200_PANEL_KEYS.has(key) && boardListsScanBusy(s)) {
      const prevF = filterH1Ema200PanelPayload(key, prev);
      if (H1_EMA200_PANEL_ROW_KEYS.has(key)) {
        return Array.isArray(prevF) && prevF.length > 0;
      }
      return (
        Array.isArray(prevF) &&
        prevF.some((col) => (col.candidates || []).length > 0)
      );
    }
    return false;
  }

  /** Пустой open_trades из Redis при живых позициях на бирже — держим предыдущую таблицу. */
  function shouldHoldOpenTradesList(next, prev, summary) {
    if (!Array.isArray(next) || next.length > 0) return false;
    const exN = expectedOpenCount(summary);
    if (exN > 0) return true;
    if (!Array.isArray(prev) || prev.length === 0) return false;
    return boardOpenHoldBusy(summary || {});
  }

  function expectedOpenCount(summary) {
    const s = summary || {};
    const exN = Number(s.exchange_open_positions ?? 0);
    if (exN > 0) return exN;
    return (
      Number(s.nb1_open_trades ?? 0) +
      Number(s.nb2_open_trades ?? 0) +
      Number(s.nb3_open_trades ?? 0)
    );
  }

  const OPEN_ROW_FINANCIAL_KEYS = [
    "mark_price",
    "unrealised_pnl",
    "roe_pct",
    "trailing_stop",
    "stop_loss",
    "trail_roe_exchange",
    "trail_roe_pct",
    "trail_roe_target",
    "chart_trail_price",
    "trail_armed",
    "locked_trail_gap_roe",
  ];

  function mergeOpenTradeRow(prev, next, preferNextFinancial) {
    if (!next) return prev;
    if (!prev) return next;
    const out = { ...prev };
    for (const k of Object.keys(next)) {
      if (OPEN_ROW_FINANCIAL_KEYS.includes(k)) {
        if (preferNextFinancial && next[k] !== undefined) out[k] = next[k];
        else if (prev[k] === undefined && next[k] !== undefined) out[k] = next[k];
      } else if (next[k] !== undefined) {
        out[k] = next[k];
      }
    }
    const cur = Number(out.roe_pct);
    out.max_roe = Math.max(
      Number(prev.max_roe) || 0,
      Number(next.max_roe) || 0,
      cur > 0 ? cur : 0,
    );
    out.min_roe = Math.min(
      Number(prev.min_roe) || 0,
      Number(next.min_roe) || 0,
      Number.isFinite(cur) ? cur : 0,
    );
    if (
      !preferNextFinancial &&
      prev.stop_hint &&
      (Number(prev.trailing_stop) > 0 || Number(prev.trail_armed))
    ) {
      out.stop_hint = prev.stop_hint;
    }
    return out;
  }

  function mergeOpenTradesBySymbol(prev, next, preferNextFinancial) {
    const bySym = new Map();
    for (const r of prev || []) {
      if (r?.symbol) bySym.set(String(r.symbol), r);
    }
    for (const r of next || []) {
      if (!r?.symbol) continue;
      const sym = String(r.symbol);
      bySym.set(sym, mergeOpenTradeRow(bySym.get(sym), r, preferNextFinancial));
    }
    return [...bySym.values()].sort(
      (a, b) => (Number(b.opened_at) || 0) - (Number(a.opened_at) || 0),
    );
  }

  /** Redis/WS иногда шлёт неполный open_trades при живых позициях на бирже. */
  function mergeOpenTradesIncoming(prev, next, summary, preferNextFinancial = true) {
    if (!Array.isArray(next)) return Array.isArray(prev) ? prev : [];
    if (shouldHoldOpenTradesList(next, prev, summary)) {
      return Array.isArray(prev) && prev.length > 0 ? prev : next;
    }
    const exN = expectedOpenCount(summary);
    if (!Array.isArray(prev) || prev.length === 0) {
      if (next.length === 0 && exN > 0 && Array.isArray(prev)) return prev;
      return next;
    }
    return mergeOpenTradesBySymbol(prev, next, preferNextFinancial);
  }

  function preferIncomingOpenFinancials(summary) {
    return !!summary?.financials_refreshed || summary?.data_source === "bybit";
  }

  function openTradesStructureSig(rows) {
    return (rows || [])
      .map(
        (r) =>
          `${r.symbol || ""}:${r.side || ""}:${Number(r.opened_at) || 0}:${
            r.trade_id != null ? r.trade_id : ""
          }`,
      )
      .join("|");
  }

  function closedTradesStructureSig(rows) {
    return (rows || []).map((r) => closedRowKey(r)).join("|");
  }

  function closedTradesServerCount(summary, listKey) {
    const s = summary || {};
    if (listKey === "nb2_closed_trades") {
      return Number(s.nb2_closed_trades ?? 0);
    }
    if (listKey === "nb3_closed_trades") {
      return Number(s.nb3_closed_trades ?? 0);
    }
    return Number(s.nb1_closed_trades ?? s.closed_trades ?? 0);
  }

  function shouldHoldClosedTradesList(next, prev, summary, listKey) {
    if (!Array.isArray(next)) return true;
    const srv = closedTradesServerCount(summary, listKey);
    const nNextRaw = next.length;
    const nPrevRaw = Array.isArray(prev) ? prev.length : 0;
  /** Счётчик в summary есть, а список пустой — не затирать таблицу (типичный WS/redis глитч). */
    if (srv > 0 && nNextRaw === 0) return true;
    if (!Array.isArray(prev) || prev.length === 0) return false;
    const nNext = syncedClosedRowsForUi(next).length;
    const nPrev = syncedClosedRowsForUi(prev).length;
    if (nNext === 0 && nPrev > 0 && srv > 0) return true;
    if (srv > 0 && nPrev >= 3 && nNext + 2 < Math.min(nPrev, srv)) return true;
    if (srv > 0 && nPrevRaw > 0 && nNextRaw + 2 < Math.min(nPrevRaw, srv)) {
      return true;
    }
    return false;
  }

  function pickClosedTradesIncoming(prev, next, summary) {
    if (shouldHoldClosedTradesList(next, prev, summary)) {
      if (Array.isArray(prev) && prev.length > 0) return prev;
      return Array.isArray(next) ? next : prev || [];
    }
    return Array.isArray(next) ? next : prev || [];
  }

  function mergeClosedTradesIncoming(prev, next, summary) {
    return pickClosedTradesIncoming(prev, next, summary);
  }

  function syncedClosedRowsForUi(rows) {
    const out = [];
    for (const r of rows || []) {
      if (r.pnl_usd == null || r.pnl_usd === "") continue;
      if (String(r.exit_reason || "").endsWith("_await_exchange")) continue;
      out.push(r);
    }
    return out;
  }

  function lineClosedStatsFromRows(rows) {
    const synced = syncedClosedRowsForUi(rows);
    const pnl =
      Math.round(
        synced.reduce((a, r) => a + (Number(r.pnl_usd) || 0), 0) * 100
      ) / 100;
    const wins = synced.filter((r) => Number(r.pnl_usd) > 0).length;
    const grossWin = synced
      .filter((r) => Number(r.pnl_usd) > 0)
      .reduce((a, r) => a + Number(r.pnl_usd), 0);
    const grossLoss = synced
      .filter((r) => Number(r.pnl_usd) < 0)
      .reduce((a, r) => a - Number(r.pnl_usd), 0);
    let pf = "—";
    if (grossLoss > 1e-9) pf = (grossWin / grossLoss).toFixed(2);
    else if (grossWin > 0) pf = "∞";
    return {
      pnl,
      n: synced.length,
      winRate: synced.length ? Math.round((1000 * wins) / synced.length) / 10 : 0,
      pf,
    };
  }

  function lineOpenStatsFromRows(rows, summaryUpnl) {
    const n = (rows || []).length;
    if (!n) {
      return {
        n: 0,
        upnl: Math.round((Number(summaryUpnl) || 0) * 100) / 100,
      };
    }
    const upnl =
      Math.round(
        (rows || []).reduce(
          (a, r) => a + (Number(r.unrealised_pnl) || 0),
          0
        ) * 100
      ) / 100;
    return { n, upnl };
  }

  /** Не затирать серверный PnL закрытых, если в UI ещё неполный список сделок. */
  function closedRowsCoverServerSummary(rowStats, summaryCount) {
    const srvN = Number(summaryCount ?? 0);
    if (srvN <= 0) return true;
    return Number(rowStats.n) >= srvN;
  }

  function formatClosedTradesCount(synced, pending) {
    const n = Number(synced ?? 0);
    const p = Number(pending ?? 0);
    if (p > 0) return `${n} (+${p} PnL)`;
    return String(n);
  }

  function reconcileLineCardStats(data) {
    if (!data?.summary) return;
    const s = data.summary;
  /** Счётчик закрытых — только с сервера; из таблицы (≤200 строк) не пересчитываем. */
    const finBundleOk = s.financials_refreshed !== false;
    const nb1c = lineClosedStatsFromRows(data.closed_trades);
    const srvNb1 = Number(s.nb1_closed_trades ?? s.closed_trades ?? 0);
    if (
      finBundleOk &&
      Array.isArray(data.closed_trades) &&
      nb1c.n === srvNb1 &&
      nb1c.n > 0
    ) {
      s.nb1_pnl_closed = nb1c.pnl;
    }
    const nb2c = lineClosedStatsFromRows(data.nb2_closed_trades);
    const srvNb2 = Number(s.nb2_closed_trades ?? 0);
    if (
      finBundleOk &&
      Array.isArray(data.nb2_closed_trades) &&
      nb2c.n === srvNb2 &&
      nb2c.n > 0
    ) {
      s.nb2_pnl_closed = nb2c.pnl;
    }
    if (s.nb2_enabled === false) {
      s.total_pnl_closed = Math.round(Number(s.nb1_pnl_closed ?? 0) * 100) / 100;
      if (s.nb1_closed_trades != null) s.closed_trades = s.nb1_closed_trades;
    }
    const nb1o = lineOpenStatsFromRows(data.open_trades, s.nb1_unrealised_pnl);
    if (nb1o.n > 0) {
      s.nb1_open_trades = nb1o.n;
      s.nb1_unrealised_pnl = nb1o.upnl;
    }
    const nb2o = lineOpenStatsFromRows(data.nb2_open_trades, s.nb2_unrealised_pnl);
    if (nb2o.n > 0) {
      s.nb2_open_trades = nb2o.n;
      s.nb2_unrealised_pnl = nb2o.upnl;
    }
    const u = sumOpenUnrealisedFromRows(data);
    s.total_unrealised_pnl = u.total;
  }

  function sumOpenUnrealisedFromRows(data) {
    let nb1 = 0;
    let nb2 = 0;
    for (const r of data.open_trades || []) {
      nb1 += Number(r.unrealised_pnl) || 0;
    }
    for (const r of data.nb2_open_trades || []) {
      nb2 += Number(r.unrealised_pnl) || 0;
    }
    const total = Math.round(nb1 * 100) / 100;
    return {
      total,
      nb1: total,
      nb2: 0,
    };
  }

  function lineUpnlFromOpenRows(data, line) {
    const rows =
      line === "nb2"
        ? data?.nb2_open_trades || []
        : line === "nb3"
          ? data?.nb3_open_trades || []
          : data?.open_trades || [];
    return (
      Math.round(
        rows.reduce((a, r) => a + (Number(r?.unrealised_pnl) || 0), 0) * 100
      ) / 100
    );
  }

  /** Карточки uPnL: при holdOpens — summary (Bybit), иначе сумма строк. */
  function lineUpnlForDisplay(data, line) {
    const s = data?.summary || {};
    const rowN =
      line === "nb2"
        ? data?.nb2_open_trades?.length || 0
        : line === "nb3"
          ? data?.nb3_open_trades?.length || 0
          : data?.open_trades?.length || 0;
    if (rowN > 0) return lineUpnlFromOpenRows(data, line);
    const fromSummary =
      line === "nb2"
        ? Number(s.nb2_unrealised_pnl ?? 0)
        : line === "nb3"
          ? Number(s.nb3_unrealised_pnl ?? 0)
          : Number(s.nb1_unrealised_pnl ?? 0);
    return fromSummary;
  }

  /** Карточки uPnL = сумма колонки uPnL в таблице открытых (единый источник). */
  function syncSummaryUnrealFromOpenRows(data) {
    if (!data?.summary) return;
    const rowN =
      (data.open_trades?.length || 0) + (data.nb2_open_trades?.length || 0);
    if (rowN === 0) return;
    const u = sumOpenUnrealisedFromRows(data);
    data.summary.nb1_unrealised_pnl = u.nb1;
    data.summary.nb2_unrealised_pnl = u.nb2;
    data.summary.total_unrealised_pnl = u.total;
    if (Number(data.summary.wallet_usdt) > 0) {
      data.summary.wallet_equity = liveEquityFromSummary(data.summary);
    }
  }

  function em6NvTabVisible() {
    const view = document.getElementById("view-em6-bybit");
    if (!view || view.hidden) return false;
    const tab = document.querySelector('.tab[data-tab="em6-bybit"]');
    return !tab || tab.classList.contains("active");
  }

  function periodRealizedUsd(p) {
    if (!p) return 0;
    let r = Number(p.realized_pnl_usd);
    if (Number.isFinite(r)) return r;
    const pnl = Number(p.pnl_usd ?? 0);
    const udel = Number(p.unrealised_pnl_usd ?? 0);
    return Math.round((pnl - udel) * 100) / 100;
  }

  function periodUnrealOpenUsd(summary, p, key, openMap) {
    const opens = openMap && typeof openMap === "object" ? openMap : {};
    if (opens[key] != null && opens[key] !== "") return Number(opens[key]);
    if (p?.unreal_open_usd != null && p.unreal_open_usd !== "") {
      return Number(p.unreal_open_usd);
    }
    const top = summary?.period_unreal_open;
    if (top && top[key] != null) return Number(top[key]);
    return 0;
  }

  /** День/нед/мес: realized + текущий uPnL линии (как в подсказке UI). */
  function applyLivePerfFromUnrealOpen(summary, perfKey, unreal, openMap, equity) {
    const perf = summary?.[perfKey];
    if (!perf) return;
    const eq = Number(equity ?? summary.wallet_equity ?? 0);
    const uNow = Number(unreal);
    for (const key of ["day", "week", "month"]) {
      const p = perf[key];
      if (!p) continue;
      const base = Number(summary[`wallet_equity_${key}_baseline`] ?? 0);
      const realized = periodRealizedUsd(p);
      const live = Math.round((realized + uNow) * 100) / 100;
      p.pnl_usd = live;
      const denom = eq - live;
      p.return_pct =
        denom > 0.01
          ? Math.round((10000 * live) / denom) / 100
          : base > 0
            ? Math.round((10000 * live) / base) / 100
            : 0;
      p.unrealised_pnl_usd = Math.round(uNow * 100) / 100;
    }
    if (perfKey === "nb1_performance" && perf.total) {
      const closed = Number(summary.nb1_pnl_closed ?? periodRealizedUsd(perf.total));
      applyLiveStrategyTotalPerf(perf.total, closed, uNow, eq);
    }
    if (perfKey === "nb2_performance" && perf.total) {
      const closed = Number(summary.nb2_pnl_closed ?? periodRealizedUsd(perf.total));
      applyLiveStrategyTotalPerf(perf.total, closed, uNow, eq);
    }
  }

  function applyLiveStrategyTotalPerf(totalBlock, closedPnl, unreal, equity) {
    const live = Math.round((Number(closedPnl) + Number(unreal)) * 100) / 100;
    totalBlock.pnl_usd = live;
    totalBlock.unrealised_pnl_usd = Math.round(Number(unreal) * 100) / 100;
    const eq = Number(equity) || 0;
    const denom = eq - live;
    totalBlock.return_pct =
      denom > 0.01 ? Math.round((10000 * live) / denom) / 100 : 0;
  }

  function recomputeLivePerformance(summary, data) {
    if (!summary) return;
    const rowPack = data ? sumOpenUnrealisedFromRows(data) : null;
    const openRowN = data
      ? (data.open_trades?.length || 0) + (data.nb2_open_trades?.length || 0)
      : 0;
    const totalUnreal =
      rowPack && openRowN > 0 ? rowPack.total : Number(summary.total_unrealised_pnl ?? 0);
    const nb1Unreal =
      data?.open_trades?.length > 0
        ? lineUpnlFromOpenRows(data, "nb1")
        : Number(summary.nb1_unrealised_pnl ?? 0);
    const nb2Unreal =
      data?.nb2_open_trades?.length > 0
        ? lineUpnlFromOpenRows(data, "nb2")
        : Number(summary.nb2_unrealised_pnl ?? 0);
    summary.total_unrealised_pnl = totalUnreal;
    summary.nb1_unrealised_pnl = nb1Unreal;
    summary.nb2_unrealised_pnl = nb2Unreal;
    let equity = liveEquityFromSummary(summary);
    if (!(equity > 0)) {
      equity = Number(summary.wallet_usdt ?? 0) + totalUnreal;
    }
    if (!(equity > 0)) return;
    summary.wallet_equity = equity;
    applyLivePerfFromUnrealOpen(
      summary,
      "performance",
      totalUnreal,
      summary.period_unreal_open,
      equity
    );
    const dayPnl = Number(summary.performance?.day?.pnl_usd ?? 0);
    if (Number.isFinite(dayPnl)) {
      summary.wallet_equity_day_delta = dayPnl;
    }
    const sessionBase = Number(summary.wallet_baseline_usdt ?? 0);
    if (sessionBase > 0 && summary.performance?.total) {
      const sessionPnl = Math.round((equity - sessionBase) * 100) / 100;
      summary.performance.total.pnl_usd = sessionPnl;
      summary.performance.total.return_pct =
        Math.round((10000 * sessionPnl) / sessionBase) / 100;
      summary.session_pnl_usd = sessionPnl;
    }
    applyLivePerfFromUnrealOpen(
      summary,
      "nb1_performance",
      nb1Unreal,
      summary.nb1_period_unreal_open,
      equity
    );
    if (summary.nb2_enabled !== false) {
      applyLivePerfFromUnrealOpen(
        summary,
        "nb2_performance",
        nb2Unreal,
        summary.nb2_period_unreal_open,
        equity
      );
    }
  }

  function patchPerfBlocks(summary, statsRoot) {
    if (!statsRoot) return;
    const perf = summary.performance || {};
    const periods = [
      ["day", ".em6b-patch-perf-day"],
      ["week", ".em6b-patch-perf-week"],
      ["month", ".em6b-patch-perf-month"],
      ["total", ".em6b-patch-perf-total"],
    ];
    for (const [key, sel] of periods) {
      const box = statsRoot.querySelector(sel);
      const p = perf[key] || {};
      if (!box) continue;
      const pnlEl = box.querySelector(".em6b-perf-pnl");
      const pctEl = box.querySelector(".em6b-perf-pct");
      const usd = Number(p.pnl_usd ?? 0);
      if (pnlEl) {
        pnlEl.textContent = `${usd >= 0 ? "+" : ""}$${num(usd)}`;
        pnlEl.className = `em6b-perf-pnl ${pnlClass(usd)}`;
      }
      if (pctEl) {
        pctEl.textContent = pct(p.return_pct);
        pctEl.className = `em6b-perf-pct ${pnlClass(p.return_pct)}`;
      }
    }
    patchExtendedStatsTable(statsRoot, perf);
  }

  function reconcileSummaryFinancials(data) {
    if (!data?.summary) return;
    const s = data.summary;
    const rowN = data.open_trades?.length || 0;
    const openCount =
      Number(s.open_trades) || Number(s.nb1_open_trades ?? 0) || rowN;
    if (openCount === 0 && rowN === 0) {
      s.total_unrealised_pnl = 0;
      s.nb1_unrealised_pnl = 0;
      s.nb2_unrealised_pnl = 0;
    } else {
      /* uPnL из строк открытых — mark обновляется чаще, чем sticky summary в WS. */
      syncSummaryUnrealFromOpenRows(data);
    }
    s.wallet_equity = liveEquityFromSummary(s);
    const unreal = Number(s.total_unrealised_pnl || 0);
    const baseline = Number(s.wallet_baseline_usdt ?? 0);
    if (baseline > 0 && s.wallet_equity > 0) {
      s.session_pnl_usd = Math.round((Number(s.wallet_equity) - baseline) * 100) / 100;
    }
    if (Number(s.wallet_equity_day_baseline) > 0 && s.wallet_equity > 0) {
      s.wallet_equity_day_delta =
        Math.round(
          (Number(s.wallet_equity) - Number(s.wallet_equity_day_baseline)) * 100
        ) / 100;
    }
    if (
      s.performance &&
      !(Number(s.wallet_equity_week_baseline) > 0) &&
      Number(s.wallet_equity) > 0
    ) {
      const u0w = Number(s.performance.week?.unreal_open_usd ?? 0);
      const rw = Number(s.performance.week?.realized_pnl_usd ?? 0);
      s.wallet_equity_week_baseline = Math.round(
        (Number(s.wallet_equity) - rw - (unreal - u0w)) * 100
      ) / 100;
      s.wallet_equity_month_baseline = Math.round(
        (Number(s.wallet_equity) -
          Number(s.performance.month?.realized_pnl_usd ?? 0) -
          (unreal - Number(s.performance.month?.unreal_open_usd ?? 0))) *
          100
      ) / 100;
    }
    reconcileLineCardStats(data);
    recomputeLivePerformance(s, data);
  }

  /** Mark / uPnL / ROE в открытых таблицах — те же числа, что в summary. */
  function patchOpenTableLiveCols(table, rows) {
    if (!table) return;
    const bySym = new Map();
    for (const r of rows || []) {
      if (r?.symbol) bySym.set(String(r.symbol), r);
    }
    for (const tr of table.querySelectorAll("tbody tr.em6b-open-row")) {
      const r = bySym.get(tr.getAttribute("data-symbol") || "");
      if (!r) continue;
      const cells = tr.children;
      if (cells.length < 9) continue;
      const markText = fmtEntryPrice(r.mark_price);
      if (cells[3].textContent !== markText) cells[3].textContent = markText;
      const upnl = r.unrealised_pnl;
      const upnlText = `$${num(upnl)}`;
      const upnlCls = pnlClass(upnl);
      if (cells[4].textContent !== upnlText) cells[4].textContent = upnlText;
      if (cells[4].className !== upnlCls) cells[4].className = upnlCls;
      const roe = r.roe_pct;
      const roeText = pct(roe);
      const roeCls = pnlClass(roe);
      if (cells[5].textContent !== roeText) cells[5].textContent = roeText;
      if (cells[5].className !== roeCls) cells[5].className = roeCls;
      const stopHtml = fmtStopRule(r);
      if (cells[6].innerHTML !== stopHtml) cells[6].innerHTML = stopHtml;
      const exc = excursionRoeForRow(r);
      const peakHtml = fmtPeakPnl(r.margin, exc.peak);
      const troughHtml = fmtPeakPnl(r.margin, exc.trough);
      if (cells[7].innerHTML !== peakHtml) cells[7].innerHTML = peakHtml;
      if (cells[8].innerHTML !== troughHtml) cells[8].innerHTML = troughHtml;
    }
  }

  /** DOM: баланс, доходность, uPnL — после единого reconcileSummaryFinancials. */
  const LIVE_OPEN_SUMMARY_KEYS = [
    "wallet_usdt",
    "wallet_equity",
    "wallet_available",
    "total_unrealised_pnl",
    "nb1_unrealised_pnl",
    "nb2_unrealised_pnl",
    "nb1_open_trades",
    "nb2_open_trades",
    "nb1_performance",
    "nb2_performance",
    "nb1_period_unreal_open",
    "nb2_period_unreal_open",
    "session_pnl_usd",
    "open_trades",
    "exchange_open_positions",
  ];

  function patchLineUpnlCards(data) {
    if (!data) return;
    for (const line of ["nb1"]) {
      const tag = line;
      const upnl = lineUpnlForDisplay(data, line);
      const root = document.getElementById(
        line === "nb2" ? "em6b-nv2-stats-body" : "em6b-nb1-stats-body"
      );
      if (!root) continue;
      const node = root.querySelector(`.em6b-patch-upnl-${tag}`);
      if (!node) continue;
      const text = `$${num(upnl)}`;
      const cls = `value em6b-patch-upnl-${tag} ${pnlClass(upnl)}`;
      if (node.textContent !== text) node.textContent = text;
      if (node.className !== cls) node.className = cls;
    }
  }

  function flushLiveUpnlUi(data) {
    if (!data?.summary) return;
    syncSummaryUnrealFromOpenRows(data);
    reconcileSummaryFinancials(data);
    patchLineUpnlCards(data);
    const sumEl = document.getElementById("em6b-summary");
    if (sumEl && summaryLayoutReady()) patchEquityBalanceNode(sumEl, data.summary);
    patchStrategyStats(data, "nb1");
    const statsEl = document.getElementById("em6b-stats-body");
    if (statsEl && statsEl.dataset.built === "1") {
      patchPerfBlocks(data.summary, statsEl);
    }
    patchOpenTableLiveCols(document.getElementById("em6b-open"), data.open_trades);
  }

  /** Живые позиции с API: без stabilize/hold — summary Bybit авторитетен. */
  function ingestLiveOpenPayload(raw) {
    if (!raw?.summary || !lastData?.summary) return null;
    const preferFin = true;
    lastData.open_trades = mergeOpenTradesBySymbol(
      lastData.open_trades,
      Array.isArray(raw.open_trades) ? raw.open_trades : [],
      preferFin,
    );
    lastData.nb2_open_trades = mergeOpenTradesBySymbol(
      lastData.nb2_open_trades,
      Array.isArray(raw.nb2_open_trades) ? raw.nb2_open_trades : [],
      preferFin,
    );
    lastData._financialsTrustSummaryUnreal = !!raw.summary?.financials_refreshed
      || raw.summary?.data_source === "bybit";
    boardListsStable.open_trades = lastData.open_trades;
    boardListsStable.nb2_open_trades = lastData.nb2_open_trades;
    const s0 = lastData.summary;
    const s1 = raw.summary;
    for (const k of LIVE_OPEN_SUMMARY_KEYS) {
      if (s1[k] !== undefined) s0[k] = s1[k];
    }
    s0.wallet_equity = liveEquityFromSummary(s0);
    return lastData;
  }

  function applyLiveOpenFinancials(data) {
    if (!data?.summary) return;
    flushLiveUpnlUi(data);
    const el = document.getElementById("em6b-summary");
    if (el && summaryLayoutReady()) {
      patchEquityBalanceNode(el, data.summary);
      const pnlOpen = Number(data.summary.total_unrealised_pnl || 0);
      const upnlNode = el.querySelector(".em6b-patch-upnl");
      if (upnlNode) {
        const upnlText = `$${num(pnlOpen)}`;
        const upnlCls = `value em6b-patch-upnl ${pnlClass(pnlOpen)}`;
        if (upnlNode.textContent !== upnlText) upnlNode.textContent = upnlText;
        if (upnlNode.className !== upnlCls) upnlNode.className = upnlCls;
      }
    }
  }

  /** Быстрый снимок позиций: uPnL в NB1/NB2 как в таблице открытых. */
  function applyLiveOpenSnapshot(raw) {
    if (!raw) return;
    initEm6BoardShells();
    if (!lastData?.summary) {
      applyTradingTick(raw);
      return;
    }
    const data = ingestLiveOpenPayload(raw);
    if (!data) return;
    syncOpenTradeTables(data);
    applyLiveOpenFinancials(data);
  }

  let liveOpenPollTimer = null;
  let liveOpenFetchCtrl = null;
  const LIVE_OPEN_POLL_MS = 2000;
  const SNAPSHOT_FULL_RENDER_MS = 2500;

  function startEm6LiveOpenPoll() {
    if (liveOpenPollTimer) return;
    liveOpenPollTimer = setInterval(() => {
      if (!em6NvTabVisible()) return;
      if (liveOpenFetchCtrl) liveOpenFetchCtrl.abort();
      const ctrl = new AbortController();
      liveOpenFetchCtrl = ctrl;
      const abortTimer = setTimeout(() => ctrl.abort(), 12_000);
      fetch("/api/em6-bybit/snapshot?live_open=1", { signal: ctrl.signal })
        .then((r) => (r.ok ? r.json() : null))
        .then((raw) => {
          if (raw) applyLiveOpenSnapshot(raw);
        })
        .catch(() => {})
        .finally(() => {
          clearTimeout(abortTimer);
          if (liveOpenFetchCtrl === ctrl) liveOpenFetchCtrl = null;
        });
    }, LIVE_OPEN_POLL_MS);
  }

  let liveUpnlTickTimer = null;
  function startEm6LiveUpnlTick() {
    if (liveUpnlTickTimer) return;
    liveUpnlTickTimer = setInterval(() => {
      if (!em6NvTabVisible() || !lastData?.summary) return;
      flushLiveUpnlUi(lastData);
    }, 2000);
  }

  function patchLiveFinancialsDom(data) {
    if (!data?.summary) return;
    reconcileSummaryFinancials(data);
    const s = data.summary;
    const el = document.getElementById("em6b-summary");
    const pnlOpen = Number(s.total_unrealised_pnl || 0);
    const walletUsdt = Number(s.wallet_usdt ?? 0);
    if (el && summaryLayoutReady()) {
      patchEquityBalanceNode(el, s);
      const hintEl = el.querySelector(".em6b-balance-hint");
      if (hintEl) {
        const statsSrc =
          s.closed_stats_source === "bybit"
            ? "закрытые: Bybit PnL"
            : s.closed_stats_source === "journal_bybit"
              ? "закрытые: журнал + Bybit PnL"
              : s.closed_stats_source === "journal"
                ? "закрытые: журнал NW"
                : "закрытые: нет данных API";
        const src =
          s.data_source === "bybit" || s.data_source === "bybit_wallet"
            ? `Bybit Demo · ${statsSrc}`
            : "локальный журнал";
        const walletHint =
          walletUsdt > 0
            ? `кошелёк $${num(walletUsdt)} · uPnL <span class="${pnlClass(pnlOpen)}">${
                pnlOpen >= 0 ? "+" : ""
              }$${num(pnlOpen)}</span>`
            : "";
        const hintHtml = `${walletHint ? `${walletHint} · ` : ""}${src || " "}`;
        if (hintEl.innerHTML !== hintHtml) hintEl.innerHTML = hintHtml;
      }
      const upnlNode = el.querySelector(".em6b-patch-upnl");
      if (upnlNode) {
        const upnlText = `$${num(pnlOpen)}`;
        const upnlCls = `value em6b-patch-upnl ${pnlClass(pnlOpen)}`;
        if (upnlNode.textContent !== upnlText) upnlNode.textContent = upnlText;
        if (upnlNode.className !== upnlCls) upnlNode.className = upnlCls;
      }
    }
    patchLiveStrategyStatsAll(data);
    const statsEl = document.getElementById("em6b-stats-body");
    if (statsEl && statsEl.dataset.built === "1") {
      patchPerfBlocks(s, statsEl);
    }
    patchAllOpenTradeTables(data);
  }

  function stabilizeBoardSnapshot(incoming) {
    if (!incoming || typeof incoming !== "object") return incoming;
    const out = { ...incoming, summary: { ...(incoming.summary || {}) } };
    const summary = incoming.summary || {};
    for (const key of BOARD_STABLE_LIST_KEYS) {
      const nextRaw = Array.isArray(incoming[key]) ? incoming[key] : null;
      if (!nextRaw) continue;
      const next = filterH1Ema200PanelPayload(key, nextRaw);
      const prev = boardListsStable[key];
      if (!boardListIsEmpty(key, next)) {
        boardListsStable[key] = next;
        out[key] = next;
      } else if (shouldHoldStableList(key, next, prev, summary)) {
        if (!boardListIsEmpty(key, prev)) {
          out[key] = filterH1Ema200PanelPayload(key, prev);
        }
      } else if (
        (key === "closed_trades" || key.endsWith("_closed_trades")) &&
        closedTradesServerCount(summary, key) > 0
      ) {
        /* summary говорит «есть закрытые» — не кэшировать пустой список */
      } else {
        boardListsStable[key] = next;
        out[key] = next;
      }
    }
    const nextOpen = Array.isArray(incoming.open_trades) ? incoming.open_trades : [];
    const nextNb2Open = Array.isArray(incoming.nb2_open_trades)
      ? incoming.nb2_open_trades
      : [];
    const prevOpen = boardListsStable.open_trades;
    const prevNb2Open = boardListsStable.nb2_open_trades;
    out._financialsTrustSummaryUnreal = false;
    const preferFin = preferIncomingOpenFinancials(summary);
    const useOpen = mergeOpenTradesIncoming(prevOpen, nextOpen, summary, preferFin);
    const useNb2 = mergeOpenTradesIncoming(prevNb2Open, nextNb2Open, summary, preferFin);
    boardListsStable.open_trades = useOpen;
    boardListsStable.nb2_open_trades = useNb2;
    out.open_trades = useOpen;
    out.nb2_open_trades = useNb2;
    if (Array.isArray(incoming.nb3_open_trades)) {
      out.nb3_open_trades = incoming.nb3_open_trades;
      boardListsStable.nb3_open_trades = incoming.nb3_open_trades;
    }
    repartitionTradesByLine(out);
    return out;
  }
  let chartApi = null;
  let chartSeries = null;
  const CHART_EMA_OVERLAYS = [
    { period: 50, color: "#22d3ee", title: "EMA50" },
    { period: 100, color: "#c084fc", title: "EMA100" },
    { period: 200, color: "#fb923c", title: "EMA200" },
  ];
  let emaChartSeries = {};
  let lineSeries = [];
  let nwSmootherSeries = null;
  let m15Ema30Series = null;
  const M15_EMA30_LINE_COLOR = "#ffffff";
  const M15_EMA30_PERIOD = 30;
  const NW_LINE_WIDTH = 2.5;
  let chartInterval = "5";
  let stochKSeries = null;
  let stochDSeries = null;
  let stochPriceLines = [];

  function isNwMode(_data) {
    return true;
  }

  function isEm6WatchCandidate(c) {
    const col = String(c?.stretch_column || "");
    const ph = String(c?.phase || "");
    const ej = typeof c?.entry_json === "object" ? c.entry_json || {} : {};
    const wm = String(ej.watch_mode || "");
    return (
      ph.startsWith("nw") ||
      ph === "stoch_watch" ||
      ph === "nb1_h1_ema200_pretender" ||
      ph === "nb1_m30_ema200_pretender" ||
      ph === "nb1_price_move_pretender" ||
      ph === "nb1_m15_pretender" ||
      ph === "nb1_m30_pretender" ||
      ph === "nb3_stoch_watch" ||
      ph.startsWith("stoch") ||
      wm === "nb1_h1_ema200_slope" ||
      wm === "nb1_m30_ema200_slope" ||
      wm === "nb1_price_move_6h" ||
      wm === "h1_ema200_panel" ||
      wm === "h4_ema200_panel" ||
      ph === "h1_ema200_panel" ||
      ph === "h4_ema200_panel" ||
      wm === "h1_ema200_slope5" ||
      ph === "h1_ema200_slope5" ||
      wm === "m30_ema200_priority" ||
      ph === "m30_ema200_priority" ||
      wm === "m15_volume_stair" ||
      wm === "m15_amplitude" ||
      wm === "h1_ema200_reclaim" ||
      wm === "nb1_opposite_pretender" ||
      ph === "nb1_opposite_pretender" ||
      col.includes("NB3") ||
      c.pending === true ||
      (c.nw_out != null && c.nw_out !== 0) ||
      col.includes("NW") ||
      col.includes("STOCH") ||
      /^H1·/.test(col) ||
      /^M15·/.test(col) ||
      /^M30·/.test(col) ||
      c.stoch_k != null ||
      c.stoch_ok != null
    );
  }

  function nwCandidates(list) {
    return (list || []).filter(isEm6WatchCandidate);
  }

  function nwFields(ctx) {
    if (!ctx) return {};
    return {
      out: Number(ctx.nw_out || ctx.entry_json?.nw_out || 0),
      upper: Number(ctx.nw_upper || ctx.entry_json?.nw_upper || 0),
      lower: Number(ctx.nw_lower || ctx.entry_json?.nw_lower || 0),
      cross: ctx.nw_cross || ctx.cross || ctx.entry_json?.cross || "",
    };
  }

  const pfText = (p) => {
    if (p?.profit_factor_infinite) return "∞";
    if (p?.profit_factor == null || p.profit_factor === "") return "—";
    return Number(p.profit_factor).toFixed(2);
  };

  const STOCH_LONG_MAX = 30;
  const STOCH_SHORT_MIN = 70;

  function candStochD(c) {
    const ej = typeof c?.entry_json === "object" ? c.entry_json || {} : {};
    const raw =
      c.stoch_d != null
        ? c.stoch_d
        : ej.stoch_d != null
          ? ej.stoch_d
          : c.stoch_k != null
            ? c.stoch_k
            : ej.stoch_k;
    const d = Number(raw);
    return Number.isFinite(d) ? d : null;
  }

  function candM30NwRank(c) {
    const ej = typeof c?.entry_json === "object" ? c.entry_json || {} : {};
    const wm = String(ej.watch_mode || "");
    if (wm !== "nb1_price_move_6h" && wm !== "nb1_opposite_pretender") return null;
    const pct = Number(ej.m30_nw_stretch_pct);
    if (!Number.isFinite(pct)) return null;
    if (c.side === "short" && pct > 0) return pct;
    if (c.side === "long" && pct < 0) return -pct;
    return 0;
  }

  /** Выше ранг — глубже перепрод (long) / перекуп (short), либо дальше от NW M30. */
  function candStochRank(c) {
    const nw = candM30NwRank(c);
    if (nw != null) return nw;
    const d = candStochD(c);
    if (d == null) return -1;
    const side = c.side;
    if (side === "long") {
      let score = STOCH_LONG_MAX - d;
      if (d <= STOCH_LONG_MAX + 1e-9) score += 100;
      return score;
    }
    if (side === "short") {
      let score = d - STOCH_SHORT_MIN;
      if (d >= STOCH_SHORT_MIN - 1e-9) score += 100;
      return score;
    }
    return Math.abs(d - 50);
  }

  function sortCandidatesByStoch(list) {
    return [...(list || [])].sort((a, b) => {
      const ra = candStochRank(a);
      const rb = candStochRank(b);
      if (rb !== ra) return rb - ra;
      return String(a.symbol || "").localeCompare(String(b.symbol || ""));
    });
  }

  const CAND_PANEL_DEFS = [
    { label: "▼ short" },
    { label: "▲ long" },
  ];

  function candPanelIndex(c, colLabel) {
    const sc = String(c?.stretch_column || colLabel || "");
    if (/^NB3/.test(sc)) return c?.side === "long" ? 3 : 2;
    if (/·▼/.test(sc) || sc.includes("▼")) return 0;
    if (/·▲/.test(sc) || sc.includes("▲")) return 1;
    if (c?.side === "long") return 1;
    return 0;
  }

  function buildFourCandPanels(cols, allCands) {
    const buckets = CAND_PANEL_DEFS.map((p) => ({
      label: p.label,
      candidates: [],
    }));
    const push = (c, idx) => {
      if (!c?.symbol || idx < 0 || idx >= CAND_PANEL_DEFS.length) return;
      if (buckets[idx].candidates.some((x) => x.symbol === c.symbol)) return;
      buckets[idx].candidates.push(c);
    };
    if (cols && cols.length) {
      for (const col of cols) {
        const lab = col.label || "";
        for (const c of col.candidates || []) {
          push(c, candPanelIndex(c, lab));
        }
      }
    }
    for (const c of allCands || []) {
      push(c, candPanelIndex(c, ""));
    }
    return buckets.map((b) => ({
      ...b,
      candidates: sortCandidatesByStoch(b.candidates),
    }));
  }

  function renderCandGridPanels(panels) {
    const grid = document.getElementById("em6b-candidates-grid");
    if (!grid) return;
    const list =
      panels && panels.length === CAND_PANEL_DEFS.length
        ? panels
        : buildFourCandPanels([], []);
    grid.innerHTML = list.map((col) => candPanelHtml(col)).join("");
  }

  function candListSignature(candidates) {
    return (candidates || [])
      .map(
        (c) =>
          `${c.symbol}:${c.side}:${c.phase}:${c.stoch_d}:${c.close}:${c.pending ? 1 : 0}`
      )
      .join("|");
  }

  function candPanelsSignature(panels) {
    return (panels || [])
      .map((col) => `${col.label}#${candListSignature(col.candidates)}`)
      .join("||");
  }

  function candPanelHtml(col) {
    return `<div class="em6b-cand-pane" data-cand-panel>
        <h4><span class="em6b-pane-label">${col.label}</span> <span class="hint">(${col.candidates.length})</span></h4>
        <div class="em6b-cand-col-scroll" tabindex="0">
          <ul>${(col.candidates || [])
            .map((c) => candGridListItem(c))
            .join("") || "<li class='quiet em6b-pane-empty'>—</li>"}</ul>
        </div>
      </div>`;
  }

  function patchCandGridPanels(panels, gridEl) {
    const grid = gridEl || document.getElementById("em6b-candidates-grid");
    if (!grid) return;
    const onMainGrid = grid.id === "em6b-candidates-grid";
    const list =
      panels && panels.length
        ? panels
        : onMainGrid
          ? buildFourCandPanels([], [])
          : [];
    let panelEls = grid.querySelectorAll("[data-cand-panel]");
    if (!panelEls.length) {
      grid.innerHTML = list.map((col) => candPanelHtml(col)).join("");
      panelEls = grid.querySelectorAll("[data-cand-panel]");
    }
    while (panelEls.length < list.length) {
      grid.insertAdjacentHTML("beforeend", candPanelHtml(list[panelEls.length]));
      panelEls = grid.querySelectorAll("[data-cand-panel]");
    }
    list.forEach((col, idx) => {
      const panel = panelEls[idx];
      if (!panel) return;
      const labelEl = panel.querySelector("h4 .em6b-pane-label");
      if (labelEl && labelEl.textContent !== col.label) {
        labelEl.textContent = col.label;
      }
      const countEl = panel.querySelector("h4 .hint");
      if (countEl) countEl.textContent = `(${col.candidates.length})`;
      const scroll = panel.querySelector(".em6b-cand-col-scroll");
      const ul = scroll?.querySelector("ul");
      if (!ul) return;
      const sig = candListSignature(col.candidates);
      if (ul.dataset.sig === sig) return;
      const st = scroll.scrollTop;
      ul.dataset.sig = sig;
      ul.innerHTML =
        (col.candidates || []).map((c) => candGridListItem(c)).join("") ||
        "<li class='quiet em6b-pane-empty'>—</li>";
      scroll.scrollTop = st;
    });
  }

  function preserveUiScroll(run) {
    const nodes = document.querySelectorAll(
      "#view-em6-bybit .em6b-cand-col-scroll, #view-em6-bybit .table-wrap.paper-scroll"
    );
    const saved = [...nodes].map((el) => ({
      el,
      top: el.scrollTop,
      left: el.scrollLeft,
    }));
    run();
    for (const { el, top, left } of saved) {
      el.scrollTop = top;
      el.scrollLeft = left;
    }
  }

  function ensureTableHead(table, headHtml) {
    if (!table) return null;
    const probe = document.createElement("table");
    probe.innerHTML = headHtml;
    const needCols = probe.querySelector("thead tr")?.children.length ?? 0;
    const haveCols = table.querySelector("thead tr")?.children.length ?? 0;
    const shellVer = `c${needCols}-v2`;
    const tbody0 = table.querySelector("tbody");
    const rowColMismatch =
      needCols > 0 &&
      tbody0 &&
      [...tbody0.querySelectorAll("tr[data-symbol]")].some(
        (tr) => tr.children.length !== needCols
      );
    if (
      !table.querySelector("thead") ||
      table.dataset.closedCols !== shellVer ||
      (needCols > 0 && needCols !== haveCols) ||
      rowColMismatch
    ) {
      table.innerHTML = headHtml;
      table.dataset.closedCols = shellVer;
    }
    return table.querySelector("tbody");
  }

  function patchTableRow(prev, html) {
    if (prev.getAttribute("data-row-sig") === html) return prev;
    const wrap = document.createElement("tbody");
    wrap.innerHTML = html.trim();
    const next = wrap.firstElementChild;
    if (!next) return prev;
    if (
      prev.children.length === next.children.length &&
      prev.children.length > 0
    ) {
      for (let i = 0; i < prev.children.length; i++) {
        const o = prev.children[i];
        const n = next.children[i];
        if (o.innerHTML !== n.innerHTML) o.innerHTML = n.innerHTML;
        if (o.className !== n.className) o.className = n.className;
      }
      if (prev.className !== next.className) prev.className = next.className;
      prev.setAttribute("data-row-sig", html);
      return prev;
    }
    next.setAttribute("data-row-sig", html);
    prev.replaceWith(next);
    return next;
  }

  function patchTradeTable(table, headHtml, rows, rowFn, emptyColspan, rowKey) {
    const tbody = ensureTableHead(table, headHtml);
    if (!tbody) return;
    const keyOf = rowKey || ((r) => closedRowKey(r));
    const byKey = new Map();
    for (const tr of tbody.querySelectorAll("tr[data-symbol]")) {
      const id =
        tr.getAttribute("data-closed-id") || tr.getAttribute("data-symbol") || "";
      byKey.set(id, tr);
    }
    const keep = new Set();
    const ordered = [];
    for (const r of rows) {
      const sym = r.symbol;
      if (!sym) continue;
      const id = keyOf(r);
      keep.add(id);
      const html = rowFn(r);
      const prev = byKey.get(id);
      if (prev) {
        ordered.push(patchTableRow(prev, html));
      } else {
        const wrap = document.createElement("tbody");
        wrap.innerHTML = html.trim();
        const tr = wrap.firstElementChild;
        if (tr) {
          tr.setAttribute("data-row-sig", html);
          ordered.push(tr);
        }
      }
    }
    const phRow = tbody.querySelector("tr.em6b-table-ph");
    const dataKids = [...tbody.children].filter((tr) => tr !== phRow);
    let orderChanged = ordered.length !== dataKids.length;
    if (!orderChanged) {
      for (let i = 0; i < ordered.length; i += 1) {
        if (ordered[i] !== dataKids[i]) {
          orderChanged = true;
          break;
        }
      }
    }
    if (orderChanged) {
      for (const tr of ordered) {
        tbody.appendChild(tr);
      }
    }
    for (const [id, tr] of byKey) {
      if (!keep.has(id)) tr.remove();
    }
    let ph = tbody.querySelector("tr.em6b-table-ph");
    if (!ph) {
      tbody.insertAdjacentHTML(
        "beforeend",
        `<tr class="quiet em6b-table-ph" hidden><td colspan="${emptyColspan}">—</td></tr>`
      );
      ph = tbody.querySelector("tr.em6b-table-ph");
    }
    if (ph) ph.hidden = rows.length > 0;
  }

  function ensureCandGridFourPanels() {
    const grid = document.getElementById("em6b-candidates-grid");
    if (!grid || grid.querySelector("[data-cand-panel]")) return;
    renderCandGridPanels(
      CAND_PANEL_DEFS.map((p) => ({ label: p.label, candidates: [] }))
    );
  }

  function roeToPnlUsd(margin, roe) {
    const m = Number(margin);
    const r = Number(roe);
    if (!m || m <= 0 || roe == null || roe === "" || Number.isNaN(r)) return null;
    return (m * r) / 100;
  }

  function excursionRoeForRow(r) {
    const cur = Number(r.roe_pct);
    let peak = Number(r.max_roe);
    let trough = Number(r.min_roe);
    if (!Number.isFinite(peak)) peak = 0;
    if (!Number.isFinite(trough)) trough = 0;
    peak = Math.max(0, peak, cur > 0 ? cur : 0);
    trough = Math.min(0, trough, Number.isFinite(cur) ? cur : 0);
    return { peak, trough };
  }

  function fmtPeakPnl(margin, roe) {
    const usd = roeToPnlUsd(margin, roe);
    if (usd == null) return roe != null && roe !== "" ? pct(roe) : "—";
    const cls = pnlClass(usd);
    const sign = usd >= 0 ? "+" : "";
    return `<span class="${cls}">${sign}$${num(usd)}</span> <span class="hint">(${pct(roe)})</span>`;
  }

  function periodCell(key, label, perf) {
    const p = (perf && perf[key]) || {};
    const usd = Number(p.pnl_usd ?? 0);
    const rp = p.return_pct;
    return `<div class="em6b-perf-period">
      <h4>${label}</h4>
      <div class="em6b-perf-pnl ${pnlClass(usd)}">${usd >= 0 ? "+" : ""}$${num(usd)}</div>
      <div class="em6b-perf-pct ${pnlClass(rp)}">${pct(rp)}</div>
    </div>`;
  }

  function renderExtendedStats(perf) {
    const keys = [
      ["day", "День"],
      ["week", "Неделя"],
      ["month", "Месяц"],
      ["total", "Всего"],
    ];
    const rows = keys
      .map(([key, label]) => {
        const p = (perf && perf[key]) || {};
        const usd = Number(p.pnl_usd ?? 0);
        return `<tr data-perf-row="${key}">
          <td><strong>${label}</strong></td>
          <td class="${pnlClass(usd)}">${usd >= 0 ? "+" : ""}$${num(usd)}</td>
          <td class="${pnlClass(p.return_pct)}">${pct(p.return_pct)}</td>
          <td>${pfText(p)}</td>
          <td>${pct(p.win_rate)}</td>
          <td>${p.closed_trades ?? "—"}</td>
        </tr>`;
      })
      .join("");
    return `<div class="paper-card em6b-perf-wide em6b-extended-stats">
      <span class="label">Расширенная статистика</span>
      <div class="table-wrap"><table class="paper-table em6b-stats-table">
        <thead><tr>
          <th>Период</th><th>PnL</th><th>Доходность</th><th>Profit factor</th><th>Win rate</th><th>Сделок</th>
        </tr></thead>
        <tbody>${rows}</tbody>
      </table></div>
      <span class="hint">PF — только закрытые сделки периода; PnL и доходность — реализ. + текущий uPnL</span>
    </div>`;
  }

  function watchScanHintText(s) {
    const scan = !!s.watch_scan_in_progress;
    const prog = s.watch_scan_progress;
    const uni = prog?.universe ?? s.nw_universe_top ?? 500;
    if (scan) {
      const from = prog?.batch_from;
      const to = prog?.batch_to;
      if (from && to) return `скан монеты ${from}–${to} из ${uni}`;
      return `скан top-${uni}`;
    }
    if (s.last_universe_scan_ms) return `обновлено ${ts(s.last_universe_scan_ms)}`;
    return "ожидание скана";
  }

  function candidatePanelSymbolCount(cands, cols) {
    const syms = new Set();
    for (const c of cands || []) {
      if (c?.symbol) syms.add(c.symbol);
    }
    for (const col of cols || []) {
      for (const c of col.candidates || []) {
        if (c?.symbol) syms.add(c.symbol);
      }
    }
    return syms.size;
  }

  function candidateStatusText(s, cands, cols, watchScan) {
    const prog = s.watch_scan_progress;
    const uni = prog?.universe ?? s.nw_universe_top ?? 500;
    const panelN = candidatePanelSymbolCount(cands, cols);
    if (watchScan) {
      const found = prog?.found ?? panelN;
      const from = prog?.batch_from;
      const to = prog?.batch_to;
      if (from && to) {
        return `скан ${from}–${to}/${uni} · в списке ${found} шт`;
      }
      return `скан · в списке ${found} / top-${uni}`;
    }
    return panelN > 0 ? `в списке ${panelN} шт` : "в списке 0 шт";
  }

  function nb3CandidateStatusText(s, cands, cols) {
    const panelN = candidatePanelSymbolCount(cands, cols);
    const scan = !!s.watch_scan_in_progress;
    const uni = s.nw_universe_top ?? 500;
    if (scan && panelN === 0) {
      return `скан M3/5/15 · top-${uni} (после NB1)`;
    }
    if (scan && panelN > 0) {
      return `в списке ${panelN} шт · обновление…`;
    }
    return panelN > 0 ? `в списке ${panelN} шт` : "в списке 0 шт";
  }

  function generalCandidateStats(data) {
    const s = data.summary || {};
    const nb1Panel = candidatePanelSymbolCount(data.candidates, data.candidate_columns);
    const nv2Short = data.m30_ema200_priority_short_candidates?.length ?? 0;
    const nv2Long = data.m30_ema200_priority_long_candidates?.length ?? 0;
    const nb3Panel = candidatePanelSymbolCount(
      data.nb3_candidates,
      data.nb3_candidate_columns
    );
    return {
      nb1Count: Math.max(nb1Panel, Number(s.watch_count ?? 0)),
      nb2Count: Math.max(nv2Short + nv2Long, Number(s.nb2_queue_count ?? 0)),
      nb3Count: nb3Panel,
      nb1Hint: candidateStatusText(
        s,
        data.candidates,
        data.candidate_columns,
        !!s.watch_scan_in_progress
      ),
      nb2Hint: nv2StatusText(s),
      nb3Hint: nb3CandidateStatusText(
        s,
        data.nb3_candidates || [],
        data.nb3_candidate_columns || []
      ),
    };
  }

  function buildGeneralMetricsCards(data) {
    const s = data.summary || {};
    const pnlClosed = Number(s.total_pnl_closed ?? 0);
    const pnlOpen = Number(s.total_unrealised_pnl || 0);
    const marginAvail = Number(s.wallet_available ?? 0);
    const marginText = marginAvail > 0 ? `$${num(marginAvail)}` : "—";
    const openTotal = Number(s.open_trades ?? s.nb1_open_trades ?? 0);
    const cand = generalCandidateStats(data);
    const pf = pfText({
      profit_factor: s.profit_factor,
      profit_factor_infinite: s.profit_factor_infinite,
    });
    return `
      <div class="paper-card em6b-metric-card em6b-metric-card--tile"><span class="label">Свободно под маржу</span><div class="value em6b-patch-avail">${marginText}</div></div>
      <div class="paper-card em6b-metric-card em6b-metric-card--tile"><span class="label">uPnL открытых</span><div class="value em6b-patch-upnl ${pnlClass(pnlOpen)}">$${num(pnlOpen)}</div></div>
      <div class="paper-card em6b-metric-card em6b-metric-card--tile"><span class="label">Открыто</span><div class="value em6b-patch-open">${openTotal} / ${s.max_open_trades ?? 50}</div></div>
      <div class="paper-card em6b-metric-card em6b-metric-card--tile"><span class="label">Закрыто</span><div class="value em6b-patch-closed" title="В статистике; (+N PnL) — ждут финал с биржи">${formatClosedTradesCount(s.closed_trades ?? s.nb1_closed_trades, s.closed_trades_pending ?? s.nb1_closed_trades_pending)}</div></div>
      <div class="paper-card em6b-metric-card em6b-metric-card--tile"><span class="label">Win rate</span><div class="value em6b-patch-wr">${pct(s.win_rate)}</div></div>
      <div class="paper-card em6b-metric-card em6b-metric-card--tile"><span class="label">Profit factor</span><div class="value em6b-patch-pf">${pf}</div></div>
      <div class="paper-card em6b-metric-card em6b-metric-card--tile"><span class="label">PnL закрытых</span><div class="value em6b-patch-pnl-closed ${pnlClass(pnlClosed)}">$${num(pnlClosed)}</div></div>
      <div class="paper-card em6b-metric-card em6b-metric-card--tile em6b-metric-card--cand-nb1"><span class="label">Претенденты</span><div class="value em6b-patch-cand-nb1">${cand.nb1Count}</div><span class="hint em6b-patch-cand-nb1-hint">${cand.nb1Hint}</span></div>
      <div class="paper-card em6b-metric-card em6b-metric-card--tile em6b-metric-nw"><span class="label">NW · номинал</span><div class="value">top ${s.nw_universe_top ?? 500}</div><span class="hint">$${num(s.notional_usd ?? 500)} · ${s.leverage ?? 10}× · вход ${(s.entry_arrow_try_intervals || [s.entry_arrow_interval || "3", s.entry_arrow_fallback_interval || "5"]).map((iv) => chartTfLabel(String(iv))).join(" → ")}</span></div>`;
  }

  function tripleStochStatusText(s, rows) {
    const n = rows?.length ?? 0;
    const scan = !!s.watch_scan_in_progress;
    if (scan) return `скан top-${s.nw_universe_top ?? 500}…`;
    return n > 0 ? `в блоке ${n} шт` : "в блоке 0 шт";
  }

  function strategyStatsBodyId(line) {
    if (line === "nb2") return "em6b-nv2-stats-body";
    if (line === "nb3") return "em6b-nb3-stats-body";
    return "em6b-nb1-stats-body";
  }

  function strategyStatsMeta(s, line, data) {
    const nb1 = line === "nb1";
    const nb3 = line === "nb3";
    const closedRows = nb1
      ? data?.closed_trades
      : nb3
        ? data?.nb3_closed_trades
        : data?.nb2_closed_trades;
    const openRows = nb1
      ? data?.open_trades
      : nb3
        ? data?.nb3_open_trades
        : data?.nb2_open_trades;
    const closedFromTable =
      Array.isArray(closedRows) && closedRows.length > 0
        ? lineClosedStatsFromRows(closedRows)
        : null;
    const trust = !!data?._financialsTrustSummaryUnreal;
    const openFromTable = lineOpenStatsFromRows(
      openRows,
      nb1 ? s.nb1_unrealised_pnl : nb3 ? s.nb3_unrealised_pnl : s.nb2_unrealised_pnl,
      trust
    );
    const openN = nb1
      ? Number(s.nb1_open_trades ?? openFromTable.n ?? 0)
      : nb3
        ? Number(s.nb3_open_trades ?? openFromTable.n ?? 0)
        : Number(s.nb2_open_trades ?? openFromTable.n ?? 0);
    const closedN = nb1
      ? Number(s.nb1_closed_trades ?? s.closed_trades ?? 0)
      : nb3
        ? Number(s.nb3_closed_trades ?? 0)
        : Number(s.nb2_closed_trades ?? 0);
    const closedPending = nb1
      ? Number(s.nb1_closed_trades_pending ?? s.closed_trades_pending ?? 0)
      : nb3
        ? Number(s.nb3_closed_trades_pending ?? 0)
        : Number(s.nb2_closed_trades_pending ?? 0);
    const upnl = lineUpnlForDisplay(data, line);
    const pnlClosed = nb1
      ? Number(s.nb1_pnl_closed ?? 0)
      : nb3
        ? Number(s.nb3_pnl_closed ?? 0)
        : Number(s.nb2_pnl_closed ?? 0);
    const perf = nb1
      ? s.nb1_performance || {}
      : nb3
        ? s.nb3_performance || {}
        : s.nb2_performance || {};
    const totalPerf = perf.total || {};
    const wr =
      closedFromTable != null ? closedFromTable.winRate : totalPerf.win_rate;
    const pf =
      closedFromTable != null ? closedFromTable.pf : pfText(totalPerf);
    const maxOpen = s.max_open_trades ?? 50;
    const watchCount = nb1
      ? s.watch_count ?? 0
      : nb3
        ? (data?.nb3_candidates?.length ?? 0)
        : s.nb2_queue_count ?? 0;
    const watchCard =
      nb1 || nb3
        ? `<div class="paper-card em6b-metric-card em6b-metric-card--${line}"><span class="label">Watch</span><div class="value em6b-patch-watch-${line}">${watchCount}</div><span class="hint em6b-patch-watch-hint-${line}">${nb1 ? watchScanHintText(s) : "претенденты"}</span></div>`
        : "";
    const metricsCards = `
      ${watchCard}
      <div class="paper-card em6b-metric-card em6b-metric-card--${line}"><span class="label">Открыто</span><div class="value em6b-patch-open-${line}">${openN}</div><span class="hint">лимит общий ${maxOpen}</span></div>
      <div class="paper-card em6b-metric-card em6b-metric-card--${line}"><span class="label">Закрыто</span><div class="value em6b-patch-closed-${line}" title="В статистике; (+N PnL) — ждут финал с биржи">${formatClosedTradesCount(closedN, closedPending)}</div></div>
      <div class="paper-card em6b-metric-card em6b-metric-card--${line}"><span class="label">uPnL</span><div class="value em6b-patch-upnl-${line} ${pnlClass(upnl)}">$${num(upnl)}</div></div>
      <div class="paper-card em6b-metric-card em6b-metric-card--${line}"><span class="label">PnL закрытых</span><div class="value em6b-patch-pnl-closed-${line} ${pnlClass(pnlClosed)}">$${num(pnlClosed)}</div></div>
      <div class="paper-card em6b-metric-card em6b-metric-card--${line}"><span class="label">Win rate</span><div class="value em6b-patch-wr-${line}">${pct(wr)}</div></div>
      <div class="paper-card em6b-metric-card em6b-metric-card--${line}"><span class="label">Profit factor</span><div class="value em6b-patch-pf-${line}">${pf}</div></div>`;
    return {
      perf,
      metricsCards,
      openN,
      closedN,
      closedPending,
      upnl,
      pnlClosed,
      wr,
      pf,
    };
  }

  function buildStrategyStatsHtml(s, line, data) {
    const meta = strategyStatsMeta(s, line, data);
    const perf = meta.perf;
    const tag = line;
    return `
      <div class="em6b-strategy-metrics em6b-strategy-metrics--${tag} paper-cards">${meta.metricsCards}</div>
      <div class="paper-card em6b-perf-wide em6b-perf-wide--${tag}"><span class="label">Доходность ${line.toUpperCase()}</span>
        <div class="em6b-perf-grid">
          <div class="em6b-patch-perf-day-${tag}">${periodCell("day", "День", perf)}</div>
          <div class="em6b-patch-perf-week-${tag}">${periodCell("week", "Неделя", perf)}</div>
          <div class="em6b-patch-perf-month-${tag}">${periodCell("month", "Месяц", perf)}</div>
          <div class="em6b-patch-perf-total-${tag}">${periodCell("total", "Всего", perf)}</div>
        </div>
      </div>
      ${renderExtendedStats(perf)}`;
  }

  function patchStrategyStats(data, line) {
    const el = document.getElementById(strategyStatsBodyId(line));
    if (!el) return false;
    if (el.dataset.built !== "1" && !el.querySelector(`.em6b-patch-upnl-${line}`)) {
      return false;
    }
    if (el.dataset.built !== "1") el.dataset.built = "1";
    const s = data.summary || {};
    syncSummaryUnrealFromOpenRows(data);
    recomputeLivePerformance(s, data);
    const meta = strategyStatsMeta(s, line, data);
    const tag = line;
    const perf = meta.perf;
    const setVal = (sel, text, cls) => {
      const n = el.querySelector(sel);
      if (!n) return;
      if (n.textContent !== text) n.textContent = text;
      if (cls != null && n.classList) {
        const base = n.classList.contains("value") ? "value" : n.className.split(" ")[0];
        n.className = cls ? `${base} ${cls}` : base;
      }
    };
    setVal(`.em6b-patch-open-${tag}`, String(meta.openN), null);
    setVal(
      `.em6b-patch-closed-${tag}`,
      formatClosedTradesCount(meta.closedN, meta.closedPending),
      null
    );
    const upnlDisp = lineUpnlForDisplay(data, line);
    setVal(`.em6b-patch-upnl-${tag}`, `$${num(upnlDisp)}`, pnlClass(upnlDisp));
    setVal(
      `.em6b-patch-pnl-closed-${tag}`,
      `$${num(meta.pnlClosed)}`,
      pnlClass(meta.pnlClosed)
    );
    const wrEl = el.querySelector(`.em6b-patch-wr-${tag}`);
    if (wrEl) {
      const wrText =
        typeof meta.wr === "number" || typeof meta.wr === "string"
          ? pct(meta.wr)
          : pct((perf.total || {}).win_rate);
      if (wrEl.textContent !== wrText) wrEl.textContent = wrText;
    }
    const pfEl = el.querySelector(`.em6b-patch-pf-${tag}`);
    if (pfEl) {
      const pfDisp =
        typeof meta.pf === "string" && meta.pf !== pfText(perf.total || {})
          ? meta.pf
          : pfText(perf.total || {});
      if (pfEl.textContent !== pfDisp) pfEl.textContent = pfDisp;
    }
    if (line === "nb1") {
      setVal(`.em6b-patch-watch-${tag}`, String(s.watch_count ?? 0), null);
      const hint = el.querySelector(`.em6b-patch-watch-hint-${tag}`);
      if (hint) hint.textContent = watchScanHintText(s);
    }
    const periods = [
      ["day", `.em6b-patch-perf-day-${tag}`],
      ["week", `.em6b-patch-perf-week-${tag}`],
      ["month", `.em6b-patch-perf-month-${tag}`],
      ["total", `.em6b-patch-perf-total-${tag}`],
    ];
    for (const [key, sel] of periods) {
      const box = el.querySelector(sel);
      const p = perf[key] || {};
      if (!box) continue;
      const pnlEl = box.querySelector(".em6b-perf-pnl");
      const pctEl = box.querySelector(".em6b-perf-pct");
      const usd = Number(p.pnl_usd ?? 0);
      if (pnlEl) {
        pnlEl.textContent = `${usd >= 0 ? "+" : ""}$${num(usd)}`;
        pnlEl.className = `em6b-perf-pnl ${pnlClass(usd)}`;
      }
      if (pctEl) {
        pctEl.textContent = pct(p.return_pct);
        pctEl.className = `em6b-perf-pct ${pnlClass(p.return_pct)}`;
      }
    }
    patchExtendedStatsTable(el, perf);
    return true;
  }

  function strategyStatsLayoutReady(line) {
    const el = document.getElementById(strategyStatsBodyId(line));
    return !!(el && el.dataset.built === "1");
  }

  function patchLiveStrategyStatsAll(data) {
    if (!data?.summary) return;
    patchLineUpnlCards(data);
    patchStrategyStats(data, "nb1");
  }

  function summaryLayoutReady() {
    const sum = document.getElementById("em6b-summary");
    const stats = document.getElementById("em6b-stats-body");
    if (!sum || !stats || sum.dataset.built !== "1" || stats.dataset.built !== "1") {
      return false;
    }
    return (
      !!sum.querySelector(".em6b-patch-equity") &&
      !!sum.querySelector(".em6b-metrics-band") &&
      !!stats.querySelector(".em6b-patch-perf-day") &&
      !!stats.querySelector(".em6b-extended-stats")
    );
  }

  function patchSummaryValues(data) {
    const s = data.summary || {};
    const el = document.getElementById("em6b-summary");
    const statsEl = document.getElementById("em6b-stats-body");
    if (!el || !statsEl || !summaryLayoutReady()) return false;
    const pnlClosed = Number(s.total_pnl_closed ?? 0);
    const setVal = (sel, text, cls) => {
      const n = el.querySelector(sel);
      if (!n) return;
      if (n.textContent !== text) n.textContent = text;
      if (cls != null) n.className = cls ? `value ${cls}` : "value";
    };
    setVal(
      ".em6b-patch-avail",
      Number(s.wallet_available ?? 0) > 0 ? `$${num(s.wallet_available)}` : "—",
      null
    );
    setVal(".em6b-patch-pnl-closed", `$${num(pnlClosed)}`, pnlClass(pnlClosed));
    setVal(
      ".em6b-patch-pf",
      pfText({
        profit_factor: s.profit_factor,
        profit_factor_infinite: s.profit_factor_infinite,
      }),
      null
    );
    const cand = generalCandidateStats(data);
    setVal(".em6b-patch-cand-nb1", String(cand.nb1Count), null);
    const candHint1 = el.querySelector(".em6b-patch-cand-nb1-hint");
    if (candHint1 && candHint1.textContent !== cand.nb1Hint) {
      candHint1.textContent = cand.nb1Hint;
    }
    setVal(".em6b-patch-open", `${s.open_trades ?? 0} / ${s.max_open_trades ?? 50}`, null);
    setVal(
      ".em6b-patch-closed",
      formatClosedTradesCount(
        s.closed_trades ?? s.nb1_closed_trades,
        s.closed_trades_pending ?? s.nb1_closed_trades_pending
      ),
      null
    );
    setVal(".em6b-patch-wr", pct(s.win_rate), null);
    return true;
  }

  function patchExtendedStatsTable(root, perf) {
    if (!root) return;
    const keys = ["day", "week", "month", "total"];
    for (const key of keys) {
      const row = root.querySelector(`tr[data-perf-row="${key}"]`);
      const p = (perf && perf[key]) || {};
      if (!row) continue;
      const usd = Number(p.pnl_usd ?? 0);
      const cells = row.querySelectorAll("td");
      if (cells.length >= 6) {
        cells[1].textContent = `${usd >= 0 ? "+" : ""}$${num(usd)}`;
        cells[1].className = pnlClass(usd);
        cells[2].textContent = pct(p.return_pct);
        cells[2].className = pnlClass(p.return_pct);
        cells[3].textContent = pfText(p);
        cells[4].textContent = pct(p.win_rate);
        cells[5].textContent = `${p.closed_trades ?? "—"}`;
      }
    }
  }

  function renderSummary(data) {
    const s = data.summary || {};
    const el = document.getElementById("em6b-summary");
    const statsEl = document.getElementById("em6b-stats-body");
    if (!el || !statsEl) return;
    if (
      s.nb3_enabled !== false &&
      el.dataset.built === "1" &&
      !el.querySelector(".em6b-patch-cand-nb3")
    ) {
      el.dataset.built = "0";
    }
    if (patchSummaryValues(data)) {
      reconcileSummaryFinancials(data);
      const statsEl = document.getElementById("em6b-stats-body");
      if (statsEl && statsEl.dataset.built === "1") {
        patchPerfBlocks(data.summary || {}, statsEl);
      }
      patchLiveStrategyStatsAll(data);
      return;
    }
    const pnlClosed = Number(s.total_pnl_closed ?? 0);
    const pnlOpen = Number(s.total_unrealised_pnl || 0);
    const statsSrc =
      s.closed_stats_source === "bybit"
        ? "закрытые: Bybit PnL"
        : s.closed_stats_source === "journal_bybit"
          ? "закрытые: журнал + Bybit PnL"
          : s.closed_stats_source === "journal"
            ? "закрытые: журнал NW"
            : "закрытые: нет данных API";
    const src =
      s.data_source === "bybit" || s.data_source === "bybit_wallet"
        ? `Bybit Demo · ${statsSrc}`
        : "локальный журнал";
    const walletUsdt = Number(s.wallet_usdt ?? 0);
    const equity = liveEquityFromSummary(s);
    const balText = equity > 0 ? `$${num(equity)}` : "—";
    const walletHint =
      walletUsdt > 0
        ? `кошелёк $${num(walletUsdt)} · uPnL <span class="${pnlClass(pnlOpen)}">${
            pnlOpen >= 0 ? "+" : ""
          }$${num(pnlOpen)}</span>`
        : "";
    const marginAvail = Number(s.wallet_available ?? 0);
    const marginText = marginAvail > 0 ? `$${num(marginAvail)}` : "—";
    const perf = s.performance || {};
    const metricsCards = buildGeneralMetricsCards(data);
    el.innerHTML = `
      <div class="em6b-balance-band">
        <div class="paper-card em6b-balance-main"><span class="label">Баланс USDT (equity)</span><div class="value em6b-patch-equity ${equityDayHighlightClass(s)}">${balText}</div><span class="hint em6b-balance-hint">${walletHint ? `${walletHint} · ` : ""}${src || " "}</span></div>
      </div>
      <div class="em6b-metrics-band paper-cards">${metricsCards}</div>
    `;
    statsEl.innerHTML = `
      <div class="paper-card em6b-perf-wide"><span class="label">Доходность (UTC+3, МСК)</span>
        <div class="em6b-perf-grid">
          <div class="em6b-patch-perf-day">${periodCell("day", "День", perf)}</div>
          <div class="em6b-patch-perf-week">${periodCell("week", "Неделя", perf)}</div>
          <div class="em6b-patch-perf-month">${periodCell("month", "Месяц", perf)}</div>
          <div class="em6b-patch-perf-total">${periodCell("total", "Всего", perf)}</div>
        </div>
        <span class="hint">День/неделя/месяц — реализ. + текущий uPnL; «Всего» — сессия (equity − baseline после сброса)</span>
      </div>
      ${renderExtendedStats(perf)}
    `;
    const nb1Stats = document.getElementById("em6b-nb1-stats-body");
    if (nb1Stats) {
      nb1Stats.innerHTML = buildStrategyStatsHtml(s, "nb1", data);
      nb1Stats.dataset.built = "1";
    }
    el.dataset.built = "1";
    statsEl.dataset.built = "1";
  }

  function fmtStopRule(r) {
    const raw = r.stop_hint || "";
    if (raw) {
      const cls =
        /^Трейл/.test(raw)
          ? "em6b-stop-trail"
          : /^Безубыток/.test(raw)
            ? "em6b-stop-be"
            : /^Вход/.test(raw)
              ? "em6b-stop-hard"
              : "";
      const onExchange = Number(r.trailing_stop || 0) > 0;
      const mark = onExchange ? " ✓" : "";
      const warnCls = /Нет трейла/.test(raw) ? " em6b-stop-missing" : "";
      if (cls) return `<span class="${cls}${warnCls}">${raw}</span>${mark}`;
      return `${raw}${mark}`;
    }
    const maxR = Number(r.max_roe || 0);
    const trail = Number(r.trailing_stop || 0);
    if (trail > 0) {
      const g = Number(r.trail_roe_exchange || r.trail_roe_pct || 0);
      return `<span class="em6b-stop-trail">Трейл ${g > 0 ? g.toFixed(0) : "?"}%</span> ✓`;
    }
    if (maxR >= 50) {
      return `<span class="em6b-stop-missing">Нет трейла на бирже (нужен 20%)</span>`;
    }
    if (maxR >= 30) return `<span class="em6b-stop-be">Безубыток +10%</span>`;
    return `<span class="em6b-stop-hard">Вход −60%</span>`;
  }

  function fmtStop(r) {
    const el = document.createElement("div");
    el.innerHTML = fmtStopRule(r);
    return el.textContent || "—";
  }

  function rowOpen(r) {
    const upnl = r.unrealised_pnl;
    const roe = r.roe_pct;
    const rowCls = r.side === "long" ? "em6b-row-long" : "em6b-row-short";
    return `<tr class="em6b-open-row ${rowCls}" data-symbol="${r.symbol}" data-row-kind="open">
      <td><strong>${r.symbol}</strong></td>
      <td>${sideLabel(r.side)}</td>
      <td>${fmtEntryPrice(r.entry_price)}</td>
      <td>${fmtEntryPrice(r.mark_price)}</td>
      <td class="${pnlClass(upnl)}">$${num(upnl)}</td>
      <td class="${pnlClass(roe)}">${pct(roe)}</td>
      <td class="em6b-stop-stage">${fmtStopRule(r)}</td>
      <td>${fmtPeakPnl(r.margin, excursionRoeForRow(r).peak)}</td>
      <td>${fmtPeakPnl(r.margin, excursionRoeForRow(r).trough)}</td>
      <td>$${num(r.notional_usd)}</td>
      <td>${num(r.margin)}</td>
      <td class="paper-time">${ts(openPositionEventMs(r))}</td>
    </tr>`;
  }

  function fmtExitReason(code) {
    const raw = String(code || "")
      .trim()
      .replace(/_await_exchange$/, "");
    if (!raw) return "—";
    const labels = {
      trailing_stop: "трейл ROE",
      be_plus_sl: "BE+ SL",
      be_plus_tp: "BE+ TP",
      initial_stop: "нач. SL",
      stoch_trail: "стох-трейл",
      nw_flip: "разворот NW",
      exchange: "биржа",
      exchange_flat: "нет позиции",
      orphan_recovered: "синх. биржа",
      manual: "вручную",
    };
    for (const [key, label] of Object.entries(labels)) {
      if (raw === key || raw.startsWith(key)) return label;
    }
    return raw;
  }

  function closedTradeDataSource(r, pending) {
    if (pending) return "ждём PnL";
    if (r.source === "bybit") return "биржа";
    if (r.source === "journal") return "журнал";
    return "—";
  }

  function rowClosed(r) {
    const pending =
      r.pnl_usd == null ||
      String(r.exit_reason || "").endsWith("_await_exchange");
    const pnl = pending ? null : Number(r.pnl_usd);
    const roe = pending ? null : r.roe_pct;
    const cls = pending ? "" : pnlClass(pnl);
    const rowCls = r.side === "long" ? "em6b-row-long" : "em6b-row-short";
    const exitLbl = pending ? "—" : fmtExitReason(r.exit_reason);
    const src = closedTradeDataSource(r, pending);
    return `<tr class="${rowCls} em6b-closed-row ${cls}" data-symbol="${r.symbol}" data-closed-id="${closedRowKey(r)}" data-row-kind="closed">
      <td><strong>${r.symbol}</strong></td>
      <td>${sideLabel(r.side)}</td>
      <td>${num(r.entry_price)}</td>
      <td>${num(r.exit_price)}</td>
      <td class="${cls}"><strong>${pending ? "—" : `$${num(pnl)}`}</strong></td>
      <td class="${pnlClass(roe)}">${pending ? "—" : pct(roe)}</td>
      <td>${pending ? "—" : fmtPeakPnl(r.margin, excursionRoeForRow(r).peak)}</td>
      <td>${pending ? "—" : fmtPeakPnl(r.margin, excursionRoeForRow(r).trough)}</td>
      <td class="em6b-closed-exit-reason" title="${String(r.exit_reason || "").replace(/"/g, "&quot;")}">${exitLbl}</td>
      <td>${src}</td>
      <td class="paper-time">${ts(closedPositionOpenedMs(r))}</td>
      <td class="paper-time">${ts(r.closed_at)}</td>
    </tr>`;
  }

  function rowCand(c) {
    const arrow =
      c.side === "long" ? "▲" : c.side === "short" ? "▼" : c.cross || "—";
    const phase =
      c.phase === "stoch_watch"
        ? `стох %D M15 · ждём NW ${entryArrowTfLabel()}`
        : c.phase === "nw_pending" || c.pending
          ? `формируется ${entryArrowTfLabel()}`
          : c.phase || "—";
    const htfOk =
      c.htf_ok === true || c.entry_json?.htf_ok === true || c.entry_json?.htf_would_ok === true;
    const htfIv =
      c.htf_interval || c.entry_json?.htf_interval || "60";
    const htfName = htfIv === "240" ? "4h" : htfIv === "60" ? "1h" : `${htfIv}m`;
    const htfLbl = htfOk ? `${htfName} ✓` : `${htfName} —`;
    const sd =
      c.stoch_d != null
        ? c.stoch_d
        : c.entry_json?.stoch_d != null
          ? c.entry_json.stoch_d
          : c.stoch_k != null
            ? c.stoch_k
            : c.entry_json?.stoch_k;
    const stochLbl = sd != null ? `D ${Number(sd).toFixed(1)}` : "—";
    return `<tr class="em6b-cand-row" data-symbol="${c.symbol}" data-row-kind="cand">
      <td><strong>${c.symbol}</strong></td>
      <td>${sideLabel(c.side)}</td>
      <td>${arrow}</td>
      <td>${stochLbl}</td>
      <td>${num(c.close)}</td>
      <td>${phase} · ${htfLbl}</td>
      <td>${c.signal_bar_ts ? ts(c.signal_bar_ts) : "—"}</td>
    </tr>`;
  }

  let lastWatchScanActive = false;
  const candSymbolsOnPage = new Set();

  function candGridListItem(c) {
    const arrow = c.side === "long" ? "▲" : "▼";
    const ej = typeof c?.entry_json === "object" ? c.entry_json || {} : {};
    const move = ej.price_move_pct;
    const slope = ej.m30_ema200_slope_pct ?? ej.h1_ema200_slope_pct;
    let st = "";
    const nwc = ej.nw_cross_count;
    const nwChop =
      nwc != null && nwc !== "" ? ` · NW×${Number(nwc)}` : "";
    const openPos = ej.open_position_side;
    if (openPos) st += ` · поз. ${openPos}`;
    if (
      ej.m30_ema20 != null ||
      ej.m30_ema20_veto_pass === false ||
      ej.m30_ema20_veto_blocked
    ) {
      const vetoOk =
        ej.m30_ema20_veto_pass !== false && !ej.m30_ema20_veto_blocked;
      const dist =
        ej.m30_dist_ema20_pct != null && ej.m30_dist_ema20_pct !== ""
          ? ` ${Number(ej.m30_dist_ema20_pct).toFixed(2)}%`
          : "";
      st += ` · M30 EMA20 ${vetoOk ? "OK" : "VETO"}${dist}`;
    }
    if (move != null && move !== "") {
      const h = ej.price_move_lookback_hours ?? 6;
      st = ` · цена ${h}h Δ ${Number(move).toFixed(2)}%${nwChop}${st}`;
    } else if (slope != null && slope !== "") {
      const tf = ej.m30_ema200_slope_pct != null ? "M30" : "H1";
      st = ` · ${tf} EMA200 Δ ${Number(slope).toFixed(2)}%`;
    } else if (
      ej.watch_mode === "h1_ema200_panel" ||
      ej.watch_mode === "h1_ema200_slope5" ||
      ej.watch_mode === "m30_ema200_priority"
    ) {
      const sl = ej.h1_ema200_slope5_pct ?? ej.m30_ema200_slope_3b_pct;
      const dist = ej.h1_dist_ema200_pct ?? ej.m30_dist_ema200_pct;
      const bars = ej.h1_ema200_slope_bars ?? 5;
      const rg = ej.h1_panel_regime_bars ?? ej.h1_reclaim_regime_bars;
      const hx =
        ej.h1_panel_ms_since_cross != null
          ? Math.round(Number(ej.h1_panel_ms_since_cross) / 3600000)
          : null;
      const sls =
        sl != null && sl !== "" ? ` Δ${Number(sl).toFixed(2)}%/${bars}h` : "";
      const ds =
        dist != null && dist !== ""
          ? ` · цена ${Number(dist).toFixed(2)}% vs EMA200`
          : "";
      const rs =
        rg != null && hx != null
          ? ` · 3d×${rg} · пробой ${hx}h`
          : "";
      st += ` · EMA200 1h${sls}${ds}${rs}`;
    } else if (ej.watch_mode === "m15_volume_stair" && ej.vol_stair_bars) {
      const step = ej.vol_stair_step_pct != null ? ej.vol_stair_step_pct : 10;
      const ratio = ej.vol_stair_vol_ratio != null ? ` ×${Number(ej.vol_stair_vol_ratio).toFixed(2)}` : "";
      st = ` · ${ej.vol_stair_bars}×M15 vol +${Number(step).toFixed(0)}%${ratio}`;
    } else if (ej.watch_mode === "h1_ema200_reclaim") {
      const h = ej.h1_reclaim_ms_since_cross != null ? Math.round(Number(ej.h1_reclaim_ms_since_cross) / 3600000) : "—";
      const bars = ej.h1_reclaim_regime_bars != null ? ej.h1_reclaim_regime_bars : "—";
      st = ` · 14d×${bars} · пробой ${h}h назад · 3×H1`;
    } else if (ej.watch_mode === "m15_amplitude" && ej.amp_ratio != null) {
      const bc = ej.amp_body_mean_cur_pct != null ? Number(ej.amp_body_mean_cur_pct).toFixed(2) : "—";
      const br =
        ej.amp_body_ratio != null ? `×${Number(ej.amp_body_ratio).toFixed(2)}` : "—";
      const vr = ej.amp_vol_ratio != null ? `×${Number(ej.amp_vol_ratio).toFixed(2)}` : "—";
      const tag = ej.amp_regime === "contract" ? "суж." : "расш.";
      const mh = ej.amp_move_lookback_hours ?? ej.price_move_lookback_hours ?? 10;
      const mv = ej.amp_move_pct != null ? Number(ej.amp_move_pct).toFixed(1) : ej.price_move_pct != null ? Number(ej.price_move_pct).toFixed(1) : "—";
      st = ` · ${tag} ×${Number(ej.amp_ratio).toFixed(2)} · ${mh}h Δ ${mv}% · тело ${bc}% ${br} · vol ${vr}`;
    } else {
      const d30 = c.stoch_d_m30 ?? ej.stoch_d_m30 ?? candStochD(c);
      if (d30 != null) st = ` · M30 D ${Number(d30).toFixed(1)}`;
    }
    const sub = `${arrow} ${c.side}${st} · close ${num(c.close)} · ${c.pending ? "форм." : "—"}`;
    return `<li class="em6b-cand-pick" data-symbol="${c.symbol}"><strong>${c.symbol}</strong> ${sub}</li>`;
  }

  function mtfStochListItem(c, { include4h } = {}) {
    const ej = typeof c?.entry_json === "object" ? c.entry_json || {} : {};
    const d15 = c.stoch_d_m15 ?? ej.stoch_d_m15;
    const d30 = c.stoch_d_m30 ?? ej.stoch_d_m30;
    const d60 = c.stoch_d_60 ?? ej.stoch_d_60;
    const d240 = c.stoch_d_240 ?? ej.stoch_d_240;
    const fmt = (v) => (v == null || v === "" ? "—" : Number(v).toFixed(1));
    let sub = `D M15 ${fmt(d15)} · M30 ${fmt(d30)} · 1h ${fmt(d60)}`;
    if (include4h) sub += ` · 4h ${fmt(d240)}`;
    const sym = String(c.symbol || "").replace(/"/g, "");
    return `<li class="em6b-cand-pick" role="button" tabindex="0" data-symbol="${sym}"><strong>${c.symbol}</strong> <span class="hint">${sub}</span></li>`;
  }

  function tripleStochListItem(c) {
    return mtfStochListItem(c, { include4h: false });
  }

  function quadStochListItem(c) {
    return mtfStochListItem(c, { include4h: true });
  }

  function mtfCandSignature(c, include4h) {
    const ej = typeof c?.entry_json === "object" ? c.entry_json || {} : {};
    const d15 = c.stoch_d_m15 ?? ej.stoch_d_m15;
    const d30 = c.stoch_d_m30 ?? ej.stoch_d_m30;
    const d60 = c.stoch_d_60 ?? ej.stoch_d_60;
    const d240 = c.stoch_d_240 ?? ej.stoch_d_240;
    const tier = c.nb2_tier != null ? `t${c.nb2_tier}:` : "";
    let s = `${tier}${c.symbol}:${c.side}:${d15}:${d30}:${d60}`;
    if (include4h) s += `:${d240}`;
    return s;
  }

  function nv2StatusText(s) {
    const scan = !!s.nb2_entry_scan_in_progress;
    const iv = String(s.nb2_entry_arrow_interval || "30");
    const q = Number(s.nb2_queue_count ?? 0);
    if (s.nb2_enabled === false) return "НВ2 выключен";
    if (scan) return `скан пробоя NW M${iv} · претендентов ${q}`;
    return q > 0
      ? `претендентов ${q} · ждём пробой NW M${iv}`
      : "нет претендентов EMA200 4h";
  }

  function renderNv2Section(data) {
    const panel = document.querySelector(".em6b-strategy-nv2");
    const enabled = data.summary?.nb2_enabled !== false;
    if (panel) panel.hidden = !enabled;
    const status = document.getElementById("em6b-nv2-status");
    const text = nv2StatusText(data.summary || {});
    if (status && status.textContent !== text) status.textContent = text;
    const nv2Stats = document.getElementById("em6b-nv2-stats-body");
    if (nv2Stats && enabled) {
      const html = buildStrategyStatsHtml(data.summary || {}, "nb2", data);
      if (nv2Stats.innerHTML !== html) nv2Stats.innerHTML = html;
    }
  }

  function nb2ListItem(c) {
    const arrow = c.side === "long" ? "▲" : "▼";
    const tier = Number(c.nb2_tier) === 4 ? "4TF" : "3TF";
    const ej = typeof c?.entry_json === "object" ? c.entry_json || {} : {};
    const d15 = c.stoch_d_m15 ?? ej.stoch_d_m15;
    const d30 = c.stoch_d_m30 ?? ej.stoch_d_m30;
    const d60 = c.stoch_d_60 ?? ej.stoch_d_60;
    const d240 = c.stoch_d_240 ?? ej.stoch_d_240;
    let stochHint = "";
    if (d15 != null && d30 != null && d60 != null) {
      stochHint = ` · D ${Number(d15).toFixed(0)}/${Number(d30).toFixed(0)}/${Number(d60).toFixed(0)}`;
      if (tier === "4TF" && d240 != null) {
        stochHint += `/${Number(d240).toFixed(0)}`;
      }
    }
    const sub = `${tier} ${arrow} ${c.side}${stochHint} · close ${num(c.close)} · ждём M${c.nb2_entry_arrow_interval || "15"} NW`;
    const sym = String(c.symbol || "").replace(/"/g, "");
    return `<li class="em6b-cand-pick" role="button" tabindex="0" data-symbol="${sym}"><strong>${c.symbol}</strong> <span class="hint">${sub}</span></li>`;
  }

  function mtfPanelsSignature(panels, include4h) {
    return (panels || [])
      .map(
        (col) =>
          `${col.label}#${(col.candidates || [])
            .map((c) => mtfCandSignature(c, include4h))
            .join(",")}`
      )
      .join("||");
  }

  function mtfPanelHtml(col, itemFn) {
    return `<div class="em6b-cand-pane" data-mtf-panel>
        <h4><span class="em6b-pane-label">${col.label}</span> <span class="hint">(${col.candidates.length})</span></h4>
        <div class="em6b-cand-col-scroll" tabindex="0">
          <ul>${(col.candidates || []).map((c) => itemFn(c)).join("") ||
            '<li class="quiet em6b-pane-empty">—</li>'}</ul>
        </div>
      </div>`;
  }

  function patchMtfStochGrid(grid, panels, itemFn, include4h) {
    if (!grid) return;
    let panelEls = grid.querySelectorAll("[data-mtf-panel]");
    if (!panelEls.length) {
      grid.innerHTML = panels.map((col) => mtfPanelHtml(col, itemFn)).join("");
      return;
    }
    while (panelEls.length < panels.length) {
      const col = panels[panelEls.length];
      grid.insertAdjacentHTML("beforeend", mtfPanelHtml(col, itemFn));
      panelEls = grid.querySelectorAll("[data-mtf-panel]");
    }
    panelEls = grid.querySelectorAll("[data-mtf-panel]");
    panels.forEach((col, idx) => {
      const panel = panelEls[idx];
      if (!panel) return;
      const labelEl = panel.querySelector("h4 .em6b-pane-label");
      if (labelEl && labelEl.textContent !== col.label) {
        labelEl.textContent = col.label;
      }
      const countEl = panel.querySelector("h4 .hint");
      if (countEl) {
        const hint = `(${col.candidates.length})`;
        if (countEl.textContent !== hint) countEl.textContent = hint;
      }
      const scroll = panel.querySelector(".em6b-cand-col-scroll");
      const ul = scroll?.querySelector("ul");
      if (!ul) return;
      const sig = (col.candidates || [])
        .map((c) => mtfCandSignature(c, include4h))
        .join("|");
      if (ul.dataset.sig === sig) return;
      const st = scroll.scrollTop;
      ul.dataset.sig = sig;
      ul.innerHTML =
        (col.candidates || []).map((c) => itemFn(c)).join("") ||
        '<li class="quiet em6b-pane-empty">—</li>';
      scroll.scrollTop = st;
    });
  }

  function ensureOppositeCandGridPanels() {
    const grid = document.getElementById("em6b-opposite-candidates-grid");
    if (!grid || grid.querySelector("[data-cand-panel]")) return;
    patchCandGridPanels(
      [
        { label: "поз. LONG · претенд. SHORT", candidates: [] },
        { label: "поз. SHORT · претенд. LONG", candidates: [] },
      ],
      grid
    );
  }

  function initEm6BoardShells() {
    ensureCandGridFourPanels();
    ensureOppositeCandGridPanels();
  }

  function renderMtfStochPanels(gridId, titleId, statusId, data, opts) {
    const grid = document.getElementById(gridId);
    const title = document.getElementById(titleId);
    const status = document.getElementById(statusId);
    if (!grid) return;
    const cols = data[opts.columnsKey] || [];
    const rows = data[opts.candidatesKey] || [];
    const s = data.summary || {};
    if (title && title.textContent !== opts.titleText) {
      title.textContent = opts.titleText;
    }
    const statusFn = opts.statusText || tripleStochStatusText;
    const statusText = statusFn(s, rows);
    if (status && status.textContent !== statusText) status.textContent = statusText;
    const panels =
      cols.length >= 2
        ? cols.map((col) => ({
            label: col.label,
            candidates: sortCandidatesByStoch(col.candidates || []),
          }))
        : opts.defaultPanels;
    const itemFn = opts.listItem;
    const include4h = !!opts.include4h;
    const sig = mtfPanelsSignature(panels, include4h);
    if (grid.dataset.mtfSig === sig) return;
    grid.dataset.mtfSig = sig;
    patchMtfStochGrid(grid, panels, itemFn, include4h);
  }

  function renderTripleStochPanels(data) {
    renderMtfStochPanels(
      "em6b-triple-stoch-grid",
      "em6b-triple-title",
      "em6b-triple-status",
      data,
      {
        titleText: "Претенденты · стох M15 + M30 + 1h",
        columnsKey: "triple_stoch_columns",
        candidatesKey: "triple_stoch_candidates",
        listItem: tripleStochListItem,
        include4h: false,
        defaultPanels: [
          { label: "3TF ▲ long", candidates: [] },
          { label: "3TF ▼ short", candidates: [] },
        ],
      }
    );
  }

  function renderNb2Panels(data) {
    const panel = document.querySelector(".em6b-strategy-nb2");
    const enabled = data.summary?.nb2_enabled !== false;
    if (panel) panel.hidden = !enabled;
    if (!enabled) return;
    const nb2Iv = String(data.summary?.nb2_entry_arrow_interval || "15");
    renderMtfStochPanels(
      "em6b-nb2-grid",
      "em6b-nb2-title",
      "em6b-nb2-status",
      data,
      {
        titleText: `NB2 · стох 3TF / 4TF · вход NW M${nb2Iv}`,
        columnsKey: "nb2_columns",
        candidatesKey: "nb2_candidates",
        listItem: nb2ListItem,
        include4h: true,
        statusText: nb2StatusText,
        defaultPanels: [
          { label: "3TF ▲ long", candidates: [] },
          { label: "3TF ▼ short", candidates: [] },
          { label: "4TF ▲ long", candidates: [] },
          { label: "4TF ▼ short", candidates: [] },
        ],
      }
    );
  }

  function renderQuadStochPanels(data) {
    renderMtfStochPanels(
      "em6b-quad-stoch-grid",
      "em6b-quad-title",
      "em6b-quad-status",
      data,
      {
        titleText: "Претенденты · стох M15 + M30 + 1h + 4h",
        columnsKey: "quad_stoch_columns",
        candidatesKey: "quad_stoch_candidates",
        listItem: quadStochListItem,
        include4h: true,
        defaultPanels: [
          { label: "4TF ▲ long", candidates: [] },
          { label: "4TF ▼ short", candidates: [] },
        ],
      }
    );
  }

  function ensureCandTableSkeleton(table) {
    if (table.querySelector("thead")) return;
    table.innerHTML = `<thead><tr>
      <th>Symbol</th><th>Сторона</th><th>Стрелка</th><th>Стох %D</th>
      <th>Close M15</th><th>Фаза</th><th>Бар NW</th></tr></thead><tbody></tbody>`;
  }

  function renderCandidatesFull(grid, cands, cols, symSet) {
    if (!grid) return;
    for (const c of cands) symSet.add(c.symbol);
    const panels = buildFourCandPanels(cols, cands);
    const sig = candPanelsSignature(panels);
    if (grid.dataset.candSig !== sig) {
      grid.dataset.candSig = sig;
      patchCandGridPanels(panels, grid);
    }
  }

  function appendCandidatesIncremental(cands) {
    const grid = document.getElementById("em6b-candidates-grid");
    const table = document.getElementById("em6b-candidates");
    const fresh = cands.filter((c) => c.symbol && !candSymbolsOnPage.has(c.symbol));
    if (!fresh.length) return;
    fresh.forEach((c) => candSymbolsOnPage.add(c.symbol));
    if (table) {
      ensureCandTableSkeleton(table);
      const tbody = table.querySelector("tbody");
      if (tbody) {
        const empty = tbody.querySelector("td[colspan]");
        if (empty) empty.parentElement.remove();
        tbody.insertAdjacentHTML("beforeend", fresh.map((c) => rowCand(c)).join(""));
      }
    }
    if (grid) {
      ensureCandGridFourPanels();
      const panels = grid.querySelectorAll("[data-cand-panel]");
      for (const c of fresh) {
        const idx = candPanelIndex(c, c.stretch_column || "");
        const panel = panels[idx];
        if (!panel) continue;
        const scroll = panel.querySelector(".em6b-cand-col-scroll");
        const ul = scroll?.querySelector("ul");
        if (!ul) continue;
        const empty = ul.querySelector("li.quiet");
        if (empty) empty.remove();
        ul.insertAdjacentHTML("beforeend", candGridListItem(c));
        const countEl = panel.querySelector("h4 .hint");
        if (countEl) {
          const n = ul.querySelectorAll("li:not(.quiet)").length;
          countEl.textContent = `(${n})`;
        }
      }
    }
  }

  function renderH1Ema200ReclaimLong(data) {
    const grid = document.getElementById("em6b-h1-reclaim-long-grid");
    const status = document.getElementById("em6b-h1-reclaim-long-status");
    if (!grid) return;
    const cols = (data.h1_ema200_reclaim_long_candidate_columns || []).map((col) => ({
      ...col,
      candidates: col.candidates || [],
    }));
    const n = (data.h1_ema200_reclaim_long_candidates || []).length;
    const txt = n > 0 ? `LONG reclaim: ${n} символов` : "Нет монет с закреплением выше EMA200 H1";
    if (status && status.textContent !== txt) status.textContent = txt;
    const panels =
      cols.length >= 1
        ? cols
        : [{ label: "EMA200 H1 ↑ · только LONG", candidates: [] }];
    patchCandGridPanels(panels, grid);
    bindChartClicks();
  }

  function renderH1Ema200ReclaimShort(data) {
    const grid = document.getElementById("em6b-h1-reclaim-short-grid");
    const status = document.getElementById("em6b-h1-reclaim-short-status");
    if (!grid) return;
    const cols = (data.h1_ema200_reclaim_short_candidate_columns || []).map((col) => ({
      ...col,
      candidates: col.candidates || [],
    }));
    const n = (data.h1_ema200_reclaim_short_candidates || []).length;
    const txt = n > 0 ? `SHORT reclaim: ${n} символов` : "Нет монет с закреплением ниже EMA200 H1";
    if (status && status.textContent !== txt) status.textContent = txt;
    const panels =
      cols.length >= 1
        ? cols
        : [{ label: "EMA200 H1 ↓ · только SHORT", candidates: [] }];
    patchCandGridPanels(panels, grid);
    bindChartClicks();
  }

  function renderM30Ema200PriorityGrid(data, opts) {
    const grid = document.getElementById(opts.gridId);
    const status = document.getElementById(opts.statusId);
    if (!grid) return;
    const cols = filterH1Ema200PanelColumns(
      (data[opts.colsKey] || []).map((col) => ({
        ...col,
        candidates: col.candidates || [],
      })),
    );
    const n = filterH1Ema200PanelRows(data[opts.listKey] || []).length;
    const txt = n > 0 ? opts.foundLabel(n) : opts.emptyLabel;
    if (status && status.textContent !== txt) status.textContent = txt;
    const panels =
      cols.length >= 1
        ? cols
        : [{ label: opts.fallbackLabel, candidates: [] }];
    patchCandGridPanels(panels, grid);
    bindChartClicks();
  }

  function renderM30Ema200PriorityShort(data) {
    renderM30Ema200PriorityGrid(data, {
      gridId: "em6b-m30-ema200-priority-short-grid",
      statusId: "em6b-m30-ema200-priority-short-status",
      colsKey: "m30_ema200_priority_short_candidate_columns",
      listKey: "m30_ema200_priority_short_candidates",
      fallbackLabel: "EMA200 H4 ↓",
      foundLabel: (n) => `EMA200 H4 short-панель: ${n} символов`,
      emptyLabel: "Нет short: пробой цены ниже EMA200 4h за 24ч + EMA50/100",
    });
  }

  function renderM30Ema200PriorityLong(data) {
    renderM30Ema200PriorityGrid(data, {
      gridId: "em6b-m30-ema200-priority-long-grid",
      statusId: "em6b-m30-ema200-priority-long-status",
      colsKey: "m30_ema200_priority_long_candidate_columns",
      listKey: "m30_ema200_priority_long_candidates",
      fallbackLabel: "EMA200 H4 ↑",
      foundLabel: (n) => `EMA200 H4 long-панель: ${n} символов`,
      emptyLabel: "Нет long: пробой цены выше EMA200 4h за 24ч + EMA50/100",
    });
  }

  function renderVolumeStairCandidates(data) {
    const grid = document.getElementById("em6b-volume-stair-candidates-grid");
    const status = document.getElementById("em6b-volume-stair-cand-status");
    if (!grid) return;
    const cols = (data.volume_stair_candidate_columns || []).map((col) => ({
      ...col,
      candidates: col.candidates || [],
    }));
    const n = (data.volume_stair_candidates || []).length;
    const txt =
      n > 0
        ? `Объём M15: ${n} символов`
        : "Нет цепочек ≥4 свечей с ростом объёма +10%";
    if (status && status.textContent !== txt) status.textContent = txt;
    const panels =
      cols.length >= 2
        ? cols
        : [
            { label: "VOL ▲ long", candidates: [] },
            { label: "VOL ▼ short", candidates: [] },
          ];
    patchCandGridPanels(panels, grid);
    bindChartClicks();
  }

  function renderAmplitudeExpandCandidates(data) {
    const grid = document.getElementById("em6b-amp-expand-grid");
    const status = document.getElementById("em6b-amp-expand-status");
    if (!grid) return;
    const cols = (data.amplitude_expand_candidate_columns || []).map((col) => ({
      ...col,
      candidates: col.candidates || [],
    }));
    const n = (data.amplitude_expand_candidates || []).length;
    const txt =
      n > 0
        ? `Расширение: ${n} символов (тело+vol ×1.25 и движение ≥15%/10h)`
        : "Нет пар с расширением тела+vol и движением ≥15% за 10h";
    if (status && status.textContent !== txt) status.textContent = txt;
    const panels =
      cols.length >= 2
        ? cols
        : [
            { label: "BODY+VOL ↑ · ▲ long", candidates: [] },
            { label: "BODY+VOL ↑ · ▼ short", candidates: [] },
          ];
    patchCandGridPanels(panels, grid);
    bindChartClicks();
  }

  function renderAmplitudeContractCandidates(data) {
    const grid = document.getElementById("em6b-amp-contract-grid");
    const status = document.getElementById("em6b-amp-contract-status");
    if (!grid) return;
    const cols = (data.amplitude_contract_candidate_columns || []).map((col) => ({
      ...col,
      candidates: col.candidates || [],
    }));
    const n = (data.amplitude_contract_candidates || []).length;
    const txt =
      n > 0
        ? `Сужение: ${n} символов (тело и vol ≤ ×0.80)`
        : "Нет сужения тела+объёма M15 относительно прошлого окна";
    if (status && status.textContent !== txt) status.textContent = txt;
    const panels =
      cols.length >= 2
        ? cols
        : [
            { label: "BODY+VOL ↓ · ▲ long", candidates: [] },
            { label: "BODY+VOL ↓ · ▼ short", candidates: [] },
          ];
    patchCandGridPanels(panels, grid);
    bindChartClicks();
  }

  function renderOppositeCandidates(data) {
    const grid = document.getElementById("em6b-opposite-candidates-grid");
    const status = document.getElementById("em6b-opposite-cand-status");
    if (!grid) return;
    const cols = (data.opposite_candidate_columns || []).map((col) => ({
      ...col,
      candidates: sortCandidatesByStoch(col.candidates || []),
    }));
    const n = (data.opposite_candidates || []).length;
    const openN = (data.open_trades || []).length;
    const txt =
      n > 0
        ? `Обратный претендент: ${n}` + (openN ? ` (открыто позиций: ${openN})` : "")
        : openN
          ? `Открыто позиций: ${openN}; обратных претендентов нет`
          : "Нет открытых позиций — обратный список пуст";
    if (status && status.textContent !== txt) status.textContent = txt;
    const panels =
      cols.length >= 2
        ? cols
        : [
            { label: "поз. LONG · претенд. SHORT", candidates: [] },
            { label: "поз. SHORT · претенд. LONG", candidates: [] },
          ];
    patchCandGridPanels(panels, grid);
    bindChartClicks();
  }

  function emaH1PanelSymbolSet(data) {
    const syms = new Set();
    for (const key of [
      "m30_ema200_priority_short_candidates",
      "m30_ema200_priority_long_candidates",
    ]) {
      for (const c of filterH1Ema200PanelRows(data[key] || [])) {
        if (c?.symbol) syms.add(String(c.symbol));
      }
    }
    return syms;
  }

  function excludeEmaPanelSymbolsFromNb1(cands, cols, emaSyms) {
    if (!emaSyms || emaSyms.size === 0) {
      return { cands, cols };
    }
    const drop = (c) => !emaSyms.has(String(c?.symbol || ""));
    return {
      cands: (cands || []).filter(drop),
      cols: (cols || []).map((col) => ({
        ...col,
        candidates: (col.candidates || []).filter(drop),
      })),
    };
  }

  function renderCandidates(data) {
    const grid = document.getElementById("em6b-candidates-grid");
    const table = document.getElementById("em6b-candidates");
    const candStatus = document.getElementById("em6b-cand-status");
    const s = data.summary || {};
    const watchScan = !!s.watch_scan_in_progress;
    const emaSyms = emaH1PanelSymbolSet(data);
    let cands = sortCandidatesByStoch(nwCandidates(data.candidates));
    let cols = (data.candidate_columns || [])
      .filter((col) => {
        const l = String(col.label || "");
        return /NW|STOCH|H1·|M15·|M30·/.test(l);
      })
      .map((col) => ({
        ...col,
        candidates: sortCandidatesByStoch(col.candidates || []),
      }));
    ({ cands, cols } = excludeEmaPanelSymbolsFromNb1(cands, cols, emaSyms));
    const statusText = candidateStatusText(s, cands, cols, watchScan);
    if (candStatus && candStatus.textContent !== statusText) {
      candStatus.textContent = statusText;
    }
    lastWatchScanActive = watchScan;
    candSymbolsOnPage.clear();
    renderCandidatesFull(
      grid,
      cands,
      cols,
      candSymbolsOnPage
    );
    bindChartClicks();
  }

  function renderNb3Candidates(data) {
    const s = data.summary || {};
    const stack = document.querySelector(".em6b-strategy-nb3");
    if (stack) stack.hidden = s.nb3_enabled === false;
    const tradeNote = document.getElementById("em6b-nb3-trade-note");
    if (tradeNote) {
      const trading = s.nb3_trading_enabled !== false;
      if (s.nb3_enabled === false) {
        tradeNote.hidden = true;
        tradeNote.textContent = "";
      } else if (!trading) {
        tradeNote.hidden = false;
        tradeNote.textContent =
          "Торговля НВ3 отключена (EM6_NB3_TRADING=0) — биржевые входы не выставляются.";
      } else {
        tradeNote.hidden = true;
        tradeNote.textContent = "";
      }
    }
    if (!s.nb3_enabled) return;
    const grid = document.getElementById("em6b-nb3-candidates-grid");
    const candStatus = document.getElementById("em6b-nb3-cand-status");
    const cands = sortCandidatesByStoch(nwCandidates(data.nb3_candidates || []));
    const cols = (data.nb3_candidate_columns || [])
      .filter((col) => {
        const l = String(col.label || "");
        return l.includes("NW") || l.includes("STOCH");
      })
      .map((col) => ({
        ...col,
        candidates: sortCandidatesByStoch(col.candidates || []),
      }));
    const statusText = nb3CandidateStatusText(s, cands, cols);
    if (candStatus && candStatus.textContent !== statusText) {
      candStatus.textContent = statusText;
    }
    const symSet = new Set();
    renderCandidatesFull(grid, cands, cols, symSet);
    bindChartClicks();
  }
  let lastChartCtx = null;
  let selectedChartSymbol = null;
  let chartLoadSeq = 0;
  /** Блокирует лёгкий refresh пока полная перерисовка не дошла до свечей (не чистить оверлеи параллельно). */
  let chartFullPaintActive = false;
  function finishChartFullPaint(loadSeq) {
    if (loadSeq === chartLoadSeq) chartFullPaintActive = false;
  }
  let chartRefreshTimer = null;
  let chartViewKey = "";
  /** Смена строки (другая сделка) — сброс TF на входной; клик по кнопкам TF — нет. */
  let lastChartCtxKey = "";
  let lastCandleBars = [];
  let priceLines = [];
  let lastChartVisualRefresh = 0;
  let nwOverlayFetchedAt = 0;
  let nwOverlayCacheKey = "";
  let chartScaleSubscribed = false;
  let nwArrowMarkers = [];
  let entryNwArrowMarker = null;
  let signalSeenChartMarker = null;
  let entryChartMarker = null;
  const ENTRY_NW_ARROW_COLOR = "#ef4444";
  const SIGNAL_SEEN_LINE_COLOR = "#ef4444";
  const NW_SMOOTHER_LINE_COLOR = "#ff1a1a";
  const M15_EMA30_BAR_COUNT = 200;
  const m15Ema30BarsCache = new Map();
  const m15Ema30BarsCacheAt = new Map();
  let entryVLineEl = null;
  let entryVLineLabelEl = null;
  let signalVLineEl = null;
  let signalVLineLabelEl = null;
  let exitVLineEl = null;
  let exitVLineLabelEl = null;
  let exitChartMarker = null;
  let selectedClosedId = null;
  const CHART_LIVE_MS = 60_000;
  const NW_OVERLAY_MS = 120_000;
  const NW_CHART_INTERVALS = new Set(["3", "5", "15", "30", "60", "240"]);
  const MAX_NW_ARROWS = 60;
  /** Normal=2 в Lightweight Charts; +50% → Large=3 */
  const NW_INDICATOR_ARROW_SIZE = 3;
  /** Окно при открытии графика (любой TF): плотность как на эталонном 5m ~14–15ч. */
  const CHART_OPEN_VISIBLE_BARS = 175;
  /** Пустое место справа от последней (текущей) свечи, в барах. */
  const CHART_RIGHT_MARGIN_BARS = 16;
  // NW window=500: при limit=500 endpoint даёт одну точку (индекс 499). Бот: kline_limit=1000.
  const CHART_FETCH_BARS_NW = 1000;
  const CHART_FETCH_BARS_M1 = 360;
  const CHART_FETCH_BARS_DEFAULT = 240;

  function chartOpenVisibleBarCount(barCount) {
    const n = Math.max(0, Number(barCount) || 0);
    if (n <= 0) return 0;
    return Math.min(n, CHART_OPEN_VISIBLE_BARS);
  }

  /** Бары в видимом окне (масштаб цены, стох, NW). */
  function chartOverlayViewBars(bars, _interval) {
    if (!bars?.length) return bars || [];
    return bars.slice(-chartOpenVisibleBarCount(bars.length));
  }
  const CHART_HEIGHT = 720;
  const candleCache = new Map();
  const candleCacheAt = new Map();
  const ema60Cache = new Map();
  const NW_TF_PREFETCH = ["3", "5", "15", "30", "60", "240"];
  const CANDLE_CACHE_STALE_MS = 45_000;
  const PREFETCH_CONCURRENCY = 4;
  const prefetchQueue = [];
  const prefetchInflight = new Set();
  let prefetchActive = 0;
  let prefetchWarmTimer = null;
  let chartLiveTailKey = "";
  const CHART_GRID_LINE_CAP = 55;
  const GRID_FLOOR_PCT = 6;
  const GRID_STEP_PCT = 0.5;
  const GRID_AWAY_PCT = 3;
  const CHART_MSK_OFFSET_SEC = 3 * 3600;

  function utcSecFromRaw(raw) {
    const BC = window.boardChart;
    if (BC?.utcSecFromRaw) return BC.utcSecFromRaw(raw);
    const n = Number(raw);
    if (!n || Number.isNaN(n)) return 0;
    return n > 1e12 ? Math.floor(n / 1000) : Math.floor(n);
  }

  function barUtcStartMs(bar, interval) {
    const BC = window.boardChart;
    if (BC?.barUtcStartMs) return BC.barUtcStartMs(bar, interval);
    if (bar._utcSec) return bar._utcSec * 1000;
    const sec =
      typeof bar.time === "object"
        ? Math.floor(Date.UTC(bar.time.year, bar.time.month - 1, bar.time.day) / 1000)
        : Number(bar.time) || 0;
    if (interval !== "D" && typeof bar.time !== "object") {
      return (sec - CHART_MSK_OFFSET_SEC) * 1000;
    }
    return sec * 1000;
  }

  function findOpenTrade(symbol) {
    const sym = String(symbol || "");
    return (
      (lastData?.open_trades || []).find((r) => r.symbol === sym) ||
      (lastData?.nb2_open_trades || []).find((r) => r.symbol === sym)
    );
  }

  function findClosedTrade(symbol, closedId) {
    const rows = [
      ...(lastData?.closed_trades || []),
      ...(lastData?.nb2_closed_trades || []),
    ];
    if (closedId) {
      const hit = rows.find((r) => closedRowKey(r) === closedId);
      if (hit) return hit;
    }
    return rows.find((r) => r.symbol === symbol);
  }

  function entryArrowInterval() {
    const iv = String(lastData?.summary?.entry_arrow_interval || "5").trim();
    return NW_CHART_INTERVALS.has(iv) ? iv : "5";
  }

  function entryArrowTfLabel() {
    return chartTfLabel(entryArrowInterval());
  }

  function findCandidate(symbol) {
    const sym = String(symbol || "");
    const pick = (list) => (list || []).find((r) => r.symbol === sym);
    return (
      pick(lastData?.candidates) ||
      pick(lastData?.h1_ema200_reclaim_long_candidates) ||
      pick(lastData?.h1_ema200_reclaim_short_candidates) ||
      pick(lastData?.volume_stair_candidates) ||
      pick(lastData?.amplitude_expand_candidates) ||
      pick(lastData?.amplitude_contract_candidates) ||
      pick(lastData?.opposite_candidates) ||
      pick(lastData?.nb2_candidates) ||
      pick(lastData?.triple_stoch_candidates) ||
      pick(lastData?.quad_stoch_candidates)
    );
  }

  function isNwChartInterval(iv) {
    return NW_CHART_INTERVALS.has(String(iv || ""));
  }

  function chartTfLabel(iv) {
    const x = String(iv || chartInterval);
    if (x === "60") return "1h";
    if (x === "240") return "4h";
    if (x === "15") return "15m";
    if (x === "30") return "30m";
    if (x === "3") return "3m";
    if (x === "5") return "5m";
    if (x === "1") return "1m";
    return x;
  }

  function candleTime(raw, interval) {
    const BC = window.boardChart;
    if (BC?.candleTime) return BC.candleTime(raw, interval);
    const sec = utcSecFromRaw(raw);
    if (!sec) return 0;
    if (interval === "D") {
      const d = new Date(sec * 1000);
      return { year: d.getUTCFullYear(), month: d.getUTCMonth() + 1, day: d.getUTCDate() };
    }
    return sec + CHART_MSK_OFFSET_SEC;
  }

  function parseCandleBars(rawCandles, interval) {
    const BC = window.boardChart;
    const byTime = new Map();
    for (const candle of rawCandles || []) {
      const raw = candle.timestamp ?? candle.time ?? candle.t;
      const time = candleTime(raw, interval);
      if (!time) continue;
      const open = Number(candle.open ?? candle.o);
      const high = Number(candle.high ?? candle.h);
      const low = Number(candle.low ?? candle.l);
      const close = Number(candle.close ?? candle.c);
      if ([open, high, low, close].some((x) => Number.isNaN(x))) continue;
      const key = typeof time === "object" ? JSON.stringify(time) : String(time);
      const sec = utcSecFromRaw(raw);
      byTime.set(key, { time, open, high, low, close, _utcSec: sec || undefined });
    }
    return [...byTime.values()].sort((a, b) => {
      const ta = typeof a.time === "object" ? Date.UTC(a.time.year, a.time.month - 1, a.time.day) : a.time;
      const tb = typeof b.time === "object" ? Date.UTC(b.time.year, b.time.month - 1, b.time.day) : b.time;
      return ta - tb;
    });
  }

  function candleCacheKey(symbol, interval) {
    return `${symbol}:${interval}`;
  }

  function candleCacheFresh(key, maxAgeMs = CANDLE_CACHE_STALE_MS) {
    const at = candleCacheAt.get(key) || 0;
    return candleCache.has(key) && Date.now() - at < maxAgeMs;
  }

  function candleBarsTailKey(bars) {
    if (!bars?.length) return "";
    const b = bars[bars.length - 1];
  const t =
    typeof b.time === "object"
      ? JSON.stringify(b.time)
      : String(b.time);
    return `${t}:${b.close}:${bars.length}`;
  }

  function notifyCandleCacheUpdated(symbol, interval, bars) {
    if (chartFullPaintActive) return;
    if (
      symbol === selectedChartSymbol &&
      interval === chartInterval &&
      chartSeries &&
      bars?.length
    ) {
      const tail = candleBarsTailKey(bars);
      if (chartLiveTailKey === tail) return;
      chartLiveTailKey = tail;
      applyCandleBarUpdates(bars);
      if (lastChartCtx?.kind === "closed" && lastChartCtx.symbol === symbol) {
        const closed = chartLiveCtx();
        if (closed) {
          const mark = Number(bars[bars.length - 1].close);
          clearPriceLinesOnly();
          paintTradePriceLines(closed, mark);
        }
      } else {
        const trade = findOpenTrade(symbol);
        if (trade && lastChartCtx) {
          const mark =
            Number(trade.mark_price) > 0
              ? Number(trade.mark_price)
              : Number(bars[bars.length - 1].close);
          clearPriceLinesOnly();
          paintTradePriceLines({ ...lastChartCtx, ...trade, kind: "open" }, mark);
        }
      }
      syncTradeVerticalLines();
    }
  }

  async function fetchCandles(symbol, interval, forceRefresh) {
    const iv = String(interval);
    const key = candleCacheKey(symbol, iv);
    if (!forceRefresh && candleCacheFresh(key)) {
      return candleCache.get(key);
    }
    const barLimit =
      iv === "1"
        ? CHART_FETCH_BARS_M1
        : isNwChartInterval(iv)
          ? CHART_FETCH_BARS_NW
          : CHART_FETCH_BARS_DEFAULT;
    const q = new URLSearchParams({
      interval: iv,
      bars: String(barLimit),
      refresh: forceRefresh ? "1" : "0",
    });
    const resp = await fetch(`/api/klines/${encodeURIComponent(symbol)}?${q}`);
    if (!resp.ok) return candleCache.get(key) || [];
    const payload = await resp.json();
    const parsed = parseCandleBars(payload.candles || payload.klines || [], interval);
    if (parsed.length) {
      candleCache.set(key, parsed);
      candleCacheAt.set(key, Date.now());
      notifyCandleCacheUpdated(symbol, interval, parsed);
    }
    return parsed.length ? parsed : candleCache.get(key) || [];
  }

  async function fetchCandlesPair(symbol, interval, forceRefresh) {
    const arrowIv = entryArrowInterval();
    if (interval === arrowIv) {
      const bars = await fetchCandles(symbol, arrowIv, forceRefresh);
      return { bars, bars5: bars };
    }
    const [bars, bars5] = await Promise.all([
      fetchCandles(symbol, interval, forceRefresh),
      fetchCandles(symbol, arrowIv, forceRefresh),
    ]);
    return { bars, bars5 };
  }

  const PRETENDER_CHART_PREFETCH_LIMIT = 10;

  /** Первые N монет в порядке колонок UI (не весь список претендентов). */
  function firstCandidateSymbolsFromPanels(flat, columns, limit) {
    const ordered = [];
    const seen = new Set();
    const push = (sym) => {
      const s = String(sym || "");
      if (!s || seen.has(s)) return;
      seen.add(s);
      ordered.push(s);
    };
    for (const col of columns || []) {
      for (const c of col.candidates || []) push(c.symbol);
      if (ordered.length >= limit) return ordered.slice(0, limit);
    }
    for (const c of flat || []) {
      push(c.symbol);
      if (ordered.length >= limit) return ordered.slice(0, limit);
    }
    return ordered.slice(0, limit);
  }

  function collectPrefetchCandidateSymbols(data) {
    const n = PRETENDER_CHART_PREFETCH_LIMIT;
    const out = new Set();
    for (const sym of firstCandidateSymbolsFromPanels(
      data?.candidates,
      data?.candidate_columns,
      n
    )) {
      out.add(sym);
    }
    for (const sym of firstCandidateSymbolsFromPanels(
      data?.nb2_candidates,
      data?.nb2_columns,
      n
    )) {
      out.add(sym);
    }
    for (const sym of firstCandidateSymbolsFromPanels(
      data?.nb3_candidates,
      data?.nb3_candidate_columns,
      n
    )) {
      out.add(sym);
    }
    return [...out];
  }

  function enqueueCandlePrefetch(symbol, interval, priority, allowStaleRefresh) {
    const sym = String(symbol || "");
    const iv = String(interval || "");
    if (!sym || !isNwChartInterval(iv)) return;
    const key = candleCacheKey(sym, iv);
    if (prefetchInflight.has(key)) return;
    const has = candleCache.has(key);
    const stale = has && !candleCacheFresh(key);
    if (!has) {
      /* холодная загрузка */
    } else if (allowStaleRefresh && stale) {
      /* фоновое обновление устаревшего */
    } else {
      return;
    }
    const job = {
      symbol: sym,
      interval: iv,
      priority,
      refresh: has && stale,
      key,
    };
    const idx = prefetchQueue.findIndex((j) => j.key === key);
    if (idx >= 0) {
      const prev = prefetchQueue[idx];
      prev.priority = Math.min(prev.priority, priority);
      prev.refresh = prev.refresh || job.refresh;
      prefetchQueue.sort(comparePrefetchJobs);
      return;
    }
    prefetchQueue.push(job);
    prefetchQueue.sort(comparePrefetchJobs);
    drainCandlePrefetch();
  }

  function comparePrefetchJobs(a, b) {
    if (a.priority !== b.priority) return a.priority - b.priority;
    const ia = NW_TF_PREFETCH.indexOf(a.interval);
    const ib = NW_TF_PREFETCH.indexOf(b.interval);
    if (ia !== ib) return ia - ib;
    return a.key.localeCompare(b.key);
  }

  function drainCandlePrefetch() {
    while (prefetchActive < PREFETCH_CONCURRENCY && prefetchQueue.length) {
      const job = prefetchQueue.shift();
      if (!job) break;
      if (prefetchInflight.has(job.key)) continue;
      if (!job.refresh && candleCacheFresh(job.key)) continue;
      prefetchActive += 1;
      prefetchInflight.add(job.key);
      void fetchCandles(job.symbol, job.interval, job.refresh)
        .catch(() => {})
        .finally(() => {
          prefetchInflight.delete(job.key);
          prefetchActive -= 1;
          drainCandlePrefetch();
        });
    }
  }

  const LIVE_FIN_STICKY_KEYS = new Set([
    "wallet_usdt",
    "wallet_equity",
    "wallet_available",
    "total_unrealised_pnl",
    "nb1_unrealised_pnl",
    "nb2_unrealised_pnl",
    "nb3_unrealised_pnl",
    "session_pnl_usd",
    "wallet_equity_day_delta",
    "wallet_equity_day_baseline",
    "wallet_equity_week_baseline",
    "wallet_equity_month_baseline",
    "period_unreal_open",
    "nb1_period_unreal_open",
    "nb2_period_unreal_open",
  ]);

  /** С сервером hub sticky: не подмешивать разъехавшийся performance между refresh. */
  const LIVE_PERF_BUNDLE_KEYS = new Set([
    "performance",
    "nb1_performance",
    "nb2_performance",
    "win_rate",
    "profit_factor",
    "profit_factor_infinite",
    "total_pnl_closed",
    "nb1_pnl_closed",
    "nb2_pnl_closed",
    "closed_trades",
    "nb1_closed_trades",
    "nb2_closed_trades",
    "nb1_closed_trades_pending",
    "nb2_closed_trades_pending",
    "closed_trades_pending",
    "closed_stats_source",
  ]);

  const LIVE_SUMMARY_ALWAYS_FRESH_KEYS = [
    "wallet_usdt",
    "wallet_equity",
    "wallet_available",
    "total_unrealised_pnl",
    "nb1_unrealised_pnl",
    "nb2_unrealised_pnl",
    "nb3_unrealised_pnl",
    "nb1_open_trades",
    "nb2_open_trades",
    "nb3_open_trades",
    "open_trades",
    "exchange_open_positions",
    "session_pnl_usd",
    "wallet_equity_day_delta",
    "wallet_equity_day_baseline",
    "nb1_performance",
    "nb2_performance",
    "nb1_period_unreal_open",
    "nb2_period_unreal_open",
    "performance",
    "total_pnl_closed",
    "nb1_pnl_closed",
    "nb2_pnl_closed",
    "closed_trades",
    "nb1_closed_trades",
    "nb2_closed_trades",
    "nb1_closed_trades_pending",
    "nb2_closed_trades_pending",
    "closed_trades_pending",
    "win_rate",
    "profit_factor",
    "profit_factor_infinite",
    "closed_stats_source",
  ];

  const LIVE_CLOSED_LIST_KEYS = [
    "closed_trades",
    "nb2_closed_trades",
    "nb3_closed_trades",
  ];

  /** Торговые блоки — только REST tick 2 с; WS — кандидаты и флаги сканов. */
  const DASHBOARD_POLL_MS = 2000;
  const DASHBOARD_TICK_URL = "/api/em6-bybit/snapshot?dashboard_tick=1";

  const TRADING_LIST_KEYS = [
    "open_trades",
    "nb2_open_trades",
    "nb3_open_trades",
    "closed_trades",
    "nb2_closed_trades",
    "nb3_closed_trades",
  ];

  const TRADING_LIST_KEY_SET = new Set(TRADING_LIST_KEYS);

  const ENGINE_EXTRA_LIST_KEYS = [
    "m30_ema200_priority_short_candidates",
    "m30_ema200_priority_short_candidate_columns",
    "m30_ema200_priority_long_candidates",
    "m30_ema200_priority_long_candidate_columns",
    "h1_ema200_reclaim_long_candidates",
    "h1_ema200_reclaim_long_candidate_columns",
    "h1_ema200_reclaim_short_candidates",
    "h1_ema200_reclaim_short_candidate_columns",
    "volume_stair_candidates",
    "volume_stair_candidate_columns",
    "amplitude_expand_candidates",
    "amplitude_expand_candidate_columns",
    "amplitude_contract_candidates",
    "amplitude_contract_candidate_columns",
    "opposite_candidates",
    "opposite_candidate_columns",
  ];

  function isEngineSummaryKey(key) {
    if (LIVE_SUMMARY_ALWAYS_FRESH_KEYS.includes(key)) return false;
    const engineExact = new Set([
      "label",
      "entry_mode",
      "entry_arrow_interval",
      "entry_arrow_fallback_interval",
      "entry_arrow_try_intervals",
      "max_open_trades",
      "margin_usd",
      "leverage",
      "notional_usd",
      "nw_universe_top",
      "nw_bandwidth",
      "nb2_enabled",
      "nb3_enabled",
      "nb3_trading_enabled",
      "bybit_trading_enabled",
      "nb1_entry_scan_enabled",
      "nb1_watch_scan_enabled",
      "nb1_entry_allowed",
      "stretch_floor_pct",
      "nb2_entry_arrow_interval",
      "nb2_queue_count",
    ]);
    if (engineExact.has(key)) return true;
    return (
      key.includes("scan") ||
      key.startsWith("watch") ||
      key.startsWith("last_") ||
      key.startsWith("universe") ||
      key.endsWith("_count")
    );
  }

  function applyEngineLayerFromWs(data, raw) {
    if (!data || !raw) return;
    data.summary = data.summary || {};
    const rs = raw.summary || {};
    const engineLists = [
      ...BOARD_STABLE_LIST_KEYS.filter((k) => !TRADING_LIST_KEY_SET.has(k)),
      ...ENGINE_EXTRA_LIST_KEYS,
    ];
    for (const key of engineLists) {
      if (!Array.isArray(raw[key])) continue;
      const next = filterH1Ema200PanelPayload(key, raw[key]);
      const prev = boardListsStable[key];
      if (!boardListIsEmpty(key, next)) {
        data[key] = next;
        boardListsStable[key] = next;
      } else if (shouldHoldStableList(key, next, prev, rs)) {
        if (!boardListIsEmpty(key, prev)) {
          data[key] = filterH1Ema200PanelPayload(key, prev);
        }
      } else {
        data[key] = next;
        boardListsStable[key] = next;
      }
    }
    sanitizeH1Ema200PanelFields(data);
    for (const key of Object.keys(rs)) {
      if (isEngineSummaryKey(key) && rs[key] !== undefined) {
        data.summary[key] = rs[key];
      }
    }
  }

  function applyTradingTick(raw) {
    if (!raw?.summary) return;
    initEm6BoardShells();
    if (!lastData) {
      lastData = { summary: {} };
      for (const k of TRADING_LIST_KEYS) lastData[k] = [];
    }
    const data = lastData;
    data.summary = data.summary || {};
    const rs = raw.summary;
    for (const k of LIVE_SUMMARY_ALWAYS_FRESH_KEYS) {
      if (rs[k] !== undefined) data.summary[k] = rs[k];
    }
    data.summary.financials_refreshed = true;
    if (rs.data_source !== undefined) data.summary.data_source = rs.data_source;
    for (const k of TRADING_LIST_KEYS) {
      if (!Array.isArray(raw[k])) continue;
      let rows = raw[k].map((r) => ({ ...r }));
      if (k.endsWith("_closed_trades") || k === "closed_trades") {
        rows = dedupeClosedRows(rows);
      }
      data[k] = rows;
      boardListsStable[k] = rows;
    }
    data._financialsTrustSummaryUnreal = true;
    applyEngineLayerFromWs(data, raw);
    repartitionTradesByLine(data);
    dropOpensSupersededByClosed(data);
    reconcileSummaryFinancials(data);
    preserveUiScroll(() => {
      if (isNwMode(data) && !data.summary.entry_arrow_interval) {
        chartInterval = String(rs.entry_arrow_interval || "3");
      }
      renderSummary(data);
      renderNv2Section(data);
      const renderKey = boardRenderKey(data);
      const emaPanelsDirty =
        Array.isArray(raw.m30_ema200_priority_long_candidates) ||
        Array.isArray(raw.m30_ema200_priority_short_candidates) ||
        Array.isArray(raw.m30_ema200_priority_long_candidate_columns) ||
        Array.isArray(raw.m30_ema200_priority_short_candidate_columns);
      if (renderKey !== lastCandidatesRenderKey || emaPanelsDirty) {
        lastCandidatesRenderKey = renderKey;
        renderM30Ema200PriorityShort(data);
        renderM30Ema200PriorityLong(data);
        renderCandidates(data);
        scheduleEm6CandlePrefetch(data, { refreshStale: false });
      }
      refreshTradeTablesIncremental(data);
      patchLiveFinancialsDom(data);
      lastOpenStructureSig = openTradesStructureSig(data.open_trades);
      lastClosedStructureSig = closedTradesStructureSig(data.closed_trades);
      const now = Date.now();
      if (now - lastChartCandleRefresh >= CHART_CANDLE_POLL_MS) {
        lastChartCandleRefresh = now;
        scheduleChartRefreshFromSnapshot();
      }
    });
  }

  let dashboardPollTimer = null;
  let dashboardFetchInFlight = false;

  function startEm6DashboardPoll() {
    if (dashboardPollTimer) return;
    const runTick = () => {
      if (!em6NvTabVisible()) return;
      if (dashboardFetchInFlight) return;
      dashboardFetchInFlight = true;
      const ctrl = new AbortController();
      const abortTimer = setTimeout(() => ctrl.abort(), 8_000);
      fetch(DASHBOARD_TICK_URL, { signal: ctrl.signal })
        .then((r) => (r.ok ? r.json() : null))
        .then((raw) => {
          if (raw) applyTradingTick(raw);
        })
        .catch(() => {})
        .finally(() => {
          clearTimeout(abortTimer);
          dashboardFetchInFlight = false;
        });
    };
    runTick();
    dashboardPollTimer = setInterval(runTick, DASHBOARD_POLL_MS);
  }

  /** @deprecated WS больше не мержит торговые списки — см. applyTradingTick */
  function applyFreshLiveTradingLayer(out, fresh) {
    if (!out || !fresh?.summary) return;
    const finRefreshed = !!fresh.summary.financials_refreshed;
    const openRowN =
      (Array.isArray(out.open_trades) ? out.open_trades.length : 0) +
      (Array.isArray(out.nb2_open_trades) ? out.nb2_open_trades.length : 0);
    for (const k of LIVE_SUMMARY_ALWAYS_FRESH_KEYS) {
      if (fresh.summary[k] === undefined) continue;
      if (!finRefreshed && LIVE_PERF_BUNDLE_KEYS.has(k)) {
        continue;
      }
      if (
        LIVE_FIN_STICKY_KEYS.has(k) &&
        !finRefreshed &&
        out._financialsTrustSummaryUnreal
      ) {
        continue;
      }
      if (
        !finRefreshed &&
        openRowN > 0 &&
        (k === "total_unrealised_pnl" ||
          k === "nb1_unrealised_pnl" ||
          k === "nb2_unrealised_pnl" ||
          k === "nb3_unrealised_pnl" ||
          k === "wallet_equity")
      ) {
        continue;
      }
      out.summary[k] = fresh.summary[k];
    }
    if (finRefreshed) {
      out.summary.financials_refreshed = true;
    } else if (fresh.summary.financials_refreshed === false) {
      out.summary.financials_refreshed = false;
    }
    const preferFin = preferIncomingOpenFinancials(fresh.summary);
    for (const key of ["open_trades", "nb2_open_trades", "nb3_open_trades"]) {
      if (!Array.isArray(fresh[key])) continue;
      const prev = boardListsStable[key] || out[key];
      const merged = mergeOpenTradesIncoming(
        prev,
        fresh[key],
        fresh.summary,
        preferFin,
      );
      out[key] = merged;
      boardListsStable[key] = merged;
    }
    for (const key of LIVE_CLOSED_LIST_KEYS) {
      if (!Array.isArray(fresh[key])) continue;
      const prev = boardListsStable[key] || out[key];
      const picked = mergeClosedTradesIncoming(prev, fresh[key], fresh.summary);
      out[key] = picked;
      boardListsStable[key] = picked;
    }
    if (finRefreshed || fresh.summary?.data_source === "bybit") {
      out._financialsTrustSummaryUnreal = true;
    } else if (!out._financialsTrustSummaryUnreal) {
      out._financialsTrustSummaryUnreal = false;
    }
    dropOpensSupersededByClosed(out);
    repartitionTradesByLine(out);
  }

  function patchAllOpenTradeTables(data) {
    patchOpenTableLiveCols(document.getElementById("em6b-open"), data.open_trades);
    patchOpenTableLiveCols(
      document.getElementById("em6b-nv2-open"),
      data.nb2_open_trades
    );
    patchOpenTableLiveCols(
      document.getElementById("em6b-nb3-open"),
      data.nb3_open_trades
    );
  }

  /** Открытые — все TF, приоритет 0; претенденты (макс 10/стратегия) — приоритет 1. */
  function scheduleEm6CandlePrefetch(data, { refreshStale = false } = {}) {
    if (!data || !isNwMode(data)) return;
    const openSyms = [
      ...new Set(
        [
          ...(data.open_trades || []),
          ...(data.nb2_open_trades || []),
          ...(data.nb3_open_trades || []),
        ]
          .map((t) => t.symbol)
          .filter(Boolean)
      ),
    ];
    const openSet = new Set(openSyms);
    const warm = !!refreshStale;
    for (const sym of openSyms) {
      for (const iv of NW_TF_PREFETCH) {
        enqueueCandlePrefetch(sym, iv, 0, warm);
      }
    }
    if (selectedChartSymbol) {
      for (const iv of NW_TF_PREFETCH) {
        enqueueCandlePrefetch(selectedChartSymbol, iv, 0, warm);
      }
    }
  }

  function prefetchChartForSymbols(symbols) {
    if (!isNwMode(lastData)) return;
    for (const sym of [...new Set((symbols || []).filter(Boolean))]) {
      for (const iv of NW_TF_PREFETCH) {
        enqueueCandlePrefetch(sym, iv, 0, false);
      }
    }
  }

  function startEm6CandleWarmLoop() {
    if (prefetchWarmTimer) return;
    prefetchWarmTimer = setInterval(() => {
      const view = document.getElementById("view-em6-bybit");
      if (!view || view.hidden || !lastData || !selectedChartSymbol) return;
      for (const iv of NW_TF_PREFETCH) {
        enqueueCandlePrefetch(selectedChartSymbol, iv, 0, true);
      }
    }, CANDLE_CACHE_STALE_MS);
  }

  function stretchAtPrice(price, ema) {
    const p = Number(price);
    const e = Number(ema);
    if (!e || e <= 0 || !p || p <= 0) return 0;
    return (Math.abs(p - e) / e) * 100;
  }

  function gridAnchorStretch(peakStretch, currentStretch) {
    const floor = Number(lastData?.summary?.stretch_floor_pct) || GRID_FLOOR_PCT;
    return Math.max(floor, Number(peakStretch) || 0, Number(currentStretch) || 0);
  }

  function levelBandStretches(anchorStretch) {
    const floor = Number(lastData?.summary?.stretch_floor_pct) || GRID_FLOOR_PCT;
    const step = GRID_STEP_PCT;
    const away = GRID_AWAY_PCT;
    const hi = anchorStretch + away;
    const seen = new Set();
    for (let x = floor; x <= hi + 1e-9; x += step) {
      seen.add(Math.round(x * 10000) / 10000);
      seen.add(Math.round((x + step) * 10000) / 10000);
    }
    return [...seen].sort((a, b) => a - b);
  }

  function timeSortKey(time) {
    if (typeof time === "object") return Date.UTC(time.year, time.month - 1, time.day);
    return Number(time);
  }

  function parseEntryJson(base) {
    const raw = base?.entry_json;
    if (!raw) return {};
    if (typeof raw === "object") return raw;
    try {
      return JSON.parse(raw);
    } catch (_) {
      return {};
    }
  }

  const INTERVAL_SEC = {
    1: 60,
    3: 180,
    5: 300,
    15: 900,
    30: 1800,
    60: 3600,
    240: 14400,
    D: 86400,
  };

  function chartBarStepSec(interval) {
    const BC = window.boardChart;
    return BC?.INTERVAL_SEC?.[String(interval)] || INTERVAL_SEC[String(interval)] || 900;
  }

  /** UTC ms → ось графика, выровненная по open текущего TF (как paper_test). */
  function snapToChartBarTime(raw, interval) {
    const sec = utcSecFromRaw(raw);
    if (!sec) return 0;
    if (interval === "D") return candleTime(raw, interval);
    const step = chartBarStepSec(interval);
    const axisSec = sec + CHART_MSK_OFFSET_SEC;
    return Math.floor(axisSec / step) * step;
  }

  function barTimeForEventMs(eventMs, interval) {
    if (!lastCandleBars?.length || eventMs <= 0) return 0;
    const eventSec = utcSecFromRaw(eventMs);
    const stepMs = chartBarStepSec(interval) * 1000;
    let lo = 0;
    let hi = lastCandleBars.length - 1;
    let idx = -1;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      const startMs = barUtcStartMs(lastCandleBars[mid], interval);
      if (startMs <= eventMs) {
        idx = mid;
        lo = mid + 1;
      } else hi = mid - 1;
    }
    if (idx < 0) return 0;
    const startMs = barUtcStartMs(lastCandleBars[idx], interval);
    if (eventMs >= startMs + stepMs && idx < lastCandleBars.length - 1) {
      return lastCandleBars[idx + 1].time;
    }
    if (eventSec > 0) {
      for (const b of lastCandleBars) {
        const s = Math.floor(barUtcStartMs(b, interval) / 1000);
        const e = s + chartBarStepSec(interval);
        if (eventSec >= s && eventSec < e) return b.time;
      }
    }
    return lastCandleBars[idx].time;
  }

  const CHART_ENTRY_MAX_EX_SKEW_MS = 6 * 3600 * 1000;

  function isBotRuleEntry(base) {
    if (!base || base.kind === "candidate") return false;
    const oid = String(base.entry_order_id || "");
    if (!oid.startsWith("e6b-")) return false;
    if (isNwMode(lastData)) {
      const ej = parseEntryJson(base);
      return Number(ej.signal_bar_ts || base.signal_bar_ts || 0) > 0;
    }
    return true;
  }

  /** Время последнего входа (таблица + график): max(opened_at, entry_fill_ms). */
  function openPositionEventMs(base) {
    if (!base) return 0;
    const ej = parseEntryJson(base);
    const fill = Number(ej.entry_fill_ms || 0);
    const opened = Number(base.opened_at || 0);
    return Math.max(fill, opened, 0);
  }

  function closedPositionOpenedMs(r) {
    const fill = Number(r.opened_at || 0);
    if (fill > 0) return fill;
    const ej = parseEntryJson(r);
    return Number(ej.entry_fill_ms || 0);
  }

  function chartEntryEventMs(base) {
    if (!base) return 0;
    if (base.kind === "closed") {
      const ms = closedPositionOpenedMs(base);
      if (ms > 0) return ms;
    }
    if (base.kind === "open" || (Number(base.entry_price) > 0 && base.mark_price != null)) {
      return openPositionEventMs(base);
    }
    const ej = parseEntryJson(base);
    const signalTs = Number(ej.signal_bar_ts || base.signal_bar_ts || 0);
    if (signalTs > 0) return signalTs;
    return openPositionEventMs(base);
  }

  function chartExitEventMs(base) {
    if (!base || base.kind !== "closed") return 0;
    return Number(base.closed_at || 0);
  }

  function chartExitBarTime(base, interval) {
    const ms = chartExitEventMs(base);
    if (!ms) return 0;
    return (
      barTimeForEventMs(ms, interval) ||
      snapToChartBarTime(ms, interval) ||
      candleTime(ms, interval)
    );
  }

  function canShowChartEntry(base) {
    return (
      !!base &&
      (base.kind === "open" || base.kind === "closed") &&
      Number(base.entry_price || 0) > 0 &&
      chartEntryEventMs(base) > 0
    );
  }

  function entryNwSignalBarTs(base) {
    if (!base) return 0;
    const ej = parseEntryJson(base);
    const ts = Number(
      ej.signal_bar_ts ||
        ej.entry_arrow_bar_ts ||
        base.signal_bar_ts ||
        0
    );
    return ts > 0 ? ts : 0;
  }

  function entrySignalArrowTf(base) {
    const ej = parseEntryJson(base);
    return String(
      ej.entry_arrow_chosen ||
        ej.arrow_tf ||
        ej.signal_tf ||
        (ej.m5_entry && ej.m5_entry.arrow_tf) ||
        entryArrowInterval()
    ).trim();
  }

  function entryBarMsForTf(tf) {
    const n = parseInt(String(tf), 10);
    if (Number.isFinite(n) && n > 0) return n * 60 * 1000;
    if (tf === "60") return 3_600_000;
    if (tf === "240") return 14_400_000;
    return 180_000;
  }

  function parseOpenRequestMsFromLink(base) {
    const ej = parseEntryJson(base);
    const oid = String(base.entry_order_id || ej.entry_order_id || "");
    const m = oid.match(/-(\d{13,})$/);
    return m ? Number(m[1]) : 0;
  }

  /** Когда entry-scan увидел NW на закрытой M3/M5 (до/в момент отправки заявки). */
  function entrySignalSeenMs(base) {
    if (!base) return 0;
    const ej = parseEntryJson(base);
    const seen = Number(ej.entry_signal_seen_ms || 0);
    if (seen > 0) return seen;
    const req = Number(ej.entry_open_request_ms || 0) || parseOpenRequestMsFromLink(base);
    if (req > 0) return req;
    const barTs = entryNwSignalBarTs(base);
    if (barTs > 0) {
      return barTs + entryBarMsForTf(entrySignalArrowTf(base)) + 1000;
    }
    return 0;
  }

  function entryOpenRequestMs(base) {
    if (!base) return 0;
    const ej = parseEntryJson(base);
    const req = Number(ej.entry_open_request_ms || 0) || parseOpenRequestMsFromLink(base);
    if (req > 0) return req;
    return openPositionEventMs(base);
  }

  function entryFillEventMs(base) {
    if (!base) return 0;
    const ej = parseEntryJson(base);
    return Number(ej.entry_fill_ms || 0) || openPositionEventMs(base);
  }

  function entryNwArrowSide(base) {
    if (!base) return "";
    const side = String(base.side || "").toLowerCase();
    if (side === "long" || side === "short") return side;
    return "";
  }

  function shouldShowEntryNwArrow(base) {
    if (!base || !isNwMode(lastData)) return false;
    const barTs = entryNwSignalBarTs(base);
    if (barTs <= 0) return false;
    const side = entryNwArrowSide(base);
    if (!side) return false;
    if (base.kind === "candidate") return true;
    if (base.kind === "open" || base.kind === "closed") {
      return (
        (isBotRuleEntry(base) && barTs > 0) ||
        (barTs > 0 && Number(base.entry_price || 0) > 0)
      );
    }
    return false;
  }

  function buildEntryNwArrowMarker(base, chartIv) {
    if (!shouldShowEntryNwArrow(base)) return null;
    const barTs = entryNwSignalBarTs(base);
    const side = entryNwArrowSide(base);
    const iv = String(chartIv || chartInterval);
    let time = candleTime(barTs, iv);
    if (!time) time = barTimeForEventMs(barTs, iv);
    if (!time) time = snapToChartBarTime(barTs, iv);
    if (!time) return null;
    const isLong = side === "long";
    return {
      time,
      eventMs: barTs,
      side,
      position: isLong ? "belowBar" : "aboveBar",
      color: ENTRY_NW_ARROW_COLOR,
      shape: isLong ? "arrowUp" : "arrowDown",
      size: NW_INDICATOR_ARROW_SIZE,
      text: `Сигнал ${chartTfLabel(entrySignalArrowTf(base))}`,
      entryNw: true,
    };
  }

  function buildSignalSeenChartMarker(base, chartIv) {
    if (!shouldShowEntryNwArrow(base)) return null;
    const rawMs = entrySignalSeenMs(base);
    if (!rawMs) return null;
    const iv = String(chartIv || chartInterval);
    let time = barTimeForEventMs(rawMs, iv);
    if (!time) time = snapToChartBarTime(rawMs, iv);
    if (!time) time = candleTime(rawMs, iv);
    if (!time) return null;
    const tfLbl = chartTfLabel(entrySignalArrowTf(base));
    return {
      time,
      eventMs: rawMs,
      side: entryNwArrowSide(base),
      position: "inBar",
      color: SIGNAL_SEEN_LINE_COLOR,
      shape: "circle",
      size: 1,
      text: `Скан ${tfLbl}`,
      signalSeen: true,
    };
  }

  function refreshEntryNwArrowMarker(base, chartIv) {
    entryNwArrowMarker = buildEntryNwArrowMarker(base, chartIv);
    signalSeenChartMarker = buildSignalSeenChartMarker(base, chartIv);
    syncChartMarkers();
  }

  function entryMarkerRawMs(base) {
    return entryFillEventMs(base) || chartEntryEventMs(base);
  }

  function chartEntryBarTime(base, interval) {
    const ms = chartEntryEventMs(base);
    if (!ms) return 0;
    return (
      barTimeForEventMs(ms, interval) ||
      snapToChartBarTime(ms, interval) ||
      candleTime(ms, interval)
    );
  }

  function chartTimeScaleOptions() {
    return {
      visible: true,
      timeVisible: true,
      secondsVisible: false,
      borderVisible: true,
      borderColor: "#2c3544",
      rightOffset: CHART_RIGHT_MARGIN_BARS,
      barSpacing: 7,
      fixLeftEdge: false,
      fixRightEdge: false,
    };
  }

  function applyChartTimeScaleOptions() {
    if (!chartApi) return;
    try {
      chartApi.applyOptions({
        timeScale: chartTimeScaleOptions(),
        rightPriceScale: { borderColor: "#2c3544", autoScale: true },
        handleScroll: {
          mouseWheel: true,
          pressedMouseMove: true,
          horzTouchDrag: true,
          vertTouchDrag: true,
        },
        handleScale: {
          axisPressedMouseMove: { time: true, price: true },
          mouseWheel: true,
          pinch: true,
        },
      });
    } catch (_) {
      /* ignore */
    }
  }

  /** X пикселей: точное время входа (биржа) внутри бара TF. */
  function entryLineXCoordinate(rawMs) {
    if (!chartApi || !rawMs || !lastCandleBars?.length) return null;
    const interval = chartInterval;
    const eventMs = utcSecFromRaw(rawMs) * 1000;
    const stepMs = chartBarStepSec(interval) * 1000;
    let idx = -1;
    for (let i = 0; i < lastCandleBars.length; i += 1) {
      const startMs = barUtcStartMs(lastCandleBars[i], interval);
      if (eventMs >= startMs && eventMs < startMs + stepMs) {
        idx = i;
        break;
      }
    }
    const timeScale = chartApi.timeScale();
    if (idx < 0) {
      const t = barTimeForEventMs(rawMs, interval) || snapToChartBarTime(rawMs, interval);
      return t != null ? timeScale.timeToCoordinate(t) : null;
    }
    const bar = lastCandleBars[idx];
    const x0 = timeScale.timeToCoordinate(bar.time);
    if (x0 == null || !Number.isFinite(x0)) return null;
    const startMs = barUtcStartMs(bar, interval);
    const frac = Math.min(1, Math.max(0, (eventMs - startMs) / stepMs));
    let x1 = null;
    if (idx + 1 < lastCandleBars.length) {
      x1 = timeScale.timeToCoordinate(lastCandleBars[idx + 1].time);
    } else if (idx > 0) {
      const xPrev = timeScale.timeToCoordinate(lastCandleBars[idx - 1].time);
      if (xPrev != null && Number.isFinite(xPrev)) {
        return x0 + (x0 - xPrev) * frac;
      }
    }
    if (x1 != null && Number.isFinite(x1) && x1 !== x0) {
      return x0 + (x1 - x0) * frac;
    }
    const spacing = Number(timeScale.options?.().barSpacing) || 7;
    return x0 + spacing * frac;
  }

  /** EMA по закрытым барам выбранного TF (алгоритм boardChart.emaRollingValues). */
  function engineEmaLineData(chartBars, chartInterval, period) {
    const BC = window.boardChart;
    if (!chartBars?.length || !BC?.closedBarsForEngine || !BC?.emaRollingValues) {
      return [];
    }
    const closed = BC.closedBarsForEngine(chartBars, chartInterval);
    const closes = closed.map((b) => Number(b.close));
    const ema = BC.emaRollingValues(closes, period);
    const out = [];
    for (let i = 0; i < closed.length; i += 1) {
      if (ema[i] == null) continue;
      out.push({ time: closed[i].time, value: ema[i] });
    }
    return out;
  }

  function ensureChartEmaSeries() {
    if (!chartApi) return;
    for (const cfg of CHART_EMA_OVERLAYS) {
      if (emaChartSeries[cfg.period]) continue;
      emaChartSeries[cfg.period] = chartApi.addLineSeries({
        color: cfg.color,
        lineWidth: cfg.period === 200 ? 2 : 1.5,
        priceLineVisible: false,
        lastValueVisible: true,
        title: cfg.title,
      });
    }
  }

  function applyChartEmaOverlays(plotBars, chartInterval) {
    ensureChartEmaSeries();
    for (const cfg of CHART_EMA_OVERLAYS) {
      const series = emaChartSeries[cfg.period];
      if (!series) continue;
      const line = engineEmaLineData(plotBars, chartInterval, cfg.period);
      series.setData(line);
    }
  }

  async function fetchM15BarsForEma30(symbol, forceRefresh) {
    const sym = String(symbol || "");
    if (!sym) return [];
    const now = Date.now();
    if (!forceRefresh && m15Ema30BarsCache.has(sym)) {
      const at = m15Ema30BarsCacheAt.get(sym) || 0;
      if (now - at < CANDLE_CACHE_STALE_MS) {
        return m15Ema30BarsCache.get(sym) || [];
      }
    }
    const q = new URLSearchParams({
      interval: "15",
      bars: String(M15_EMA30_BAR_COUNT),
      refresh: forceRefresh ? "1" : "0",
    });
    const resp = await fetch(`/api/klines/${encodeURIComponent(sym)}?${q}`);
    if (!resp.ok) return m15Ema30BarsCache.get(sym) || [];
    const payload = await resp.json();
    const parsed = parseCandleBars(payload.candles || payload.klines || [], "15");
    if (parsed.length) {
      m15Ema30BarsCache.set(sym, parsed);
      m15Ema30BarsCacheAt.set(sym, now);
    }
    return parsed.length ? parsed : m15Ema30BarsCache.get(sym) || [];
  }

  async function applyM15Ema30Overlay(
    symbol,
    viewBars,
    loadSeq,
    forceRefresh,
    chartIv
  ) {
    if (!chartApi || !symbol) return;
    if (String(chartIv) !== "15") {
      if (m15Ema30Series) m15Ema30Series.setData([]);
      return;
    }
    const bars15 = await fetchM15BarsForEma30(symbol, !!forceRefresh);
    if (loadSeq !== chartLoadSeq) return;
    const full = engineEmaLineData(bars15, "15", M15_EMA30_PERIOD);
    let line = trimSeriesToBars(full, viewBars);
    if (!line.length && full.length) line = full;
    if (!m15Ema30Series) {
      m15Ema30Series = chartApi.addLineSeries({
        color: M15_EMA30_LINE_COLOR,
        lineWidth: NW_LINE_WIDTH,
        title: "EMA30 M15 (200)",
        priceLineVisible: false,
        lastValueVisible: true,
      });
      lineSeries.push(m15Ema30Series);
    } else {
      m15Ema30Series.applyOptions({
        color: M15_EMA30_LINE_COLOR,
        lineWidth: NW_LINE_WIDTH,
      });
    }
    m15Ema30Series.setData(line);
  }

  function clearChartEmaOverlays() {
    for (const s of Object.values(emaChartSeries)) {
      if (s) s.setData([]);
    }
  }

  async function resolveEma60(symbol, ctx, forceRefresh) {
    const fromCtx = Number(ctx?.ema60 || 0);
    if (fromCtx > 0 && !forceRefresh) return fromCtx;
    const key = symbol;
    if (!forceRefresh && ema60Cache.has(key)) return ema60Cache.get(key);
    const arrowIv = entryArrowInterval();
    const bars5 = await fetchCandles(symbol, arrowIv, forceRefresh);
    const BC = window.boardChart;
    if (!bars5.length || !BC?.ema333EngineLineData) {
      return fromCtx;
    }
    const { center } = BC.ema333EngineLineData(bars5, { interval: arrowIv });
    const ema = center.length ? Number(center[center.length - 1].value) : 0;
    if (ema > 0) ema60Cache.set(key, ema);
    return ema > 0 ? ema : fromCtx;
  }

  function enrichChartCtx(ctx) {
    const sym = ctx?.symbol;
    if (!sym) return ctx;
    const kind = ctx.kind || (ctx.entry_price ? "open" : "candidate");
    const cand = findCandidate(sym);
    const open = findOpenTrade(sym);
    if (kind === "candidate") {
      const out = { ...ctx, ...(cand || {}), kind: "candidate" };
      if (cand?.side) out.side = cand.side;
      return out;
    }
    if (kind === "closed") {
      const closed =
        ctx.closed_at != null
          ? ctx
          : findClosedTrade(sym, ctx.closed_id || ctx.dataClosedId);
      const out = { ...(closed || {}), ...ctx, kind: "closed" };
      out.closed_id = ctx.closed_id || closedRowKey(out);
      return out;
    }
    const out = { ...ctx, kind };
    if (open && kind !== "candidate") {
      out.kind = "open";
      Object.assign(out, open);
      out.opened_at = openPositionEventMs(open);
    } else if (kind === "open" && open) {
      Object.assign(out, open);
      out.opened_at = openPositionEventMs(open);
    }
    if ((!out.ema60 || out.ema60 <= 0) && cand?.ema60) out.ema60 = cand.ema60;
    if (!out.peak_stretch && cand?.peak_stretch) out.peak_stretch = cand.peak_stretch;
    if (!out.levels?.length && cand?.levels?.length) out.levels = cand.levels;
    return out;
  }

  const ENTRY_MARKER_COLOR = "#00b4ff";

  function entrySideColor(side) {
    return side === "long" ? "#22c55e" : "#ef4444";
  }

  function fmtEntryPrice(v) {
    const n = Number(v);
    if (!n || n <= 0) return "—";
    if (n >= 1) return n.toFixed(4);
    if (n >= 0.01) return n.toFixed(6);
    return n.toFixed(8);
  }

  function chartPriceFormatFromSamples(samples) {
    const prices = (samples || []).map(Number).filter((p) => p > 0);
    if (!prices.length) return { type: "price", precision: 2, minMove: 0.01 };
    const p = Math.min(...prices);
    let precision = 2;
    let minMove = 0.01;
    if (p >= 1000) {
      precision = 2;
      minMove = 0.01;
    } else if (p >= 1) {
      precision = 4;
      minMove = 0.0001;
    } else if (p >= 0.1) {
      precision = 5;
      minMove = 0.00001;
    } else if (p >= 0.01) {
      precision = 6;
      minMove = 0.000001;
    } else if (p >= 0.001) {
      precision = 7;
      minMove = 0.0000001;
    } else {
      precision = 8;
      minMove = 0.00000001;
    }
    return { type: "price", precision, minMove };
  }

  function applyChartPriceFormat(samples) {
    if (!chartSeries) return;
    const priceFormat = chartPriceFormatFromSamples(samples);
    const opts = { priceFormat };
    chartSeries.applyOptions(opts);
    for (const s of Object.values(emaChartSeries)) {
      if (s) s.applyOptions(opts);
    }
    if (nwSmootherSeries) nwSmootherSeries.applyOptions(opts);
    for (const s of lineSeries) {
      if (!s || s === stochKSeries || s === stochDSeries) continue;
      s.applyOptions(opts);
    }
  }

  function candlePriceSamples(bars) {
    const out = [];
    for (const b of bars || []) {
      out.push(b.open, b.high, b.low, b.close);
    }
    return out;
  }

  function buildEntryChartMarker(base, interval) {
    const rawMs = entryMarkerRawMs(base);
    const entry = Number(base.entry_price || 0);
    if (!rawMs || entry <= 0) return null;
    let time = barTimeForEventMs(rawMs, interval);
    if (!time) time = snapToChartBarTime(rawMs, interval);
    if (!time) time = candleTime(rawMs, interval);
    if (!time) return null;
    const isLong = base.side === "long";
    return {
      time,
      eventMs: rawMs,
      side: base.side,
      position: isLong ? "belowBar" : "aboveBar",
      color: ENTRY_MARKER_COLOR,
      shape: "circle",
      size: 2,
      text: `Fill ${fmtEntryPrice(entry)}`,
    };
  }

  function closedExitMarkerColor(base) {
    const pnl = base?.pnl_usd;
    if (pnl == null || pnl === "") return "#94a3b8";
    const n = Number(pnl);
    if (Number.isNaN(n)) return "#94a3b8";
    return n >= 0 ? "#3fd68c" : "#ff5d73";
  }

  function buildExitChartMarker(base, interval) {
    if (!base || base.kind !== "closed") return null;
    const rawMs = chartExitEventMs(base);
    const exitPx = Number(base.exit_price || 0);
    if (!rawMs || exitPx <= 0) return null;
    let time = barTimeForEventMs(rawMs, interval);
    if (!time) time = snapToChartBarTime(rawMs, interval);
    if (!time) time = candleTime(rawMs, interval);
    if (!time) return null;
    const isLong = base.side === "long";
    const color = closedExitMarkerColor(base);
    return {
      time,
      eventMs: rawMs,
      side: base.side,
      position: isLong ? "aboveBar" : "belowBar",
      color,
      shape: "square",
      size: 2,
      text: `Выход ${fmtEntryPrice(exitPx)}`,
    };
  }

  function entryBarLogicalIndex(bars, entryTime) {
    if (!bars?.length || !entryTime) return -1;
    const key = timeSortKey(entryTime);
    return bars.findIndex((b) => timeSortKey(b.time) === key);
  }

  function markerTimeKey(time) {
    if (typeof time === "object") return JSON.stringify(time);
    return String(time);
  }

  function filterMarkersForBars(markers, bars) {
    if (!bars?.length) return [];
    const t0 = timeSortKey(bars[0].time);
    const t1 = timeSortKey(bars[bars.length - 1].time);
    return (markers || []).filter((m) => {
      if (!m?.time) return false;
      const k = timeSortKey(m.time);
      return k >= t0 && k <= t1;
    });
  }

  function syncChartMarkers() {
    if (!chartSeries) return;
    const merged = [...nwArrowMarkers];
    if (entryNwArrowMarker) {
      const k = markerTimeKey(entryNwArrowMarker.time);
      for (let i = merged.length - 1; i >= 0; i -= 1) {
        if (markerTimeKey(merged[i].time) === k) merged.splice(i, 1);
      }
      merged.push(entryNwArrowMarker);
    }
    if (signalSeenChartMarker) merged.push(signalSeenChartMarker);
    if (entryChartMarker) merged.push(entryChartMarker);
    if (exitChartMarker) merged.push(exitChartMarker);
    const scoped = filterMarkersForBars(merged, lastCandleBars);
    scoped.sort((a, b) => timeSortKey(a.time) - timeSortKey(b.time));
    try {
      chartSeries.setMarkers(scoped);
    } catch (_) {
      /* ignore */
    }
    syncTradeVerticalLines();
  }

  function ensureChartVLineDom(chartEl) {
    if (!chartEl) return;
    chartEl.style.position = "relative";
    let overlay = chartEl.querySelector(".em6b-chart-overlay");
    if (!overlay) {
      overlay = document.createElement("div");
      overlay.className = "em6b-chart-overlay";
      chartEl.appendChild(overlay);
    }
    if (!signalVLineEl) {
      signalVLineEl = document.createElement("div");
      signalVLineEl.className = "em6b-signal-vline";
      signalVLineEl.hidden = true;
      signalVLineLabelEl = document.createElement("span");
      signalVLineLabelEl.className = "em6b-signal-vline-label";
      signalVLineLabelEl.textContent = "Сигнал";
      signalVLineEl.appendChild(signalVLineLabelEl);
      overlay.appendChild(signalVLineEl);
    }
    if (!entryVLineEl) {
      entryVLineEl = document.createElement("div");
      entryVLineEl.className = "em6b-entry-vline";
      entryVLineEl.hidden = true;
      entryVLineLabelEl = document.createElement("span");
      entryVLineLabelEl.className = "em6b-entry-vline-label";
      entryVLineLabelEl.textContent = "Заявка";
      entryVLineEl.appendChild(entryVLineLabelEl);
      overlay.appendChild(entryVLineEl);
    }
    if (!exitVLineEl) {
      exitVLineEl = document.createElement("div");
      exitVLineEl.className = "em6b-exit-vline";
      exitVLineEl.hidden = true;
      exitVLineLabelEl = document.createElement("span");
      exitVLineLabelEl.className = "em6b-exit-vline-label";
      exitVLineLabelEl.textContent = "Выход";
      exitVLineEl.appendChild(exitVLineLabelEl);
      overlay.appendChild(exitVLineEl);
    }
  }

  function clearEntryVerticalLine() {
    if (signalVLineEl) signalVLineEl.hidden = true;
    if (entryVLineEl) entryVLineEl.hidden = true;
    if (exitVLineEl) exitVLineEl.hidden = true;
  }

  function syncTradeVLine(el, labelEl, rawMs, color, labelPrefix) {
    if (!el || !chartApi || !rawMs) {
      if (el) el.hidden = true;
      return;
    }
    let x = null;
    try {
      x = entryLineXCoordinate(rawMs);
    } catch (_) {
      x = null;
    }
    if (x == null || !Number.isFinite(x)) {
      el.hidden = true;
      return;
    }
    el.hidden = false;
    el.style.left = `${Math.round(x)}px`;
    el.style.borderLeftColor = color;
    if (labelEl) {
      labelEl.style.color = color;
      labelEl.style.borderColor = color;
      labelEl.textContent = `${labelPrefix} ${ts(rawMs)}`;
    }
  }

  function syncTradeVerticalLines() {
    const chartEl = document.getElementById("em6b-chart");
    ensureChartVLineDom(chartEl);
    if (!chartApi) {
      clearEntryVerticalLine();
      return;
    }
    if (lastChartCtx?.kind === "candidate") {
      clearEntryVerticalLine();
      return;
    }
    const ctx = lastChartCtx || {};
    const showSignal =
      isNwMode(lastData) &&
      (ctx.kind === "open" || ctx.kind === "closed") &&
      entrySignalSeenMs(ctx) > 0 &&
      (shouldShowEntryNwArrow(ctx) || isBotRuleEntry(ctx));
    if (showSignal && signalVLineEl) {
      const tfLbl = chartTfLabel(entrySignalArrowTf(ctx));
      syncTradeVLine(
        signalVLineEl,
        signalVLineLabelEl,
        entrySignalSeenMs(ctx),
        SIGNAL_SEEN_LINE_COLOR,
        `Сигнал ${tfLbl}`
      );
    } else if (signalVLineEl) {
      signalVLineEl.hidden = true;
    }
    if (!canShowChartEntry(ctx)) {
      if (entryVLineEl) entryVLineEl.hidden = true;
    } else {
      const orderMs = entryOpenRequestMs(ctx);
      syncTradeVLine(
        entryVLineEl,
        entryVLineLabelEl,
        orderMs,
        ENTRY_MARKER_COLOR,
        "Заявка"
      );
    }
    if (lastChartCtx?.kind === "closed" && exitVLineEl) {
      const exitMs =
        Number(exitChartMarker?.eventMs || 0) ||
        chartExitEventMs(lastChartCtx || {});
      const exitColor = closedExitMarkerColor(lastChartCtx);
      syncTradeVLine(exitVLineEl, exitVLineLabelEl, exitMs, exitColor, "Выход");
    } else if (exitVLineEl) {
      exitVLineEl.hidden = true;
    }
  }

  function syncEntryVerticalLine() {
    syncTradeVerticalLines();
  }

  function chartTrailArmed(trade) {
    if (!trade) return false;
    const gap = Number(trade.trail_roe_target || trade.trail_roe_exchange || 0);
    const maxR = Number(trade.max_roe || 0);
    return (
      !!trade.trail_armed || Number(trade.trailing_stop) > 0 || (gap > 0 && maxR + 1e-6 >= 20)
    );
  }

  function chartProtectivePrice(trade) {
    if (!trade) return { px: 0, armed: false, label: "SL" };
    const side = trade.side;
    const mark = Number(trade.mark_price);
    const entry = Number(trade.entry_price);
    const dist = Number(trade.trailing_stop);
    const sl = Number(trade.stop_loss);
    const armed = chartTrailArmed(trade);
    let px = Number(trade.chart_trail_price);
    if (!(px > 0) && mark > 0) {
      if (dist > 0) {
        px = side === "short" ? mark + dist : mark - dist;
      } else if (sl > 0) {
        px = sl;
      } else if (entry > 0) {
        const gap = Number(trade.trail_roe_target || trade.trail_roe_pct || 0);
        const lev = Number(trade.leverage || 10) || 10;
        const move = (entry * (gap || 30)) / 100 / lev;
        px = side === "short" ? entry + move : entry - move;
      }
    }
    if (side === "short" && mark > 0 && px > 0 && px < mark && sl > 0) {
      px = sl;
    }
    if (side === "long" && mark > 0 && px > 0 && px > mark && sl > 0 && !armed) {
      px = sl;
    }
    return { px, armed, label: armed ? "Trail" : "SL" };
  }

  function chartTrailPrice(trade) {
    return chartProtectivePrice(trade).px;
  }

  function updateChartTradeHud(base, titleEl, hudEl) {
    if (!base || (base.kind !== "open" && base.kind !== "closed" && !base.entry_price)) {
      if (hudEl) hudEl.hidden = true;
      return;
    }
    const sideCls = base.side === "long" ? "long" : base.side === "short" ? "short" : "";
    const opened = entryFillEventMs(base) || chartEntryEventMs(base);
    const signalMs = entrySignalSeenMs(base);
    const orderMs = entryOpenRequestMs(base);
    const tfLbl = chartTfLabel(entrySignalArrowTf(base));
    const nwHud =
      shouldShowEntryNwArrow(base) && signalMs > 0
        ? `<span class="em6b-chart-hud-signal">Сигнал <strong>${tfLbl}</strong> · ${ts(signalMs)}${orderMs > signalMs ? ` → заявка ${ts(orderMs)}` : ""}${opened ? ` → fill ${ts(opened)}` : ""}</span>`
        : "";
    if (base.kind === "closed") {
      const closedAt = chartExitEventMs(base);
      const exitPx = Number(base.exit_price || 0);
      const pnl = base.pnl_usd;
      const u = pnl == null || pnl === "" ? null : Number(pnl);
      const r = base.roe_pct == null || base.roe_pct === "" ? null : Number(base.roe_pct);
      if (hudEl) {
        hudEl.hidden = false;
        hudEl.innerHTML = `
        <span class="em6b-chart-hud-entry ${sideCls}">Вход · ${base.side === "long" ? "LONG" : base.side === "short" ? "SHORT" : "—"} · <strong>${fmtEntryPrice(base.entry_price)}</strong>${opened ? ` · ${ts(opened)}` : ""}</span>
        <span class="em6b-chart-hud-exit">Выход · <strong>${exitPx > 0 ? fmtEntryPrice(exitPx) : "—"}</strong>${closedAt ? ` · ${ts(closedAt)}` : ""} · ${fmtExitReason(base.exit_reason)}</span>
        ${nwHud}
        <span class="em6b-chart-hud-pnl ${pnlClass(u)}">${
          u != null && !Number.isNaN(u) ? `$${num(u)} (${pct(r)})` : "—"
        } · макс ${pct(excursionRoeForRow(base).peak)}</span>`;
      }
      return;
    }
    const upnl = base.unrealised_pnl;
    const roe = base.roe_pct;
    const u = upnl == null || upnl === "" ? null : Number(upnl);
    const r = roe == null || roe === "" ? null : Number(roe);
    const protHud = chartProtectivePrice(base);
    if (hudEl) {
      hudEl.hidden = false;
      hudEl.innerHTML = `
        <span class="em6b-chart-hud-entry ${sideCls}">Вход · ${base.side === "long" ? "LONG" : base.side === "short" ? "SHORT" : "—"} · <strong>${fmtEntryPrice(base.entry_price)}</strong>${opened ? ` · ${ts(opened)}` : ""}</span>
        ${nwHud}
        <span class="em6b-chart-hud-trail">${protHud.label} <strong>${fmtEntryPrice(protHud.px)}</strong> · ${base.stop_hint || fmtStop(base)}</span>
        <span class="em6b-chart-hud-pnl ${pnlClass(u)}">${
          u != null && !Number.isNaN(u) ? `$${num(u)} (${pct(r)})` : "—"
        }</span>`;
    }
  }

  function paintTradePriceLines(base, mark) {
    const entry = Number(base.entry_price || 0);
    const showEntryMarks = canShowChartEntry(base);
    entryChartMarker = null;
    exitChartMarker = null;
    if (entry > 0 && (base.kind === "open" || base.kind === "closed")) {
      const isLong = base.side === "long";
      const title = isLong
        ? `Вход LONG ${fmtEntryPrice(entry)}`
        : `Вход SHORT ${fmtEntryPrice(entry)}`;
      addPriceLine(entry, ENTRY_MARKER_COLOR, title, { lineWidth: 2 });
      entryChartMarker = showEntryMarks
        ? buildEntryChartMarker(base, chartInterval)
        : null;
    }
    if (base.kind === "closed") {
      const exitPx = Number(base.exit_price || 0);
      if (exitPx > 0) {
        const color = closedExitMarkerColor(base);
        addPriceLine(exitPx, color, `Выход ${fmtEntryPrice(exitPx)}`, { lineWidth: 2 });
        exitChartMarker = buildExitChartMarker(base, chartInterval);
      }
      syncChartMarkers();
      return;
    }
    syncChartMarkers();
    if (mark > 0) addPriceLine(mark, "#58a6ff", "Mark");
    const prot = chartProtectivePrice(base);
    if (prot.px > 0) addPriceLine(prot.px, "#f97316", prot.label);
  }

  function chartCtxKey(base) {
    if (!base) return "";
    if (base.kind === "closed") {
      return `closed:${base.closed_id || closedRowKey(base)}`;
    }
    return `${base.kind || "x"}:${base.symbol || ""}`;
  }

  function applyDefaultChartIntervalForCtx(base) {
    const nw = isNwMode(lastData);
    if (
      nw &&
      (base.kind === "closed" ||
        base.kind === "open" ||
        entryNwSignalBarTs(base) > 0)
    ) {
      chartInterval = entryArrowInterval();
    } else if (nw && !isNwChartInterval(chartInterval)) {
      chartInterval = "60";
    }
  }

  function markChartSelectedRow(symbol, closedId) {
    document.querySelectorAll(".em6b-chart-selected").forEach((el) => el.classList.remove("em6b-chart-selected"));
    const cid = closedId != null ? closedId : selectedClosedId;
    if (cid) {
      const esc =
        typeof CSS !== "undefined" && CSS.escape
          ? CSS.escape(String(cid))
          : String(cid).replace(/"/g, '\\"');
      document
        .querySelectorAll(`tr.em6b-closed-row[data-closed-id="${esc}"]`)
        .forEach((el) => el.classList.add("em6b-chart-selected"));
    }
    if (!symbol) return;
    if (!cid) {
      document
        .querySelectorAll(
          `tr.em6b-open-row[data-symbol="${symbol}"], tr.em6b-cand-row[data-symbol="${symbol}"], li.em6b-cand-pick[data-symbol="${symbol}"]`
        )
        .forEach((el) => {
          el.classList.add("em6b-chart-selected");
        });
    }
  }

  function chartLiveCtx() {
    if (!selectedChartSymbol || !lastChartCtx) return null;
    const sym = selectedChartSymbol;
    if (lastChartCtx.kind === "closed" && lastChartCtx.symbol === sym) {
      const closed = findClosedTrade(
        sym,
        lastChartCtx.closed_id || selectedClosedId || closedRowKey(lastChartCtx)
      );
      return enrichChartCtx({ ...(closed || lastChartCtx), kind: "closed" });
    }
    const trade = findOpenTrade(sym);
    if (trade) {
      return enrichChartCtx({ ...lastChartCtx, ...trade, kind: "open" });
    }
    const cand = findCandidate(sym);
    if (cand) {
      return enrichChartCtx({ ...lastChartCtx, ...cand, kind: "candidate" });
    }
    return enrichChartCtx({ ...lastChartCtx, symbol: sym });
  }

  async function refreshChartCandlesOnly() {
    const chartWrap = document.getElementById("em6b-chart-wrap");
    if (
      !selectedChartSymbol ||
      !chartSeries ||
      chartFullPaintActive ||
      !chartWrap ||
      chartWrap.hidden
    ) {
      return;
    }
    const loadSeq = chartLoadSeq;
    const prevLen = lastCandleBars.length;
    const bars = await fetchCandles(selectedChartSymbol, chartInterval, false);
    if (loadSeq !== chartLoadSeq || chartFullPaintActive) return;
    if (isNwMode(lastData)) {
      for (const iv of NW_TF_PREFETCH) {
        if (iv !== chartInterval) {
          enqueueCandlePrefetch(selectedChartSymbol, iv, 0, true);
        }
      }
    }
    const live = bars.length ? bars : lastCandleBars;
    if (!live.length) return;
    if (bars.length) {
      applyCandleBarUpdates(bars);
      if (bars.length !== prevLen) {
        refitChartViewportAfterDataReset(bars.length ? bars : live);
      }
    } else if (live.length && chartApi) {
      refitChartViewportAfterDataReset(live);
    }
    applyStochasticOverlay(live);
    applyChartEmaOverlays(live, chartInterval);
    void applyM15Ema30Overlay(
      selectedChartSymbol,
      live,
      loadSeq,
      false,
      chartInterval
    );
    const base = chartLiveCtx();
    if (!base) return;
    lastChartCtx = base;
    const mark =
      Number(base.mark_price || 0) > 0
        ? Number(base.mark_price)
        : Number(live[live.length - 1].close);
    const entry = Number(base.entry_price || 0);
    const trailPx = chartTrailPrice(base);
    applyChartPriceFormat([
      entry,
      mark,
      trailPx,
      ...candlePriceSamples(live),
    ]);
    clearPriceLinesOnly();
    paintTradePriceLines(base, mark);
    refreshEntryNwArrowMarker(base, chartInterval);
    updateChartTradeHud(
      base,
      document.getElementById("em6b-chart-title"),
      document.getElementById("em6b-chart-hud")
    );
    syncEntryVerticalLine();
    if (isNwChartInterval(chartInterval)) {
      void applyNwSmootherOverlay(
        live,
        selectedChartSymbol,
        chartInterval,
        loadSeq,
        false
      );
    }
  }

  function scheduleChartRefreshFromSnapshot() {
    if (!selectedChartSymbol || !lastChartCtx) return;
    void refreshChartCandlesOnly();
  }

  function smaIndicatorPoints(points, period) {
    if (!points.length || period < 2) return points;
    const out = [];
    for (let i = period - 1; i < points.length; i++) {
      let s = 0;
      for (let j = i - period + 1; j <= i; j++) s += points[j].value;
      out.push({ time: points[i].time, value: s / period });
    }
    return out;
  }

  function stochasticFromBars(bars, kLen = 14, smoothK = 3, dLen = 3) {
    const raw = [];
    for (let i = 0; i < bars.length; i++) {
      if (i < kLen - 1) continue;
      let hh = -Infinity;
      let ll = Infinity;
      for (let j = i - kLen + 1; j <= i; j++) {
        hh = Math.max(hh, bars[j].high);
        ll = Math.min(ll, bars[j].low);
      }
      const v = hh <= ll ? 50 : ((bars[i].close - ll) / (hh - ll)) * 100;
      raw.push({ time: bars[i].time, value: v });
    }
    const kLine = smoothK > 1 ? smaIndicatorPoints(raw, smoothK) : raw;
    const dLine = smaIndicatorPoints(kLine, dLen);
    return { k: kLine, d: dLine };
  }

  function ensureStochasticSeries() {
    if (!chartApi || stochKSeries) return;
    stochKSeries = chartApi.addLineSeries({
      priceScaleId: "stoch",
      color: "#60a5fa",
      lineWidth: 2,
      title: "Stoch %K",
      priceLineVisible: false,
      lastValueVisible: true,
      autoscaleInfoProvider: () => ({ priceRange: { minValue: 0, maxValue: 100 } }),
    });
    stochDSeries = chartApi.addLineSeries({
      priceScaleId: "stoch",
      color: "#f97316",
      lineWidth: 1,
      title: "Stoch %D",
      priceLineVisible: false,
      lastValueVisible: true,
      autoscaleInfoProvider: () => ({ priceRange: { minValue: 0, maxValue: 100 } }),
    });
    try {
      chartApi.priceScale("stoch").applyOptions({
        autoScale: true,
        scaleMargins: { top: 0.8, bottom: 0.02 },
        borderVisible: false,
      });
      chartSeries.applyOptions({ scaleMargins: { top: 0.05, bottom: 0.24 } });
    } catch (_) {
      /* ignore */
    }
    stochPriceLines = [];
    for (const [price, title, color] of [
      [STOCH_SHORT_MIN, `short ≥${STOCH_SHORT_MIN}`, "rgba(239, 68, 68, 0.7)"],
      [STOCH_LONG_MAX, `long ≤${STOCH_LONG_MAX}`, "rgba(34, 197, 94, 0.7)"],
    ]) {
      try {
        stochPriceLines.push(
          stochKSeries.createPriceLine({
            price,
            color,
            lineWidth: 1,
            lineStyle: 2,
            axisLabelVisible: true,
            title,
          })
        );
      } catch (_) {
        /* ignore */
      }
    }
  }

  function applyStochasticOverlay(bars) {
    if (!chartApi || !chartSeries || !bars.length) return;
    ensureStochasticSeries();
    const { k, d } = stochasticFromBars(bars);
    const viewBars = chartOverlayViewBars(bars, chartInterval);
    stochKSeries.setData(trimSeriesToBars(k, viewBars));
    stochDSeries.setData(trimSeriesToBars(d, viewBars));
  }

  function syncChartTfButtons() {
    const wrap = document.getElementById("em6b-chart-wrap");
    if (!wrap) return;
    wrap.querySelectorAll(".em6b-iv-btn").forEach((b) => {
      b.classList.toggle("active", b.getAttribute("data-iv") === chartInterval);
    });
  }

  function bindChartTf() {
    const wrap = document.getElementById("em6b-chart-wrap");
    if (!wrap || wrap.dataset.tfBound) return;
    wrap.dataset.tfBound = "1";
    wrap.querySelectorAll(".em6b-iv-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const iv = btn.getAttribute("data-iv") || "60";
        if (iv === chartInterval) return;
        chartInterval = iv;
        syncChartTfButtons();
        if (lastChartCtx) showEm6Chart(lastChartCtx, true);
      });
    });
    syncChartTfButtons();
  }

  function priceAtStretch(ema, side, stretchPct) {
    const e = Number(ema);
    const s = Number(stretchPct);
    if (!e || e <= 0) return 0;
    if (side === "long") return e * (1 - s / 100);
    return e * (1 + s / 100);
  }

  /** Уникальные границы сетки в % отрыва (6, 6.25, 6.5 …). */
  function gridStretchLevels(ctx, bandRows) {
    const seen = new Set();
    const add = (v) => {
      const n = Number(v);
      if (Number.isFinite(n)) seen.add(Math.round(n * 10000) / 10000);
    };
    if (bandRows?.length) {
      bandRows.forEach((lv) => {
        add(lv.stretch_lo);
        add(lv.stretch_hi);
      });
    } else {
      for (const band of ctx.levels || []) {
        const lo = Array.isArray(band) ? band[0] : band.stretch_lo;
        const hi = Array.isArray(band) ? band[1] : band.stretch_hi;
        add(lo);
        add(hi);
      }
    }
    return [...seen].sort((a, b) => a - b);
  }

  function resizeChartEl(el) {
    if (!chartApi || !el) return;
    const w = el.clientWidth || el.parentElement?.clientWidth || 640;
    if (w > 0) chartApi.resize(w, CHART_HEIGHT);
    syncEntryVerticalLine();
  }

  function trimSeriesToBars(points, bars) {
    if (!points.length || !bars.length) return points;
    const t0 = timeSortKey(bars[0].time);
    const t1 = timeSortKey(bars[bars.length - 1].time);
    return points.filter((r) => {
      const k = timeSortKey(r.time);
      return k >= t0 && k <= t1;
    });
  }

  function applyChartDefaultView(barCount, entryTime, exitTime) {
    if (!chartApi || barCount <= 0) return;
    try {
      const lastIdx = barCount - 1;
      const vis = chartOpenVisibleBarCount(barCount);
      let from = Math.max(0, lastIdx - vis + 1);
      let to = lastIdx + CHART_RIGHT_MARGIN_BARS;
      const entryIdx = entryBarLogicalIndex(lastCandleBars, entryTime);
      const exitIdx = exitTime ? entryBarLogicalIndex(lastCandleBars, exitTime) : -1;
      if (entryIdx >= 0 && exitIdx >= 0) {
        const pad = Math.max(12, Math.min(40, Math.floor(vis / 5)));
        from = Math.max(0, Math.min(entryIdx, exitIdx) - pad);
        to = Math.min(lastIdx + CHART_RIGHT_MARGIN_BARS, Math.max(entryIdx, exitIdx) + pad);
      } else if (entryIdx >= 0 && entryIdx < from) {
        from = Math.max(0, entryIdx - Math.min(24, Math.floor(vis / 6)));
      }
      chartApi.timeScale().setVisibleLogicalRange({ from, to });
      chartApi.applyOptions({
        timeScale: {
          rightOffset: CHART_RIGHT_MARGIN_BARS,
          barSpacing: 7,
        },
      });
    } catch (_) {
      try {
        chartApi.timeScale().fitContent();
      } catch (_e) {
        /* ignore */
      }
    }
  }

  function applyVisiblePriceScale(bars, extraPrices) {
    if (!chartApi || !chartSeries || !bars.length) return;
    const visBars = chartOverlayViewBars(bars, chartInterval);
    const extras = (extraPrices || []).filter((p) => p > 0);
    chartSeries.applyOptions({
      autoscaleInfoProvider: () => {
        let lo = Infinity;
        let hi = -Infinity;
        for (const b of visBars) {
          lo = Math.min(lo, b.low);
          hi = Math.max(hi, b.high);
        }
        for (const p of extras) {
          lo = Math.min(lo, p);
          hi = Math.max(hi, p);
        }
        if (!Number.isFinite(lo) || !Number.isFinite(hi)) return null;
        const span = Math.max(hi - lo, hi * 0.008, 1e-12);
        const pad = span * 0.08;
        return { priceRange: { minValue: lo - pad, maxValue: hi + pad } };
      },
    });
    try {
      chartApi.priceScale("right").applyOptions({
        autoScale: true,
        scaleMargins: { top: 0.08, bottom: 0.12 },
      });
    } catch (_) {
      /* ignore */
    }
  }

  function syncChartViewport(el, bars, loadSeq, resetView, viewKey, extraPrices, entryTime, exitTime) {
    if (loadSeq !== chartLoadSeq || !chartApi) return;
    resizeChartEl(el);
    if (!resetView) return;
    applyVisiblePriceScale(bars, extraPrices);
    applyChartDefaultView(bars.length, entryTime, exitTime);
    chartViewKey = viewKey;
    requestAnimationFrame(() => {
      if (loadSeq !== chartLoadSeq) return;
      resizeChartEl(el);
      applyVisiblePriceScale(bars, extraPrices);
      applyChartDefaultView(bars.length, entryTime, exitTime);
      syncTradeVerticalLines();
    });
  }

  function ensureChart(el) {
    if (chartApi) {
      applyChartTimeScaleOptions();
      return;
    }
    el.innerHTML = "";
    const w = el.clientWidth || el.parentElement?.clientWidth || 640;
    chartApi = window.LightweightCharts.createChart(el, {
      width: w,
      height: CHART_HEIGHT,
      layout: { background: { color: "#0f1419" }, textColor: "#9aa4b2" },
      grid: { vertLines: { color: "#1e2834" }, horzLines: { color: "#1e2834" } },
      timeScale: chartTimeScaleOptions(),
      rightPriceScale: { borderColor: "#2c3544", autoScale: true },
      handleScroll: {
        mouseWheel: true,
        pressedMouseMove: true,
        horzTouchDrag: true,
        vertTouchDrag: true,
      },
      handleScale: {
        axisPressedMouseMove: { time: true, price: true },
        mouseWheel: true,
        pinch: true,
      },
    });
    chartSeries = chartApi.addCandlestickSeries({
      upColor: "#26a69a",
      downColor: "#ef5350",
      borderVisible: false,
      wickUpColor: "#26a69a",
      wickDownColor: "#ef5350",
    });
    emaChartSeries = {};
    const resize = () => {
      if (chartApi && el.clientWidth > 0) chartApi.resize(el.clientWidth, CHART_HEIGHT);
      syncEntryVerticalLine();
    };
    ensureChartVLineDom(el);
    if (typeof ResizeObserver !== "undefined") new ResizeObserver(resize).observe(el);
    requestAnimationFrame(resize);
  }

  function refitChartViewportAfterDataReset(bars) {
    if (!chartApi || !bars?.length) return;
    const entryTime =
      entryChartMarker?.time ||
      (lastChartCtx
        ? chartEntryBarTime(lastChartCtx, chartInterval)
        : 0) ||
      0;
    const exitTime =
      lastChartCtx?.kind === "closed"
        ? chartExitBarTime(lastChartCtx, chartInterval)
        : 0;
    try {
      const ts = chartApi.timeScale();
      const vr = ts.getVisibleLogicalRange();
      if (vr && bars.length > 0 && vr.to > bars.length + 2) {
        applyChartDefaultView(bars.length, entryTime, exitTime);
        return;
      }
      if (vr && bars.length > 0 && vr.from >= bars.length) {
        applyChartDefaultView(bars.length, entryTime, exitTime);
        return;
      }
    } catch (_) {
      /* ignore */
    }
    applyChartDefaultView(bars.length, entryTime, exitTime);
  }

  function applyCandleBarUpdates(bars) {
    if (!chartSeries || !bars.length) return;
    const prev = lastCandleBars;
    if (!prev.length) {
      chartSeries.setData(bars);
      lastCandleBars = bars;
      return;
    }
    const sameStart =
      timeSortKey(prev[0].time) === timeSortKey(bars[0].time);
    if (!sameStart || bars.length < prev.length) {
      chartSeries.setData(bars);
      lastCandleBars = bars;
      refitChartViewportAfterDataReset(bars);
      return;
    }
    if (bars.length === prev.length) {
      chartSeries.update(bars[bars.length - 1]);
    } else {
      for (let i = prev.length; i < bars.length; i += 1) {
        chartSeries.update(bars[i]);
      }
    }
    lastCandleBars = bars;
  }

  function clearPriceLinesOnly() {
    priceLines.forEach((pl) => {
      try {
        chartSeries.removePriceLine(pl);
      } catch (_) {
        /* ignore */
      }
    });
    priceLines = [];
  }

  async function fetchNwOverlay(symbol, interval) {
    const iv = String(interval || chartInterval);
    try {
      const q = new URLSearchParams({
        limit: String(CHART_FETCH_BARS_NW),
        interval: iv,
      });
      const resp = await fetch(
        `/api/em6-bybit/nw-chart/${encodeURIComponent(symbol)}?${q}`
      );
      if (!resp.ok) return null;
      return await resp.json();
    } catch (_) {
      return null;
    }
  }

  async function applyNwSmootherOverlay(bars, symbol, interval, loadSeq, force) {
    const iv = String(interval || chartInterval);
    const cacheKey = `${symbol}:${iv}`;
    const now = Date.now();
    if (
      !force &&
      nwSmootherSeries &&
      nwOverlayCacheKey === cacheKey &&
      nwOverlayFetchedAt > 0 &&
      now - nwOverlayFetchedAt < NW_OVERLAY_MS
    ) {
      syncChartMarkers();
      return;
    }
    const ov = await fetchNwOverlay(symbol, iv);
    nwOverlayFetchedAt = now;
    nwOverlayCacheKey = cacheKey;
    if (loadSeq !== chartLoadSeq || !chartApi || !chartSeries) return;
    if (!ov) {
      syncChartMarkers();
      return;
    }
    const lineTitle = ov.repaint
      ? `NW ${chartTfLabel(iv)} repaint`
      : `NW ${chartTfLabel(iv)} (как вход)`;
    if (!nwSmootherSeries) {
      nwSmootherSeries = chartApi.addLineSeries({
        color: NW_SMOOTHER_LINE_COLOR,
        lineWidth: NW_LINE_WIDTH,
        title: lineTitle,
        priceLineVisible: false,
        lastValueVisible: true,
        autoscaleInfoProvider: () => null,
      });
      lineSeries.push(nwSmootherSeries);
    } else {
      nwSmootherSeries.applyOptions({
        title: lineTitle,
        color: NW_SMOOTHER_LINE_COLOR,
        lineWidth: NW_LINE_WIDTH,
        lastValueVisible: true,
      });
    }
    const fullLine = (ov.smoother || [])
      .map((p) => ({
        time: candleTime(p.t, iv),
        value: Number(p.v),
      }))
      .filter((r) => r.time && Number.isFinite(r.value));
    const viewBars = chartOverlayViewBars(bars, iv);
    let nwLine = trimSeriesToBars(fullLine, viewBars);
    if (!nwLine.length && fullLine.length) {
      nwLine = trimSeriesToBars(fullLine, bars);
    }
    nwSmootherSeries.setData(nwLine);
    const byTime = new Map();
    for (const a of (ov.arrows || []).slice(-MAX_NW_ARROWS)) {
      const time = candleTime(a.bar_ts, iv);
      if (!time) continue;
      const key = typeof time === "object" ? JSON.stringify(time) : String(time);
      byTime.set(key, {
        time,
        position: a.side === "long" ? "belowBar" : "aboveBar",
        color: a.side === "long" ? "#22c55e" : "#ef4444",
        shape: a.side === "long" ? "arrowUp" : "arrowDown",
        size: NW_INDICATOR_ARROW_SIZE,
      });
    }
    nwArrowMarkers = filterMarkersForBars([...byTime.values()], bars);
    refreshEntryNwArrowMarker(lastChartCtx, iv);
    syncEntryVerticalLine();
    syncChartMarkers();
  }

  function clearOverlays() {
    nwArrowMarkers = [];
    entryNwArrowMarker = null;
    entryChartMarker = null;
    exitChartMarker = null;
    clearEntryVerticalLine();
    nwOverlayFetchedAt = 0;
    nwOverlayCacheKey = "";
    nwSmootherSeries = null;
    m15Ema30Series = null;
    for (const s of [stochKSeries, stochDSeries]) {
      if (!s) continue;
      try {
        chartApi.removeSeries(s);
      } catch (_) {
        /* ignore */
      }
    }
    stochKSeries = null;
    stochDSeries = null;
    stochPriceLines = [];
    lineSeries.forEach((s) => {
      try {
        chartApi.removeSeries(s);
      } catch (_) {
        /* ignore */
      }
    });
    lineSeries = [];
    priceLines.forEach((pl) => {
      try {
        chartSeries.removePriceLine(pl);
      } catch (_) {
        /* ignore */
      }
    });
    priceLines = [];
    clearChartEmaOverlays();
    if (chartSeries) {
      try {
        chartSeries.applyOptions({ scaleMargins: { top: 0.08, bottom: 0.12 } });
      } catch (_) {
        /* ignore */
      }
      syncChartMarkers();
    }
  }

  function addPriceLine(price, color, title, opts) {
    const p = Number(price);
    if (!chartSeries || !p || p <= 0) return;
    const o = opts || {};
    try {
      priceLines.push(
        chartSeries.createPriceLine({
          price: p,
          color,
          lineWidth: o.lineWidth ?? 1,
          lineStyle: o.lineStyle ?? 0,
          axisLabelVisible: o.axisLabelVisible !== false,
          title,
        })
      );
    } catch (_) {
      /* ignore */
    }
  }

  async function showEm6Chart(ctx, forceRefresh) {
    const wrap = document.getElementById("em6b-chart-wrap");
    const title = document.getElementById("em6b-chart-title");
    const el = document.getElementById("em6b-chart");
    if (!wrap || !el || !ctx || !window.LightweightCharts) return;
    const loadSeq = ++chartLoadSeq;
    chartFullPaintActive = true;
    const base = enrichChartCtx(ctx);
    lastChartCtx = base;
    selectedChartSymbol = base.symbol;
    if (base.kind === "closed") {
      selectedClosedId = base.closed_id || closedRowKey(base);
    } else {
      selectedClosedId = null;
    }
    markChartSelectedRow(base.symbol, selectedClosedId);
    bindChartTf();
    syncChartTfButtons();
    wrap.hidden = false;
    const kind =
      base.kind === "candidate"
        ? "претендент"
        : base.kind === "closed"
          ? "закрыта"
          : "позиция";
    const ctxKey = chartCtxKey(base);
    if (ctxKey !== lastChartCtxKey) {
      lastChartCtxKey = ctxKey;
      applyDefaultChartIntervalForCtx(base);
      syncChartTfButtons();
    }
    const tfLabel = chartTfLabel(chartInterval);
    const viewKey = `${base.symbol}:${chartInterval}`;
    const resetView = !!forceRefresh || viewKey !== chartViewKey;
    if (resetView) {
      clearTimeout(chartRefreshTimer);
      chartRefreshTimer = null;
    }

    ensureChart(el);
    if (chartApi && !chartScaleSubscribed) {
      chartScaleSubscribed = true;
      const ts = chartApi.timeScale();
      ts.subscribeVisibleLogicalRangeChange(() => {
        lastChartVisualRefresh = Date.now();
        syncEntryVerticalLine();
      });
      if (typeof ts.subscribeSizeChange === "function") {
        ts.subscribeSizeChange(() => syncEntryVerticalLine());
      }
    }
    applyChartTimeScaleOptions();
    const prevVisibleRange =
      !resetView && chartApi
        ? chartApi.timeScale().getVisibleLogicalRange()
        : null;

    const prefetchKey = `${base.symbol}:${chartInterval}`;
    const cachedBars = !forceRefresh && candleCache.get(prefetchKey);
    const keepBars =
      viewKey === chartViewKey && lastCandleBars.length > 0 ? lastCandleBars : null;

    if (resetView) {
      nwOverlayFetchedAt = 0;
      nwOverlayCacheKey = "";
      title.textContent = `${base.symbol} · ${base.side} · ${kind} · ${tfLabel}${
        cachedBars?.length || keepBars?.length ? " · …" : " · загрузка…"
      }`;
    } else {
      clearPriceLinesOnly();
    }

    const refresh = !!forceRefresh;
    const { bars, bars5 } = await fetchCandlesPair(base.symbol, chartInterval, refresh);
    if (loadSeq !== chartLoadSeq) {
      finishChartFullPaint(loadSeq);
      return;
    }

    const barsForChart =
      bars.length > 0
        ? bars
        : cachedBars?.length
          ? cachedBars
          : keepBars?.length
            ? keepBars
            : [];

    if (resetView && !barsForChart.length) {
      title.textContent = `${base.symbol} · ${base.side} · ${kind} · ${tfLabel} — нет свечей (обновите позже)`;
      finishChartFullPaint(loadSeq);
      return;
    }

    const plotBarsInitial = bars.length ? bars : barsForChart;
    if (resetView) {
      if (loadSeq !== chartLoadSeq) {
        finishChartFullPaint(loadSeq);
        return;
      }
      lastChartVisualRefresh = Date.now();
      clearOverlays();
      if (chartSeries && plotBarsInitial.length) {
        chartSeries.setData(plotBarsInitial);
        lastCandleBars = plotBarsInitial;
      }
      syncChartMarkers();
    }

    const showNwLine = isNwChartInterval(chartInterval);
    const upnlHint =
      base.kind === "open" && base.unrealised_pnl != null
        ? ` · uPnL $${num(base.unrealised_pnl)} (${pct(base.roe_pct)})`
        : "";
    const emaHint =
      chartInterval === "15"
        ? " · EMA50/100/200 · EMA30"
        : " · EMA50/100/200";
    title.textContent = `${base.symbol} · ${base.side} · ${kind} · ${tfLabel}${
      showNwLine ? " · NW" : " · сетка"
    }${emaHint}${upnlHint}`;
    if (!resetView && bars.length) {
      applyCandleBarUpdates(bars);
      lastCandleBars = bars;
    }
    const plotBars = bars.length ? bars : barsForChart;
    applyStochasticOverlay(plotBars);
    applyChartEmaOverlays(plotBars, chartInterval);
    void applyM15Ema30Overlay(
      base.symbol,
      plotBars,
      loadSeq,
      refresh || resetView,
      chartInterval
    );

    const mark =
      Number(base.mark_price || 0) > 0
        ? Number(base.mark_price)
        : Number(plotBars[plotBars.length - 1].close);

    let nwOverlayPending = showNwLine;
    if (!showNwLine) {
    const ema50Line = engineEmaLineData(plotBars, chartInterval, 50);
    const ema =
      ema50Line.length > 0
        ? Number(ema50Line[ema50Line.length - 1].value)
        : await resolveEma60(base.symbol, base, refresh);

    const side = base.side || "short";
    const bandRows = base.grid_levels?.length ? base.grid_levels : null;
    let stretches = gridStretchLevels(base, bandRows);
    if (!stretches.length && ema > 0) {
      const cur = stretchAtPrice(mark, ema);
      const peak = Number(base.peak_stretch) || cur;
      stretches = levelBandStretches(gridAnchorStretch(peak, cur));
    }
    if (stretches.length > CHART_GRID_LINE_CAP) {
      const step = Math.ceil(stretches.length / CHART_GRID_LINE_CAP);
      stretches = stretches.filter((_, i) => i % step === 0 || i === stretches.length - 1);
    }
    stretches.forEach((stretchPct) => {
      const p = priceAtStretch(ema, side, stretchPct);
      if (p > 0) addPriceLine(p, "rgba(160, 120, 255, 0.85)", `${stretchPct}%`);
    });
  }

    const entry = Number(base.entry_price || 0);
    const exitPx = base.kind === "closed" ? Number(base.exit_price || 0) : 0;
    const trailPx = base.kind === "closed" ? 0 : chartTrailPrice(base);
    applyChartPriceFormat([
      entry,
      exitPx,
      mark,
      trailPx,
      ...candlePriceSamples(plotBars),
    ]);
    paintTradePriceLines(base, mark);
    refreshEntryNwArrowMarker(base, chartInterval);
    const hudEl = document.getElementById("em6b-chart-hud");
    updateChartTradeHud(
      base,
      document.getElementById("em6b-chart-title"),
      hudEl
    );
    if (
      hudEl &&
      (base.kind === "open" || base.kind === "closed") &&
      isNwMode(lastData) &&
      isBotRuleEntry(base) &&
      entryNwSignalBarTs(base) <= 0
    ) {
      hudEl.hidden = false;
      hudEl.innerHTML += `<span class="em6b-chart-hud-warn">Нет bar_ts стрелки NW в журнале</span>`;
    }

    if (loadSeq !== chartLoadSeq) {
      finishChartFullPaint(loadSeq);
      return;
    }

    const scaleExtras =
      base.kind === "closed"
        ? [entry, exitPx].filter((p) => p > 0)
        : [entry, mark, trailPx];
    const entryBarT =
      entryChartMarker?.time || chartEntryBarTime(base, chartInterval) || 0;
    const exitBarT =
      base.kind === "closed" ? chartExitBarTime(base, chartInterval) || 0 : 0;
    if (resetView) {
      syncChartViewport(
        el,
        plotBars,
        loadSeq,
        true,
        viewKey,
        scaleExtras,
        entryBarT,
        exitBarT
      );
    } else if (prevVisibleRange) {
      try {
        chartApi.timeScale().setVisibleLogicalRange(prevVisibleRange);
      } catch (_) {
        /* ignore */
      }
    }
    syncEntryVerticalLine();

    if (nwOverlayPending) {
      void applyNwSmootherOverlay(
        plotBars,
        base.symbol,
        chartInterval,
        loadSeq,
        forceRefresh || resetView
      ).finally(() => finishChartFullPaint(loadSeq));
    } else {
      finishChartFullPaint(loadSeq);
    }
  }

  function openChartForSymbol(symbol) {
    if (!symbol) return;
    clearTimeout(chartRefreshTimer);
    chartRefreshTimer = null;
    selectedChartSymbol = symbol;
    const trade = findOpenTrade(symbol);
    if (trade) {
      if (entryNwSignalBarTs(trade) > 0) chartInterval = entryArrowInterval();
      showEm6Chart({ ...trade, kind: "open" }, false);
      return;
    }
    const cand = findCandidate(symbol);
    if (cand) {
      showEm6Chart({ ...cand, kind: "candidate" }, false);
      return;
    }
    showEm6Chart({ symbol, side: "—", kind: "candidate" }, false);
  }

  function bindChartHoverPrefetch(el, rowSel) {
    if (!el || el.dataset.prefetchBound) return;
    el.dataset.prefetchBound = "1";
    el.addEventListener(
      "pointerenter",
      (ev) => {
        const row = ev.target.closest(rowSel);
        if (!row) return;
        const sym = row.getAttribute("data-symbol");
        if (sym) prefetchChartForSymbols([sym], 1);
      },
      true
    );
  }

  function ensureEm6PickChartDelegation() {
    const root = document.getElementById("view-em6-bybit");
    if (!root || root.dataset.em6PickChartBound) return;
    root.dataset.em6PickChartBound = "1";
    root.addEventListener("click", (ev) => {
      const li = ev.target.closest("li.em6b-cand-pick");
      if (!li || !root.contains(li)) return;
      const sym = li.getAttribute("data-symbol");
      if (sym) openChartForSymbol(sym);
    });
    root.addEventListener("keydown", (ev) => {
      if (ev.key !== "Enter" && ev.key !== " ") return;
      const li = ev.target.closest("li.em6b-cand-pick");
      if (!li || !root.contains(li)) return;
      ev.preventDefault();
      const sym = li.getAttribute("data-symbol");
      if (sym) openChartForSymbol(sym);
    });
  }

  function bindChartClicks() {
    ensureEm6PickChartDelegation();
    const open = document.getElementById("em6b-open");
    if (open && !open.dataset.chartBound) {
      open.dataset.chartBound = "1";
      open.addEventListener("click", (ev) => {
        const tr = ev.target.closest("tr.em6b-open-row");
        if (!tr) return;
        openChartForSymbol(tr.getAttribute("data-symbol"));
      });
      bindChartHoverPrefetch(open, "tr.em6b-open-row");
    }
    const nb2OpenTbl = document.getElementById("em6b-nv2-open");
    if (nb2OpenTbl && !nb2OpenTbl.dataset.chartBound) {
      nb2OpenTbl.dataset.chartBound = "1";
      nb2OpenTbl.addEventListener("click", (ev) => {
        const tr = ev.target.closest("tr.em6b-open-row");
        if (!tr) return;
        openChartForSymbol(tr.getAttribute("data-symbol"));
      });
      bindChartHoverPrefetch(nb2OpenTbl, "tr.em6b-open-row");
    }
    const closedTbl = document.getElementById("em6b-closed");
    if (closedTbl && !closedTbl.dataset.chartBound) {
      closedTbl.dataset.chartBound = "1";
      closedTbl.addEventListener("click", (ev) => {
        const tr = ev.target.closest("tr.em6b-closed-row");
        if (!tr) return;
        const sym = tr.getAttribute("data-symbol");
        const closedId = tr.getAttribute("data-closed-id");
        const row = findClosedTrade(sym, closedId);
        if (row) {
          showEm6Chart(
            { ...row, kind: "closed", closed_id: closedId || closedRowKey(row) },
            true
          );
        } else {
          openChartForSymbol(sym);
        }
      });
      bindChartHoverPrefetch(closedTbl, "tr.em6b-closed-row");
    }
    const nb2ClosedTbl = document.getElementById("em6b-nv2-closed");
    if (nb2ClosedTbl && !nb2ClosedTbl.dataset.chartBound) {
      nb2ClosedTbl.dataset.chartBound = "1";
      nb2ClosedTbl.addEventListener("click", (ev) => {
        const tr = ev.target.closest("tr.em6b-closed-row");
        if (!tr) return;
        const sym = tr.getAttribute("data-symbol");
        const closedId = tr.getAttribute("data-closed-id");
        const row = findClosedTrade(sym, closedId);
        if (row) {
          showEm6Chart(
            { ...row, kind: "closed", closed_id: closedId || closedRowKey(row) },
            true
          );
        } else {
          openChartForSymbol(sym);
        }
      });
      bindChartHoverPrefetch(nb2ClosedTbl, "tr.em6b-closed-row");
    }
    const candTable = document.getElementById("em6b-candidates");
    if (candTable && !candTable.dataset.chartBound) {
      candTable.dataset.chartBound = "1";
      candTable.addEventListener("click", (ev) => {
        const tr = ev.target.closest("tr.em6b-cand-row");
        if (!tr) return;
        openChartForSymbol(tr.getAttribute("data-symbol"));
      });
      bindChartHoverPrefetch(candTable, "tr.em6b-cand-row");
    }
  }

  const OPEN_TABLE_SHELL_EXTRA = `<colgroup>
        <col class="col-o-sym"><col class="col-o-side"><col class="col-o-px"><col class="col-o-px">
        <col class="col-o-pnl"><col class="col-o-roe"><col class="col-o-sl"><col class="col-o-exc">
        <col class="col-o-exc"><col class="col-o-nom"><col class="col-o-mar"><col class="col-o-time"></colgroup>`;
  const OPEN_TABLE_SHELL = `${OPEN_TABLE_SHELL_EXTRA}<thead><tr>
        <th>Symbol</th><th>Сторона</th><th>Вход</th><th>Mark</th><th>uPnL</th><th>ROE</th>
        <th>Этап SL</th><th>Max PnL</th><th>Min PnL</th><th>Номинал</th><th>Маржа</th><th>Открыта</th></tr></thead><tbody></tbody>`;
  const CLOSED_TABLE_SHELL = `<colgroup>
        <col class="col-c-sym"><col class="col-c-side"><col class="col-c-px"><col class="col-c-px">
        <col class="col-c-pnl"><col class="col-c-roe"><col class="col-c-exc"><col class="col-c-exc">
        <col class="col-c-exit"><col class="col-c-src"><col class="col-c-time"><col class="col-c-time"></colgroup>
        <thead><tr>
        <th>Symbol</th><th>Стор.</th><th>Вход</th><th>Выход</th><th>PnL</th><th>ROE</th>
        <th>Макс</th><th>Мин</th><th>Усл. выхода</th><th>Ист.</th><th>Открыта</th><th>Закрыта</th></tr></thead><tbody></tbody>`;

  function syncClosedTradeTables(data) {
    if (!data) return;
    const closed = document.getElementById("em6b-closed");
    if (closed) {
      const closedSorted = [...(data.closed_trades || [])].sort((a, b) => {
        const tb = Number(b.closed_at) || 0;
        const ta = Number(a.closed_at) || 0;
        if (tb !== ta) return tb - ta;
        const sym = String(a.symbol || "").localeCompare(String(b.symbol || ""));
        if (sym !== 0) return sym;
        const ep =
          (Number(b.entry_price) || 0) - (Number(a.entry_price) || 0);
        if (ep !== 0) return ep;
        return (Number(b.pnl_usd) || 0) - (Number(a.pnl_usd) || 0);
      });
      patchTradeTable(
        closed,
        CLOSED_TABLE_SHELL,
        closedSorted,
        rowClosed,
        12,
        closedRowKey,
      );
    }
    const nb2Closed = document.getElementById("em6b-nv2-closed");
    if (nb2Closed) {
      const rows = [...(data.nb2_closed_trades || [])].sort((a, b) => {
        const tb = Number(b.closed_at) || 0;
        const ta = Number(a.closed_at) || 0;
        if (tb !== ta) return tb - ta;
        return String(a.symbol || "").localeCompare(String(b.symbol || ""));
      });
      patchTradeTable(nb2Closed, CLOSED_TABLE_SHELL, rows, rowClosed, 12, closedRowKey);
    }
    const nb3Closed = document.getElementById("em6b-nb3-closed");
    if (nb3Closed && data.summary?.nb3_enabled) {
      const rows = [...(data.nb3_closed_trades || [])].sort((a, b) => {
        const tb = Number(b.closed_at) || 0;
        const ta = Number(a.closed_at) || 0;
        if (tb !== ta) return tb - ta;
        return String(a.symbol || "").localeCompare(String(b.symbol || ""));
      });
      patchTradeTable(nb3Closed, CLOSED_TABLE_SHELL, rows, rowClosed, 12, closedRowKey);
    }
  }

  function syncOpenTradeTables(data) {
    if (!data) return;
    const open = document.getElementById("em6b-open");
    const nb2Open = document.getElementById("em6b-nv2-open");
    const nb3Open = document.getElementById("em6b-nb3-open");
    if (open) {
      const openSorted = [...(data.open_trades || [])].sort(
        (a, b) => (Number(b.opened_at) || 0) - (Number(a.opened_at) || 0),
      );
      patchTradeTable(open, OPEN_TABLE_SHELL, openSorted, rowOpen, 12);
      bindChartClicks();
      markChartSelectedRow(selectedChartSymbol);
    }
    if (nb2Open) {
      const rows = [...(data.nb2_open_trades || [])].sort(
        (a, b) => (Number(b.opened_at) || 0) - (Number(a.opened_at) || 0),
      );
      patchTradeTable(nb2Open, OPEN_TABLE_SHELL, rows, rowOpen, 12);
    }
    if (nb3Open) {
      const rows = [...(data.nb3_open_trades || [])].sort(
        (a, b) => (Number(b.opened_at) || 0) - (Number(a.opened_at) || 0),
      );
      patchTradeTable(nb3Open, OPEN_TABLE_SHELL, rows, rowOpen, 12);
    }
  }

  function renderTables(data) {
    const srcNote = document.getElementById("em6b-source-note");
    if (srcNote) {
      const src =
        data.summary?.data_source === "bybit"
          ? "Открытые позиции и uPnL — с Bybit Demo."
          : "Биржа недоступна — локальный журнал.";
      if (srcNote.textContent !== src) srcNote.textContent = src;
    }
    syncOpenTradeTables(data);
    const nb3Open = document.getElementById("em6b-nb3-open");
    if (nb3Open && data.summary?.nb3_enabled) {
      const rows = [...(data.nb3_open_trades || [])].sort(
        (a, b) => (Number(b.opened_at) || 0) - (Number(a.opened_at) || 0),
      );
      patchTradeTable(nb3Open, OPEN_TABLE_SHELL, rows, rowOpen, 12);
    }
    syncClosedTradeTables(data);
    bindChartClicks();
    markChartSelectedRow(selectedChartSymbol, selectedClosedId);
  }

  let lastChartCandleRefresh = 0;
  const CHART_CANDLE_POLL_MS = 5000;

  let snapshotApplyTimer = null;
  let snapshotPending = null;
  let lastFullSnapshotRenderAt = 0;
  let lastCandidatesRenderKey = "";
  let lastOpenStructureSig = "";
  let lastClosedStructureSig = "";

  function boardRenderKey(data) {
    const s = data?.summary || {};
    const cand = data?.candidates || [];
    const syms = cand.slice(0, 40).map((c) => `${c.symbol}:${c.side}`);
    const openSig = openTradesStructureSig(data?.open_trades);
    const closedSig = closedTradesStructureSig(data?.closed_trades);
    return [
      s.watch_count,
      s.watch_scan_in_progress,
      s.entry_scan_in_progress,
      s.watch_list_stale,
      (data?.candidate_columns || []).length,
      cand.length,
      filterH1Ema200PanelRows(data?.m30_ema200_priority_short_candidates || [])
        .length,
      filterH1Ema200PanelRows(data?.m30_ema200_priority_long_candidates || [])
        .length,
      (data?.volume_stair_candidates || []).length,
      (data?.h1_ema200_reclaim_long_candidates || []).length,
      (data?.h1_ema200_reclaim_short_candidates || []).length,
      (data?.amplitude_expand_candidates || []).length,
      (data?.amplitude_contract_candidates || []).length,
      (data?.opposite_candidates || []).length,
      syms.join("|"),
      expectedOpenCount(s),
      (data?.open_trades || []).length,
      openSig,
      (data?.closed_trades || []).length,
      closedSig,
    ].join(";");
  }

  function refreshTradeTablesIncremental(data) {
    const openSig = openTradesStructureSig(data?.open_trades);
    const closedSig = closedTradesStructureSig(data?.closed_trades);
    if (openSig !== lastOpenStructureSig) {
      lastOpenStructureSig = openSig;
      syncOpenTradeTables(data);
    } else {
      patchAllOpenTradeTables(data);
    }
    if (closedSig !== lastClosedStructureSig) {
      lastClosedStructureSig = closedSig;
    }
    syncClosedTradeTables(data);
  }

  function onSnapshot(payload) {
    const raw = payload && payload.data ? payload.data : payload;
    if (!raw?.summary) return;
    if (!lastData) {
      applyTradingTick(raw);
      return;
    }
    applyEngineLayerFromWs(lastData, raw);
    preserveUiScroll(() => {
      const renderKey = boardRenderKey(lastData);
      if (renderKey !== lastCandidatesRenderKey) {
        lastCandidatesRenderKey = renderKey;
        renderM30Ema200PriorityShort(lastData);
        renderM30Ema200PriorityLong(lastData);
        renderCandidates(lastData);
      }
    });
  }

  window.em6Bybit = {
    onSnapshot,
    onTab() {
      initEm6BoardShells();
      startEm6CandleWarmLoop();
      startEm6DashboardPoll();
    },
  };

  initEm6BoardShells();
  startEm6CandleWarmLoop();
  startEm6DashboardPoll();
})();
