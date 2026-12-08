/* twverdict dashboard: vanilla JS, no dependencies, no network.
 * All data comes from the embedded <script id="twv-data"> JSON blob.
 * Every string from the data is inserted with textContent (never innerHTML).
 */
(function () {
  'use strict';

  var D = JSON.parse(document.getElementById('twv-data').textContent);
  var run = D.run || {};
  var M = run.metrics || {};
  var man = run.manifest || {};
  var H = M.headline || {};
  var cmp = D.comparison || null;
  var base = D.baseline || null;
  var labels = M.labels || man.labels || [];
  var mode = man.command === 'judge' ? man.mode : 'eval'; // 'eval' | 'label' | 'score'
  var records = run.records || [];
  var PAGE = 50;

  var FAILED = { incorrect: 1, parse_failure: 1, error: 1, no_consensus: 1, invalid_gold: 1 };

  var state = {
    filter: 'failed',
    search: '',
    cell: null, // {actual, predicted, kind}
    page: 0,
    normalize: false,
    expanded: {},
    sort: null, // {key, dir}
    flipTab: 'to_wrong',
    showAllCases: false
  };
  if (!records.some(isFailed)) state.filter = 'all';
  if (cmp && cmp.flips) {
    state.flipTab = ['to_wrong', 'to_right', 'changed'].filter(function (k) { return cmp.flips[k].length; })[0] || 'to_wrong';
  }

  // ------------------------------------------------------------------ utils

  function h(tag, attrs) {
    var el = document.createElement(tag);
    if (attrs) {
      for (var k in attrs) {
        var v = attrs[k];
        if (v === null || v === undefined || v === false) continue;
        if (k === 'class') el.className = v;
        else if (k === 'style') el.setAttribute('style', v);
        else if (k.slice(0, 2) === 'on') el.addEventListener(k.slice(2), v);
        else el.setAttribute(k, v === true ? '' : v);
      }
    }
    for (var i = 2; i < arguments.length; i++) append(el, arguments[i]);
    return el;
  }
  function append(el, kid) {
    if (kid === null || kid === undefined || kid === false) return;
    if (Array.isArray(kid)) { kid.forEach(function (k) { append(el, k); }); return; }
    el.appendChild(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  function isNum(x) { return typeof x === 'number' && isFinite(x); }
  function pct(x, d) { return isNum(x) ? (x * 100).toFixed(d === undefined ? 1 : d) + '%' : '—'; }
  function fix(x, d) { return isNum(x) ? x.toFixed(d === undefined ? 3 : d) : '—'; }
  function int(x) { return isNum(x) ? Math.round(x).toLocaleString() : '—'; }
  function money(x) { return isNum(x) ? '$' + (x < 1 ? x.toFixed(4) : x.toFixed(2)) : '—'; }
  function ms(x) { return isNum(x) ? (x >= 1000 ? (x / 1000).toFixed(2) + ' s' : Math.round(x) + ' ms') : '—'; }
  function compact(x) {
    if (!isNum(x)) return '—';
    if (x >= 1e6) return (x / 1e6).toFixed(2) + 'M';
    if (x >= 1e4) return (x / 1e3).toFixed(1) + 'k';
    return int(x);
  }
  function isFailed(r) { return !!FAILED[r.outcome]; }
  function lbl(v) { return v === null || v === undefined || v === '' ? h('span', { class: 'lbl none' }, 'none') : h('span', { class: 'lbl' }, v); }
  function outcomeEl(o) { return h('span', { class: 'outcome ' + o }, (o || '').replace(/_/g, ' ')); }
  function section(id, title, sub) {
    var s = h('section', { id: id });
    s.appendChild(h('h2', null, title, sub ? h('span', { class: 'sub' }, sub) : null));
    return s;
  }
  function seg(options, current, onPick) {
    return h('div', { class: 'seg' }, options.map(function (o) {
      return h('button', {
        class: o.key === current ? 'on' : '', type: 'button',
        onclick: function () { onPick(o.key); }
      }, o.label, o.n !== undefined ? h('span', { class: 'n' }, o.n) : null);
    }));
  }

  var FORMAT = {
    pct: { fmt: pct, delta: function (d) { return (d >= 0 ? '+' : '') + (d * 100).toFixed(1) + 'pp'; } },
    f1: { fmt: function (x) { return fix(x, 3); }, delta: function (d) { return (d >= 0 ? '+' : '') + d.toFixed(3); } },
    money: { fmt: money, delta: function (d) { return (d >= 0 ? '+' : '−') + money(Math.abs(d)); } },
    int: { fmt: compact, delta: function (d) { return (d >= 0 ? '+' : '−') + compact(Math.abs(d)); } },
    ms: { fmt: ms, delta: function (d) { return (d >= 0 ? '+' : '−') + ms(Math.abs(d)); } }
  };

  // -------------------------------------------------------------- header/nav

  function nav() {
    var links = [['overview', 'Overview']];
    if (M.classification) links.push(['labels', 'Per label'], ['matrix', 'Confusion matrix']);
    if (mode !== 'eval') links.push(['panel', 'Judge panel']);
    if (mode !== 'eval' && (M.consensus || {}).not_covered) links.push(['ambiguous', 'No consensus']);
    if (cmp) links.push(['flips', 'Flipped records']);
    links.push(['records', 'Records'], ['prompt', 'Prompt & config'], ['usage', 'Usage']);
    return h('nav', { class: 'nav' }, h('div', { class: 'wrap' },
      h('div', { class: 'brand' }, 'tw', h('span', null, 'verdict')),
      links.map(function (l) { return h('a', { href: '#' + l[0] }, l[1]); })));
  }

  function header() {
    var title = D.kind === 'compare' && base
      ? 'Compare · ' + man.run_id + ' vs ' + base.manifest.run_id
      : man.run_id;
    var models = Object.keys(man.models || {}).map(function (k) {
      var m = man.models[k];
      return k + ' (' + m.provider + (m.model ? ':' + m.model : '') + ')';
    }).join(', ');
    var kind = mode === 'eval' ? 'eval' : 'judge ' + mode;
    var status = man.status || 'unknown';
    var statusCls = status === 'completed' ? 'good' : status === 'running' ? 'accent' : 'bad';
    var gates = M.gates || [];
    var gatesFailed = gates.filter(function (g) { return !g.passed; });

    var el = h('header', { class: 'run', id: 'overview' },
      h('h1', null, title),
      h('div', { class: 'meta' },
        h('span', { class: 'pill accent' }, kind),
        h('span', { class: 'pill ' + statusCls }, status),
        gates.length ? h('span', { class: 'pill ' + (gatesFailed.length ? 'bad' : 'good') },
          gatesFailed.length ? gatesFailed.length + ' gate(s) failed' : 'gates passed') : null,
        h('span', null, 'suite ', h('b', null, man.suite || '—')),
        h('span', null, 'started ', h('b', null, man.created_at || '—')),
        h('span', null, 'models ', h('b', null, models || '—')),
        h('span', null, 'config ', h('b', { class: 'mono', title: man.config_hash || '' }, (man.config_hash || '').slice(0, 12))),
        base ? h('span', null, 'baseline ', h('b', null, base.manifest.run_id)) : null,
        mode !== 'eval' ? h('span', null, 'agreement ', h('b', null, (M.consensus || {}).rule || man.agreement)) : null
      ));
    var notes = [];
    if (D.baseline_error) notes.push(h('div', { class: 'callout warn' }, 'Baseline could not be loaded: ' + D.baseline_error));
    if (M.pending_records) notes.push(h('div', { class: 'callout warn' }, M.pending_records + ' record(s) were not finished (interrupted run). Resume with --resume ' + man.run_id + '.'));
    if (man.error) notes.push(h('div', { class: 'callout bad' }, 'Run failed: ' + man.error));
    if (gatesFailed.length) {
      notes.push(h('div', { class: 'callout bad' }, h('b', null, 'CI gates failed: '),
        gatesFailed.map(function (g) { return g.name + ' (' + g.message + ')'; }).join(' · ')));
    }
    if (notes.length) el.appendChild(h('div', { class: 'grid', style: 'margin-top:14px' }, notes));
    return el;
  }

  // -------------------------------------------------------------------- KPIs

  function kpiCard(spec) {
    var value = H[spec.key];
    var f = FORMAT[spec.fmt];
    var d = cmp && cmp.metric_deltas ? cmp.metric_deltas[spec.key] : null;
    var card = h('div', { class: 'panel kpi' + (spec.headline ? ' headline' : '') },
      h('div', { class: 'label' }, spec.label),
      h('div', { class: 'value' }, f.fmt(value)));
    if (spec.bar !== undefined && isNum(value)) {
      var cls = value >= 0.8 ? 'good' : value >= 0.5 ? 'warn' : 'bad';
      card.appendChild(h('div', { class: 'bar ' + cls }, h('i', { style: 'width:' + Math.max(0, Math.min(1, value)) * 100 + '%' })));
    }
    if (d) {
      card.appendChild(h('div', { class: 'delta ' + d.direction },
        d.direction === 'same' ? '= baseline' : f.delta(d.delta) + ' vs baseline',
        h('span', { class: 'faint' }, ' (' + f.fmt(d.baseline) + ')')));
    } else if (base) {
      card.appendChild(h('div', { class: 'delta same' }, 'no baseline value'));
    }
    if (spec.hint) card.appendChild(h('div', { class: 'hint' }, spec.hint));
    return card;
  }

  function kpis() {
    var s = section('kpis', 'Headline metrics', base ? 'deltas vs ' + base.manifest.run_id : null);
    var cls = M.classification || {};
    var cons = M.consensus || {};
    var specs = [];
    if (mode !== 'eval') {
      specs.push({ key: 'coverage', label: 'Coverage', fmt: 'pct', headline: true, bar: true,
        hint: int(cons.covered) + ' of ' + int(H.records) + ' records reached consensus' });
    }
    if (mode !== 'label') {
      specs.push(
        { key: 'accuracy', label: 'Accuracy', fmt: 'pct', headline: true, bar: true,
          hint: int(cls.correct) + ' / ' + int(cls.total) + (mode === 'score' ? ' covered records' : ' records') },
        { key: 'macro_f1', label: 'Macro F1', fmt: 'f1' },
        { key: 'weighted_f1', label: 'Weighted F1', fmt: 'f1' },
        { key: 'parse_failure_rate', label: mode === 'score' ? 'Invalid predictions' : 'Parse failures', fmt: 'pct',
          hint: int(cls.parse_failures) + ' record(s), not counted as correct' });
      if (cls.errors) specs.push({ key: 'error_rate', label: 'Errors', fmt: 'pct', hint: int(cls.errors) + ' call(s) failed after retries' });
    } else {
      specs.push(
        { key: 'consensus_records', label: 'Gold records', fmt: 'int', hint: 'written to labelled.jsonl' },
        { key: 'no_consensus_records', label: 'No consensus', fmt: 'int', hint: 'kept: usually the ambiguous cases' });
    }
    if (mode !== 'eval') {
      specs.push({ key: 'mean_judge_agreement', label: 'Judge agreement', fmt: 'pct', hint: 'mean judge agreement with the panel plurality' });
      if (mode === 'label') specs.push({ key: 'parse_failure_rate', label: 'Judge parse failures', fmt: 'pct' });
    }
    var u = M.usage || {};
    specs.push(
      { key: 'cost_total', label: 'Total cost', fmt: 'money', hint: 'spent this execution: ' + money(H.cost_spent) },
      { key: 'tokens_total', label: 'Tokens', fmt: 'int', hint: compact(H.tokens_in) + ' in · ' + compact(H.tokens_out) + ' out' },
      { key: 'latency_p50', label: 'Latency p50', fmt: 'ms', hint: int(u.calls) + ' calls · ' + pct(u.cache_hit_rate, 0) + ' cached' },
      { key: 'latency_p90', label: 'Latency p90', fmt: 'ms' },
      { key: 'latency_p99', label: 'Latency p99', fmt: 'ms' });
    s.appendChild(h('div', { class: 'grid kpis' }, specs.map(kpiCard)));
    return s;
  }

  // -------------------------------------------------------------- per label

  function perLabel() {
    var cls = M.classification;
    var s = section('labels', 'Per-label metrics');
    var rows = labels.map(function (l) {
      var m = cls.per_label[l] || {};
      return h('tr', null,
        h('td', null, lbl(l)),
        h('td', { class: 'num' }, fix(m.precision)),
        h('td', { class: 'num' }, fix(m.recall)),
        h('td', { class: 'num' }, h('div', null, fix(m.f1)),
          h('div', { class: 'bar', style: 'width:90px;margin-left:auto' }, h('i', { style: 'width:' + (m.f1 || 0) * 100 + '%' }))),
        h('td', { class: 'num' }, int(m.support)),
        h('td', { class: 'num' }, int(m.predicted)));
    });
    rows.push(h('tr', null, h('td', { class: 'muted' }, 'macro avg'),
      h('td', { class: 'num' }, fix(cls.macro_precision)), h('td', { class: 'num' }, fix(cls.macro_recall)),
      h('td', { class: 'num' }, fix(cls.macro_f1)), h('td', { class: 'num' }, int(cls.total)), h('td')));
    rows.push(h('tr', null, h('td', { class: 'muted' }, 'weighted avg'),
      h('td', { class: 'num' }, fix(cls.weighted_precision)), h('td', { class: 'num' }, fix(cls.weighted_recall)),
      h('td', { class: 'num' }, fix(cls.weighted_f1)), h('td', { class: 'num' }, int(cls.total)), h('td')));
    s.appendChild(h('div', { class: 'panel table-scroll' }, h('table', null,
      h('thead', null, h('tr', null, h('th', null, 'Label'), h('th', { class: 'num' }, 'Precision'),
        h('th', { class: 'num' }, 'Recall'), h('th', { class: 'num' }, 'F1'),
        h('th', { class: 'num' }, 'Support'), h('th', { class: 'num' }, 'Predicted'))),
      h('tbody', null, rows))));
    return s;
  }

  // -------------------------------------------------------- confusion matrix

  var matrixHost = null;

  function matrix() {
    var s = section('matrix', 'Confusion matrix', 'rows = actual · columns = predicted · click a cell to filter the records');
    matrixHost = h('div');
    s.appendChild(matrixHost);
    drawMatrix();
    return s;
  }

  function drawMatrix() {
    var cm = M.classification.confusion_matrix;
    var mat = cm.matrix, pf = cm.parse_failures, er = cm.errors;
    var hasErr = er.some(function (x) { return x > 0; });
    var maxDiag = 0, maxOff = 0;
    mat.forEach(function (row, i) {
      row.forEach(function (c, j) { if (i === j) maxDiag = Math.max(maxDiag, c); else maxOff = Math.max(maxOff, c); });
      maxOff = Math.max(maxOff, pf[i], hasErr ? er[i] : 0);
    });
    var rowTotals = mat.map(function (row, i) { return row.reduce(function (a, b) { return a + b; }, 0) + pf[i] + er[i]; });
    var predicted = labels.map(function (_, j) { return mat.reduce(function (a, row) { return a + row[j]; }, 0); });

    function cell(i, kind, j, count, predLabel) {
      var actual = labels[i];
      var diag = kind === 'label' && i === j;
      var share = rowTotals[i] ? count / rowTotals[i] : 0;
      var intensity = state.normalize ? share : (diag ? (maxDiag ? count / maxDiag : 0) : (maxOff ? count / maxOff : 0));
      var rgb = diag ? 'var(--heat)' : 'var(--heat-off)';
      var alpha = count ? 0.08 + 0.8 * intensity : 0;
      var active = state.cell && state.cell.actual === actual && state.cell.predicted === predLabel && state.cell.kind === kind;
      var classes = ['cell'];
      if (diag) classes.push('diag');
      if (!count) classes.push('zero');
      if (alpha > 0.55) classes.push('dark');
      if (kind !== 'label') classes.push('special');
      if (active) classes.push('active');
      var display = state.normalize ? pct(share, 0) : int(count);
      var title = 'actual: ' + actual + '\npredicted: ' + predLabel + '\ncount: ' + count + ' (' + pct(share) + ' of row)';
      return h('td', {
        class: classes.join(' '),
        title: title,
        style: count ? 'background-color: rgba(' + rgb + ', ' + alpha.toFixed(3) + ')' : null,
        onclick: function () {
          state.cell = active ? null : { actual: actual, predicted: predLabel, kind: kind };
          state.filter = 'all';
          state.page = 0;
          drawMatrix();
          drawRecords();
          if (state.cell) document.getElementById('records').scrollIntoView();
        }
      }, h('div', { class: 'in' },
        h('div', { class: 'pair' }, actual, h('span', { class: 'arr' }, ' → '), predLabel),
        h('div', { class: 'count' }, display)));
    }

    var head = h('tr', null,
      h('th', { class: 'rowh corner' }, h('div', { class: 'h' }, h('span', { class: 'axis' }, 'actual ↓ / predicted →'))),
      labels.map(function (l) { return h('th', { title: l }, h('div', { class: 'h' }, h('span', { class: 'axis' }, 'predicted'), l)); }),
      h('th', null, h('div', { class: 'h' }, h('span', { class: 'axis' }, 'no label'), 'parse failure')),
      hasErr ? h('th', null, h('div', { class: 'h' }, h('span', { class: 'axis' }, 'no label'), 'error')) : null,
      h('th', { class: 'total' }, h('div', { class: 'h' }, h('span', { class: 'axis' }, 'actual'), 'total')));

    var body = labels.map(function (l, i) {
      return h('tr', null,
        h('th', { class: 'rowh', title: l }, h('div', { class: 'h' }, h('span', { class: 'axis' }, 'actual'), l)),
        labels.map(function (p, j) { return cell(i, 'label', j, mat[i][j], p); }),
        cell(i, 'parse_failure', -1, pf[i], 'parse failure'),
        hasErr ? cell(i, 'error', -1, er[i], 'error') : null,
        h('td', { class: 'total' }, h('div', { class: 'in' }, int(rowTotals[i]))));
    });
    body.push(h('tr', null,
      h('th', { class: 'rowh total' }, h('div', { class: 'h' }, h('span', { class: 'axis' }, 'predicted'), 'total')),
      predicted.map(function (n) { return h('td', { class: 'total' }, h('div', { class: 'in' }, int(n))); }),
      h('td', { class: 'total' }, h('div', { class: 'in' }, int(pf.reduce(function (a, b) { return a + b; }, 0)))),
      hasErr ? h('td', { class: 'total' }, h('div', { class: 'in' }, int(er.reduce(function (a, b) { return a + b; }, 0)))) : null,
      h('td', { class: 'total' }, h('div', { class: 'in' }, int(rowTotals.reduce(function (a, b) { return a + b; }, 0))))));

    matrixHost.textContent = '';
    matrixHost.appendChild(h('div', { class: 'cm-toolbar' },
      seg([{ key: 'count', label: 'Counts' }, { key: 'pct', label: 'Row %' }], state.normalize ? 'pct' : 'count',
        function (k) { state.normalize = k === 'pct'; drawMatrix(); }),
      state.cell ? h('span', { class: 'chip-filter' }, 'filtering: ' + state.cell.actual + ' → ' + state.cell.predicted,
        h('button', { type: 'button', title: 'clear', onclick: function () { state.cell = null; drawMatrix(); drawRecords(); } }, '×')) : null));
    matrixHost.appendChild(h('div', { class: 'cm-scroll' }, h('table', { class: 'cm' }, h('thead', null, head), h('tbody', null, body))));
  }

  // ------------------------------------------------------------ judge panel

  function verdictCard(v, consensus) {
    var cls = 'verdict';
    if (consensus && v.label) cls += v.label === consensus ? ' agree' : ' disagree';
    var why = v.reasoning || (v.status !== 'ok' ? (v.error || v.response_text) : v.response_text) || '';
    return h('div', { class: cls },
      h('div', { class: 'who' }, h('span', { class: 'mono' }, v.judge), v.status === 'ok' ? lbl(v.label) : outcomeEl(v.status)),
      why ? h('div', { class: 'why' }, why) : h('div', { class: 'why faint' }, 'no reasoning returned'));
  }

  function judgePanel() {
    var s = section('panel', 'Judge panel', 'each judge vs the panel: outliers are judges that often disagree with the plurality');
    var judges = M.judges || [];
    var info = {};
    (man.judges || []).forEach(function (j) { info[j.id] = j; });
    var rates = judges.map(function (j) { return j.agreement_with_panel; });
    var mean = rates.length ? rates.reduce(function (a, b) { return a + b; }, 0) / rates.length : 0;
    var rows = judges.map(function (j) {
      var p = (info[j.judge] || {}).params || {};
      var outlier = judges.length >= 3 && j.panel_records > 0 && j.agreement_with_panel < mean - 0.1;
      var dist = labels.filter(function (l) { return j.label_distribution[l]; })
        .map(function (l) { return l + ' ' + j.label_distribution[l]; }).join(' · ');
      return h('tr', { class: outlier ? 'outlier' : null },
        h('td', null, h('span', { class: 'mono' }, j.judge), outlier ? h('span', { class: 'pill bad', style: 'margin-left:8px' }, 'outlier') : null),
        h('td', { class: 'mono faint' }, [isNum(p.temperature) ? 'T=' + p.temperature : null, isNum(p.seed) ? 'seed=' + p.seed : null].filter(Boolean).join(' ') || '—'),
        h('td', { class: 'num' }, h('div', null, pct(j.agreement_with_panel)),
          h('div', { class: 'bar', style: 'width:120px;margin-left:auto' }, h('i', { style: 'width:' + j.agreement_with_panel * 100 + '%' })),
          h('div', { class: 'faint' }, int(j.panel_agreed) + ' / ' + int(j.panel_records))),
        h('td', { class: 'num' }, pct(j.agreement_with_consensus), h('div', { class: 'faint' }, int(j.agreed) + ' / ' + int(j.covered_records))),
        h('td', { class: 'num' }, int(j.parse_failures)),
        h('td', { class: 'num' }, int(j.errors)),
        h('td', { class: 'faint' }, dist || '—'));
    });
    s.appendChild(h('div', { class: 'panel table-scroll' }, h('table', null,
      h('thead', null, h('tr', null, h('th', null, 'Judge'), h('th', null, 'Sampling'),
        h('th', { class: 'num', title: 'agreement with the panel plurality label, all records' }, 'Agreement w/ panel'),
        h('th', { class: 'num', title: 'agreement with consensus, records that reached consensus' }, 'W/ consensus'),
        h('th', { class: 'num' }, 'Parse fail'), h('th', { class: 'num' }, 'Errors'),
        h('th', null, 'Label distribution'))),
      h('tbody', null, rows))));

    var pw = M.judge_pairwise_agreement;
    if (pw && pw.judges && pw.judges.length > 1) {
      var ids = pw.judges;
      var table = h('table', null,
        h('thead', null, h('tr', null, h('th', null, 'Pairwise agreement'), ids.map(function (id) { return h('th', { class: 'num mono' }, id); }))),
        h('tbody', null, ids.map(function (a) {
          return h('tr', null, h('th', { class: 'mono' }, a), ids.map(function (b) {
            var v = pw.matrix[a][b];
            var alpha = isNum(v) ? (0.08 + 0.7 * v).toFixed(3) : 0;
            return h('td', { class: 'heat', style: isNum(v) ? 'background: rgba(var(--heat), ' + alpha + ')' + (v > 0.7 ? ';color:#fff' : '') : null }, isNum(v) ? pct(v, 0) : '—');
          }));
        })));
      s.appendChild(h('div', { class: 'panel table-scroll', style: 'margin-top:12px' }, table));
    }

    var cons = M.consensus || {};
    if (cons.label_distribution) {
      var maxN = Math.max.apply(null, labels.map(function (l) { return cons.label_distribution[l] || 0; }).concat([1]));
      s.appendChild(h('div', { class: 'panel pad', style: 'margin-top:12px' },
        h('div', { class: 'muted', style: 'margin-bottom:8px' }, 'Consensus label distribution (' + cons.rule + ', panel of ' + cons.panel_size + ')'),
        labels.map(function (l) {
          var n = cons.label_distribution[l] || 0;
          return h('div', { style: 'display:grid;grid-template-columns:160px 1fr 60px;gap:10px;align-items:center;margin:4px 0' },
            lbl(l), h('div', { class: 'bar', style: 'margin:0' }, h('i', { style: 'width:' + (n / maxN) * 100 + '%' })),
            h('div', { class: 'right' }, int(n)));
        })));
    }
    return s;
  }

  function plurality(votes) {
    var best = null, n = 0, tie = false;
    for (var k in votes || {}) {
      if (votes[k] > n) { best = k; n = votes[k]; tie = false; } else if (votes[k] === n) tie = true;
    }
    return tie ? null : best;
  }

  function noConsensus() {
    var cases = records.filter(function (r) { return r.outcome === 'no_consensus'; });
    var s = section('ambiguous', 'Records without consensus', cases.length + ' record(s): usually where the task itself is ambiguous, so worth reading');
    var host = h('div', { class: 'panel' });
    function draw() {
      host.textContent = '';
      var shown = state.showAllCases ? cases : cases.slice(0, 20);
      shown.forEach(function (r) {
        host.appendChild(h('div', { class: 'case' },
          h('div', { class: 'case-head' }, h('b', { class: 'mono' }, r.id),
            h('div', { class: 'votes' }, Object.keys(r.votes || {}).map(function (k) { return h('span', { class: 'pill' }, k + ' × ' + r.votes[k]); })),
            h('span', { class: 'faint' }, 'top support ' + pct(r.support, 0))),
          h('pre', { class: 'block case-input' }, r.input),
          h('div', { class: 'verdicts' }, (r.verdicts || []).map(function (v) { return verdictCard(v, plurality(r.votes)); }))));
      });
      if (cases.length > shown.length) {
        host.appendChild(h('div', { class: 'pager' }, 'showing ' + shown.length + ' of ' + cases.length,
          h('button', { class: 'btn', type: 'button', onclick: function () { state.showAllCases = true; draw(); } }, 'Show all')));
      }
    }
    draw();
    s.appendChild(host);
    return s;
  }

  // ------------------------------------------------------------------ flips

  function flips() {
    var f = cmp.flips;
    var s = section('flips', 'Flipped records', 'vs baseline ' + cmp.baseline_id + ' · ' + f.matched + ' records matched by id');
    var host = h('div');
    s.appendChild(host);
    function draw() {
      host.textContent = '';
      var tabs = [
        { key: 'to_wrong', label: 'Correct → wrong', n: f.to_wrong.length },
        { key: 'to_right', label: 'Wrong → correct', n: f.to_right.length },
        { key: 'changed', label: 'Other changes', n: f.changed.length }
      ];
      host.appendChild(h('div', { class: 'toolbar' }, seg(tabs, state.flipTab, function (k) { state.flipTab = k; draw(); }),
        h('span', { class: 'spacer' }),
        f.only_in_current || f.only_in_baseline ? h('span', { class: 'faint' }, f.only_in_current + ' new · ' + f.only_in_baseline + ' missing vs baseline') : null));
      var list = f[state.flipTab];
      if (!list.length) { host.appendChild(h('div', { class: 'panel empty' }, 'No records in this group.')); return; }
      var body = h('tbody');
      list.forEach(function (e) {
        var open = false;
        var detail = h('tr', { class: 'detail', style: 'display:none' }, h('td', { colspan: 6 },
          h('div', { class: 'detail-grid detail' },
            h('div', null, h('h4', null, 'Baseline · ' + (e.before || 'none') + ' (' + e.outcome_before.replace(/_/g, ' ') + ')'), h('pre', { class: 'block' }, e.reasoning_before || '—')),
            h('div', null, h('h4', null, 'Current · ' + (e.after || 'none') + ' (' + e.outcome_after.replace(/_/g, ' ') + ')'), h('pre', { class: 'block' }, e.reasoning_after || '—'))),
          h('div', { class: 'detail', style: 'margin-top:12px' }, h('h4', null, 'Input'), h('pre', { class: 'block' }, e.input))));
        body.appendChild(h('tr', { class: 'row', onclick: function () { open = !open; detail.style.display = open ? '' : 'none'; } },
          h('td', { class: 'mono' }, e.id),
          h('td', { class: 'input' }, h('div', { class: 'clip' }, e.input)),
          h('td', null, lbl(e.expected)),
          h('td', null, lbl(e.before)),
          h('td', null, lbl(e.after)),
          h('td', null, outcomeEl(e.outcome_after))));
        body.appendChild(detail);
      });
      host.appendChild(h('div', { class: 'panel table-scroll records' }, h('table', null,
        h('thead', null, h('tr', null, h('th', null, 'ID'), h('th', null, 'Input'), h('th', null, 'Expected'),
          h('th', null, 'Baseline'), h('th', null, 'Current'), h('th', null, 'Outcome now'))), body)));
    }
    draw();
    return s;
  }

  // ---------------------------------------------------------------- records

  var recordsHost = null;

  function counts() {
    var c = { all: records.length, failed: 0 };
    records.forEach(function (r) { c[r.outcome] = (c[r.outcome] || 0) + 1; if (isFailed(r)) c.failed++; });
    return c;
  }

  function matches(r) {
    if (state.cell) {
      if (r.expected !== state.cell.actual) return false;
      if (state.cell.kind === 'label' && (r.predicted !== state.cell.predicted || r.outcome === 'parse_failure')) return false;
      if (state.cell.kind === 'parse_failure' && r.outcome !== 'parse_failure') return false;
      if (state.cell.kind === 'error' && r.outcome !== 'error') return false;
    }
    if (state.filter === 'failed' && !isFailed(r)) return false;
    if (state.filter !== 'failed' && state.filter !== 'all' && r.outcome !== state.filter) return false;
    if (state.search) {
      var q = state.search.toLowerCase();
      var hay = [r.id, r.input, r.expected, r.predicted, r.reasoning, r.response_text]
        .concat((r.verdicts || []).map(function (v) { return (v.label || '') + ' ' + (v.reasoning || ''); }))
        .join(' ').toLowerCase();
      if (hay.indexOf(q) === -1) return false;
    }
    return true;
  }

  function recordsSection() {
    var s = section('records', 'Records', 'failures shown first: that is what you came to read');
    recordsHost = h('div');
    s.appendChild(recordsHost);
    drawRecords();
    return s;
  }

  function drawRecords() {
    var c = counts();
    var order = mode === 'label'
      ? [['failed', 'No consensus'], ['consensus', 'Consensus'], ['all', 'All']]
      : [['failed', 'Failed'], ['all', 'All'], ['correct', 'Correct'], ['incorrect', 'Incorrect'],
         ['parse_failure', 'Parse failure'], ['error', 'Error'], ['no_consensus', 'No consensus'], ['invalid_gold', 'Invalid gold']];
    var tabs = order.filter(function (o) { return o[0] === 'failed' || o[0] === 'all' || c[o[0]]; })
      .map(function (o) { return { key: o[0], label: o[1], n: c[o[0]] || 0 }; });

    var rows = records.filter(matches);
    if (state.sort) {
      var k = state.sort.key, dir = state.sort.dir;
      rows = rows.slice().sort(function (a, b) {
        var x = String(a[k] === null || a[k] === undefined ? '' : a[k]);
        var y = String(b[k] === null || b[k] === undefined ? '' : b[k]);
        return x.localeCompare(y, undefined, { numeric: true }) * dir;
      });
    }
    var pages = Math.max(1, Math.ceil(rows.length / PAGE));
    if (state.page >= pages) state.page = pages - 1;
    var pageRows = rows.slice(state.page * PAGE, (state.page + 1) * PAGE);

    var search = h('input', {
      class: 'search', type: 'search', placeholder: 'Search id, input, labels, reasoning…', value: state.search,
      oninput: function (e) { state.search = e.target.value; state.page = 0; drawRecordsKeepFocus(); }
    });
    recordsHost.textContent = '';
    recordsHost.appendChild(h('div', { class: 'toolbar' },
      seg(tabs, state.filter, function (k) { state.filter = k; state.page = 0; drawRecords(); }),
      state.cell ? h('span', { class: 'chip-filter' }, state.cell.actual + ' → ' + state.cell.predicted,
        h('button', { type: 'button', onclick: function () { state.cell = null; drawRecords(); if (matrixHost) drawMatrix(); } }, '×')) : null,
      h('span', { class: 'spacer' }), search));

    var judge = mode !== 'eval';
    function th(key, text) {
      var arrow = state.sort && state.sort.key === key ? (state.sort.dir > 0 ? ' ▲' : ' ▼') : '';
      return h('th', { class: 'sortable', onclick: function () {
        state.sort = state.sort && state.sort.key === key ? (state.sort.dir > 0 ? { key: key, dir: -1 } : null) : { key: key, dir: 1 };
        drawRecords();
      } }, text + arrow);
    }
    var head = h('tr', null, th('id', 'ID'), h('th', null, 'Input'),
      mode === 'label' ? null : th('expected', mode === 'score' ? 'Consensus' : 'Expected'),
      th('predicted', mode === 'label' ? 'Consensus' : mode === 'score' ? 'Production' : 'Predicted'),
      judge ? h('th', null, 'Votes') : null, th('outcome', 'Outcome'));
    var colspan = head.children.length;
    var body = h('tbody');
    if (!pageRows.length) body.appendChild(h('tr', null, h('td', { colspan: colspan, class: 'empty' }, 'No records match.')));
    pageRows.forEach(function (r) {
      var open = !!state.expanded[r.id];
      body.appendChild(h('tr', { class: 'row', onclick: function () { state.expanded[r.id] = !open; drawRecords(); } },
        h('td', { class: 'mono' }, r.id),
        h('td', { class: 'input' }, h('div', { class: 'clip' }, r.input)),
        mode === 'label' ? null : h('td', null, lbl(r.expected)),
        h('td', null, lbl(r.predicted)),
        judge ? h('td', { class: 'mono faint' }, voteSummary(r)) : null,
        h('td', null, outcomeEl(r.outcome))));
      if (open) body.appendChild(h('tr', { class: 'detail' }, h('td', { colspan: colspan }, recordDetail(r))));
    });
    var table = h('div', { class: 'panel table-scroll records' }, h('table', null, h('thead', null, head), body),
      h('div', { class: 'pager' },
        h('span', null, rows.length + ' record(s)' + (rows.length > PAGE ? ' · page ' + (state.page + 1) + ' of ' + pages : '')),
        rows.length > PAGE ? h('span', null,
          h('button', { class: 'btn', type: 'button', disabled: state.page === 0, onclick: function () { state.page--; drawRecords(); } }, '← Prev'), ' ',
          h('button', { class: 'btn', type: 'button', disabled: state.page >= pages - 1, onclick: function () { state.page++; drawRecords(); } }, 'Next →')) : null));
    recordsHost.appendChild(table);
  }

  function drawRecordsKeepFocus() {
    drawRecords();
    var input = recordsHost.querySelector('input.search');
    if (input) { input.focus(); input.setSelectionRange(input.value.length, input.value.length); }
  }

  function voteSummary(r) {
    var v = r.verdicts || [];
    if (!v.length) return '—';
    var top = r.consensus || r.predicted;
    var agree = v.filter(function (x) { return x.label && x.label === top; }).length;
    if (!r.consensus_reached && r.votes) {
      var best = 0; for (var k in r.votes) best = Math.max(best, r.votes[k]);
      return best + '/' + v.length;
    }
    return agree + '/' + v.length;
  }

  function recordDetail(r) {
    var extra = {};
    var fields = r.fields || {};
    Object.keys(fields).forEach(function (k) { extra[k] = fields[k]; });
    var single = (r.verdicts || []).length === 1 ? r.verdicts[0] : null;
    var why = r.reasoning || (single && single.reasoning) || null;
    var raw = r.response_text || (single && single.response_text) || null;
    var err = r.error || (single && single.error) || null;
    return h('div', { class: 'detail' },
      h('div', { class: 'detail-grid' },
        h('div', null, h('h4', null, 'Input'), h('pre', { class: 'block' }, r.input)),
        h('div', null,
          why ? [h('h4', null, 'Reasoning'), h('pre', { class: 'block' }, why)] : null,
          raw && raw !== why ? [h('h4', { style: 'margin-top:10px' }, 'Raw response'), h('pre', { class: 'block' }, raw)] : null,
          err ? [h('h4', { style: 'margin-top:10px' }, 'Problem'), h('pre', { class: 'block' }, err)] : null,
          !why && !raw && !err && mode === 'eval' ? h('div', { class: 'faint' }, 'No response text stored.') : null)),
      (r.verdicts || []).length > 1 ? [h('h4', { style: 'margin-top:14px' }, 'Verdicts'),
        h('div', { class: 'verdicts' }, r.verdicts.map(function (v) { return verdictCard(v, r.consensus); }))] : null,
      h('details', { class: 'box', style: 'margin-top:14px' }, h('summary', null, 'All fields'),
        h('div', { class: 'body' }, h('pre', { class: 'block' }, JSON.stringify(extra, null, 2)))));
  }

  // -------------------------------------------------------- prompt & config

  function promptConfig() {
    var s = section('prompt', 'Prompt & config', man.prompt_hash ? 'prompt hash ' + man.prompt_hash.slice(0, 12) : null);
    var changed = cmp && cmp.prompt_changed;
    s.appendChild(h('details', { class: 'box', open: true },
      h('summary', null, 'Prompt', cmp ? h('span', { class: 'pill ' + (changed ? 'warn' : '') }, changed ? 'changed vs baseline' : 'same as baseline') : null),
      h('div', { class: 'body' }, changed ? diffView(cmp.prompt_diff) : h('pre', { class: 'block' }, run.prompt || ''))));
    if (changed) {
      s.appendChild(h('details', { class: 'box' }, h('summary', null, 'Current prompt (full text)'),
        h('div', { class: 'body' }, h('pre', { class: 'block' }, run.prompt || ''))));
    }
    if (cmp) {
      var cd = cmp.config_diff || [];
      s.appendChild(h('details', { class: 'box', open: cd.length > 0 && cd.length < 30 },
        h('summary', null, 'Config diff vs baseline', h('span', { class: 'pill' }, cd.length + ' key(s)')),
        h('div', { class: 'body' }, cd.length ? h('div', { class: 'table-scroll' }, h('table', null,
          h('thead', null, h('tr', null, h('th', null, 'Key'), h('th', null, 'Baseline'), h('th', null, 'Current'))),
          h('tbody', null, cd.map(function (row) {
            return h('tr', null, h('td', { class: 'mono' }, row.key),
              h('td', { class: 'mono' }, JSON.stringify(row.before)), h('td', { class: 'mono' }, JSON.stringify(row.after)));
          })))) : h('div', { class: 'faint' }, 'No config differences.'))));
    }
    s.appendChild(h('details', { class: 'box' }, h('summary', null, 'Config snapshot', h('span', { class: 'faint mono' }, (man.config_hash || '').slice(0, 12))),
      h('div', { class: 'body' }, h('pre', { class: 'block' }, run.config_text || ''))));
    return s;
  }

  function diffView(lines) {
    return h('div', { class: 'diff' }, lines.map(function (l) {
      return h('div', { class: l.op === 'add' ? 'add' : l.op === 'del' ? 'del' : '' }, l.text || ' ');
    }));
  }

  // ------------------------------------------------------------------ usage

  function usage() {
    var s = section('usage', 'Usage', 'tokens, cost and endpoint traffic');
    var u = M.usage || {};
    var bm = u.by_model || {};
    var modelRows = Object.keys(bm).map(function (k) {
      var m = bm[k];
      return h('tr', null, h('td', null, k), h('td', { class: 'num' }, int(m.calls)), h('td', { class: 'num' }, int(m.cached)),
        h('td', { class: 'num' }, int(m.tokens_in)), h('td', { class: 'num' }, int(m.tokens_out)), h('td', { class: 'num' }, money(m.cost)));
    });
    var eps = M.endpoints || [];
    var epRows = eps.map(function (e) {
      return h('tr', null, h('td', { class: 'mono' }, e.endpoint), h('td', { class: 'mono faint' }, e.url),
        h('td', { class: 'num' }, int(e.requests)), h('td', { class: 'num' }, int(e.successes)),
        h('td', { class: 'num' }, int(e.rate_limited)), h('td', { class: 'num' }, int(e.server_errors)),
        h('td', { class: 'num' }, int(e.auth_failures)), h('td', null, e.disabled ? h('span', { class: 'pill bad' }, 'disabled') : h('span', { class: 'pill good' }, 'ok')));
    });
    s.appendChild(h('div', { class: 'grid' },
      h('div', { class: 'panel table-scroll' }, h('table', null,
        h('thead', null, h('tr', null, h('th', null, 'Model'), h('th', { class: 'num' }, 'Calls'), h('th', { class: 'num' }, 'Cached'),
          h('th', { class: 'num' }, 'Tokens in'), h('th', { class: 'num' }, 'Tokens out'), h('th', { class: 'num' }, 'Cost'))),
        h('tbody', null, modelRows.length ? modelRows : h('tr', null, h('td', { colspan: 6, class: 'empty' }, 'No calls.'))))),
      eps.length ? h('div', { class: 'panel table-scroll' }, h('table', null,
        h('thead', null, h('tr', null, h('th', null, 'Endpoint'), h('th', null, 'URL'), h('th', { class: 'num' }, 'Requests'),
          h('th', { class: 'num' }, 'OK'), h('th', { class: 'num' }, '429'), h('th', { class: 'num' }, '5xx'),
          h('th', { class: 'num' }, 'Auth fail'), h('th', null, 'State'))),
        h('tbody', null, epRows))) : null,
      (M.gates || []).length ? h('div', { class: 'panel table-scroll' }, h('table', null,
        h('thead', null, h('tr', null, h('th', null, 'Gate'), h('th', null, 'Result'), h('th', null, 'Detail'))),
        h('tbody', null, M.gates.map(function (g) {
          return h('tr', null, h('td', { class: 'mono' }, g.name),
            h('td', null, h('span', { class: 'pill ' + (g.passed ? 'good' : 'bad') }, g.passed ? 'pass' : 'fail')),
            h('td', null, g.message));
        })))) : null));
    return s;
  }

  // ------------------------------------------------------------------- main

  function main() {
    var app = document.getElementById('app');
    app.appendChild(nav());
    var wrap = h('div', { class: 'wrap' });
    wrap.appendChild(header());
    wrap.appendChild(kpis());
    if (M.classification && labels.length) {
      wrap.appendChild(perLabel());
      wrap.appendChild(matrix());
    }
    if (mode !== 'eval') {
      wrap.appendChild(judgePanel());
      if ((M.consensus || {}).not_covered) wrap.appendChild(noConsensus());
    }
    if (cmp) wrap.appendChild(flips());
    wrap.appendChild(recordsSection());
    wrap.appendChild(promptConfig());
    wrap.appendChild(usage());
    wrap.appendChild(h('footer', null, 'Generated by twverdict ' + (D.twverdict_version || '') + ' at ' + D.generated_at +
      ' · self-contained file, no network access'));
    app.appendChild(wrap);
  }

  main();
})();
