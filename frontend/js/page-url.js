// Render serves both URL forms. Normalize old bookmarks before relative links resolve.
(() => {
  const url = new URL(location.href);
  const path = url.pathname.replace(/\/+$/, '').replace(/\.html$/, '');
  const canonical = path === '/index' ? '/' : path || '/';
  if (url.pathname !== canonical && /^https?:$/.test(url.protocol)) {
    url.pathname = canonical;
    history.replaceState(history.state, '', url);
  }
})();
