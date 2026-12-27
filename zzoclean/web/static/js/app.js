/* ==========================================================================
   zzoClean — local web UI
   ========================================================================== */
(function () {
  'use strict';

  var I18N = window.I18N || {};
  var LANG = window.LANG || 'en';
  var IS_RTL = !!window.IS_RTL;
  var ABOUT = window.ABOUT || {};
  var PLAT = (window.APP && window.APP.platform) || { name: '', label: '', home: '', is_windows: false };

  var view = document.getElementById('view');

  // ------------------------------------------------------------- helpers --
  function t(key, fallback) {
    if (key && I18N[key] != null && I18N[key] !== '') return I18N[key];
    return fallback != null ? fallback : (key || '');
  }
  function esc(v) {
    return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function fmtSize(n) {
    n = Number(n) || 0;
    var units = ['B', 'KB', 'MB', 'GB', 'TB', 'PB'];
    var i = 0;
    while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
    if (i === 0) return Math.round(n) + ' B';
    return (n >= 100 ? n.toFixed(0) : n.toFixed(1)) + ' ' + units[i];
  }
  function fmtNum(n) {
    try { return Number(n || 0).toLocaleString(LANG === 'fa' ? 'fa-IR' : 'en-US'); }
    catch (e) { return String(n || 0); }
  }
  function fmtTime(ts) {
    try {
      return new Date(Number(ts) * 1000).toLocaleString(LANG === 'fa' ? 'fa-IR' : 'en-US', { dateStyle: 'medium', timeStyle: 'short' });
    } catch (e) { return ''; }
  }
  function svgIcon(name, cls) {
    return '<svg' + (cls ? ' class="' + cls + '"' : '') + ' viewBox="0 0 24 24" aria-hidden="true"><use href="#i-' + name + '"/></svg>';
  }
  function api(path, opts) {
    opts = opts || {};
    opts.headers = Object.assign({ 'Content-Type': 'application/json' }, opts.headers || {});
    return fetch(path, opts).then(function (res) {
      return res.text().then(function (text) {
        var data = null;
        try { data = text ? JSON.parse(text) : null; } catch (e) { data = null; }
        if (!res.ok) {
          var err = new Error((data && (data.error || data.code)) || ('HTTP ' + res.status));
          err.status = res.status; err.data = data;
          throw err;
        }
        return data;
      });
    });
  }
  var toastTimer = null;
  function showToast(msg, ms) {
    var el = document.getElementById('toast');
    el.textContent = msg;
    el.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.classList.remove('show'); }, ms || 2400);
  }
  function loadingBlock(text) {
    return '<div class="loading"><div class="spinner"></div><div>' + esc(text || t('loading')) + '</div></div>';
  }
  function emptyBlock(text, actHtml) {
    return '<div class="empty">' + svgIcon('info') + '<div>' + esc(text || t('empty')) + '</div>' + (actHtml || '') + '</div>';
  }

  // --------------------------------------------------------------- state --
  var S = {
    view: 'overview',
    overview: null, overviewTimer: null,
    scan: null, scanError: null, scanning: false, selected: {}, showEmpty: false, cleanMode: 'trash',
    analyze: { path: null, data: null, loading: false, error: null, selected: {}, sizes: {} },
    apps: { list: null, loading: false, error: null, query: '', activeId: null, leftovers: null, loLoading: false, loSelected: {} },
    leftovers: { data: null, loading: false, error: null, selected: {} },
    startup: { data: null, loading: false, error: null },
    history: { data: null, loading: false, error: null },
    settings: { data: null, loading: false, error: null }
  };

  var GROUP_ORDER = ['system', 'app_cache', 'logs', 'trash', 'browser', 'developer', 'projects'];
  var VIEW_TITLES = {
    overview: 'overview_title', clean: 'clean_title', analyze: 'analyze_title', apps: 'apps_title',
    leftovers: 'leftovers_title', startup: 'startup_title', history: 'history_title', settings: 'settings_title'
  };

  // --------------------------------------------------------------- modal --
  var modal = document.getElementById('modal');
  function openModal(title, bodyHtml, footerHtml) {
    document.getElementById('modal-title').textContent = title || '';
    document.getElementById('modal-body').innerHTML = bodyHtml || '';
    document.getElementById('modal-footer').innerHTML = footerHtml || '';
    modal.classList.add('open');
  }
  function closeModal() {
    modal.classList.remove('open');
    document.getElementById('modal-body').innerHTML = '';
    document.getElementById('modal-footer').innerHTML = '';
  }
  function setModalBusy(text) {
    var body = document.getElementById('modal-body');
    body.innerHTML = loadingBlock(text || t('working'));
    document.getElementById('modal-footer').innerHTML = '<button type="button" class="btn btn-ghost" id="m-cancel">' + esc(t('cancel')) + '</button>';
    var c = document.getElementById('m-cancel');
    if (c) c.onclick = closeModal;
  }
  function modePicker(selected) {
    var trash = selected !== 'permanent';
    return '<div class="mode-picker">' +
      '<label class="mode-option"><input type="radio" name="clean-mode" value="trash"' + (trash ? ' checked' : '') + '>' +
      '<div><div class="mo-title">' + esc(t('mode_trash')) + '</div><div class="mo-desc">' + esc(t('mode_trash_hint')) + '</div></div></label>' +
      '<label class="mode-option"><input type="radio" name="clean-mode" value="permanent"' + (!trash ? ' checked' : '') + '>' +
      '<div><div class="mo-title">' + esc(t('mode_permanent')) + '</div><div class="mo-desc">' + esc(t('mode_permanent_hint')) + '</div></div></label>' +
      '</div>';
  }
  function selectedModeFromModal() {
    var el = document.querySelector('#modal input[name="clean-mode"]:checked');
    return el ? el.value : 'trash';
  }

  // ------------------------------------------------------------- sidebar --
  function stopTimers() {
    if (S.overviewTimer) { clearInterval(S.overviewTimer); S.overviewTimer = null; }
  }
  function switchView(name, skipHash) {
    if (!VIEW_TITLES[name]) name = 'overview';
    S.view = name;
    var items = document.querySelectorAll('.nav-item[data-view]');
    for (var i = 0; i < items.length; i++) items[i].classList.toggle('active', items[i].getAttribute('data-view') === name);
    document.getElementById('page-title').textContent = t(VIEW_TITLES[name]);
    stopTimers();
    if (!skipHash) { try { history.replaceState(null, '', '#' + name); } catch (e) { location.hash = name; } }
    view.scrollTop = 0;
    if (name === 'overview') renderOverview();
    else if (name === 'clean') renderClean();
    else if (name === 'analyze') renderAnalyze();
    else if (name === 'apps') renderApps();
    else if (name === 'leftovers') renderLeftovers();
    else if (name === 'startup') renderStartup();
    else if (name === 'history') renderHistory();
    else if (name === 'settings') renderSettings();
  }

  function refreshCurrent() {
    if (S.view === 'overview') loadOverview();
    else if (S.view === 'clean') { S.scan = null; S.scanError = null; S.selected = {}; loadScan(); }
    else if (S.view === 'analyze') loadAnalyze(S.analyze.path || PLAT.home || '~');
    else if (S.view === 'apps') { S.apps.list = null; S.apps.activeId = null; S.apps.leftovers = null; loadApps(); }
    else if (S.view === 'leftovers') { S.leftovers.data = null; loadLeftovers(); }
    else if (S.view === 'startup') loadStartup();
    else if (S.view === 'history') loadHistory();
    else if (S.view === 'settings') loadSettings();
  }

  // ============================================================= OVERVIEW ==
  function renderOverview() {
    view.innerHTML = loadingBlock(t('loading'));
    loadOverview();
  }
  function loadOverview(silent) {
    api('/api/overview').then(function (data) {
      S.overview = data;
      if (S.view === 'overview') paintOverview(data);
    }).catch(function (err) {
      if (!silent && S.view === 'overview') {
        view.innerHTML = emptyBlock(t('error') + ': ' + err.message);
      }
    });
    if (!S.overviewTimer) {
      S.overviewTimer = setInterval(function () {
        if (S.view !== 'overview') return;
        api('/api/overview').then(function (d) { S.overview = d; if (S.view === 'overview') paintOverview(d); }).catch(function () {});
      }, 5000);
    }
  }
  function barClass(pct) {
    if (pct >= 92) return 'crit';
    if (pct >= 80) return 'warn';
    return '';
  }
  function paintOverview(d) {
    var score = Number(d.health_score || 0);
    var ringColor = score >= 85 ? 'var(--green)' : score >= 65 ? 'var(--amber)' : 'var(--red)';
    var healthLabel = t('health_' + (d.health_label || 'good'), d.health_label || '');
    var mem = d.memory || {}, cpu = d.cpu || {}, disk = d.disk || {};
    var last = d.last_clean;

    var html = '<div class="cards cols-4" style="margin-bottom:14px">';

    html += '<div class="card" style="display:flex;align-items:center;gap:14px">' +
      '<div class="ring" style="--p:' + score + ';--ring-color:' + ringColor + '"><div class="ring-inner"><div class="ring-score">' + score + '</div><div class="ring-max">/ 100</div></div></div>' +
      '<div style="min-width:0"><div class="card-title" style="margin-bottom:2px">' + svgIcon('shield') + esc(t('health_score')) + '</div>' +
      '<div class="hero-big" style="font-size:20px">' + esc(healthLabel) + '</div>' +
      '<div class="hero-sub">' + esc(d.platform_label || '') + (d.hostname ? ' · ' + esc(d.hostname) : '') + '</div></div></div>';

    html += '<div class="card"><div class="card-title">' + svgIcon('disk') + esc(t('disk_usage')) + '</div>' +
      '<div class="metric-row"><span class="metric-value">' + esc(String(disk.percent != null ? disk.percent : 0)) + '%</span><span class="metric-sub">' + esc(t('used')) + '</span></div>' +
      '<div class="bar ' + barClass(disk.percent || 0) + '"><i style="width:' + Math.min(100, disk.percent || 0) + '%"></i></div>' +
      '<div class="metric-foot"><span>' + esc(disk.used_human || fmtSize(disk.used)) + ' / ' + esc(disk.total_human || fmtSize(disk.total)) + '</span><span>' + esc(disk.free_human || fmtSize(disk.free)) + ' ' + esc(t('free')) + '</span></div></div>';

    html += '<div class="card"><div class="card-title">' + svgIcon('cpu') + esc(t('memory')) + '</div>' +
      '<div class="metric-row"><span class="metric-value">' + esc(String(mem.percent != null ? mem.percent : 0)) + '%</span><span class="metric-sub">' + esc(t('used')) + '</span></div>' +
      '<div class="bar ' + barClass(mem.percent || 0) + '"><i style="width:' + Math.min(100, mem.percent || 0) + '%"></i></div>' +
      '<div class="metric-foot"><span>' + esc(mem.used_human || fmtSize(mem.used)) + ' / ' + esc(mem.total_human || fmtSize(mem.total)) + '</span><span>' + esc(t('uptime')) + ' ' + esc(d.uptime || '—') + '</span></div></div>';

    html += '<div class="card"><div class="card-title">' + svgIcon('overview') + esc(t('cpu')) + '</div>' +
      '<div class="metric-row"><span class="metric-value">' + esc(String(cpu.percent != null ? cpu.percent : 0)) + '%</span><span class="metric-sub">' + esc(fmtNum(cpu.count || 0)) + ' ' + esc(t('cores', 'cores')) + '</span></div>' +
      '<div class="bar ' + barClass(cpu.percent || 0) + '"><i style="width:' + Math.min(100, cpu.percent || 0) + '%"></i></div>' +
      '<div class="metric-foot"><span>' + (cpu.load && cpu.load.length ? esc(cpu.load.join(' / ')) : '') + '</span><span>' + esc(t('uptime')) + ' ' + esc(d.uptime || '—') + '</span></div></div>';
    html += '</div>';

    // action cards
    html += '<div class="cards cols-3" style="margin-bottom:14px">' +
      '<div class="card action-card"><div class="action-icon blue">' + svgIcon('clean') + '</div><h3>' + esc(t('card_clean_title')) + '</h3><p>' + esc(t('card_clean_desc')) + '</p><button type="button" class="btn btn-primary" data-go="clean">' + esc(t('open')) + '</button></div>' +
      '<div class="card action-card"><div class="action-icon green">' + svgIcon('analyze') + '</div><h3>' + esc(t('card_analyze_title')) + '</h3><p>' + esc(t('card_analyze_desc')) + '</p><button type="button" class="btn btn-primary" data-go="analyze">' + esc(t('open')) + '</button></div>' +
      '<div class="card action-card"><div class="action-icon purple">' + svgIcon('apps') + '</div><h3>' + esc(t('card_apps_title')) + '</h3><p>' + esc(t('card_apps_desc')) + '</p><button type="button" class="btn btn-primary" data-go="apps">' + esc(t('open')) + '</button></div>' +
      '</div>';

    // quick actions
    html += '<div class="cards cols-2">' +
      '<div class="card"><div class="card-title">' + svgIcon('globe') + esc(t('quick_actions')) + '</div>' +
      '<div class="quick-row"><div class="quick-icon">' + svgIcon('refresh') + '</div><div class="quick-text"><div class="quick-title">' + esc(t('card_dns_title')) + '</div><div class="quick-sub">' + esc(t('card_dns_desc')) + '</div></div>' +
      '<button type="button" class="btn" id="dns-btn">' + esc(t('card_dns_title')) + '</button></div></div>' +
      '<div class="card"><div class="card-title">' + svgIcon('history') + esc(t('last_clean')) + '</div>';
    if (last) {
      html += '<div class="quick-row"><div class="quick-icon">' + svgIcon('check') + '</div><div class="quick-text"><div class="quick-title">' + esc(t('history_action.' + last.action, last.action)) + ' — ' + esc(fmtSize(last.bytes || 0)) + '</div><div class="quick-sub">' + esc(fmtTime(last.ts)) + ' · ' + esc(fmtNum(last.items || 0)) + ' ' + esc(t('items')) + '</div></div></div>';
    } else {
      html += '<p>' + esc(t('never')) + '</p>';
    }
    html += '</div></div>';

    if (d.disks && d.disks.length > 1) {
      html += '<div class="card" style="margin-top:14px"><div class="card-title">' + svgIcon('disk') + esc(t('disk_usage')) + '</div>';
      d.disks.forEach(function (dk) {
        html += '<div class="quick-row" style="margin-bottom:10px"><div class="quick-text"><div class="quick-title">' + esc(dk.mount) + ' <span class="muted" style="font-weight:400">' + esc(dk.fstype || '') + '</span></div>' +
          '<div class="bar ' + barClass(dk.percent) + '" style="margin:6px 0 4px"><i style="width:' + Math.min(100, dk.percent || 0) + '%"></i></div>' +
          '<div class="quick-sub">' + esc(dk.used_human || fmtSize(dk.used)) + ' / ' + esc(dk.total_human || fmtSize(dk.total)) + ' · ' + esc(String(dk.percent)) + '%</div></div></div>';
      });
      html += '</div>';
    }

    view.innerHTML = html;

    var goBtns = view.querySelectorAll('[data-go]');
    for (var i = 0; i < goBtns.length; i++) {
      goBtns[i].onclick = function () { switchView(this.getAttribute('data-go')); };
    }
    var dnsBtn = document.getElementById('dns-btn');
    if (dnsBtn) {
      dnsBtn.onclick = function () {
        dnsBtn.disabled = true;
        api('/api/flush-dns', { method: 'POST', body: JSON.stringify({ elevate: false }) }).then(function (res) {
          showToast(res.ok ? t('card_dns_done') : (res.message || t('card_dns_failed')));
        }).catch(function (err) { showToast(t('card_dns_failed') + ': ' + err.message); })
          .then(function () { dnsBtn.disabled = false; });
      };
    }
  }

  // ================================================================ CLEAN ==
  function targetLabel(tg) {
    if (tg.source === 'project') {
      return esc(tg.name) + (tg.description ? ' <span class="muted" style="font-weight:400">· ' + esc(tg.description) + '</span>' : '');
    }
    return esc(t('target.' + tg.id, tg.name));
  }
  function targetIcon(tg) {
    if (tg.source === 'project') return tg.icon === 'hammer' ? 'hammer' : 'package';
    return tg.icon || 'folder';
  }
  function renderClean() {
    if (!S.scan && !S.scanning) {
      loadScan();
    } else {
      paintClean();
    }
  }
  function loadScan() {
    S.scanning = true; S.scanError = null; paintClean();
    api('/api/scan').then(function (data) {
      S.scan = data;
      S.selected = {};
      (data.targets || []).forEach(function (tg) {
        if (!tg.skipped && tg.bytes > 0) S.selected[tg.id] = true;
      });
      S.scanning = false;
      if (S.view === 'clean') paintClean();
    }).catch(function (err) {
      S.scanning = false; S.scanError = err.message;
      if (S.view === 'clean') paintClean();
    });
  }
  function selectedTargetIds() {
    return Object.keys(S.selected).filter(function (id) { return S.selected[id]; });
  }
  function paintClean() {
    if (S.scanning) {
      view.innerHTML = '<div class="summary-bar"><div class="summary-main"><div class="summary-label">' + esc(t('potential_space')) + '</div><div class="summary-value">…</div></div><div class="summary-meta">' + esc(t('scanning_targets')) + '</div></div>' + loadingBlock(t('scanning_targets'));
      return;
    }
    if (S.scanError) {
      view.innerHTML = emptyBlock(t('scan_failed') + ': ' + S.scanError, '<button type="button" class="btn btn-primary" id="rescan-btn">' + esc(t('rescan')) + '</button>');
      var rb = document.getElementById('rescan-btn');
      if (rb) rb.onclick = function () { S.scan = null; loadScan(); };
      return;
    }
    var data = S.scan;
    if (!data) { view.innerHTML = loadingBlock(t('loading')); return; }

    var targets = data.targets || [];
    var byId = {};
    targets.forEach(function (tg) { byId[tg.id] = tg; });
    var ids = selectedTargetIds().filter(function (id) { return byId[id] && !byId[id].skipped && byId[id].bytes > 0; });
    var selBytes = 0, selItems = 0, selFiles = 0;
    ids.forEach(function (id) { selBytes += byId[id].bytes; selItems += byId[id].items; selFiles += byId[id].files; });

    var html = '<div class="summary-bar">' +
      '<div class="summary-main"><div class="summary-label">' + esc(t('potential_space')) + '</div>' +
      '<div class="summary-value">' + esc(fmtSize(data.totals ? data.totals.bytes : 0)) + '</div>' +
      '<div class="summary-meta">' + esc(fmtNum(data.totals ? data.totals.items : 0)) + ' ' + esc(t('items')) + ' · ' + esc(fmtNum(data.totals ? data.totals.files : 0)) + ' ' + esc(t('files')) + '</div></div>' +
      '<div class="summary-actions">' +
      '<button type="button" class="btn" id="sel-all-btn">' + esc(t('select_all')) + '</button>' +
      '<button type="button" class="btn" id="sel-none-btn">' + esc(t('deselect_all')) + '</button>' +
      '<label class="btn btn-ghost" style="cursor:pointer"><input type="checkbox" id="show-empty-cb"' + (S.showEmpty ? ' checked' : '') + ' style="margin-inline-end:6px">' + esc(t('show_empty')) + '</label>' +
      '<button type="button" class="btn" id="rescan-btn">' + svgIcon('refresh') + esc(t('rescan')) + '</button>' +
      '<button type="button" class="btn btn-primary btn-lg" id="clean-btn"' + (ids.length ? '' : ' disabled') + '>' + svgIcon('clean') + esc(t('clean_selected')) + ' · ' + esc(fmtSize(selBytes)) + (ids.length ? ' (' + esc(fmtNum(ids.length)) + ')' : '') + '</button>' +
      '</div></div>';

    if (!targets.length) {
      html += emptyBlock(t('clean_scan_first'));
      view.innerHTML = html;
      bindClean();
      return;
    }

    var groups = {};
    targets.forEach(function (tg) {
      var visible = S.showEmpty || (!tg.skipped && tg.bytes > 0);
      if (!visible) return;
      (groups[tg.group] = groups[tg.group] || []).push(tg);
    });
    var groupNames = GROUP_ORDER.filter(function (g) { return groups[g]; });
    Object.keys(groups).forEach(function (g) { if (groupNames.indexOf(g) < 0) groupNames.push(g); });
    if (!groupNames.length) {
      html += emptyBlock(t('clean_scan_first'));
    }
    groupNames.forEach(function (g) {
      var list = groups[g].slice().sort(function (a, b) { return (b.bytes || 0) - (a.bytes || 0); });
      var gt = (data.group_totals || {})[g] || { bytes: 0, items: 0 };
      html += '<div class="group"><div class="group-head"><span class="group-name">' + esc(t('group.' + g, g)) + '</span>' +
        '<span class="group-total">' + esc(fmtSize(gt.bytes)) + ' · ' + esc(fmtNum(gt.items)) + ' ' + esc(t('items')) + '</span></div>' +
        '<div class="group-list">';
      if (g === 'projects') {
        html += '<div class="target-row" style="padding:8px 14px;background:var(--sel)"><span class="target-desc" style="margin:0">' + esc(t('projects_note')) + '</span></div>';
      }
      list.forEach(function (tg) {
        var empty = tg.skipped || tg.bytes === 0;
        var checked = !!S.selected[tg.id] && !empty;
        var skipTxt = '';
        if (tg.skipped) skipTxt = tg.skip_reason === 'symlink' ? t('skip_symlink') : (tg.skip_reason === 'missing' || !tg.skip_reason ? t('skip_missing') : tg.skip_reason);
        var sub = [];
        if (tg.description && tg.source !== 'project') sub.push(tg.description);
        var paths = tg.paths || [];
        if (paths.length) sub.push(paths.join('  ·  '));
        html += '<div class="target-row' + (empty ? ' dim' : '') + (checked ? ' checked' : '') + '" data-tid="' + esc(tg.id) + '">' +
          '<input type="checkbox" data-cb="' + esc(tg.id) + '"' + (checked ? ' checked' : '') + (empty ? ' disabled' : '') + '>' +
          '<div class="target-icon">' + svgIcon(targetIcon(tg)) + '</div>' +
          '<div class="target-info"><div class="target-name">' + targetLabel(tg) +
          (tg.risk === 'moderate' ? ' <span class="badge warn">' + esc(t('risk_moderate')) + '</span>' : '') +
          (tg.skipped ? ' <span class="badge">' + esc(skipTxt) + '</span>' : '') +
          (tg.partial ? ' <span class="badge">' + esc(t('target_partial')) + '</span>' : '') +
          '</div>' +
          (sub.length ? '<div class="target-desc">' + esc(sub.join(' — ')) + '</div>' : '') +
          '</div>' +
          '<div class="target-meta"><div class="target-size">' + esc(fmtSize(tg.bytes)) + '</div><div class="target-items">' + esc(fmtNum(tg.items)) + ' ' + esc(t('items')) + '</div></div>' +
          '</div>';
      });
      html += '</div></div>';
    });

    view.innerHTML = html;
    bindClean();
  }
  function updateCleanButton() {
    var btn = document.getElementById('clean-btn');
    if (!btn || !S.scan) return;
    var byId = {};
    (S.scan.targets || []).forEach(function (tg) { byId[tg.id] = tg; });
    var ids = selectedTargetIds().filter(function (id) { return byId[id] && !byId[id].skipped && byId[id].bytes > 0; });
    var selBytes = 0;
    ids.forEach(function (id) { selBytes += byId[id].bytes; });
    btn.disabled = ids.length === 0;
    btn.innerHTML = svgIcon('clean') + esc(t('clean_selected')) + ' · ' + esc(fmtSize(selBytes)) + (ids.length ? ' (' + esc(fmtNum(ids.length)) + ')' : '');
  }
  function bindClean() {
    var cbs = view.querySelectorAll('input[data-cb]');
    for (var i = 0; i < cbs.length; i++) {
      cbs[i].onchange = function () {
        var id = this.getAttribute('data-cb');
        if (this.checked) S.selected[id] = true; else delete S.selected[id];
        var row = this.closest('.target-row');
        if (row) row.classList.toggle('checked', this.checked);
        updateCleanButton();
      };
    }
    var all = document.getElementById('sel-all-btn');
    if (all) all.onclick = function () {
      S.selected = {};
      ((S.scan && S.scan.targets) || []).forEach(function (tg) { if (!tg.skipped && tg.bytes > 0) S.selected[tg.id] = true; });
      paintClean();
    };
    var none = document.getElementById('sel-none-btn');
    if (none) none.onclick = function () { S.selected = {}; paintClean(); };
    var showEmpty = document.getElementById('show-empty-cb');
    if (showEmpty) showEmpty.onchange = function () { S.showEmpty = this.checked; paintClean(); };
    var rescan = document.getElementById('rescan-btn');
    if (rescan) rescan.onclick = function () { S.scan = null; S.selected = {}; loadScan(); };
    var cleanBtn = document.getElementById('clean-btn');
    if (cleanBtn) cleanBtn.onclick = openCleanConfirm;
  }

  function openCleanConfirm() {
    var ids = selectedTargetIds().filter(function (id) {
      var tg = (S.scan.targets || []).filter(function (x) { return x.id === id; })[0];
      return tg && !tg.skipped && tg.bytes > 0;
    });
    if (!ids.length) { showToast(t('no_targets_selected')); return; }
    openModal(t('preview_title'), loadingBlock(t('working')), '');
    api('/api/clean', { method: 'POST', body: JSON.stringify({ targets: ids, dry_run: true, mode: S.cleanMode }) }).then(function (preview) {
      paintCleanPreview(preview, ids);
    }).catch(function (err) {
      openModal(t('preview_title'), emptyBlock(t('error') + ': ' + err.message), '<button type="button" class="btn" onclick="void(0)" id="m-close2">' + esc(t('close')) + '</button>');
      var c = document.getElementById('m-close2'); if (c) c.onclick = closeModal;
    });
  }
  function paintCleanPreview(preview, ids) {
    var tgts = (preview.targets || []).filter(function (r) { return !r.skipped && r.items > 0; });
    var totals = preview.totals || {};
    var body = '<p class="muted" style="font-size:12.5px">' + esc(t('preview_desc')) + '</p>' +
      '<div class="preview-list">';
    tgts.forEach(function (r) {
      body += '<div class="preview-row"><span class="pr-name">' + esc(t('target.' + r.id, r.name)) + ' <span class="muted">· ' + esc(t('group.' + r.group, r.group)) + '</span></span>' +
        '<span class="muted">' + esc(fmtNum(r.items)) + ' ' + esc(t('items')) + '</span><span class="pr-size">' + esc(fmtSize(r.bytes)) + '</span></div>';
    });
    body += '</div>';
    body += '<div class="preview-total"><span>' + esc(t('total')) + '</span><span class="big">' + esc(fmtSize(totals.bytes || 0)) + ' · ' + esc(fmtNum(totals.items || 0)) + ' ' + esc(t('items')) + '</span></div>';
    body += modePicker(S.cleanMode);
    body += '<div class="note-box">' + svgIcon('info') + '<div>' + esc(t('preview_dryrun_note')) + ' ' + esc(t('trash_forced_note')) + '</div></div>';
    var footer = '<button type="button" class="btn" id="m-cancel">' + esc(t('cancel')) + '</button>' +
      '<button type="button" class="btn btn-primary" id="m-confirm">' + esc(t('preview_confirm')) + '</button>';
    openModal(t('preview_title'), body, footer);
    var radios = document.querySelectorAll('#modal input[name="clean-mode"]');
    for (var i = 0; i < radios.length; i++) radios[i].onchange = function () { S.cleanMode = this.value; };
    document.getElementById('m-cancel').onclick = closeModal;
    var confirmBtn = document.getElementById('m-confirm');
    confirmBtn.onclick = function () {
      var mode = selectedModeFromModal();
      S.cleanMode = mode;
      setModalBusy(t('cleaning'));
      api('/api/clean', { method: 'POST', body: JSON.stringify({ targets: ids, dry_run: false, confirm: true, mode: mode }) }).then(function (result) {
        paintCleanResult(result);
        S.scan = null; S.selected = {};
        if (S.view === 'clean') loadScan();
      }).catch(function (err) {
        setModalBusy(t('error') + ': ' + err.message);
      });
    };
  }
  function paintCleanResult(result) {
    var totals = result.totals || {};
    var body = '<div class="result-grid">' +
      '<div class="result-cell"><strong>' + esc(fmtSize(totals.bytes || 0)) + '</strong><span>' + esc(result.mode === 'trash' ? t('moved_to_trash') : t('freed')) + '</span></div>' +
      '<div class="result-cell"><strong>' + esc(fmtNum(totals.items || 0)) + '</strong><span>' + esc(t('items')) + '</span></div>' +
      '<div class="result-cell"><strong>' + esc(fmtNum(totals.files || 0)) + '</strong><span>' + esc(t('files')) + '</span></div>' +
      '</div><div class="preview-list">';
    (result.targets || []).forEach(function (r) {
      if (r.skipped || r.items === 0) return;
      body += '<div class="preview-row"><span class="pr-name">' + esc(t('target.' + r.id, r.name)) + '</span>' +
        (r.errors && r.errors.length ? '<span class="badge warn">' + r.errors.length + ' ' + esc(t('history_errors')) + '</span>' : '') +
        '<span class="muted">' + esc(fmtNum(r.items)) + ' ' + esc(t('items')) + '</span><span class="pr-size">' + esc(fmtSize(r.bytes)) + '</span></div>';
    });
    body += '</div>';
    if (result.errors && result.errors.length) {
      body += '<div class="note-box">' + svgIcon('alert') + '<div>' + esc(result.errors.slice(0, 4).map(function (e) { return e.target + ': ' + e.error; }).join('\n')) + '</div></div>';
    }
    openModal(t('actual_result_title'), body, '<button type="button" class="btn btn-primary" id="m-done">' + esc(t('close')) + '</button>');
    document.getElementById('m-done').onclick = closeModal;
  }

  // ============================================================== ANALYZE ==
  function renderAnalyze() {
    if (!S.analyze.path) S.analyze.path = PLAT.home || '~';
    if (!S.analyze.data || S.analyze.loading) { paintAnalyze(); }
    if (!S.analyze.data && !S.analyze.loading) loadAnalyze(S.analyze.path);
    else if (S.analyze.data) paintAnalyze();
  }
  function loadAnalyze(path) {
    S.analyze.loading = true; S.analyze.error = null; S.analyze.selected = {}; S.analyze.sizes = {};
    paintAnalyze();
    api('/api/analyze?path=' + encodeURIComponent(path || '')).then(function (data) {
      S.analyze.data = data; S.analyze.path = data.path; S.analyze.loading = false;
      (data.entries || []).forEach(function (e) { S.analyze.sizes[e.path] = e.size; });
      (data.largest_files || []).forEach(function (f) { S.analyze.sizes[f.path] = f.size; });
      if (S.view === 'analyze') paintAnalyze();
    }).catch(function (err) {
      S.analyze.loading = false; S.analyze.data = null; S.analyze.error = err.message;
      if (S.view === 'analyze') paintAnalyze();
    });
  }
  function parentPath(p) {
    if (!p) return '';
    var s = String(p).replace(/[\\/]+$/, '');
    var idx = Math.max(s.lastIndexOf('/'), s.lastIndexOf('\\'));
    if (idx <= 0) return s.slice(0, 1);
    if (idx === 2 && s.charAt(1) === ':') return s.slice(0, 3);
    return s.slice(0, idx) || '/';
  }
  function paintAnalyze() {
    var A = S.analyze;
    var html = '<div class="path-bar">' +
      '<button type="button" class="btn btn-icon" id="an-up" title="' + esc(t('analyze_up')) + '">' + svgIcon('up') + '</button>' +
      '<input class="path-input" id="an-path" type="text" value="' + esc(A.path || '') + '" placeholder="' + esc(t('analyze_placeholder')) + '">' +
      '<button type="button" class="btn btn-primary" id="an-go">' + esc(t('analyze_go')) + '</button>' +
      '<button type="button" class="btn" id="an-home">' + esc(t('analyze_home')) + '</button>' +
      '</div>';

    if (A.loading) {
      html += loadingBlock(t('analyze_scanning'));
      view.innerHTML = html; bindAnalyze(); return;
    }
    if (A.error) {
      html += emptyBlock(t('analyze_error_path') + ' (' + A.error + ')');
      view.innerHTML = html; bindAnalyze(); return;
    }
    var d = A.data;
    if (!d) { html += loadingBlock(t('loading')); view.innerHTML = html; bindAnalyze(); return; }

    html += '<div class="summary-bar">' +
      '<div class="summary-main"><div class="summary-label">' + esc(t('total_size')) + '</div>' +
      '<div class="summary-value">' + esc(fmtSize(d.total_size)) + '</div>' +
      '<div class="summary-meta">' + esc(fmtNum(d.files)) + ' ' + esc(t('file_count')) + ' · ' + esc(fmtNum(d.dirs)) + ' ' + esc(t('folder_count')) + '</div></div>' +
      '<div class="summary-actions">' +
      (d.scan_status !== 'complete' ? '<span class="badge warn">' + esc(t('scan_partial')) + '</span>' : '<span class="badge ok">' + esc(t('scan_status_complete') || t('done')) + '</span>') +
      '<button type="button" class="btn" id="an-reveal-cur">' + svgIcon('eye') + esc(t('reveal')) + '</button>' +
      '</div></div>';

    html += '<div class="cards cols-1">';

    // folder breakdown
    html += '<div class="card" style="padding:0;overflow:hidden;margin-bottom:14px">' +
      '<div style="padding:12px 14px 4px" class="card-title">' + svgIcon('folder') + esc(t('folder_breakdown')) + '</div>';
    if (!(d.entries || []).length) {
      html += '<div class="empty">' + esc(t('analyze_empty')) + '</div>';
    } else {
      html += '<div class="object-list" style="border:0;border-radius:0;box-shadow:none">' +
        '<div class="obj-row head"><span style="width:17px"></span><span class="obj-main">' + esc(t('folder_breakdown')) + '</span><span class="obj-size">' + esc(t('size')) + '</span><span class="obj-share">' + esc(t('percent_of_total')) + '</span></div>';
      d.entries.forEach(function (e) {
        var checked = !!A.selected[e.path];
        html += '<div class="obj-row' + (checked ? ' checked' : '') + '" data-arow="' + esc(e.path) + '">' +
          '<input type="checkbox" data-analyze="' + esc(e.path) + '"' + (checked ? ' checked' : '') + '>' +
          '<div class="obj-main"><span class="obj-icon">' + svgIcon(e.is_dir ? 'folder' : (e.is_symlink ? 'window' : 'file')) + '</span>' +
          '<div style="min-width:0;flex:1"><div class="obj-name' + (e.is_dir ? ' link' : '') + '"' + (e.is_dir ? ' data-nav="' + esc(e.path) + '"' : '') + '>' + esc(e.name) + '</div>' +
          (e.is_dir ? '<div class="obj-path">' + esc(t('file_count')) + ': ' + esc(fmtNum(e.files)) + '</div>' : '') + '</div></div>' +
          '<span class="obj-size">' + esc(fmtSize(e.size)) + '</span>' +
          '<span class="obj-share"><span class="bar"><i style="width:' + Math.min(100, e.percent || 0) + '%"></i></span><span>' + esc(String(e.percent != null ? e.percent : 0)) + '%</span></span>' +
          '<button type="button" class="btn btn-icon" data-reveal="' + esc(e.path) + '" title="' + esc(t('reveal')) + '">' + svgIcon('eye') + '</button>' +
          '</div>';
      });
      html += '</div>';
    }
    html += '</div>';

    // largest files
    if ((d.largest_files || []).length) {
      html += '<div class="card" style="padding:0;overflow:hidden;margin-bottom:14px">' +
        '<div style="padding:12px 14px 4px" class="card-title">' + svgIcon('file') + esc(t('largest_files')) + '</div>' +
        '<div class="object-list largest" style="border:0;border-radius:0;box-shadow:none">';
      d.largest_files.forEach(function (f) {
        var checked = !!A.selected[f.path];
        html += '<div class="obj-row' + (checked ? ' checked' : '') + '">' +
          '<input type="checkbox" data-analyze="' + esc(f.path) + '"' + (checked ? ' checked' : '') + '>' +
          '<div class="obj-main"><div class="obj-name" style="max-width:100%">' + esc(f.name) + '</div><div class="obj-path">' + esc(parentPath(f.path)) + '</div></div>' +
          '<span class="obj-size">' + esc(fmtSize(f.size)) + '</span>' +
          '<button type="button" class="btn btn-icon" data-reveal="' + esc(f.path) + '" title="' + esc(t('reveal')) + '">' + svgIcon('eye') + '</button>' +
          '</div>';
      });
      html += '</div></div>';
    }
    html += '</div>';

    html += '<div id="analyze-selbar"></div>';

    view.innerHTML = html;
    bindAnalyze();
    paintAnalyzeSelBar();
  }
  function paintAnalyzeSelBar() {
    var bar = document.getElementById('analyze-selbar');
    if (!bar) return;
    var A = S.analyze;
    var selPaths = Object.keys(A.selected).filter(function (p) { return A.selected[p]; });
    if (!selPaths.length) {
      bar.innerHTML = '<div class="quick-sub" style="padding:6px 4px 0">' + esc(t('analyze_select_hint')) + '</div>';
      return;
    }
    var selBytes = 0;
    selPaths.forEach(function (p) { selBytes += (A.sizes[p] || 0); });
    bar.innerHTML = '<div class="selection-float"><span class="sel-info">' + esc(t('selected')) + ': ' + esc(fmtNum(selPaths.length)) + ' <span>· ' + esc(fmtSize(selBytes)) + '</span></span>' +
      '<span class="grow"></span>' +
      '<button type="button" class="btn" id="an-clear">' + esc(t('cancel')) + '</button>' +
      '<button type="button" class="btn btn-primary" id="an-clean">' + svgIcon('trash') + esc(t('analyze_clean')) + '</button></div>';
    var clear = document.getElementById('an-clear');
    if (clear) clear.onclick = function () { A.selected = {}; paintAnalyze(); };
    var clean = document.getElementById('an-clean');
    if (clean) clean.onclick = openAnalyzeCleanConfirm;
  }
  function bindAnalyze() {
    var up = document.getElementById('an-up');
    if (up) up.onclick = function () {
      var cur = (S.analyze.data && S.analyze.data.path) || S.analyze.path || PLAT.home;
      var p = parentPath(cur);
      if (p && p !== cur) loadAnalyze(p);
    };
    var go = document.getElementById('an-go');
    var input = document.getElementById('an-path');
    if (go && input) {
      go.onclick = function () { loadAnalyze(input.value.trim() || PLAT.home); };
      input.onkeydown = function (e) { if (e.key === 'Enter') loadAnalyze(input.value.trim() || PLAT.home); };
    }
    var home = document.getElementById('an-home');
    if (home) home.onclick = function () { loadAnalyze(PLAT.home || '~'); };
    var revealCur = document.getElementById('an-reveal-cur');
    if (revealCur) revealCur.onclick = function () { revealPath((S.analyze.data && S.analyze.data.path) || S.analyze.path); };

    var navs = view.querySelectorAll('[data-nav]');
    for (var i = 0; i < navs.length; i++) {
      navs[i].onclick = function () { loadAnalyze(this.getAttribute('data-nav')); };
    }
    var cbs = view.querySelectorAll('input[data-analyze]');
    for (var j = 0; j < cbs.length; j++) {
      cbs[j].onchange = function () {
        var p = this.getAttribute('data-analyze');
        if (this.checked) S.analyze.selected[p] = true; else delete S.analyze.selected[p];
        var row = this.closest('.obj-row');
        if (row) row.classList.toggle('checked', this.checked);
        paintAnalyzeSelBar();
      };
    }
    var revs = view.querySelectorAll('[data-reveal]');
    for (var k = 0; k < revs.length; k++) {
      revs[k].onclick = function (e) { e.stopPropagation(); revealPath(this.getAttribute('data-reveal')); };
    }
  }
  function revealPath(p) {
    api('/api/reveal', { method: 'POST', body: JSON.stringify({ path: p }) }).then(function (res) {
      if (!res.ok) showToast(t('error'));
    }).catch(function (err) { showToast(t('error') + ': ' + err.message); });
  }
  function openAnalyzeCleanConfirm() {
    var A = S.analyze;
    var paths = Object.keys(A.selected).filter(function (p) { return A.selected[p]; });
    if (!paths.length) { showToast(t('no_targets_selected')); return; }
    var root = (A.data && A.data.path) || A.path;
    openModal(t('analyze_confirm_title'), loadingBlock(t('working')), '');
    api('/api/analyze/clean', { method: 'POST', body: JSON.stringify({ root: root, paths: paths, dry_run: true, mode: 'trash' }) }).then(function (preview) {
      var totals = preview.totals || {};
      var body = '<p class="muted" style="font-size:12.5px">' + esc(t('analyze_confirm_desc')) + '</p><div class="preview-list">';
      (preview.results || []).forEach(function (r) {
        body += '<div class="preview-row"><span class="pr-name">' + esc(r.path) + '</span>' +
          (r.ok ? '<span class="pr-size">' + esc(fmtSize(r.bytes)) + '</span>' : '<span class="badge danger">' + esc((r.errors && r.errors[0]) || t('error')) + '</span>') + '</div>';
      });
      body += '</div><div class="preview-total"><span>' + esc(t('total')) + '</span><span class="big">' + esc(fmtSize(totals.bytes || 0)) + ' · ' + esc(fmtNum(totals.items || 0)) + ' ' + esc(t('items')) + '</span></div>';
      body += modePicker('trash');
      body += '<div class="note-box">' + svgIcon('info') + '<div>' + esc(t('analyze_permanent_note')) + '</div></div>';
      var footer = '<button type="button" class="btn" id="m-cancel">' + esc(t('cancel')) + '</button>' +
        '<button type="button" class="btn btn-primary" id="m-confirm">' + esc(t('confirm')) + '</button>';
      openModal(t('analyze_confirm_title'), body, footer);
      document.getElementById('m-cancel').onclick = closeModal;
      document.getElementById('m-confirm').onclick = function () {
        var mode = selectedModeFromModal();
        setModalBusy(t('cleaning'));
        api('/api/analyze/clean', { method: 'POST', body: JSON.stringify({ root: root, paths: paths, dry_run: false, confirm: true, mode: mode }) }).then(function (res) {
          var errs = res.errors || [];
          if (errs.length) {
            var b = '<p>' + esc(t('partial_failed')) + '</p><div class="preview-list">';
            errs.slice(0, 20).forEach(function (e) {
              b += '<div class="preview-row"><span class="pr-name">' + esc(e.path) + '</span><span class="badge danger">' + esc(e.error) + '</span></div>';
            });
            b += '</div>';
            openModal(t('analyze_done'), b, '<button type="button" class="btn btn-primary" id="m-done">' + esc(t('close')) + '</button>');
            document.getElementById('m-done').onclick = closeModal;
          } else {
            closeModal();
            showToast(t('analyze_done') + ' · ' + fmtSize((res.totals || {}).bytes || 0));
          }
          loadAnalyze(root);
        }).catch(function (err) { setModalBusy(t('error') + ': ' + err.message); });
      };
    }).catch(function (err) {
      openModal(t('analyze_confirm_title'), emptyBlock(t('error') + ': ' + err.message), '<button type="button" class="btn" id="m-cancel2">' + esc(t('close')) + '</button>');
      var c = document.getElementById('m-cancel2'); if (c) c.onclick = closeModal;
    });
  }

  // ================================================================= APPS ==
  function appInitial(name) {
    var s = String(name || '?').trim();
    return (s.charAt(0) || '?').toUpperCase();
  }
  function avatarColor(name) {
    var colors = ['#5b6b8f', '#0a6fe0', '#1f9d4c', '#b7791f', '#6b46c1', '#c92a2a', '#0e7490', '#be185d'];
    var sum = 0;
    for (var i = 0; i < String(name || '').length; i++) sum = (sum * 31 + String(name).charCodeAt(i)) >>> 0;
    return colors[sum % colors.length];
  }
  function renderApps() {
    if (!S.apps.list && !S.apps.loading) loadApps();
    else paintApps();
  }
  function loadApps() {
    S.apps.loading = true; S.apps.error = null; paintApps();
    api('/api/apps').then(function (data) {
      S.apps.list = data.apps || []; S.apps.loading = false;
      if (S.view === 'apps') paintApps();
    }).catch(function (err) {
      S.apps.loading = false; S.apps.error = err.message;
      if (S.view === 'apps') paintApps();
    });
  }
  function selectApp(id) {
    S.apps.activeId = id; S.apps.leftovers = null; S.apps.loSelected = {}; S.apps.loLoading = true;
    if (S.view === 'apps') paintApps();
    api('/api/apps/leftovers', { method: 'POST', body: JSON.stringify({ app_id: id }) }).then(function (data) {
      if (S.apps.activeId !== id) return;
      S.apps.leftovers = data.leftovers || []; S.apps.loLoading = false;
      S.apps.loSelected = {};
      (S.apps.leftovers || []).forEach(function (l) { if (l.confidence === 'certain') S.apps.loSelected[l.path] = true; });
      if (S.view === 'apps') paintApps();
    }).catch(function (err) {
      S.apps.loLoading = false; S.apps.leftovers = [];
      showToast(t('error') + ': ' + err.message);
      if (S.view === 'apps') paintApps();
    });
  }
  function paintApps() {
    var A = S.apps;
    if (A.loading && !A.list) { view.innerHTML = loadingBlock(t('loading')); return; }
    if (A.error && !A.list) { view.innerHTML = emptyBlock(t('error') + ': ' + A.error, '<button type="button" class="btn btn-primary" id="apps-retry">' + esc(t('refresh')) + '</button>'); var r = document.getElementById('apps-retry'); if (r) r.onclick = loadApps; return; }

    var list = A.list || [];
    var q = A.query.trim().toLowerCase();
    var filtered = list.filter(function (a) {
      if (!q) return true;
      return (a.name || '').toLowerCase().indexOf(q) >= 0 || (a.bundle_id || '').toLowerCase().indexOf(q) >= 0 || (a.publisher || '').toLowerCase().indexOf(q) >= 0;
    });
    var active = list.filter(function (a) { return a.id === A.activeId; })[0];

    var html = '<div class="split"><div class="apps-panel">' +
      '<div class="search-box">' + svgIcon('search') + '<input id="apps-search" type="search" placeholder="' + esc(t('apps_search')) + '" value="' + esc(A.query) + '"></div>' +
      '<div class="app-list">';
    if (!filtered.length) {
      html += '<div class="empty">' + esc(t('apps_empty')) + '</div>';
    }
    filtered.forEach(function (a) {
      html += '<div class="app-row' + (a.id === A.activeId ? ' active' : '') + '" data-app="' + esc(a.id) + '">' +
        '<div class="app-avatar" style="background:' + avatarColor(a.name) + '">' + esc(appInitial(a.name)) + '</div>' +
        '<div class="app-meta"><div class="app-name">' + esc(a.name) + '</div><div class="app-ver">' + esc(a.version || a.publisher || a.bundle_id || '') + '</div></div>' +
        '<div class="app-size">' + esc(fmtSize(a.size || 0)) + '</div></div>';
    });
    html += '</div></div>';

    html += '<div class="app-detail">';
    if (!active) {
      html += '<div class="empty">' + svgIcon('apps') + '<div>' + esc(t('app_select')) + '</div></div>';
    } else {
      html += '<div class="detail-head"><div class="app-avatar" style="background:' + avatarColor(active.name) + '">' + esc(appInitial(active.name)) + '</div>' +
        '<div style="min-width:0"><div class="detail-title">' + esc(active.name) + '</div>' +
        '<div class="detail-sub">' + esc(active.version ? (t('app_version') + ' ' + active.version) : '') + (active.source === 'registry' ? ' · Registry' : '') + (active.source === 'folder' ? ' · Folder' : '') + '</div></div></div>';
      html += '<dl class="kv">' +
        (active.publisher ? '<dt>' + esc(t('app_publisher')) + '</dt><dd>' + esc(active.publisher) + '</dd>' : '') +
        (active.bundle_id ? '<dt>' + esc(t('app_identifier')) + '</dt><dd class="mono">' + esc(active.bundle_id) + '</dd>' : '') +
        '<dt>' + esc(t('app_path')) + '</dt><dd class="path">' + esc(active.path || '—') + '</dd>' +
        '<dt>' + esc(t('app_size')) + '</dt><dd>' + esc(fmtSize(active.size || 0)) + '</dd>' +
        (active.uninstall_string ? '<dt>' + esc(t('app_uninstall_string')) + '</dt><dd class="path" style="font-size:11px">' + esc(active.uninstall_string) + '</dd>' : '') +
        '</dl>';
      if (!active.path) html += '<div class="note-box">' + svgIcon('info') + '<div>' + esc(t('app_no_path')) + '</div></div>';
      if (PLAT.is_windows) html += '<div class="note-box" style="background:var(--blue-soft)">' + svgIcon('info') + '<div>' + esc(t('app_windows_hint')) + '</div></div>';

      html += '<div class="section-sub">' + esc(t('app_leftovers_title')) + '</div>';
      if (A.loLoading) {
        html += loadingBlock(t('app_leftovers_loading'));
      } else if (A.leftovers && A.leftovers.length) {
        html += '<div class="leftover-list">';
        A.leftovers.forEach(function (l) {
          var checked = !!A.loSelected[l.path];
          html += '<div class="leftover-row"><input type="checkbox" data-lo="' + esc(l.path) + '"' + (checked ? ' checked' : '') + '>' +
            '<div class="lo-info"><div class="lo-path path">' + esc(l.path) + '</div>' +
            '<div class="muted" style="font-size:11px">' + esc(t('leftovers_kind.' + l.kind, l.kind)) + ' · ' + esc(l.confidence === 'certain' ? t('app_leftover_certain') : t('app_leftover_name')) + '</div></div>' +
            '<span class="lo-size">' + esc(fmtSize(l.size || 0)) + '</span></div>';
        });
        html += '</div>';
      } else if (A.leftovers) {
        html += '<p class="muted" style="font-size:12.5px">' + esc(t('app_leftovers_none')) + '</p>';
      }

      html += '<div class="detail-actions">' +
        '<button type="button" class="btn btn-danger" id="uninstall-btn">' + svgIcon('trash') + esc(t('app_uninstall')) + '</button>' +
        (active.path ? '<button type="button" class="btn" data-reveal="' + esc(active.path) + '">' + svgIcon('eye') + esc(t('reveal')) + '</button>' : '') +
        '</div>';
    }
    html += '</div></div>';
    view.innerHTML = html;

    var search = document.getElementById('apps-search');
    if (search) {
      search.oninput = function () {
        A.query = this.value;
        var pos = this.selectionStart;
        paintApps();
        var s2 = document.getElementById('apps-search');
        if (s2) { s2.focus(); try { s2.setSelectionRange(pos, pos); } catch (e) {} }
      };
    }
    var rows = view.querySelectorAll('[data-app]');
    for (var i = 0; i < rows.length; i++) rows[i].onclick = function () { selectApp(this.getAttribute('data-app')); };
    var cbs = view.querySelectorAll('input[data-lo]');
    for (var j = 0; j < cbs.length; j++) cbs[j].onchange = function () {
      var p = this.getAttribute('data-lo');
      if (this.checked) A.loSelected[p] = true; else delete A.loSelected[p];
    };
    var un = document.getElementById('uninstall-btn');
    if (un) un.onclick = openUninstallConfirm;
    var revs = view.querySelectorAll('[data-reveal]');
    for (var k = 0; k < revs.length; k++) revs[k].onclick = function () { revealPath(this.getAttribute('data-reveal')); };
  }
  function openUninstallConfirm() {
    var A = S.apps;
    var active = (A.list || []).filter(function (a) { return a.id === A.activeId; })[0];
    if (!active) return;
    var leftovers = Object.keys(A.loSelected).filter(function (p) { return A.loSelected[p]; });
    openModal(t('app_uninstall_confirm_title'), loadingBlock(t('working')), '');
    api('/api/uninstall', { method: 'POST', body: JSON.stringify({ app_id: active.id, leftovers: leftovers, dry_run: true, mode: 'trash' }) }).then(function (preview) {
      var totals = preview.totals || {};
      var body = '<p class="muted" style="font-size:12.5px">' + esc(t('app_uninstall_confirm_desc')) + '</p><div class="preview-list">';
      body += '<div class="preview-row"><span class="pr-name"><strong>' + esc(active.name) + '</strong> <span class="muted">· ' + esc(t('app_move_app')) + '</span></span><span class="muted">' + esc(fmtSize(preview.app_bytes || 0)) + '</span></div>';
      (preview.leftovers || []).forEach(function (l) {
        body += '<div class="preview-row"><span class="pr-name">' + esc(l.path) + '</span>' +
          (l.ok ? '<span class="pr-size">' + esc(fmtSize(l.bytes || 0)) + '</span>' : '<span class="badge danger">' + esc((l.errors && l.errors[0]) || t('error')) + '</span>') + '</div>';
      });
      body += '</div><div class="preview-total"><span>' + esc(t('total')) + '</span><span class="big">' + esc(fmtSize(totals.bytes || 0)) + ' · ' + esc(fmtNum(totals.items || 0)) + ' ' + esc(t('items')) + '</span></div>';
      body += modePicker('trash');
      if (preview.app_error) body += '<div class="note-box">' + svgIcon('info') + '<div>' + esc(preview.app_error) + '</div></div>';
      var footer = '<button type="button" class="btn" id="m-cancel">' + esc(t('cancel')) + '</button>' +
        '<button type="button" class="btn btn-danger" id="m-confirm">' + esc(t('confirm')) + '</button>';
      openModal(t('app_uninstall_confirm_title'), body, footer);
      document.getElementById('m-cancel').onclick = closeModal;
      document.getElementById('m-confirm').onclick = function () {
        var mode = selectedModeFromModal();
        setModalBusy(t('working'));
        api('/api/uninstall', { method: 'POST', body: JSON.stringify({ app_id: active.id, leftovers: leftovers, dry_run: false, confirm: true, mode: mode }) }).then(function (res) {
          closeModal();
          showToast(t('app_uninstall_done') + ' · ' + fmtSize((res.totals || {}).bytes || 0));
          A.activeId = null; A.leftovers = null; A.list = null;
          loadApps();
        }).catch(function (err) { setModalBusy(t('error') + ': ' + err.message); });
      };
    }).catch(function (err) {
      openModal(t('app_uninstall_confirm_title'), emptyBlock(t('error') + ': ' + err.message), '<button type="button" class="btn" id="m-cancel3">' + esc(t('close')) + '</button>');
      var c = document.getElementById('m-cancel3'); if (c) c.onclick = closeModal;
    });
  }

  // ============================================================ LEFTOVERS ==
  function renderLeftovers() {
    if (!S.leftovers.data && !S.leftovers.loading) loadLeftovers();
    else paintLeftovers();
  }
  function loadLeftovers() {
    S.leftovers.loading = true; S.leftovers.error = null; paintLeftovers();
    api('/api/leftovers').then(function (data) {
      S.leftovers.data = data; S.leftovers.selected = {};
      (data.files || []).forEach(function (f) { S.leftovers.selected[f.path] = true; });
      S.leftovers.loading = false;
      if (S.view === 'leftovers') paintLeftovers();
    }).catch(function (err) {
      S.leftovers.loading = false; S.leftovers.error = err.message;
      if (S.view === 'leftovers') paintLeftovers();
    });
  }
  function paintLeftovers() {
    var L = S.leftovers;
    if (L.loading) { view.innerHTML = loadingBlock(t('leftovers_scan') + '…'); return; }
    if (L.error) { view.innerHTML = emptyBlock(t('error') + ': ' + L.error, '<button type="button" class="btn btn-primary" id="lo-retry">' + esc(t('refresh')) + '</button>'); var r = document.getElementById('lo-retry'); if (r) r.onclick = loadLeftovers; return; }
    var d = L.data;
    if (!d) { view.innerHTML = loadingBlock(t('loading')); return; }
    var files = d.files || [];
    var sel = Object.keys(L.selected).filter(function (p) { return L.selected[p]; });
    var selBytes = 0; sel.forEach(function (p) { var f = files.filter(function (x) { return x.path === p; })[0]; if (f) selBytes += f.size || 0; });

    var html = '<div class="summary-bar">' +
      '<div class="summary-main"><div class="summary-label">' + esc(t('leftovers_title')) + '</div>' +
      '<div class="summary-value">' + esc(fmtSize(d.total_bytes || 0)) + '</div>' +
      '<div class="summary-meta">' + esc(fmtNum(files.length)) + ' ' + esc(t('items')) + ' · ' + esc(t('leftovers_sub')) + '</div></div>' +
      '<div class="summary-actions">' +
      '<button type="button" class="btn" id="lo-rescan">' + svgIcon('refresh') + esc(t('rescan')) + '</button>' +
      '<button type="button" class="btn btn-primary" id="lo-clean"' + (sel.length ? '' : ' disabled') + '>' + svgIcon('trash') + esc(t('clean_selected')) + ' · ' + esc(fmtSize(selBytes)) + '</button>' +
      '</div></div>';

    html += '<div class="group"><div class="group-head"><span class="group-name">' + esc(t('leftovers_title')) + '</span></div><div class="group-list">';
    if (!files.length) {
      html += emptyBlock(t('leftovers_empty'));
    }
    files.forEach(function (f) {
      var checked = !!L.selected[f.path];
      html += '<div class="target-row' + (checked ? ' checked' : '') + '">' +
        '<input type="checkbox" data-lcb="' + esc(f.path) + '"' + (checked ? ' checked' : '') + '>' +
        '<div class="target-icon">' + svgIcon('leftovers') + '</div>' +
        '<div class="target-info"><div class="target-name">' + esc(f.identifier) + ' <span class="badge">' + esc(t('leftovers_kind.' + f.kind, f.kind)) + '</span>' +
        '<span class="badge ' + (f.confidence === 'likely' ? 'warn' : '') + '">' + esc(t('leftovers_confidence_' + f.confidence, f.confidence)) + '</span>' +
        (f.risk === 'moderate' ? '<span class="badge warn">' + esc(t('risk_moderate')) + '</span>' : '') + '</div>' +
        '<div class="target-desc path">' + esc(f.path) + '</div></div>' +
        '<div class="target-meta"><div class="target-size">' + esc(fmtSize(f.size || 0)) + '</div><div class="target-items">' + esc(fmtNum(f.files || 0)) + ' ' + esc(t('files')) + '</div></div>' +
        '<button type="button" class="btn btn-icon" data-reveal="' + esc(f.path) + '" title="' + esc(t('reveal')) + '">' + svgIcon('eye') + '</button>' +
        '</div>';
    });
    html += '</div></div>';

    if (d.registry && d.registry.length) {
      html += '<div class="group"><div class="group-head"><span class="group-name">' + esc(t('leftovers_registry_title')) + '</span></div><div class="group-list">';
      d.registry.forEach(function (rg) {
        html += '<div class="target-row"><div class="target-icon">' + svgIcon('window') + '</div>' +
          '<div class="target-info"><div class="target-name">' + esc(rg.name) + '</div><div class="target-desc mono">' + esc(rg.registry_key || '') + '</div></div></div>';
      });
      html += '</div></div>';
    }
    view.innerHTML = html;

    var cbs = view.querySelectorAll('input[data-lcb]');
    for (var i = 0; i < cbs.length; i++) cbs[i].onchange = function () {
      var p = this.getAttribute('data-lcb');
      if (this.checked) L.selected[p] = true; else delete L.selected[p];
      var row = this.closest('.target-row');
      if (row) row.classList.toggle('checked', this.checked);
      updateLeftoversButton();
    };
    var rescan = document.getElementById('lo-rescan');
    if (rescan) rescan.onclick = function () { S.leftovers.data = null; loadLeftovers(); };
    var clean = document.getElementById('lo-clean');
    if (clean) clean.onclick = openLeftoversConfirm;
    var revs = view.querySelectorAll('[data-reveal]');
    for (var k = 0; k < revs.length; k++) revs[k].onclick = function () { revealPath(this.getAttribute('data-reveal')); };
  }
  function updateLeftoversButton() {
    var btn = document.getElementById('lo-clean');
    var L = S.leftovers;
    if (!btn || !L.data) return;
    var files = L.data.files || [];
    var sel = Object.keys(L.selected).filter(function (p) { return L.selected[p]; });
    var selBytes = 0;
    sel.forEach(function (p) { var f = files.filter(function (x) { return x.path === p; })[0]; if (f) selBytes += f.size || 0; });
    btn.disabled = sel.length === 0;
    btn.innerHTML = svgIcon('trash') + esc(t('clean_selected')) + ' · ' + esc(fmtSize(selBytes));
  }
  function openLeftoversConfirm() {
    var L = S.leftovers;
    var paths = Object.keys(L.selected).filter(function (p) { return L.selected[p]; });
    if (!paths.length) { showToast(t('no_targets_selected')); return; }
    openModal(t('leftovers_clean_confirm'), loadingBlock(t('working')), '');
    api('/api/leftovers/clean', { method: 'POST', body: JSON.stringify({ paths: paths, dry_run: true, mode: 'trash' }) }).then(function (preview) {
      var totals = preview.totals || {};
      var body = '<div class="preview-list">';
      (preview.results || []).forEach(function (r) {
        body += '<div class="preview-row"><span class="pr-name">' + esc(r.path) + '</span>' + (r.ok ? '<span class="pr-size">' + esc(fmtSize(r.bytes || 0)) + '</span>' : '<span class="badge danger">' + esc((r.errors && r.errors[0]) || t('error')) + '</span>') + '</div>';
      });
      body += '</div><div class="preview-total"><span>' + esc(t('total')) + '</span><span class="big">' + esc(fmtSize(totals.bytes || 0)) + ' · ' + esc(fmtNum(totals.items || 0)) + ' ' + esc(t('items')) + '</span></div>';
      body += modePicker('trash');
      var footer = '<button type="button" class="btn" id="m-cancel">' + esc(t('cancel')) + '</button>' +
        '<button type="button" class="btn btn-primary" id="m-confirm">' + esc(t('confirm')) + '</button>';
      openModal(t('leftovers_clean_confirm'), body, footer);
      document.getElementById('m-cancel').onclick = closeModal;
      document.getElementById('m-confirm').onclick = function () {
        var mode = selectedModeFromModal();
        setModalBusy(t('cleaning'));
        api('/api/leftovers/clean', { method: 'POST', body: JSON.stringify({ paths: paths, dry_run: false, confirm: true, mode: mode }) }).then(function (res) {
          closeModal();
          showToast(t('leftovers_clean_done') + ' · ' + fmtSize((res.totals || {}).bytes || 0));
          S.leftovers.data = null; loadLeftovers();
        }).catch(function (err) { setModalBusy(t('error') + ': ' + err.message); });
      };
    }).catch(function (err) {
      openModal(t('leftovers_clean_confirm'), emptyBlock(t('error') + ': ' + err.message), '<button type="button" class="btn" id="m-cancel4">' + esc(t('close')) + '</button>');
      var c = document.getElementById('m-cancel4'); if (c) c.onclick = closeModal;
    });
  }

  // ============================================================== STARTUP ==
  function renderStartup() {
    if (!S.startup.data && !S.startup.loading) loadStartup();
    else paintStartup();
  }
  function loadStartup() {
    S.startup.loading = true; S.startup.error = null; paintStartup();
    api('/api/startup').then(function (data) {
      S.startup.data = data.items || []; S.startup.loading = false;
      if (S.view === 'startup') paintStartup();
    }).catch(function (err) {
      S.startup.loading = false; S.startup.error = err.message;
      if (S.view === 'startup') paintStartup();
    });
  }
  function paintStartup() {
    var St = S.startup;
    if (St.loading) { view.innerHTML = loadingBlock(t('loading')); return; }
    if (St.error) { view.innerHTML = emptyBlock(t('error') + ': ' + St.error); return; }
    var items = St.data || [];
    var html = '<div class="note-box" style="margin-bottom:12px">' + svgIcon('info') + '<div>' + esc(t('startup_note')) + '</div></div>';
    html += '<div class="group-list">';
    if (!items.length) html += emptyBlock(t('startup_empty'));
    items.forEach(function (it) {
      html += '<div class="target-row"><div class="target-icon">' + svgIcon('startup') + '</div>' +
        '<div class="target-info"><div class="target-name">' + esc(it.label || it.name) + ' <span class="badge">' + esc(t('startup_scope.' + it.scope, it.scope)) + '</span></div>' +
        '<div class="target-desc path">' + esc(it.program || it.path || '') + '</div></div>' +
        '<div class="target-meta"><div class="target-items path">' + esc(it.path || '') + '</div></div></div>';
    });
    html += '</div>';
    view.innerHTML = html;
  }

  // ============================================================== HISTORY ==
  function renderHistory() {
    if (!S.history.data && !S.history.loading) loadHistory();
    else paintHistory();
  }
  function loadHistory() {
    S.history.loading = true; S.history.error = null; paintHistory();
    api('/api/history?limit=100').then(function (data) {
      S.history.data = data.history || []; S.history.loading = false;
      if (S.view === 'history') paintHistory();
    }).catch(function (err) {
      S.history.loading = false; S.history.error = err.message;
      if (S.view === 'history') paintHistory();
    });
  }
  function paintHistory() {
    var H = S.history;
    if (H.loading) { view.innerHTML = loadingBlock(t('loading')); return; }
    if (H.error) { view.innerHTML = emptyBlock(t('error') + ': ' + H.error); return; }
    var items = (H.data || []).slice().reverse();
    var html = '<div class="summary-bar"><div class="summary-main"><div class="summary-label">' + esc(t('history_title')) + '</div>' +
      '<div class="summary-value">' + esc(fmtNum(items.length)) + '</div></div>' +
      '<div class="summary-actions"><button type="button" class="btn btn-danger" id="hist-clear"' + (items.length ? '' : ' disabled') + '>' + esc(t('history_clear')) + '</button></div></div>';
    if (!items.length) {
      html += emptyBlock(t('history_empty'));
      view.innerHTML = html;
      bindHistory();
      return;
    }
    html += '<div class="group"><div class="group-list">';
    items.forEach(function (r) {
      var targets = r.targets || [];
      var names = [];
      targets.forEach(function (tg) {
        var n = t('target.' + tg.id, tg.name || tg.id || '');
        if (names.indexOf(n) < 0) names.push(n);
      });
      html += '<div class="target-row"><div class="target-icon">' + svgIcon(r.action === 'uninstall' ? 'apps' : (r.action === 'analyze-clean' ? 'analyze' : 'clean')) + '</div>' +
        '<div class="target-info"><div class="target-name">' + esc(t('history_action.' + r.action, r.action)) +
        ' <span class="badge ' + (r.mode === 'permanent' ? 'danger' : 'ok') + '">' + esc(r.mode === 'permanent' ? t('mode_permanent') : t('mode_trash')) + '</span>' +
        (r.dry_run ? ' <span class="badge">' + esc(t('history_dry_run')) + '</span>' : '') + '</div>' +
        '<div class="target-desc">' + esc(fmtTime(r.ts)) + (names.length ? ' · ' + esc(names.slice(0, 5).join(', ')) + (names.length > 5 ? ' +' + (names.length - 5) : '') : '') + '</div></div>' +
        '<div class="target-meta"><div class="target-size">' + esc(fmtSize(r.bytes || 0)) + '</div><div class="target-items">' + esc(fmtNum(r.items || 0)) + ' ' + esc(t('items')) + '</div></div></div>';
    });
    html += '</div></div>';
    view.innerHTML = html;
    bindHistory();
  }
  function bindHistory() {
    var btn = document.getElementById('hist-clear');
    if (btn) btn.onclick = function () {
      openModal(t('history_clear'), '<p>' + esc(t('history_clear')) + '?</p>', '<button type="button" class="btn" id="m-cancel">' + esc(t('cancel')) + '</button><button type="button" class="btn btn-danger" id="m-confirm">' + esc(t('confirm')) + '</button>');
      document.getElementById('m-cancel').onclick = closeModal;
      document.getElementById('m-confirm').onclick = function () {
        api('/api/history/clear', { method: 'POST', body: '{}' }).then(function () { closeModal(); S.history.data = null; loadHistory(); });
      };
    };
  }

  // ============================================================= SETTINGS ==
  function currentThemePref() {
    try { return localStorage.getItem('zzoclean_theme') || 'auto'; } catch (e) { return 'auto'; }
  }
  function applyTheme(pref) {
    try { localStorage.setItem('zzoclean_theme', pref); } catch (e) {}
    var resolved = pref;
    if (pref === 'auto') resolved = window.matchMedia && matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
    document.documentElement.setAttribute('data-theme', resolved);
  }
  function renderSettings() {
    loadSettings();
  }
  function loadSettings() {
    S.settings.loading = true; paintSettings();
    api('/api/settings').then(function (data) {
      S.settings.data = data; S.settings.loading = false;
      if (S.view === 'settings') paintSettings();
    }).catch(function (err) {
      S.settings.loading = false; S.settings.error = err.message;
      if (S.view === 'settings') paintSettings();
    });
  }
  function paintSettings() {
    var St = S.settings;
    if (St.loading && !St.data) { view.innerHTML = loadingBlock(t('loading')); return; }
    var d = St.data || {};
    var pref = currentThemePref();
    var lang = LANG;
    var html = '';
    html += '<div class="card" style="margin-bottom:14px"><div class="card-title">' + svgIcon('settings') + esc(t('settings_appearance')) + '</div>' +
      '<div class="settings-row"><div><div class="settings-label">' + esc(t('theme')) + '</div></div><div class="settings-control"><div class="segmented">' +
      ['auto', 'light', 'dark'].map(function (th) {
        return '<button type="button" class="seg-btn' + (pref === th ? ' active' : '') + '" data-theme="' + th + '">' + esc(t('theme_' + th)) + '</button>';
      }).join('') + '</div></div></div>' +
      '<div class="settings-row"><div><div class="settings-label">' + esc(t('language')) + '</div></div><div class="settings-control"><div class="segmented">' +
      '<a class="seg-btn' + (lang === 'en' ? ' active' : '') + '" href="/lang/en">English</a>' +
      '<a class="seg-btn' + (lang === 'fa' ? ' active' : '') + '" href="/lang/fa">فارسی</a>' +
      '</div></div></div></div>';

    // whitelist
    var wl = d.whitelist || [];
    html += '<div class="card" style="margin-bottom:14px"><div class="card-title">' + svgIcon('shield') + esc(t('whitelist_title')) + '</div>' +
      '<p style="margin-bottom:10px">' + esc(t('whitelist_desc')) + '</p>' +
      (wl.length ? '<div class="chip-list" style="margin-bottom:10px">' + wl.map(function (p) {
        return '<span class="chip"><span class="path">' + esc(p) + '</span><button type="button" data-wl-del="' + esc(p) + '" title="' + esc(t('delete')) + '">' + svgIcon('x') + '</button></span>';
      }).join('') + '</div>' : '<p class="muted" style="font-size:12px;margin-bottom:10px">' + esc(t('whitelist_empty')) + '</p>') +
      '<div class="settings-control" style="margin:0"><input class="text-input" id="wl-input" placeholder="' + esc(t('whitelist_add_placeholder')) + '" style="flex:1"><button type="button" class="btn" id="wl-add">' + esc(t('whitelist_add')) + '</button></div></div>';

    // project roots
    var roots = d.project_roots_effective || [];
    var custom = d.project_roots;
    html += '<div class="card" style="margin-bottom:14px"><div class="card-title">' + svgIcon('folder') + esc(t('project_roots_title')) + '</div>' +
      '<p style="margin-bottom:10px">' + esc(t('project_roots_desc')) + '</p>' +
      (roots.length ? '<div class="chip-list" style="margin-bottom:10px">' + roots.map(function (p) {
        return '<span class="chip"><span class="path">' + esc(p) + '</span>' + (custom ? '<button type="button" data-root-del="' + esc(p) + '" title="' + esc(t('delete')) + '">' + svgIcon('x') + '</button>' : '') + '</span>';
      }).join('') + '</div>' : '<p class="muted" style="font-size:12px;margin-bottom:10px">' + esc(t('project_roots_empty')) + '</p>') +
      '<div class="settings-control" style="margin:0;flex-wrap:wrap"><input class="text-input" id="root-input" placeholder="/path/to/projects" style="flex:1"><button type="button" class="btn" id="root-add">' + esc(t('whitelist_add')) + '</button>' +
      (custom ? '<button type="button" class="btn btn-ghost" id="root-reset">' + esc(t('refresh')) + ' → ' + esc(t('project_roots_title')) + '</button>' : '') + '</div>' +
      '<div class="settings-row" style="margin-top:10px;border:0;padding-bottom:0"><div><div class="settings-label">' + esc(t('project_age_title')) + '</div><div class="settings-desc">' + esc(t('project_age_desc')) + '</div></div>' +
      '<div class="settings-control"><input class="text-input" id="age-input" type="number" min="0" max="3650" value="' + esc(String(d.project_min_age_days != null ? d.project_min_age_days : 7)) + '" style="width:84px"><span class="muted">' + esc(t('days')) + '</span><button type="button" class="btn" id="age-save">' + esc(t('save')) + '</button></div></div></div>';

    // safety note
    html += '<div class="card"><div class="card-title">' + svgIcon('shield') + esc(t('safety_note_title')) + '</div><p>' + esc(t('safety_note_text')) + '</p></div>';

    view.innerHTML = html;

    var themeBtns = view.querySelectorAll('[data-theme]');
    for (var i = 0; i < themeBtns.length; i++) themeBtns[i].onclick = function () {
      applyTheme(this.getAttribute('data-theme'));
      paintSettings();
    };
    function saveSettings(payload) {
      return api('/api/settings', { method: 'POST', body: JSON.stringify(payload) }).then(function (res) {
        S.settings.data = Object.assign({}, S.settings.data, res);
        showToast(t('settings_saved'));
        paintSettings();
      }).catch(function (err) { showToast(t('error') + ': ' + err.message); });
    }
    var wlAdd = document.getElementById('wl-add');
    if (wlAdd) wlAdd.onclick = function () {
      var inp = document.getElementById('wl-input'); var v = inp.value.trim();
      if (!v) return;
      saveSettings({ whitelist: (d.whitelist || []).concat([v]) });
    };
    var wlDels = view.querySelectorAll('[data-wl-del]');
    for (var j = 0; j < wlDels.length; j++) wlDels[j].onclick = function () {
      var p = this.getAttribute('data-wl-del');
      saveSettings({ whitelist: (d.whitelist || []).filter(function (x) { return x !== p; }) });
    };
    var rootAdd = document.getElementById('root-add');
    if (rootAdd) rootAdd.onclick = function () {
      var inp = document.getElementById('root-input'); var v = inp.value.trim();
      if (!v) return;
      var base = (d.project_roots_effective || []);
      saveSettings({ project_roots: base.concat([v]) });
    };
    var rootDels = view.querySelectorAll('[data-root-del]');
    for (var k = 0; k < rootDels.length; k++) rootDels[k].onclick = function () {
      var p = this.getAttribute('data-root-del');
      saveSettings({ project_roots: (d.project_roots_effective || []).filter(function (x) { return x !== p; }) });
    };
    var rootReset = document.getElementById('root-reset');
    if (rootReset) rootReset.onclick = function () { saveSettings({ project_roots: null }); };
    var ageSave = document.getElementById('age-save');
    if (ageSave) ageSave.onclick = function () {
      var v = parseInt(document.getElementById('age-input').value, 10);
      if (isNaN(v) || v < 0) { showToast(t('error')); return; }
      saveSettings({ project_min_age_days: v });
    };
  }

  // ================================================================ INIT ==
  function bindGlobals() {
    var items = document.querySelectorAll('.nav-item[data-view]');
    for (var i = 0; i < items.length; i++) {
      items[i].addEventListener('click', function () { switchView(this.getAttribute('data-view')); });
    }
    var refresh = document.getElementById('refresh-btn');
    if (refresh) refresh.onclick = refreshCurrent;
    var modalClose = document.getElementById('modal-close');
    if (modalClose) modalClose.onclick = closeModal;
    modal.addEventListener('click', function (e) { if (e.target === modal) closeModal(); });
    var aboutModal = document.getElementById('about-modal');
    var aboutBtn = document.getElementById('about-btn');
    var aboutClose = document.getElementById('about-close');
    if (aboutBtn) aboutBtn.onclick = function () { aboutModal.classList.add('open'); };
    if (aboutClose) aboutClose.onclick = function () { aboutModal.classList.remove('open'); };
    if (aboutModal) aboutModal.addEventListener('click', function (e) { if (e.target === aboutModal) aboutModal.classList.remove('open'); });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') {
        if (modal.classList.contains('open')) closeModal();
        if (aboutModal && aboutModal.classList.contains('open')) aboutModal.classList.remove('open');
      }
    });
    window.addEventListener('hashchange', function () {
      var name = (location.hash || '').replace('#', '') || 'overview';
      if (name !== S.view) switchView(name, true);
    });
  }

  document.addEventListener('DOMContentLoaded', function () {
    bindGlobals();
    var initial = (location.hash || '').replace('#', '') || 'overview';
    switchView(VIEW_TITLES[initial] ? initial : 'overview', true);
  });
})();
