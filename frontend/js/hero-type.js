(() => {
  const title = document.querySelector('#home .hero-title');
  const motion = matchMedia('(any-hover: hover) and (any-pointer: fine) and (prefers-reduced-motion: no-preference)');
  if (!title || !motion.matches) return;

  const letters = [];
  const gradient = title.querySelector('.text-gradient');
  const segments = new Intl.Segmenter(undefined, {granularity: 'grapheme'});
  title.setAttribute('aria-label', title.innerText.replace(/\s+/g, ' ').trim());

  function splitText(container) {
    for (const node of [...container.childNodes]) {
      if (node.nodeType !== Node.TEXT_NODE || !node.textContent.trim()) continue;
      const fragment = document.createDocumentFragment();
      for (const text of node.textContent.split(/(\s+)/)) {
        if (!text.trim()) {
          fragment.append(text);
          continue;
        }
        const word = document.createElement('span');
        word.className = 'hero-type-word';
        word.setAttribute('aria-hidden', 'true');
        for (const {segment} of segments.segment(text)) {
          const slot = document.createElement('span');
          const letter = document.createElement('span');
          slot.className = 'hero-type-slot';
          letter.className = 'hero-type-letter';
          letter.textContent = segment;
          slot.append(letter);
          word.append(slot);
          letters.push({slot, letter, gradient: container === gradient});
        }
        fragment.append(word);
      }
      node.replaceWith(fragment);
    }
  }

  splitText(title);
  if (gradient) splitText(gradient);

  function alignGradient() {
    if (!gradient) return;
    const bounds = gradient.getBoundingClientRect();
    if (!bounds.width) return;
    for (const {slot, letter, gradient: usesGradient} of letters) {
      if (!usesGradient) continue;
      letter.style.setProperty('--hero-type-gradient-width', `${bounds.width}px`);
      letter.style.setProperty('--hero-type-gradient-offset', `${bounds.left - slot.getBoundingClientRect().left}px`);
    }
  }

  alignGradient();
  new ResizeObserver(alignGradient).observe(title);
  document.fonts?.ready.then(alignGradient);

  let frame = 0;
  let pointer;
  function repel() {
    frame = 0;
    const radius = 80;
    // Read the stable slots first so translated letters cannot push their own hit targets.
    const bounds = letters.map(({slot}) => slot.getBoundingClientRect());
    bounds.forEach((rect, index) => {
      const dx = rect.left + rect.width / 2 - pointer.clientX;
      const dy = rect.top + rect.height / 2 - pointer.clientY;
      const distance = Math.hypot(dx, dy);
      const force = Math.max(0, 1 - distance / radius) ** 1.5 * 25;
      const angle = distance < 1 ? -Math.PI / 2 : Math.atan2(dy, dx);
      const {letter} = letters[index];
      letter.style.setProperty('--hero-type-x', `${Math.cos(angle) * force}px`);
      letter.style.setProperty('--hero-type-y', `${Math.sin(angle) * force}px`);
    });
  }

  title.addEventListener('pointermove', (event) => {
    if (!motion.matches || event.pointerType === 'touch') return;
    title.classList.add('hero-type-active');
    pointer = event;
    if (!frame) frame = requestAnimationFrame(repel);
  }, {passive: true});

  function reset() {
    cancelAnimationFrame(frame);
    frame = 0;
    title.classList.remove('hero-type-active');
    for (const {letter} of letters) {
      letter.style.removeProperty('--hero-type-x');
      letter.style.removeProperty('--hero-type-y');
    }
  }

  title.addEventListener('pointerleave', reset);
  title.addEventListener('pointercancel', reset);
  motion.addEventListener('change', reset);
})();
