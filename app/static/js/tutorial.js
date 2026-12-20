/* Read ARCHITECTURE.md before making changes. */
(function () {
  const content = window.WE2_CONTENT || {};
  const steps = content.tutorial_steps || [];
  const state = {
    active: false,
    index: 0,
    refreshing: false,
  };

  const $ = (id) => document.getElementById(id);

  function currentStep() {
    return steps[state.index] || null;
  }

  function targetElement(step) {
    if (!step || !step.target) return null;
    return document.querySelector(step.target);
  }

  function currentView() {
    const active = document.querySelector('.view.active');
    return active ? active.id.replace(/^view-/, '') : 'stash';
  }

  function ensureView(step) {
    if (!step || !step.view || currentView() === step.view) return;
    if (typeof window.showAppView === 'function') window.showAppView(step.view);
  }

  function captureFocus() {
    const active = document.activeElement;
    if (!active || active === document.body) return null;
    const card = $('tutorial-card');
    const target = targetElement(currentStep());
    if (card && card.contains(active)) {
      return { kind: 'card', id: active.id || '' };
    }
    if (target && target.contains(active)) {
      return {
        kind: 'target',
        id: active.id || '',
        key: active.getAttribute('data-key') || '',
        tag: active.tagName,
      };
    }
    return null;
  }

  function restoreFocus(saved) {
    if (!saved) {
      $('tutorial-next').focus();
      return;
    }
    if (saved.kind === 'card') {
      const node = saved.id ? $(saved.id) : $('tutorial-next');
      if (node) node.focus();
      return;
    }
    const target = targetElement(currentStep());
    if (!target) {
      $('tutorial-next').focus();
      return;
    }
    let node = null;
    if (saved.id) node = document.getElementById(saved.id);
    if (!node && saved.key) {
      node = target.querySelector(`${saved.tag.toLowerCase()}[data-key="${CSS.escape(saved.key)}"]`);
    }
    if (node && target.contains(node)) node.focus();
    else $('tutorial-next').focus();
  }

  function setShade(name, styles) {
    const shade = document.querySelector(`.tutorial-shade[data-shade="${name}"]`);
    if (!shade) return;
    Object.assign(shade.style, styles);
  }

  function placeCard(hole) {
    const card = $('tutorial-card');
    const margin = 12;
    const width = card.offsetWidth || 360;
    const height = card.offsetHeight || 220;
    const coversMost = hole.width > window.innerWidth * 0.72 && hole.height > window.innerHeight * 0.45;
    let left = coversMost ? window.innerWidth - width - margin : hole.left;
    let top = coversMost ? window.innerHeight - height - margin : hole.bottom + margin;
    if (!coversMost && top + height > window.innerHeight - margin) top = hole.top - height - margin;
    if (top < margin) top = margin;
    if (left + width > window.innerWidth - margin) left = window.innerWidth - width - margin;
    if (left < margin) left = margin;
    if (top + height > window.innerHeight - margin) top = Math.max(margin, window.innerHeight - height - margin);
    card.style.left = `${Math.round(left)}px`;
    card.style.top = `${Math.round(top)}px`;
  }

  function layout() {
    const step = currentStep();
    const target = targetElement(step);
    const pad = 6;
    let hole = {
      top: 12,
      left: 12,
      right: 12,
      bottom: 12,
      width: 0,
      height: 0,
    };
    if (target) {
      target.scrollIntoView({ block: 'nearest', inline: 'nearest' });
      const rect = target.getBoundingClientRect();
      hole = {
        top: Math.max(0, rect.top - pad),
        left: Math.max(0, rect.left - pad),
        right: Math.min(window.innerWidth, rect.right + pad),
        bottom: Math.min(window.innerHeight, rect.bottom + pad),
      };
      hole.width = Math.max(0, hole.right - hole.left);
      hole.height = Math.max(0, hole.bottom - hole.top);
    }
    setShade('top', { top: '0px', left: '0px', width: '100%', height: `${hole.top}px` });
    setShade('left', { top: `${hole.top}px`, left: '0px', width: `${hole.left}px`, height: `${hole.height}px` });
    setShade('right', { top: `${hole.top}px`, left: `${hole.right}px`, width: `${Math.max(0, window.innerWidth - hole.right)}px`, height: `${hole.height}px` });
    setShade('bottom', { top: `${hole.bottom}px`, left: '0px', width: '100%', height: `${Math.max(0, window.innerHeight - hole.bottom)}px` });
    const ring = $('tutorial-ring');
    ring.style.top = `${hole.top}px`;
    ring.style.left = `${hole.left}px`;
    ring.style.width = `${hole.width}px`;
    ring.style.height = `${hole.height}px`;
    ring.style.display = target ? 'block' : 'none';
    placeCard(hole);
  }

  function renderStep(keepFocus) {
    const step = currentStep();
    if (!step) return;
    const saved = keepFocus ? captureFocus() : null;
    state.refreshing = true;
    ensureView(step);
    $('tutorial-progress').textContent = `${content.tutorial_step || 'Step'} ${state.index + 1} ${content.tutorial_of || 'of'} ${steps.length}`;
    $('tutorial-title').textContent = step.title || '';
    $('tutorial-what').textContent = `What: ${step.what || ''}`;
    $('tutorial-how').textContent = `How: ${step.how || ''}`;
    $('tutorial-when').textContent = `When: ${step.when || ''}`;
    $('tutorial-next').textContent = state.index === steps.length - 1
      ? (content.tutorial_done || 'Done')
      : (content.tutorial_next || 'Next');
    $('tutorial-back').disabled = state.index === 0;
    try {
      layout();
      restoreFocus(saved);
    } finally {
      state.refreshing = false;
    }
  }

  function startTutorial() {
    if (!steps.length) return;
    state.active = true;
    state.index = 0;
    $('tutorial-root').classList.remove('hidden');
    document.body.classList.add('tutorial-active');
    renderStep(false);
  }

  function endTutorial() {
    state.active = false;
    $('tutorial-root').classList.add('hidden');
    document.body.classList.remove('tutorial-active');
    $('help-btn').focus();
  }

  function nextStep() {
    if (!state.active) return;
    if (state.index >= steps.length - 1) {
      endTutorial();
      return;
    }
    state.index += 1;
    renderStep(false);
  }

  function backStep() {
    if (!state.active || state.index <= 0) return;
    state.index -= 1;
    renderStep(false);
  }

  function refreshTutorial() {
    if (!state.active || state.refreshing) return;
    renderStep(true);
  }

  $('tutorial-next').addEventListener('click', nextStep);
  $('tutorial-back').addEventListener('click', backStep);
  $('tutorial-end').addEventListener('click', endTutorial);
  window.addEventListener('resize', refreshTutorial);
  window.addEventListener('scroll', refreshTutorial, true);
  document.addEventListener('keydown', (event) => {
    if (!state.active) return;
    if (event.key === 'Escape') {
      event.preventDefault();
      endTutorial();
    }
  });

  window.refreshTutorial = refreshTutorial;
  window.startTutorial = startTutorial;
  window.endTutorial = endTutorial;
})();
