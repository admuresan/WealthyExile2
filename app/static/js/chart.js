/* Read ARCHITECTURE.md before making changes. */
(function (global) {
  const chartState = {
    root: null,
    points: [],
    bound: false,
  };

  function drawWealthChart(root, points) {
    if (!root) return;
    chartState.root = root;
    chartState.points = points || [];
    bindMatrixLeave(root);
    paintMatrix();
  }

  function bindMatrixLeave(root) {
    if (chartState.bound) return;
    chartState.bound = true;
    root.addEventListener('mouseleave', () => {
      clearCross();
      hideTooltip();
    });
  }

  function paintMatrix() {
    const root = chartState.root;
    if (!root) return;
    const points = chartState.points;
    hideTooltip();
    if (!points.length) {
      root.innerHTML = '<div class="matrix-empty">No snapshots yet</div>';
      return;
    }

    const computed = points.map((point) => Number(point.divine) || 0);
    const listed = points.map((point) => (
      point.theoretical_divine == null ? Number(point.divine) || 0 : Number(point.theoretical_divine) || 0
    ));
    const max = Math.max(...computed, ...listed, 0.01);
    const min = Math.min(...computed, ...listed, 0);
    const span = Math.max(max - min, 0.01);
    const headers = points.map((point, index) => (
      `<th title="${escapeHtml(fullStamp(point))}">${escapeHtml(shortStamp(point, index, points.length))}</th>`
    )).join('');
    const computedCells = computed.map((value, index) => matrixCell(value, min, span, 'computed', index)).join('');
    const listedCells = listed.map((value, index) => matrixCell(value, min, span, 'listed', index)).join('');

    root.innerHTML = `
      <table class="wealth-matrix-table">
        <thead>
          <tr>
            <th></th>
            ${headers}
          </tr>
        </thead>
        <tbody>
          <tr>
            <th class="computed">computed</th>
            ${computedCells}
          </tr>
          <tr>
            <th class="listed">listed sale</th>
            ${listedCells}
          </tr>
        </tbody>
      </table>`;

    root.querySelectorAll('td[data-index]').forEach((cell) => {
      cell.addEventListener('mouseenter', (event) => {
        highlightCross(cell);
        showTooltip(event, Number(cell.dataset.index));
      });
      cell.addEventListener('mousemove', (event) => showTooltip(event, Number(cell.dataset.index)));
    });
    fitMatrixText();
  }

  function fitMatrixText() {
    const root = chartState.root;
    const table = root && root.querySelector('.wealth-matrix-table');
    if (!root || !table) return;
    const rows = table.rows.length || 1;
    const cols = Math.max((table.rows[0] && table.rows[0].cells.length) || 1, 1);
    const cellH = root.clientHeight / rows;
    const cellW = Math.max(root.clientWidth - 78, 48) / Math.max(cols - 1, 1);
    const font = Math.max(12, Math.min(18, Math.min(cellH * 0.28, cellW * 0.24)));
    table.style.setProperty('--matrix-font', Math.round(font) + 'px');
  }

  function highlightCross(cell) {
    const root = chartState.root;
    const table = cell.closest('table');
    if (!root || !table) return;
    clearCross();
    const index = Number(cell.dataset.index);
    cell.parentElement.querySelectorAll('th, td').forEach((node) => node.classList.add('cross-row'));
    table.querySelectorAll('tr').forEach((row) => {
      const target = row.children[index + 1];
      if (target) target.classList.add('cross-col');
    });
    cell.classList.add('hover-cell');
  }

  function clearCross() {
    const root = chartState.root;
    if (!root) return;
    root.querySelectorAll('.cross-row, .cross-col, .hover-cell').forEach((node) => {
      node.classList.remove('cross-row', 'cross-col', 'hover-cell');
    });
  }

  function matrixCell(value, min, span, series, index) {
    const intensity = 0.18 + 0.54 * Math.max(0, Math.min(1, (value - min) / span));
    const color = series === 'listed'
      ? `rgba(143, 183, 214, ${intensity})`
      : `rgba(203, 176, 122, ${intensity})`;
    return `<td data-index="${index}" data-series="${series}" style="background:${color}">${escapeHtml(formatDivine(value))}</td>`;
  }

  function formatDivine(value) {
    const rounded = Math.round((Number(value) + Number.EPSILON) * 10) / 10;
    return Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(1);
  }

  function shortStamp(point, index, count) {
    const when = point && point.created_at ? new Date(point.created_at) : null;
    if (!when || Number.isNaN(when.getTime())) return String(index + 1);
    if (count > 6) {
      return when.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
    }
    return when.toLocaleString([], { month: 'numeric', day: 'numeric', hour: 'numeric', minute: '2-digit' });
  }

  function fullStamp(point) {
    const when = point && point.created_at ? new Date(point.created_at) : null;
    if (!when || Number.isNaN(when.getTime())) return '';
    const kind = point.kind === 'prices' ? 'Pricing update · ' : '';
    return kind + when.toLocaleString();
  }

  function showTooltip(event, index) {
    const tooltip = document.getElementById('chart-tooltip');
    const frame = document.getElementById('chart-frame');
    const point = chartState.points[index];
    if (!tooltip || !frame || !point) return;
    const computed = Number(point.divine) || 0;
    const listed = point.theoretical_divine == null ? computed : Number(point.theoretical_divine) || 0;
    const stamp = fullStamp(point);
    tooltip.innerHTML = (stamp ? '<div>' + escapeHtml(stamp) + '</div>' : '')
      + '<div class="computed">computed ' + formatDivine(computed) + '</div>'
      + '<div class="listed">listed sale ' + formatDivine(listed) + '</div>';
    tooltip.classList.remove('hidden');
    const frameRect = frame.getBoundingClientRect();
    let left = event.clientX - frameRect.left + 12;
    let top = event.clientY - frameRect.top + 12;
    const maxLeft = Math.max(frame.clientWidth - tooltip.offsetWidth - 8, 8);
    const maxTop = Math.max(frame.clientHeight - tooltip.offsetHeight - 8, 8);
    tooltip.style.left = Math.min(Math.max(left, 8), maxLeft) + 'px';
    tooltip.style.top = Math.min(Math.max(top, 8), maxTop) + 'px';
  }

  function hideTooltip() {
    const tooltip = document.getElementById('chart-tooltip');
    if (tooltip) tooltip.classList.add('hidden');
  }

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, (ch) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[ch]));
  }

  global.drawWealthChart = drawWealthChart;
})(window);
