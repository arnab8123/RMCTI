(() => {
  'use strict';

  const root = document.documentElement;
  const STORAGE_KEY = 'tuition-theme';
  const LEGACY_KEY = 'theme';
  const VALID_THEMES = new Set(['light', 'dark']);

  function renderTheme(theme) {
    const dark = theme === 'dark';
    root.dataset.theme = theme;
    if (root.classList.contains('landing-page')) {
      root.dataset.loaderTheme = theme;
      document.body?.classList.toggle('dark-mode', dark);
    }

    document.querySelectorAll('[data-theme-label]').forEach((el) => {
      el.textContent = dark ? '☀ Light mode' : '◐ Dark mode';
    });
    document.querySelectorAll('[data-theme-icon]').forEach((icon) => {
      icon.className = dark ? 'fas fa-sun text-yellow-300' : 'fas fa-moon text-blue-200';
      icon.closest('button').setAttribute('aria-label', dark ? 'Switch to light mode' : 'Switch to dark mode');
    });
  }

  function applyTheme(theme) {
    const value = VALID_THEMES.has(theme) ? theme : 'light';
    renderTheme(value);
    try { localStorage.setItem(STORAGE_KEY, value); } catch {}
  }

  function getInitialTheme() {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (VALID_THEMES.has(saved)) return saved;

      const legacy = localStorage.getItem(LEGACY_KEY);
      if (legacy === 'dark-mode') return 'dark';
      if (legacy === 'light-mode') return 'light';
    } catch {}

    return window.matchMedia?.('(prefers-color-scheme: dark)').matches
      ? 'dark'
      : 'light';
  }

  let wipe;
  function toggleTheme(event) {
    // IMPORTANT: the <html> element receives data-theme="light/dark".
    // Never use a generic [data-theme] delegated selector here, because
    // every element is a descendant of <html> and would toggle the theme.
    if (event) {
      event.preventDefault();
      event.stopPropagation();
    }

    const next = root.dataset.theme === 'dark' ? 'light' : 'dark';
    const rect = event?.currentTarget?.getBoundingClientRect?.();
    if (!rect || matchMedia('(prefers-reduced-motion: reduce)').matches) {
      applyTheme(next);
      return;
    }
    if (wipe) wipe.skipTransition();
    const x = rect.left + rect.width / 2;
    const y = rect.top + rect.height / 2;
    const radius = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y));
    if (!document.startViewTransition) {
      if (!Element.prototype.animate) return applyTheme(next);
      const ink = document.createElement('div');
      ink.setAttribute('aria-hidden', 'true');
      ink.style.cssText = 'position:fixed;inset:0;z-index:2147483647;pointer-events:none';
      ink.style.background = next === 'dark' ? '#0b1220' : '#faf6ee';
      document.body.append(ink);
      const spread = ink.animate([
        {clipPath: `circle(0px at ${x}px ${y}px)`},
        {clipPath: `circle(${Math.ceil(radius)}px at ${x}px ${y}px)`}
      ], {duration: 350, easing: 'ease-out', fill: 'both'});
      spread.onfinish = () => {
        applyTheme(next);
        ink.animate([{opacity: 1}, {opacity: 0}], 190).onfinish = () => ink.remove();
      };
      return;
    }
    root.style.setProperty('--wipe-origin', `${x}px ${y}px`);
    root.style.setProperty('--wipe-size', `${Math.ceil(radius)}px`);
    root.classList.add('theme-wipe');
    const transition = wipe = document.startViewTransition(() => applyTheme(next));
    transition.finished.finally(() => {
      if (wipe !== transition) return;
      wipe = null;
      root.classList.remove('theme-wipe');
      root.style.removeProperty('--wipe-origin');
      root.style.removeProperty('--wipe-size');
    });
  }

  renderTheme(getInitialTheme());
  window.addEventListener('storage', (event) => {
    if (event.key === STORAGE_KEY || event.key === LEGACY_KEY || event.key === null) {
      renderTheme(getInitialTheme());
    }
  });
  window.addEventListener('pageshow', (event) => {
    if (event.persisted) renderTheme(getInitialTheme());
  });

  // Bind ONLY to the actual theme-control buttons.
  // No document-level click handler: ordinary clicks/touches must never
  // be interpreted as a theme action.
  function bindThemeButtons() {
    renderTheme(root.dataset.theme);
    document.querySelectorAll('button[data-theme]').forEach((button) => {
      if (button.dataset.themeBound === '1') return;
      button.type = 'button';
      button.dataset.themeBound = '1';
      button.addEventListener('click', toggleTheme);
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', bindThemeButtons, { once: true });
  } else {
    bindThemeButtons();
  }

  window.applyTheme = applyTheme;
  window.toggleTheme = toggleTheme;
})();
