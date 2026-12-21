/* Read ARCHITECTURE.md before making changes. */
(function (global) {
  const chartState = {
    canvas: null,
    allPoints: [],
    points: [],
    hoverIndex: -1,
    layout: null,
    bound: false,
    rangeBound: false,
    startIndex: 0,
    endIndex: 0,
    allSelected: true,
    startId: null,
    endId: null,
    drag: null,
  };

  function drawWealthChart(canvas, points) {
    if (!canvas) return;
    chartState.canvas = canvas;
    chartState.allPoints = points || [];
    syncRangeSelection();
    chartState.points = selectedPoints();
    bindChartHover(canvas);
    bindRangeSelector();
    paintRange();
    paintChart();
  }

  function syncRangeSelection() {
    const points = chartState.allPoints;
    if (!points.length) {
      chartState.startIndex = 0;
      chartState.endIndex = 0;
      chartState.startId = null;
      chartState.endId = null;
      chartState.allSelected = true;
      return;
    }
    if (chartState.allSelected || chartState.startId == null || chartState.endId == null) {
      setRangeIndexes(0, points.length - 1, true);
      return;
    }
    const startIndex = indexForId(chartState.startId);
    const endIndex = indexForId(chartState.endId);
    if (startIndex < 0 || endIndex < 0) {
      setRangeIndexes(0, points.length - 1, true);
      return;
    }
    setRangeIndexes(Math.min(startIndex, endIndex), Math.max(startIndex, endIndex), false);
  }

  function indexForId(id) {
    return chartState.allPoints.findIndex((point) => point && point.id === id);
  }

  function setRangeIndexes(startIndex, endIndex, allSelected) {
    const last = Math.max(chartState.allPoints.length - 1, 0);
    const start = Math.max(0, Math.min(startIndex, last));
    const end = Math.max(start, Math.min(endIndex, last));
    chartState.startIndex = start;
    chartState.endIndex = end;
    chartState.startId = chartState.allPoints[start] ? chartState.allPoints[start].id : null;
    chartState.endId = chartState.allPoints[end] ? chartState.allPoints[end].id : null;
    chartState.allSelected = allSelected || (start === 0 && end === last);
  }

  function selectedPoints() {
    if (!chartState.allPoints.length) return [];
    return chartState.allPoints.slice(chartState.startIndex, chartState.endIndex + 1);
  }

  function paintChart() {
    const canvas = chartState.canvas;
    if (!canvas || typeof canvas.getContext !== 'function') return;
    const ctx = canvas.getContext('2d');
    const width = canvas.clientWidth || 800;
    const height = canvas.clientHeight || 96;
    canvas.width = width * window.devicePixelRatio;
    canvas.height = height * window.devicePixelRatio;
    ctx.setTransform(window.devicePixelRatio, 0, 0, window.devicePixelRatio, 0, 0);
    ctx.clearRect(0, 0, width, height);
    ctx.fillStyle = '#1c1c1c';
    ctx.fillRect(0, 0, width, height);

    const pad = { l: 46, r: 10, t: 8, b: 18 };
    const plotW = width - pad.l - pad.r;
    const plotH = height - pad.t - pad.b;
    const points = chartState.points;

    if (!points || !points.length) {
      chartState.layout = null;
      hideTooltip();
      ctx.fillStyle = '#9b9b9b';
      ctx.font = '12px Segoe UI';
      ctx.fillText('No snapshots yet', pad.l + 8, pad.t + 16);
      return;
    }

    const computed = points.map((p) => Number(p.divine) || 0);
    const theoretical = points.map((p) => (
      p.theoretical_divine == null ? Number(p.divine) || 0 : Number(p.theoretical_divine) || 0
    ));
    const values = computed.concat(theoretical);
    const max = Math.max(...values, 0.01);
    const min = Math.min(0, ...values);
    const span = Math.max(max - min, 0.01);
    chartState.layout = { pad, plotW, plotH, min, span, computed, theoretical, width, height };

    ctx.strokeStyle = '#333';
    ctx.beginPath();
    ctx.moveTo(pad.l, pad.t);
    ctx.lineTo(pad.l, pad.t + plotH);
    ctx.lineTo(pad.l + plotW, pad.t + plotH);
    ctx.stroke();

    drawSeries(ctx, points, computed, pad, plotW, plotH, min, span, '#cbb07a', false);
    drawSeries(ctx, points, theoretical, pad, plotW, plotH, min, span, '#8fb7d6', true);

    if (chartState.hoverIndex >= 0 && chartState.hoverIndex < points.length) {
      drawHover(ctx, chartState.hoverIndex, pad, plotW, plotH, min, span, computed, theoretical, points.length);
    }

    ctx.fillStyle = '#9b9b9b';
    ctx.font = '11px Segoe UI';
    ctx.fillText(formatDivine(max) + 'D', 6, pad.t + 9);
    ctx.fillText(formatDivine(min) + 'D', 6, pad.t + plotH);
    ctx.fillStyle = '#cbb07a';
    ctx.fillText('computed', pad.l + 4, pad.t + 10);
    ctx.fillStyle = '#8fb7d6';
    ctx.fillText('listed sale', pad.l + 68, pad.t + 10);
    const first = points[0].created_at ? new Date(points[0].created_at) : null;
    const last = points[points.length - 1].created_at ? new Date(points[points.length - 1].created_at) : null;
    if (first && !Number.isNaN(first.getTime())) ctx.fillText(first.toLocaleDateString(), pad.l, height - 5);
    if (last && !Number.isNaN(last.getTime())) ctx.fillText(last.toLocaleDateString(), pad.l + plotW - 70, height - 5);
  }

  function drawSeries(ctx, points, values, pad, plotW, plotH, min, span, color, dotted) {
    ctx.beginPath();
    if (points.length === 1) {
      const y = pad.t + plotH - ((values[0] - min) / span) * plotH;
      ctx.moveTo(pad.l, y);
      ctx.lineTo(pad.l + plotW, y);
    } else {
      values.forEach((value, index) => {
        const x = pad.l + (index / (points.length - 1)) * plotW;
        const y = pad.t + plotH - ((value - min) / span) * plotH;
        if (index === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
    }
    ctx.strokeStyle = color;
    ctx.lineWidth = 2;
    ctx.setLineDash(dotted ? [5, 4] : []);
    ctx.stroke();
    ctx.setLineDash([]);
    if (!dotted && points.length > 1) {
      ctx.lineTo(pad.l + plotW, pad.t + plotH);
      ctx.lineTo(pad.l, pad.t + plotH);
      ctx.closePath();
      ctx.fillStyle = 'rgba(203, 176, 122, 0.12)';
      ctx.fill();
    }
  }

  function pointX(index, count, pad, plotW) {
    if (count <= 1) return pad.l + plotW / 2;
    return pad.l + (index / (count - 1)) * plotW;
  }

  function pointY(value, pad, plotH, min, span) {
    return pad.t + plotH - ((value - min) / span) * plotH;
  }

  function drawHover(ctx, index, pad, plotW, plotH, min, span, computed, theoretical, count) {
    const x = pointX(index, count, pad, plotW);
    ctx.strokeStyle = '#666';
    ctx.setLineDash([3, 3]);
    ctx.beginPath();
    ctx.moveTo(x, pad.t);
    ctx.lineTo(x, pad.t + plotH);
    ctx.stroke();
    ctx.setLineDash([]);
    [[computed[index], '#cbb07a'], [theoretical[index], '#8fb7d6']].forEach(([value, color]) => {
      ctx.beginPath();
      ctx.fillStyle = color;
      ctx.arc(x, pointY(value, pad, plotH, min, span), 3.5, 0, Math.PI * 2);
      ctx.fill();
    });
  }

  function bindChartHover(canvas) {
    if (chartState.bound) return;
    chartState.bound = true;
    canvas.addEventListener('mousemove', onChartMove);
    canvas.addEventListener('mouseleave', onChartLeave);
  }

  function onChartMove(event) {
    const canvas = chartState.canvas;
    const layout = chartState.layout;
    const points = chartState.points;
    if (!canvas || !layout || !points.length) return;
    const rect = canvas.getBoundingClientRect();
    const x = event.clientX - rect.left;
    let nearest = 0;
    let best = Infinity;
    points.forEach((_, index) => {
      const px = pointX(index, points.length, layout.pad, layout.plotW);
      const dist = Math.abs(px - x);
      if (dist < best) {
        best = dist;
        nearest = index;
      }
    });
    chartState.hoverIndex = nearest;
    paintChart();
    showTooltip(event, nearest);
  }

  function onChartLeave() {
    chartState.hoverIndex = -1;
    hideTooltip();
    paintChart();
  }

  function bindRangeSelector() {
    if (chartState.rangeBound) return;
    const track = document.getElementById('chart-range-track');
    const startHandle = document.getElementById('chart-range-start');
    const endHandle = document.getElementById('chart-range-end');
    if (!track || !startHandle || !endHandle) return;
    chartState.rangeBound = true;
    startHandle.addEventListener('pointerdown', (event) => startRangeDrag(event, 'start'));
    endHandle.addEventListener('pointerdown', (event) => startRangeDrag(event, 'end'));
    track.addEventListener('pointerdown', (event) => {
      if (event.target === startHandle || event.target === endHandle) return;
      const index = indexFromClientX(event.clientX);
      const startDist = Math.abs(index - chartState.startIndex);
      const endDist = Math.abs(index - chartState.endIndex);
      startRangeDrag(event, startDist <= endDist ? 'start' : 'end');
    });
    startHandle.addEventListener('keydown', (event) => nudgeRange(event, 'start'));
    endHandle.addEventListener('keydown', (event) => nudgeRange(event, 'end'));
    window.addEventListener('pointermove', onRangeDrag);
    window.addEventListener('pointerup', stopRangeDrag);
    window.addEventListener('pointercancel', stopRangeDrag);
  }

  function startRangeDrag(event, which) {
    if (!chartState.allPoints.length) return;
    event.preventDefault();
    chartState.drag = which;
    if (event.currentTarget && event.currentTarget.setPointerCapture) {
      event.currentTarget.setPointerCapture(event.pointerId);
    }
    applyRangeIndex(which, indexFromClientX(event.clientX));
  }

  function onRangeDrag(event) {
    if (!chartState.drag) return;
    applyRangeIndex(chartState.drag, indexFromClientX(event.clientX));
  }

  function stopRangeDrag() {
    chartState.drag = null;
  }

  function nudgeRange(event, which) {
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
    event.preventDefault();
    const delta = event.key === 'ArrowLeft' ? -1 : 1;
    const current = which === 'start' ? chartState.startIndex : chartState.endIndex;
    applyRangeIndex(which, current + delta);
  }

  function applyRangeIndex(which, index) {
    const last = chartState.allPoints.length - 1;
    if (last < 0) return;
    let start = chartState.startIndex;
    let end = chartState.endIndex;
    if (which === 'start') start = Math.max(0, Math.min(index, end));
    else end = Math.min(last, Math.max(index, start));
    setRangeIndexes(start, end, start === 0 && end === last);
    chartState.points = selectedPoints();
    chartState.hoverIndex = -1;
    hideTooltip();
    paintRange();
    paintChart();
  }

  function indexFromClientX(clientX) {
    const track = document.getElementById('chart-range-track');
    const count = chartState.allPoints.length;
    if (!track || count <= 1) return 0;
    const rect = track.getBoundingClientRect();
    const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / Math.max(rect.width, 1)));
    return Math.round(ratio * (count - 1));
  }

  function rangeX(index, count, width) {
    if (count <= 1) return width / 2;
    return (index / (count - 1)) * width;
  }

  function paintRange() {
    const preview = document.getElementById('chart-range-preview');
    const windowEl = document.getElementById('chart-range-window');
    const startHandle = document.getElementById('chart-range-start');
    const endHandle = document.getElementById('chart-range-end');
    const range = document.getElementById('chart-range');
    if (!preview || !windowEl || !startHandle || !endHandle) return;
    const points = chartState.allPoints;
    const width = preview.clientWidth || 200;
    const height = preview.clientHeight || 24;
    preview.width = width * window.devicePixelRatio;
    preview.height = height * window.devicePixelRatio;
    const ctx = preview.getContext('2d');
    ctx.setTransform(window.devicePixelRatio, 0, 0, window.devicePixelRatio, 0, 0);
    ctx.clearRect(0, 0, width, height);
    ctx.fillStyle = '#141414';
    ctx.fillRect(0, 0, width, height);

    if (!points.length) {
      if (range) range.classList.add('hidden');
      return;
    }
    if (range) range.classList.remove('hidden');

    const values = points.map((point) => Number(point.divine) || 0);
    const max = Math.max(...values, 0.01);
    const min = Math.min(0, ...values);
    const span = Math.max(max - min, 0.01);
    ctx.beginPath();
    values.forEach((value, index) => {
      const x = rangeX(index, points.length, width);
      const y = height - 3 - ((value - min) / span) * (height - 6);
      if (index === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.strokeStyle = '#8a7a52';
    ctx.lineWidth = 1.5;
    ctx.stroke();

    const startX = rangeX(chartState.startIndex, points.length, width);
    const endX = rangeX(chartState.endIndex, points.length, width);
    windowEl.style.left = startX + 'px';
    windowEl.style.width = Math.max(endX - startX, 2) + 'px';
    startHandle.style.left = startX + 'px';
    endHandle.style.left = endX + 'px';
    startHandle.disabled = points.length < 2;
    endHandle.disabled = points.length < 2;
  }

  function formatDivine(value) {
    const rounded = Math.round((Number(value) + Number.EPSILON) * 10) / 10;
    return Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(1);
  }

  function showTooltip(event, index) {
    const tooltip = document.getElementById('chart-tooltip');
    const frame = document.getElementById('chart-frame');
    const layout = chartState.layout;
    const point = chartState.points[index];
    if (!tooltip || !frame || !layout || !point) return;
    const computed = layout.computed[index];
    const listed = layout.theoretical[index];
    const when = point.created_at ? new Date(point.created_at) : null;
    const stamp = when && !Number.isNaN(when.getTime()) ? when.toLocaleString() : '';
    const kind = point.kind === 'prices' ? 'Pricing update · ' : '';
    tooltip.innerHTML = (stamp ? '<div>' + kind + stamp + '</div>' : '')
      + '<div class="computed">computed ' + formatDivine(computed) + 'D</div>'
      + '<div class="listed">listed sale ' + formatDivine(listed) + 'D</div>';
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

  global.drawWealthChart = drawWealthChart;
})(window);
