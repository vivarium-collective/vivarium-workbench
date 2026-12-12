// static/plugins-market.js — the Catalog "Plugins" artifact type. Cards come from
// GET /api/plugins-catalog (ledger merged with this workspace's state); Enable/Disable
// POST {name} to /api/plugin-enable|disable, then a restart notice (both need a server restart).
(function (root) {
  'use strict';
  var _cache = null;

  function _esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function _api(p) {
    return (root.DataSource && root.DataSource.apiUrl) ? root.DataSource.apiUrl(p) : p;
  }
  function _toast(msg, danger) {
    if (typeof root._showToast === 'function') root._showToast(msg, { danger: !!danger, durationMs: 0 });
    else if (root.alert) root.alert(msg);
  }

  function _state(p) {
    if (p.enabled) return { key: 'enabled', label: 'Enabled here' };
    if (p.installed) return { key: 'installed', label: 'Installed' };
    return { key: 'available', label: 'Available' };
  }

  function _card(p) {
    var st = _state(p);
    var act = p.enabled ? 'disable' : 'enable';
    var reqs = (p.requires || []).map(function (r) {
      return '<span class="market-repo plugin-req">' + _esc(r) + '</span>';
    }).join('');
    var link = p.repo
      ? '<a class="plugin-repo-link" href="' + _esc(p.repo) + '" target="_blank" rel="noopener">Repository</a>' : '';
    return '<div class="market-card plugin-card market-type-plugin" data-plugin-name="' + _esc(p.name) + '">'
      + '<div class="market-card-title"><span class="market-name-full">' + _esc(p.display_name || p.name) + '</span></div>'
      + '<div class="market-card-tags"><span class="plugin-badge plugin-badge-' + st.key + '">' + st.label + '</span>' + reqs + '</div>'
      + (p.description ? '<div class="market-desc">' + _esc(p.description) + '</div>' : '')
      + (p.adds ? '<div class="market-desc plugin-adds"><b>Adds:</b> ' + _esc(p.adds) + '</div>' : '')
      + '<div class="market-card-foot">' + link
      + '<button class="btn plugin-act" data-plugin-act="' + act + '" data-plugin-name="' + _esc(p.name) + '">'
      + (act === 'enable' ? 'Enable' : 'Disable') + '</button></div>'
      + '</div>';
  }

  function html(plugins) {
    if (!plugins || !plugins.length) return '<p class="empty-state">No plugins available.</p>';
    return '<div class="market-grid market-grid-cards">' + plugins.map(_card).join('') + '</div>';
  }

  function _load(force) {
    if (_cache && !force) return Promise.resolve(_cache);
    return root.fetch(_api('/api/plugins-catalog')).then(function (r) { return r.json(); })
      .then(function (j) { _cache = (j && j.plugins) || []; return _cache; });
  }

  function _paint(host) { host.innerHTML = html(_cache); }

  function _act(host, name, act) {
    return root.fetch(_api('/api/plugin-' + act), {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: name }),
    }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (j) { return { ok: r.ok && j.ok !== false, j: j }; });
    }).then(function (res) {
      if (!res.ok) { _toast((act === 'enable' ? 'Enable' : 'Disable') + ' failed: ' + (res.j.error || 'unknown error'), true); return; }
      _toast((act === 'enable' ? 'Enabled' : 'Disabled') + ' ' + name + ' — restart the workbench to ' + (act === 'enable' ? 'load it' : 'unload it'));
      return _load(true).then(function () { _paint(host); });
    }).catch(function (e) { _toast('Plugin ' + act + ' failed: ' + (e && e.message || e), true); });
  }

  function render(host) {
    if (!host._pmWired) {
      host._pmWired = true;
      host.addEventListener('click', function (e) {
        var b = e.target && e.target.closest && e.target.closest('[data-plugin-act]');
        if (!b) return;
        if (e.preventDefault) e.preventDefault();
        if (e.stopPropagation) e.stopPropagation();
        return _act(host, b.getAttribute('data-plugin-name'), b.getAttribute('data-plugin-act'));
      });
    }
    host.innerHTML = '<p class="empty-state">Loading&hellip;</p>';
    return _load(false).then(function () { _paint(host); })
      .catch(function () { host.innerHTML = '<p class="empty-state">Plugin catalog unavailable.</p>'; });
  }

  root.PluginsMarket = { render: render, html: html };
})(typeof window !== 'undefined' ? window : globalThis);
