/* Read ARCHITECTURE.md before making changes. */
(function () {
  const content = window.WE2_CONTENT || {};
  const TAB_COLORS = ['#d08a3a', '#8d6bb8', '#6aa4cc', '#c4b15a', '#b85a4a', '#6f9b62', '#c27a9a', '#7d8ea3'];
  let scanWaitUntil = 0;
  let scanActivityText = '';
  let scanActivityTimer = null;
  const state = {
    matched: { priced: [], unpriced: [], tabs: [], totals: {} },
    priceCatalog: { rows: [], categories: [] },
    snapshots: [],
    wealth: [],
    selectedTabs: new Set(),
    knownTabs: new Set(),
    tabFilterReady: false,
    selectedCategory: '',
    stashRows: [],
    priceRows: [],
    unpricedRows: [],
    visibleDiffRows: [],
    selectedSnap: '',
    compareSnap: '',
    diffRows: [],
    diffKind: '',
    displayCurrency: 'appropriate',
    chartWidth: null,
    chartHeight: null,
    rateWidth: null,
    rateHeight: null,
    rates: {},
    pricesRefreshedAt: null,
    cache: null,
    ignoreRules: [],
    ignoreFilters: { categories: [], filters: [] },
    ignoreDraftFilters: [],
    sort: {
      stash: { key: 'total_divine', dir: 'desc' },
      unpriced: { key: 'display_name', dir: 'asc' },
      prices: { key: 'name', dir: 'asc' },
      snapshots: { key: 'change_divine', dir: 'desc' },
    },
  };
  const $ = (id) => document.getElementById(id);

  function setStatus(text, working) {
    $('status').textContent = text;
    document.querySelectorAll('.toolbar .btn, #save-settings, #clear-cache, #ignore-add-rule, #ignore-add-filter, .item-refresh, .tab-refresh').forEach((btn) => {
      if (btn.id === 'scan-stop' || btn.id === 'scan-error-detail') return;
      btn.disabled = !!working;
    });
  }

  function setScanControls(running, errorDetail) {
    const stop = $('scan-stop');
    const detail = $('scan-error-detail');
    const errorText = $('scan-error-text');
    if (stop) stop.classList.toggle('hidden', !running);
    if (detail) detail.classList.toggle('hidden', !errorDetail);
    if (errorText) {
      if (!errorDetail) {
        errorText.classList.add('hidden');
        errorText.textContent = '';
      }
      errorText.dataset.detail = errorDetail || '';
    }
  }

  function showScanStatus(job) {
    const running = !!(job && job.running);
    const errorDetail = job && job.error ? (job.error_detail || '') : '';
    setStatus((job && job.message) || content.status_idle || 'Ready', running);
    setScanControls(running, errorDetail);
    showScanActivity(job);
  }

  function showScanActivity(job) {
    const el = $('scan-activity');
    if (!el) return;
    if (!job || !job.running) {
      scanWaitUntil = 0;
      scanActivityText = '';
      el.textContent = '';
      el.classList.add('hidden');
      stopScanActivityTicker();
      return;
    }
    const waitSeconds = Number(job.wait_seconds) || 0;
    scanWaitUntil = waitSeconds > 0 ? (Date.now() / 1000) + waitSeconds : 0;
    scanActivityText = job.activity || content.status_working || 'Working…';
    el.classList.remove('hidden');
    renderScanActivity();
    startScanActivityTicker();
  }

  function renderScanActivity() {
    const el = $('scan-activity');
    if (!el || el.classList.contains('hidden')) return;
    if (scanWaitUntil) {
      const remaining = Math.max(scanWaitUntil - (Date.now() / 1000), 0);
      if (remaining > 0) {
        el.textContent = 'Waiting for rate limit: ' + Math.ceil(remaining) + 's';
        return;
      }
    }
    el.textContent = scanActivityText || content.status_working || 'Working…';
  }

  function startScanActivityTicker() {
    if (scanActivityTimer) return;
    scanActivityTimer = setInterval(renderScanActivity, 250);
  }

  function stopScanActivityTicker() {
    if (!scanActivityTimer) return;
    clearInterval(scanActivityTimer);
    scanActivityTimer = null;
  }

  function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  function fmtTime(value) {
    if (!value) return content.never || 'Never';
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
  }

  function unitLabel(count, singular, plural) {
    return `${count} ${count === 1 ? singular : plural}`;
  }

  function fmtAgo(value) {
    if (!value) return content.never || 'Never';
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return value;
    const totalMinutes = Math.max(0, Math.floor((Date.now() - date.getTime()) / 60000));
    const days = Math.floor(totalMinutes / 1440);
    const hours = Math.floor((totalMinutes % 1440) / 60);
    const minutes = totalMinutes % 60;
    if (days >= 1) {
      return hours
        ? `${unitLabel(days, 'day', 'days')} ${unitLabel(hours, 'hour', 'hours')} ago`
        : `${unitLabel(days, 'day', 'days')} ago`;
    }
    if (hours >= 1) {
      return minutes
        ? `${unitLabel(hours, 'hour', 'hours')} ${unitLabel(minutes, 'minute', 'minutes')} ago`
        : `${unitLabel(hours, 'hour', 'hours')} ago`;
    }
    if (minutes >= 1) return `${unitLabel(minutes, 'minute', 'minutes')} ago`;
    return content.just_now || 'just now';
  }

  function lastUpdateAt() {
    return (state.matched && state.matched.listings_scanned_at)
      || ((state.snapshots || [])[0] || {}).created_at
      || '';
  }

  function renderLastUpdate() {
    const el = $('last-update');
    if (!el) return;
    const when = lastUpdateAt();
    el.textContent = when
      ? `${content.last_update || 'Last update'} ${fmtAgo(when)}`
      : '';
    el.title = when ? fmtTime(when) : '';
  }

  const CURRENCY_RATE_KEYS = {
    exalted: 'exalted',
    'exalted-ii': 'greater-exalted-orb',
    'exalted-iii': 'perfect-exalted-orb',
    chaos: 'chaos',
    'chaos-ii': 'greater-chaos-orb',
    'chaos-iii': 'perfect-chaos-orb',
    divine: 'divine',
  };
  const RATE_CURRENCIES = [
    ['exalted', 'currency_exalted_short', 'EX'],
    ['exalted-ii', 'currency_exalted_ii', 'EX-II'],
    ['exalted-iii', 'currency_exalted_iii', 'EX-III'],
    ['chaos', 'currency_chaos_short', 'C'],
    ['chaos-ii', 'currency_chaos_ii', 'C-II'],
    ['chaos-iii', 'currency_chaos_iii', 'C-III'],
    ['divine', 'currency_divine_short', 'D'],
  ];

  function currencyRates() {
    return state.rates || (state.matched && state.matched.rates) || {};
  }

  function currencyRate(currency) {
    if (currency === 'divine') return 1;
    const key = CURRENCY_RATE_KEYS[currency] || currency;
    const rate = Number(currencyRates()[key]);
    return rate > 0 ? rate : null;
  }

  function itemCurrency(row) {
    if (!row) return '';
    const names = [row.ninja_name, row.name, row.match_name, row.display_name, row.type_line, row.base_type]
      .map((value) => String(value || '').trim().toLowerCase());
    const ninjaId = String(row.ninja_id || '').trim().toLowerCase();
    if (ninjaId === 'divine' || names.includes('divine orb') || names.includes('divine')) return 'divine';
    if (ninjaId === 'chaos' || names.includes('chaos orb') || names.includes('chaos')) return 'chaos';
    if (ninjaId === 'exalted' || names.includes('exalted orb') || names.includes('exalted')) return 'exalted';
    return '';
  }

  function toCurrency(divineValue, currency, row) {
    if (divineValue === null || divineValue === undefined || divineValue === '') return null;
    const divine = Number(divineValue);
    if (Number.isNaN(divine)) return null;
    if (row && itemCurrency(row) === currency) return null;
    if (currency === 'divine') return divine;
    const rate = currencyRate(currency);
    if (!rate) return null;
    return divine * rate;
  }

  function fmtNumber(value) {
    const num = Number(value);
    const rounded = Math.round((num + Number.EPSILON) * 10) / 10;
    return Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(1);
  }

  function fmtAmount(value, suffix) {
    if (value === null || value === undefined || Number.isNaN(Number(value))) return '—';
    return fmtNumber(value) + suffix;
  }

  function appropriateCurrency(divineValue) {
    const divine = Math.abs(Number(divineValue) || 0);
    const chaosRate = Number(currencyRates().chaos);
    const chaos = chaosRate ? divine * chaosRate : null;
    if (divine > 1) return 'divine';
    if (chaos !== null && chaos > 5 && divine < 1) return 'chaos';
    return 'exalted';
  }

  function currencySuffix(currency) {
    if (currency === 'chaos') return content.chaos_short || 'C';
    if (currency === 'chaos-ii') return content.currency_chaos_ii || 'C-II';
    if (currency === 'chaos-iii') return content.currency_chaos_iii || 'C-III';
    if (currency === 'exalted') return content.exalted_short || 'EX';
    if (currency === 'exalted-ii') return content.currency_exalted_ii || 'EX-II';
    if (currency === 'exalted-iii') return content.currency_exalted_iii || 'EX-III';
    return content.divine_short || 'D';
  }

  function fmtListedPrice(row) {
    if (!row) return '—';
    if (row.combined && row.listed_divine != null && row.listed_divine !== '') {
      return fmtTotal(row.listed_divine);
    }
    let text = '';
    if (row.listed_price) text = String(row.listed_price);
    else if (row.listed_amount != null && row.listed_amount !== '' && row.listed_currency) {
      text = `${row.listed_amount} ${row.listed_currency}`;
    }
    if (!text) return '—';
    return escapeHtml(text.replace(/-?\d+(?:\.\d+)?/g, (match) => fmtNumber(match)));
  }

  function isUniqueRow(row) {
    return String((row && row.rarity) || '').toLowerCase() === 'unique' || Number(row && row.frame_type) === 3;
  }

  function canCombineDisplay(row) {
    const rarity = String((row && row.rarity) || '').toLowerCase();
    return rarity !== 'rare' && rarity !== 'magic';
  }

  function displayValueKey(row) {
    if (!row || row.unit_divine == null || row.unit_divine === '') return 'unpriced';
    const value = Number(row.unit_divine);
    return Number.isNaN(value) ? 'unpriced' : value.toFixed(6);
  }

  function displayGroupKey(row) {
    if (!canCombineDisplay(row)) return `solo:${row.id || row.key || row.display_name || ''}`;
    const name = String(row.display_name || row.name || '').trim().toLowerCase();
    return [name, String(row.rarity || '').toLowerCase(), displayValueKey(row)].join('|');
  }

  function memberRef(row) {
    return {
      id: row.id || row.key || '',
      key: row.key || row.id || '',
      display_name: row.display_name || row.name || '',
      name: row.name || '',
      tab: row.tab || '',
      rarity: row.rarity || '',
      stack: row.stack || 1,
      unit_divine: row.unit_divine,
      total_divine: row.total_divine,
      listed_price: row.listed_price,
      listed_divine: row.listed_divine,
      frame_type: row.frame_type,
    };
  }

  function combineDisplayRows(rows) {
    const groups = [];
    const index = {};
    (rows || []).forEach((row) => {
      const key = displayGroupKey(row);
      if (index[key] == null) {
        index[key] = groups.length;
        groups.push(Object.assign({}, row, {
          members: [memberRef(row)],
          stack: Number(row.stack) || 1,
          total_divine: row.total_divine,
          listed_divine: row.listed_divine,
          tabs: row.tab ? [row.tab] : [],
          combined: false,
        }));
        return;
      }
      const group = groups[index[key]];
      group.members.push(memberRef(row));
      group.stack = (Number(group.stack) || 0) + (Number(row.stack) || 1);
      if (row.total_divine != null && row.total_divine !== '') {
        group.total_divine = (Number(group.total_divine) || 0) + Number(row.total_divine);
      }
      if (row.listed_divine != null && row.listed_divine !== '') {
        group.listed_divine = (Number(group.listed_divine) || 0) + Number(row.listed_divine);
      }
      if (row.tab && group.tabs.indexOf(row.tab) < 0) group.tabs.push(row.tab);
      group.tab = group.tabs.join(', ');
      group.combined = true;
    });
    return groups;
  }

  function popupItemFromRow(row) {
    const item = memberRef(row);
    item.stack = row.stack || row.quantity_after || item.stack;
    item.rarity = row.rarity || item.rarity;
    item.unit_divine = row.unit_divine != null ? row.unit_divine : row.price;
    const members = row.members || [];
    if (members.length > 1) {
      item.members = members.map(memberRef);
      item.combined = true;
      item.stack = row.stack || row.quantity_after || members.length;
    }
    return item;
  }

  function fmtTotal(divineValue, signed) {
    if (divineValue === null || divineValue === undefined || divineValue === '') return signed ? '' : '—';
    const divine = Number(divineValue);
    if (Number.isNaN(divine)) return '—';
    const mode = state.displayCurrency || 'appropriate';
    const currency = mode === 'appropriate' ? appropriateCurrency(divine) : mode;
    const amount = toCurrency(divine, currency);
    if (amount === null) return '—';
    const text = fmtAmount(Math.abs(amount), currencySuffix(currency));
    if (amount < 0) return '-' + text;
    if (signed && amount > 0) return '+' + text;
    return text;
  }

  function fmtTriple(divineValue, row) {
    const parts = [
      ['exalted', content.exalted_short || 'EX'],
      ['chaos', content.chaos_short || 'C'],
      ['divine', content.divine_short || 'D'],
    ];
    return `<span class="price-stack">${parts.map(([currency, suffix]) => {
      const amount = toCurrency(divineValue, currency, row);
      const text = fmtAmount(amount, suffix);
      return `<span class="${amount == null ? 'muted-price' : ''}">${text}</span>`;
    }).join('')}</span>`;
  }

  function fmtDivine(value) {
    return fmtTotal(value, false);
  }

  function fmtDelta(value) {
    return fmtTotal(value, true);
  }

  function itemIfSold(item) {
    if (!item) return 0;
    if (item.listed_divine != null && item.listed_divine !== '') return Number(item.listed_divine) || 0;
    return Number(item.total_divine) || 0;
  }

  function tabIfSold(tab) {
    if (tab && tab.theoretical_divine != null && tab.theoretical_divine !== '') {
      return Number(tab.theoretical_divine) || 0;
    }
    const name = tab && tab.name;
    const rows = [].concat(state.matched.priced || [], state.matched.unpriced || []);
    return rows
      .filter((row) => (row.tab || 'Unknown') === name)
      .reduce((sum, row) => sum + itemIfSold(row), 0);
  }

  function fmtWithListed(computed, listed, signed) {
    const main = signed ? fmtDelta(computed) : fmtTotal(computed);
    if (listed == null || listed === '') return main;
    const bracket = signed ? fmtDelta(listed) : fmtTotal(listed);
    return `${main} <span class="sold-wealth">(${bracket})</span>`;
  }

  function fmtDivinePerHour(value) {
    if (value === null || value === undefined || value === '') return '—';
    const num = Number(value);
    if (Number.isNaN(num)) return '—';
    const suffix = (content.divine_short || 'D') + '/hr';
    const text = fmtAmount(Math.abs(num), suffix);
    if (num < 0) return '-' + text;
    if (num > 0) return '+' + text;
    return text;
  }

  function deltaClass(value) {
    return Number(value) < 0 ? 'delta-down' : 'delta-up';
  }

  function emptyCache() {
    return {
      client_id: '',
      settings: {},
      listings: { scanned_at: null, tabs: [], items: [] },
      matched: { matched_at: null, priced: [], unpriced: [], tabs: [], totals: {} },
      snapshots: [],
      manuals: {},
      overrides: {},
    };
  }

  function newClientId() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return 'we2-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2);
  }

  function openCacheDb() {
    return new Promise((resolve, reject) => {
      if (!window.indexedDB) {
        reject(new Error('IndexedDB unavailable'));
        return;
      }
      const request = indexedDB.open('wealthyexile2', 1);
      request.onupgradeneeded = () => {
        const db = request.result;
        if (!db.objectStoreNames.contains('cache')) db.createObjectStore('cache');
      };
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
  }

  async function loadBrowserCache() {
    const fallback = emptyCache();
    try {
      const db = await openCacheDb();
      const stored = await new Promise((resolve, reject) => {
        const tx = db.transaction('cache', 'readonly');
        const request = tx.objectStore('cache').get('browser');
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => reject(request.error);
      });
      db.close();
      return Object.assign(fallback, stored && typeof stored === 'object' ? stored : {});
    } catch (err) {
      return fallback;
    }
  }

  async function saveBrowserCache(cache) {
    try {
      const db = await openCacheDb();
      await new Promise((resolve, reject) => {
        const tx = db.transaction('cache', 'readwrite');
        tx.objectStore('cache').put(cache, 'browser');
        tx.oncomplete = () => resolve();
        tx.onerror = () => reject(tx.error);
      });
      db.close();
    } catch (err) {
      /* Keep the in-memory cache if the browser store is unavailable. */
    }
  }

  async function rememberCache(cache) {
    const next = Object.assign(emptyCache(), cache && typeof cache === 'object' ? cache : {});
    next.client_id = (state.cache && state.cache.client_id) || next.client_id || newClientId();
    state.cache = next;
    await saveBrowserCache(next);
  }

  async function api(path, options) {
    options = options || {};
    const method = String(options.method || 'GET').toUpperCase();
    let url = path;
    if (!state.cache) state.cache = emptyCache();
    if (!state.cache.client_id) state.cache.client_id = newClientId();
    if (path.indexOf('/api/scan-status') === 0) {
      url += (path.indexOf('?') >= 0 ? '&' : '?') + 'client_id=' + encodeURIComponent(state.cache.client_id);
    }
    if (method === 'POST') {
      const body = options.body ? JSON.parse(options.body) : {};
      body.cache = state.cache;
      body.client_id = state.cache.client_id;
      options.body = JSON.stringify(body);
      options.headers = Object.assign({ 'Content-Type': 'application/json' }, options.headers || {});
    }
    const response = await fetch((window.WE2_ROOT || '') + url, options);
    const data = await response.json();
    if (data.cache) await rememberCache(data.cache);
    if (data.live && data.live.cache) await rememberCache(data.live.cache);
    if (data.result && data.result.cache) await rememberCache(data.result.cache);
    if (!response.ok || data.ok === false) throw new Error(data.error || 'Request failed');
    return data;
  }

  function currentSettings() {
    const hoursField = $('price-refresh-hours');
    const hours = hoursField ? Number(hoursField.value) : 6;
    return {
      account: $('account').value.trim(),
      league: $('league').value,
      price_refresh_hours: Number.isFinite(hours) ? hours : 6,
    };
  }

  function fillLeagues(leagues, selected) {
    const select = $('league');
    select.innerHTML = '';
    const blank = document.createElement('option');
    blank.value = '';
    blank.textContent = content.league_placeholder || 'Select league';
    select.appendChild(blank);
    (leagues || []).forEach((league) => {
      const option = document.createElement('option');
      option.value = league.id;
      option.textContent = league.name || league.id;
      select.appendChild(option);
    });
    select.value = selected || '';
  }

  function applyState(payload) {
    if (payload.settings) {
      $('account').value = payload.settings.account || '';
      if (payload.leagues) fillLeagues(payload.leagues, payload.settings.league);
      else if (payload.settings.league) $('league').value = payload.settings.league;
      $('account-chip').textContent = payload.settings.account || '';
      state.displayCurrency = payload.settings.display_currency || 'appropriate';
      if ($('display-currency')) $('display-currency').value = state.displayCurrency;
      applyChartSize(payload.settings);
      applyRateSize(payload.settings);
      state.ignoreRules = Array.isArray(payload.settings.ignore_rules) ? payload.settings.ignore_rules : [];
      if ($('price-refresh-hours')) {
        $('price-refresh-hours').value = payload.settings.price_refresh_hours || 6;
      }
    }
    if (payload.ignore_filters) state.ignoreFilters = payload.ignore_filters;
    if (payload.matched) {
      state.matched = payload.matched;
      if (payload.matched.rates) state.rates = payload.matched.rates;
    }
    if (payload.prices && payload.prices.rates) state.rates = payload.prices.rates;
    if (payload.prices && payload.prices.refreshed_at) state.pricesRefreshedAt = payload.prices.refreshed_at;
    if (payload.matched && payload.matched.prices_refreshed_at) state.pricesRefreshedAt = payload.matched.prices_refreshed_at;
    if (payload.price_catalog) state.priceCatalog = payload.price_catalog;
    if (payload.snapshots) state.snapshots = payload.snapshots;
    if (payload.wealth_series) state.wealth = payload.wealth_series;
    syncSnapshotSelection(payload.snapshots);
    renderAll();
    if (state.selectedSnap && state.compareSnap && state.selectedSnap !== state.compareSnap) loadDiff();
    else clearDiff();
  }

  function applyChartSize(settings) {
    const frame = $('chart-frame');
    const hero = document.querySelector('#view-stash .hero');
    if (!frame) return;
    const width = Number(settings && settings.chart_width);
    const height = Number(settings && settings.chart_height);
    state.chartWidth = width > 0 ? width : null;
    state.chartHeight = height > 0 ? height : null;
    frame.style.width = state.chartWidth ? state.chartWidth + 'px' : '';
    frame.style.height = state.chartHeight ? state.chartHeight + 'px' : '';
    if (hero) hero.classList.toggle('chart-sized', !!state.chartWidth);
    syncDefaultChartHeight();
  }

  function syncDefaultChartHeight() {
    const frame = $('chart-frame');
    const main = document.querySelector('.wealth-main');
    const head = document.querySelector('.wealth-main .panel-head');
    const side = document.querySelector('.wealth-side');
    if (!frame || !main || !head || !side || state.chartHeight) return;
    const height = Math.round(side.getBoundingClientRect().height - head.getBoundingClientRect().height - 8);
    if (height > 0) frame.style.height = height + 'px';
  }

  function currentChartSize() {
    const frame = $('chart-frame');
    if (!frame) return null;
    const rect = frame.getBoundingClientRect();
    return {
      width: Math.round(rect.width),
      height: Math.round(rect.height),
    };
  }

  async function saveChartSize() {
    const size = currentChartSize();
    if (!size) return;
    state.chartWidth = size.width;
    state.chartHeight = size.height;
    const hero = document.querySelector('#view-stash .hero');
    if (hero) hero.classList.add('chart-sized');
    try {
      const data = await api('/api/chart-size', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(size),
      });
      if (data.settings) applyChartSize(data.settings);
      window.drawWealthChart($('wealth-chart'), state.wealth);
    } catch (err) {
      setStatus(err.message, false);
    }
  }

  function renderAll() {
    renderWealth();
    renderRateRef();
    syncDefaultChartHeight();
    updateConvertResult();
    renderTabs();
    renderStash();
    renderPriceSubtabs();
    renderPrices();
    renderUnpriced();
    renderIgnoreSettings();
    renderSnapshotLists();
    window.drawWealthChart($('wealth-chart'), state.wealth);
    if (window.refreshTutorial) window.refreshTutorial();
  }

  function fmtRate(value, suffix) {
    if (value === null || value === undefined || value === '' || Number.isNaN(Number(value))) return '—';
    return fmtAmount(Number(value), suffix);
  }

  function renderRateRef() {
    const el = $('rate-ref');
    if (!el) return;
    const header = RATE_CURRENCIES.map(([, key, fallback]) => `<th>${escapeHtml(content[key] || fallback)}</th>`).join('');
    const body = RATE_CURRENCIES.map(([rowId, rowKey, rowFallback], rowIndex) => {
      const rowRate = currencyRate(rowId);
      const cells = RATE_CURRENCIES.map(([colId], colIndex) => {
        const attrs = ` data-row="${rowIndex}" data-col="${colIndex}"`;
        if (colIndex <= rowIndex) return `<td${attrs}></td>`;
        const colRate = currencyRate(colId);
        if (!rowRate || !colRate) return `<td${attrs}>—</td>`;
        return `<td${attrs}>${fmtRate(rowRate / colRate, '')}</td>`;
      }).join('');
      return `<tr><th>${escapeHtml(content[rowKey] || rowFallback)}</th>${cells}</tr>`;
    }).join('');
    el.innerHTML = `
      <span>${escapeHtml(content.rate_ref || 'Rates')}</span>
      <table>
        <thead>
          <tr>
            <th></th>
            ${header}
          </tr>
        </thead>
        <tbody>${body}</tbody>
      </table>`;
    bindRateHover(el);
    applyRateSize();
    fitRateText();
    syncDefaultChartHeight();
  }

  function applyRateSize(settings) {
    const frame = $('rate-frame');
    if (!frame) return;
    if (settings) {
      const width = Number(settings.rate_width);
      const height = Number(settings.rate_height);
      state.rateWidth = width > 0 ? width : null;
      state.rateHeight = height > 0 ? height : null;
    }
    frame.style.width = state.rateWidth ? state.rateWidth + 'px' : '';
    frame.style.height = state.rateHeight ? state.rateHeight + 'px' : '';
    frame.classList.toggle('rate-sized', !!(state.rateWidth && state.rateHeight));
    fitRateText();
  }

  function fitRateText() {
    const frame = $('rate-frame');
    const table = frame && frame.querySelector('table');
    if (!frame || !table) return;
    const base = 12;
    const sized = !!(state.rateWidth && state.rateHeight);
    frame.classList.remove('rate-sized');
    frame.style.setProperty('--rate-font', base + 'px');
    frame.style.setProperty('--rate-pad-y', '4px');
    frame.style.setProperty('--rate-pad-x', '5px');
    if (!sized) return;
    const naturalW = Math.max(table.scrollWidth, 1);
    const naturalH = Math.max(table.scrollHeight, 1);
    frame.classList.add('rate-sized');
    const label = frame.querySelector('span');
    const availW = Math.max(frame.clientWidth - 20, 80);
    const availH = Math.max(frame.clientHeight - (label ? label.offsetHeight : 0) - 24, 60);
    const scale = Math.min(availW / naturalW, availH / naturalH);
    let font = Math.max(9, Math.min(16, base * scale));
    const applyFont = (size) => {
      frame.style.setProperty('--rate-font', size.toFixed(1) + 'px');
      frame.style.setProperty('--rate-pad-y', Math.max(2, size * 0.32).toFixed(1) + 'px');
      frame.style.setProperty('--rate-pad-x', Math.max(3, size * 0.4).toFixed(1) + 'px');
    };
    applyFont(font);
    while (font > 9 && (table.scrollWidth > availW + 1 || table.scrollHeight > availH + 1)) {
      font = Math.max(9, font - 0.5);
      applyFont(font);
    }
  }

  function currentRateSize() {
    const frame = $('rate-frame');
    if (!frame) return null;
    const rect = frame.getBoundingClientRect();
    return {
      width: Math.round(rect.width),
      height: Math.round(rect.height),
    };
  }

  async function saveRateSize() {
    const size = currentRateSize();
    if (!size) return;
    state.rateWidth = size.width;
    state.rateHeight = size.height;
    try {
      const data = await api('/api/rate-size', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(size),
      });
      if (data.settings) applyRateSize(data.settings);
      syncDefaultChartHeight();
    } catch (err) {
      setStatus(err.message, false);
    }
  }

  function bindRateHover(el) {
    if (!el || el.dataset.hoverBound === '1') return;
    el.dataset.hoverBound = '1';
    el.addEventListener('mouseover', (event) => {
      const cell = event.target.closest('td');
      if (!cell || !el.contains(cell)) return;
      highlightRateCross(cell);
    });
    el.addEventListener('mouseleave', () => clearRateCross(el));
  }

  function highlightRateCross(cell) {
    const table = cell.closest('table');
    const root = cell.closest('#rate-ref');
    if (!table || !root) return;
    clearRateCross(root);
    const colIndex = cell.cellIndex;
    cell.parentElement.querySelectorAll('th, td').forEach((node) => node.classList.add('cross-row'));
    table.querySelectorAll('tr').forEach((row) => {
      const target = row.children[colIndex];
      if (target) target.classList.add('cross-col');
    });
    cell.classList.add('hover-cell');
  }

  function clearRateCross(root) {
    if (!root) return;
    root.querySelectorAll('.cross-row, .cross-col, .hover-cell').forEach((node) => {
      node.classList.remove('cross-row', 'cross-col', 'hover-cell');
    });
  }

  function amountToDivine(amount, currency) {
    if (amount === null || amount === undefined || amount === '') return null;
    const value = Number(amount);
    if (Number.isNaN(value)) return null;
    if (currency === 'divine') return value;
    const rate = currencyRate(currency);
    if (!rate) return null;
    return value / rate;
  }

  function updateConvertResult() {
    const result = $('convert-result');
    if (!result) return;
    const amount = ($('convert-amount') || {}).value;
    const from = ($('convert-from') || {}).value || 'chaos';
    const to = ($('convert-to') || {}).value || 'divine';
    const divine = amountToDivine(amount, from);
    const converted = divine == null ? null : toCurrency(divine, to);
    result.textContent = converted == null ? '—' : fmtRate(converted, currencySuffix(to));
  }

  function renderWealth() {
    const totals = state.matched.totals || {};
    $('total-wealth').textContent = fmtTotal(totals.divine || 0);
    const sold = $('sold-wealth');
    if (sold) {
      sold.textContent = totals.theoretical_divine == null ? '' : '(' + fmtTotal(totals.theoretical_divine) + ')';
    }
    const latest = state.snapshots[0];
    const delta = latest && latest.delta;
    $('wealth-delta').textContent = fmtDelta(delta);
    $('wealth-delta').className = deltaClass(delta);
    $('listings-time').textContent = fmtTime(state.matched.listings_scanned_at);
    renderLastUpdate();
    $('prices-time').textContent = fmtTime(state.matched.prices_refreshed_at || state.pricesRefreshedAt);
    $('account-chip').textContent = $('account').value;
    const list = $('breakdown-list');
    list.innerHTML = '';
    (state.matched.tabs || []).forEach((tab, index) => {
      const li = document.createElement('li');
      li.innerHTML = `<span><i class="tab-pill" style="background:${TAB_COLORS[index % TAB_COLORS.length]}">${escapeHtml((tab.name || '?').slice(0, 2))}</i> ${escapeHtml(tab.name)}</span><b>${fmtWithListed(tab.total_divine, tabIfSold(tab))}</b>`;
      list.appendChild(li);
    });
  }

  function syncTabSelection() {
    const names = (state.matched.tabs || []).map((tab) => tab.name);
    if (!state.tabFilterReady) {
      state.selectedTabs = new Set(names);
      state.tabFilterReady = names.length > 0;
    } else {
      names.forEach((name) => {
        if (!state.knownTabs.has(name)) state.selectedTabs.add(name);
      });
      Array.from(state.selectedTabs).forEach((name) => {
        if (!names.includes(name)) state.selectedTabs.delete(name);
      });
    }
    state.knownTabs = new Set(names);
  }

  function tabFilterLabel(name, checked, key, refreshHtml) {
    const inputId = `tab-check-${String(key || '').replace(/[^A-Za-z0-9_-]/g, '_')}`;
    return `<span class="tab-check"><input id="${escapeHtml(inputId)}" type="checkbox" data-key="${escapeHtml(key)}" ${checked ? 'checked' : ''}>${refreshHtml || ''}<label for="${escapeHtml(inputId)}">${escapeHtml(name)}</label></span>`;
  }

  function refreshButtonHtml(kind, value) {
    const tab = kind === 'tab';
    const label = tab ? (content.refresh_tab || 'Refresh this tab') : (content.refresh_item || 'Refresh this item');
    const tip = tab ? (content.refresh_tab_tip || 'Fetches the current listings in this tab. New stacks in the tab will not show up until Update.') : label;
    return `<button type="button" class="${tab ? 'tab-refresh' : 'item-refresh'} has-tip" data-refresh-${tab ? 'tab' : 'item'}="${escapeHtml(value)}" title="${escapeHtml(tip)}" data-tip="${escapeHtml(tip)}" aria-label="${escapeHtml(label)}">↻</button>`;
  }

  function refreshIdsFromRow(row) {
    const members = row && row.members && row.members.length ? row.members : [row];
    return members.map((member) => member && (member.id || member.key)).filter(Boolean);
  }

  async function startRefresh(payload) {
    try {
      setStatus(content.status_working || 'Working…', true);
      setScanControls(true, '');
      showScanActivity({ running: true, activity: 'Starting listing refresh' });
      await api('/api/refresh-listings', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload || {}),
      });
      await pollScan();
    } catch (err) {
      setStatus(err.message, false);
      setScanControls(false, '');
      showScanActivity(null);
    }
  }

  function renderTabs() {
    syncTabSelection();
    const list = $('tab-list');
    list.innerHTML = '';
    const names = (state.matched.tabs || []).map((tab) => tab.name);
    const allChecked = names.length > 0 && names.every((name) => state.selectedTabs.has(name));
    const all = document.createElement('li');
    all.className = allChecked ? 'active' : '';
    all.innerHTML = `${tabFilterLabel(content.all_tabs || 'All tabs', allChecked, '__all__', refreshButtonHtml('tab', '__all__'))}<b>${fmtWithListed((state.matched.totals || {}).divine || 0, (state.matched.totals || {}).theoretical_divine)}</b>`;
    const allBox = all.querySelector('input');
    allBox.indeterminate = !allChecked && names.some((name) => state.selectedTabs.has(name));
    allBox.addEventListener('change', () => {
      state.selectedTabs = allBox.checked ? new Set(names) : new Set();
      renderTabs();
      renderStash();
    });
    all.addEventListener('click', (event) => {
      if (event.target.closest('input, label, .tab-refresh')) return;
      allBox.checked = !allBox.checked;
      allBox.dispatchEvent(new Event('change'));
    });
    list.appendChild(all);
    (state.matched.tabs || []).forEach((tab, index) => {
      const li = document.createElement('li');
      const checked = state.selectedTabs.has(tab.name);
      li.className = checked ? 'active' : '';
      li.style.background = TAB_COLORS[index % TAB_COLORS.length];
      li.style.color = '#151515';
      li.innerHTML = `${tabFilterLabel(tab.name, checked, tab.name, refreshButtonHtml('tab', tab.name))}<b>${fmtWithListed(tab.total_divine, tabIfSold(tab))}</b>`;
      const box = li.querySelector('input');
      box.addEventListener('change', () => {
        if (box.checked) state.selectedTabs.add(tab.name);
        else state.selectedTabs.delete(tab.name);
        renderTabs();
        renderStash();
      });
      li.addEventListener('click', (event) => {
        if (event.target.closest('input, label, .tab-refresh')) return;
        box.checked = !box.checked;
        box.dispatchEvent(new Event('change'));
      });
      list.appendChild(li);
    });
  }

  function sortRows(rows, spec) {
    const copy = rows.slice();
    copy.sort((a, b) => {
      let av = a[spec.key];
      let bv = b[spec.key];
      if (av == null && bv == null) return 0;
      if (av == null) return 1;
      if (bv == null) return -1;
      if (spec.key === 'change_divine') {
        av = Math.abs(Number(a.change_theoretical) || 0) > Math.abs(Number(av) || 0) ? a.change_theoretical : av;
        bv = Math.abs(Number(b.change_theoretical) || 0) > Math.abs(Number(bv) || 0) ? b.change_theoretical : bv;
      }
      if (typeof av === 'number' && typeof bv === 'number') return spec.dir === 'asc' ? av - bv : bv - av;
      return spec.dir === 'asc' ? String(av).localeCompare(String(bv)) : String(bv).localeCompare(String(av));
    });
    return copy;
  }

  function tabColor(name) {
    const index = (state.matched.tabs || []).findIndex((tab) => tab.name === name);
    return TAB_COLORS[(index < 0 ? 0 : index) % TAB_COLORS.length];
  }

  function minPriceFilter(inputId, currencyId) {
    const raw = ($(inputId).value || '').trim();
    if (!raw) return null;
    const amount = Number(raw);
    if (Number.isNaN(amount) || amount < 0) return null;
    return { amount, currency: $(currencyId).value || 'chaos' };
  }

  function meetsMinPrice(divineValue, filter) {
    if (!filter) return true;
    const converted = toCurrency(divineValue, filter.currency);
    if (converted === null) return false;
    return converted + 1e-9 >= filter.amount;
  }

  function renderStash() {
    const filter = ($('stash-filter').value || '').toLowerCase();
    const unitMin = minPriceFilter('min-unit-price', 'min-unit-currency');
    const totalMin = minPriceFilter('min-total-price', 'min-total-currency');
    const visible = (state.matched.priced || []).filter((row) => {
      if (!state.selectedTabs.has(row.tab)) return false;
      if (!meetsMinPrice(row.unit_divine, unitMin)) return false;
      return !filter || (row.display_name || '').toLowerCase().includes(filter) || (row.tab || '').toLowerCase().includes(filter);
    });
    const rows = sortRows(combineDisplayRows(visible).filter((row) => meetsMinPrice(row.total_divine, totalMin)), state.sort.stash);
    const body = $('stash-table').querySelector('tbody');
    body.innerHTML = '';
    state.stashRows = rows;
    rows.forEach((row, index) => {
      const tr = document.createElement('tr');
      tr.className = 'item-row';
      tr.dataset.itemSource = 'stash';
      tr.dataset.itemIndex = String(index);
      tr.innerHTML = `
        <td><div class="item-cell">${refreshButtonHtml('item', String(index))}${row.icon ? `<img src="${escapeHtml(row.icon)}" alt="">` : ''}<span>${escapeHtml(row.display_name)}</span></div></td>
        <td><span class="tab-pill" style="background:${tabColor((row.tabs && row.tabs[0]) || row.tab)}">${escapeHtml(row.tab || '')}</span></td>
        <td>${row.stack || 1}</td>
        <td>${fmtListedPrice(row)}</td>
        <td>${fmtTriple(row.unit_divine, row)}</td>
        <td>${fmtTotal(row.total_divine)}</td>`;
      body.appendChild(tr);
    });
    $('stash-empty').classList.toggle('hidden', rows.length > 0);
  }

  function renderPriceSubtabs() {
    const bar = $('price-subtabs');
    if (!bar) return;
    bar.innerHTML = '';
    const all = document.createElement('button');
    all.className = 'subtab-btn' + (state.selectedCategory ? '' : ' active');
    all.textContent = `${content.all_categories || 'All'} (${(state.priceCatalog.rows || []).length})`;
    all.addEventListener('click', () => { state.selectedCategory = ''; renderPriceSubtabs(); renderPrices(); });
    bar.appendChild(all);
    (state.priceCatalog.categories || []).forEach((category) => {
      const btn = document.createElement('button');
      btn.className = 'subtab-btn' + (state.selectedCategory === category.id ? ' active' : '');
      btn.textContent = `${category.name} (${category.count || 0})`;
      btn.addEventListener('click', () => {
        state.selectedCategory = category.id;
        renderPriceSubtabs();
        renderPrices();
      });
      bar.appendChild(btn);
    });
  }

  function priceCurrencySelect(selected) {
    const value = selected || 'divine';
    const options = [
      ['exalted', content.currency_exalted || 'Exalted'],
      ['chaos', content.currency_chaos || 'Chaos'],
      ['divine', content.currency_divine || 'Divine'],
    ];
    return `<select aria-label="${escapeHtml(content.price_currency || 'Price currency')}">${options.map(([id, label]) => (
      `<option value="${id}" ${value === id ? 'selected' : ''}>${escapeHtml(label)}</option>`
    )).join('')}</select>`;
  }

  function renderPrices() {
    const filter = ($('prices-filter').value || '').toLowerCase();
    const rows = sortRows(state.priceCatalog.rows || [], state.sort.prices).filter((row) => {
      if (state.selectedCategory && row.category_label !== state.selectedCategory) return false;
      const hay = `${row.name || ''} ${row.base_type || ''} ${row.category_label || ''}`.toLowerCase();
      return !filter || hay.includes(filter);
    });
    const body = $('prices-table').querySelector('tbody');
    body.innerHTML = '';
    state.priceRows = rows;
    rows.forEach((row, index) => {
      const tr = document.createElement('tr');
      tr.className = 'item-row';
      tr.dataset.itemSource = 'prices';
      tr.dataset.itemIndex = String(index);
      const overrideValue = row.override_amount == null ? '' : fmtNumber(row.override_amount);
      tr.innerHTML = `
        <td><div class="item-cell">${row.icon ? `<img src="${escapeHtml(row.icon)}" alt="">` : ''}<span>${escapeHtml(row.name || '')}</span></div></td>
        <td>${escapeHtml(row.category_label || '')}</td>
        <td>${fmtTriple(row.scraped_divine, row)}</td>
        <td>
          <div class="manual-box">
            <input type="number" min="0" step="0.1" data-key="${escapeHtml(row.key)}" value="${escapeHtml(overrideValue)}" placeholder="${content.col_scraped || 'Scraped'}">
            ${priceCurrencySelect(row.override_currency)}
            <button class="btn save-override" data-key="${escapeHtml(row.key)}">${content.save_price || 'Save'}</button>
          </div>
        </td>
        <td class="${row.override_divine == null ? '' : 'override-active'}">${fmtTriple(row.effective_divine, row)}</td>`;
      body.appendChild(tr);
    });
    $('prices-empty').classList.toggle('hidden', rows.length > 0);
  }

  function renderUnpriced() {
    const filter = ($('unpriced-filter').value || '').toLowerCase();
    const visible = (state.matched.unpriced || [])
      .filter((row) => !filter || (row.display_name || '').toLowerCase().includes(filter) || (row.tab || '').toLowerCase().includes(filter));
    const rows = sortRows(combineDisplayRows(visible), state.sort.unpriced);
    const body = $('unpriced-table').querySelector('tbody');
    body.innerHTML = '';
    state.unpricedRows = rows;
    rows.forEach((row, index) => {
      const tr = document.createElement('tr');
      tr.className = 'item-row';
      tr.dataset.itemSource = 'unpriced';
      tr.dataset.itemIndex = String(index);
      tr.innerHTML = `
        <td><div class="item-cell">${refreshButtonHtml('item', String(index))}${row.icon ? `<img src="${escapeHtml(row.icon)}" alt="">` : ''}<span>${escapeHtml(row.display_name)}${row.combined ? ` ×${row.stack || row.members.length}` : ''}</span></div></td>
        <td>${escapeHtml(row.tab || '')}</td>
        <td>${escapeHtml(row.rarity || '')}</td>
        <td>${fmtListedPrice(row)}</td>
        <td>
          <div class="manual-box">
            <input type="number" min="0" step="0.1" data-key="${escapeHtml(row.key)}" placeholder="0">
            ${priceCurrencySelect('divine')}
            <button class="btn save-manual" data-key="${escapeHtml(row.key)}">${content.save_price || 'Save'}</button>
          </div>
        </td>`;
      body.appendChild(tr);
    });
    $('unpriced-empty').classList.toggle('hidden', rows.length > 0);
  }

  function renderSnapshotLists() {
    [$('snapshot-list'), $('stash-snap-list')].forEach((list) => {
      if (!list) return;
      list.innerHTML = '';
      const canDelete = list.id === 'snapshot-list';
      (state.snapshots || []).forEach((snap) => {
        const li = document.createElement('li');
        li.className = snap.id === state.selectedSnap ? 'active' : '';
        if (snap.kind === 'prices') li.classList.add('pricing-update');
        const value = snap.delta == null ? fmtTotal(snap.divine) : fmtDelta(snap.delta);
        const kind = snap.kind === 'prices' ? `<i class="snap-kind">${escapeHtml(content.pricing_update || 'Pricing update')}</i>` : '';
        li.innerHTML = `<span title="${escapeHtml(fmtTime(snap.created_at))}">${kind}${escapeHtml(fmtAgo(snap.created_at))}</span><b class="${deltaClass(snap.delta)}">${value}</b>`;
        if (canDelete) {
          const del = document.createElement('button');
          del.type = 'button';
          del.className = 'snap-delete';
          del.textContent = content.delete_snapshot || 'Delete';
          del.addEventListener('click', (event) => {
            event.stopPropagation();
            deleteSnapshot(snap.id);
          });
          li.appendChild(del);
        }
        li.addEventListener('click', () => selectSnapshot(snap.id));
        list.appendChild(li);
      });
    });
    $('snapshots-empty').classList.toggle('hidden', (state.snapshots || []).length > 0);
  }

  function syncSnapshotSelection(snapshots) {
    if (!snapshots) return;
    const ids = snapshots.map((snap) => snap.id);
    if (!ids.length) {
      state.selectedSnap = '';
      state.compareSnap = '';
      return;
    }
    if (!state.selectedSnap || !ids.includes(state.selectedSnap) || state.selectedSnap === ids[0] || snapshots[0].id !== state.lastNewestSnap) {
      state.selectedSnap = ids[0];
    }
    const index = ids.indexOf(state.selectedSnap);
    state.compareSnap = ids[index + 1] || ids[index];
    state.lastNewestSnap = ids[0];
  }

  function selectSnapshot(id) {
    const index = state.snapshots.findIndex((snap) => snap.id === id);
    state.selectedSnap = id;
    state.compareSnap = (state.snapshots[index + 1] || state.snapshots[index] || {}).id;
    renderSnapshotLists();
    if (state.selectedSnap !== state.compareSnap) loadDiff();
    else clearDiff();
    showView('snapshots');
  }

  async function loadDiff() {
    if (!state.selectedSnap || !state.compareSnap) return;
    try {
      const data = await api('/api/snapshots/diff', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ earlier: state.compareSnap, later: state.selectedSnap }),
      });
      renderDiff(data.diff);
    } catch (err) {
      setStatus(err.message, false);
    }
  }

  function clearDiff() {
    if ($('snap-kind')) $('snap-kind').textContent = '—';
    $('snap-start').textContent = '—';
    $('snap-end').textContent = '—';
    $('snap-duration').textContent = '—';
    $('snap-net').textContent = '';
    $('snap-net').className = 'delta-up';
    $('snap-net-detail').textContent = '—';
    $('snap-net-detail').className = '';
    $('snap-div-hr').textContent = '—';
    $('snap-div-hr').className = '';
    $('snap-breakdown').innerHTML = '';
    state.diffRows = [];
    state.diffKind = '';
    renderDiffTable();
  }

  async function deleteSnapshot(id) {
    if (!id) return;
    if (!window.confirm(content.delete_snapshot_confirm || 'Delete this snapshot?')) return;
    try {
      setStatus(content.delete_snapshot || 'Delete', true);
      const data = await api('/api/snapshots/delete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id }),
      });
      applyState(data);
      setStatus(content.status_idle || 'Ready', false);
    } catch (err) {
      setStatus(err.message, false);
    }
  }

  function renderDiff(diff) {
    const pricing = (diff.kind || (diff.later && diff.later.kind)) === 'prices';
    if ($('snap-kind')) {
      $('snap-kind').textContent = pricing
        ? (content.pricing_update || 'Pricing update')
        : (content.snapshot || 'Snapshot');
    }
    $('snap-start').textContent = fmtTime(diff.earlier.created_at);
    $('snap-end').textContent = fmtTime(diff.later.created_at);
    $('snap-duration').textContent = formatDuration(diff.duration_seconds);
    $('snap-net').textContent = fmtDelta(diff.delta_divine);
    $('snap-net').className = deltaClass(diff.delta_divine);
    $('snap-net-detail').textContent = fmtDelta(diff.delta_divine);
    $('snap-net-detail').className = deltaClass(diff.delta_divine);
    $('snap-div-hr').textContent = fmtDivinePerHour(diff.divine_per_hour);
    $('snap-div-hr').className = diff.divine_per_hour == null ? '' : deltaClass(diff.divine_per_hour);
    const breakdown = $('snap-breakdown');
    breakdown.innerHTML = '';
    (diff.tab_breakdown || []).forEach((tab) => {
      const li = document.createElement('li');
      const listedDelta = tab.theoretical_delta;
      const showListed = listedDelta != null && Number(listedDelta) !== Number(tab.delta || 0);
      li.innerHTML = `<span>${escapeHtml(tab.name)}</span><b class="${deltaClass(showListed ? listedDelta : tab.delta)}">${fmtWithListed(tab.delta, showListed ? listedDelta : null, true)}</b>`;
      breakdown.appendChild(li);
    });
    state.diffRows = diff.rows || [];
    state.diffKind = pricing ? 'prices' : 'listings';
    renderDiffTable();
    if (window.refreshTutorial) window.refreshTutorial();
  }

  function renderDiffTable() {
    const filter = ($('snap-filter').value || '').toLowerCase();
    const body = $('diff-table').querySelector('tbody');
    body.innerHTML = '';
    const rows = sortRows(state.diffRows.filter((row) => {
      const qty = Number(row.quantity_delta) || 0;
      const priceChanged = row.status === 'price';
      if (!qty && !priceChanged) return false;
      return !filter || (row.display_name || '').toLowerCase().includes(filter) || (row.tab || '').toLowerCase().includes(filter);
    }), state.sort.snapshots);
    state.visibleDiffRows = rows;
    rows.forEach((row, index) => {
      const tr = document.createElement('tr');
      tr.className = 'item-row';
      tr.dataset.itemSource = 'snapshot';
      tr.dataset.itemIndex = String(index);
      const qty = Number(row.quantity_delta) || 0;
      const priceChanged = row.status === 'price';
      const lost = qty < 0;
      const label = priceChanged
        ? (content.price_changed || 'Price')
        : (lost ? (content.lost || 'Lost') : (content.gained || 'Gained'));
      const qtyText = priceChanged ? String(row.quantity_after || 0) : ((qty > 0 ? '+' : '') + qty);
      const listedChanged = row.change_theoretical != null && Number(row.change_theoretical) !== Number(row.change_divine || 0);
      const changeValue = listedChanged ? row.change_theoretical : row.change_divine;
      tr.innerHTML = `
        <td><div class="item-cell"><span>${escapeHtml(row.display_name || '')}</span></div></td>
        <td class="${priceChanged ? deltaClass(changeValue) : deltaClass(qty)}">${escapeHtml(label)}</td>
        <td class="${priceChanged ? '' : deltaClass(qty)}">${qtyText}</td>
        <td>${fmtTriple(row.price, row)}</td>
        <td class="${deltaClass(changeValue)}">${fmtWithListed(row.change_divine, listedChanged ? row.change_theoretical : null, true)}</td>`;
      body.appendChild(tr);
    });
    if (!rows.length) {
      const tr = document.createElement('tr');
      const first = !state.compareSnap || state.selectedSnap === state.compareSnap;
      const message = first
        ? (content.empty_snapshot_first || 'This is the first snapshot, so there is no previous snapshot to compare.')
        : (state.diffKind === 'prices'
          ? (content.empty_snapshot_prices || 'No item prices changed in this pricing update.')
          : (content.empty_snapshot_diff || 'No items were lost or gained between these snapshots.'));
      tr.innerHTML = `<td colspan="5" class="empty">${escapeHtml(message)}</td>`;
      body.appendChild(tr);
    }
  }

  async function refreshOpenPagePrices() {
    const busy = document.querySelector('.toolbar .btn:disabled');
    if (busy) return;
    const active = document.activeElement;
    if (active && /^(INPUT|SELECT|TEXTAREA)$/.test(active.tagName)) return;
    try {
      const payload = await api('/api/state', { method: 'POST' });
      const refreshed = payload.prices && payload.prices.refreshed_at;
      if (refreshed && refreshed !== state.pricesRefreshedAt) applyState(payload);
    } catch (err) {
      /* Keep the current page if a background state check fails. */
    }
  }

  function formatDuration(seconds) {
    const total = Number(seconds) || 0;
    const hours = Math.floor(total / 3600);
    const minutes = Math.floor((total % 3600) / 60);
    const secs = total % 60;
    if (!hours && !minutes) return `${secs}s`;
    return `${hours}h ${minutes}m`;
  }

  function itemRowFromEvent(event, rows) {
    const tr = event.target.closest('tr.item-row');
    if (!tr) return null;
    const index = Number(tr.dataset.itemIndex);
    if (!Number.isInteger(index) || !rows || !rows[index]) return null;
    return rows[index];
  }

  function openItemFromRow(event, source, rows) {
    const row = itemRowFromEvent(event, rows);
    if (!row) return;
    openItemPopup(source, popupItemFromRow(row));
  }

  function closeItemPopup() {
    const root = $('item-popup-root');
    if (!root) return;
    root.classList.add('hidden');
    document.body.classList.remove('item-popup-open');
  }

  let itemPopupSource = 'stash';
  let itemPopupMembers = [];

  async function openItemPopup(source, row) {
    const root = $('item-popup-root');
    const body = $('item-popup-body');
    if (!root || !body) return;
    itemPopupSource = source;
    itemPopupMembers = (row && row.members) || [];
    root.classList.remove('hidden');
    document.body.classList.add('item-popup-open');
    body.innerHTML = `<div class="item-popup-loading">${escapeHtml(content.item_popup_loading || 'Loading item…')}</div>`;
    try {
      const data = await api('/api/item-popup', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ source, item: row }),
      });
      renderItemPopup(data.popup || {});
    } catch (err) {
      body.innerHTML = `<div class="item-popup-loading">${escapeHtml(err.message)}</div>`;
    }
  }

  async function showItemVariant(popup, variantIndex) {
    const variants = popup.variants || [];
    const index = Math.max(0, Math.min(Number(variantIndex) || 0, Math.max(variants.length - 1, 0)));
    const variant = variants[index];
    const member = itemPopupMembers[index];
    if (variant && variant.needs_details && member) {
      const body = $('item-popup-body');
      if (body) body.innerHTML = `<div class="item-popup-loading">${escapeHtml(content.item_popup_loading || 'Loading item…')}</div>`;
      try {
        const data = await api('/api/item-popup', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ source: itemPopupSource, item: member }),
        });
        const loaded = data.popup || {};
        loaded.variant_label = variant.variant_label;
        variants[index] = loaded;
        popup.variants = variants;
        renderItemPopup(popup, index);
      } catch (err) {
        if (body) body.innerHTML = `<div class="item-popup-loading">${escapeHtml(err.message)}</div>`;
      }
      return;
    }
    renderItemPopup(popup, index);
  }

  function renderItemPopup(popup, variantIndex) {
    const body = $('item-popup-body');
    if (!body) return;
    const variants = popup.variants || [];
    const index = Math.max(0, Math.min(Number(variantIndex) || 0, Math.max(variants.length - 1, 0)));
    const current = variants.length ? variants[index] : popup;
    const rarity = current.rarity || 'normal';
    const main = current.main || {};
    const tabs = variants.length > 1 ? `
      <div class="item-variant-tabs">
        ${variants.map((variant, variantIdx) => `
          <button type="button" class="item-variant-tab${variantIdx === index ? ' active' : ''}" data-variant="${variantIdx}">
            ${escapeHtml(variant.variant_label || String(variantIdx + 1))}
          </button>`).join('')}
      </div>` : '';
    body.innerHTML = `
      ${tabs}
      <article class="item-card item-rarity-${escapeHtml(rarity)}">
        <header class="item-card-head">
          <div class="item-card-title">
            <h2 id="item-popup-title">${escapeHtml(current.title || '')}</h2>
            ${current.subtitle ? `<div class="item-type">${escapeHtml(current.subtitle)}</div>` : ''}
          </div>
          <button type="button" class="item-card-close" id="item-popup-close" aria-label="${escapeHtml(content.item_popup_close || 'Close')}">×</button>
        </header>
        <div class="item-hero">
          ${current.icon ? `<img src="${escapeHtml(current.icon)}" alt="">` : ''}
          <div class="item-hero-copy">
            ${(current.flags || []).map((flag) => `<div class="item-flag">${escapeHtml(flag)}</div>`).join('')}
            ${main.item_level ? `<div class="muted-line">Item Level: ${escapeHtml(main.item_level)}</div>` : ''}
            ${main.level != null && main.level !== '' ? `<div class="muted-line">Level: ${escapeHtml(main.level)}</div>` : ''}
            ${main.quality != null && main.quality !== '' ? `<div class="muted-line">Quality: +${escapeHtml(main.quality)}%</div>` : ''}
            ${main.tier != null && main.tier !== '' ? `<div class="muted-line">Waystone Tier: ${escapeHtml(main.tier)}</div>` : ''}
            ${main.stack ? `<div class="muted-line">Stack Size: ${escapeHtml(main.stack)}</div>` : ''}
          </div>
        </div>
        ${renderItemMain(current.layout, main)}
        <div class="item-actions">
          ${current.poedb_url ? `<a class="btn" href="${escapeHtml(current.poedb_url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(current.poedb_label || content.item_poedb || 'poedb info')}</a>` : ''}
        </div>
        <section class="item-details" id="item-details">
          <button type="button" class="item-details-toggle" id="item-details-toggle">${escapeHtml(content.item_details || 'Details')}</button>
          <div class="item-details-body">${renderItemDetails(current.details || [])}</div>
        </section>
      </article>`;
    body.querySelectorAll('.item-variant-tab').forEach((btn) => {
      btn.addEventListener('click', () => showItemVariant(popup, Number(btn.dataset.variant) || 0));
    });
    const closeBtn = $('item-popup-close');
    if (closeBtn) closeBtn.addEventListener('click', closeItemPopup);
    const toggle = $('item-details-toggle');
    if (toggle) {
      toggle.addEventListener('click', () => {
        const pane = $('item-details');
        if (!pane) return;
        pane.classList.toggle('open');
        toggle.textContent = pane.classList.contains('open')
          ? (content.item_details_hide || 'Hide details')
          : (content.item_details || 'Details');
      });
    }
  }

  function renderItemMain(layout, main) {
    const parts = [];
    if (main.unidentified) {
      parts.push('<div class="item-sep"></div><div class="item-section"><div class="item-flag">Unidentified</div></div>');
    }
    if ((main.properties || []).length) {
      parts.push('<div class="item-sep"></div><div class="item-section">' + main.properties.map((row) => (
        `<div class="item-prop">${row.label ? `<span class="label">${escapeHtml(row.label)}: </span>` : ''}${escapeHtml(row.value || row.text || '')}</div>`
      )).join('') + '</div>');
    }
    if ((main.requirements || []).length) {
      parts.push('<div class="item-sep"></div><div class="item-section">' + main.requirements.map((row) => (
        `<div class="item-req">${escapeHtml(row.text || row.value || '')}</div>`
      )).join('') + '</div>');
    }
    (main.mods || []).forEach((group) => {
      parts.push('<div class="item-sep"></div><div class="item-section">' + (group.lines || []).map((line) => (
        `<div class="item-mod ${escapeHtml(group.kind || 'explicit')}">${escapeHtml(line)}</div>`
      )).join('') + '</div>');
    });
    if (main.description) {
      parts.push(`<div class="item-sep"></div><div class="item-section left"><div class="item-desc">${escapeHtml(main.description)}</div>${main.usage ? `<div class="item-usage">${escapeHtml(main.usage)}</div>` : ''}</div>`);
    } else if (main.usage) {
      parts.push(`<div class="item-sep"></div><div class="item-section left"><div class="item-usage">${escapeHtml(main.usage)}</div></div>`);
    }
    if (main.secondary) {
      parts.push(`<div class="item-section left"><div class="item-usage">${escapeHtml(main.secondary)}</div></div>`);
    }
    (main.gem_tabs || []).forEach((tab) => {
      const props = (tab.properties || []).map((row) => `<div class="item-prop">${escapeHtml((row.name ? row.name + ': ' : '') + ((row.values || []).join(', ')))}</div>`).join('');
      parts.push(`<div class="item-sep"></div><div class="item-section left"><div class="item-prop">${escapeHtml(tab.name || 'Gem')}</div>${props}${tab.descr_text ? `<div class="item-desc">${escapeHtml(tab.descr_text)}</div>` : ''}</div>`);
    });
    if ((main.flavour || []).length) {
      parts.push('<div class="item-sep"></div><div class="item-flavour">' + main.flavour.map((line) => escapeHtml(line)).join('<br>') + '</div>');
    }
    if ((main.prices || []).length) {
      parts.push('<div class="item-section">' + main.prices.map((row) => (
        `<div class="item-price-row">${escapeHtml(row.label)}: ${escapeHtml(row.value)}</div>`
      )).join('') + '</div>');
    }
    if ((layout === 'equipment' || layout === 'jewel' || layout === 'tablet' || layout === 'flask' || layout === 'waystone') && !(main.mods || []).length && !main.unidentified) {
      parts.push(`<div class="item-section left"><div class="item-desc">${escapeHtml(content.item_mods_pending || 'Rolled affixes appear after the next scan or Update.')}</div></div>`);
    }
    if (!parts.length) {
      parts.push(`<div class="item-section left"><div class="item-desc">${escapeHtml(content.item_popup_empty || 'No extra item text is stored for this row yet.')}</div></div>`);
    }
    return parts.join('');
  }

  function renderItemDetails(sections) {
    if (!sections.length) {
      return `<div class="item-desc">${escapeHtml(content.item_details_empty || 'No extra metadata.')}</div>`;
    }
    return sections.map((section) => `
      <div class="item-detail-section">
        <h3>${escapeHtml(section.title || '')}</h3>
        ${(section.rows || []).map((row) => `
          <div class="item-detail-row"><span>${escapeHtml(row.label || '')}</span><b>${escapeHtml(row.value || '')}</b></div>
        `).join('')}
      </div>`).join('');
  }

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, (ch) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[ch]));
  }

  async function runAction(label, path) {
    try {
      setStatus(label, true);
      setScanControls(false, '');
      const data = await api(path, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(currentSettings()),
      });
      applyState(data);
      setStatus(content.status_idle || 'Ready', false);
    } catch (err) {
      setStatus(err.message, false);
    }
  }

  async function startScan(path) {
    try {
      setStatus(content.status_working || 'Working…', true);
      setScanControls(true, '');
      showScanActivity({ running: true, activity: 'Starting scan' });
      await api(path, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(currentSettings()),
      });
      await pollScan();
    } catch (err) {
      setStatus(err.message, false);
      setScanControls(false, '');
      showScanActivity(null);
    }
  }

  async function pollScan() {
    while (true) {
      const job = await api('/api/scan-status');
      showScanStatus(job);
      if (job.live) applyState(job.live);
      if (!job.running) {
        if (job.result) applyState(job.result);
        if (!job.error && !job.stopped) setStatus(content.status_idle || 'Ready', false);
        else setStatus(job.message, false);
        setScanControls(false, job.error ? (job.error_detail || '') : '');
        showScanActivity(null);
        return;
      }
      await sleep(400);
    }
  }

  function showView(name) {
    document.querySelectorAll('.nav-btn').forEach((el) => el.classList.toggle('active', el.dataset.view === name));
    document.querySelectorAll('.view').forEach((el) => el.classList.remove('active'));
    $('view-' + name).classList.add('active');
    if (name === 'stash') window.drawWealthChart($('wealth-chart'), state.wealth);
    if (window.refreshTutorial) window.refreshTutorial();
  }

  function selectTopSnapshot() {
    const top = (state.snapshots || [])[0];
    if (top) selectSnapshot(top.id);
    else showView('snapshots');
  }

  function bindSort(tableId, bucket) {
    $(tableId).querySelectorAll('th[data-sort]').forEach((th) => {
      th.addEventListener('click', () => {
        const key = th.getAttribute('data-sort');
        const spec = state.sort[bucket];
        if (spec.key === key) spec.dir = spec.dir === 'asc' ? 'desc' : 'asc';
        else {
          spec.key = key;
          spec.dir = key.includes('divine') || key === 'stack' || key === 'listed_price' || key === 'quantity_delta' || key === 'price' ? 'desc' : 'asc';
        }
        if (bucket === 'stash') renderStash();
        else if (bucket === 'prices') renderPrices();
        else if (bucket === 'snapshots') renderDiffTable();
        else renderUnpriced();
      });
    });
  }

  document.querySelectorAll('.nav-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      if (btn.dataset.view === 'snapshots') selectTopSnapshot();
      else showView(btn.dataset.view);
    });
  });
  document.querySelectorAll('.side-btn[data-side]').forEach((btn) => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('.side-btn[data-side]').forEach((el) => el.classList.remove('active'));
      btn.classList.add('active');
      $('tab-list').classList.toggle('hidden', btn.dataset.side !== 'tabs');
      $('stash-snap-list').classList.toggle('hidden', btn.dataset.side !== 'snapshots');
      if (btn.dataset.side === 'snapshots') selectTopSnapshot();
    });
  });
  document.querySelectorAll('[data-viewjump]').forEach((btn) => {
    btn.addEventListener('click', () => showView(btn.dataset.viewjump));
  });

  $('scan-listings').addEventListener('click', () => startScan('/api/scan-listings'));
  $('update-listings').addEventListener('click', () => startScan('/api/update-listings'));
  $('refresh-prices').addEventListener('click', () => runAction(content.refresh_prices, '/api/refresh-prices'));
  $('scan-match').addEventListener('click', () => startScan('/api/scan-and-match'));
  $('scan-stop').addEventListener('click', async () => {
    try {
      const job = await api('/api/scan-stop', { method: 'POST' });
      showScanStatus(job);
    } catch (err) {
      setStatus(err.message, true);
    }
  });
  $('scan-error-detail').addEventListener('click', () => {
    const errorText = $('scan-error-text');
    const detail = errorText.dataset.detail || '';
    errorText.textContent = detail;
    if (!detail) {
      errorText.classList.add('hidden');
      return;
    }
    errorText.classList.toggle('hidden');
  });
  $('clear-cache').addEventListener('click', async () => {
    if (!window.confirm(content.clear_cache_confirm || 'Clear cache?')) return;
    try {
      setStatus(content.clear_cache || 'Clear cache', true);
      const data = await api('/api/clear-cache', { method: 'POST' });
      state.selectedTabs = new Set();
      state.knownTabs = new Set();
      state.tabFilterReady = false;
      state.selectedSnap = '';
      state.compareSnap = '';
      applyState(data);
      setStatus(content.status_idle || 'Ready', false);
    } catch (err) {
      setStatus(err.message, false);
    }
  });
  $('save-settings').addEventListener('click', async () => {
    try {
      setStatus(content.save_settings, true);
      const data = await api('/api/settings', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(currentSettings()),
      });
      $('account-chip').textContent = data.settings.account;
      if (data.settings) {
        state.ignoreRules = Array.isArray(data.settings.ignore_rules) ? data.settings.ignore_rules : state.ignoreRules;
        if ($('price-refresh-hours')) $('price-refresh-hours').value = data.settings.price_refresh_hours || 6;
      }
      if (data.ignore_filters) state.ignoreFilters = data.ignore_filters;
      renderIgnoreSettings();
      setStatus(content.status_idle || 'Ready', false);
    } catch (err) {
      setStatus(err.message, false);
    }
  });
  ['convert-amount', 'convert-from', 'convert-to'].forEach((id) => {
    const el = $(id);
    if (!el) return;
    el.addEventListener('input', updateConvertResult);
    el.addEventListener('change', updateConvertResult);
  });
  $('display-currency').addEventListener('change', async () => {
    state.displayCurrency = $('display-currency').value || 'appropriate';
    renderAll();
    if (state.selectedSnap && state.compareSnap && state.selectedSnap !== state.compareSnap) loadDiff();
    try {
      const data = await api('/api/display-currency', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ currency: state.displayCurrency }),
      });
      if (data.settings) state.displayCurrency = data.settings.display_currency || state.displayCurrency;
    } catch (err) {
      setStatus(err.message, false);
    }
  });
  $('ignore-add-filter').addEventListener('click', () => {
    const pick = $('ignore-filter-pick');
    const filterId = pick && pick.value;
    if (!filterId) return;
    if (state.ignoreDraftFilters.some((row) => row.id === filterId)) return;
    state.ignoreDraftFilters.push({ id: filterId, value: defaultIgnoreFilterValue(filterId) });
    renderIgnoreDraft();
  });
  $('ignore-add-rule').addEventListener('click', async () => {
    const rule = currentIgnoreDraft();
    if (!rule) {
      setStatus(content.ignore_rule_needed || 'Choose a category or add a filter.', false);
      return;
    }
    const next = (state.ignoreRules || []).concat([rule]);
    await saveIgnoreRules(next);
  });
  $('ignore-rule-list').addEventListener('click', async (event) => {
    const btn = event.target.closest('[data-ignore-remove]');
    if (!btn) return;
    const next = (state.ignoreRules || []).filter((rule) => rule.id !== btn.getAttribute('data-ignore-remove'));
    await saveIgnoreRules(next);
  });
  $('ignore-filter-rows').addEventListener('click', (event) => {
    const btn = event.target.closest('[data-ignore-filter-remove]');
    if (!btn) return;
    const filterId = btn.getAttribute('data-ignore-filter-remove');
    state.ignoreDraftFilters = state.ignoreDraftFilters.filter((row) => row.id !== filterId);
    renderIgnoreDraft();
  });
  $('ignore-filter-rows').addEventListener('input', readIgnoreDraftInputs);
  $('ignore-filter-rows').addEventListener('change', readIgnoreDraftInputs);
  $('stash-filter').addEventListener('input', renderStash);
  ['min-unit-price', 'min-unit-currency', 'min-total-price', 'min-total-currency'].forEach((id) => {
    $(id).addEventListener('input', renderStash);
    $(id).addEventListener('change', renderStash);
  });
  $('prices-filter').addEventListener('input', renderPrices);
  $('unpriced-filter').addEventListener('input', renderUnpriced);
  $('stash-table').addEventListener('click', (event) => {
    const refresh = event.target.closest('.item-refresh');
    if (refresh) {
      event.preventDefault();
      event.stopPropagation();
      const row = (state.stashRows || [])[Number(refresh.getAttribute('data-refresh-item'))];
      if (row) startRefresh({ ids: refreshIdsFromRow(row) });
      return;
    }
    openItemFromRow(event, 'stash', state.stashRows);
  });
  $('diff-table').addEventListener('click', (event) => {
    openItemFromRow(event, 'snapshot', state.visibleDiffRows);
  });
  $('prices-table').addEventListener('click', async (event) => {
    if (!event.target.closest('.manual-box, input, select, button')) {
      openItemFromRow(event, 'prices', state.priceRows);
      return;
    }
    const btn = event.target.closest('.save-override');
    if (!btn) return;
    const key = btn.getAttribute('data-key');
    const box = btn.closest('.manual-box');
    const input = box.querySelector('input');
    const currency = box.querySelector('select');
    try {
      setStatus(content.save_price, true);
      const data = await api('/api/price-override', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ key, amount: input.value, currency: currency.value }),
      });
      applyState(data);
      setStatus(content.status_idle || 'Ready', false);
    } catch (err) {
      setStatus(err.message, false);
    }
  });
  $('snap-filter').addEventListener('input', renderDiffTable);
  $('tab-list').addEventListener('click', (event) => {
    const refresh = event.target.closest('.tab-refresh');
    if (!refresh) return;
    event.preventDefault();
    event.stopPropagation();
    startRefresh({ tab: refresh.getAttribute('data-refresh-tab') || '' });
  });
  $('unpriced-table').addEventListener('click', async (event) => {
    const refresh = event.target.closest('.item-refresh');
    if (refresh) {
      event.preventDefault();
      event.stopPropagation();
      const row = (state.unpricedRows || [])[Number(refresh.getAttribute('data-refresh-item'))];
      if (row) startRefresh({ ids: refreshIdsFromRow(row) });
      return;
    }
    if (!event.target.closest('.manual-box, input, select, button')) {
      openItemFromRow(event, 'unpriced', state.unpricedRows);
      return;
    }
    const btn = event.target.closest('.save-manual');
    if (!btn) return;
    const key = btn.getAttribute('data-key');
    const box = btn.closest('.manual-box');
    const input = box.querySelector('input');
    const currency = box.querySelector('select');
    const row = (state.unpricedRows || []).find((item) => String(item.key) === String(key));
    const keys = row && row.combined && row.members && row.members.length
      ? row.members.map((member) => member.key || member.id).filter(Boolean)
      : [key];
    try {
      setStatus(content.save_price, true);
      let data = null;
      for (const memberKey of keys) {
        data = await api('/api/manual-price', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ key: memberKey, amount: input.value, currency: currency.value }),
        });
      }
      if (data) applyState(data);
      setStatus(content.status_idle || 'Ready', false);
    } catch (err) {
      setStatus(err.message, false);
    }
  });

  bindSort('stash-table', 'stash');
  bindSort('prices-table', 'prices');
  bindSort('unpriced-table', 'unpriced');
  bindSort('diff-table', 'snapshots');
  window.addEventListener('resize', () => {
    syncDefaultChartHeight();
    fitRateText();
    window.drawWealthChart($('wealth-chart'), state.wealth);
  });
  const chartFrame = $('chart-frame');
  const chartResize = $('chart-resize');
  if (chartFrame) {
    const redrawChart = () => {
      window.drawWealthChart($('wealth-chart'), state.wealth);
      if (window.refreshTutorial) window.refreshTutorial();
    };
    if (window.ResizeObserver) {
      new ResizeObserver(redrawChart).observe(chartFrame);
    }
  }
  if (chartFrame && chartResize) {
    chartResize.addEventListener('pointerdown', (event) => {
      event.preventDefault();
      chartResize.setPointerCapture(event.pointerId);
      const start = currentChartSize();
      const startX = event.clientX;
      const startY = event.clientY;
      const hero = document.querySelector('#view-stash .hero');
      const onMove = (moveEvent) => {
        const maxWidth = Math.min(2400, Math.max(240, window.innerWidth - 48));
        const maxHeight = Math.min(900, Math.max(72, Math.round(window.innerHeight * 0.7)));
        const width = Math.min(maxWidth, Math.max(240, start.width + moveEvent.clientX - startX));
        const height = Math.min(maxHeight, Math.max(72, start.height + moveEvent.clientY - startY));
        chartFrame.style.width = Math.round(width) + 'px';
        chartFrame.style.height = Math.round(height) + 'px';
        if (hero) hero.classList.add('chart-sized');
      };
      const onUp = () => {
        chartResize.removeEventListener('pointermove', onMove);
        chartResize.removeEventListener('pointerup', onUp);
        chartResize.removeEventListener('pointercancel', onUp);
        saveChartSize();
      };
      chartResize.addEventListener('pointermove', onMove);
      chartResize.addEventListener('pointerup', onUp);
      chartResize.addEventListener('pointercancel', onUp);
    });
  }
  const rateFrame = $('rate-frame');
  const rateResize = $('rate-resize');
  if (rateFrame && window.ResizeObserver) {
    new ResizeObserver(() => fitRateText()).observe(rateFrame);
  }
  if (rateFrame && rateResize) {
    rateResize.addEventListener('pointerdown', (event) => {
      event.preventDefault();
      rateResize.setPointerCapture(event.pointerId);
      const start = currentRateSize();
      const startX = event.clientX;
      const startY = event.clientY;
      const onMove = (moveEvent) => {
        const maxWidth = Math.min(900, Math.max(280, window.innerWidth - 48));
        const maxHeight = Math.min(700, Math.max(200, Math.round(window.innerHeight * 0.7)));
        const width = Math.min(maxWidth, Math.max(280, start.width + moveEvent.clientX - startX));
        const height = Math.min(maxHeight, Math.max(200, start.height + moveEvent.clientY - startY));
        state.rateWidth = Math.round(width);
        state.rateHeight = Math.round(height);
        rateFrame.style.width = state.rateWidth + 'px';
        rateFrame.style.height = state.rateHeight + 'px';
        rateFrame.classList.add('rate-sized');
        fitRateText();
        syncDefaultChartHeight();
      };
      const onUp = () => {
        rateResize.removeEventListener('pointermove', onMove);
        rateResize.removeEventListener('pointerup', onUp);
        rateResize.removeEventListener('pointercancel', onUp);
        saveRateSize();
      };
      rateResize.addEventListener('pointermove', onMove);
      rateResize.addEventListener('pointerup', onUp);
      rateResize.addEventListener('pointercancel', onUp);
    });
  }
  window.showAppView = showView;
  setInterval(() => {
    renderLastUpdate();
    renderSnapshotLists();
    refreshOpenPagePrices();
  }, 30000);
  function renderIgnoreSettings() {
    const catalog = state.ignoreFilters || { categories: [], filters: [] };
    const category = $('ignore-category');
    const pick = $('ignore-filter-pick');
    if (category && (!category.dataset.ready || !category.options.length)) {
      category.innerHTML = '';
      (catalog.categories || []).forEach((row) => {
        const option = document.createElement('option');
        option.value = row.id || 'any';
        option.textContent = row.text || row.id;
        category.appendChild(option);
      });
      category.dataset.ready = '1';
    }
    if (pick && (!pick.dataset.ready || !pick.options.length)) {
      pick.innerHTML = '';
      (catalog.filters || []).forEach((row) => {
        const option = document.createElement('option');
        option.value = row.id;
        option.textContent = row.label || row.id;
        pick.appendChild(option);
      });
      pick.dataset.ready = '1';
    }
    const list = $('ignore-rule-list');
    const empty = $('ignore-empty');
    if (list) {
      list.innerHTML = '';
      (state.ignoreRules || []).forEach((rule) => {
        const li = document.createElement('li');
        li.innerHTML = `<span>${escapeHtml(ignoreRuleSummary(rule))}</span><button type="button" class="btn" data-ignore-remove="${escapeHtml(rule.id)}">${escapeHtml(content.ignore_remove || 'Remove')}</button>`;
        list.appendChild(li);
      });
    }
    if (empty) empty.classList.toggle('hidden', (state.ignoreRules || []).length > 0);
    renderIgnoreDraft();
  }

  function renderIgnoreDraft() {
    const rows = $('ignore-filter-rows');
    if (!rows) return;
    rows.innerHTML = '';
    (state.ignoreDraftFilters || []).forEach((draft) => {
      const spec = ignoreFilterSpec(draft.id);
      if (!spec) return;
      const row = document.createElement('div');
      row.className = 'ignore-filter-row';
      row.innerHTML = `<label><span>${escapeHtml(spec.label || spec.id)}</span>${ignoreFilterInput(spec, draft)}</label><button type="button" class="btn" data-ignore-filter-remove="${escapeHtml(spec.id)}">${escapeHtml(content.ignore_remove || 'Remove')}</button>`;
      rows.appendChild(row);
    });
  }

  function ignoreFilterSpec(filterId) {
    return ((state.ignoreFilters || {}).filters || []).find((row) => row.id === filterId);
  }

  function defaultIgnoreFilterValue(filterId) {
    const spec = ignoreFilterSpec(filterId) || {};
    if (spec.kind === 'minmax') return { min: '', max: '' };
    if (spec.kind === 'option') return ((spec.options || [])[0] || {}).id || '';
    return '';
  }

  function ignoreFilterInput(spec, draft) {
    if (spec.kind === 'minmax') {
      const value = draft.value || {};
      return `<div class="ignore-minmax"><input data-ignore-filter="${escapeHtml(spec.id)}" data-bound="min" type="number" step="0.1" placeholder="${escapeHtml(content.ignore_min || 'Min')}" value="${escapeHtml(value.min ?? '')}"><input data-ignore-filter="${escapeHtml(spec.id)}" data-bound="max" type="number" step="0.1" placeholder="${escapeHtml(content.ignore_max || 'Max')}" value="${escapeHtml(value.max ?? '')}"></div>`;
    }
    if (spec.kind === 'option') {
      const options = (spec.options || []).map((option) => `<option value="${escapeHtml(option.id)}"${option.id === draft.value ? ' selected' : ''}>${escapeHtml(option.text || option.id)}</option>`).join('');
      return `<select data-ignore-filter="${escapeHtml(spec.id)}">${options}</select>`;
    }
    return `<input data-ignore-filter="${escapeHtml(spec.id)}" type="text" value="${escapeHtml(draft.value || '')}">`;
  }

  function readIgnoreDraftInputs() {
    const rows = $('ignore-filter-rows');
    if (!rows) return;
    state.ignoreDraftFilters.forEach((draft) => {
      const spec = ignoreFilterSpec(draft.id) || {};
      if (spec.kind === 'minmax') {
        const min = rows.querySelector(`[data-ignore-filter="${draft.id}"][data-bound="min"]`);
        const max = rows.querySelector(`[data-ignore-filter="${draft.id}"][data-bound="max"]`);
        draft.value = { min: min ? min.value : '', max: max ? max.value : '' };
      } else {
        const input = rows.querySelector(`[data-ignore-filter="${draft.id}"]`);
        draft.value = input ? input.value : '';
      }
    });
  }

  function currentIgnoreDraft() {
    readIgnoreDraftInputs();
    const category = ($('ignore-category') && $('ignore-category').value) || 'any';
    const filters = {};
    (state.ignoreDraftFilters || []).forEach((draft) => {
      const spec = ignoreFilterSpec(draft.id) || {};
      if (spec.kind === 'minmax') {
        const value = {};
        if (draft.value && draft.value.min !== '') value.min = Number(draft.value.min);
        if (draft.value && draft.value.max !== '') value.max = Number(draft.value.max);
        if (value.min != null || value.max != null) filters[draft.id] = value;
      } else if (String(draft.value || '').trim()) {
        filters[draft.id] = String(draft.value).trim();
      }
    });
    if (category === 'any' && !Object.keys(filters).length) return null;
    return {
      id: 'ign-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 8),
      category,
      filters,
    };
  }

  function ignoreRuleSummary(rule) {
    const catalog = state.ignoreFilters || {};
    const category = ((catalog.categories || []).find((row) => row.id === (rule.category || 'any')) || {}).text || rule.category || 'Any';
    const parts = [category];
    Object.keys(rule.filters || {}).forEach((key) => {
      const spec = ignoreFilterSpec(key) || { label: key };
      const value = rule.filters[key];
      let text = value;
      if (value && typeof value === 'object') {
        if (value.min != null && value.max != null) text = `${value.min}-${value.max}`;
        else if (value.min != null) text = `${value.min}+`;
        else text = `up to ${value.max}`;
      } else if (spec.options) {
        const option = spec.options.find((row) => row.id === value);
        if (option) text = option.text;
      }
      parts.push(`${spec.label || key}: ${text}`);
    });
    return parts.join(' · ');
  }

  async function saveIgnoreRules(rules) {
    try {
      setStatus(content.ignore_title || 'Ignore listings', true);
      const data = await api('/api/ignore-rules', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ignore_rules: rules }),
      });
      state.ignoreDraftFilters = [];
      applyState(data);
      setStatus(content.status_idle || 'Ready', false);
    } catch (err) {
      setStatus(err.message, false);
    }
  }

  async function boot() {
    try {
      state.cache = await loadBrowserCache();
      if (!state.cache.client_id) {
        state.cache.client_id = newClientId();
        await saveBrowserCache(state.cache);
      }
      const payload = await api('/api/state', { method: 'POST' });
      applyState(payload);
    } catch (err) {
      setStatus(err.message, false);
    }
    try {
      const job = await api('/api/scan-status');
      if (job.running) {
        showScanStatus(job);
        pollScan().catch((err) => setStatus(err.message, false));
      } else if (job.error || job.stopped) {
        showScanStatus(job);
        if (job.result) applyState(job.result);
      }
    } catch (err) {
      /* Keep the loaded page if scan status is unavailable. */
    }
  }
  if ($('item-popup-backdrop')) $('item-popup-backdrop').addEventListener('click', closeItemPopup);
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && $('item-popup-root') && !$('item-popup-root').classList.contains('hidden')) {
      closeItemPopup();
    }
  });
  boot();
})();
