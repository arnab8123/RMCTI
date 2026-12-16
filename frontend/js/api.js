const API = ((window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1') && window.location.port === '5500')
  ? `${window.location.protocol}//${window.location.hostname}:5000/api`
  : '/api';

const Api = {
  csrfHeaders() {
    const csrf=document.cookie.split(";").map(x=>x.trim()).find(x=>x.startsWith("csrf_access_token="));
    return csrf ? {"X-CSRF-TOKEN":decodeURIComponent(csrf.slice("csrf_access_token=".length))} : {};
  },
  async req(path, opt = {}) {
    const h = {"Content-Type":"application/json", ...(opt.headers || {})};
    const method=String(opt.method||"GET").toUpperCase();
    if(!["GET","HEAD","OPTIONS"].includes(method))Object.assign(h,this.csrfHeaders());
    const r = await fetch(API + path, {...opt, credentials:"include", headers:h});
    let d = {};
    try {
      if (r.status !== 204) d = await r.json();
    } catch {
      if (r.ok) throw Object.assign(new Error("The service is temporarily unavailable. Please try again."), {status:502});
    }
    const signingIn = path === '/auth/login' && method === 'POST';
    if (r.status === 401 && !signingIn) {
      sessionStorage.clear(); localStorage.removeItem("rmcti_user");
      location.href = "../login.html";
      throw Object.assign(new Error("Session expired"), {status:r.status});
    }
    if (r.status === 429 && signingIn) throw Error('Too many sign-in attempts. Please wait a minute and try again.');
    if (!r.ok || d.success === false) {
      const message = d.message || (r.status >= 500 ? "The service is temporarily unavailable. Please try again." : "Request failed");
      throw Object.assign(new Error(message), {status:r.status});
    }
    return d.data;
  },
  get(p, q = {}) {
    const s = new URLSearchParams(Object.entries(q).filter(([,v]) => v !== "" && v != null));
    return this.req(p + (s.toString() ? "?" + s : ""));
  },
  post(p, b) { return this.req(p, {method:"POST", body:JSON.stringify(b)}); },
  upload(p, file, field = "photo", button) {
    return this.uploadFields(p, {[field]: file}, button);
  },
  uploadFields(p, fields = {}, button) {
    const form = new FormData();
    Object.entries(fields).forEach(([key, value]) => {
      for (const item of Array.isArray(value) ? value : [value]) {
        if (item !== undefined && item !== null) form.append(key, item);
      }
    });
    return this.uploadForm(p, form, button);
  },
  uploadForm(path, form, button) {
    const upload = async (reportProgress) => {
      const response = await new Promise((resolve, reject) => {
        const request = new XMLHttpRequest();
        request.open('POST', API + path);
        request.withCredentials = true;
        request.responseType = 'json';
        Object.entries(this.csrfHeaders()).forEach(([key, value]) => request.setRequestHeader(key, value));
        request.upload.addEventListener('progress', (event) => {
          if (event.lengthComputable && event.total > 0) reportProgress(event.loaded / event.total);
        });
        request.addEventListener('load', () => resolve(request));
        request.addEventListener('error', () => reject(new Error('Could not reach the upload service.')));
        request.addEventListener('abort', () => reject(new Error('Upload cancelled.')));
        request.send(form);
      });
      if (response.status === 401) {
        sessionStorage.clear();
        localStorage.removeItem('rmcti_user');
        location.href = '../login.html';
        throw new Error('Session expired');
      }
      const data = response.response;
      if (response.status < 200 || response.status >= 300 || !data || data.success === false) {
        throw new Error(data?.message || 'Upload failed');
      }
      return data.data;
    };
    return window.RMCTIMotion?.withButtonProgress(button, upload, 'Uploading') ?? upload(() => {});
  },
  put(p, b) { return this.req(p, {method:"PUT", body:JSON.stringify(b)}); },
  del(p) { return this.req(p, {method:"DELETE"}); }
};
