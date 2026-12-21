(() => {
  'use strict';

  const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)');
  const finePointer = matchMedia('(any-hover: hover) and (any-pointer: fine)');
  const buttons = 'button, a.btn, a.btn-primary, a.btn-accent, a.hero-secondary, a[data-magnetic-button], input[type="submit"]';
  const destructive = '[data-hold-confirm], [data-del], [data-delete], [data-delete-course], [data-delete-class], [data-calendar-delete-allocation], [data-edit-slot-delete], [data-enquiry-delete], [data-complaint-delete], [data-delete-file], [data-remove-student-class], [data-res-delete], [data-remove-day-slot], [data-class-deactivate]';
  const holdInstructions = 'Hold to confirm. Let go early and it drains back. Safer deletes.';
  const searchFields = 'input[type="search"], input[data-search], input[data-student-search], input[placeholder^="search" i]';
  const dateFields = 'input:is([type="date"], [type="time"], [type="datetime-local"], [type="month"], [type="week"]), select:is([data-report-month], [data-report-year], [data-existing-class], [data-edit-add-day])';
  const dateSteps = '[data-att-prev], [data-att-next], [data-week-prev], [data-week-next], [data-week-today], [data-week-back], [data-week-forward], [data-week-current]';
  const animatedPanels = new WeakMap();
  const skeletons = new WeakMap();
  const previousDates = new WeakMap();
  const allowClick = new WeakSet();
  const magneticButtons = new Map();
  const holdMs = 750;
  let motionButton, motionFrame, motionTime, hold, lastTrigger;

  function animateButtons(time) {
    motionFrame = 0;
    const elapsed = motionTime === undefined ? 16 : Math.min(time - motionTime, 40);
    motionTime = time;
    let moving = false;

    for (const [button, position] of magneticButtons) {
      if (!button.isConnected) {
        magneticButtons.delete(button);
        if (button === motionButton) motionButton = null;
        continue;
      }

      const hovering = button === motionButton && !button.matches(':disabled');
      const targetX = hovering ? position.targetX : 0;
      const targetY = hovering ? position.targetY : 0;
      const weight = 1 - Math.exp(-elapsed / (hovering ? 72 : 102));
      position.x += (targetX - position.x) * weight;
      position.y += (targetY - position.y) * weight;
      const settled = Math.hypot(targetX - position.x, targetY - position.y) < .035;
      if (settled && !hovering) {
        button.style.removeProperty('--magnetic-x');
        button.style.removeProperty('--magnetic-y');
        magneticButtons.delete(button);
      } else {
        if (settled) {
          position.x = targetX;
          position.y = targetY;
        }
        button.style.setProperty('--magnetic-x', `${position.x}px`);
        button.style.setProperty('--magnetic-y', `${position.y}px`);
        moving ||= !settled;
      }
    }

    if (moving) scheduleMagneticFrame();
    else motionTime = undefined;
  }

  function scheduleMagneticFrame() {
    if (!motionFrame) motionFrame = requestAnimationFrame(animateButtons);
  }

  function releaseMagneticButton() {
    if (!motionButton) return;
    motionButton = null;
    scheduleMagneticFrame();
  }

  function moveButton(event) {
    if (!finePointer.matches || reduceMotion.matches || event.pointerType === 'touch') return;
    const button = event.target.closest('.motion-search-control') || event.target.closest(buttons);
    if (!button || button.matches(':disabled, .swipe-name')) return releaseMagneticButton();
    if (hold) return;

    motionButton = button;
    if (!magneticButtons.has(button)) magneticButtons.set(button, {x: 0, y: 0, targetX: 0, targetY: 0});
    const position = magneticButtons.get(button);
    const rect = button.getBoundingClientRect();
    // Use the original center so the translated button does not chase its own movement.
    const dx = event.clientX - rect.left - rect.width / 2 + position.x;
    const dy = event.clientY - rect.top - rect.height / 2 + position.y;
    position.targetX = 5 * Math.tanh(dx * .03);
    position.targetY = 5 * Math.tanh(dy * .044);
    scheduleMagneticFrame();
  }

  function buttonLabel(button) {
    for (const child of button.children) {
      if (child.tagName === 'SPAN' && !child.hasAttributes() && !child.childElementCount && child.textContent.trim()) {
        child.classList.add('motion-button-label');
      }
    }
    for (const node of [...button.childNodes]) {
      if (node.nodeType !== Node.TEXT_NODE || !node.textContent.trim()) continue;
      const label = document.createElement('span');
      label.className = 'motion-button-label';
      node.replaceWith(label);
      label.append(node);
    }
  }

  function prepareHold(button) {
    if (button.hasAttribute('data-hold-ready')) return;
    button.dataset.holdReady = '';
    button.dataset.tip = 'Hold to confirm. Release early to cancel.';
    button.setAttribute('aria-description', `${holdInstructions} Hold for three quarters of a second, or activate twice with an assistive control.`);
  }

  function clearHold() {
    if (!hold) return;
    hold.button.removeAttribute('data-holding');
    hold = null;
  }

  function beginHold(button, source, pointerId = null) {
    if (button.disabled || hold) return;
    hold = {button, source, pointerId, started: performance.now(), bounds: button.getBoundingClientRect()};
    const position = magneticButtons.get(button);
    if (position) {
      position.targetX = position.x;
      position.targetY = position.y;
    }
    button.dataset.holding = '';
  }

  function finishHold(button) {
    const allowed = hold?.button === button && performance.now() - hold.started >= holdMs;
    clearHold();
    if (!allowed || button.disabled || !button.isConnected) return;
    allowClick.add(button);
    button.click();
    allowClick.delete(button);
  }

  document.addEventListener('pointerdown', event => {
    const button = event.target.closest(buttons);
    if (event.button === 0 && event.isPrimary && button?.matches(destructive)) {
      beginHold(button, 'pointer', event.pointerId);
    }
  }, true);
  document.addEventListener('pointermove', event => {
    if (hold?.source === 'pointer' && hold.pointerId === event.pointerId) {
      const {left, right, top, bottom} = hold.bounds;
      if (event.clientX < left || event.clientX > right || event.clientY < top || event.clientY > bottom) clearHold();
    }
    moveButton(event);
  }, {passive: true});
  document.addEventListener('pointerup', event => {
    if (hold?.source !== 'pointer' || hold.pointerId !== event.pointerId) return;
    const button = hold.button;
    if (event.target.closest(buttons) === button) finishHold(button);
    else clearHold();
  }, true);
  document.addEventListener('pointercancel', () => {
    clearHold();
    releaseMagneticButton();
  });
  document.addEventListener('pointerout', event => {
    if (!event.relatedTarget) releaseMagneticButton();
  });
  document.addEventListener('contextmenu', event => {
    if (hold?.source === 'pointer') event.preventDefault();
  });
  document.addEventListener('focusout', event => {
    if (hold?.button === event.target) clearHold();
  });
  window.addEventListener('blur', clearHold);
  window.addEventListener('blur', releaseMagneticButton);
  reduceMotion.addEventListener('change', releaseMagneticButton);
  finePointer.addEventListener('change', releaseMagneticButton);

  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && hold) clearHold();
    const button = event.target.closest(buttons);
    if (!button?.matches(destructive) || ![' ', 'Enter'].includes(event.key) || event.altKey || event.metaKey || event.ctrlKey) return;
    event.preventDefault();
    if (!event.repeat) beginHold(button, event.key);
  }, true);
  document.addEventListener('keyup', event => {
    if (hold?.source !== event.key) return;
    event.preventDefault();
    finishHold(hold.button);
  }, true);
  document.addEventListener('click', event => {
    const button = event.target.closest(buttons + ', [data-menu], summary');
    if (!button) return;
    if (button.matches(destructive) && !allowClick.has(button)) {
      event.preventDefault();
      event.stopImmediatePropagation();
      // Assistive technologies can activate twice when a physical hold is unavailable.
      if (event.isTrusted && event.detail === 0 && !event.pointerType && button.getAttribute('aria-pressed') !== 'true') {
        button.setAttribute('aria-pressed', 'true');
        setTimeout(() => button.removeAttribute('aria-pressed'), 2500);
      } else if (event.isTrusted && event.detail === 0 && !event.pointerType) {
        button.removeAttribute('aria-pressed');
        allowClick.add(button);
        button.click();
        allowClick.delete(button);
      }
      return;
    }
    if (!button.closest('[data-swipe-actions]')) lastTrigger = {button, at: performance.now()};
    if (button.matches(dateSteps)) {
      const group = button.closest('.schedule-week-picker') || button.parentElement;
      const label = group.querySelector('[data-att-month], [data-week-label], [data-calendar-week-label], [data-week-range]');
      if (label) scrollDatePill(label, button.matches('[data-att-prev], [data-week-prev], [data-week-back]'));
    }
  }, true);

  function openFrom(panel, trigger) {
    if (!panel || reduceMotion.matches) return;
    const source = trigger || (performance.now() - (lastTrigger?.at ?? -Infinity) < 1800 ? lastTrigger.button : null);
    if (!source?.isConnected) return;
    const rect = panel.getBoundingClientRect();
    const anchor = source.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const bound = (value, limit) => Math.max(0, Math.min(value, limit));
    const x = bound(anchor.left + anchor.width / 2 - rect.left, rect.width);
    const y = bound(anchor.top + anchor.height / 2 - rect.top, rect.height);
    animatedPanels.get(panel)?.cancel();
    animatedPanels.set(panel, panel.animate([
      {opacity: .24, scale: '.86 .64', transformOrigin: `${x}px ${y}px`},
      {opacity: 1, scale: '1 1', transformOrigin: `${x}px ${y}px`}
    ], {duration: 250, easing: 'cubic-bezier(.18,.76,.21,1)'}));
  }

  function scrollDatePill(element, backward = false) {
    if (reduceMotion.matches) return;
    const position = (percent) => `${backward ? 100 - percent : percent}% center`;
    element.getAnimations().filter(animation => animation.id === 'date-pill').forEach(animation => animation.cancel());
    const animation = element.animate([
      {backgroundPosition: position(0), backgroundSize: '0% 72%'},
      {offset: .34, backgroundPosition: position(0), backgroundSize: '66% 72%'},
      {offset: .64, backgroundPosition: position(76), backgroundSize: '61% 72%'},
      {backgroundPosition: position(100), backgroundSize: '0% 72%'}
    ], {duration: 460, easing: 'cubic-bezier(.22,.72,.22,1)'});
    animation.id = 'date-pill';
  }

  function glideTab(list) {
    const active = list.querySelector('.profile-tab.active, [role="tab"][aria-selected="true"]');
    if (!active || !active.offsetWidth) return;
    let pill = list.querySelector('.motion-tab-pill');
    if (!pill) {
      pill = document.createElement('span');
      pill.className = 'motion-tab-pill';
      pill.setAttribute('aria-hidden', 'true');
      list.prepend(pill);
    }
    const left = active.offsetLeft;
    const right = list.clientWidth - left - active.offsetWidth;
    if (pill.style.left === `${left}px` && pill.style.right === `${right}px`) return;
    const previous = Number.parseFloat(pill.style.left);
    pill.dataset.direction = !Number.isNaN(previous) && left < previous ? 'back' : 'forward';
    pill.style.left = `${left}px`;
    pill.style.right = `${right}px`;
    pill.style.top = `${active.offsetTop}px`;
    pill.style.height = `${active.offsetHeight}px`;
    if (!list.classList.contains('motion-tabs-ready')) requestAnimationFrame(() => list.classList.add('motion-tabs-ready'));
  }

  function prepareSearch(input) {
    if (input.dataset.motionSearch !== undefined || input.getAttribute('role') === 'combobox') return;
    input.dataset.motionSearch = '';
    const existing = input.closest('.global-search-wrap');
    const shell = existing || document.createElement('div');
    const oldIcon = existing?.querySelector('.global-search-icon');
    const shortcut = existing?.querySelector('.global-search-kbd');
    shell.classList.add('motion-search');
    if (!existing) {
      if (input.style.width) {
        shell.style.setProperty('--motion-search-width', input.style.width);
        input.style.removeProperty('width');
      }
      input.before(shell);
      shell.append(input);
    }

    const control = document.createElement('div');
    control.className = 'motion-search-control';
    input.before(control);

    const toggle = document.createElement('button');
    toggle.type = 'button';
    toggle.className = 'motion-search-trigger';
    toggle.setAttribute('aria-label', input.getAttribute('aria-label') || input.placeholder || 'Search');
    toggle.innerHTML = '<svg class="motion-button-label" viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 4.5 4.5"/></svg>';
    oldIcon?.remove();
    control.append(toggle, input);
    if (shortcut) control.append(shortcut);

    function setOpen(open) {
      shell.dataset.searchOpen = String(open);
      toggle.setAttribute('aria-expanded', String(open));
      toggle.tabIndex = open ? -1 : 0;
      input.tabIndex = open ? 0 : -1;
    }
    setOpen(Boolean(input.value));
    toggle.addEventListener('click', () => {
      setOpen(true);
      input.focus();
    });
    // The global keyboard shortcut can focus the input while the search is collapsed.
    input.addEventListener('focus', () => setOpen(true));
    shell.addEventListener('focusout', event => {
      if (!input.value && !shell.contains(event.relatedTarget)) setOpen(false);
    });
    input.addEventListener('keydown', event => {
      if (event.key === 'Escape' && !input.value) {
        setOpen(false);
        toggle.focus();
      }
    });
  }

  function handoff(target, oldSkeleton) {
    if (!target.isConnected || reduceMotion.matches || !target.getClientRects().length) return;
    if (target.matches('table, tbody, tr, ul, ol')) {
      target.animate([
        {maskImage: 'linear-gradient(90deg, #000 50%, #0003 67%)', maskSize: '240% 100%', maskPosition: '100% 0'},
        {maskImage: 'linear-gradient(90deg, #000 50%, #0003 67%)', maskSize: '240% 100%', maskPosition: '0% 0'}
      ], {duration: 390, easing: 'ease-out'});
      return;
    }
    const overlay = oldSkeleton.cloneNode(true);
    overlay.removeAttribute('id');
    overlay.classList.remove('loading');
    overlay.classList.add('motion-skeleton-exit');
    overlay.setAttribute('aria-hidden', 'true');
    target.classList.add('motion-skeleton-host');
    target.append(overlay);
    const animation = overlay.animate([
      {clipPath: 'inset(0 0 0 0)', opacity: 1},
      {clipPath: 'inset(0 0 0 100%)', opacity: .5}
    ], {duration: 390, easing: 'cubic-bezier(.18,.74,.33,1)'});
    animation.onfinish = () => overlay.remove();
  }

  function upgradeLoading(node) {
    if (node.classList.contains('loading-skeleton') || !/^loading\b/i.test(node.textContent.trim())) return;
    node.classList.add('loading-skeleton');
    node.innerHTML = '<span class="skeleton-line wide" aria-hidden="true"></span><span class="skeleton-line medium" aria-hidden="true"></span><span class="skeleton-line short" aria-hidden="true"></span>';
  }

  // Called only after the final write succeeds, before a dialog is dismissed.
  async function saved(button) {
    if (!button?.isConnected) return;
    const wasDisabled = button.disabled;
    const label = button.getAttribute('aria-label');
    button.disabled = true;
    button.setAttribute('aria-label', 'Saved');
    button.classList.add('motion-saved');
    await new Promise(resolve => setTimeout(resolve, reduceMotion.matches ? 350 : 720));
    button.classList.remove('motion-saved');
    if (label === null) button.removeAttribute('aria-label');
    else button.setAttribute('aria-label', label);
    button.disabled = wasDisabled;
  }

  async function withButtonProgress(button, send, label = 'Sending') {
    if (!button) return send(() => {});

    const original = [...button.childNodes];
    const previousWidth = button.style.minInlineSize;
    const previousHeight = button.style.minBlockSize;
    const previousBusy = button.getAttribute('aria-busy');
    const previousLabel = button.getAttribute('aria-label');
    const bounds = button.getBoundingClientRect();
    const track = document.createElement('span');
    track.className = 'motion-progress-track';
    track.setAttribute('aria-hidden', 'true');

    button.style.minInlineSize = `${bounds.width}px`;
    button.style.minBlockSize = `${bounds.height}px`;
    button.setAttribute('aria-label', `${label}…`);
    button.setAttribute('aria-busy', 'true');
    button.classList.add('motion-progress-button');
    track.dataset.indeterminate = '';
    button.replaceChildren(track);
    const started = performance.now();

    try {
      const result = await send(progress => {
        if (!Number.isFinite(progress)) return;
        track.removeAttribute('data-indeterminate');
        track.style.setProperty('--button-progress', Math.max(0, Math.min(progress, 1)) * .86);
        button.setAttribute('aria-label', progress >= 1 ? 'Saving…' : `${label} ${Math.floor(progress * 100)}%`);
      });
      const remaining = Math.max(160, 1000 - (performance.now() - started));
      track.removeAttribute('data-indeterminate');
      track.style.setProperty('--button-progress-duration', `${remaining}ms`);
      // Commit the current visual position before animating to completion.
      track.getBoundingClientRect();
      track.style.setProperty('--button-progress', '1');
      await new Promise(resolve => setTimeout(resolve, Math.ceil(remaining)));
      return result;
    } finally {
      const remaining = 1000 - (performance.now() - started);
      if (remaining > 0) await new Promise(resolve => setTimeout(resolve, Math.ceil(remaining)));
      button.replaceChildren(...original);
      button.classList.remove('motion-progress-button');
      button.style.minInlineSize = previousWidth;
      button.style.minBlockSize = previousHeight;
      if (previousLabel === null) button.removeAttribute('aria-label');
      else button.setAttribute('aria-label', previousLabel);
      if (previousBusy === null) button.removeAttribute('aria-busy');
      else button.setAttribute('aria-busy', previousBusy);
    }
  }

  // Keep formatting, accessible text and values read by other scripts intact.
  const counters = [
    '[data-stat]', '.statv', '.hero-stat strong', '.about-stat strong', '.report-kpi strong',
    '.fee-summary-card strong', '.fm-stat b', '.attendance-stat b', '.analytics-bar-row > b',
    '.class-admin-meta b', '.fee-timeline-amounts b', '#galleryCounter', '.fm-toolbar-card #count',
    '.dashboard-list-row > strong', '.profile-stats strong', '.profile-money-grid b',
    '[data-attendance-count]', '[data-amount]'
  ].join(',');
  const values = new WeakMap();
  const pendingNumbers = new Set();
  function rollNumber(el) {
    const node = el.firstChild;
    if (!el.isConnected || node?.nodeType !== Node.TEXT_NODE || reduceMotion.matches) return;
    const value = node.data;
    if (!/\d/.test(value) || values.get(el) === value) return;
    const previous = (values.get(el) || '').replace(/\D/g, '');
    values.set(el, value);
    let remaining = value.replace(/\D/g, '').length;
    const strip = document.createElement('rmcti-number');
    for (const char of value) {
      if (!/\d/.test(char)) {
        strip.append(char);
        continue;
      }
      const digit = document.createElement('rmcti-digit');
      digit.className = 'motion-digit';
      const end = Number(char);
      const start = Number(previous.at(-remaining) ?? (end + 5) % 10);
      const steps = (end - start + 10) % 10 || 10;
      digit.dataset.wheel = Array.from({length: steps + 1}, (_, i) => (start + i) % 10).join('\n');
      digit.style.setProperty('--roll-delay', Math.min(remaining - 1, 6) * 35 + 'ms');
      digit.textContent = char;
      strip.append(digit);
      remaining--;
    }
    node.replaceWith(strip);
    // Restore plain text after the animation, unless the page has already updated it.
    setTimeout(() => { if (strip.parentNode === el) strip.replaceWith(node); }, 950);
  }
  const visibleNumbers = new IntersectionObserver(entries => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      visibleNumbers.unobserve(entry.target);
      rollNumber(entry.target);
    }
  });
  function queueNumber(el) {
    const node = el.firstChild;
    if (reduceMotion.matches || node?.nodeType !== Node.TEXT_NODE ||
        !/\d/.test(node.data) || values.get(el) === node.data) return;
    if (document.documentElement.classList.contains('landing-loader-active')) pendingNumbers.add(el);
    else visibleNumbers.observe(el);
  }
  if (document.documentElement.classList.contains('landing-loader-active')) {
    const loader = new MutationObserver(() => {
      if (document.documentElement.classList.contains('landing-loader-active')) return;
      loader.disconnect();
      pendingNumbers.forEach(queueNumber);
      pendingNumbers.clear();
    });
    loader.observe(document.documentElement, {attributes: true, attributeFilter: ['class']});
  }

  let stack, pile;
  function layoutNotices() {
    if (!pile || !pile.children.length) return;
    const expanded = stack.classList.contains('is-expanded');
    let height = 0;
    const items = [...pile.children].reverse();
    items.forEach((item, index) => {
      const offset = expanded ? height : index * 10;
      const scale = expanded ? 1 : 1 - Math.min(index, 3) * .045;
      item.style.transform = `translateY(-${offset}px) scale(${scale})`;
      item.style.zIndex = items.length - index;
      item.style.opacity = expanded || index < 3 ? '1' : '0';
      item.inert = !expanded && index > 0;
      height += item.offsetHeight + 9;
    });
    pile.style.height = (expanded ? height : (items[0]?.offsetHeight || 0) + Math.min(2, items.length - 1) * 10) + 'px';
  }

  function toast(message, kind = 'success') {
    if (!stack) {
      stack = document.createElement('div');
      stack.className = 'notice-stack';
      stack.setAttribute('role', 'region');
      stack.setAttribute('aria-label', 'Notifications');
      pile = document.createElement('div');
      pile.className = 'notice-pile';
      stack.append(pile);
      document.body.append(stack);
      const expand = open => {
        stack.classList.toggle('is-expanded', open);
        layoutNotices();
      };
      stack.addEventListener('pointerenter', e => { if (e.pointerType === 'mouse') expand(true); });
      stack.addEventListener('pointerleave', () => { if (!stack.matches(':focus-within')) expand(false); });
      stack.addEventListener('focusin', () => expand(true));
      stack.addEventListener('focusout', e => { if (!stack.contains(e.relatedTarget)) expand(false); });
      stack.addEventListener('click', e => { if (!e.target.closest('button')) expand(true); });
      document.addEventListener('pointerdown', e => {
        if (stack.classList.contains('is-expanded') && !stack.contains(e.target)) expand(false);
      });
      window.addEventListener('resize', layoutNotices, {passive: true});
    }
    if (!pile.children.length) stack.classList.remove('is-expanded');
    const item = document.createElement('div');
    item.className = 'notice-item';
    item.dataset.kind = kind;
    item.setAttribute('role', kind === 'error' ? 'alert' : 'status');
    item.innerHTML = '<b aria-hidden="true"></b><div></div><button type="button" aria-label="Dismiss notification">×</button><i></i>';
    item.querySelector('b').textContent = kind === 'error' ? '!' : kind === 'warning' ? '⚠' : '✓';
    item.querySelector('div').textContent = message;
    pile.append(item);
    layoutNotices();
    if (!reduceMotion.matches) item.animate([{opacity: 0, translate: '0 12px'}, {opacity: 1, translate: '0 0'}], {duration: 220});
    const dismiss = async () => {
      if (item.dataset.leaving) return;
      item.dataset.leaving = 'true';
      if (!reduceMotion.matches) await item.animate([{opacity: 1}, {opacity: 0, translate: '12px 0'}], 165).finished.catch(() => {});
      item.remove();
      if (!pile.children.length) stack.classList.remove('is-expanded');
      layoutNotices();
    };
    item.querySelector('button').onclick = dismiss;
    item.querySelector('i').addEventListener('animationend', dismiss, {once: true});
  }

  // Sliding a name reveals shortcuts to the existing, permission-aware row actions.
  let activeRow;
  function closeRow(restoreFocus = false) {
    if (!activeRow) return;
    const {row, handle, tray} = activeRow;
    activeRow = null;
    row.classList.remove('is-dragging', 'is-revealed');
    row.style.removeProperty('--swipe-x');
    handle.setAttribute('aria-expanded', 'false');
    if (restoreFocus) handle.focus({preventScroll: true});
    tray.inert = true;
    tray.classList.remove('is-dragging');
    tray.style.setProperty('--reveal', 0);
    setTimeout(() => tray.remove(), reduceMotion.matches ? 0 : 270);
  }

  function rowActions(row, handle) {
    if (activeRow?.row === row) return activeRow;
    closeRow();
    const table = row.closest('.table');
    const tray = document.createElement('div');
    tray.className = 'swipe-tray';
    tray.setAttribute('role', 'group');
    tray.setAttribute('aria-label', 'Actions for ' + handle.textContent);
    // Keep the original controls in their row for delegated handlers and deletion animations.
    for (const original of row.querySelectorAll('td[data-swipe-actions] button')) {
      const shortcut = document.createElement('button');
      shortcut.type = 'button';
      shortcut.className = original.className;
      shortcut.textContent = original.textContent;
      shortcut.disabled = original.disabled;
      const needsHold = original.matches(destructive);
      if (needsHold) {
        shortcut.dataset.holdConfirm = '';
        prepareHold(shortcut);
      }
      shortcut.onclick = () => {
        if (activeRow?.tray !== tray || !original.isConnected || original.disabled) return;
        if (needsHold && !allowClick.has(shortcut)) return;
        closeRow(true);
        if (needsHold) allowClick.add(original);
        try { original.click(); }
        finally { allowClick.delete(original); }
      };
      tray.append(shortcut);
    }
    table.append(tray);
    const bounds = table.getBoundingClientRect();
    const rect = row.getBoundingClientRect();
    const width = Math.min(tray.scrollWidth, table.clientWidth * .85);
    tray.style.cssText = `top:${rect.top - bounds.top - table.clientTop + table.scrollTop}px;left:${table.scrollLeft + table.clientWidth - width}px;width:${width}px;height:${rect.height}px`;
    tray.inert = true;
    activeRow = {row, handle, tray, width};
    return activeRow;
  }

  function revealRow(state, distance, dragging = false) {
    const {row, handle, tray, width} = state;
    row.classList.toggle('is-dragging', dragging);
    tray.classList.toggle('is-dragging', dragging);
    row.style.setProperty('--swipe-x', -distance + 'px');
    tray.style.setProperty('--reveal', distance / width);
    if (dragging) return;
    row.classList.add('is-revealed');
    handle.setAttribute('aria-expanded', 'true');
    tray.inert = false;
  }

  let hintShown = false;
  const swipeHint = new IntersectionObserver(entries => {
    const row = entries.find(entry => entry.isIntersecting)?.target;
    if (!row || hintShown || reduceMotion.matches || !row.isConnected) return;
    hintShown = true;
    swipeHint.disconnect();
    try {
      if (localStorage.getItem('rmcti-swipe-seen')) return;
      localStorage.setItem('rmcti-swipe-seen', '1');
    } catch {}
    if (activeRow || document.hidden) return;
    const state = rowActions(row, row.querySelector('.swipe-name'));
    state.preview = true;
    state.tray.setAttribute('aria-hidden', 'true');
    requestAnimationFrame(() => {
      if (activeRow !== state) return;
      row.style.setProperty('--swipe-x', -Math.min(92, state.width) + 'px');
      state.tray.style.setProperty('--reveal', Math.min(1, 92 / state.width));
      setTimeout(() => { if (activeRow === state) closeRow(); }, 830);
    });
  }, {threshold: .65});

  function prepareSwipeRow(actions) {
    const row = actions.closest('tr');
    const cell = row?.querySelector('[data-swipe-handle]');
    if (!cell || cell.querySelector('.swipe-name') || !actions.querySelector('button')) return;
    const table = row.closest('.table');
    if (!table) return;
    table.classList.add('swipe-table');
    row.classList.add('swipe-row');
    const handle = document.createElement('button');
    handle.type = 'button';
    handle.className = 'swipe-name';
    const label = cell.querySelector('b') || cell;
    handle.textContent = label.textContent;
    handle.setAttribute('aria-label', 'Actions for ' + handle.textContent);
    handle.setAttribute('aria-expanded', 'false');
    handle.dataset.tip = 'Swipe left or press Enter for actions';
    if (label === cell) cell.replaceChildren(handle);
    else label.replaceWith(handle);
    if (!hintShown && row === row.parentElement.firstElementChild) swipeHint.observe(row);
    let drag;
    handle.addEventListener('pointerdown', e => {
      if (!e.isPrimary || e.button !== 0) return;
      drag = {x: e.clientX, y: e.clientY, pointer: e.pointerId, open: activeRow?.row === row};
      handle.setPointerCapture(e.pointerId);
    });
    handle.addEventListener('pointermove', e => {
      if (drag?.pointer !== e.pointerId) return;
      const dx = drag.x - e.clientX;
      if (!drag.state) {
        if (Math.abs(e.clientY - drag.y) > Math.abs(dx) + 5) { drag = null; return; }
        if (Math.abs(dx) < 6) return;
        drag.state = rowActions(row, handle);
      }
      const width = drag.state.width;
      drag.distance = Math.max(0, Math.min(width, dx + (drag.open ? width : 0)));
      revealRow(drag.state, drag.distance, true);
    });
    function finish(e) {
      if (drag?.pointer !== e.pointerId) return;
      const state = drag.state;
      if (state && activeRow === state) {
        const threshold = Math.min(40, state.width * .35);
        const open = drag.open ? drag.distance > state.width - threshold : drag.distance >= threshold;
        if (e.type === 'pointerup' && open) revealRow(state, state.width);
        else closeRow();
      }
      drag = null;
    }
    handle.addEventListener('pointerup', finish);
    handle.addEventListener('pointercancel', finish);
    handle.addEventListener('click', e => {
      // Pointer users swipe. Keyboard and assistive activation have no click count.
      if (e.detail !== 0) return;
      if (activeRow?.row === row) return closeRow();
      const state = rowActions(row, handle);
      revealRow(state, state.width);
      state.tray.firstElementChild.focus({preventScroll: true});
    });
  }
  document.addEventListener('pointerdown', e => {
    if (activeRow && (activeRow.preview || (!activeRow.handle.contains(e.target) && !activeRow.tray.contains(e.target)))) closeRow();
  }, true);
  document.addEventListener('keydown', e => {
    if (activeRow?.preview) closeRow();
    else if (e.key === 'Escape') closeRow(true);
  });
  document.addEventListener('focusin', e => {
    if (activeRow && !activeRow.handle.contains(e.target) && !activeRow.tray.contains(e.target)) closeRow();
  });
  window.addEventListener('resize', () => closeRow());
  document.addEventListener('scroll', e => {
    if (activeRow && e.target === activeRow.tray.parentNode) closeRow();
  }, true);

  // Remove only confirmed items, then animate surviving rows from their old positions.
  async function collapse(items) {
    const nodes = [...new Set([].concat(items).filter(node => node?.isConnected))];
    if (!nodes.length) return;
    closeRow();
    const visible = node => {
      const rect = node.getBoundingClientRect();
      return rect.bottom > 0 && rect.top < innerHeight && rect.height > 0;
    };
    const animate = !reduceMotion.matches && Element.prototype.animate;
    const folding = animate ? nodes.filter(visible) : [];
    nodes.forEach(node => { node.inert = true; });
    await Promise.all(folding.map(node => node.animate([
      {transform: 'perspective(600px) rotateX(0) scaleY(1)', opacity: 1},
      {transform: 'perspective(600px) rotateX(-68deg) scaleY(.1)', opacity: 0}
    ], {duration: 230, easing: 'cubic-bezier(.45,0,.85,.45)', fill: 'forwards'}).finished.catch(() => {})));
    const before = new Map();
    if (folding.length) {
      const parents = new Set(nodes.map(node => node.parentElement).filter(Boolean));
      for (const parent of parents) {
        for (const sibling of parent.children) {
          if (!sibling.inert) before.set(sibling, sibling.getBoundingClientRect());
        }
      }
    }
    nodes.forEach(node => node.remove());
    const moves = [];
    for (const [node, from] of before) {
      const to = node.getBoundingClientRect();
      if (to.top >= innerHeight || to.bottom <= 0 || (from.x === to.x && from.y === to.y)) continue;
      moves.push(node.animate([
        {translate: `${from.x - to.x}px ${from.y - to.y}px`}, {translate: '0 0'}
      ], {duration: 260, easing: 'cubic-bezier(.2,.8,.25,1)'}).finished.catch(() => {}));
    }
    await Promise.all(moves);
  }

  // Long inboxes can be tucked into a compact deck with the newest entry visible.
  function prepareDeck(list) {
    const panel = list.closest('.table') || list;
    const frame = document.createElement('div');
    frame.className = 'record-deck';
    const toggle = document.createElement('button');
    toggle.type = 'button';
    toggle.className = 'deck-toggle';
    panel.before(toggle, frame);
    frame.append(panel);
    let expanded = true;
    let animation;
    const items = () => [...list.children].filter(row => !row.matches('.motion-skeleton-exit') && !row.querySelector('td[colspan]'));
    function update(animate = false) {
      const rows = items();
      const first = rows[0];
      const from = frame.getBoundingClientRect();
      animation?.cancel();
      frame.classList.remove('is-moving');
      toggle.hidden = rows.length < 2;
      if (toggle.hidden) expanded = true;
      toggle.setAttribute('aria-expanded', String(expanded));
      toggle.textContent = expanded ? 'Stack entries' : `Show all ${rows.length} entries`;
      panel.inert = !expanded;
      frame.classList.toggle('is-stacked', !expanded);
      frame.style.height = expanded ? '' : Math.min(210, first.getBoundingClientRect().bottom - from.top + 2) + 'px';
      if (!animate || !first || reduceMotion.matches) return;
      const to = frame.offsetHeight;
      const timing = {duration: 370, easing: 'cubic-bezier(.2,.72,.26,1)'};
      frame.classList.add('is-moving');
      animation = frame.animate([{height: from.height + 'px'}, {height: to + 'px'}], timing);
      animation.onfinish = () => frame.classList.remove('is-moving');
      const origin = first.getBoundingClientRect().top;
      rows.slice(1, 10).forEach((row, i) => {
        const stacked = {translate: '0 ' + (origin - row.getBoundingClientRect().top + (i + 1) * 7) + 'px', scale: String(1 - .035 * (i + 1)), opacity: 0};
        const open = {translate: '0 0', scale: '1', opacity: 1};
        row.animate(expanded ? [stacked, open] : [open, stacked], timing);
      });
    }
    toggle.onclick = () => { expanded = !expanded; update(true); };
    frame.addEventListener('click', () => { if (!expanded) toggle.click(); });
    new MutationObserver(() => update()).observe(list, {childList: true});
    window.addEventListener('resize', () => { if (!expanded) update(); });
    update();
  }
  const deckSelector = [
    'body:is([data-page="enquiries"], [data-page="complaints"], [data-page="classwork"], [data-page="homework"]) tbody[data-body]',
    '[data-notice-list]', '[data-attachment-list]', '[data-teacher-recent]', '[data-homework]'
  ].join(',');
  document.querySelectorAll(deckSelector).forEach(prepareDeck);

  // Float real labels, keeping native input focus, autofill and form reset behavior.
  let fieldId = 0;
  function floatingField(field) {
    if (field.matches(searchFields) || field.matches(':disabled,[readonly]')) return;
    const label = field.previousElementSibling;
    if (!label?.matches('label.label, .landing-download-field > label')) return;
    if (!field.id) field.id = 'rmcti-field-' + (++fieldId);
    if (!label.htmlFor) label.htmlFor = field.id;
    if (!field.placeholder) field.placeholder = ' ';
    label.classList.add('motion-field-label');
  }

  const tipSelector = '[data-tip],button[title],a[title],[data-menu],[data-week-prev],[data-week-next],[data-theme]:is(button),.motion-search-trigger,[data-close]';
  const tip = document.createElement('div');
  tip.className = 'motion-tooltip';
  tip.role = 'tooltip';
  tip.id = 'rmcti-control-tip';
  let tipOwner, tipTimer;
  function hideTip() {
    clearTimeout(tipTimer);
    if (!tipOwner) return;
    if (tipOwner.getAttribute('aria-describedby') === tip.id) tipOwner.removeAttribute('aria-describedby');
    tipOwner = null;
    tip.remove();
  }
  function showTip(event) {
    if (event.pointerType === 'touch' || event.buttons) return;
    const el = event.target.closest(tipSelector);
    if (!el || el === tipOwner) return;
    hideTip();
    const message = el.title || el.dataset.tip ||
      (el.matches('[data-menu]') ? 'Open navigation menu' :
       el.matches('[data-week-prev]') ? 'Previous week' :
       el.matches('[data-week-next]') ? 'Next week' :
       el.matches('[data-theme]') ? 'Switch colour theme' :
       el.matches('[data-close]') ? 'Close dialog' : el.getAttribute('aria-label'));
    if (!message) return;
    if (el.title) {
      el.dataset.tip = el.title;
      el.removeAttribute('title');
    }
    tipOwner = el;
    tipTimer = setTimeout(() => {
      if (!el.isConnected || !el.getClientRects().length) return hideTip();
      tip.textContent = message;
      if (!el.hasAttribute('aria-describedby')) el.setAttribute('aria-describedby',tip.id);
      document.body.append(tip);
      const rect = el.getBoundingClientRect(), {width,height} = tip.getBoundingClientRect();
      const below = rect.top < height + 16 && innerHeight - rect.bottom > rect.top;
      tip.style.left = Math.max(8, Math.min(innerWidth-width-8, rect.left+(rect.width-width)/2)) + 'px';
      tip.style.top = Math.max(8, Math.min(innerHeight-height-8, below ? rect.bottom+8 : rect.top-height-8)) + 'px';
      tip.style.setProperty('--tip-offset', below ? '-5px' : '5px');
    }, 380);
  }
  document.addEventListener('pointerover',showTip);
  document.addEventListener('focusin',event=>{ if(event.target.matches(':focus-visible')) showTip(event); });
  document.addEventListener('pointerout',event=>{ if(tipOwner && !tipOwner.contains(event.relatedTarget)) hideTip(); });
  document.addEventListener('keydown',event=>{ if(event.key==='Escape') hideTip(); });
  for(const type of ['pointerdown','focusout','scroll','dragstart','resize','pagehide']) window.addEventListener(type,hideTip,true);

  // Give scrollable lists a small spring at their bounds without trapping scrolling.
  const edges = new WeakMap();
  document.addEventListener('scroll', event => {
    if (reduceMotion.matches || activeRow) return;
    const page = event.target === document;
    const box = page ? document.scrollingElement : event.target;
    const list = page ? document.querySelector('.content') : box;
    if (!list || (!page && !list.matches('.table,.modalbody,.modal,.side,.global-search-results,.dashboard-list,.today-class-list,[role="listbox"],[data-schedule-calendar-body],.grid,ul'))) return;
    const end = box.scrollHeight - box.clientHeight;
    if (end < 8) return;
    const previous = edges.get(box);
    const edge = box.scrollTop >= end - 1 ? -1 : box.scrollTop <= 0 ? 1 : 0;
    edges.set(box,edge);
    if (!edge || previous === edge || (edge === 1 && previous === undefined)) return;
    const target = page ? list : list.querySelector(':scope > :is(table,.nav,.schedule-week-grid)') || list;
    target.animate([{translate:'0 0'}, {translate:`0 ${edge*7}px`,offset:.32},
      {translate:`0 ${-edge*2}px`,offset:.7},{translate:'0 0'}], {duration:370,easing:'ease-out'});
  }, {capture:true,passive:true});

  const chartObserver = new IntersectionObserver(entries => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      chartObserver.unobserve(entry.target);
      entry.target.classList.add('chart-visible');
    }
  });
  function scan(root) {
    if (!(root instanceof Element) || root.localName === 'rmcti-number') return;
    const find = (selector, action) => {
      if (root.matches(selector)) action(root);
      root.querySelectorAll(selector).forEach(action);
    };
    find(buttons, button => {
      if (button.matches(destructive)) prepareHold(button);
      if (button.childNodes.length && !button.matches('.motion-search-trigger')) buttonLabel(button);
    });
    find(counters, queueNumber);
    find('input:is(:not([type]),[type="text"],[type="number"],[type="tel"],[type="email"],[type="password"],[type="url"]),textarea',floatingField);
    find('.analytics-bar-row, .day-chart',node=>chartObserver.observe(node));
    find('tbody[data-body] > tr > td[data-swipe-actions]', prepareSwipeRow);
    find(searchFields, prepareSearch);
    find(dateFields, field => field.classList.add('motion-date-field'));
    find('.loading', upgradeLoading);
    find('.loading-skeleton:not(.motion-skeleton-exit)', node => {
      if (!skeletons.has(node)) skeletons.set(node, node.cloneNode(true));
    });
    find('[role="tablist"]', glideTab);
  }

  const mutations = new MutationObserver(records => {
    const changedTabs = new Set();
    for (const record of records) {
      const target = record.target;
      if (!(target instanceof Element)) continue;
      if (record.type === 'attributes') {
        if (target.matches('.profile-tab, [role="tab"]')) changedTabs.add(target.closest('[role="tablist"]'));
        if (target.matches('.loading')) {
          upgradeLoading(target);
          if (target.matches('.loading-skeleton') && !skeletons.has(target)) skeletons.set(target, target.cloneNode(true));
        }
        else if (skeletons.has(target)) {
          target.classList.remove('loading-skeleton');
          handoff(target, skeletons.get(target));
          skeletons.delete(target);
        }
        continue;
      }
      for (const removed of record.removedNodes) {
        const skeleton = skeletons.has(removed) ? removed : removed.querySelector?.('.loading-skeleton:not(.motion-skeleton-exit)');
        if (skeletons.has(skeleton)) {
          const parentHasContent = target.textContent.trim() || [...target.children].some(child => !child.matches('.motion-skeleton-exit, .loading'));
          if (parentHasContent) handoff(target, skeletons.get(skeleton));
          skeletons.delete(skeleton);
          break;
        }
      }
      if (activeRow && !activeRow.row.isConnected) closeRow();
      for (const removed of record.removedNodes) {
        if (removed.nodeType !== Node.ELEMENT_NODE) continue;
        visibleNumbers.unobserve(removed);
        if (tipOwner && removed.contains(tipOwner)) hideTip();
        if (!hintShown) removed.querySelectorAll('.swipe-row').forEach(row=>swipeHint.unobserve(row));
        chartObserver.unobserve(removed);
        removed.querySelectorAll('.analytics-bar-row,.day-chart').forEach(row=>chartObserver.unobserve(row));
        removed.querySelectorAll(counters).forEach(el => visibleNumbers.unobserve(el));
      }
      record.addedNodes.forEach(scan);
      if (target.matches(counters)) queueNumber(target);
      if (target.matches(buttons)) buttonLabel(target);
    }
    changedTabs.forEach(tab => { if (tab) glideTab(tab); });
  });

  document.addEventListener('change', event => {
    if (event.target.matches(dateFields)) {
      scrollDatePill(event.target, event.target.value < (previousDates.get(event.target) || ''));
      previousDates.set(event.target, event.target.value);
    }
    if (event.target.matches('input[type="checkbox"]') && !reduceMotion.matches) {
      event.target.classList.add('motion-squash');
      event.target.addEventListener('animationend', () => event.target.classList.remove('motion-squash'), {once: true});
    }
  });
  document.addEventListener('focusin', event => {
    if (event.target.matches(dateFields)) {
      previousDates.set(event.target, event.target.value);
      scrollDatePill(event.target);
    }
  });
  document.addEventListener('toggle', event => {
    if (event.target.matches('details[open]')) openFrom(event.target.querySelector('summary + *'), event.target.querySelector('summary'));
  }, true);
  window.addEventListener('resize', () => document.querySelectorAll('[role="tablist"]').forEach(glideTab), {passive: true});

  window.RMCTIMotion = {openFrom, prepareHold, withButtonProgress, toast, collapse, saved};
  scan(document.body);
  mutations.observe(document.body, {subtree: true, childList: true, attributes: true, attributeFilter: ['class', 'aria-selected']});
})();
