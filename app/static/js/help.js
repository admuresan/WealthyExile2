/* Read ARCHITECTURE.md before making changes. */
(function () {
  const $ = (id) => document.getElementById(id);
  const menu = $('help-menu');
  const helpBtn = $('help-btn');
  const readmeRoot = $('readme-root');
  const readmeBody = $('readme-body');
  let readmeLoaded = false;

  function menuOpen() {
    return menu && !menu.classList.contains('hidden');
  }

  function setMenu(open) {
    if (!menu || !helpBtn) return;
    menu.classList.toggle('hidden', !open);
    helpBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
  }

  function closeReadme() {
    if (!readmeRoot) return;
    readmeRoot.classList.add('hidden');
    document.body.classList.remove('readme-open');
    if (helpBtn) helpBtn.focus();
  }

  async function openReadme() {
    setMenu(false);
    if (!readmeRoot || !readmeBody) return;
    readmeRoot.classList.remove('hidden');
    document.body.classList.add('readme-open');
    $('readme-close').focus();
    if (readmeLoaded) return;
    readmeBody.innerHTML = '<p class="muted">Loading readme…</p>';
    try {
      const response = await fetch((window.WE2_ROOT || '') + '/readme');
      if (!response.ok) throw new Error('Readme request failed');
      readmeBody.innerHTML = await response.text();
      readmeLoaded = true;
    } catch (error) {
      readmeBody.innerHTML = '<p>The readme could not be loaded.</p>';
    }
  }

  function startFromMenu() {
    setMenu(false);
    closeReadmeQuiet();
    if (typeof window.startTutorial === 'function') window.startTutorial();
  }

  function closeReadmeQuiet() {
    if (!readmeRoot) return;
    readmeRoot.classList.add('hidden');
    document.body.classList.remove('readme-open');
  }

  helpBtn.addEventListener('click', (event) => {
    event.stopPropagation();
    setMenu(!menuOpen());
  });
  $('help-tutorial').addEventListener('click', startFromMenu);
  $('help-readme').addEventListener('click', openReadme);
  $('readme-close').addEventListener('click', closeReadme);
  $('readme-backdrop').addEventListener('click', closeReadme);
  document.addEventListener('click', (event) => {
    if (!menuOpen()) return;
    if (event.target.closest('.help-wrap')) return;
    setMenu(false);
  });
  document.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape') return;
    if (readmeRoot && !readmeRoot.classList.contains('hidden')) {
      event.preventDefault();
      closeReadme();
      return;
    }
    if (menuOpen()) {
      event.preventDefault();
      setMenu(false);
      helpBtn.focus();
    }
  });
})();
