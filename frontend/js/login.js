document.addEventListener('DOMContentLoaded', () => {
  const form = document.querySelector('#login');
  const error = document.querySelector('#err');
  const toggle = document.querySelector('[data-toggle-password]');
  const password = document.querySelector('#login-password');

  if (toggle && password) {
    const eyeGroups = [...toggle.querySelectorAll('[data-eye-open], [data-eye-closed]')];
    const pupil = toggle.querySelector('.password-eye-pupil');
    toggle.addEventListener('pointerdown', event => {
      if (event.pointerType === 'mouse' && document.activeElement === password) event.preventDefault();
    });
    toggle.addEventListener('click', () => {
      const reveal = password.type === 'password';
      const {selectionStart, selectionEnd, selectionDirection} = password;
      password.type = reveal ? 'text' : 'password';
      if (selectionStart !== null && selectionEnd !== null) {
        password.setSelectionRange(selectionStart, selectionEnd, selectionDirection);
      }
      toggle.toggleAttribute('data-visible', reveal);
      const label = reveal ? 'Hide password' : 'Show password';
      toggle.setAttribute('aria-label', label);
      toggle.title = label;
      if (!reveal) resetEye();
    });

    const trackPointer = matchMedia('(any-hover: hover) and (any-pointer: fine) and (prefers-reduced-motion: no-preference)');
    let frame = 0;
    let pointer;
    function resetEye() {
      cancelAnimationFrame(frame);
      frame = 0;
      eyeGroups.forEach(group => group.setAttribute('transform', 'translate(0 0)'));
      pupil?.setAttribute('transform', 'translate(0 0)');
    }
    document.addEventListener('pointermove', event => {
      if (!trackPointer.matches || event.pointerType !== 'mouse') return;
      pointer = event;
      if (frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        const box = toggle.getBoundingClientRect();
        const x = pointer.clientX - box.left - box.width / 2;
        const y = pointer.clientY - box.top - box.height / 2;
        const distance = Math.max(16, Math.hypot(x, y));
        const directionX = x / distance;
        const directionY = y / distance;
        const eyeX = 1.5 * directionX;
        const eyeY = 1.1 * directionY;
        eyeGroups.forEach(group => group.setAttribute('transform', `translate(${eyeX} ${eyeY})`));
        if (toggle.hasAttribute('data-visible')) {
          pupil?.setAttribute('transform', `translate(${1.5 * directionX} ${1.1 * directionY})`);
        } else {
          pupil?.setAttribute('transform', 'translate(0 0)');
        }
      });
    }, {passive: true});
    document.documentElement.addEventListener('pointerleave', resetEye);
    window.addEventListener('blur', resetEye);
    trackPointer.addEventListener('change', resetEye);
  }

  // Authentication tokens stay in an HttpOnly server cookie, never browser storage.
  if (localStorage.getItem('rmcti_user')) {
    Api.get('/auth/me').then((user) => {
      location.href = user.role === 'admin'
        ? 'admin/dashboard.html'
        : user.role === 'teacher'
          ? 'teacher/dashboard.html'
          : 'student/dashboard.html';
    }).catch(() => {
      localStorage.removeItem('rmcti_user');
    });
  }

  form?.addEventListener('submit', async (event) => {
    event.preventDefault();
    const button = form.querySelector('button[type="submit"]');
    if (button.disabled) return;
    error.textContent = '';
    button.disabled = true;
    try {
      const fd = new FormData(form);
      const remember = fd.get('remember') === '1';
      const payload = {
        username: String(fd.get('username') || ''),
        password: String(fd.get('password') || ''),
        remember
      };
      const data = await Api.post('/auth/login', payload);

      sessionStorage.setItem('user', JSON.stringify(data.user));
      if (remember) {
        localStorage.setItem('rmcti_user', JSON.stringify(data.user));
      } else {
        localStorage.removeItem('rmcti_user');
      }

      location.href = data.user.role === 'admin'
        ? 'admin/dashboard.html'
        : data.user.role === 'teacher'
          ? 'teacher/dashboard.html'
          : 'student/dashboard.html';
    } catch (err) {
      error.textContent = err instanceof TypeError
        ? 'Could not connect to RMCTI. Check your connection and try again.'
        : err.message || 'Sign-in failed. Please try again.';
    } finally {
      button.disabled = false;
    }
  });
});
