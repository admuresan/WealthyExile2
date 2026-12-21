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
    selectedSnap: '',
    compareSnap: '',
    diffRows: [],
    displayCurrency: 'appropriate',
    chartWidth: null,
    chartHeight: null,
    rates: {},
    pricesRefreshedAt: null,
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
    document.querySelectorAll('.toolbar .btn, #save-settings, #clear-cache').forEach((btn) => {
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

  function currencyRates() {
    return state.rates || (state.matched && state.matched.rates) || {};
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
    const rate = Number(currencyRates()[currency]);
    if (!rate) return null;
    return divine * rate;
  }

  function fmtAmount(value, suffix) {
    if (value === null || value === undefined || Number.isNaN(Number(value))) return '—';
    const num = Number(value);
    const abs = Math.abs(num);
    const digits = abs >= 100 ? 1 : abs >= 1 ? 2 : abs >= 0.01 ? 3 : 4;
    return num.toFixed(digits) + suffix;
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
    if (currency === 'chaos') return content.chaos_short || 'c';
    if (currency === 'exalted') return content.exalted_short || 'ex';
    return content.divine_short || 'd';
  }

  function fmtListedPrice(row) {
    if (!row) return '—';
    if (row.listed_price) return escapeHtml(row.listed_price);
    if (row.listed_amount != null && row.listed_amount !== '' && row.listed_currency) {
      return escapeHtml(`${row.listed_amount} ${row.listed_currency}`);
    }
    return '—';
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
      ['exalted', content.exalted_short || 'ex'],
      ['chaos', content.chaos_short || 'c'],
      ['divine', content.divine_short || 'd'],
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

  function fmtDivinePerHour(value) {
    if (value === null || value === undefined || value === '') return '—';
    const num = Number(value);
    if (Number.isNaN(num)) return '—';
    const suffix = (content.divine_short || 'd') + '/hr';
    const text = fmtAmount(Math.abs(num), suffix);
    if (num < 0) return '-' + text;
    if (num > 0) return '+' + text;
    return text;
  }

  function deltaClass(value) {
    return Number(value) < 0 ? 'delta-down' : 'delta-up';
  }

  async function api(path, options) {
    const response = await fetch((window.WE2_ROOT || '') + path, options);
    const data = await response.json();
    if (!response.ok || data.ok === false) throw new Error(data.error || 'Request failed');
    return data;
  }

  function currentSettings() {
    return { account: $('account').value.trim(), league: $('league').value };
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
      fillLeagues(payload.leagues || [], payload.settings.league);
      $('account-chip').textContent = payload.settings.account || '';
      state.displayCurrency = payload.settings.display_currency || 'appropriate';
      if ($('display-currency')) $('display-currency').value = state.displayCurrency;
      applyChartSize(payload.settings);
    }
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
    updateConvertResult();
    renderTabs();
    renderStash();
    renderPriceSubtabs();
    renderPrices();
    renderUnpriced();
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
    const rates = currencyRates();
    const exalted = Number(rates.exalted);
    const chaos = Number(rates.chaos);
    const hasExalted = exalted > 0;
    const hasChaos = chaos > 0;
    const exaltedPerChaos = hasExalted && hasChaos ? exalted / chaos : null;
    const ex = content.exalted_short || 'ex';
    const c = content.chaos_short || 'c';
    const d = content.divine_short || 'd';
    const exaltedLabel = content.currency_exalted || 'Exalted';
    const chaosLabel = content.currency_chaos || 'Chaos';
    const divineLabel = content.currency_divine || 'Divine';
    el.innerHTML = `
      <span>${escapeHtml(content.rate_ref || 'Rates')}</span>
      <table>
        <thead>
          <tr>
            <th></th>
            <th>${escapeHtml(chaosLabel)}</th>
            <th>${escapeHtml(divineLabel)}</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <th>${escapeHtml(exaltedLabel)}</th>
            <td>${exaltedPerChaos == null ? '—' : fmtRate(exaltedPerChaos, ex)}</td>
            <td>${hasExalted ? fmtRate(exalted, ex) : '—'}</td>
          </tr>
          <tr>
            <th>${escapeHtml(chaosLabel)}</th>
            <td></td>
            <td>${hasChaos ? fmtRate(chaos, c) : '—'}</td>
          </tr>
        </tbody>
      </table>`;
  }

  function amountToDivine(amount, currency) {
    if (amount === null || amount === undefined || amount === '') return null;
    const value = Number(amount);
    if (Number.isNaN(value)) return null;
    if (currency === 'divine') return value;
    const rate = Number(currencyRates()[currency]);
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
      li.innerHTML = `<span><i class="tab-pill" style="background:${TAB_COLORS[index % TAB_COLORS.length]}">${escapeHtml((tab.name || '?').slice(0, 2))}</i> ${escapeHtml(tab.name)}</span><b>${fmtTotal(tab.total_divine)}</b>`;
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

  function tabFilterLabel(name, checked, key) {
    return `<label class="tab-check"><input type="checkbox" data-key="${escapeHtml(key)}" ${checked ? 'checked' : ''}><span>${escapeHtml(name)}</span></label>`;
  }

  function renderTabs() {
    syncTabSelection();
    const list = $('tab-list');
    list.innerHTML = '';
    const names = (state.matched.tabs || []).map((tab) => tab.name);
    const allChecked = names.length > 0 && names.every((name) => state.selectedTabs.has(name));
    const all = document.createElement('li');
    all.className = allChecked ? 'active' : '';
    all.innerHTML = `${tabFilterLabel(content.all_tabs || 'All tabs', allChecked, '__all__')}<b>${fmtTotal((state.matched.totals || {}).divine || 0)}</b>`;
    const allBox = all.querySelector('input');
    allBox.indeterminate = !allChecked && names.some((name) => state.selectedTabs.has(name));
    allBox.addEventListener('change', () => {
      state.selectedTabs = allBox.checked ? new Set(names) : new Set();
      renderTabs();
      renderStash();
    });
    all.addEventListener('click', (event) => {
      if (event.target.closest('input, label')) return;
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
      li.innerHTML = `${tabFilterLabel(tab.name, checked, tab.name)}<b>${fmtTotal(tab.total_divine)}</b>`;
      const box = li.querySelector('input');
      box.addEventListener('change', () => {
        if (box.checked) state.selectedTabs.add(tab.name);
        else state.selectedTabs.delete(tab.name);
        renderTabs();
        renderStash();
      });
      li.addEventListener('click', (event) => {
        if (event.target.closest('input, label')) return;
        box.checked = !box.checked;
        box.dispatchEvent(new Event('change'));
      });
      list.appendChild(li);
    });
  }

  function sortRows(rows, spec) {
    const copy = rows.slice();
    copy.sort((a, b) => {
      const av = a[spec.key];
      const bv = b[spec.key];
      if (av == null && bv == null) return 0;
      if (av == null) return 1;
      if (bv == null) return -1;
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
    const rows = sortRows(state.matched.priced || [], state.sort.stash).filter((row) => {
      if (!state.selectedTabs.has(row.tab)) return false;
      if (!meetsMinPrice(row.unit_divine, unitMin)) return false;
      if (!meetsMinPrice(row.total_divine, totalMin)) return false;
      return !filter || (row.display_name || '').toLowerCase().includes(filter) || (row.tab || '').toLowerCase().includes(filter);
    });
    const body = $('stash-table').querySelector('tbody');
    body.innerHTML = '';
    rows.forEach((row) => {
      const tr = document.createElement('tr');
      tr.innerHTML = `
        <td><div class="item-cell">${row.icon ? `<img src="${escapeHtml(row.icon)}" alt="">` : ''}<span>${escapeHtml(row.display_name)}</span></div></td>
        <td><span class="tab-pill" style="background:${tabColor(row.tab)}">${escapeHtml(row.tab || '')}</span></td>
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
    rows.forEach((row) => {
      const tr = document.createElement('tr');
      const overrideValue = row.override_amount == null ? '' : row.override_amount;
      tr.innerHTML = `
        <td><div class="item-cell">${row.icon ? `<img src="${escapeHtml(row.icon)}" alt="">` : ''}<span>${escapeHtml(row.name || '')}</span></div></td>
        <td>${escapeHtml(row.category_label || '')}</td>
        <td>${fmtTriple(row.scraped_divine, row)}</td>
        <td>
          <div class="manual-box">
            <input type="number" min="0" step="0.001" data-key="${escapeHtml(row.key)}" value="${escapeHtml(overrideValue)}" placeholder="${content.col_scraped || 'Scraped'}">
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
    const rows = sortRows(state.matched.unpriced || [], state.sort.unpriced)
      .filter((row) => !filter || (row.display_name || '').toLowerCase().includes(filter) || (row.tab || '').toLowerCase().includes(filter));
    const body = $('unpriced-table').querySelector('tbody');
    body.innerHTML = '';
    rows.forEach((row) => {
      const tr = document.createElement('tr');
      tr.innerHTML = `
        <td><div class="item-cell">${row.icon ? `<img src="${escapeHtml(row.icon)}" alt="">` : ''}<span>${escapeHtml(row.display_name)}</span></div></td>
        <td>${escapeHtml(row.tab || '')}</td>
        <td>${escapeHtml(row.rarity || '')}</td>
        <td>${fmtListedPrice(row)}</td>
        <td>
          <div class="manual-box">
            <input type="number" min="0" step="0.001" data-key="${escapeHtml(row.key)}" placeholder="0">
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
        const value = snap.delta == null ? fmtTotal(snap.divine) : fmtDelta(snap.delta);
        li.innerHTML = `<span title="${escapeHtml(fmtTime(snap.created_at))}">${escapeHtml(fmtAgo(snap.created_at))}</span><b class="${deltaClass(snap.delta)}">${value}</b>`;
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
      const data = await api(`/api/snapshots/diff?earlier=${encodeURIComponent(state.compareSnap)}&later=${encodeURIComponent(state.selectedSnap)}`);
      renderDiff(data.diff);
    } catch (err) {
      setStatus(err.message, false);
    }
  }

  function clearDiff() {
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
      li.innerHTML = `<span>${escapeHtml(tab.name)}</span><b class="${deltaClass(tab.delta)}">${fmtDelta(tab.delta)}</b>`;
      breakdown.appendChild(li);
    });
    state.diffRows = diff.rows || [];
    renderDiffTable();
    if (window.refreshTutorial) window.refreshTutorial();
  }

  function renderDiffTable() {
    const filter = ($('snap-filter').value || '').toLowerCase();
    const body = $('diff-table').querySelector('tbody');
    body.innerHTML = '';
    const rows = sortRows(state.diffRows.filter((row) => {
      const qty = Number(row.quantity_delta) || 0;
      if (!qty) return false;
      return !filter || (row.display_name || '').toLowerCase().includes(filter);
    }), state.sort.snapshots);
    rows.forEach((row) => {
      const tr = document.createElement('tr');
      const qty = Number(row.quantity_delta) || 0;
      const lost = qty < 0;
      const label = lost ? (content.lost || 'Lost') : (content.gained || 'Gained');
      tr.innerHTML = `
        <td>${escapeHtml(row.display_name || '')}</td>
        <td class="${deltaClass(qty)}">${escapeHtml(label)}</td>
        <td class="${deltaClass(qty)}">${(qty > 0 ? '+' : '') + qty}</td>
        <td>${fmtTriple(row.price, row)}</td>
        <td class="${deltaClass(row.change_divine)}">${fmtDelta(row.change_divine)}</td>`;
      body.appendChild(tr);
    });
    if (!rows.length) {
      const tr = document.createElement('tr');
      const message = (!state.compareSnap || state.selectedSnap === state.compareSnap)
        ? (content.empty_snapshot_first || 'This is the first snapshot, so there is no previous snapshot to compare.')
        : (content.empty_snapshot_diff || 'No items were lost or gained between these snapshots.');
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
      const payload = await api('/api/state');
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
  $('stash-filter').addEventListener('input', renderStash);
  ['min-unit-price', 'min-unit-currency', 'min-total-price', 'min-total-currency'].forEach((id) => {
    $(id).addEventListener('input', renderStash);
    $(id).addEventListener('change', renderStash);
  });
  $('prices-filter').addEventListener('input', renderPrices);
  $('unpriced-filter').addEventListener('input', renderUnpriced);
  $('prices-table').addEventListener('click', async (event) => {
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
  $('unpriced-table').addEventListener('click', async (event) => {
    const btn = event.target.closest('.save-manual');
    if (!btn) return;
    const key = btn.getAttribute('data-key');
    const box = btn.closest('.manual-box');
    const input = box.querySelector('input');
    const currency = box.querySelector('select');
    try {
      setStatus(content.save_price, true);
      const data = await api('/api/manual-price', {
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

  bindSort('stash-table', 'stash');
  bindSort('prices-table', 'prices');
  bindSort('unpriced-table', 'unpriced');
  bindSort('diff-table', 'snapshots');
  window.addEventListener('resize', () => window.drawWealthChart($('wealth-chart'), state.wealth));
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
  window.showAppView = showView;
  setInterval(() => {
    renderLastUpdate();
    renderSnapshotLists();
    refreshOpenPagePrices();
  }, 30000);
  api('/api/state').then(applyState).catch((err) => setStatus(err.message, false));
  api('/api/scan-status').then((job) => {
    if (job.running) {
      showScanStatus(job);
      pollScan().catch((err) => setStatus(err.message, false));
    } else if (job.error || job.stopped) {
      showScanStatus(job);
      if (job.result) applyState(job.result);
    }
  }).catch(() => {});
})();
