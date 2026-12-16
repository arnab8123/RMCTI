(() => {
  const refresh = document.getElementById('health-refresh');
  const summary = document.getElementById('health-summary');
  const labels = {ok: 'Working', error: 'Unavailable', not_configured: 'Not configured', checking: 'Checking…'};

  function display(service, {status, message = ''}) {
    const card = document.querySelector(`[data-health="${service}"]`);
    const badge = card.querySelector('[data-status]');
    badge.className = `badge ${status === 'ok' ? 'active' : status === 'error' ? 'due' : 'pending'}`;
    badge.textContent = labels[status];
    card.querySelector('[data-message]').textContent = message;
  }

  async function checkWebsite() {
    try {
      const response = await fetch(`${API.slice(0, -4)}/health`, {
        cache: 'no-store', signal: AbortSignal.timeout(12000)
      });
      const result = await response.json();
      if (!response.ok || !result.success) throw new Error();
      display('website', {status: 'ok', message: 'The website loaded and its API health endpoint responded.'});
    } catch {
      display('website', {status: 'error', message: 'The website loaded, but its API health endpoint did not respond.'});
    }
  }

  async function checkDependencies() {
    try {
      const results = await Api.get('/admin/system-health');
      for (const [service, result] of Object.entries(results)) display(service, result);
    } catch (error) {
      const message = error.status === 429 ? 'Too many checks. Wait a minute and try again.'
        : 'The admin health endpoint could not complete its checks.';
      for (const service of ['database', 'r2', 'gemini']) display(service, {status: 'error', message});
    }
  }

  async function run() {
    refresh.disabled = true;
    summary.textContent = 'Running checks…';
    for (const service of ['website', 'database', 'r2', 'gemini']) display(service, {status: 'checking'});
    try {
      await Promise.all([checkWebsite(), checkDependencies()]);
      summary.textContent = `Last checked ${new Date().toLocaleString()}.`;
    } finally {
      refresh.disabled = false;
    }
  }

  refresh.addEventListener('click', run);
  run();
})();
