(() => {
  const refresh = document.getElementById('health-refresh');
  const summary = document.getElementById('health-summary');
  const cards = [...document.querySelectorAll('[data-health]')];
  const dependencies = ['database', 'r2', 'gemini'];
  const labels = {
    ok: 'Working', error: 'Unavailable', not_configured: 'Not configured',
    unknown: 'Not verified', checking: 'Checking…'
  };

  function display(service, outcome) {
    const card = cards.find(el => el.dataset.health === service);
    const valid = outcome && ['ok', 'error', 'not_configured', 'unknown', 'checking'].includes(outcome.status);
    const {status, message, duration_ms} = valid ? outcome :
      {status: 'unknown', message: 'The API did not return a result for this service.'};
    card.dataset.state = status;
    const badge = card.querySelector('[data-status]');
    badge.className = 'badge ' + (status === 'ok' ? 'active' : status === 'error' ? 'due' : 'pending');
    badge.textContent = labels[status];
    card.querySelector('[data-message]').textContent = message || '';
    card.querySelector('[data-duration]').textContent = Number.isFinite(duration_ms) ? duration_ms + ' ms' : '';
  }

  async function checkWebsite(signal) {
    const start = performance.now();
    try {
      const response = await fetch(API.slice(0, -4) + '/health', {cache: 'no-store', signal});
      if (!response.ok || !(await response.json()).success) throw new Error();
      display('website', {status: 'ok', message: 'The website loaded and the API responded.',
        duration_ms: Math.round(performance.now() - start)});
    } catch {
      display('website', {status: 'error', message: signal.aborted ?
        'The API took too long to respond. It may be starting up.' : 'The website loaded, but the API health check failed.'});
    }
  }

  async function checkDependencies(signal) {
    let results;
    try {
      results = await Api.req('/admin/system-health', {cache: 'no-store', signal});
    } catch (error) {
      const databaseFailed = error.status === 500 && error.message === 'Database operation failed';
      const message = databaseFailed ? 'The API could not verify admin access because the database request failed.'
        : signal.aborted ? 'The admin check timed out. Try again when the API is ready.'
        : ({
          401: 'Sign in again to run admin checks.',
          403: 'An administrator account is required.',
          404: 'The deployed API is missing the System Health route. Update the rmcti-api service.',
          429: 'Too many checks. Wait a minute and try again.'
        })[error.status] || 'The API could not return the admin checks. Try again shortly.';
      for (const name of dependencies) {
        display(name, databaseFailed && name === 'database'
          ? {status: 'error', message: 'MySQL could not complete the admin verification query.'}
          : {status: 'unknown', message: 'No check result was available.'});
      }
      return message;
    }
    for (const name of dependencies) display(name, results?.[name]);
  }

  async function run() {
    if (refresh.disabled) return;
    refresh.disabled = true;
    summary.textContent = 'Running checks…';
    for (const card of cards) display(card.dataset.health, {status: 'checking'});
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 25000);
    try {
      const [, problem] = await Promise.all([checkWebsite(controller.signal), checkDependencies(controller.signal)]);
      const count = cards.filter(card => card.dataset.state === 'ok').length;
      const details = problem ? problem + ' ' : '';
      summary.textContent = details + count + ' of ' + cards.length + ' verified working · Last checked ' + new Date().toLocaleTimeString();
    } finally {
      clearTimeout(timeout);
      refresh.disabled = false;
    }
  }

  refresh.addEventListener('click', run);
  run();
})();
