/* 观市 · A股风险监测平台 — 前端逻辑
 * 数据来源：../site_data.js（由 build_site.py 生成，全部为真实抓取数据）
 */
(function () {
  'use strict';

  var D = window.__ASHARE_DATA__;
  var $ = function (id) { return document.getElementById(id); };
  var COLORS = { up: '#d92b2b', down: '#159a5a', accent: '#2563eb', muted: '#8b95a4',
                 grid: '#eef1f5', text: '#5b6675', ma5: '#e8912d', ma10: '#2563eb',
                 ma20: '#9333ea', ma60: '#0d9488', boll: '#94a3b8' };

  /* ---------- 工具 ---------- */
  function esc(s) { return String(s == null ? '—' : s).replace(/[&<>"]/g, function (c) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }
  function num(v, d) { if (v == null) return '—'; return Number(v).toFixed(d == null ? 2 : d); }
  function pct(v, d) { if (v == null) return '—'; var n = Number(v);
    return (n > 0 ? '+' : '') + n.toFixed(d == null ? 2 : d) + '%'; }
  function cls(v) { return v > 0 ? 'up' : v < 0 ? 'down' : 'flat'; }
  function pctHtml(v, d) { return '<span class="' + cls(v) + '">' + pct(v, d) + '</span>'; }
  function colorOf(v) { return v > 0 ? COLORS.up : v < 0 ? COLORS.down : COLORS.muted; }
  function fmtVol(v) { if (v == null) return '—'; if (v >= 1e8) return (v/1e8).toFixed(2)+'亿';
    if (v >= 1e4) return (v/1e4).toFixed(1)+'万'; return Number(v).toFixed(0); }
  function fmtMoney(v) { if (v == null) return '—'; var a = Math.abs(v); var s = v < 0 ? '-' : '';
    if (a >= 1e8) return s + (a/1e8).toFixed(2) + '亿'; if (a >= 1e4) return s + (a/1e4).toFixed(0) + '万';
    return s + a.toFixed(0); }

  if (!D) {
    document.body.innerHTML = '<div style="max-width:640px;margin:80px auto;padding:24px;' +
      'font-family:sans-serif;color:#182230"><h1>数据未加载</h1>' +
      '<p>请先在项目根目录运行 <code>python build_site.py</code> 生成网站数据，再刷新本页。</p></div>';
    return;
  }

  /* ---------- Canvas 图表引擎 ---------- */
  function setupCanvas(canvas) {
    var rect = canvas.getBoundingClientRect();
    var dpr = window.devicePixelRatio || 1;
    var w = Math.max(1, Math.round(rect.width)), h = Math.max(1, Math.round(rect.height));
    canvas.width = w * dpr; canvas.height = h * dpr;
    var ctx = canvas.getContext('2d'); ctx.scale(dpr, dpr);
    return { ctx: ctx, w: w, h: h };
  }
  function line(ctx, x1, y1, x2, y2, color, width) {
    ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2);
    ctx.strokeStyle = color; ctx.lineWidth = width || 1; ctx.stroke();
  }
  function text(ctx, str, x, y, color, align, size) {
    ctx.fillStyle = color || COLORS.text; ctx.font = (size || 10) + 'px -apple-system,sans-serif';
    ctx.textAlign = align || 'left'; ctx.textBaseline = 'middle'; ctx.fillText(str, x, y);
  }
  function gridLines(ctx, plot, rows, scaleFn) {
    for (var i = 0; i <= 4; i++) {
      var y = plot.top + plot.h * i / 4;
      line(ctx, plot.left, y, plot.left + plot.w, y, COLORS.grid, 1);
      var v = scaleFn(1 - i / 4);
      text(ctx, v, plot.left + plot.w + 5, y, COLORS.muted, 'left', 10);
    }
  }
  function timeAxis(ctx, plot, series) {
    var n = series.length; if (!n) return;
    var idxs = [0, Math.floor(n/3), Math.floor(2*n/3), n-1];
    idxs.forEach(function (i) {
      var x = plot.left + plot.w * (n === 1 ? 0.5 : i / (n - 1));
      text(ctx, series[i].d.slice(5), x, plot.top + plot.h + 14, COLORS.muted, 'center', 10);
    });
  }
  function dateRangeMin(series, key) {
    var r = series.map(function (s) { return s[key]; }).filter(function (v) { return v != null; });
    return r.length ? Math.min.apply(null, r) : null;
  }
  function dateRangeMax(series, key) {
    var r = series.map(function (s) { return s[key]; }).filter(function (v) { return v != null; });
    return r.length ? Math.max.apply(null, r) : null;
  }

  // K线图
  function drawKline(canvasId, series, opts) {
    var c = $(canvasId); if (!c) return;
    var pc = setupCanvas(c), ctx = pc.ctx, W = pc.w, H = pc.h;
    ctx.clearRect(0, 0, W, H);
    var showBoll = opts && opts.boll;
    var padL = 8, padR = 58, padT = 12, padB = 26;
    var plot = { left: padL, top: padT, w: W - padL - padR, h: H - padT - padB - 78 };
    var volTop = plot.top + plot.h + 30, volH = 48;
    var min = Infinity, max = -Infinity;
    series.forEach(function (s) {
      [s.l, s.h].forEach(function (v) { if (v != null) { min = Math.min(min, v); max = Math.max(max, v); } });
      if (showBoll) { [s.bu, s.bl].forEach(function (v) { if (v != null) { min = Math.min(min, v); max = Math.max(max, v); } }); }
    });
    if (!isFinite(min)) return;
    var range = max - min || 1; min -= range * 0.04; max += range * 0.04; range = max - min;
    var y = function (v) { return plot.top + plot.h - (v - min) / range * plot.h; };
    var n = series.length, step = plot.w / n;
    var bw = Math.max(1, Math.min(8, step * 0.62));
    var X = function (i) { return plot.left + step * (i + 0.5); };

    gridLines(ctx, plot, series, function (t) { return (min + range * t).toFixed(1); });

    // 布林带
    if (showBoll) {
      ['bu', 'bm', 'bl'].forEach(function (k) {
        ctx.beginPath(); var started = false;
        series.forEach(function (s, i) { if (s[k] == null) return;
          if (!started) { ctx.moveTo(X(i), y(s[k])); started = true; } else ctx.lineTo(X(i), y(s[k])); });
        ctx.strokeStyle = COLORS.boll; ctx.lineWidth = 1; ctx.setLineDash([3, 3]); ctx.stroke(); ctx.setLineDash([]);
      });
    }
    // 均线
    [['ma5', COLORS.ma5], ['ma10', COLORS.ma10], ['ma20', COLORS.ma20], ['ma60', COLORS.ma60]].forEach(function (p) {
      ctx.beginPath(); var started = false;
      series.forEach(function (s, i) { if (s[p[0]] == null) return;
        if (!started) { ctx.moveTo(X(i), y(s[p[0]])); started = true; } else ctx.lineTo(X(i), y(s[p[0]])); });
      ctx.strokeStyle = p[1]; ctx.lineWidth = 1.3; ctx.stroke();
    });
    // K线
    series.forEach(function (s, i) {
      if (s.o == null || s.c == null) return;
      var x = X(i), up = s.c >= s.o, col = up ? COLORS.up : COLORS.down;
      line(ctx, x, y(s.h), x, y(s.l), col, 1);
      var top = y(Math.max(s.o, s.c)), bot = y(Math.min(s.o, s.c));
      ctx.fillStyle = up ? COLORS.up : col;
      ctx.fillRect(x - bw/2, top, bw, Math.max(1, bot - top));
    });
    // 成交量
    var vmax = 0; series.forEach(function (s) { if (s.v != null) vmax = Math.max(vmax, s.v); });
    if (vmax > 0) {
      line(ctx, plot.left, volTop + volH, plot.left + plot.w, volTop + volH, COLORS.grid, 1);
      series.forEach(function (s, i) {
        if (s.v == null) return;
        var h = s.v / vmax * volH, up = s.c >= s.o;
        ctx.fillStyle = up ? 'rgba(217,43,43,.55)' : 'rgba(21,154,90,.55)';
        ctx.fillRect(X(i) - bw/2, volTop + volH - h, bw, h);
      });
      text(ctx, '成交量', plot.left, volTop - 4, COLORS.muted, 'left', 10);
    }
    timeAxis(ctx, plot, series);
  }

  // 通用指标折线图（MACD柱+DIF/DEA、RSI、KDJ、ATR）
  function drawIndicator(canvasId, series, type) {
    var c = $(canvasId); if (!c) return;
    var pc = setupCanvas(c), ctx = pc.ctx, W = pc.w, H = pc.h;
    ctx.clearRect(0, 0, W, H);
    var plot = { left: 8, top: 10, w: W - 58, h: H - 34 };
    var n = series.length, X = function (i) { return plot.left + plot.w * (i + 0.5) / n; };
    var step = plot.w / n;

    function axis(min, max, ticks) {
      for (var i = 0; i <= ticks; i++) {
        var yy = plot.top + plot.h * i / ticks;
        line(ctx, plot.left, yy, plot.left + plot.w, yy, COLORS.grid, 1);
        text(ctx, (max - (max-min)*i/ticks).toFixed(1), plot.left + plot.w + 5, yy, COLORS.muted, 'left', 9);
      }
    }
    function poly(keys, colors, min, max) {
      var y = function (v) { return plot.top + plot.h - (v - min) / (max - min || 1) * plot.h; };
      keys.forEach(function (k, ki) {
        ctx.beginPath(); var st = false;
        series.forEach(function (s, i) { if (s[k] == null) return;
          if (!st) { ctx.moveTo(X(i), y(s[k])); st = true; } else ctx.lineTo(X(i), y(s[k])); });
        ctx.strokeStyle = colors[ki]; ctx.lineWidth = 1.3; ctx.stroke();
      });
      return y;
    }

    if (type === 'macd') {
      var vals = []; series.forEach(function (s) { [s.dif, s.dea, s.hist].forEach(function (v) { if (v != null) vals.push(v); }); });
      if (!vals.length) return;
      var mx = Math.max.apply(null, vals), mn = Math.min.apply(null, vals);
      var m = Math.max(Math.abs(mx), Math.abs(mn)) * 1.15 || 1;
      axis(-m, m, 4);
      var y0 = plot.top + plot.h/2;
      series.forEach(function (s, i) { if (s.hist == null) return; var col = s.hist >= 0 ? COLORS.up : COLORS.down;
        var yy = plot.top + plot.h - (s.hist + m) / (2*m) * plot.h;
        ctx.fillStyle = col; ctx.fillRect(X(i)-Math.max(0.5,step*0.3), Math.min(y0,yy),
          Math.max(1, step*0.6), Math.max(1, Math.abs(yy-y0))); });
      poly(['dif','dea'], ['#e8912d', '#2563eb'], -m, m);
      timeAxis(ctx, plot, series);
    } else if (type === 'rsi') {
      axis(0, 100, 4);
      line(ctx, plot.left, plot.top + plot.h*0.2, plot.left+plot.w, plot.top+plot.h*0.2, '#f3b8b8', 1);
      poly(['rsi6','rsi12'], ['#9333ea', '#2563eb'], 0, 100);
      timeAxis(ctx, plot, series);
    } else if (type === 'kdj') {
      axis(0, 100, 4);
      poly(['k','kd','j'], ['#e8912d', '#2563eb', '#9333ea'], 0, 100);
      timeAxis(ctx, plot, series);
    } else if (type === 'atr') {
      var av = series.map(function (s) { return s.atrp; }).filter(function (v) { return v != null; });
      if (!av.length) return;
      var am = Math.max.apply(null, av) * 1.1 || 1;
      axis(0, am, 4);
      poly(['atrp'], ['#0d9488'], 0, am);
      timeAxis(ctx, plot, series);
    }
  }

  /* ---------- 状态 ---------- */
  var state = { index: '000001', sectorPeriod: 'pct_change', boll: false };

  /* ---------- 视图渲染 ---------- */
  function renderHeader() {
    var d = D.meta.generated_at.replace('T', ' ').slice(0, 19);
    $('footTime').textContent = '数据生成时间：' + d + ' ｜ 图表展示最近 ' + D.meta.chart_days + ' 个交易日';
    var a = D.overview.alert;
    var date = a ? a.data_date : '—';
    $('overview-asof').innerHTML = '行情数据截止 <b>' + esc(date) + '</b>';
    var p = $('dataStatus');
    p.className = 'status-pill ok';
    p.querySelector('span:last-child').textContent = '数据正常 · ' + esc(date);
  }

  function renderOverview() {
    var a = D.overview.alert; if (!a) return;
    var o = a.overall, lvNum = ({'一级':1,'二级':2,'三级':3,'四级':4}[o.level] || 1);
    var color = ['', COLORS.down, '#d98a00', '#e2621a', COLORS.up][lvNum];
    $('heroLevel').textContent = o.level + ' · ' + o.name;
    $('heroLevel').className = 'hero-level level-l' + lvNum;
    $('heroDesc').textContent = o.description + (a.delta_1d != null ?
      (' 较上一交易日' + (a.delta_1d > 0 ? '上升' + a.delta_1d : '下降' + Math.abs(a.delta_1d)) + '分。') : '');
    $('heroScore').textContent = o.score;
    $('heroScore').style.color = color;
    var arc = $('scoreArc');
    arc.setAttribute('stroke', color);
    setTimeout(function () { arc.setAttribute('stroke-dashoffset', String(326.7 * (1 - o.score/100))); }, 60);

    // 评分分项
    var cats = a.categories || {}, html = '';
    Object.keys(cats).forEach(function (k) {
      var c = cats[k], sc = Number(c.score || 0), mx = Number(c.weight || 100);
      var pctv = Math.max(0, Math.min(100, sc / mx * 100));
      var cColor = pctv < 30 ? COLORS.down : pctv < 60 ? '#d98a00' : COLORS.up;
      var note = (c.items || []).filter(function (it) { return it.score > 0; })
        .map(function (it) { return it.name; }).slice(0, 2).join('、') || '未触发';
      html += '<div class="score-bar-item"><div class="sbi-top"><b>' + esc(c.name) + '</b>' +
        '<span>' + sc.toFixed(1) + ' / ' + mx + '</span></div>' +
        '<div class="bar-track"><div class="bar-fill" style="width:' + pctv + '%;background:' + cColor + '"></div></div>' +
        '<div class="sbi-note">' + esc(note) + '</div></div>';
    });
    $('scoreBars').innerHTML = html;

    // 六大指数
    var ih = '';
    Object.keys(D.indices).forEach(function (code) {
      var x = D.indices[code], l = x.last, r = x.returns;
      var chg = l.pct != null ? l.pct : (function () {
        var s = x.series; if (s.length < 2) return null;
        return (s[s.length-1].c / s[s.length-2].c - 1) * 100; })();
      var below20 = x.indicators.ma20 != null && l.close < x.indicators.ma20;
      var below60 = x.indicators.ma60 != null && l.close < x.indicators.ma60;
      ih += '<div class="index-card" data-code="' + code + '">' +
        '<div class="ic-top"><span class="ic-name">' + esc(x.short) + '</span><span class="ic-code">' + code + '</span></div>' +
        '<div class="ic-price">' + num(l.close) + '</div>' +
        '<div class="ic-chg ' + cls(chg) + '">' + pct(chg) + '</div>' +
        '<div class="ic-returns"><span>5日 <b class="' + cls(r.d5) + '">' + pct(r.d5) + '</b></span>' +
        '<span>20日 <b class="' + cls(r.d20) + '">' + pct(r.d20) + '</b></span></div>' +
        '<div class="ic-ma">收盘位于MA20' + (below20 ? '<span class="down">下方</span>' : '<span class="up">上方</span>') +
        ' · MA60' + (below60 ? '<span class="down">下方</span>' : '<span class="up">上方</span>') + '</div></div>';
    });
    $('overviewIndices').innerHTML = ih;
    Array.prototype.forEach.call($('overviewIndices').querySelectorAll('.index-card'), function (el) {
      el.addEventListener('click', function () { switchView('indices'); selectIndex(el.dataset.code); });
    });

    // 诊断
    $('diagnosis').textContent = D.overview.diagnosis || '暂无诊断报告';

    // 板块情景 + 缩略
    var scs = a.board_scenarios || [];
    $('overviewScenarios').innerHTML = scs.length ? scs.map(function (s) {
      return '<div class="sc-item' + (s.level === '警戒' ? ' high' : '') + '">' +
        '<div class="sc-title">情景' + esc(s.scenario) + '：' + esc(s.title) + '</div>' +
        '<div class="sc-ev">' + esc(s.evidence) + '</div></div>'; }).join('')
      : '<div class="sc-none">当前未触发预设的板块风险情景（科技先弱 / 权重托指数 / 多板块同步走弱 / 防御占优）。</div>';
    var boards = (D.sectors.boards || []).slice().sort(function (a1,b1) { return (b1.pct_change||0)-(a1.pct_change||0); });
    var top = boards.slice(0,5).concat(boards.slice(-5));
    $('boardMini').innerHTML = top.map(function (b) {
      var v = b.pct_change || 0, w = Math.min(100, Math.abs(v)/5*100);
      return '<div class="bm-row"><span class="bm-name">' + esc(b.name) + '</span>' +
        '<span class="bm-bar"><span class="bm-bar-inner" style="width:' + w + '%;background:' + colorOf(v) + '"></span></span>' +
        '<span class="bm-val ' + cls(v) + '">' + pct(v) + '</span></div>'; }).join('');
  }

  /* ---------- 盘中/收盘确认信号状态（任务书第九条第4点） ---------- */
  function renderSignalStatus() {
    var el = $('signalStatus'); if (!el) return;
    var ss = (D.meta || {}).signal_status;
    if (!ss) { el.style.display = 'none'; return; }
    var q = ss.quote || {}, c = ss.confirmed || {};
    el.innerHTML = '<div class="ss-title">信号属性说明 · 盘中临时与收盘确认分开</div>' +
      '<div><span class="ss-tag ss-intraday">盘中临时</span>' + esc(q.note || '') + '</div>' +
      '<div style="margin-top:3px"><span class="ss-tag ss-confirmed">收盘确认</span>' + esc(c.note || '') + '</div>' +
      '<div style="margin-top:4px;color:#7a6224">' + esc(ss.rule || '') + '</div>';
  }

  /* ---------- 市场周期与拐点（第二阶段新增） ---------- */
  function cycleData() { return D.cycle || null; }

  function stagePill(stage, sub) {
    var s = (stage || '').replace('S', '');
    return '<span class="tag tag-auto">阶段' + esc(s) + (sub ? ' · ' + esc(sub) : '') + '</span>';
  }

  function renderCycleCard() {
    var c = cycleData(); if (!c || !c.market) return;
    var m = c.market;
    if (m.status !== 'ok') {
      $('cycleStage').textContent = '信号不足，暂无法判断';
      $('cycleSummary').textContent = m.message || '';
      return;
    }
    $('cycleStage').textContent = m.stage_name || '—';
    $('cycleSummary').textContent = (m.stage_summary || '') + '  ' + (m.note || '');
    $('cycleTopScore').textContent = m.top_score;
    $('cycleTopLevel').textContent = m.top_level || '';
    $('cycleBottomScore').textContent = m.bottom_score;
    $('cycleBottomLevel').textContent = m.bottom_level || '';
    // 分数颜色：顶部越高越红，底部越高越绿（涨跌含义不同，用中性色）
    $('cycleTopScore').style.color = m.top_score >= 50 ? COLORS.up : m.top_score >= 25 ? '#d98a00' : COLORS.down;
    $('cycleBottomScore').style.color = COLORS.accent;
    $('cycleEvidence').innerHTML = (m.evidence_lines || []).map(function (x) {
      return '<li>' + esc(x) + '</li>'; }).join('') || '<li>暂无可追溯依据</li>';
    // 当前判断：用阶段+子状态自然表述
    var subs = (m.bottom_subs || []).join('、');
    var types = (m.top_types || []).map(function (t) {
      return t.indexOf('A_') === 0 ? '超买型顶部' : t.indexOf('B_') === 0 ? '反弹失败型顶部' : '其他动能衰减';
    }).join('、');
    var judge = '市场可能正在从当前技术状态演化；' +
      (subs ? '部分指数处于' + subs + '阶段。' : '') +
      (types ? '顶部类型：' + types + '。' : '') +
      '底部机会评分不等于立即买入，趋势确认通常发生在最低点之后。';
    $('cycleJudgement').textContent = judge;
    $('cycleWatch').innerHTML = (m.watch_next || []).map(function (x) {
      return '<li>' + esc(x) + '</li>'; }).join('');

    // 今天我最应该关注什么：优先用新加入的当日焦点（情景/板块），否则退回观察清单
    var focus = [];
    var sc = (D.scenario || {}).indices || {};
    var lead = D.sector_lead || {};
    // 1) 从情景里取当前最相关的风险升级条件（取首个指数即可，避免罗列）
    var firstSc = null;
    for (var k in sc) { if (sc[k] && sc[k].scenario && !sc[k].scenario.insufficient) { firstSc = sc[k].scenario; break; } }
    if (firstSc && firstSc.scenarios && firstSc.scenarios[0]) {
      focus.push(firstSc.scenarios[0]['if']);
    }
    // 2) 板块横截面的关键变化（上涨占比、领先止跌）
    if (lead.breadth) {
      focus.push('板块上涨 ' + lead.breadth.up + '/' + lead.breadth.total +
                 '（' + lead.breadth.up_ratio + '%），' +
                 (lead.breadth.up_ratio >= 60 ? '普涨' : lead.breadth.up_ratio <= 40 ? '普跌' : '分化'));
    }
    if (lead.rebound_leaders && lead.rebound_leaders.length) {
      focus.push('率先止跌板块：' + lead.rebound_leaders.slice(0, 3).map(function (x) { return x.name; }).join('、'));
    }
    // 3) 补足观察清单
    for (var j = 0; j < (m.watch_next || []).length && focus.length < 5; j++) {
      var w = m.watch_next[j];
      if (focus.indexOf(w) < 0) focus.push(w);
    }
    $('cycleFocus').innerHTML = '<div class="cf-title">今天我最应该关注什么（每日提炼，最多5条）</div>' +
      (focus.length ? focus.slice(0, 5).map(function (x, i) { return (i + 1) + '. ' + esc(x); }).join('<br>')
                    : '当前无特别突出的变化，按既定观察清单跟踪即可。');
    var cred = m.credibility || {};
    $('cycleFoot').textContent = '数据日期 ' + esc(m.date || '—') +
      ' · 可信度：' + esc(cred.level || '未标注') +
      ' · ' + (cred.amount_available ? '成交额已接入' : '成交额缺失，量价项未计入') +
      ' · 判定为技术状态组合，非涨跌预测。';
  }

  function renderCycleDetail() {
    var c = cycleData(); if (!c) return;
    var m = c.market || {};
    $('cycle-asof').innerHTML = '数据截止 <b>' + esc(m.date || '—') + '</b>';
    $('cycleDetailStage').textContent = m.stage_name || '信号不足，暂无法判断';
    $('cycleDetailSummary').textContent = m.stage_summary || (m.message || '');
    $('cycleDetailTop').textContent = m.top_score != null ? m.top_score : '—';
    $('cycleDetailTopLevel').textContent = m.top_level || '';
    $('cycleDetailBottom').textContent = m.bottom_score != null ? m.bottom_score : '—';
    $('cycleDetailBottomLevel').textContent = m.bottom_level || '';
    $('cycleDetailNote').textContent = m.note || '';

    // 阶段分布横条
    var dist = m.stage_distribution || {}, total = 0;
    Object.keys(dist).forEach(function (k) { total += dist[k]; });
    var names = { S1:'上涨趋势', S2:'顶部风险累积', S3:'下跌趋势形成', S4:'下跌加速恐慌', S5:'底部观察反弹', S6:'底部确认修复' };
    $('cycleStageBars').innerHTML = Object.keys(dist).sort().map(function (k) {
      var w = total ? (dist[k] / total * 100) : 0;
      return '<div class="cycle-stage-bar"><span class="csb-name">' + esc(names[k] || k) + '</span>' +
        '<span class="csb-track"><span class="csb-fill" style="width:' + w + '%"></span></span>' +
        '<span class="csb-num">' + dist[k] + '</span></div>'; }).join('');

    // 各指数明细表
    var rows = '';
    Object.keys(c.indices || {}).forEach(function (code) {
      var x = c.indices[code], ev = x.evidence || {};
      var f = ev.key_facts || {};
      rows += '<tr><td>' + esc(x.name) + '<br><span class="hint">' + code + '</span></td>' +
        '<td>' + esc(ev.stage_name || '—') + '</td>' +
        '<td>' + esc(ev.top_score != null ? ev.top_score : '—') + '</td>' +
        '<td>' + esc(ev.bottom_score != null ? ev.bottom_score : '—') + '</td>' +
        '<td>' + (f.below_ma20_days ? '连续' + f.below_ma20_days + '日破MA20' : '—') +
        (f.macd_top_div_recent5 ? '<br>顶背离' : '') +
        (f.macd_bottom_div_recent10 ? '<br>底背离' : '') + '</td>' +
        '<td>' + (f.rsi6 != null ? 'RSI6 ' + f.rsi6 : '—') + '</td></tr>';
    });
    $('cycleIndexTable').innerHTML = '<thead><tr><th>指数</th><th>阶段</th><th>顶部分</th><th>底部分</th><th>关键事实</th><th>动能</th></tr></thead><tbody>' + rows + '</tbody>';

    // 信号通俗解释：挑当前触发的关键信号
    var explains = [];
    Object.keys(c.indices || {}).forEach(function (code) {
      var ev = c.indices[code].evidence || {}, f = ev.key_facts || {};
      if (f.macd_top_div_recent5) explains.push({
        name: 'MACD顶背离（' + c.indices[code].name + '）',
        what: '指数价格创阶段新高，但MACD的DIF没有同步创新高。',
        mean: '上涨动能可能减弱，市场可能进入顶部风险累积阶段。',
        risk: '中等', watch: '是否跌破MA20，成交量是否放大，上涨家数是否下降。' });
      if (f.macd_bottom_div_recent10) explains.push({
        name: 'MACD底背离（' + c.indices[code].name + '）',
        what: '指数价格创阶段新低，但DIF没有同步创新低。',
        mean: '下跌动能可能衰减，但底背离本身不等于见底。',
        risk: '中等', watch: '是否出现低位金叉、能否站回MA5/MA10、宽度是否改善。' });
      if (f.macd_golden) explains.push({
        name: 'MACD金叉（' + c.indices[code].name + '）',
        what: 'DIF上穿DEA。',
        mean: '短期动能改善，但金叉不等于买点，下跌途中也会反复金叉。',
        risk: '偏低', watch: '是否站上MA20、MA20是否转上、回踩是否守住。' });
    });
    if (!explains.length) explains.push({
      name: '当前无突出拐点信号', what: '六大指数未触发顶/底背离或金叉。',
      mean: '市场处于延续状态，缺乏拐点证据。', risk: '低',
      watch: '关注是否出现顶背离或底背离、MA20斜率变化。' });
    $('cycleExplain').innerHTML = explains.slice(0, 8).map(function (e) {
      return '<div class="explain-item"><div class="ex-head">' + esc(e.name) + '</div>' +
        '<div class="explain-row"><span class="ex-k">发生了什么：</span><span>' + esc(e.what) + '</span></div>' +
        '<div class="explain-row"><span class="ex-k">意味着什么：</span><span>' + esc(e.mean) + '</span></div>' +
        '<div class="explain-row"><span class="ex-k">目前风险：</span><span class="ex-risk">' + esc(e.risk) + '</span></div>' +
        '<div class="explain-row"><span class="ex-k">接下来观察：</span><span>' + esc(e.watch) + '</span></div></div>';
    }).join('');

    var cr = (c.indices && Object.keys(c.indices).length ? Object.values(c.indices)[0].credibility : {}) || {};
    $('cycleCredibility').textContent = (cr.note || '') +
      (cr.amount_available ? ' 当前成交额数据已接入。' : ' 当前成交额数据缺失，量价确认类信号未计入，判断可信度降低。') +
      ' 信号不足时本系统明确显示"暂无法判断"，不强行给出结论。';
  }

  /* ---------- 第二批次：情景 / 相似案例 / 板块领先 / 分阶段回测 ---------- */
  var scenarioState = { code: null };

  function renderScenario() {
    var sc = (D.scenario || {}).indices || {};
    var codes = Object.keys(sc);
    if (!codes.length) { $('scenarioBody').innerHTML = '<div class="hint">暂无情景数据</div>'; return; }
    if (!scenarioState.code || !sc[scenarioState.code]) scenarioState.code = codes[0];
    $('scenarioTabs').innerHTML = codes.map(function (code) {
      return '<button class="scenario-tab' + (code === scenarioState.code ? ' active' : '') +
        '" data-code="' + code + '">' + esc(sc[code].name) + '</button>'; }).join('');
    Array.prototype.forEach.call($('scenarioTabs').querySelectorAll('.scenario-tab'), function (b) {
      b.addEventListener('click', function () { scenarioState.code = b.dataset.code; renderScenario(); });
    });
    var item = sc[scenarioState.code], s = item.scenario || {};
    if (s.insufficient) {
      $('scenarioBody').innerHTML = '<div class="hint">信号不足，暂无法判断：' + esc(s.reason || '') + '</div>';
      return;
    }
    var html = '<div class="hint" style="margin-bottom:10px">当前阶段：<b>' + esc(s.stage) +
      '</b> · 收盘 ' + esc(s.close) + ' · 推演日期 ' + esc(s.date || '') + '</div>';
    (s.scenarios || []).forEach(function (sc2) {
      html += '<div class="scenario-block"><h3>' + esc(sc2.name) + '</h3>' +
        '<div class="scenario-row"><span class="sr-k">如果：</span>' + esc(sc2['if']) + '</div>' +
        '<div class="scenario-row"><span class="sr-k">那么：</span>' + esc(sc2.then) + '</div>' +
        '<div class="scenario-row"><span class="sr-k">重点看：</span>' +
        (sc2.watch || []).map(esc).join('；') + '</div></div>';
    });
    html += '<div class="window-grid">';
    Object.keys(s.windows || {}).forEach(function (k) {
      var w = s.windows[k];
      html += '<div class="window-item"><h4>' + esc(w.label) + '</h4>' +
        '<p>' + esc(w.focus) + '</p>' +
        '<p class="wi-up">风险升级：' + esc(w.risk_upgrade) + '</p>' +
        '<p class="wi-relief">风险解除：' + esc(w.risk_relief) + '</p></div>';
    });
    html += '</div>';
    var sr = s.support_resistance || {};
    html += '<div class="sr-levels"><span><b>支撑：</b>' +
      ((sr.support || []).map(function (x) { return x.name + ' ' + x.value; }).join(' / ') || '无') + '</span>' +
      '<span><b>阻力：</b>' +
      ((sr.resistance || []).map(function (x) { return x.name + ' ' + x.value; }).join(' / ') || '无') + '</span></div>';
    var hs = s.hist_stat || {};
    html += '<div class="hint" style="margin-top:10px">历史统计：' +
      (hs.insufficient ? '样本不足，不展示统计结论' :
        '样本 ' + hs.sample + ' 例 · 后续5日均值 ' + hs.r5_avg + '% · 10日 ' + hs.r10_avg +
        '% · 20日 ' + hs.r20_avg + '% · MAE ' + hs.mae20_avg + '%（' + esc(hs.scope) + '）') +
      '</div><div class="hint" style="margin-top:6px">' + esc(s.disclaimer || '') + '</div>';
    $('scenarioBody').innerHTML = html;
  }

  function renderSimilar() {
    var q = (D.similar || {}).queries || {};
    var codes = Object.keys(q);
    if (!codes.length) { $('similarTable').innerHTML = '<tbody><tr><td>暂无相似案例数据</td></tr></tbody>'; return; }
    var html = '<thead><tr><th>指数</th><th>当前状态</th><th>相似日期</th><th>区间位置</th><th>RSI6</th><th>后5日</th><th>后10日</th><th>后20日</th></tr></thead><tbody>';
    codes.forEach(function (code) {
      var x = q[code], cur = x.current || {};
      var first = true;
      (x.cases || []).slice(0, 4).forEach(function (c) {
        html += '<tr><td>' + (first ? esc(x.name) + '<br><span class="hint">' + esc(cur.date || '') + '</span>' : '') + '</td>' +
          '<td>' + (first ? 'pos60 ' + esc(cur.pos60) + ' / RSI6 ' + esc(cur.rsi6) : '') + '</td>' +
          '<td>' + esc(c.date) + '</td><td>' + esc(c.pos60) + '</td><td>' + esc(c.rsi6) + '</td>' +
          '<td>' + esc(c.r5 != null ? c.r5 + '%' : '—') + '</td>' +
          '<td>' + esc(c.r10 != null ? c.r10 + '%' : '—') + '</td>' +
          '<td>' + esc(c.r20 != null ? c.r20 + '%' : '—') + '</td></tr>';
        first = false;
      });
      if (x.insufficient) {
        html += '<tr><td>' + esc(x.name) + '</td><td colspan="7">样本不足，不展示相似案例</td></tr>';
      }
    });
    $('similarTable').innerHTML = html + '</tbody>';
  }

  function renderSectorLead() {
    var s = D.sector_lead || {};
    if (s.insufficient) { $('sectorLeadBody').innerHTML = '<div class="hint">' + esc(s.reason) + '</div>'; return; }
    var b = s.breadth || {};
    var html = '<div class="hint" style="margin-bottom:10px">数据日期 ' + esc(s.date || '') +
      ' · 市场阶段 ' + esc(s.market_stage || '—') + ' · 上涨板块 ' + esc(b.up) + '/' + esc(b.total) +
      '（' + esc(b.up_ratio) + '%）</div>';
    if (s.stage_read) {
      html += '<div class="scenario-block"><h3>阶段判读（横截面代理）</h3>';
      Object.keys(s.stage_read).forEach(function (k) {
        if (k === 'note') return;
        html += '<div class="scenario-row"><span class="sr-k">' + esc(k) + '：</span>' +
          esc(Array.isArray(s.stage_read[k]) ? s.stage_read[k].join('、') : s.stage_read[k]) + '</div>';
      });
      html += '</div>';
    }
    function rankTable(title, arr) {
      if (!arr || !arr.length) return '';
      var h = '<div class="card-head" style="padding:8px 0"><h3 style="font-size:13px">' + title + '</h3></div>' +
        '<div class="table-scroll"><table class="data-table"><thead><tr><th>板块</th><th>5日涨幅</th><th>20日涨幅</th><th>60日涨幅</th><th>资金5日(亿)</th></tr></thead><tbody>';
      arr.slice(0, 6).forEach(function (x) {
        h += '<tr><td>' + esc(x.name) + '</td><td>' + esc(x.d5 != null ? x.d5 + '%' : '—') + '</td>' +
          '<td>' + esc(x.d20 != null ? x.d20 + '%' : '—') + '</td>' +
          '<td>' + esc(x.d60 != null ? x.d60 + '%' : '—') + '</td>' +
          '<td>' + esc(x.flow_5d_yi != null ? x.flow_5d_yi : (x.flow_5d != null ? (x.flow_5d / 1e8).toFixed(2) : '—')) + '</td></tr>';
      });
      return h + '</tbody></table></div>';
    }
    html += rankTable('板块领先止跌排行榜', s.rebound_leaders);
    html += rankTable('板块趋势修复排行榜', s.repair_leaders);
    html += '<div class="hint" style="margin-top:10px;color:#b26a00"><b>重要限制：</b>' + esc(s.method_note) + '</div>';
    $('sectorLeadBody').innerHTML = html;
  }

  function renderStageBacktest() {
    var bt = D.cycle_backtest || {}, pats = bt.patterns || {}, idx = bt.indices || {};
    var codes = Object.keys(idx);
    if (!codes.length) { $('stageBacktestTable').innerHTML = '<tbody><tr><td>暂无回测数据</td></tr></tbody>'; return; }
    var html = '<thead><tr><th>信号</th><th>指数</th><th>样本(外/内)</th><th>后5日均值/胜率</th><th>后20日均值</th><th>MAE</th><th>提前/滞后极值</th></tr></thead><tbody>';
    Object.keys(pats).forEach(function (p) {
      codes.forEach(function (code) {
        var o = (idx[code].patterns || {})[p] || {}, os = o.oos || {}, ins = o.is || {};
        var insuff = os.insufficient;
        html += '<tr><td>' + esc(p) + '<br><span class="hint">' + esc(pats[p].desc) + '</span></td>' +
          '<td>' + esc(idx[code].name) + '</td>' +
          '<td>' + (os.count || 0) + ' / ' + (ins.count || 0) + '</td>' +
          '<td>' + (insuff ? '<span class="hint">样本不足</span>' :
            esc(os.r5_avg) + '% / ' + esc(os.r5_win) + '%') + '</td>' +
          '<td>' + (insuff ? '—' : esc(os.r20_avg) + '%') + '</td>' +
          '<td>' + (insuff ? '—' : esc(os.mae20_avg) + '%') + '</td>' +
          '<td>' + (insuff ? '—' : esc(os.ahead_of_extreme) + ' / ' + esc(os.after_extreme)) + '</td></tr>';
      });
    });
    $('stageBacktestTable').innerHTML = html + '</tbody>';
  }

  function renderIndexTabs() {
    $('indexTabs').innerHTML = Object.keys(D.indices).map(function (code) {
      return '<button class="tab' + (code === state.index ? ' active' : '') + '" data-code="' + code + '">' +
        esc(D.indices[code].short) + '</button>'; }).join('');
    Array.prototype.forEach.call($('indexTabs').querySelectorAll('.tab'), function (b) {
      b.addEventListener('click', function () { selectIndex(b.dataset.code); });
    });
  }
  function selectIndex(code) {
    state.index = code; renderIndexTabs(); renderIndexDetail();
  }
  function renderIndexDetail() {
    var x = D.indices[state.index]; if (!x) return;
    $('chartTitle').textContent = x.name + '（' + state.index + '） · 日K线';
    $('indices-asof').innerHTML = '数据截止 <b>' + esc(x.last.date) + '</b> ｜ 共 ' + x.history_rows + ' 根日线';
    drawKline('klineChart', x.series, { boll: state.boll });
    drawIndicator('macdChart', x.series, 'macd');
    drawIndicator('rsiChart', x.series, 'rsi');
    drawIndicator('kdjChart', x.series, 'kdj');
    drawIndicator('atrChart', x.series, 'atr');
    $('klineLegend').innerHTML = [
      ['#d92b2b','上涨K线'],['#159a5a','下跌K线'],[COLORS.ma5,'MA5'],[COLORS.ma10,'MA10'],
      [COLORS.ma20,'MA20'],[COLORS.ma60,'MA60']
    ].concat(state.boll ? [[COLORS.boll,'布林带']] : []).map(function (p) {
      return '<span class="lg-item"><span class="lg-swatch" style="background:' + p[0] + '"></span>' + p[1] + '</span>';
    }).join('');

    var ind = x.indicators;
    var show = [['ma5','MA5'],['ma20','MA20'],['ma60','MA60'],['dif','MACD DIF'],['dea','MACD DEA'],
      ['rsi6','RSI6'],['rsi12','RSI12'],['k','KDJ K'],['d','KDJ D'],['j','KDJ J'],
      ['boll_upper','布林上轨'],['boll_lower','布林下轨'],['atr','ATR'],['atr_pct','ATR%']];
    var ih = '<div class="ind-grid">' + show.map(function (p) {
      return '<div class="ind-cell"><div class="lbl">' + p[1] + '</div><div class="val">' +
        num(ind[p[0]], 2) + '</div></div>'; }).join('') + '</div>';
    var active = x.signals || [];
    if (active.length) {
      ih += '<div class="sig-list">' + active.map(function (k) {
        var info = x.signal_info[k];
        var nm = info ? info.name : k;
        var ex = info ? info.explain : '';
        return '<span class="sig-tag" title="' + esc(ex) + '">' + esc(nm) + '</span>'; }).join('') + '</div>';
    } else { ih += '<p class="hint" style="margin-top:12px">当前无触发信号。</p>'; }
    $('indicatorPanel').innerHTML = ih;

    var log = (x.series || []).slice(-20).filter(function (s) { return s.sig && s.sig.length; }).reverse();
    $('signalLog').innerHTML = log.length ? log.map(function (s) {
      return '<div class="sig-log-row"><span class="sig-log-date">' + esc(s.d) + '</span>' +
        '<span class="sig-log-tags">' + s.sig.map(function (k) {
          var info = x.signal_info[k]; return '<span class="sig-mini" title="' + esc(info ? info.explain : '') + '">' +
            esc(info ? info.name : k) + '</span>'; }).join('') + '</span></div>'; }).join('')
      : '<div class="hint">最近20个交易日无可显示的触发信号。</div>';
  }

  function heatColor(v, max) {
    var a = Math.min(1, Math.abs(v) / (max || 3));
    return v > 0 ? 'rgba(217,43,43,' + (0.10 + a*0.55) + ')' : 'rgba(21,154,90,' + (0.10 + a*0.55) + ')';
  }
  function renderHeatmapInto(elId, boards, field, maxAbs) {
    var arr = boards.slice().sort(function (a,b) { return (b[field]||0)-(a[field]||0); });
    var mx = maxAbs || Math.max.apply(null, arr.map(function (b) { return Math.abs(b[field]||0); }).concat([1]));
    $(elId).innerHTML = arr.map(function (b) { var v = b[field] || 0;
      return '<div class="heat-cell" style="background:' + heatColor(v, mx) + '" title="' + esc(b.name) + '">' +
        '<div class="heat-name">' + esc(b.name) + '</div>' +
        '<div class="heat-val ' + cls(v) + '">' + pct(v) + '</div></div>'; }).join('');
  }
  function renderRankInto(elId, boards, field) {
    var arr = boards.slice().sort(function (a,b) { return (b[field]||0)-(a[field]||0); });
    $(elId).innerHTML = arr.map(function (b, i) { var v = b[field] || 0;
      return '<div class="rank-row"><span class="rank-idx">' + (i+1) + '</span>' +
        '<span class="rank-name">' + esc(b.name) + '</span>' +
        '<span class="rank-val ' + cls(v) + '">' + pct(v) + '</span></div>'; }).join('');
  }
  function renderBreadth() {
    var bs = D.sectors.boards || [];
    var up = 0, down = 0; bs.forEach(function (b) { up += (b.up_count||0); down += (b.down_count||0); });
    var total = up + down, ratio = total ? down/total : null;
    var adv = bs.filter(function (b) { return (b.pct_change||0) > 0; }).length;
    var dec = bs.filter(function (b) { return (b.pct_change||0) < 0; }).length;
    $('breadthStats').innerHTML = '<div class="stat-grid">' +
      [['上涨家数', up, '申万31行业成分股汇总', 'up'], ['下跌家数', down, '申万31行业成分股汇总', 'down'],
       ['下跌占比', ratio == null ? '—' : (ratio*100).toFixed(1)+'%', '下跌 ÷ (上涨+下跌)', ratio >= 0.6 ? 'down' : 'up'],
       ['上涨行业', adv + ' / ' + bs.length, '当日为申万一级行业', 'up'],
       ['下跌行业', dec + ' / ' + bs.length, '当日为申万一级行业', 'down']
      ].map(function (s) { return '<div class="stat-box"><div class="st-lbl">' + s[0] + '</div>' +
        '<div class="st-val ' + s[3] + '">' + s[1] + '</div><div class="st-sub">' + s[2] + '</div></div>'; }).join('') + '</div>';
    renderHeatmapInto('breadthHeatmap', bs, 'pct_change', 3);
    renderRankInto('breadthRank', bs, 'pct_20d');
    var sh = D.indices['000001'];
    var shChg = sh ? sh.last.pct : null;
    if (shChg == null && sh && sh.series.length > 1) {
      shChg = (sh.series[sh.series.length-1].c / sh.series[sh.series.length-2].c - 1) * 100;
    }
    var msg = (shChg != null && ratio != null && shChg > 0 && ratio >= 0.6)
      ? '上证指数上涨 ' + pct(shChg) + '，但下跌家数占比 ' + (ratio*100).toFixed(0) + '%：指数与个股赚钱效应出现背离，指数可能受到部分权重板块支撑，市场内部结构正在恶化。'
      : '当前未发现「指数上涨但多数个股下跌」的明显背离。';
    $('breadthDivergence').innerHTML = '<div class="notice" style="margin:0">' + esc(msg) + '</div>';
  }

  function renderSectors() {
    var bs = D.sectors.boards || [];
    $('sectorPeriodLabel').textContent = ({pct_change:'当日',pct_5d:'近5日',pct_20d:'近20日',pct_60d:'近60日'})[state.sectorPeriod];
    renderHeatmapInto('sectorHeatmap', bs, state.sectorPeriod, 5);
    renderRankInto('sectorRank', bs, state.sectorPeriod);
    var a = D.overview.alert, scs = a ? (a.board_scenarios || []) : [];
    $('sectorScenarios').innerHTML = scs.length ? scs.map(function (s) {
      return '<div class="sc-item' + (s.level === '警戒' ? ' high' : '') + '">' +
        '<div class="sc-title">情景' + esc(s.scenario) + '：' + esc(s.title) + '</div>' +
        '<div class="sc-ev">' + esc(s.evidence) + '</div>' +
        '<div class="sc-ev" style="margin-top:6px">' + esc(s.interpretation) + '</div></div>'; }).join('')
      : '<div class="sc-none">当前未触发 A/B/C/D 四类预设情景。</div>';

    // 重点板块对照
    var pick = ['银行','非银金融','电子','计算机','通信','半导体','煤炭','公用事业','食品饮料','医药生物'];
    var sel = bs.filter(function (b) { return pick.indexOf(b.name) >= 0; });
    if (!sel.length) sel = bs.slice(0, 8);
    $('sectorCompare').innerHTML = '<div class="table-scroll"><table class="data-table"><thead><tr>' +
      '<th>行业</th><th>当日</th><th>5日</th><th>20日</th><th>60日</th><th>主力口径净额</th><th>涨/跌家数</th></tr></thead><tbody>' +
      sel.map(function (b) { return '<tr><td class="name-cell">' + esc(b.name) + '</td>' +
        '<td class="' + cls(b.pct_change) + '">' + pct(b.pct_change) + '</td>' +
        '<td class="' + cls(b.pct_5d) + '">' + pct(b.pct_5d) + '</td>' +
        '<td class="' + cls(b.pct_20d) + '">' + pct(b.pct_20d) + '</td>' +
        '<td class="' + cls(b.pct_60d) + '">' + pct(b.pct_60d) + '</td>' +
        '<td class="' + cls(b.main_net_inflow) + '">' + fmtMoney(b.main_net_inflow) + '</td>' +
        '<td>' + (b.up_count||0) + ' / ' + (b.down_count||0) + '</td></tr>'; }).join('') + '</tbody></table></div>';

    $('sectorTable').innerHTML = '<thead><tr><th>行业</th><th>代码</th><th>当日</th><th>5日</th>' +
      '<th>20日</th><th>60日</th><th>主力口径净额(当日)</th><th>5日</th><th>20日</th>' +
      '<th>成交额</th><th>涨/跌家数</th></tr></thead><tbody>' + bs.map(function (b) {
      return '<tr><td class="name-cell">' + esc(b.name) + '</td><td>' + esc(b.code) + '</td>' +
        ['pct_change','pct_5d','pct_20d','pct_60d'].map(function (k) {
          return '<td class="' + cls(b[k]) + '">' + pct(b[k]) + '</td>'; }).join('') +
        ['main_net_inflow','main_net_5d','main_net_20d'].map(function (k) {
          return '<td class="' + cls(b[k]) + '">' + fmtMoney(b[k]) + '</td>'; }).join('') +
        '<td>' + fmtMoney(b.turnover) + '</td>' +
        '<td>' + (b.up_count||0) + ' / ' + (b.down_count||0) + '</td></tr>'; }).join('') + '</tbody>';
  }

  function renderStocks() {
    var ss = D.stocks || {}, list = ss.stocks || [];
    if (!list.length) { $('stockTable').innerHTML = '<tbody><tr><td>暂无个股数据，请编辑 watchlist.json 后运行 python run_stocks.py</td></tr></tbody>'; return; }
    $('stockTable').innerHTML = '<thead><tr><th>股票</th><th>代码</th><th>收盘</th><th>数据日期</th>' +
      '<th>5日</th><th>20日</th><th>60日</th><th>超沪深300(20日)</th><th>60日位置</th><th>趋势</th><th>复权口径</th></tr></thead><tbody>' +
      list.map(function (s) { return '<tr><td class="name-cell">' + esc(s.name) + '</td><td>' + esc(s.code) + '</td>' +
        '<td>' + num(s.close) + '</td><td>' + esc(s.date) + '</td>' +
        ['return_5d','return_20d','return_60d','excess_20d_vs_hs300'].map(function (k) {
          return '<td class="' + cls(s[k]) + '">' + pct(s[k]) + '</td>'; }).join('') +
        '<td>' + num(s.pos60, 0) + '/100</td><td>' + esc(s.trend) + '</td><td>' + esc(s.adjustment) + '</td></tr>'; }).join('') + '</tbody>';
    $('stockCards').innerHTML = list.map(function (s) {
      var chips = (s.warnings||[]).map(function (w) { return '<span class="sig-chip warn">' + esc(w) + '</span>'; })
        .concat((s.positives||[]).map(function (p) { return '<span class="sig-chip good">' + esc(p) + '</span>'; })).join('');
      return '<div class="stock-card"><div class="sc-head"><span class="nm">' + esc(s.name) + '</span>' +
        '<span class="cd">' + esc(s.code) + ' · ' + esc(s.sector) + '</span></div>' +
        '<div class="sc-meta">数据日期 ' + esc(s.date) + ' · ' + esc(s.source) + ' · ' + esc(s.adjustment) + '</div>' +
        '<div class="sc-summary">' + esc(s.summary) + '</div>' +
        '<div class="sig-chips">' + chips + '</div>' +
        '<div class="hint" style="margin-top:10px">' + esc(s.note) + '</div></div>'; }).join('');
  }

  function renderAlerts() {
    var h = D.overview.history || [];
    if (!h.length) {
      $('alertTimeline').innerHTML = '<div class="hint">暂无预警历史记录，系统运行后将逐日积累。</div>';
      $('alertTable').innerHTML = '<tbody><tr><td>暂无记录</td></tr></tbody>'; return;
    }
    $('alertTimeline').innerHTML = '<div class="timeline">' + h.slice().reverse().map(function (r) {
      var n = ({'一级':1,'二级':2,'三级':3,'四级':4})[r.level] || 1;
      return '<div class="tl-item"><div class="tl-date">' + esc(r.date) + '</div>' +
        '<div class="tl-content level-l' + n + '">' + esc(r.level + ' ' + r.name) + ' · ' + esc(r.score) + '分</div></div>'; }).join('') + '</div>';
    $('alertTable').innerHTML = '<thead><tr><th>数据日期</th><th>评分</th><th>等级</th><th>触发情景</th></tr></thead><tbody>' +
      h.slice().reverse().map(function (r) { return '<tr><td>' + esc(r.date) + '</td><td><b>' + esc(r.score) +
        '</b></td><td>' + esc(r.level + ' ' + r.name) + '</td><td style="text-align:left">' +
        esc((r.scenarios||[]).join('、') || '无') + '</td></tr>'; }).join('') + '</tbody>';
  }

  function renderStatus() {
    var q = D.quality, a = D.overview.alert;
    $('statusSummary').innerHTML = '<div class="kv-list">' +
      [['数据生成时间', D.meta.generated_at.replace('T',' ').slice(0,19)],
       ['行情数据日期', a ? a.data_date : '—'],
       ['数据源总体状态', esc(q.overall_status || '—')],
       ['图表历史长度', D.meta.chart_days + ' 个交易日'],
       ['指数数量', Object.keys(D.indices).length + ' 个'],
       ['申万一级行业', (D.sectors.boards||[]).length + ' 个']
      ].map(function (p) { return '<div class="kv-row"><span class="k">' + p[0] + '</span><span class="v">' + p[1] + '</span></div>'; }).join('') + '</div>';
    $('qualityTable').innerHTML = '<thead><tr><th>指数</th><th>数据根数</th><th>历史来源</th>' +
      '<th>三源交叉验证</th><th>质量状态</th></tr></thead><tbody>' +
      Object.keys(D.indices).map(function (code) {
        var x = D.indices[code], qq = q.indices[code] || {}, cv = qq.cross_validation || {};
        var ok = cv.ok;
        return '<tr><td class="name-cell">' + esc(x.short) + '</td><td>' + x.history_rows + '</td>' +
          '<td>' + esc(qq.history_source || '见 source_health.json') + '</td>' +
          '<td>' + (ok ? '<span class="up">通过</span>' : '<span class="down">未通过</span>') + '</td>' +
          '<td>' + esc((qq.quality && qq.quality.status) || '—') + '</td></tr>'; }).join('') + '</tbody>';
    $('knownLimits').innerHTML = '<div class="notice" style="margin:0">' +
      '1. 本机环境无法直连东方财富历史K线接口，当前指数历史来自新浪财经；东财接口在云端环境可用时会自动优先使用。<br>' +
      '2. 新浪与腾讯历史接口不提供成交额，因此成交额字段为空，量价评分降级为成交量口径；未用成交量推算成交额。<br>' +
      '3. 公开行情接口无正式授权与服务等级协议，接口变更时系统会降级到备用源并标注数据时间。<br>' +
      '4. 综合评分的四级阈值是工程设计值，尚未完成长期回测，不宣称预测准确率。' +
      '</div>';
    var r = D.research || {};
    $('footTime').textContent = '数据生成时间：' + D.meta.generated_at.replace('T',' ').slice(0,19);
  }

  /* ---------- 导航 ---------- */
  function switchView(name) {
    Array.prototype.forEach.call(document.querySelectorAll('.view'), function (v) { v.classList.remove('active'); });
    var v = $('view-' + name); if (v) v.classList.add('active');
    Array.prototype.forEach.call(document.querySelectorAll('.nav-item'), function (n) {
      n.classList.toggle('active', n.dataset.view === name); });
    if (location.hash !== '#' + name) history.replaceState(null, '', '#' + name);
    window.scrollTo(0, 0);
    if (name === 'indices') setTimeout(function () { renderIndexDetail(); }, 10);
  }
  function bindNav() {
    Array.prototype.forEach.call(document.querySelectorAll('.nav-item'), function (n) {
      n.addEventListener('click', function (e) { e.preventDefault(); switchView(n.dataset.view); }); });
    $('menuToggle').addEventListener('click', function () { $('nav').querySelector('.nav-inner').classList.toggle('open'); });
    Array.prototype.forEach.call(document.querySelectorAll('#indexTabs .tab'), function () {});
    Array.prototype.forEach.call(document.querySelectorAll('#sectorPeriodTabs .tab'), function (b) {
      b.addEventListener('click', function () {
        state.sectorPeriod = b.dataset.period;
        Array.prototype.forEach.call(document.querySelectorAll('#sectorPeriodTabs .tab'), function (x) {
          x.classList.toggle('active', x === b); });
        renderSectors();
      });
    });
    Array.prototype.forEach.call(document.querySelectorAll('.chip[data-layer]'), function (b) {
      b.addEventListener('click', function () {
        state.boll = b.dataset.layer === 'boll';
        Array.prototype.forEach.call(document.querySelectorAll('.chip[data-layer]'), function (x) {
          x.classList.toggle('active', x === b); });
        renderIndexDetail();
      });
    });
    window.addEventListener('resize', function () {
      if (document.querySelector('#view-indices.active')) renderIndexDetail();
    });
  }

  /* ---------- 启动 ---------- */
  renderHeader();
  renderOverview();
  renderSignalStatus();
  renderCycleCard();
  renderCycleDetail();
  renderScenario();
  renderSimilar();
  renderSectorLead();
  renderStageBacktest();
  renderIndexTabs();
  renderBreadth();
  renderSectors();
  renderStocks();
  renderAlerts();
  renderStatus();
  bindNav();
  var hash = location.hash.replace('#','');
  if (hash && $('view-' + hash)) switchView(hash);
})();
