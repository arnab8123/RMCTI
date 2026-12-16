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
    if (!button || button.matches(':disabled')) return releaseMagneticButton();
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
    button.title = holdInstructions;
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
    lastTrigger = {button, at: performance.now()};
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
    if (input.dataset.motionSearch !== undefined) return;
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

  function scan(root) {
    if (!(root instanceof Element)) return;
    const find = (selector, action) => {
      if (root.matches(selector)) action(root);
      root.querySelectorAll(selector).forEach(action);
    };
    find(buttons, button => {
      if (button.matches(destructive)) prepareHold(button);
      if (button.childNodes.length && !button.matches('.motion-search-trigger')) buttonLabel(button);
    });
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
      record.addedNodes.forEach(scan);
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

  window.RMCTIMotion = {openFrom, prepareHold, withButtonProgress};
  scan(document.body);
  mutations.observe(document.body, {subtree: true, childList: true, attributes: true, attributeFilter: ['class', 'aria-selected']});
})();
