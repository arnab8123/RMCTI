const Page = (() => {
  const days = ['Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday'];
  const q = (selector) => document.querySelector(selector);
  const formObj = (form) => Object.fromEntries(new FormData(form).entries());
  const fill = (el, html) => { if (el) el.innerHTML = html; };
  const tableEmpty = (cols, message = 'No records found.') => `<tr><td colspan="${cols}" class="empty">${U.esc(message)}</td></tr>`;

  const fold = (control, selector = 'tr') => window.RMCTIMotion.collapse(control.closest(selector));
  const saved = button => window.RMCTIMotion.saved(button);

  // Use the loaded timetable so the chart needs no extra dashboard requests.
  function drawDayChart(container, sessions) {
    if (!container || !sessions?.length) return;
    const counts = [0, 0, 0];
    for (const session of sessions) {
      const hour = Number(session.start_time?.split(':')[0]);
      if (Number.isFinite(hour)) counts[hour < 12 ? 0 : hour < 17 ? 1 : 2]++;
    }
    if (!counts.some(Boolean)) return;
    const chart = document.createElement('div');
    chart.className = 'day-chart';
    chart.innerHTML = ['Morning', 'Afternoon', 'Evening'].map((label, i) =>
      `<div data-tip="${['Before noon', 'Noon to 5 PM', 'From 5 PM'][i]} · ${counts[i]} scheduled">
        <span>${label}</span> <b>${counts[i]}</b>
        <div class="day-track"><i style="width:${100 * counts[i] / Math.max(...counts)}%"></i></div>
      </div>`
    ).join('');
    container.before(chart);
  }

  async function auth(role) { return Auth.role(role); }

  async function adminVerifiedAction(title, message, fn) {
    const current = JSON.parse(sessionStorage.getItem('user') || '{}');
    const m = U.modal(title, `<p>${U.esc(message)}</p><form data-admin-confirm class="form"><div class="full"><label class="label">Admin ID / Username</label><input class="input" name="username" value="${U.esc(current.username || '')}" autocomplete="username" required></div><div class="full"><label class="label">Admin Password</label><input class="input" type="password" name="password" autocomplete="current-password" required></div><div class="full right" style="justify-content:flex-end"><button type="button" class="btn secondary" data-close>Cancel</button><button class="btn danger" type="submit">Confirm & Continue</button></div><p class="error-text" data-admin-error></p></form>`);
    const form=m.querySelector('[data-admin-confirm]'), error=m.querySelector('[data-admin-error]'), button=form.querySelector('button[type="submit"]');
    form.addEventListener('submit',async(e)=>{e.preventDefault();error.textContent='';button.disabled=true;try{const r=await fetch(`${API}/auth/login`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(Object.fromEntries(new FormData(form).entries()))});let d={};try{d=await r.json()}catch{}if(!r.ok||d.success===false)throw Error(d.message||'Invalid admin credentials');if(d.data?.user?.role!=='admin')throw Error('Only an admin account can confirm this action');m.remove();await fn();}catch(x){error.textContent=x.message||'Verification failed';}finally{button.disabled=false;}});
  }

  function idCard(person,kind) {
    const isStudent=kind==='student';
    const fields=isStudent
      ? [['Name',person.name,true],['Student ID',person.student_id,true],['Phone',person.phone],['Date of Birth',person.dob ? U.date(person.dob) : ''],['Address',person.address]]
      : [['Name',person.name,true],['Teacher ID',person.teacher_id,true],['Phone',person.phone],['Email',person.email],['Date of Birth',person.dob ? U.date(person.dob) : ''],['Address',person.address]];
    const target=`id-card-${kind}-${person.id}`;
    return `<div class="id-card-modal"><div id="${target}" class="id-card-export"><div class="id-card">
      <div class="id-card-header">
        <div class="id-card-brand">
          <img class="id-logo" crossorigin="anonymous" src="${U.photoUrl('/asset/image.png')}" alt="RMCTI">
          <div><b>RMCTI</b><strong>Ratna's Modern Computer Training Institute</strong></div>
        </div>
      </div>
      <div class="id-card-body">
        <div class="id-photo-wrap">
          <img class="id-photo" crossorigin="anonymous" src="${U.photoUrl(person.photo)}" alt="${U.esc(person.name)} photo" onerror="this.onerror=null;this.src='${U.photoUrl('')}'">
        </div>
        <div class="id-card-details">
          ${fields.map(([k,v,important])=>`<div class="id-field ${important?'important':''}"><b>${U.esc(k)}</b><span>${U.esc(v||'—')}</span></div>`).join('')}
        </div>
      </div>
    </div></div><div class="right" style="justify-content:flex-end;margin-top:14px"><button type="button" class="btn secondary" data-download-id-card data-target-id="${target}">Download JPEG</button><button type="button" class="btn primary" data-close>Close</button></div></div>`;
  }

  function bindIdCardDownload(modal, person, kind) {
    const btn=modal.querySelector('[data-download-id-card]');
    btn?.addEventListener('click',async()=>{
      try{btn.disabled=true;await U.downloadElementAsJpeg(document.getElementById(btn.dataset.targetId),`${kind}-${person.id || (person.student_id||person.teacher_id)}-id-card.jpg`);U.toast('ID card downloaded');}
      catch(e){U.toast('Could not create the JPEG. Please try again.','error');console.error(e)}
      finally{btn.disabled=false;}
    });
  }


  function renderAdminDashboardNotifications(data) {
    const boxes = [...document.querySelectorAll('[data-notification-box]')];
    const values = {
      complaints: String(data.complaints?.latest || ''),
      enquiries: String(data.enquiries?.latest || '')
    };
    boxes.forEach(box => {
      const type=box.dataset.notificationBox;
      const value=values[type] || '';
      const key=`rmcti_admin_dashboard_seen_${type}`;
      const shouldShow=Boolean(value) && localStorage.getItem(key)!==value;
      let dot=box.querySelector('[data-dashboard-notification-dot]');
      if(shouldShow && !dot){
        dot=document.createElement('span');
        dot.dataset.dashboardNotificationDot='1';
        dot.className='dashboard-notification-dot';
        dot.setAttribute('aria-label',`New ${type}`);
        box.appendChild(dot);
      } else if(!shouldShow && dot){ dot.remove(); }
      box.dataset.notificationLatest=value;
      if(!box.dataset.notificationBound){
        box.dataset.notificationBound='1';
        box.addEventListener('click',()=>{
          const latest=box.dataset.notificationLatest;
          if(latest) localStorage.setItem(key,latest);
          box.querySelector('[data-dashboard-notification-dot]')?.remove();
        },{passive:true});
      }
    });
  }

  async function refreshAdminDashboardNotifications() {
    const data = await Api.get('/notifications');
    renderAdminDashboardNotifications(data);
  }

  async function dashboard(role) {
    // Shared greeting for every signed-in role, using institute-local time.
    const updateGreeting = () => {
      const parts = new Intl.DateTimeFormat('en-IN', {
        timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'
      }).formatToParts(new Date());
      const get = (type) => Number(parts.find((part) => part.type === type)?.value || 0);
      const hour = get('hour');
      const minute = get('minute');
      let greeting;
      if (hour >= 21 && (hour > 21 || minute >= 30) || hour < 5) greeting = 'Good night';
      else if (hour < 12) greeting = 'Good morning';
      else if (hour < 13) greeting = 'Good noon';
      else if (hour < 17) greeting = 'Good afternoon';
      else greeting = 'Good evening';
      document.querySelectorAll('[data-greeting]').forEach((el) => { el.textContent = greeting; });
    };
    updateGreeting();
    clearInterval(window.__rmctiGreetingTimer);
    window.__rmctiGreetingTimer = setInterval(updateGreeting, 60000);

    // Render a safe value immediately so no dashboard card remains stuck in
    // the loading state if a field is missing/null in the API response.
    const setStat = (name, value, fallback = '0') => {
      const el = document.querySelector(`[data-stat="${name}"]`);
      if (!el) return;
      const v = value === undefined || value === null || value === '' ? fallback : value;
      el.textContent = String(v);
      el.classList.remove('loading');
    };
    const setDashboardContent = (selector, html, fallback = '') => {
      const el = q(selector);
      if (!el) return;
      el.classList.remove('loading');
      el.innerHTML = html || fallback;
    };

    let d;
    try {
      const params = {include_session:1};
      if (role === 'admin') params.section = 'overview';
      d = await Api.get(`/${role}/dashboard`, params) || {};
      const user = d.session_user ? Auth.bindRole(role, d.session_user) : await Auth.role(role);
      if (!user) return;
    } catch (error) {
      if (error.status === 403) {
        location.href = '../login';
        return;
      }
      // Never leave dashboard cards visually loading forever after a failed
      // request. Show a useful state while preserving the rest of the page.
      document.querySelectorAll('[data-stat]').forEach((el) => {
        el.classList.remove('loading');
        el.textContent = '—';
      });
      document.querySelectorAll('[data-today],[data-fee],[data-next-class],[data-homework],[data-today-classes],[data-teacher-recent],[data-recent-payments],[data-pending-fees]').forEach((el) => {
        el.classList.remove('loading');
        if (!el.textContent.trim() || /^loading/i.test(el.textContent.trim())) {
          el.innerHTML = '<div class="empty-card"><b>Data unavailable</b><span>Please refresh the dashboard.</span></div>';
        }
      });
      throw error;
    }

    document.querySelectorAll('[data-stat]').forEach((el) => {
      const value = d[el.dataset.stat];
      if (value === undefined && el.hasAttribute('data-dashboard-fee')) return;
      el.classList.remove('loading');
      el.textContent = value === undefined || value === null || value === '' ? '0' : String(value);
    });

    if (role === 'admin') {
      const dateNode=q('[data-dashboard-date]');
      if(dateNode)dateNode.textContent=U.date(U.today());

      const collection=q('[data-stat="this_month_collection"]');
      if(collection)collection.textContent=U.money(d.this_month_collection||0);

      const statusClass=(status)=>{
        const s=String(status||'').toLowerCase();
        return s==='ongoing'?'ongoing':s==='completed'?'completed':s==='cancelled'?'cancelled':'scheduled';
      };
      const todayHtml=(d.todays_classes||[]).map(c=>`
        <button type="button" class="today-class-row" data-dashboard-class="${U.esc(c.class_id)}">
          <span class="today-time">${U.esc(U.time(c.start_time))}<small>${U.esc(U.time(c.end_time))}</small></span>
          <span class="today-class-copy"><b>${U.esc(c.subject||'')}</b><small>${U.esc(c.class_name||'')} · ${U.esc(c.batch||'')}</small><small>${U.esc(c.teacher_name||'Unassigned')}${c.room?` · ${U.esc(c.room)}`:''}</small></span>
          <span class="badge ${statusClass(c.status)}">${U.esc(c.status||'UPCOMING')}</span>
        </button>`).join('');
      fill(q('[data-today-classes]'), todayHtml || `<div class="empty-card"><b>No classes today</b><span>There are no classes scheduled for today.</span><a class="btn primary small" href="teacher-classes">＋ Schedule Class</a></div>`);

      fill(q('[data-recent-payments]'), (d.recent_payments||[]).map(p=>`
        <div class="dashboard-list-row">
          <div><b>${U.esc(p.student_name)}</b><small>${U.esc(p.receipt_number)} · ${U.esc(p.month)}</small></div>
          <strong>${U.money(p.amount)}${Number(p.discount||0)>0?`<small style="display:block;color:var(--muted);font-weight:500">Discount ${U.money(p.discount)}</small>`:''}</strong>
        </div>`).join('') || '<div class="empty-card"><b>No recent payments</b><span>Fee payments will appear here after collection.</span></div>');

      drawDayChart(q('[data-today-classes]'), d.todays_classes);
      const feeStats = ['pending_fees', 'partial_fees', 'fine'];
      const renderFees = (fees) => {
        feeStats.forEach((key) => setStat(key, U.money(fees[key] || 0)));
        setDashboardContent('[data-pending-fees]', (fees.pending_students || []).map(s => `
          <a class="dashboard-list-row" href="fee-payment?student=${encodeURIComponent(s.student_id)}">
            <div><b>${U.esc(s.name)}</b><small>${U.esc(s.student_id)} · ${U.esc(s.status)}</small></div>
            <strong>${U.money(s.amount)}</strong>
          </a>`).join(''), '<div class="empty-card"><b>All caught up</b><span>No fee balances are pending.</span></div>');
      };
      const loadFees = async () => {
        try {
          renderFees(await Api.get('/admin/dashboard', {section:'fees'}));
        } catch (error) {
          if (error.status === 401) return;
          feeStats.forEach((key) => setStat(key, '—'));
          setDashboardContent('[data-pending-fees]', '<div class="empty-card"><b>Fee balances unavailable</b><button class="btn secondary small" type="button">Retry</button></div>');
          q('[data-pending-fees] button')?.addEventListener('click', (event) => {
            event.currentTarget.disabled = true;
            void loadFees();
          });
        }
      };
      if (Object.hasOwn(d, 'pending_fees')) renderFees(d);
      else void loadFees();

      q('[data-today-classes]')?.addEventListener('click',async(e)=>{
        const btn=e.target.closest('[data-dashboard-class]'); if(!btn)return;
        try{
          const c=await Api.get(`/classes/${btn.dataset.dashboardClass}`);
          U.modal(`${c.subject||'Course'} · ${c.class_name}`, `
            <div class="profile-card">
              <div class="right" style="justify-content:space-between;align-items:flex-start">
                <div><div class="profile-kicker">${U.esc(c.subject||'Course')}</div><h2 style="margin:4px 0">${U.esc(c.class_name)}</h2><p class="muted">${U.esc(c.batch||'')}</p></div>
                <span class="badge active">ACTIVE</span>
              </div>
              <div class="detail-grid">
                <div><small>Students</small><b>${U.esc(c.student_count||0)} / ${U.esc(c.max_students||'—')}</b></div>
                <div><small>Room</small><b>${U.esc(c.room||'—')}</b></div>
              </div>
            </div>
            <div class="profile-card"><h3>Weekly Schedule</h3>${(c.allocations||[]).map(a=>`<div class="profile-list-row"><div><b>${U.esc(a.teacher_name||'Unassigned')}</b><small>${U.esc(a.subject||c.subject||'')}</small></div><span>${U.esc(a.day)} · ${U.esc(a.start_time)}–${U.esc(a.end_time)}</span></div>`).join('')||'<div class="empty-card"><b>No schedule</b><span>This course has no active schedule allocation.</span></div>'}</div>
            <div class="right" style="justify-content:flex-end"><a class="btn secondary" href="all-classes">Open Courses</a><a class="btn primary" href="teacher-classes">Manage Schedule</a></div>`);
        }catch(x){U.toast(x.message||'Could not load course details','error')}
      });

      if (d.notifications) renderAdminDashboardNotifications(d.notifications);
      else void refreshAdminDashboardNotifications().catch(console.error);
      clearInterval(window.__rmctiAdminDashboardTimer);
      window.__rmctiAdminDashboardTimer=setInterval(()=>{
        if (!document.hidden) void refreshAdminDashboardNotifications().catch(console.error);
      },60000);
    }

    if (role === 'teacher') {
      const todaysClasses = Array.isArray(d.todays_classes) ? d.todays_classes : [];
      const recentClasswork = Array.isArray(d.recent_classwork) ? d.recent_classwork : [];

      // Set every teacher stat explicitly. This avoids one missing API key
      // preventing a card from displaying its value.
      setStat('total_students', Number.isFinite(Number(d.total_students)) ? Number(d.total_students) : 0);
      setStat('total_classes', Number.isFinite(Number(d.total_classes)) ? Number(d.total_classes) : 0);
      setStat('pending_homework', Number.isFinite(Number(d.pending_homework)) ? Number(d.pending_homework) : 0);
      setStat('today_classes_count', todaysClasses.length);

      document.querySelectorAll('[data-teacher-name]').forEach((el) => {
        el.textContent = d.teacher?.name || 'Teacher';
        el.classList.remove('loading');
      });
      const dateNode=q('[data-dashboard-date]');
      if(dateNode) dateNode.textContent=U.date(U.today());

      const todayRows=todaysClasses.map((c) => {
        const now=new Date();
        const toMinutes=(v)=>{const [h,m]=String(v||'').split(':').map(Number);return (h*60)+(m||0);};
        const mins=now.getHours()*60+now.getMinutes(), st=toMinutes(c.start_time), et=toMinutes(c.end_time);
        const status=mins<st?'UPCOMING':mins<=et?'ONGOING':'COMPLETED';
        const cls=status.toLowerCase();
        return `<article class="today-class-row teacher-today-row"><span class="today-time">${U.esc(U.time(c.start_time))}<small>${U.esc(U.time(c.end_time))}</small></span><span class="today-class-copy"><b>${U.esc(c.subject||'Course')}</b><small>${U.esc(c.class_name||'')} · ${U.esc(c.batch||'')}</small><small>${U.esc(c.room||'No room')}</small></span><span class="badge ${cls}">${status}</span></article>`;
      }).join('');
      const todayFallback='<div class="empty-card"><b>No classes today</b><span>There are no scheduled classes for you today.</span></div>';
      setDashboardContent('[data-today-classes]', todayRows, todayFallback);
      setDashboardContent('[data-today]', todayRows, todayFallback);
      drawDayChart(q('[data-today-classes]'), todaysClasses);

      const recent=recentClasswork.map((x)=>`<div class="dashboard-list-row"><div><b>${U.esc(x.topic||x.title||'Classwork')}</b><small>${U.esc(x.subject||'')} · ${U.esc(x.class_name||'')} · ${U.date(x.work_date)}</small></div><span class="badge completed">UPDATED</span></div>`).join('');
      setDashboardContent('[data-teacher-recent]', recent, '<div class="empty-card"><b>No recent classwork</b><span>Your latest classwork entries will appear here.</span></div>');

      const upcoming=Array.isArray(d.upcoming_classes)?d.upcoming_classes:[];
      const upcomingHtml=upcoming.map((c)=>{
        const dt=new Date(`${c.date}T${c.start_time}:00+05:30`);
        const label=Number.isNaN(dt.getTime())?c.date:new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',weekday:'short',day:'2-digit',month:'short'}).format(dt);
        return `<article class="today-class-row teacher-today-row"><span class="today-time">${U.esc(label)}<small>${U.esc(U.time(c.start_time))}–${U.esc(U.time(c.end_time))}</small></span><span class="today-class-copy"><b>${U.esc(c.subject||'Course')}</b><small>${U.esc(c.class_name||'')} · ${U.esc(c.batch||'')}</small><small>${U.esc(c.room||'No room')}</small></span><span class="badge scheduled">UPCOMING</span></article>`;
      }).join('');
      setDashboardContent('[data-teacher-upcoming]', upcomingHtml, '<div class="empty-card"><b>No upcoming classes</b><span>No classes are scheduled for tomorrow or the next few days.</span></div>');
    }

    if (role === 'student') {
      const progress = q('[data-course-progress]');
      if (progress) {
        progress.innerHTML = (d.course_progress || []).map((course) => {
          const completed = course.status === 'completed';
          return `<li class="course-progress-message ${completed ? 'is-completed' : 'is-learning'}">` +
            `<strong>${U.esc(d.student?.name)}</strong> ${completed ? 'had completed' : 'is learning'} ` +
            `<strong>${U.esc(course.name)}</strong>.</li>`;
        }).join('');
        progress.hidden = !progress.childElementCount;
      }
      const todaysClasses = Array.isArray(d.todays_classes) ? d.todays_classes : [];
      const homework = Array.isArray(d.upcoming_homework) ? d.upcoming_homework : [];

      document.querySelectorAll('[data-student-name]').forEach((el) => {
        el.textContent = d.student?.name || 'Student';
        el.classList.remove('loading');
      });
      document.querySelectorAll('[data-student-id]').forEach((el) => {
        el.textContent = d.student?.student_id || '—';
        el.classList.remove('loading');
      });

      const todayHtml=todaysClasses.map((c) => `<div class="item"><b>${U.esc(c.subject||'Class')}</b><div>${U.esc(U.time(c.start_time))}–${U.esc(U.time(c.end_time))} · ${U.esc(c.room || 'Room not assigned')}</div></div>`).join('');
      setDashboardContent('[data-today]', todayHtml, '<div class="empty">No class today.</div>');
      drawDayChart(q('[data-today]'), todaysClasses);

      const fee = q('[data-fee]');
      if (fee) {
        const feeStatus=String(d.current_fee?.status||'N/A').toUpperCase();
        const feeClass=feeStatus==='PAID'?'paid':feeStatus==='PARTIAL'?'partial':feeStatus==='DUE'?'due':'inactive';
        fee.classList.remove('loading');
        fee.innerHTML = `<span class="badge ${feeClass}">${U.esc(feeStatus)}</span><div class="statv">${U.money(d.current_fee?.amount || 0)}</div><small class="muted">Total due including fees + fine</small>`;
      }

      const next=q('[data-next-class]');
      if(next){
        next.classList.remove('loading');
        const n=d.next_class;
        next.innerHTML=n?`<div class="item"><b>${U.esc(n.subject||'Class')}</b><div>${U.esc(n.class_name||'')} · ${U.esc(n.batch||'')}</div><div class="muted">${U.esc(n.day||'')} · ${U.esc(U.time(n.start_time))}–${U.esc(U.time(n.end_time))} · ${U.esc(n.teacher_name||'Teacher not assigned')}</div></div>`:'<div class="empty">No upcoming class.</div>';
      }

      const homeworkHtml=homework.map((h) => `<div class="item"><b>${U.esc(h.title||'Homework')}</b><div class="muted">${U.esc(h.subject||'')} · due ${U.date(h.due_date)}</div></div>`).join('');
      setDashboardContent('[data-homework]', homeworkHtml, '<div class="empty">No upcoming homework.</div>');
    }
  }

  async function teachersPage() {
    const search = q('[data-search]'); const status = q('[data-status]'); const body = q('[data-body]');
    const load = async () => {
      const rows = await Api.get('/teachers', { q: search?.value || '', status: status?.value || '' });
      fill(body, rows.map((t) => `<tr><td>${U.esc(t.teacher_id)}</td><td data-swipe-handle>${U.esc(t.name)}</td><td>${U.esc(t.gender || '—')}</td><td>${U.esc(t.phone || '—')}</td><td>${U.esc(t.email || '—')}</td><td>${U.esc([...new Set((t.classes || []).map((c) => c.subject))].join(', ') || '—')}</td><td><span class="badge ${U.esc(t.status)}">${U.esc(t.status)}</span></td><td data-swipe-actions hidden><button class="btn secondary small" data-view="${t.id}">Full Details</button> <button class="btn secondary small" data-idcard="${t.id}">ID Card</button> <button class="btn warning small" data-edit="${t.id}">Edit</button> <button class="btn danger small" data-del="${t.id}">Unregister</button></td></tr>`).join('') || tableEmpty(8));
    };
    search?.addEventListener('input', U.debounce(load)); status?.addEventListener('change', load);
    body?.addEventListener('click', async (e) => {
      const id = e.target.dataset.view || e.target.dataset.idcard || e.target.dataset.edit || e.target.dataset.del; if (!id) return;
      if (e.target.dataset.del) return adminVerifiedAction('Confirm teacher unregistration', 'Enter an administrator ID and password to confirm. The teacher becomes inactive and historical records remain.', async () => { await Api.del(`/teachers/${id}`); if (status?.value === 'active') await fold(e.target); U.toast('Teacher unregistered'); load(); });
      const t = await Api.get(`/teachers/${id}`);
      if (e.target.dataset.edit) {
        const m = U.modal('Edit teacher', `<form id="editTeacher" class="form">
          <div class="full"><label class="label">Teacher ID / Username</label><input class="input" value="${U.esc(t.teacher_id)}" disabled><small class="muted">This is the login ID and cannot be changed.</small></div>
          <div><label class="label">Full name *</label><input class="input" name="name" value="${U.esc(t.name)}" required></div>
          <div><label class="label">Gender</label><input class="input" name="gender" value="${U.esc(t.gender || '')}"></div>
          <div><label class="label">Date of Birth</label><input class="input" type="date" name="dob" value="${U.esc(t.dob || '')}"></div>
          <div><label class="label">Phone</label><input class="input" name="phone" value="${U.esc(t.phone || '')}"></div>
          <div><label class="label">Aadhaar Number</label><input class="input" name="aadhaar_number" inputmode="numeric" maxlength="12" value="${U.esc(t.aadhaar_number || '')}"></div>
          <div><label class="label">Email</label><input class="input" type="email" name="email" value="${U.esc(t.email || '')}"></div>
          <div><label class="label">Qualification</label><input class="input" name="qualification" value="${U.esc(t.qualification || '')}"></div>
          <div><label class="label">Experience</label><input class="input" name="experience" value="${U.esc(t.experience || '')}"></div>
          <div><label class="label">Joining Date</label><input class="input" type="date" name="joining_date" value="${U.esc(t.joining_date || '')}"></div>
          <div><label class="label">Status</label><select class="select" name="status"><option value="active" ${t.status === 'active' ? 'selected' : ''}>Active</option><option value="inactive" ${t.status === 'inactive' ? 'selected' : ''}>Inactive</option></select></div>
          <div class="full"><label class="label">Address</label><textarea class="textarea" name="address" rows="3">${U.esc(t.address || '')}</textarea></div>
          <div class="full"><label class="label">Profile Image</label><div class="edit-photo-picker"><div class="edit-photo-preview-wrap"><img src="${U.photoUrl(t.photo)}" alt="Teacher photo preview" class="edit-photo-preview" data-photo-preview onerror="this.onerror=null;this.src='${U.photoUrl('')}';"></div><div class="edit-photo-controls"><label class="label edit-photo-file-label">Choose new image</label><input class="input edit-photo-file" type="file" name="photo_file" accept="image/jpeg,image/png,image/webp"><label class="edit-photo-remove"><input type="checkbox" name="photo_clear" value="1"> Remove current image</label></div></div></div>
          <div class="full"><label class="label">Password</label><input class="input" type="password" name="password" autocomplete="new-password" placeholder="Leave blank to keep current password"><small class="muted">Entering a new password replaces the current password.</small></div>
          <div class="full right" style="justify-content:flex-end"><button type="button" class="btn secondary" data-close>Cancel</button><button class="btn primary" type="submit">Save changes</button></div>
        </form>`);
        const form=m.querySelector('#editTeacher');
        form.querySelector('[name="photo_clear"]')?.addEventListener('change',ev=>{const preview=form.querySelector('[data-photo-preview]');if(ev.target.checked){preview.src=U.photoUrl('');preview.classList.add('is-cleared');}else{preview.src=U.photoUrl(t.photo);preview.classList.remove('is-cleared');}});form.querySelector('[name="photo_file"]')?.addEventListener('change',ev=>{const file=ev.target.files?.[0],preview=form.querySelector('[data-photo-preview]');if(!file)return;if(!file.type.startsWith('image/'))return;const url=URL.createObjectURL(file);preview.onload=()=>URL.revokeObjectURL(url);preview.src=url;preview.classList.remove('is-cleared');const clear=form.querySelector('[name="photo_clear"]');if(clear)clear.checked=false;});
        form.onsubmit = async (ev) => {
          ev.preventDefault(); const btn=form.querySelector('button[type="submit"]'); btn.disabled=true;
          try {
            const payload=formObj(form); const file=form.querySelector('[name="photo_file"]')?.files?.[0];
            delete payload.photo_file; delete payload.photo_clear;
            if(file){const up=await Api.upload('/uploads/photo', file, 'photo', btn);payload.photo=up.photo;}
            else if(form.querySelector('[name="photo_clear"]')?.checked){payload.photo=null;}
            if(!String(payload.password||'').trim()) delete payload.password;
            await Api.put(`/teachers/${id}`,payload); await saved(btn); m.remove(); U.toast('Teacher updated'); load();
          } catch (x) { U.toast(x.message || 'Could not update teacher','error'); } finally { btn.disabled=false; }
        };
      } else if (e.target.dataset.idcard) {
        const m=U.modal('Teacher ID Card', idCard(t,'teacher')); bindIdCardDownload(m,t,'teacher');
      } else {
        window.RMCTIProfiles?.teacher(t);
      }
    });
    await load();
  }

  async function adminStudentAttendance(student) {
    let viewMonth = (() => { const [y,m]=U.today().split('-').map(Number); return new Date(y,m-1,1); })();
    const modal = U.modal(`Attendance · ${student.name}`, `
      <div class="attendance-view">
        <div class="attendance-topbar">
          <div>
            <div class="attendance-title">Monthly Attendance</div>
            <div class="muted attendance-subtitle">${U.esc(student.student_id || '')}</div>
          </div>
          <div class="attendance-nav">
            <button type="button" class="attendance-nav-btn" data-att-prev aria-label="Previous month">‹</button>
            <div class="attendance-month" data-att-month></div>
            <button type="button" class="attendance-nav-btn" data-att-next aria-label="Next month">›</button>
          </div>
        </div>
        <div class="attendance-summary">
          <div class="attendance-stat present-stat"><span class="attendance-stat-dot"></span><div><b data-att-present>0</b><span>Present</span></div></div>
          <div class="attendance-stat absent-stat"><span class="attendance-stat-dot"></span><div><b data-att-absent>0</b><span>Absent</span></div></div>
          <div class="attendance-stat no-record-stat"><span class="attendance-stat-dot"></span><div><b data-att-no-record>0</b><span>No record</span></div></div>
        </div>
        <div class="attendance-calendar-wrap">
          <div class="attendance-calendar" data-att-calendar aria-label="Monthly attendance calendar"></div>
        </div>
        <div class="attendance-legend">
          <span><i class="att-dot present"></i> Present</span>
          <span><i class="att-dot absent"></i> Absent</span>
          <span><i class="att-dot other"></i> No attendance</span>
        </div>
        <div class="attendance-day-detail" data-att-detail aria-live="polite">Select a date to view its attendance details.</div>
      </div>`);
    const monthEl=modal.querySelector('[data-att-month]'), cal=modal.querySelector('[data-att-calendar]');
    const presentEl=modal.querySelector('[data-att-present]'), absentEl=modal.querySelector('[data-att-absent]'), noRecordEl=modal.querySelector('[data-att-no-record]');
    const key=d=>`${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}`;
    const detail=modal.querySelector('[data-att-detail]');
    let request=0, records={};
    const today=U.today();
    const selectDay=(button)=>{
      cal.querySelector('[aria-pressed="true"]')?.setAttribute('aria-pressed','false');
      button.setAttribute('aria-pressed','true');
      const iso=button.dataset.attDate;
      const courses=records[iso]?.courses || [];
      const heading=new Intl.DateTimeFormat('en-IN',{weekday:'long',day:'numeric',month:'long',year:'numeric'}).format(new Date(iso+'T12:00:00'));
      detail.innerHTML=`<h3>${U.esc(heading)}</h3>${courses.length?courses.map(course=>`<div class="attendance-session"><div><b>${U.esc(course.subject||course.course)}</b><small>${U.esc([course.course,course.batch].filter(Boolean).join(' · '))}</small></div><span class="badge ${course.status==='present'?'paid':'due'}">${course.status==='present'?'Present':'Absent'}</span></div>`).join(''):`<p class="muted">${iso>today?'Upcoming date':'No attendance recorded for this date.'}</p>`}`;
    };
    cal.addEventListener('click',event=>{
      const button=event.target.closest('[data-att-date]');
      if(button)selectDay(button);
    });
    const render=async()=>{
      const version=++request;
      const month=key(viewMonth);
      monthEl.textContent=new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',month:'long',year:'numeric'}).format(viewMonth);
      fill(cal,'<div class="attendance-loading">Loading attendance…</div>');
      detail.textContent='Select a date to view its attendance details.';
      cal.setAttribute('aria-busy','true');
      for(const el of [presentEl,absentEl,noRecordEl])el.textContent='—';
      try {
        const data=await Api.get(`/students/${student.id}/attendance`,{month});
        if(version!==request || !modal.isConnected)return;
        records=data.records||{};
        const first=new Date(viewMonth.getFullYear(),viewMonth.getMonth(),1), last=new Date(viewMonth.getFullYear(),viewMonth.getMonth()+1,0);
        const start=(first.getDay()+6)%7, total=last.getDate();
        let present=0, absent=0, noRecord=0;
        let html=['Mon','Tue','Wed','Thu','Fri','Sat','Sun'].map(x=>`<div class="att-weekday">${x}</div>`).join('');
        for(let i=0;i<start;i++) html+='<div class="att-day empty-day"></div>';
        for(let n=1;n<=total;n++){
          const iso=`${month}-${String(n).padStart(2,'0')}`, rec=records[iso];
          const status=rec?.status==='present'?'present':rec?.status==='absent'?'absent':iso>today?'future':'other';
          if(status==='present') present++; else if(status==='absent') absent++; else if(status==='other') noRecord++;
          const label=status==='present'?'Present':status==='absent'?'Absent':status==='future'?'Upcoming':'No attendance record';
          html+=`<button type="button" class="att-day ${status}" data-att-date="${iso}" aria-pressed="false" ${iso===today?'aria-current="date"':''} aria-label="${iso}: ${label}" data-tip="${label}" style="--day-delay:${Math.min(n*12,240)}ms"><span class="att-date-number">${n}</span><span class="att-status-symbol" aria-hidden="true">${status==='present'?'✓':status==='absent'?'×':status==='future'?'':'·'}</span></button>`;
        }
        fill(cal,html);
        presentEl.textContent=present; absentEl.textContent=absent; noRecordEl.textContent=noRecord;
      } catch(e){ if(version===request)fill(cal,`<div class="attendance-error">${U.esc(e.message||'Could not load attendance')}</div>`); }
      finally{if(version===request)cal.removeAttribute('aria-busy');}
    };
    modal.querySelector('[data-att-prev]').onclick=()=>{viewMonth.setMonth(viewMonth.getMonth()-1);render()};
    modal.querySelector('[data-att-next]').onclick=()=>{viewMonth.setMonth(viewMonth.getMonth()+1);render()};
    await render();
  }

  async function studentsPage() {
    const search = q('[data-search]'); const status = q('[data-status]'); const body = q('[data-body]');
    let students = [];
    const currentMonth = () => { const [y,m,d]=U.today().split('-').map(Number); return new Date(y,m-1,1); };
    const applicableFee = (fees, classId) => {
      const month=currentMonth();
      const rows=(fees||[]).filter((f)=>Number(f.class_id)===Number(classId)&&f.status==='active').sort((a,b)=>String(b.effective_from||'').localeCompare(String(a.effective_from||'')));
      return rows.find((f)=>{const from=f.effective_from?new Date(`${f.effective_from}T00:00:00`):null;const to=f.effective_to?new Date(`${f.effective_to}T23:59:59`):null;return (!from||from<=month)&&(!to||to>=month);})||rows[0]||null;
    };
    const feeIsCurrent=(f)=>{if(!f)return false;const month=currentMonth();const from=f.effective_from?new Date(`${f.effective_from}T00:00:00`):null;const to=f.effective_to?new Date(`${f.effective_to}T23:59:59`):null;return (!from||from<=month)&&(!to||to>=month);};

    const load = async () => {
      students = await Api.get('/students', { q: search?.value || '', status: status?.value || '' });
      fill(body, students.map((s) => `<tr><td>${U.esc(s.student_id)}</td><td data-swipe-handle>${U.esc(s.name)}</td><td>${U.esc((s.classes || []).map((c) => c.class_name).join(', ') || '—')}</td><td>${U.esc(s.phone || '—')}</td><td>${U.esc(s.parent?.name || '—')}</td><td>${U.esc(s.parent?.phone || '—')}</td><td><span class="badge ${({PAID:'paid', DUE:'due', PARTIAL:'partial'})[s.fee_status || s.current_month_status] || 'inactive'}">${U.esc(s.fee_status || s.current_month_status || 'N/A')}</span></td><td data-swipe-actions hidden><button class="btn success small" data-allot="${s.id}">＋ Allot Class</button> <button class="btn secondary small" data-attendance="${s.id}">See Attendance</button> <button class="btn secondary small" data-view="${s.id}">Full Details</button> <button class="btn secondary small" data-idcard="${s.id}">ID Card</button> <button class="btn warning small" data-edit="${s.id}">Edit</button> <button class="btn danger small" data-del="${s.id}">Delete</button></td></tr>`).join('') || tableEmpty(8));
    };

    const openAllot = async (studentId) => {
      if(!studentId) return U.toast('Select the student row first','error');
      try {
        const [classRows, feeRows, freshStudent] = await Promise.all([Api.get('/classes',{status:'active'}),Api.get('/fee-structures'),Api.get(`/students/${studentId}`)]);
        const modal = U.modal(`Allot Class · ${freshStudent.name}`, `<form id="allotStudentForm" class="form">
          <div class="full"><label class="label">Student</label><div class="card pad"><b>${U.esc(freshStudent.name)}</b><div class="muted">${U.esc(freshStudent.student_id)} · This student is fixed for this allotment.</div></div></div>
          <div class="full"><label class="label">Course *</label><select class="select" name="class_id" data-allot-class required><option value="">Select course</option>${classRows.map((c) => { const f=applicableFee(feeRows,c.id); const current=feeIsCurrent(f); return `<option value="${c.id}">${U.esc(c.class_name)} · ${U.esc(c.batch)} · ${U.esc(c.subject)}${c.course_type==='free'?' · FREE':' · PAID'}${f ? ` · ₹${Number(f.monthly_fee).toFixed(2)}/month${current?'':' · configured fee'}` : ' · Fee structure not set'}</option>`; }).join('')}</select></div>
          <div class="full" data-class-preview><div class="empty">Select a course to see its complete details and applicable fee.</div></div>
          <div class="full right" style="justify-content:flex-end"><button type="button" class="btn secondary" data-close>Cancel</button><button class="btn primary" type="submit">Allot Class</button></div>
        </form>`);
        const classSelect=modal.querySelector('[data-allot-class]'), preview=modal.querySelector('[data-class-preview]');
        const renderPreview=()=>{
          const c=classRows.find((x)=>String(x.id)===String(classSelect.value));
          if(!c)return fill(preview,'<div class="empty">Select a course to see its complete details and applicable fee.</div>');
          const f=applicableFee(feeRows,c.id);
          const assigned=(freshStudent.classes||[]).some(x=>Number(x.class_id)===Number(c.id));
          const schedule=(c.allocations||[]).map((a)=>`${U.esc(a.day)} · ${U.esc(a.start_time)}–${U.esc(a.end_time)}${a.room?` · Room ${U.esc(a.room)}`:''}${a.teacher_name?` · ${U.esc(a.teacher_name)}`:''}`).join('<br>')||'No teacher/schedule assigned yet.';
          fill(preview,`<div class="card pad"><div class="g2"><div><b>Course</b><p>${U.esc(c.class_name)} · ${U.esc(c.batch)}</p></div><div><b>Subject</b><p>${U.esc(c.subject)}</p></div><div><b>Room</b><p>${U.esc(c.room||'—')}</p></div><div><b>Capacity</b><p>${U.esc(c.student_count)} / ${U.esc(c.max_students)}</p></div><div class="full"><b>Teacher & Schedule</b><p>${schedule}</p></div><div><b>Fee Structure</b><p class="statv">${f?U.money(f.monthly_fee):'Not set'}</p></div><div><b>Fee Effective From</b><p>${f?U.date(f.effective_from):'—'}</p></div></div>${assigned?'<p class="badge due">This student is already assigned to this course.</p>':f&&feeIsCurrent(f)?'<p class="muted">This course has an active fee structure for the current month.</p>':f?'<p class="badge due">A fee structure exists, but it is not active for the current month. The student can still be allotted.</p>':'<p class="badge due">No fee structure is configured for this course yet. The student can still be allotted.</p>'}</div>`);
        };
        classSelect.addEventListener('change',renderPreview); renderPreview();
        modal.querySelector('#allotStudentForm').addEventListener('submit',async(e)=>{e.preventDefault();const cid=Number(classSelect.value);if(!cid)return U.toast('Select a course','error');if((freshStudent.classes||[]).some(x=>Number(x.class_id)===cid))return U.toast('Student is already assigned to this course','error');const btn=e.currentTarget.querySelector('button[type="submit"]');btn.disabled=true;try{await Api.post('/student-classes',{student_id:Number(freshStudent.id),class_id:cid});modal.remove();U.toast(`${freshStudent.name} allotted to the selected course`);await load();}catch(x){U.toast(x.message,'error')}finally{btn.disabled=false;}});
      } catch (x) { U.toast(x.message || 'Could not load classes','error'); }
    };

    search?.addEventListener('input', U.debounce(load)); status?.addEventListener('change', load);
    body?.addEventListener('click', async (e) => {
      const id = e.target.dataset.view || e.target.dataset.edit || e.target.dataset.del || e.target.dataset.allot || e.target.dataset.attendance; if (!id) return;
      if (e.target.dataset.allot) return openAllot(id);
      if (e.target.dataset.attendance) { const st=students.find(x=>String(x.id)===String(id)); if(st) return adminStudentAttendance(st); }
      if (e.target.dataset.del) return adminVerifiedAction('Delete student permanently', 'This permanently deletes the student, class allotments, fee payments/receipts, attendance and complaints. This action cannot be undone.', async () => { await Api.del(`/students/${id}`); await fold(e.target); U.toast('Student deleted permanently'); await load(); });
      const st = await Api.get(`/students/${id}`);
      if (e.target.dataset.edit) {
        const m=U.modal('Edit student', `<form id="editStudent" class="form">
          <div class="full"><label class="label">Student ID / Username</label><input class="input" value="${U.esc(st.student_id)}" disabled><small class="muted">This is the login ID and cannot be changed.</small></div>
          <div><label class="label">Full name *</label><input class="input" name="name" value="${U.esc(st.name)}" required></div>
          <div><label class="label">Gender</label><input class="input" name="gender" value="${U.esc(st.gender || '')}"></div>
          <div><label class="label">Date of Birth</label><input class="input" type="date" name="dob" value="${U.esc(st.dob || '')}"></div>
          <div><label class="label">Phone</label><input class="input" name="phone" value="${U.esc(st.phone || '')}"></div>
          <div><label class="label">Aadhaar Number</label><input class="input" name="aadhaar_number" inputmode="numeric" maxlength="12" value="${U.esc(st.aadhaar_number || '')}"></div>
          <div><label class="label">School / College</label><input class="input" name="school_name" value="${U.esc(st.school_name || '')}"></div>
          <div><label class="label">Admission Date</label><input class="input" type="date" name="admission_date" value="${U.esc(st.admission_date || '')}"></div>
          <div><label class="label">Status</label><select class="select" name="status"><option value="active" ${st.status==='active'?'selected':''}>Active</option><option value="inactive" ${st.status==='inactive'?'selected':''}>Inactive</option></select></div>
          <div class="full"><label class="label">Address</label><textarea class="textarea" name="address" rows="3">${U.esc(st.address || '')}</textarea></div>
          <div class="full"><h3 style="margin:0 0 10px">Guardian / Parent</h3></div>
          <div><label class="label">Name</label><input class="input" name="parent_name" value="${U.esc(st.parent?.name || '')}"></div>
          <div><label class="label">Relationship</label><input class="input" name="parent_relationship" value="${U.esc(st.parent?.relationship || '')}"></div>
          <div><label class="label">Phone</label><input class="input" name="parent_phone" value="${U.esc(st.parent?.phone || '')}"></div>
          <div><label class="label">Email</label><input class="input" type="email" name="parent_email" value="${U.esc(st.parent?.email || '')}"></div>
          <div class="full"><label class="label">Address</label><textarea class="textarea" name="parent_address" rows="2">${U.esc(st.parent?.address || '')}</textarea></div>
          <div class="full"><label class="label">Profile Image</label><div class="edit-photo-picker"><div class="edit-photo-preview-wrap"><img src="${U.photoUrl(st.photo)}" alt="Student photo preview" class="edit-photo-preview" data-photo-preview onerror="this.onerror=null;this.src='${U.photoUrl('')}';"></div><div class="edit-photo-controls"><label class="label edit-photo-file-label">Choose new image</label><input class="input edit-photo-file" type="file" name="photo_file" accept="image/jpeg,image/png,image/webp"><label class="edit-photo-remove"><input type="checkbox" name="photo_clear" value="1"> Remove current image</label></div></div></div>
          <div class="full"><label class="label">Password</label><input class="input" type="password" name="password" autocomplete="new-password" placeholder="Leave blank to keep current password"><small class="muted">Entering a new password replaces the current password.</small></div>
          <div class="full right" style="justify-content:flex-end"><button type="button" class="btn secondary" data-close>Cancel</button><button class="btn primary" type="submit">Save changes</button></div>
        </form>`);
        const form=m.querySelector('#editStudent');
        form.querySelector('[name="photo_clear"]')?.addEventListener('change',ev=>{const preview=form.querySelector('[data-photo-preview]');if(ev.target.checked){preview.src=U.photoUrl('');preview.classList.add('is-cleared');}else{preview.src=U.photoUrl(st.photo);preview.classList.remove('is-cleared');}});form.querySelector('[name="photo_file"]')?.addEventListener('change',ev=>{const file=ev.target.files?.[0],preview=form.querySelector('[data-photo-preview]');if(!file)return;if(!file.type.startsWith('image/'))return;const url=URL.createObjectURL(file);preview.onload=()=>URL.revokeObjectURL(url);preview.src=url;preview.classList.remove('is-cleared');const clear=form.querySelector('[name="photo_clear"]');if(clear)clear.checked=false;});
        form.onsubmit=async(ev)=>{ev.preventDefault();const btn=form.querySelector('button[type="submit"]');btn.disabled=true;try{const raw=formObj(form);const file=form.querySelector('[name="photo_file"]')?.files?.[0];const payload={name:raw.name,gender:raw.gender,dob:raw.dob,phone:raw.phone,aadhaar_number:raw.aadhaar_number,school_name:raw.school_name,admission_date:raw.admission_date,status:raw.status,address:raw.address,parent:{name:raw.parent_name,relationship:raw.parent_relationship,phone:raw.parent_phone,email:raw.parent_email,address:raw.parent_address}};if(file){const up=await Api.upload('/uploads/photo', file, 'photo', btn);payload.photo=up.photo;}else if(form.querySelector('[name="photo_clear"]')?.checked){payload.photo=null;}if(String(raw.password||'').trim())payload.password=raw.password;await Api.put(`/students/${id}`,payload);await saved(btn);m.remove();U.toast('Student updated');load();}catch(x){U.toast(x.message||'Could not update student','error')}finally{btn.disabled=false;}};
      } else if (e.target.dataset.idcard) {
        const m=U.modal('Student ID Card', idCard(st,'student')); bindIdCardDownload(m,st,'student');
      } else {
        window.RMCTIProfiles?.student(st);
      }
    });
    await load();
  }

  async function allClasses() {
    const wrap=q('[data-class-list]');
    const load=async()=>{
      const rows=await Api.get('/classes',{status:'active',include_current:'1'});
      rows.sort((a,b)=>Number(!!b.is_ongoing)-Number(!!a.is_ongoing) || String(a.class_name).localeCompare(String(b.class_name)));
      fill(wrap, rows.map(c=>`<article class="class-admin-card">
        <div class="class-admin-head"><div><h3>${U.esc(c.class_name)}</h3><div class="muted">${U.esc(c.batch)} · ${U.esc(c.subject)}</div></div><span class="badge ${c.is_ongoing?'success':'active'}">${c.is_ongoing?'ONGOING NOW':'Active'}</span></div>
        <div class="class-admin-meta"><span><b>${U.esc(c.student_count)}</b> / ${U.esc(c.max_students)} Students</span><span>${U.esc(c.room||'Room not set')}</span></div>
        <div class="class-admin-schedule">${(c.allocations||[]).map(a=>`<div><b>${U.esc(a.teacher_name||'Unassigned')}</b><span>${U.esc(a.day)} · ${U.esc(a.start_time)}–${U.esc(a.end_time)}${a.room?` · ${U.esc(a.room)}`:''}</span></div>`).join('')||'<span class="muted">No teacher allocation yet.</span>'}</div>
        <div class="right" style="justify-content:flex-end;margin-top:14px"><button class="btn secondary small" data-class-attendance="${c.id}">See Attendance</button><button class="btn warning small" data-class-edit-attendance="${c.id}">Change Attendance</button><button class="btn secondary small" data-class-students="${c.id}">View Students</button><button class="btn success small" data-class-add-student="${c.id}" ${Number(c.student_count)>=Number(c.max_students)?'disabled title="Course capacity reached"':''}>＋ Add Student</button><button class="btn warning small" data-reschedule-class="${c.id}">Manage Schedule</button><button class="btn danger small" data-class-deactivate="${c.id}">Delete Class</button></div>
      </article>`).join('')||'<div class="empty">No active courses found.</div>');
    };

    const openAddStudent=async(classId)=>{
      try {
        const course=await Api.get(`/classes/${classId}`);
        if(Number(course.student_count)>=Number(course.max_students)) return U.toast('Course capacity reached','error');
        const enrolled=new Set((course.students||[]).map(student=>String(student.id)));
        const modal=U.modal(`Add Student · ${course.class_name}`, `<form class="form" data-add-course-student>
          <div class="full muted">${U.esc(course.batch)} · ${U.esc(course.subject)} · ${U.esc(course.student_count)} / ${U.esc(course.max_students)} students</div>
          <div class="full"><label class="label" for="add-course-student-select">Student</label><select class="select" id="add-course-student-select" name="student_id" required><option value="">Loading students…</option></select></div>
          <div class="full right" style="justify-content:flex-end"><button type="button" class="btn secondary" data-close>Cancel</button><button class="btn success" type="submit" disabled>Add Student</button></div>
        </form>`);
        const form=modal.querySelector('[data-add-course-student]'), select=form.elements.student_id, button=form.querySelector('button[type=submit]');
        const picker=StudentPicker.attach(select);
        picker.input.disabled=true;
        select.addEventListener('change',()=>{button.disabled=!select.value;});
        form.addEventListener('submit',async event=>{
          event.preventDefault();
          if(!select.value || button.disabled)return;
          button.disabled=true;
          try {
            await Api.post('/student-classes',{student_id:Number(select.value),class_id:Number(classId)});
          } catch(error) { U.toast(error.message||'Could not add student','error'); button.disabled=false; return; }
          await saved(button);
          modal.remove();
          U.toast('Student added to course');
          await load();
        });
        const students=await Api.get('/students',{select:'1',status:'active',limit:500});
        if(!modal.isConnected)return;
        picker.setOptions(students.filter(student=>!enrolled.has(String(student.id))).map(student=>({value:student.id,label:`${student.name} (${student.student_id})`})));
        picker.input.disabled=false;
      } catch(error) { U.toast(error.message||'Could not open student selection','error'); }
    };

    const openAttendanceHistory=async(classId, editable=false)=>{
      try{
        const c=await Api.get(`/classes/${classId}`);
        const today=new Date(); const toDefault=`${today.getFullYear()}-${String(today.getMonth()+1).padStart(2,'0')}-${String(today.getDate()).padStart(2,'0')}`; const fromDate=new Date(today); fromDate.setDate(fromDate.getDate()-29); const fromDefault=`${fromDate.getFullYear()}-${String(fromDate.getMonth()+1).padStart(2,'0')}-${String(fromDate.getDate()).padStart(2,'0')}`; let d=await Api.get(`/admin/classes/${classId}/attendance/history`,{from:fromDefault,to:toDefault});
        const m=U.modal(`${editable?'Change Attendance':'Attendance'} · ${c.class_name}`,`<div class="muted" style="margin-bottom:12px">${editable?'Select student statuses and save changes.':'View-only attendance history. No changes can be made here.'}</div><div class="form" style="margin-bottom:16px"><div><label class="label">From date</label><input class="input" type="date" data-history-from></div><div><label class="label">To date</label><input class="input" type="date" data-history-to></div><div class="full right" style="justify-content:flex-end"><button type="button" class="btn secondary small" data-history-clear>Clear</button><button type="button" class="btn primary small" data-history-filter>Filter</button></div></div><div data-history-results></div>`);
        m.querySelector('[data-history-from]').value=fromDefault; m.querySelector('[data-history-to]').value=toDefault;
        const renderHistory=(data)=>{const target=m.querySelector('[data-history-results]');target.innerHTML=(data.history||[]).map(day=>`<div class="card pad" style="margin-bottom:12px"><div class="right" style="justify-content:space-between;align-items:center"><div><b>${U.date(day.date)}</b> <span class="muted">(${U.esc(day.day)})</span>${day.start_time?` <span class="badge active">${U.esc(day.start_time)}–${U.esc(day.end_time||'')}</span>`:' <span class="muted">Legacy/unspecified session</span>'}</div><span class="badge active">Present ${day.present} · Absent ${day.absent}</span></div><div class="table" style="margin-top:10px"><table><thead><tr><th>Student</th><th>ID</th><th>Status</th></tr></thead><tbody>${(day.students||[]).map(st=>`<tr><td><b>${U.esc(st.name)}</b></td><td>${U.esc(st.student_id)}</td><td>${editable?`<select class="input" style="min-width:120px" data-admin-attendance-status data-student-id="${U.esc(st.id || '')}"><option value="present" ${st.status==='present'?'selected':''}>Present</option><option value="absent" ${st.status==='absent'?'selected':''}>Absent</option></select>`:`<span class="badge ${st.status==='present'?'paid':'due'}">${U.esc((st.status||'').toUpperCase())}</span>`}</td></tr>`).join('')}</tbody></table></div>${editable?`<div class="right" style="justify-content:flex-end;margin-top:10px"><button type="button" class="btn primary small" data-save-admin-attendance data-date="${U.esc(day.date)}" data-start="${U.esc(day.start_time||'')}" data-end="${U.esc(day.end_time||'')}">Save attendance</button></div>`:''}</div>`).join('')||'<div class="empty">No attendance records found for the selected dates.</div>';};
        renderHistory(d);
        m.querySelector('[data-history-results]')?.addEventListener('click',async(ev)=>{
          const btn=ev.target.closest('[data-save-admin-attendance]'); if(!btn)return;
          const dateValue=btn.dataset.date, start=btn.dataset.start, end=btn.dataset.end;
          if(!start||!end)return U.toast('This legacy record has no session time; choose a scheduled session with a time to edit.','error');
          const rows=[...btn.closest('.card').querySelectorAll('[data-admin-attendance-status]')].map(el=>({student_id:Number(el.dataset.studentId),status:el.value}));
          if(rows.some(x=>!x.student_id))return U.toast('Could not identify a student in this record. Reload and try again.','error');
          btn.disabled=true; try{await Api.put(`/admin/classes/${classId}/attendance`,{date:dateValue,start_time:start,end_time:end,attendance:rows});await saved(btn);U.toast('Attendance saved');d=await Api.get(`/admin/classes/${classId}/attendance/history`);renderHistory(d);}catch(e){U.toast(e.message||'Could not save attendance','error')}finally{btn.disabled=false;}
        });
        m.querySelector('[data-history-filter]')?.addEventListener('click',async()=>{try{const from=m.querySelector('[data-history-from]').value,to=m.querySelector('[data-history-to]').value;if(from&&to&&from>to)return U.toast('From date cannot be after To date','error');d=await Api.get(`/admin/classes/${classId}/attendance/history`,{from,to});renderHistory(d);}catch(e){U.toast(e.message||'Could not load attendance history','error')}});
        m.querySelector('[data-history-clear]')?.addEventListener('click',async()=>{m.querySelector('[data-history-from]').value=fromDefault;m.querySelector('[data-history-to]').value=toDefault;try{d=await Api.get(`/admin/classes/${classId}/attendance/history`,{from:fromDefault,to:toDefault});renderHistory(d);}catch(e){U.toast(e.message||'Could not load attendance history','error')}});
      }catch(e){U.toast(e.message||'Could not load attendance history','error');}
    };


    const openReschedule=async(classId)=>{
      try{
        const c=await Api.get(`/classes/${classId}`);
        const teachers=await Api.get('/teachers',{status:'active'});
        const today=U.today();
        const toLocalISO=d=>`${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;
        const getMonday=iso=>{const d=new Date(`${iso}T12:00:00`);d.setDate(d.getDate()-((d.getDay()+6)%7));return toLocalISO(d);};
        const dateAdd=(iso,n)=>{const d=new Date(`${iso}T12:00:00`);d.setDate(d.getDate()+n);return toLocalISO(d);};
        const dayName=['Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday'];
        const dateLabel=iso=>new Intl.DateTimeFormat('en-IN',{day:'2-digit',month:'short',year:'numeric'}).format(new Date(`${iso}T00:00:00`));

        let weekStart=getMonday(today);
        const m=U.modal(`Schedule Class · ${c.class_name}`,`
          <style>
            .schedule-week-picker{padding:14px;border:1px solid var(--border);border-radius:12px;background:var(--surface,transparent)}
            .schedule-week-nav{display:flex;gap:8px;flex-wrap:wrap;margin:8px 0 12px}
            .schedule-week-selected{display:flex;gap:8px;align-items:baseline;flex-wrap:wrap;padding:10px 12px;border-radius:9px;background:var(--surface-2,var(--background,transparent))}
            .schedule-week-selected b{font-size:1rem}
            .schedule-week-jump{margin-top:10px}
            .schedule-week-jump summary{cursor:pointer;color:var(--text);font-size:.9rem;padding:5px 0}
            .schedule-week-jump-row{display:grid;gap:6px;margin-top:8px}
            @media(max-width:520px){.schedule-week-nav .btn{flex:1}.schedule-week-selected{display:grid;gap:3px}}
          </style>
          <form class="form schedule-manager-form" data-reschedule-form>
            <div class="full"><label class="label">Action</label>
              <select class="select" name="kind" data-res-action>
                <option value="delete">Cancel a scheduled class</option>
                <option value="weekly_time">Change a scheduled class for this week</option>
                <option value="extra">Add an extra class</option>
              </select>
            </div>
            <div class="full schedule-manager-help" data-res-help></div>
            <div class="full schedule-week-picker">
              <label class="label" for="reschedule-week-start">Choose a week</label>
              <div class="schedule-week-nav">
                <button class="btn secondary small" type="button" data-week-back aria-label="Previous week">‹ Previous</button>
                <button class="btn secondary small" type="button" data-week-current>This week</button>
                <button class="btn secondary small" type="button" data-week-forward>Next ›</button>
              </div>
              <div class="schedule-week-selected"><span class="muted">Showing classes for</span><b data-week-range>${dateLabel(weekStart)} – ${dateLabel(dateAdd(weekStart,6))}</b></div>
              <details class="schedule-week-jump"><summary>Choose another week…</summary><div class="schedule-week-jump-row"><input class="input" id="reschedule-week-start" type="date" name="week_start" value="${weekStart}" required><small class="muted">Pick any date; we’ll show its Monday–Sunday week.</small></div></details>
            </div>
            <div data-class-date-wrap>
              <label class="label">Scheduled class</label>
              <select class="select" name="schedule_date" data-existing-class required></select>
              <small class="muted">Only classes actually scheduled on the selected week are shown.</small>
            </div>
            <div data-target-date-wrap style="display:none">
              <label class="label">New date</label>
              <input class="input" type="date" name="target_date" data-target-date required>
              <small class="muted">Choose the replacement date. Past classes can also be rescheduled.</small>
            </div>
            <div data-extra-date-wrap style="display:none">
              <label class="label">Extra class date</label>
              <input class="input" type="date" name="extra_date" data-extra-date min="${today}">
            </div>
            <div data-extra-teacher style="display:none">
              <label class="label">Teacher</label>
              <select class="select" name="teacher_id" data-extra-teacher-select><option value="">Select teacher</option>${teachers.map(x=>`<option value="${x.id}">${U.esc(x.name)} · ${U.esc(x.teacher_id)}</option>`).join('')}</select>
            </div>
            <div data-time-fields class="full g2">
              <div><label class="label">Start time</label><input class="input" type="time" name="start_time"></div>
              <div><label class="label">End time</label><input class="input" type="time" name="end_time"></div>
            </div>
            <div class="full right" style="justify-content:flex-end">
              <button class="btn secondary" type="button" data-close>Close</button>
              <button class="btn primary" type="submit">Save Change</button>
            </div>
          </form>
          <hr style="border:0;border-top:1px solid var(--border);margin:18px 0">
          <div class="schedule-manager-history"><div class="schedule-manager-section-title"><div><h3>Changes this week</h3><span class="muted">Recent one-time schedule changes</span></div></div><div data-res-list class="grid schedule-change-list"></div></div>
        `);

        const form=m.querySelector('[data-reschedule-form]');
        const action=m.querySelector('[data-res-action]');
        const weekInput=m.querySelector('[name="week_start"]');
        const existing=m.querySelector('[data-existing-class]');
        const target=m.querySelector('[data-target-date]');
        const extraDate=m.querySelector('[data-extra-date]');
        const extraDateWrap=m.querySelector('[data-extra-date-wrap]');
        const classDateWrap=m.querySelector('[data-class-date-wrap]');
        const targetWrap=m.querySelector('[data-target-date-wrap]');
        const extraTeacher=m.querySelector('[data-extra-teacher]');
        const timeFields=m.querySelector('[data-time-fields]');
        const startInput=m.querySelector('[name="start_time"]');
        const endInput=m.querySelector('[name="end_time"]');
        const help=m.querySelector('[data-res-help]');

        let scheduleRows=[];

        const renderTargetDate=()=>{
          target.removeAttribute('min');
          const row=scheduleRows.find(x=>`${x.allocation_id || 'extra'}::${x.date}`===existing.value);
          if(row){
            const next=dateAdd(row.date,1);
            target.value=next>=today ? next : today;
          }else if(!target.value){
            target.value=today;
          }
        };
        const renderExisting=()=>{
          existing.innerHTML=scheduleRows.map((x,i)=>`<option value="${x.allocation_id || 'extra'}::${x.date}" data-row-index="${i}">${dateLabel(x.date)} · ${dayName[x.day_of_week]} · ${U.esc(x.start_time)}–${U.esc(x.end_time)} · ${U.esc(x.teacher_name||'No teacher')}</option>`).join('') || '<option value="">No scheduled class on this week</option>';
          if(scheduleRows.length){
            existing.value=`${scheduleRows[0].allocation_id || 'extra'}::${scheduleRows[0].date}`;
            syncSelectedClass();
          }else{
            startInput.value='';endInput.value='';
          }
        };
        const syncSelectedClass=()=>{
          const row=scheduleRows.find(x=>`${x.allocation_id || 'extra'}::${x.date}`===existing.value);
          if(!row)return;
          startInput.value=row.start_time||'';
          endInput.value=row.end_time||'';
          const d=new Date(`${row.date}T00:00:00`);
          const next=dateAdd(row.date,1);
          target.removeAttribute('min'); target.value=next;
        };
        const loadSchedule=async()=>{
          weekStart=getMonday(weekInput.value||today);
          weekInput.value=weekStart;
          updateWeekLabel();
          try{
            scheduleRows=await Api.get(`/classes/${classId}/schedule-week`,{week_start:weekStart});
            renderExisting();
            renderTargetDate();
            if(scheduleRows.length)syncSelectedClass();
            await loadChanges();
          }catch(e){
            scheduleRows=[];
            renderExisting();
            U.toast(e.message||'Could not load weekly schedule','error');
          }
        };

        const refreshFields=()=>{
          const kind=action.value;
          const deleting=kind==='delete';
          const changing=kind==='weekly_time';
          const extra=kind==='extra';
          help.innerHTML=deleting
            ? '<div class="badge due">The selected occurrence will be cancelled only on its actual date.</div>'
            : changing
              ? '<div class="badge active">Only the selected occurrence changes. The normal weekly schedule stays unchanged.</div>'
              : '<div class="badge active">One-time class: choose the exact date and teacher. It will not change the recurring schedule.</div>';
          classDateWrap.style.display=extra?'none':'block';
          existing.required=!extra;
          targetWrap.style.display=changing?'block':'none';
          target.required=changing;
          extraDateWrap.style.display=extra?'block':'none';
          extraDate.required=extra;
          extraTeacher.style.display=extra?'block':'none';
          m.querySelector('[data-extra-teacher-select]').required=extra;
          timeFields.style.display=deleting?'none':'grid';
          startInput.required=!deleting;
          endInput.required=!deleting;
          if(!extra)syncSelectedClass();
        };

        action.addEventListener('change',refreshFields);
        existing.addEventListener('change',syncSelectedClass);
        const updateWeekLabel=()=>{
          const range=m.querySelector('[data-week-range]');
          if(range)range.textContent=`${dateLabel(weekStart)} – ${dateLabel(dateAdd(weekStart,6))}`;
        };
        const moveWeek=async(offset)=>{
          weekInput.value=dateAdd(weekStart,offset*7);
          await loadSchedule();
        };
        m.querySelector('[data-week-back]')?.addEventListener('click',()=>moveWeek(-1));
        m.querySelector('[data-week-forward]')?.addEventListener('click',()=>moveWeek(1));
        m.querySelector('[data-week-current]')?.addEventListener('click',()=>{weekInput.value=getMonday(today);loadSchedule();});
        weekInput.addEventListener('change',loadSchedule);
        extraDate.addEventListener('change',async()=>{
          if(!extraDate.value) return;
          if(extraDate.value < today){ U.toast('Extra classes cannot be scheduled in the past','error'); extraDate.value=today; }
          weekInput.value=getMonday(extraDate.value);
          // Load the selected date's week immediately so the request always sends
          // a matching week_start, including for a class later today.
          await loadSchedule();
        });

        const loadChanges=async()=>{
          try{
            const rows=await Api.get('/schedule-exceptions',{class_id:classId,week_start:weekStart});
            fill(m.querySelector('[data-res-list]'),rows.map(x=>{
              const name=x.kind==='delete'?'Cancelled':x.kind==='extra'?'Extra class':'Changed this week';
              const when=x.schedule_date?dateLabel(x.schedule_date):'';
              const move=x.target_date&&x.target_date!==x.schedule_date?` → ${dateLabel(x.target_date)}`:'';
              const time=x.start_time?` · ${x.start_time}–${x.end_time}`:'';
              return `<div class="card pad"><div><b>${name}</b><div class="muted">${when}${move}${time}</div></div><button class="btn danger small" data-res-delete="${x.id}" style="margin-top:8px">Undo</button></div>`;
            }).join('')||'<div class="empty">No changes for this week.</div>');
          }catch(e){fill(m.querySelector('[data-res-list]'),'<div class="empty">Could not load changes.</div>');}
        };

        form.addEventListener('submit',async ev=>{
          ev.preventDefault();
          const kind=action.value;
          const selected=scheduleRows.find(x=>`${x.allocation_id || 'extra'}::${x.date}`===existing.value);
          if(kind!=='extra'&&!selected)return U.toast('No scheduled class selected','error');
          if(kind==='extra'&&!extraDate.value)return U.toast('Choose the extra class date','error');
          if(kind!=='delete'&&(!startInput.value||!endInput.value||startInput.value>=endInput.value))return U.toast('Choose a valid start and end time','error');
          if(kind==='weekly_time'&&target.value===selected.date&&startInput.value===selected.start_time&&endInput.value===selected.end_time)
            return U.toast('Choose a different date or time','error');

          const payload={
            class_id:classId,
            kind,
            week_start:weekStart,
            allocation_id: selected?.allocation_id || null,
            schedule_date: kind==='extra' ? extraDate.value : selected.date,
            target_date: kind==='weekly_time' ? target.value : null,
            start_time: kind==='delete' ? null : startInput.value,
            end_time: kind==='delete' ? null : endInput.value,
            teacher_id: kind==='extra' ? Number(m.querySelector('[data-extra-teacher-select]').value) : (selected?.teacher_id || null)
          };
          const btn=form.querySelector('button[type="submit"]');
          const commitChange=async()=>{
            btn.disabled=true;
            try{
              const result=await Api.post('/schedule-exceptions',payload);
              await saved(btn);
              U.toast(result.message||'Schedule updated');
              await loadSchedule();
            }catch(x){U.toast(x.message||'Could not update schedule','error')}
            finally{btn.disabled=false;}
          };
          if(kind==='delete'){
            const selectedLabel=selected?`${dateLabel(selected.date)} · ${U.esc(selected.start_time)}–${U.esc(selected.end_time)}`:'this scheduled occurrence';
            U.confirm('Cancel Class?',`${c.class_name} · ${selectedLabel}. This class will be marked as cancelled for this date only.`,commitChange);
          }else{
            await commitChange();
          }
        });

        m.querySelector('[data-res-list]')?.addEventListener('click',async ev=>{
          const id=ev.target.closest('[data-res-delete]')?.dataset.resDelete;
          if(!id)return;
          try{await Api.del(`/schedule-exceptions/${id}`);await fold(ev.target,'.card');U.toast('Schedule change undone');await loadSchedule();}catch(x){U.toast(x.message||'Could not undo change','error')}
        });

        refreshFields();
        await loadSchedule();
      }catch(e){U.toast(e.message||'Could not open schedule manager','error')}
    };

    wrap?.addEventListener('click',async e=>{
      const attendance=e.target.closest('[data-class-attendance]')?.dataset.classAttendance, editAttendance=e.target.closest('[data-class-edit-attendance]')?.dataset.classEditAttendance, view=e.target.dataset.classStudents, del=e.target.dataset.classDeactivate, reschedule=e.target.dataset.rescheduleClass;
      const addStudent=e.target.closest('[data-class-add-student]')?.dataset.classAddStudent;
      if(addStudent)return openAddStudent(addStudent);
      if(attendance)return openAttendanceHistory(attendance, false);
      if(editAttendance)return openAttendanceHistory(editAttendance, true);
      if(reschedule)return openReschedule(reschedule);
      if(del)return adminVerifiedAction('Delete class','This permanently removes the class and its teacher/student allocations, fee structures, homework, classwork and attendance records. The class will not appear anywhere after deletion.',async()=>{await Api.del(`/classes/${del}`);await fold(e.target,'article');U.toast('Class deleted permanently');load()});
      if(!view)return;
      try{
        const c=await Api.get(`/classes/${view}`);
        const students = (c.students || []).map(s => `<tr>
          <td>${U.esc(s.student_id)}</td><td>${U.esc(s.name)}</td><td>${U.esc(s.phone || '—')}</td>
          <td><div class="right">
            <button type="button" class="btn primary small" data-complete-student-class="${s.id}">Complete</button>
            <button type="button" class="btn danger small" data-remove-student-class="${s.id}">Remove</button>
          </div></td></tr>`).join('');
        const m = U.modal(`${c.class_name} · Students`, `<div class="muted" style="margin-bottom:12px">
          ${U.esc(c.batch)} · ${U.esc(c.subject)} · ${U.esc(c.student_count)} / ${U.esc(c.max_students)} students</div>
          <div class="table"><table><thead><tr><th>Student ID</th><th>Name</th><th>Phone</th><th>Actions</th></tr></thead>
          <tbody data-class-students-body>${students || tableEmpty(4, 'No students are currently allotted.')}</tbody></table></div>`);
        m.querySelector('[data-class-students-body]').addEventListener('click', ev => {
          const button = ev.target.closest('[data-complete-student-class], [data-remove-student-class]');
          if (!button) return;
          const completed = Boolean(button.dataset.completeStudentClass);
          const sid = button.dataset.completeStudentClass || button.dataset.removeStudentClass;
          U.confirm(
            completed ? 'Mark course complete?' : 'Remove student from course?',
            completed
              ? 'This ends the active assignment and shows the course as completed on the student’s dashboard.'
              : 'This ends the active assignment and preserves the student’s account and records.',
            async () => {
              const path = `/classes/${c.id}/students/${sid}`;
              if (completed) await Api.post(`${path}/complete`, {});
              else await Api.del(path);
              await fold(button);
              m.remove();
              U.toast(completed ? 'Course marked complete' : 'Student removed from course');
              await load();
            }
          );
        });
      }catch(e){U.toast(e.message||'Could not load course','error')}
    });
    await load();
    const requestedView=new URLSearchParams(location.search).get('view');
    if(requestedView){
      try{
        const c=await Api.get(`/classes/${requestedView}`);
        U.modal(`${U.esc(c.subject||'Course')} · ${U.esc(c.class_name)}`,`<div class="profile-card"><div class="profile-kicker">${U.esc(c.subject||'Course')}</div><h2 style="margin:4px 0">${U.esc(c.class_name)}</h2><p class="muted">${U.esc(c.batch||'')}${c.room?` · ${U.esc(c.room)}`:''}</p><div class="detail-grid"><div><small>Students</small><b>${U.esc(c.student_count||0)} / ${U.esc(c.max_students||'—')}</b></div><div><small>Teachers</small><b>${U.esc(new Set((c.allocations||[]).map(a=>a.teacher_id)).size)}</b></div></div></div><div class="profile-card"><h3>Weekly Schedule</h3>${(c.allocations||[]).map(a=>`<div class="profile-list-row"><div><b>${U.esc(a.teacher_name||'Unassigned')}</b><small>${U.esc(a.day)}</small></div><span>${U.esc(a.start_time)}–${U.esc(a.end_time)}</span></div>`).join('')||'<div class="empty-card"><b>No schedule</b><span>No active teacher allocation exists for this course.</span></div>'}</div>`);
      }catch(e){U.toast(e.message||'Could not open course','error')}
    }
  }

  async function registerPage(kind) {
    const form = q('form[data-register]'); if (!form) return;
    const passwordInput=form.querySelector('[name="password"]');
    const generator=form.querySelector('[data-generate-password]');
    const makePassword=()=>{ const chars='ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789!@#$%'; const values=window.crypto?.getRandomValues?.(new Uint32Array(12)); let out=''; for(let i=0;i<12;i++) out+=chars[values?values[i]%chars.length:Math.floor(Math.random()*chars.length)]; return out; };
    generator?.addEventListener('click',()=>{ if(passwordInput){ passwordInput.value=makePassword(); passwordInput.focus(); } });
    if(kind==='student'){
      const classes=await Api.get('/classes',{status:'active'});
      const picker=q('[data-class-list]');
      fill(picker,`<button type="button" class="select registration-course-toggle" aria-expanded="false" aria-controls="registration-course-options"><span data-course-caption>Select courses</span><span aria-hidden="true">⌄</span></button>
        <div class="registration-course-options" id="registration-course-options" hidden>${classes.map(c=>`<label><input type="checkbox" name="class_ids" value="${c.id}"><span>${U.esc(c.class_name)} · ${U.esc(c.batch)} · ${U.esc(c.subject)}${c.course_type==='free'?' · FREE':' · PAID'}</span></label>`).join('')||'<div class="empty">Create a course first.</div>'}</div>`);
      const toggle=picker.querySelector('button'), options=picker.querySelector('[id="registration-course-options"]');
      const close=()=>{options.hidden=true;toggle.setAttribute('aria-expanded','false');};
      const updateCaption=()=>{const count=options.querySelectorAll('input:checked').length;picker.querySelector('[data-course-caption]').textContent=count===0?'Select courses':`${count} course${count===1?'':'s'} selected`;};
      toggle.addEventListener('click',()=>{if(!options.hidden){close();return;}options.hidden=false;toggle.setAttribute('aria-expanded','true');window.RMCTIMotion?.openFrom(options,toggle);});
      options.addEventListener('change',updateCaption);
      document.addEventListener('click',event=>{if(!picker.contains(event.target))close();});
      picker.addEventListener('keydown',event=>{if(event.key==='Escape'){close();toggle.focus();}});
      form.addEventListener('reset',()=>setTimeout(()=>{close();updateCaption();},0));
    }
    form.addEventListener('submit',async(e)=>{
      e.preventDefault();
      const data=formObj(e.currentTarget),file=q('[name="photo_file"]')?.files?.[0],submit=form.querySelector('button[type="submit"]');
      if(!String(data.password||'').trim()) return U.toast('Generate or enter a password before registering.','error');
      submit&&(submit.disabled=true);
      try{
        if(file){const up=await Api.upload('/uploads/photo', file, 'photo', submit);data.photo=up.photo;}
        delete data.photo_file;
        if(kind==='teacher'){
          const r=await Api.post('/teachers',data);
          U.modal('Teacher registered successfully',`<div class="success-panel"><p><b>Name:</b> ${U.esc(r.teacher.name)}</p><p><b>Teacher ID / Username:</b> ${U.esc(r.teacher.teacher_id)}</p><p><b>Password:</b> <span class="credential-value">${U.esc(r.credentials.temporary_password)}</span></p><p class="muted">This Teacher ID is the login username.</p></div>`);
        }else{
          data.class_ids=[...form.querySelectorAll('[name="class_ids"]:checked')].map((x)=>Number(x.value));
          data.parent={name:data.parent_name,relationship:data.parent_relationship,phone:data.parent_phone,email:data.parent_email,address:data.parent_address};
          ['parent_name','parent_relationship','parent_phone','parent_email','parent_address'].forEach((k)=>delete data[k]);
          const r=await Api.post('/students',data);
          U.modal('Student registered successfully',`<div class="success-panel"><p><b>Name:</b> ${U.esc(r.student.name)}</p><p><b>Student ID / Username:</b> ${U.esc(r.student.student_id)}</p><p><b>Password:</b> <span class="credential-value">${U.esc(r.credentials.temporary_password)}</span></p><p class="muted">This Student ID is the login username.</p></div>`);
        }
        U.toast('Registration completed successfully'); form.reset();
      }catch(x){U.toast(x.message,'error');}
      finally{submit&&(submit.disabled=false);}
    });
  }

  async function feeStructure() {
    const classSelect=q('[data-class-id]');
    const body=q('[data-body]');
    const form=q('form[data-fee-form]');
    let classes=[];

    const renderClassOptions=(selected='')=>{
      fill(classSelect,
        '<option value="">Select course / class</option>'+
        classes.map(c=>`<option value="${c.id}" ${String(c.id)===String(selected)?'selected':''}>${U.esc(c.class_name)} · ${U.esc(c.batch)} · ${U.esc(c.subject)}${c.course_type==='free'?' · FREE':' · PAID'}</option>`).join('')
      );
    };

    const load=async()=>{
      const rows=await Api.get('/fee-structures');
      fill(body,rows.map(f=>`<tr>
        <td><b>${U.esc(f.class_name)}</b></td>
        <td>${U.esc(f.batch)}</td>
        <td>${U.esc(f.subject)}</td>
        <td data-amount>${U.money(f.monthly_fee)}</td>
        <td>${U.date(f.effective_from)}</td>
        <td>${U.date(f.effective_to)}</td>
        <td><span class="badge ${U.esc(f.status)}">${U.esc(f.status)}</span></td>
        <td><button type="button" class="btn warning small" data-edit="${f.id}">Edit / Assign</button> ${f.status==='active'?`<button type="button" class="btn danger small" data-deactivate="${f.id}">Deactivate</button>`:`<button type="button" class="btn danger small" data-delete="${f.id}">Delete inactive</button>`}</td>
      </tr>`).join('')||tableEmpty(8,'No fee structures created yet.'));
    };

    try{
      classes=(await Api.get('/classes',{status:'active'})).filter(c=>c.course_type!=='free');
      renderClassOptions();
    }catch(e){
      fill(classSelect,'<option value="">Could not load courses</option>');
      throw e;
    }

    const feeFrom=form?.querySelector('[name="effective_from"]');
    if(feeFrom && !feeFrom.value) feeFrom.value=U.today();

    form?.addEventListener('submit',async e=>{
      e.preventDefault();
      const btn=form.querySelector('button[type="submit"]');
      const payload=formObj(form);
      payload.class_id=Number(payload.class_id);
      payload.monthly_fee=Number(payload.monthly_fee);
      if(!Number.isInteger(payload.class_id)||payload.class_id<=0) return U.toast('Please select a course/class','error');
      if(!Number.isFinite(payload.monthly_fee)||payload.monthly_fee<=0) return U.toast('Please enter a valid monthly fee','error');
      if(!payload.effective_from) return U.toast('Effective From is required','error');
      if(payload.effective_to && payload.effective_to<payload.effective_from) return U.toast('Effective To cannot be before Effective From','error');
      btn.disabled=true;
      try{
        await Api.post('/fee-structures',payload);
        U.toast('Fee structure assigned to the selected course/class');
        form.reset();
        renderClassOptions();
        if(feeFrom) feeFrom.value=U.today();
        await load();
      }catch(x){U.toast(x.message||'Could not create fee structure','error')}
      finally{btn.disabled=false;}
    });

    body?.addEventListener('click',async e=>{
      const id=e.target.dataset.edit||e.target.dataset.deactivate||e.target.dataset.delete;
      if(!id)return;
      if(e.target.dataset.deactivate){
        try{await Api.put(`/fee-structures/${id}`,{status:'inactive'});U.toast('Fee structure marked inactive');await load();}
        catch(x){U.toast(x.message||'Could not deactivate fee structure','error')}
        return;
      }
      if(e.target.dataset.delete){
        try{await Api.del(`/fee-structures/${id}`);await fold(e.target);U.toast('Inactive fee structure deleted');await load();}
        catch(x){U.toast(x.message||'Could not delete fee structure','error')}
        return;
      }
      try{
        const f=await Api.get(`/fee-structures/${id}`);
        const options=classes.map(c=>`<option value="${c.id}" ${String(c.id)===String(f.class_id)?'selected':''}>${U.esc(c.class_name)} · ${U.esc(c.batch)} · ${U.esc(c.subject)}${c.course_type==='free'?' · FREE':' · PAID'}</option>`).join('');
        const m=U.modal('Edit / Assign Fee Structure',`<form id="editFee" class="form">
          <div class="full"><label class="label">Course / Class *</label><select class="select" name="class_id" required><option value="">Select course / class</option>${options}</select><small class="muted">Changing this moves the fee structure to the selected course/class.</small></div>
          <div><label class="label">Monthly Fee *</label><input class="input" type="number" step="0.01" min="0.01" name="monthly_fee" value="${U.esc(f.monthly_fee)}" required></div>
          <div><label class="label">Effective From *</label><input class="input" type="date" name="effective_from" value="${U.esc(f.effective_from||'')}" required></div>
          <div><label class="label">Effective To</label><input class="input" type="date" name="effective_to" value="${U.esc(f.effective_to||'')}"></div>
          <div><label class="label">Status</label><select class="select" name="status"><option value="active" ${f.status==='active'?'selected':''}>Active</option><option value="inactive" ${f.status==='inactive'?'selected':''}>Inactive</option></select></div>
          <div class="full right"><button type="submit" class="btn primary">Save &amp; Assign</button></div>
        </form>`);
        m.querySelector('#editFee').onsubmit=async ev=>{
          ev.preventDefault();
          const btn=ev.currentTarget.querySelector('button[type="submit"]');
          const payload=formObj(ev.currentTarget);
          payload.class_id=Number(payload.class_id);
          payload.monthly_fee=Number(payload.monthly_fee);
          try{
            if(!Number.isInteger(payload.class_id)||payload.class_id<=0) throw Error('Please select a course/class');
            if(!Number.isFinite(payload.monthly_fee)||payload.monthly_fee<=0) throw Error('Please enter a valid monthly fee');
            if(payload.effective_to && payload.effective_to<payload.effective_from) throw Error('Effective To cannot be before Effective From');
            btn.disabled=true;
            await Api.put(`/fee-structures/${id}`,payload);
            await saved(btn);m.remove();U.toast('Fee structure updated and assigned');await load();
          }catch(x){U.toast(x.message||'Could not update fee structure','error');btn.disabled=false;}
        };
      }catch(x){U.toast(x.message||'Could not load fee structure','error')}
    });

    await load();
  }

  async function allocationPage() {
    const [teachers, classes, subjects] = await Promise.all([Api.get('/teachers', { status: 'active' }), Api.get('/classes', { status: 'active', include_unassigned: '1' }), Api.get('/subjects')]);
    const teacherPicker = q('[data-choose-teachers]');
    const teacherSummary = q('[data-selected-teachers]');
    const coursePicker = q('[data-choose-courses]');
    const courseSummary = q('[data-selected-courses]');
    let selectedTeacherIds = new Set();
    let selectedClassIds = new Set();

    const renderTeacherSummary = () => {
      const selected = teachers.filter(t => selectedTeacherIds.has(Number(t.id)));
      if (teacherPicker) teacherPicker.textContent = selected.length ? `Choose Teachers (${selected.length})` : 'Choose Teachers';
      if (teacherSummary) teacherSummary.textContent = selected.length ? selected.map(t => t.name).join(', ') : '0 teachers selected';
    };

    const openTeacherPicker = () => {
      const html = `<div>
        <p class="muted" style="margin-top:0">Select one or multiple teachers for this course. You can change the selection before saving.</p>
        <div style="display:grid;gap:8px">
          ${teachers.map(t => `<label class="card" style="display:flex;align-items:center;gap:10px;padding:11px;cursor:pointer">
            <input type="checkbox" value="${t.id}" data-teacher-choice ${selectedTeacherIds.has(Number(t.id))?'checked':''}>
            <span><b>${U.esc(t.name)}</b><small class="muted" style="display:block">${U.esc(t.teacher_id)}</small></span>
          </label>`).join('') || '<div class="empty">No active teachers found.</div>'}
        </div>
        <div class="right" style="justify-content:flex-end;margin-top:14px">
          <button type="button" class="btn secondary" data-close>Cancel</button>
          <button type="button" class="btn primary" data-save-teachers>Use Selected Teachers</button>
        </div>
      </div>`;
      const m = U.modal('Choose Teachers', html);
      m.querySelector('[data-save-teachers]')?.addEventListener('click', () => {
        selectedTeacherIds = new Set([...m.querySelectorAll('[data-teacher-choice]:checked')].map(x => Number(x.value)));
        if (!selectedTeacherIds.size) { U.toast('Select at least one teacher', 'error'); return; }
        m.remove();
        renderTeacherSummary();
      });
    };

    const renderCourseSummary = () => {
      const selected = classes.filter(c => selectedClassIds.has(Number(c.id)));
      if (coursePicker) coursePicker.textContent = selected.length ? `Choose Courses (${selected.length})` : 'Choose Courses';
      if (courseSummary) courseSummary.textContent = selected.length ? selected.map(c => `${c.class_name} · ${c.batch}`).join(', ') : '0 courses selected';
      const single = q('[data-class]');
      if (single && selected.length) single.value = String(selected[0].id);
    };

    const openCoursePicker = () => {
      const html = `<div>
        <p class="muted" style="margin-top:0">Select one or multiple courses. The same teachers and selected time slots will be applied to every selected course.</p>
        <div style="display:grid;gap:8px;max-height:55vh;overflow:auto">
          ${classes.map(c => `<label class="card" style="display:flex;align-items:center;gap:10px;padding:11px;cursor:pointer">
            <input type="checkbox" value="${c.id}" data-course-choice ${selectedClassIds.has(Number(c.id))?'checked':''}>
            <span><b>${U.esc(c.class_name)}</b><small class="muted" style="display:block">${U.esc(c.batch)} · ${U.esc(c.subject)}${c.room ? ` · Room ${U.esc(c.room)}` : ''}</small></span>
          </label>`).join('') || '<div class="empty">No active courses found.</div>'}
        </div>
        <div class="right" style="justify-content:flex-end;margin-top:14px">
          <button type="button" class="btn secondary" data-close>Cancel</button>
          <button type="button" class="btn primary" data-save-courses>Use Selected Courses</button>
        </div>
      </div>`;
      const m = U.modal('Choose Courses', html);
      m.querySelector('[data-save-courses]')?.addEventListener('click', () => {
        selectedClassIds = new Set([...m.querySelectorAll('[data-course-choice]:checked')].map(x => Number(x.value)));
        if (!selectedClassIds.size) { U.toast('Select at least one course', 'error'); return; }
        m.remove();
        renderCourseSummary();
        if (form?.dataset.editId) renderEditScheduleSlots();
      });
    };

    coursePicker?.addEventListener('click', openCoursePicker);
    renderCourseSummary();

    teacherPicker?.addEventListener('click', openTeacherPicker);
    renderTeacherSummary();

    const allocationForm = q('form[data-allocation-form]');
    const dayTimeList = allocationForm?.querySelector('[data-day-time-list]');
    const dayNames = ['Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday'];

    const renderDayTimes = (preset = {}) => {
      if (!dayTimeList) return;
      const checked = [...allocationForm.querySelectorAll('[name="day_of_week_multi"]:checked')].map(x => Number(x.value));
      if (!checked.length) {
        dayTimeList.innerHTML = '<div class="empty" style="padding:10px">Select at least one day above.</div>';
        return;
      }
      dayTimeList.innerHTML = checked.map(day => {
        const raw = Array.isArray(preset[day]) ? preset[day] : (preset[day] ? [preset[day]] : [{}]);
        const slots = raw.length ? raw : [{}];
        return `<div class="card pad allocation-day-time-group" data-day-group="${day}" style="display:grid;gap:8px">
          <div class="right" style="justify-content:space-between;align-items:center">
            <div><b>${dayNames[day]}</b><div class="muted" style="font-size:11px">Add multiple recurring sessions on this day if needed.</div></div>
            <button type="button" class="btn secondary small" data-add-day-slot="${day}">＋ Add another time</button>
          </div>
          <div data-day-slots="${day}" style="display:grid;gap:8px">
            ${slots.map((slot,i) => `<div class="allocation-slot" data-slot-row="${day}" style="display:grid;grid-template-columns:minmax(120px,1fr) minmax(120px,1fr) auto;gap:8px;align-items:end">
              <div><label class="label">Start</label><input class="input" type="time" data-day-start="${day}" value="${U.esc(slot?.start || '')}" required></div>
              <div><label class="label">End</label><input class="input" type="time" data-day-end="${day}" value="${U.esc(slot?.end || '')}" required></div>
              <button type="button" class="btn danger small" data-remove-day-slot="${day}" ${slots.length===1?'disabled':''}>Remove</button>
            </div>`).join('')}
          </div>
        </div>`;
      }).join('');
    };

    const captureDayTimes = () => {
      const state = {};
      dayTimeList?.querySelectorAll('[data-day-slots]').forEach(group => {
        const day = Number(group.dataset.daySlots);
        state[day] = [...group.querySelectorAll('[data-slot-row]')].map(row => ({
          start: row.querySelector('[data-day-start]')?.value || '',
          end: row.querySelector('[data-day-end]')?.value || ''
        }));
      });
      return state;
    };

    allocationForm?.querySelectorAll('[name="day_of_week_multi"]').forEach(cb => cb.addEventListener('change', () => {
      renderDayTimes(captureDayTimes());
    }));

    dayTimeList?.addEventListener('click', async e => {
      const addDay = e.target.closest('[data-add-day-slot]')?.dataset.addDaySlot;
      const removeDay = e.target.closest('[data-remove-day-slot]')?.dataset.removeDaySlot;
      if (addDay !== undefined) {
        const state = captureDayTimes();
        state[Number(addDay)] = [...(state[Number(addDay)] || []), {}];
        renderDayTimes(state);
        return;
      }
      if (removeDay !== undefined) {
        const slot = e.target.closest('[data-slot-row]');
        const slots = slot.parentElement;
        if (slots.children.length < 2 || slots.querySelector('[inert]')) return;
        await window.RMCTIMotion.collapse(slot);
        if (slots.children.length === 1) slots.querySelector('[data-remove-day-slot]').disabled = true;
      }
    });

    renderDayTimes();

    const courseManager = document.createElement('div');
    courseManager.className='card pad';
    courseManager.style.marginTop='16px';
    courseManager.innerHTML='<div class="right" style="justify-content:space-between;align-items:center"><div><h3 style="margin:0">Manage Courses</h3><p class="muted" style="margin:4px 0 0">Edit course name, subject, batch and room, or delete a created course.</p></div></div><div data-course-manager-list class="grid" style="margin-top:12px"></div>';
    q('[data-class-form]')?.closest('.grid')?.insertAdjacentElement('afterend',courseManager);
    const renderCourseManager=()=>{
      fill(courseManager.querySelector('[data-course-manager-list]'),classes.map(c=>`<div class="card pad" style="border:1px solid var(--border)"><b>${U.esc(c.class_name)} · ${U.esc(c.batch)}</b><div class="muted">${U.esc(c.subject)} · ${U.esc(c.room||'No room')}</div><div class="right" style="justify-content:flex-end;margin-top:8px"><button type="button" class="btn warning small" data-edit-course="${c.id}">Edit Course</button><button type="button" class="btn danger small" data-delete-course="${c.id}">Delete</button></div></div>`).join('')||'<div class="empty">No courses created yet.</div>');
    };
    renderCourseManager();

    /* Weekly calendar with date-specific schedule changes. */
    const calendarPanel=q('[data-schedule-calendar]');
    const listPanel=document.querySelector('.schedule-list-panel');
    let calendarWeek=(() => {
      const [y,m,d]=U.today().split('-').map(Number);
      const x=new Date(y,m-1,d); x.setDate(x.getDate()-(x.getDay()+6)%7);
      return `${x.getFullYear()}-${String(x.getMonth()+1).padStart(2,'0')}-${String(x.getDate()).padStart(2,'0')}`;
    })();
    let calendarRows=[];
    let calendarChanges=[];
    let calendarRequest=0;
    let calendarView='calendar';
    const dateShift=(iso,delta)=>{
      const [y,m,d]=iso.split('-').map(Number), x=new Date(y,m-1,d);
      x.setDate(x.getDate()+delta);
      return `${x.getFullYear()}-${String(x.getMonth()+1).padStart(2,'0')}-${String(x.getDate()).padStart(2,'0')}`;
    };
    const prettyWeek=(ws)=>`${U.date(ws)} – ${U.date(dateShift(ws,6))}`;
    const classMap=new Map(classes.map(c=>[Number(c.id),c]));
    const teacherMap=new Map(teachers.map(t=>[Number(t.id),t]));

    const renderCalendar=()=>{
      if(calendarView!=='calendar')return;
      const body=q('[data-schedule-calendar-body]'); if(!body)return;
      const course=String(q('[data-calendar-course]')?.value||'');
      const teacher=String(q('[data-calendar-teacher]')?.value||'');
      const filtered=calendarRows.filter(r=>
        (!course || String(r.class_id)===course) &&
        (!teacher || String(r.teacher_id)===teacher)
      );
      // Stack each day's classes in chronological order.
      const slots=new Map();
      for(const row of filtered){
        if(!slots.has(row.date))slots.set(row.date,[]);
        slots.get(row.date).push(row);
      }
      for(const rows of slots.values())rows.sort((a,b)=>a.start_time.localeCompare(b.start_time, 'en', {numeric:true}) || a.class_name.localeCompare(b.class_name));
      const dayNames=['Mon','Tue','Wed','Thu','Fri','Sat','Sun'];
      const today=U.today();
      if(!filtered.length){
        body.innerHTML='<div class="empty-card"><b>No classes this week</b><span>Try another week or change the filters.</span></div>';
        return;
      }
      body.innerHTML=`<div class="schedule-week-grid">
        ${dayNames.map((label,i)=>`
        <div data-drop-date="${dateShift(calendarWeek,i)}" class="schedule-day-column ${dateShift(calendarWeek,i)===today?'today':''}">
          <div class="schedule-day-head"><b>${label}</b><small>${U.date(dateShift(calendarWeek,i)).slice(0,5)}</small></div>
          <div class="schedule-day-items">${(slots.get(dateShift(calendarWeek,i))||[]).map(r=>{
            const isToday=r.date===today;
            let status='scheduled';
            if(isToday){
              const now=new Date();
              const [sh,sm]=r.start_time.split(':').map(Number),[eh,em]=r.end_time.split(':').map(Number);
              const st=new Date(),et=new Date();st.setHours(sh,sm,0,0);et.setHours(eh,em,0,0);
              if(now>et)status='completed'; else if(now>=st&&now<=et)status='ongoing';
            }
            const movable=r.allocation_id!=null || r.extra_id!=null;
            return `<button type="button" class="calendar-class-item" draggable="${movable}" data-calendar-class="${U.esc(r.class_id)}" data-calendar-allocation="${U.esc(r.allocation_id ?? '')}" data-extra-id="${U.esc(r.extra_id ?? '')}" data-calendar-date="${U.esc(r.date)}" data-tip="${U.esc([r.class_name,r.batch,r.teacher_name,r.room].filter(Boolean).join(' · '))}">
              <span class="calendar-class-time">${U.esc(U.time(r.start_time))} – ${U.esc(U.time(r.end_time))}</span>
              <span class="calendar-class-copy"><b>${U.esc(r.subject||'')}</b><small>${U.esc(r.class_name||'')} · ${U.esc(r.teacher_name||'Unassigned')}</small></span>
              <span class="badge ${status}">${r.extra_id?'EXTRA · ':''}${status.toUpperCase()}</span>
              ${movable?'<span class="calendar-grip" aria-hidden="true">⠿</span>':''}
            </button>`;
          }).join('') || '<div class="calendar-empty">No classes</div>'}</div>
        </div>`).join('')}</div>`;
    };
    const renderChanges=()=>{
      const body=q('[data-schedule-calendar-body]'); if(!body)return;
      const labels={delete:'Cancelled',weekly_time:'Changed this week',extra:'Extra class',reschedule:'Rescheduled'};
      body.innerHTML=calendarChanges.length?`<div class="schedule-changes-list">${calendarChanges.map(x=>{
        const c=classMap.get(Number(x.class_id)); const t=teacherMap.get(Number(x.teacher_id));
        return `<div class="schedule-change-row"><div class="schedule-change-icon">${x.kind==='delete'?'✕':x.kind==='extra'?'＋':'↔'}</div><div><b>${U.esc(c?.class_name||'Course')}</b><small>${U.esc(c?.subject||'')} · ${U.esc(c?.batch||'')}</small><small>${U.esc(labels[x.kind]||x.kind)}${x.schedule_date?` · ${U.date(x.schedule_date)}`:''}${x.target_date?` → ${U.date(x.target_date)}`:''}${x.start_time?` · ${U.esc(U.time(x.start_time))}–${U.esc(U.time(x.end_time||''))}`:''}${t?` · ${U.esc(t.name)}`:''}</small></div></div>`;
      }).join('')}</div>`:'<div class="empty-card"><b>No schedule changes</b><span>There are no exceptions for this week.</span></div>';
    };
    const loadCalendar=async()=>{
      if(!calendarPanel)return;
      const request=++calendarRequest;
      calendarBody.inert=true;
      calendarBody.setAttribute('aria-busy','true');
      q('[data-week-label]') && (q('[data-week-label]').textContent=prettyWeek(calendarWeek));
      try{
        const packs=await Api.get('/admin/schedule-calendar',{week_start:calendarWeek});
        if(request!==calendarRequest)return;
        calendarRows=(packs||[]).flatMap(({class_id,class_name,batch,subject,room,schedule})=>(schedule||[]).map(r=>({...r,class_id,class_name,batch,subject,room})));
        calendarChanges=(packs||[]).flatMap(({class_id,changes})=>(changes||[]).map(x=>({...x,class_id})));
        setCalendarView(calendarView);
      }catch(error){
        if(request!==calendarRequest)return;
        calendarRows=[];calendarChanges=[];
        fill(q('[data-schedule-calendar-body]'),`<div class="empty-card"><b>Calendar unavailable</b><span>${U.esc(error.message||'Could not load the weekly schedule.')}</span></div>`);
      }finally{
        if(request===calendarRequest){
          calendarBody.inert=false;
          calendarBody.removeAttribute('aria-busy');
        }
      }
    };
    const setCalendarView=(view)=>{
      calendarView=view;
      calendarPanel.querySelector('[data-calendar-help]').hidden=view!=='calendar';
      calendarPanel?.querySelectorAll('[data-schedule-view]').forEach(b=>b.classList.toggle('active',b.dataset.scheduleView===view));
      if(listPanel)listPanel.style.display=view==='list'?'block':'none';
      const body=q('[data-schedule-calendar-body]');
      if(body)body.style.display=view==='list'?'none':'block';
      if(view==='changes')renderChanges();
      else if(view==='calendar')renderCalendar();
    };
    calendarPanel?.querySelector('[data-calendar-course]')?.replaceChildren(new Option('All courses',''),...classes.map(c=>new Option(`${c.class_name} · ${c.batch}`,c.id)));
    calendarPanel?.querySelector('[data-calendar-teacher]')?.replaceChildren(new Option('All teachers',''),...teachers.map(t=>new Option(`${t.name} · ${t.teacher_id}`,t.id)));
    calendarPanel?.querySelector('[data-week-prev]')?.addEventListener('click',()=>{calendarWeek=dateShift(calendarWeek,-7);loadCalendar()});
    calendarPanel?.querySelector('[data-week-next]')?.addEventListener('click',()=>{calendarWeek=dateShift(calendarWeek,7);loadCalendar()});
    calendarPanel?.querySelector('[data-week-today]')?.addEventListener('click',()=>{calendarWeek=(()=>{const [y,m,d]=U.today().split('-').map(Number),x=new Date(y,m-1,d);x.setDate(x.getDate()-(x.getDay()+6)%7);return `${x.getFullYear()}-${String(x.getMonth()+1).padStart(2,'0')}-${String(x.getDate()).padStart(2,'0')}`})();loadCalendar()});
    calendarPanel?.querySelector('[data-calendar-course]')?.addEventListener('change',renderCalendar);
    calendarPanel?.querySelector('[data-calendar-teacher]')?.addEventListener('change',renderCalendar);
    calendarPanel?.querySelectorAll('[data-schedule-view]').forEach(btn=>btn.addEventListener('click',()=>setCalendarView(btn.dataset.scheduleView)));
    const openAllocationDetails=async(row)=>{
      if(!row || (row.allocation_id==null && !row.extra_id)) return;
      const c=classMap.get(Number(row.class_id));
      if(!c)return;
      const dayNameFull=['Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday'];
      const exactDate=row.date;
      const exactDay=dayNameFull[(new Date(`${exactDate}T00:00:00`).getDay()+6)%7];
      const dateText=U.date(exactDate);
      const weekly=(c.allocations||[]).map(a=>`
        <div class="profile-list-row">
          <div><b>${U.esc(a.teacher_name||'Unassigned')}</b><small>${U.esc(a.day)}</small></div>
          <span>${U.esc(U.time(a.start_time))}–${U.esc(U.time(a.end_time))}</span>
        </div>`).join('') || '<div class="empty-card"><b>No allocation</b><span>No active weekly allocation exists for this course.</span></div>';

      const m=U.modal(`${U.esc(c.class_name)} · Schedule`,`
        <div class="profile-card">
          <div class="profile-kicker">${U.esc(c.subject||'Course')}</div>
          <h2 style="margin:4px 0">${U.esc(c.class_name)}</h2>
          <p class="muted">${U.esc(c.batch||'')}${c.room?` · Room ${U.esc(c.room)}`:''}</p>
          <div class="detail-grid">
            <div><small>Course</small><b>${U.esc(c.class_name)}</b></div>
            <div><small>Batch</small><b>${U.esc(c.batch||'—')}</b></div>
            <div><small>Exact date</small><b>${U.esc(dateText)}</b></div>
            <div><small>Day</small><b>${U.esc(exactDay)}</b></div>
            <div><small>Start time</small><b>${U.esc(U.time(row.start_time))}</b></div>
            <div><small>End time</small><b>${U.esc(U.time(row.end_time))}</b></div>
            <div><small>Teacher</small><b>${U.esc(row.teacher_name||'Unassigned')}</b></div>
            <div><small>Room</small><b>${U.esc(row.room||'Not set')}</b></div>
          </div>
        </div>
        <div class="profile-card">
          <h3>Move this week’s class</h3>
          <div class="move-days">${dayNameFull.map((name,i)=>{
            const date=dateShift(calendarWeek,i);
            return `<button type="button" class="btn small secondary" data-move-day="${date}">${name.slice(0,3)} ${date.slice(-2)}</button>`;
          }).join('')}</div>
        </div>
        <div class="profile-card">
          <h3>Existing weekly allocations</h3>
          ${weekly}
        </div>
        ${row.extra_id?'':`<div class="right" style="justify-content:flex-end;gap:8px">
          <button type="button" class="btn danger" data-calendar-delete-allocation="${U.esc(row.allocation_id)}">Delete allocation</button>
          <button type="button" class="btn primary" data-calendar-edit-allocation="${U.esc(row.allocation_id)}">Edit Schedule</button>
        </div>`}`);

      m.querySelectorAll('[data-move-day]').forEach(day=>day.onclick=()=>{
        m.remove();moveClass(row,day.dataset.moveDay);
      });
      m.querySelector('[data-calendar-delete-allocation]')?.addEventListener('click',()=>{
        U.confirm('Delete allocation?',`Delete the recurring ${U.esc(c.class_name)} allocation for ${U.esc(row.teacher_name||'this teacher')} on ${U.esc(exactDay)} at ${U.esc(U.time(row.start_time))}–${U.esc(U.time(row.end_time))}? This does not delete the course or students.`,async()=>{
          try{
            await Api.del(`/teacher-classes/${row.allocation_id}`);
            m.remove();
            await window.RMCTIMotion.collapse([...calendarPanel.querySelectorAll('[data-calendar-allocation]')].filter(el => el.dataset.calendarAllocation === String(row.allocation_id)));
            U.toast('Allocation deleted');
            await loadCalendar();
            await load();
          }catch(x){U.toast(x.message||'Could not delete allocation','error')}
        });
      });
      m.querySelector('[data-calendar-edit-allocation]')?.addEventListener('click',()=>{
        m.remove();
        location.href=`teacher-classes?edit_allocation=${encodeURIComponent(row.allocation_id)}`;
      });
    };

    let draggedClass=null;
    let dragFinished=0;
    const calendarBody=q('[data-schedule-calendar-body]');
    const classForCard=item=>item && calendarRows.find(row=>String(row.allocation_id??'')===item.dataset.calendarAllocation &&
      String(row.extra_id??'')===item.dataset.extraId &&
      row.date===item.dataset.calendarDate && String(row.class_id)===item.dataset.calendarClass);
    const clearDrop=()=>calendarBody?.querySelector('.drop-target')?.classList.remove('drop-target');
    const highlightDrop=column=>{
      if(column?.classList.contains('drop-target'))return;
      clearDrop();
      column?.classList.add('drop-target');
    };
    const moveClass=(row,targetDate)=>{
      const week=calendarWeek;
      const modal=U.modal('Move class',`<form class="form" data-move-class>
        <div class="full"><b>${U.esc(row.class_name)} · ${U.esc(row.subject)}</b><p>${U.esc(row.teacher_name||'Assigned teacher')}</p>
        <p>Move to <b>${U.esc(new Date(targetDate+'T12:00:00').toLocaleDateString('en-IN',{weekday:'long',day:'numeric',month:'long',year:'numeric'}))}</b></p>
        <small class="muted">${row.extra_id?'Choose a future time this week. Extra classes with attendance cannot be moved.':'This change applies to this week. The regular timetable resumes next week. Existing attendance for the moved session may be cleared.'}</small></div>
        <div><label class="label">Start time</label><input class="input" type="time" name="start_time" value="${U.esc(row.start_time)}" required></div>
        <div><label class="label">End time</label><input class="input" type="time" name="end_time" value="${U.esc(row.end_time)}" required></div>
        <p class="full error-text" data-move-error role="alert"></p>
        <div class="full right"><button type="button" class="btn secondary" data-close>Cancel</button><button type="submit" class="btn primary">Save time</button></div>
      </form>`);
      modal.querySelector('form').onsubmit=async event=>{
        event.preventDefault();
        const form=event.currentTarget, data=formObj(form),error=form.querySelector('[data-move-error]'),button=form.querySelector('[type=submit]');
        if(button.disabled)return;
        error.textContent='';
        if(data.start_time>=data.end_time){error.textContent='End time must be after start time.';return;}
        if(targetDate===row.date && data.start_time===row.start_time && data.end_time===row.end_time){
          error.textContent='Choose a different day or time.';return;
        }
        button.disabled=true;
        try{
          await Api.post('/schedule-exceptions',{class_id:row.class_id,allocation_id:row.allocation_id,teacher_id:row.teacher_id,
            week_start:week,kind:row.extra_id?'move_extra':'weekly_time',extra_id:row.extra_id,schedule_date:row.date,target_date:targetDate,...data});
          await saved(button);
          modal.remove();await loadCalendar();U.toast('Class moved for this week');
        }catch(errorResponse){error.textContent=errorResponse.message||'Could not move the class';}
        finally{button.disabled=false;}
      };
    };
    // Reserve only the grip for touch dragging so the rest of the grid can pan.
    let touchMove;
    calendarBody?.addEventListener('pointerdown',event=>{
      if(event.pointerType==='mouse'||!event.isPrimary||!event.target.closest('.calendar-grip'))return;
      const item=event.target.closest('[data-calendar-allocation]');
      const row=classForCard(item);
      if(!row)return;
      touchMove={row,item,id:event.pointerId,x:event.clientX,y:event.clientY};
      calendarBody.setPointerCapture(event.pointerId);
    });
    const touchDay=event=>document.elementFromPoint(event.clientX,event.clientY)?.closest('[data-drop-date]');
    calendarBody?.addEventListener('pointermove',event=>{
      if(touchMove?.id!==event.pointerId)return;
      if(!touchMove.started && Math.hypot(event.clientX-touchMove.x,event.clientY-touchMove.y)<7)return;
      touchMove.started=true;
      touchMove.item.classList.add('moving');
      const rect=calendarBody.getBoundingClientRect();
      if(event.clientX>rect.right-30)calendarBody.scrollLeft+=14;
      else if(event.clientX<rect.left+85)calendarBody.scrollLeft-=14;
      highlightDrop(touchDay(event));
    });
    const finishTouch=event=>{
      if(touchMove?.id!==event.pointerId)return;
      const {item,row,started}=touchMove;
      touchMove=null;
      clearDrop();
      item.classList.remove('moving');
      dragFinished=Date.now();
      if(event.type!=='pointerup'||!item.isConnected)return;
      const day=touchDay(event);
      if(!started)openAllocationDetails(row);
      else if(day)moveClass(row,day.dataset.dropDate);
    };
    for(const type of ['pointerup','pointercancel','lostpointercapture'])calendarBody?.addEventListener(type,finishTouch);
    calendarBody?.addEventListener('dragstart',event=>{
      if(touchMove){event.preventDefault();return;}
      const item=event.target.closest('[data-calendar-allocation]');
      draggedClass=classForCard(item);
      if(!draggedClass?.allocation_id&&!draggedClass?.extra_id){event.preventDefault();return;}
      event.dataTransfer.effectAllowed='move';
      event.dataTransfer.setData('text/plain',String(draggedClass.allocation_id??draggedClass.extra_id));
    });
    calendarBody?.addEventListener('dragover',event=>{
      const column=event.target.closest('[data-drop-date]');
      if(!draggedClass||!column)return;
      event.preventDefault();event.dataTransfer.dropEffect='move';
      highlightDrop(column);
    });
    calendarBody?.addEventListener('drop',event=>{
      const column=event.target.closest('[data-drop-date]');
      if(!draggedClass||!column)return;
      event.preventDefault();
      const row=draggedClass;draggedClass=null;clearDrop();dragFinished=Date.now();
      moveClass(row,column.dataset.dropDate);
    });
    calendarBody?.addEventListener('dragend',()=>{draggedClass=null;clearDrop();dragFinished=Date.now();});

    calendarPanel?.querySelector('[data-schedule-calendar-body]')?.addEventListener('click',async e=>{
      if(Date.now()-dragFinished<350)return;
      const btn=e.target.closest('[data-calendar-class]'); if(!btn)return;
      const row=classForCard(btn);
      if(row){await openAllocationDetails(row);return;}
      const c=classMap.get(Number(btn.dataset.calendarClass)); if(!c)return;
      U.modal(`${U.esc(c.subject||'Course')} · ${U.esc(c.class_name)}`,`<div class="profile-card"><div class="profile-kicker">${U.esc(c.subject||'Course')}</div><h2 style="margin:4px 0">${U.esc(c.class_name)}</h2><p class="muted">${U.esc(c.batch)}${c.room?` · ${U.esc(c.room)}`:''}</p><div class="detail-grid"><div><small>Students</small><b>${U.esc(c.student_count||0)} / ${U.esc(c.max_students||'—')}</b></div><div><small>Teachers</small><b>${U.esc(new Set((c.allocations||[]).map(a=>a.teacher_id)).size)}</b></div></div></div><div class="profile-card"><h3>Weekly allocation</h3>${(c.allocations||[]).map(a=>`<div class="profile-list-row"><div><b>${U.esc(a.teacher_name||'Unassigned')}</b><small>${U.esc(a.day)}</small></div><span>${U.esc(a.start_time)}–${U.esc(a.end_time)}</span></div>`).join('')||'<div class="empty-card"><b>No allocation</b><span>No active teacher allocation exists for this course.</span></div>'}</div>`);
    });
    setCalendarView('calendar');
    loadCalendar();

    courseManager.addEventListener('click',async e=>{
      const edit=e.target.closest('[data-edit-course]')?.dataset.editCourse;
      const del=e.target.closest('[data-delete-course]')?.dataset.deleteCourse;
      if(del){return adminVerifiedAction('Delete course','This permanently removes the course and its allocations, student assignments, fee structures and course records.',async()=>{await Api.del(`/classes/${del}`);await fold(e.target,'.card');U.toast('Course deleted');location.reload();});}
      if(!edit)return;
      const c=classes.find(x=>String(x.id)===String(edit)); if(!c)return;
      const m=U.modal('Edit Course',`<form class="form" id="editCourseForm">
        <div><label class="label">Course Name</label><input class="input" name="class_name" value="${U.esc(c.class_name)}" required></div>
        <div><label class="label">Batch</label><input class="input" name="batch" value="${U.esc(c.batch)}" required></div>
        <div><label class="label">Subject Name</label><input class="input" name="subject_name" value="${U.esc(c.subject)}" required></div>
        <div><label class="label">Room</label><input class="input" name="room" value="${U.esc(c.room||'')}"></div>
        <div><label class="label">Max Students</label><input class="input" type="number" min="1" name="max_students" value="${U.esc(c.max_students)}" required></div><div><label class="label">Course Type</label><select class="select" name="course_type"><option value="paid" ${c.course_type!=='free'?'selected':''}>Paid Course</option><option value="free" ${c.course_type==='free'?'selected':''}>Free Course</option></select></div>
        <div class="full right"><button type="button" class="btn secondary" data-close>Cancel</button><button class="btn primary" type="submit">Save Course</button></div>
      </form>`);
      m.querySelector('#editCourseForm').onsubmit=async ev=>{ev.preventDefault();const btn=ev.currentTarget.querySelector('button[type="submit"]');btn.disabled=true;try{await Api.put(`/classes/${edit}`,formObj(ev.currentTarget));await saved(btn);m.remove();U.toast('Course updated');location.reload();}catch(x){U.toast(x.message||'Could not update course','error');btn.disabled=false;}};
    });

    fill(q('[data-class]'), classes.map((c) => `<option value="${c.id}">${U.esc(c.class_name)} · ${U.esc(c.batch)} · ${U.esc(c.subject)}${c.course_type==='free'?' · FREE':' · PAID'}</option>`).join(''));
    const classForm = q('form[data-class-form]');
    classForm?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const button = classForm.querySelector('button[type="submit"]');
      try {
        const payload = formObj(classForm);
        const typed = String(payload.subject_name || '').trim().replace(/\s+/g, ' ');
        delete payload.subject_name;
        if (!typed) throw Error('Please enter a subject name');
        const existing = subjects.find((s) => String(s.name || '').trim().toLowerCase() === typed.toLowerCase());
        let subjectId = existing?.id;
        if (!subjectId) {
          const created = await Api.post('/subjects', { name: typed });
          subjectId = created.id;
          subjects.push(created);
        }
        payload.subject_id = Number(subjectId);
        if (!Number.isInteger(payload.subject_id) || payload.subject_id <= 0) throw Error('Could not create/find the subject');
        button && (button.disabled = true);
        await Api.post('/classes', payload);
        U.toast('Class created');
        classForm.reset();
        location.reload();
      } catch (x) { U.toast(x.message || 'Could not create class', 'error'); }
      finally { button && (button.disabled = false); }
    });

    const form = q('form[data-allocation-form]');
    const body = q('[data-body]');
    const editSchedulePanel = q('[data-edit-schedule-slots]');
    const editScheduleBody = q('[data-edit-schedule-slots-body]');
    const editAddPanel = q('[data-edit-schedule-add]');
    const dayNamesLong = ['Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday'];
    let allocationRows = [];
    let allocationClasses = [];

    const resetEditSchedulePanel = () => {
      if (editSchedulePanel) editSchedulePanel.style.display = 'none';
      if (editScheduleBody) editScheduleBody.innerHTML = '';
      if (editAddPanel) editAddPanel.style.display = 'none';
    };

    const currentEditClassId = () => Number([...selectedClassIds][0] || form?.querySelector('[name="class_id"]')?.value || 0);

    const renderEditScheduleSlots = () => {
      if (!editSchedulePanel || !editScheduleBody) return;
      const classId = currentEditClassId();
      if (!form?.dataset.editId || !classId) { resetEditSchedulePanel(); return; }
      const course = allocationClasses.find(c => Number(c.id) === classId);
      const slots = (course?.allocations || []).slice().sort((a,b) => (Number(a.day_of_week)-Number(b.day_of_week)) || String(a.start_time).localeCompare(String(b.start_time)));
      editSchedulePanel.style.display = '';
      if (!slots.length) {
        editScheduleBody.innerHTML = '<div class="empty-card"><b>No recurring schedule</b><span>Add a day and time below to create one.</span></div>';
      } else {
        editScheduleBody.innerHTML = slots.map(a => `<div class="card" style="display:flex;align-items:center;justify-content:space-between;gap:12px;padding:11px 12px">
          <div><b>${U.esc(a.day || dayNamesLong[Number(a.day_of_week)])}</b><div class="muted">${U.esc(a.start_time)}–${U.esc(a.end_time)}${a.teacher_name ? ` · ${U.esc(a.teacher_name)}` : ''}${a.room ? ` · Room ${U.esc(a.room)}` : ''}</div></div>
          <button type="button" class="btn danger small" data-edit-slot-delete="${U.esc(a.allocation_id)}">Delete</button>
        </div>`).join('');
      }
    };

    const refreshAllocationData = async (classIdToSelect = null) => {
      allocationClasses = await Api.get('/classes', { status: 'active', include_unassigned: '1' });
      allocationRows = allocationClasses.flatMap(c => (c.allocations || []).map(a => ({...a, class_id: c.id})));
      if (classIdToSelect) {
        selectedClassIds = new Set([Number(classIdToSelect)]);
        renderCourseSummary();
      }
      renderEditScheduleSlots();
      await Promise.all([load(),loadCalendar()]);
    };

    const load = async () => {
      const rows = await Api.get('/classes', { status: 'active' });
      allocationClasses = rows || [];
      allocationClasses.forEach(c=>classMap.set(Number(c.id),c));
      allocationRows = allocationClasses.flatMap(c => (c.allocations || []).map(a => ({...a, class_id: c.id})));
      const seen = new Set();
      const html = rows.flatMap((c) => (c.allocations || []).map((a) => {
        const firstForClass = !seen.has(c.id); seen.add(c.id);
        return `<tr><td>${U.esc(c.class_name)}</td><td>${U.esc(c.batch)}</td><td>${U.esc(c.subject)}</td><td>${U.esc(a.teacher_name || '')}</td><td>${U.esc(a.day)}</td><td>${U.esc(a.start_time)}–${U.esc(a.end_time)}</td><td>${U.esc(a.room || '')}</td><td><button class="btn warning small" data-edit-allocation="${a.allocation_id}" data-teacher="${a.teacher_pk || ''}" data-day="${a.day_of_week}" data-start="${a.start_time}" data-end="${a.end_time}" data-class-id="${c.id}">Edit</button> <button class="btn danger small" data-del="${a.allocation_id}">Deactivate allocation</button>${firstForClass?` <button class="btn danger small" data-delete-class="${c.id}">Delete class</button>`:''}</td></tr>`;
      })).join('');
      fill(body, html || tableEmpty(8));
    };

    form?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const submit = form.querySelector('button[type="submit"]');
      if (submit.disabled) return;
      submit.disabled = true;
      try {
        const id = form.dataset.editId;
        const days = [...form.querySelectorAll('[name="day_of_week_multi"]:checked')].map(x => Number(x.value));
        if (!selectedTeacherIds.size) throw Error('Choose at least one teacher');
        if (!id && !selectedClassIds.size) throw Error('Choose at least one course');
        if (!days.length) throw Error('Select at least one day');

        const daySchedules = [];
        for (const day of days) {
          const group = dayTimeList?.querySelector(`[data-day-slots="${day}"]`);
          const starts = [...(group?.querySelectorAll('[data-day-start]') || [])];
          const ends = [...(group?.querySelectorAll('[data-day-end]') || [])];
          starts.forEach((input,i) => {
            daySchedules.push({
              day,
              start_time: input.value || '',
              end_time: ends[i]?.value || ''
            });
          });
        }
        if (!daySchedules.length || daySchedules.some(x => !x.start_time || !x.end_time || x.start_time >= x.end_time)) {
          throw Error('Enter a valid start and end time for every selected session');
        }

        if (!id) {
          const payload = formObj(form);
          payload.teacher_ids = [...selectedTeacherIds];
          payload.class_ids = [...selectedClassIds];
          payload.day_schedules = daySchedules;
          delete payload.teacher_id; delete payload.start_time; delete payload.end_time;
          delete payload.class_id;
          delete payload.day_of_week_multi; delete payload.day_of_week;
          await Api.post('/teacher-classes', payload);
          U.toast(`${selectedClassIds.size} course${selectedClassIds.size===1?'':'s'} assigned to ${selectedTeacherIds.size} teacher${selectedTeacherIds.size===1?'':'s'}`);
        } else {
          // Editing remains one recurring allocation at a time.
          const payload = {
            teacher_id: Number([...selectedTeacherIds][0]),
            class_id: Number(form.querySelector('[name="class_id"]').value),
            day_of_week: daySchedules[0].day,
            start_time: daySchedules[0].start_time,
            end_time: daySchedules[0].end_time
          };
          await Api.put(`/teacher-classes/${id}`, payload);
          delete form.dataset.editId;
          form.querySelector('button[type="submit"]').textContent='Save Schedule';
          resetEditSchedulePanel();
          U.toast('Allocation updated');
        }
        await saved(submit);
        selectedTeacherIds = new Set();
        selectedClassIds = new Set();
        renderTeacherSummary();
        renderCourseSummary();
        form.reset();
        renderDayTimes();
        await Promise.all([load(),loadCalendar()]);
      } catch (x) { U.toast(x.message || 'Could not save allocation', 'error'); }
      finally { submit.disabled=false; }
    });

    const beginAllocationEdit=(a,classId)=>{
      if(!a || !a.allocation_id)return;
      const teacherPk=a.teacher_pk || a.teacher_db_id || a.teacher_id;
      const teacherId=Number(teacherPk);
      if(!Number.isFinite(teacherId) || teacherId<=0) return U.toast('Could not identify the teacher for this allocation','error');
      selectedTeacherIds = new Set([teacherId]);
      renderTeacherSummary();
      selectedClassIds = new Set([Number(classId)]);
      renderCourseSummary();
      q('[data-class]').value = String(classId);
      q('[name="day_of_week"]').value = String(a.day_of_week);
      form.querySelectorAll('[name="day_of_week_multi"]').forEach(cb=>cb.checked=Number(cb.value)===Number(a.day_of_week));
      renderDayTimes({[Number(a.day_of_week)]: {start:a.start_time, end:a.end_time}});
      form.dataset.editId = String(a.allocation_id);
      form.querySelector('button[type="submit"]').textContent = 'Update allocation';
      renderEditScheduleSlots();
      window.scrollTo({ top: 0, behavior: 'smooth' });
      const heading=form.closest('.card')?.querySelector('h3');
      if(heading) heading.textContent='Edit Schedule';
    };

    body?.addEventListener('click', async (e) => {
      const del = e.target.dataset.del; const edit = e.target.dataset.editAllocation; const deleteClass = e.target.dataset.deleteClass;
      if (deleteClass) return adminVerifiedAction('Delete class','This permanently removes the class, its allocations, fee structures, homework, classwork and attendance. It will no longer appear anywhere on the website.',async()=>{await Api.del(`/classes/${deleteClass}`);
        await window.RMCTIMotion.collapse([...body.querySelectorAll('[data-edit-allocation]')].filter(btn => btn.dataset.classId === deleteClass).map(btn => btn.closest('tr')));
        U.toast('Class deleted permanently');load();});
      if (del) { await Api.del(`/teacher-classes/${del}`); await fold(e.target); U.toast('Allocation deactivated'); await Promise.all([load(),loadCalendar()]); return; }
      if (edit) {
        beginAllocationEdit({
          allocation_id: edit,
          teacher_pk: e.target.dataset.teacher,
          day_of_week: Number(e.target.dataset.day),
          start_time: e.target.dataset.start,
          end_time: e.target.dataset.end
        }, e.target.dataset.classId);
      }
    });

    editScheduleBody?.addEventListener('click', async (e) => {
      const id = e.target.closest('[data-edit-slot-delete]')?.dataset.editSlotDelete;
      if (!id) return;
      const numericId = Number(id);
      const courseId = currentEditClassId();
      if (!numericId) return;
      const slot = allocationRows.find(a => Number(a.allocation_id) === numericId);
      if (!slot) return U.toast('Schedule slot not found', 'error');
      U.confirm('Delete schedule slot?', `Delete ${U.esc(slot.day || dayNamesLong[Number(slot.day_of_week)])} ${U.esc(slot.start_time)}–${U.esc(slot.end_time)} from this course?`, async () => {
        try {
          await Api.del(`/teacher-classes/${numericId}`);
          await fold(e.target, '.card');
          if (String(form.dataset.editId) === String(numericId)) {
            delete form.dataset.editId;
            form.querySelector('button[type="submit"]').textContent = 'Save Schedule';
          }
          await refreshAllocationData(courseId);
          U.toast('Schedule slot deleted');
        } catch (x) { U.toast(x.message || 'Could not delete schedule slot', 'error'); }
      });
    });

    q('[data-edit-add-open]')?.addEventListener('click', () => {
      if (!form?.dataset.editId) return U.toast('Open an allocation in Edit Schedule first');
      editAddPanel.style.display = '';
      q('[data-edit-add-start]')?.focus();
    });
    q('[data-edit-add-cancel]')?.addEventListener('click', () => { if (editAddPanel) editAddPanel.style.display = 'none'; });
    q('[data-edit-add-save]')?.addEventListener('click', async () => {
      const classId = currentEditClassId();
      const teacherId = Number([...selectedTeacherIds][0] || 0);
      const day = Number(q('[data-edit-add-day]')?.value);
      const start = q('[data-edit-add-start]')?.value || '';
      const end = q('[data-edit-add-end]')?.value || '';
      if (!classId || !teacherId) return U.toast('Select a course and teacher first', 'error');
      if (!start || !end || start >= end) return U.toast('Choose a valid start and end time', 'error');
      try {
        await Api.post('/teacher-classes', { teacher_ids:[teacherId], class_ids:[classId], day_schedules:[{day, start_time:start, end_time:end}] });
        if (q('[data-edit-add-start]')) q('[data-edit-add-start]').value = '';
        if (q('[data-edit-add-end]')) q('[data-edit-add-end]').value = '';
        if (editAddPanel) editAddPanel.style.display = 'none';
        await refreshAllocationData(classId);
        U.toast('Day and time added');
      } catch (x) { U.toast(x.message || 'Could not add schedule slot', 'error'); }
    });

    await load();

    const requestedAllocationId=new URLSearchParams(location.search).get('edit_allocation');
    if(requestedAllocationId){
      try{
        const allocationId=Number(requestedAllocationId);
        const rows=await Api.get('/classes',{status:'active'});
        let found=null, foundClassId=null;
        for(const c of (rows||[])){
          const a=(c.allocations||[]).find(x=>Number(x.allocation_id)===allocationId);
          if(a){found=a;foundClassId=c.id;break;}
        }
        if(found){
          beginAllocationEdit(found,foundClassId);
          U.toast('Schedule loaded for editing');
        }else{
          U.toast('Allocation not found or already deleted','error');
        }
      }catch(x){U.toast(x.message||'Could not load the requested schedule','error');}
    }
  }

  async function feePayment() {
    let allStudents = await Api.get('/students', { status: 'active', limit:500 });
    const studentSelect = q('[data-student]');
    const picker = StudentPicker.attach(studentSelect,{placeholder:'Search by name, ID or phone'});
    const filter = q('[data-fee-filter]');
    const monthInput = q('[name="month"]');
    const amountInput = q('[name="amount"]');
    const discountInput = q('[name="discount_amount"]');
    const params = new URLSearchParams(location.search);
    if (filter && params.get('filter') === 'due') filter.value = 'due';
    const requestedStudent = params.get('student');

    let currentFeeData=null;
    const feeSummary = async () => {
      try {
        const d = await Api.get('/admin/dashboard');
        const map = {collected:d.this_month_collection, discount:d.this_month_discount, pending:d.pending_fees, partial:d.partial_fees, fine:d.fine};
        const nodes = {
          collected:q('[data-fee-summary-collected]'), pending:q('[data-fee-summary-pending]'),
          partial:q('[data-fee-summary-partial]'), fine:q('[data-fee-summary-fine]'), discount:q('[data-fee-summary-discount]')
        };
        nodes.collected && (nodes.collected.textContent=U.money(map.collected||0));
        nodes.pending && (nodes.pending.textContent=U.money(map.pending||0));
        nodes.partial && (nodes.partial.textContent=U.money(map.partial||0));
        nodes.fine && (nodes.fine.textContent=U.money(map.fine||0));
        nodes.discount && (nodes.discount.textContent=U.money(map.discount||0));
      } catch (_) {}
    };
    feeSummary();
    const renderStudents = () => {
      const mode = filter?.value || 'all';
      const students = allStudents.filter((s) => {
        const status = s.fee_status || s.current_month_status;
        const matchesFilter = mode === 'all' || (mode === 'due' && (status === 'DUE' || status === 'PARTIAL')) || (mode === 'paid' && s.current_month_status === 'PAID');
        return matchesFilter;
      });
      const previous = studentSelect?.value;
      picker.setOptions(students.map(st=>({value:st.id,label:`${st.name} (${st.student_id}) · ${st.fee_status || st.current_month_status || 'N/A'}`,search:[st.phone,st.parent?.name,st.parent?.phone].filter(Boolean).join(' ')})),previous);
      return load();
    };

    let feeRequest=0;
    const load = async () => {
      const version=++feeRequest;
      currentFeeData=null;
      if (!studentSelect?.value) { currentFeeData=null; fill(q('[data-history]'), '<div class="empty">No student selected.</div>'); if(monthInput) monthInput.value=''; if(amountInput) amountInput.value=''; if(discountInput) discountInput.value='0'; return; }
      const d = await Api.get(`/fees/student/${studentSelect.value}`); if(version!==feeRequest)return; currentFeeData=d;
      fill(q('[data-history]'), `<div class="fee-timeline">${(d.history || []).map((h) => `<div class="fee-timeline-item ${String(h.status||'').toLowerCase()}"><div class="fee-timeline-marker">${h.status === 'PAID' ? '✓' : h.status === 'PARTIAL' ? '◐' : '!'}</div><div class="fee-timeline-main"><div class="fee-timeline-head"><b>${U.esc(h.month_label)}</b><span class="badge ${h.status === 'PAID' ? 'paid' : h.status === 'PARTIAL' ? 'partial' : h.status === 'DUE' ? 'due' : 'inactive'}">${U.esc(h.status)}</span></div><div class="fee-timeline-amounts"><span>Original <b>${U.money(h.original_due ?? h.amount)}</b></span><span>Paid <b>${U.money(h.paid_amount)}</b></span><span>Discount <b>${U.money(h.discount_amount||0)}</b></span><span>Remaining <b>${U.money(h.due_amount)}</b></span></div>${h.payment_date?`<small>Last payment: ${U.esc(U.datetime(h.payment_date))}${h.receipt_number?` · Receipt ${U.esc(h.receipt_number)}`:''}</small>`:''}<button type="button" class="btn secondary small fee-detail-btn" data-fee-detail="${U.esc(h.month)}">View fee calculation</button></div></div>`).join('') || '<div class="empty-card"><b>No fee history</b><span>No fee records are available for this student.</span></div>'}</div>`);
      if(monthInput){monthInput.value=d.oldest_due_month || U.today().slice(0,7);monthInput.readOnly=true;monthInput.title=d.oldest_due_month?'Oldest due month is selected automatically':'No unpaid month is due; current month is selected.';}
      if(amountInput) { amountInput.value=d.oldest_due_amount>0?d.oldest_due_amount:''; amountInput.min='0'; amountInput.max=d.oldest_due_amount>0?String(d.oldest_due_amount):'0'; amountInput.title=`Payment + discount cannot exceed ₹${Number(d.oldest_due_amount||0).toFixed(2)}.`; } if(discountInput){discountInput.value='0';discountInput.max=d.oldest_due_amount>0?String(d.oldest_due_amount):'0';}
    };

    q('[data-history]')?.addEventListener('click',(e)=>{
      const btn=e.target.closest('[data-fee-detail]');
      if(!btn || !currentFeeData) return;
      const h=(currentFeeData.history||[]).find(x=>x.month===btn.dataset.feeDetail);
      if(!h)return;
      const fine=Math.max(0,Number(h.fine_amount ?? Number(h.amount)-Number(h.base_fee||0)));
      const cycles=Number(h.fine_cycles ?? (fine/50));
      U.modal(`Fee calculation · ${h.month_label}`,`<div class="card pad">
        <p><b>Base monthly fee:</b> ${U.money(h.base_fee)}</p>
        <p><b>Fine rule:</b> ₹50 is added on each applicable 15th while the month's balance remains outstanding.</p>
        <p><b>Applicable fine cycles:</b> ${cycles}</p>
        <p><b>Fine:</b> ${U.money(fine)}</p>
        <hr style="border:0;border-top:1px solid var(--border)">
        <p><b>Original total including fine:</b> ${U.money(h.original_due ?? h.amount)}</p>
        <p><b>Discount / waiver:</b> ${U.money(h.discount_amount||0)}</p>
        <p><b>Net fee after discount:</b> ${U.money(h.net_due ?? Math.max(0, Number(h.amount)-Number(h.discount_amount||0)))}</p>
        <p><b>Actually paid:</b> ${U.money(h.paid_amount)}</p>
        <p><b>Remaining:</b> ${U.money(h.due_amount)}</p>
      </div>`);
    });
    studentSelect?.addEventListener('change', load);
    filter?.addEventListener('change', renderStudents);
     discountInput?.addEventListener('input',()=>{ const due=Number(currentFeeData?.oldest_due_amount||0), discount=Number(discountInput.value||0); if(amountInput){amountInput.max=String(Math.max(0,due-discount)); if(Number(amountInput.value)>due-discount) amountInput.value=Math.max(0,due-discount).toFixed(2);} });
    q('form[data-fee-payment]')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      try {
        if(!studentSelect.value || !currentFeeData) throw Error('Select a student and wait for the fee details to load');
        const body = formObj(e.currentTarget);
        body.student_id = Number(studentSelect.value);
        body.month = currentFeeData?.oldest_due_month || U.today().slice(0,7);
        body.amount = Number(amountInput.value || 0);
         body.discount_amount = Number(discountInput?.value || 0);
         if(body.amount + body.discount_amount <= 0) throw Error('Enter a payment amount or a discount');
        if(body.amount + body.discount_amount > Number(currentFeeData?.oldest_due_amount || 0)) throw Error('Payment + discount cannot exceed the remaining balance');
        const btn=e.currentTarget.querySelector('button[type="submit"]') || e.currentTarget.querySelector('button'); if(btn) btn.disabled=true;
        const r = await Api.post('/fees/payment', body);
        U.toast('Fee payment recorded');
        await showReceipt(r.receipt,false);
        allStudents = await Api.get('/students', { status: 'active',limit:500 });
        await Promise.all([renderStudents(), feeSummary()]);
      } catch (x) { U.toast(x.message, 'error'); }
      finally { const btn=e.currentTarget.querySelector('button[type="submit"]') || e.currentTarget.querySelector('button'); if(btn)btn.disabled=false; }
    });

    await renderStudents();
    if (requestedStudent) {
      const match = allStudents.find(s => String(s.student_id).toLowerCase() === String(requestedStudent).toLowerCase() || String(s.id) === String(requestedStudent));
      if (match) {picker.setValue(match.id);await load();}
    }
  }

  function receiptMarkup(r) {
    return `<div class="receipt-doc" data-receipt-capture style="border:1px solid #d6dde6;border-radius:16px;overflow:hidden;background:#fff;box-shadow:0 8px 24px rgba(15,23,42,.08)">
      <div style="padding:22px 26px;background:#0f3d5e;color:#fff;display:flex;justify-content:space-between;gap:20px;align-items:center"><div style="display:flex;gap:14px;align-items:center"><img crossorigin="anonymous" src="${U.photoUrl('/asset/image.png')}" style="width:54px;height:54px;border-radius:10px;background:#fff;padding:4px;object-fit:contain"><div><div style="font-size:22px;font-weight:800;letter-spacing:.02em">RMCTI</div><div style="font-size:12px;opacity:.86">Ratna's Modern Computer Training Institute</div></div></div><div style="text-align:right"><div style="font-size:11px;opacity:.78;text-transform:uppercase;letter-spacing:.1em">Official Fee Receipt</div><div style="font-size:18px;font-weight:800;margin-top:4px">${U.esc(r.receipt_number)}</div></div></div>
      <div style="padding:24px 26px"><div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px 28px"><div><div class="muted" style="font-size:11px;text-transform:uppercase">Student</div><div style="font-weight:800;font-size:17px;margin-top:5px">${U.esc(r.student)}</div><div class="muted" style="margin-top:3px">${U.esc(r.student_id)}</div></div><div><div class="muted" style="font-size:11px;text-transform:uppercase">Course</div><div style="font-weight:700;margin-top:5px">${U.esc(r.class||'—')}</div>${r.teacher?`<div class="muted" style="margin-top:3px">Teacher: ${U.esc(r.teacher)}</div>`:''}</div><div><div class="muted" style="font-size:11px;text-transform:uppercase">Fee Month</div><div style="font-weight:700;margin-top:5px">${U.esc(r.fee_month)}</div></div><div><div class="muted" style="font-size:11px;text-transform:uppercase">Payment Date</div><div style="font-weight:700;margin-top:5px">${U.datetime(r.payment_date)}</div></div></div>
      <div style="margin:24px 0;border-top:1px solid #e2e8f0"></div><div style="display:flex;justify-content:space-between;align-items:flex-end;gap:20px"><div><div class="muted" style="font-size:11px;text-transform:uppercase">Payment Method</div><div style="font-weight:700;margin-top:5px;text-transform:capitalize">${U.esc(String(r.payment_method||'').replace('_',' '))}</div></div><div style="display:grid;grid-template-columns:repeat(2,minmax(120px,1fr));gap:18px;text-align:right"><div><div class="muted" style="font-size:11px;text-transform:uppercase">Original Fee</div><div style="font-size:22px;font-weight:900;margin-top:2px;color:#334155">${U.money(r.gross_due||0)}</div><div style="margin-top:5px">Paid: <b>${U.money(r.amount)}</b></div>${Number(r.discount||0)>0?`<div style="margin-top:3px">Discount / waiver: <b>${U.money(r.discount)}</b></div>`:""}<div style="margin-top:3px">Net fee after discount: <b>${U.money(r.net_due||0)}</b></div></div><div><div class="muted" style="font-size:11px;text-transform:uppercase">Remaining Due</div><div style="font-size:22px;font-weight:900;margin-top:4px;color:#b45309">${U.money(r.remaining||0)}</div></div></div></div>
      <div style="margin-top:28px;padding-top:14px;border-top:1px dashed #cbd5e1;display:flex;justify-content:space-between;gap:20px;font-size:11px;color:#64748b"><span>Collected by: ${U.esc(r.collected_by||'Admin')}</span><span>System generated receipt</span></div></div></div>`;
  }

  async function showReceipt(r, openPrint=false) {
    const m=U.modal('Fee Receipt', `<div class="receipt-preview-wrap">${receiptMarkup(r)}</div><div class="right" style="justify-content:flex-end;margin-top:14px"><button type="button" class="btn secondary" data-download-receipt>Download JPEG</button><button type="button" class="btn primary" data-print-receipt>Print</button></div>`);
    const capture=m.querySelector('[data-receipt-capture]');
    m.querySelector('[data-download-receipt]')?.addEventListener('click',async ev=>{try{ev.currentTarget.disabled=true;await U.downloadElementAsJpeg(capture,`${r.receipt_number}.jpg`);U.toast('Receipt JPEG downloaded')}catch(e){console.error(e);U.toast('Could not create receipt JPEG','error')}finally{ev.currentTarget.disabled=false;}});
    m.querySelector('[data-print-receipt]')?.addEventListener('click',()=>U.openPrintWindow(`RMCTI Receipt ${r.receipt_number}`,receiptMarkup(r)));
    if(openPrint) m.querySelector('[data-print-receipt]')?.click();
    return m;
  }

  async function reportsPage() {
    const monthInput = q('[data-report-month]');
    const yearInput = q('[data-report-year]');
    const summary = q('[data-report-summary]');
    const attendanceBody = q('[data-report-attendance]');
    const teacherBody = q('[data-report-teachers]');
    const monthLabel = q('[data-report-month-label]');
    const current = U.today().split('-').map(Number);
    const monthNames = Array.from({length:12},(_,i)=>new Date(2020,i,1).toLocaleDateString('en-IN',{month:'long'}));
    if(monthInput)monthInput.innerHTML=monthNames.map((name,i)=>`<option value="${String(i+1).padStart(2,'0')}">${name}</option>`).join('');
    if(yearInput){const firstYear=2019,lastYear=Math.max(current[0]+1,2026);yearInput.innerHTML=Array.from({length:lastYear-firstYear+1},(_,i)=>firstYear+i).map(y=>`<option value="${y}">${y}</option>`).join('');yearInput.value=String(current[0]);}
    if(monthInput)monthInput.value=String(current[1]).padStart(2,'0');
    const pdfButton = q('[data-report-export-pdf]');
    const excelButton = q('[data-report-export-xlsx]');
    const downloadButtons = [pdfButton, excelButton].filter(Boolean);
    let latest=null,renderSerial=0;
    const selectedMonth=()=>`${yearInput?.value||current[0]}-${monthInput?.value||String(current[1]).padStart(2,'0')}`;
    const rows=(list,renderRow,cols,label)=>list?.length?list.map(renderRow).join(''):tableEmpty(cols,label);
    const render = async () => {
      const serial=++renderSerial,month=selectedMonth();
      latest=null;
      downloadButtons.forEach(button => { button.disabled = true; });
      try {
        [summary,attendanceBody,teacherBody,q('[data-report-payments]'),q('[data-report-attendance-detail]'),q('[data-report-students]'),q('[data-report-teachers-full]'),q('[data-report-classes]'),q('[data-report-complaints]'),q('[data-report-enquiries]')].forEach(el=>{if(el)el.innerHTML=el===summary?'<div class="loading">Loading institute report…</div>':'<tr><td colspan="8" class="loading">Loading institute report…</td></tr>'});
        const aiSource=q('[data-report-ai-source]'),aiSummary=q('[data-report-ai-summary]');if(aiSource)aiSource.textContent='Preparing report…';if(aiSummary)aiSummary.textContent='Generating institute overview…';
        const d = await Api.get('/admin/reports/full', { month });
        if(serial!==renderSerial)return null;
        latest=d;
        downloadButtons.forEach(button => { button.disabled = false; });
        const report=d.summary||{},f=report.fees||{};
        if (monthLabel) {
          const [yy,mm]=month.split('-').map(Number),dt = new Date(yy,mm-1,1);
          monthLabel.textContent = dt.toLocaleDateString('en-IN', {month:'long', year:'numeric'});
        }
        if(aiSource){aiSource.textContent=d.overview_source||'Built-in analysis';aiSource.dataset.source=d.overview_source||'Built-in analysis'}
        if (aiSummary) {
          if (d.overview_sections?.length) {
            aiSummary.innerHTML = d.overview_sections.map(([topic, finding]) =>
              `<p><strong>${U.esc(topic)}</strong> ${U.esc(finding)}</p>`).join('');
          } else {
            aiSummary.textContent = d.overview || 'No report analysis available.';
          }
        }
        fill(summary, `
          <div class="report-kpi"><span>Collected (cash)</span><strong>${U.money(f.collected)}</strong></div>
          <div class="report-kpi"><span>Discount / waiver</span><strong>${U.money(f.discount||0)}</strong></div>
          <div class="report-kpi"><span>Total credited</span><strong>${U.money(f.credited||((f.collected||0)+(f.discount||0)))}</strong></div>
          <div class="report-kpi"><span>Pending</span><strong>${U.money(f.pending)}</strong></div>
          <div class="report-kpi"><span>Partial balance</span><strong>${U.money(f.partial_balance)}</strong></div>
          <div class="report-kpi"><span>Late fine</span><strong>${U.money(f.fine)}</strong></div>
          <div class="report-kpi"><span>Students paid</span><strong>${f.paid_students||0}</strong></div>
          <div class="report-kpi"><span>Students with pending fees</span><strong>${f.pending_students||0}</strong></div>
          <div class="report-kpi"><span>Active students</span><strong>${report.students||0}</strong></div>
          <div class="report-kpi"><span>Active teachers</span><strong>${report.teachers||0}</strong></div>
          <div class="report-kpi"><span>Active classes</span><strong>${report.classes||0}</strong></div>
          <div class="report-kpi"><span>Payments this month</span><strong>${(d.payments||[]).length}</strong></div>
          <div class="report-kpi"><span>Attendance records</span><strong>${(d.attendance_records||[]).length}</strong></div>
          <div class="report-kpi"><span>Complaints</span><strong>${(d.complaints||[]).length}</strong></div>
          <div class="report-kpi"><span>Website enquiries</span><strong>${(d.enquiries||[]).length}</strong></div>
        `);
        fill(attendanceBody,rows(report.attendance,x=>`<tr><td>${U.esc(x.subject)}</td><td>${U.esc(x.class_name)} · ${U.esc(x.batch)}</td><td>${x.present}</td><td>${x.absent}</td><td>${x.attendance_percent}%</td></tr>`,5,'No attendance records for this month.'));
        fill(teacherBody,rows(report.teacher_workload,x=>`<tr><td>${U.esc(x.teacher_id)}</td><td>${U.esc(x.name)}</td><td>Active</td><td>${x.classes}</td></tr>`,4,'No teacher workload found.'));
        fill(q('[data-report-payments]'),rows(d.payments,x=>`<tr><td>${U.esc(x.date)}</td><td>${U.esc(x.receipt)}</td><td>${U.esc(x.student)}</td><td>${U.esc(x.student_id)}</td><td data-amount>${U.money(x.amount)}</td><td data-amount>${U.money(x.discount)}</td><td>${U.esc(x.method)}</td></tr>`,7,'No payments for this fee month.'));
        fill(q('[data-report-attendance-detail]'),rows(d.attendance_records,x=>`<tr><td>${U.esc(x.date)}</td><td>${U.esc(x.student)}</td><td>${U.esc(x.student_id)}</td><td>${U.esc(x.course)}</td><td>${U.esc(x.batch)}</td><td>${U.esc(x.status)}</td></tr>`,6,'No attendance records for this month.'));
        fill(q('[data-report-students]'),rows(d.students,x=>`<tr><td>${U.esc(x.student_id)}</td><td>${U.esc(x.name)}</td><td>${U.esc(x.status)}</td><td>${U.esc(x.admission_date||'—')}</td><td>${U.esc(x.courses||'—')}</td></tr>`,5,'No students found.'));
        fill(q('[data-report-teachers-full]'),rows(d.teachers,x=>`<tr><td>${U.esc(x.teacher_id)}</td><td>${U.esc(x.name)}</td><td>${U.esc(x.status)}</td><td>${U.esc(x.qualification||'—')}</td><td>${x.weekly_classes}</td></tr>`,5,'No teachers found.'));
        fill(q('[data-report-classes]'),rows(d.classes,x=>`<tr><td>${U.esc(x.course)}</td><td>${U.esc(x.batch)}</td><td>${U.esc(x.subject)}</td><td>${U.esc(x.status)}</td><td>${x.active_students}</td><td>${x.active_teachers}</td></tr>`,6,'No classes found.'));
        fill(q('[data-report-complaints]'),rows(d.complaints,x=>`<tr><td>${U.esc(x.date)}</td><td>${U.esc(x.student)} · ${U.esc(x.student_id)}</td><td>${U.esc(x.subject)}</td><td>${U.esc(x.description)}</td><td>${U.esc(x.status)}</td></tr>`,5,'No complaints found.'));
        fill(q('[data-report-enquiries]'),rows(d.enquiries,x=>`<tr><td>${U.esc(x.date)}</td><td>${U.esc(x.name)} · ${U.esc(x.phone)}</td><td>${U.esc(x.status)}</td><td>${U.esc(x.message)}</td></tr>`,4,'No enquiries found.'));
        return d;
      } catch (e) {
        if(serial!==renderSerial)return null;
        U.toast(e.message || 'Could not load report', 'error');
        fill(summary, '<div class="empty-card"><b>Report unavailable</b><span>Try another month or refresh the page.</span></div>');
        const aiSummary=q('[data-report-ai-summary]');if(aiSummary)aiSummary.textContent='Report analysis is unavailable until report data can be loaded.';
        downloadButtons.forEach(button => { button.disabled = true; });
        return null;
      }
    };
    monthInput?.addEventListener('change',render);yearInput?.addEventListener('change',render);
    const downloadReport = async (kind, button) => {
      if (!latest) return U.toast('Load the report first', 'warning');
      const month = latest.month;
      const label = button.textContent;
      button.disabled = true;
      button.textContent = 'Preparing…';
      try {
        const response = await fetch(`${API}/admin/reports/export.${kind}?month=${encodeURIComponent(month)}`, {
          credentials: 'include', cache: 'no-store',
        });
        const mime = {pdf: 'application/pdf',
          xlsx: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'}[kind];
        if (!response.ok || !response.headers.get('Content-Type')?.startsWith(mime)) {
          const error = await response.json().catch(() => ({}));
          throw Error(error.message || 'The report could not be downloaded.');
        }
        const url = URL.createObjectURL(await response.blob());
        const link = document.createElement('a');
        link.href = url;
        link.download = `rmcti-institute-report-${month}.${kind}`;
        document.body.appendChild(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        U.toast('Institute report downloaded');
      } catch (error) {
        U.toast(error.message || 'Report export failed', 'error');
      } finally {
        button.disabled = !latest;
        button.textContent = label;
      }
    };
    excelButton?.addEventListener('click',e=>downloadReport('xlsx',e.currentTarget));
    pdfButton?.addEventListener('click',e=>downloadReport('pdf',e.currentTarget));
    await render();
  }

  async function analyticsPage() {
    const collections = q('[data-analytics-collection]');
    const growth = q('[data-analytics-growth]');
    const attendance = q('[data-analytics-attendance]');
    try {
      const d = await Api.get('/admin/analytics');
      const maxC = Math.max(...(d.collection || [0]), 1);
      const maxG = Math.max(...(d.student_growth || [0]), 1);
      fill(collections, (d.months || []).map((m, i) => `<div class="analytics-bar-row"><span>${U.esc(m)}</span><div class="analytics-bar-track"><i style="width:${Math.round((d.collection[i]||0)/maxC*100)}%"></i></div><b>${U.money(d.collection[i]||0)}${Number(d.discount?.[i]||0)>0?`<small style="display:block;color:var(--muted);font-weight:500">Discount ${U.money(d.discount[i])}</small>`:''}</b></div>`).join('') || '<div class="empty-card"><b>No collection data</b><span>Payments will appear here as they are recorded.</span></div>');
      fill(growth, (d.months || []).map((m, i) => `<div class="analytics-bar-row"><span>${U.esc(m)}</span><div class="analytics-bar-track"><i style="width:${Math.round((d.student_growth[i]||0)/maxG*100)}%"></i></div><b>${d.student_growth[i]||0}</b></div>`).join('') || '<div class="empty-card"><b>No student growth data</b><span>Admission dates are used for this trend.</span></div>');
      fill(attendance, (d.attendance || []).slice(0,12).map(x => `<div class="analytics-bar-row"><span>${U.esc(x.name)}</span><div class="analytics-bar-track"><i style="width:${Math.max(0,Math.min(100,x.attendance_percent||0))}%"></i></div><b>${x.attendance_percent||0}%</b></div>`).join('') || '<div class="empty-card"><b>No attendance data</b><span>Attendance records will appear here.</span></div>');
    } catch (e) { U.toast(e.message || 'Could not load analytics', 'error'); }
  }

  async function receipts() {
    const search = q('[data-search]');
    const studentSelect=q('[data-receipt-student]');
    const picker=StudentPicker.attach(studentSelect);
    let request=0;
    const load = async () => { const version=++request;const rows = await Api.get('/receipts', { q: search?.value || '',student_id:studentSelect.value });if(version!==request)return; fill(q('[data-body]'), rows.map((r) => `<tr><td>${U.esc(r.receipt_number)}</td><td>${U.esc(r.student_name)}</td><td>${U.esc(r.month)}</td><td data-amount>${U.money(r.amount)}</td><td data-amount>${Number(r.discount||0)>0?U.money(r.discount):"—"}</td><td>${U.esc(r.method)}</td><td>${U.datetime(r.generated_at)}</td><td><button class="btn secondary small" data-view-receipt="${r.id}">Print / View</button></td></tr>`).join('') || tableEmpty(7)); };
    studentSelect.addEventListener('change',load);
    q('[data-clear-receipt-student]').addEventListener('click',()=>picker.setValue('',true));
    Api.get('/students',{select:'1',limit:500}).then(students=>picker.setOptions(students.map(s=>({value:s.student_id,label:`${s.name} (${s.student_id})`})))).catch(error=>U.toast(error.message,'error'));
    search?.addEventListener('input', U.debounce(load));
    q('[data-body]')?.addEventListener('click',async e=>{const id=e.target.dataset.viewReceipt;if(!id)return;try{const r=await Api.get(`/receipts/${id}`);await showReceipt(r,false)}catch(x){U.toast(x.message||'Could not load receipt','error')}});
    await load();
    const requestedView=new URLSearchParams(location.search).get('view');
    if(requestedView){
      try{const r=await Api.get(`/receipts/${requestedView}`);await showReceipt(r,false);}
      catch(e){U.toast(e.message||'Could not open receipt','error');}
    }
  }

  async function receiptPrint() {
    const id = new URLSearchParams(location.search).get('id');
    if (!id) return U.toast('Receipt ID missing', 'error');
    const r = await Api.get(`/receipts/${id}`);
    const target=q('[data-shared-receipt]');
    if(target) fill(target,receiptMarkup(r));
    const download=q('[data-download-receipt-jpeg]');
    download?.addEventListener('click',async()=>{try{download.disabled=true;await U.downloadElementAsJpeg(q('[data-receipt-capture]'),`${r.receipt_number}.jpg`);U.toast('Receipt JPEG downloaded')}catch(e){U.toast('Could not create receipt JPEG','error')}finally{download.disabled=false;}});
    const print=q('[data-print-receipt]');
    print?.addEventListener('click',()=>U.openPrintWindow(`RMCTI Receipt ${r.receipt_number}`,receiptMarkup(r)));
  }

  async function teacherStudents() {
    const search = q('[data-search]'); const body = q('[data-body]');
    const load = async () => {
      const rows = await Api.get('/teacher/students', { q: search?.value || '' });
      fill(body, rows.map((s) => `<tr class="teacher-student-row">
        <td data-label="ID">${U.esc(s.student_id)}</td>
        <td data-swipe-handle data-label="Name"><b>${U.esc(s.name)}</b></td>
        <td data-label="Course">${U.esc((s.classes || []).map((c) => c.class_name).join(', ') || '—')}</td>
        <td data-label="Phone">${U.esc(s.phone || '—')}</td>
        <td data-swipe-actions hidden><button class="btn secondary small" data-view="${s.id}">View</button></td>
        <td data-label="Photo" class="photo-cell"><img src="${U.photoUrl(s.photo)}" alt="${U.esc(s.name)} photo" class="passport-thumb" loading="lazy" onerror="this.onerror=null;this.src='${U.photoUrl('')}';"></td>
      </tr>`).join('') || tableEmpty(6, 'No assigned students found.'));
    };
    search?.addEventListener('input', U.debounce(load));
    body?.addEventListener('click', async (e) => {
      const id = e.target.dataset.view; if (!id) return;
      const s = await Api.get('/teacher/students', { q: '' });
      const student = s.find((x) => String(x.id) === String(id));
      if (!student) return;
      U.modal('Student details', `<div class="person-detail-head"><div><h3 style="margin:0">${U.esc(student.name)}</h3><p class="muted">${U.esc(student.student_id)} · ${U.esc(student.school_name || '')}</p><p>Phone: ${U.esc(student.phone || '—')}</p><p>Class: ${U.esc((student.classes || []).map((c) => `${c.class_name} · ${c.subject}`).join('; ') || '—')}</p></div><img src="${U.photoUrl(student.photo)}" alt="${U.esc(student.name)} photo" class="passport-photo" onerror="this.onerror=null;this.src='${U.photoUrl('')}';"></div>`);
    });
    await load();
  }
  async function studentDetails() {
    const id = new URLSearchParams(location.search).get('id');
    const rows = await Api.get('/teacher/students');
    const student = rows.find((x) => String(x.id) === String(id));
    if (!student) return fill(q('[data-details]'), '<div class="empty">Student not found or not assigned to you.</div>');
    fill(q('[data-details]'), `<h2>${U.esc(student.name)}</h2><p class="muted">${U.esc(student.student_id)} · ${U.esc(student.school_name || '')}</p><div class="g2"><div><b>Phone</b><p>${U.esc(student.phone || '—')}</p></div><div><b>Status</b><p><span class="badge ${U.esc(student.status)}">${U.esc(student.status)}</span></p></div><div><b>Assigned classes</b><p>${U.esc((student.classes || []).map((c) => `${c.class_name} · ${c.subject}`).join('; ') || '—')}</p></div></div>`);
  }

  async function teacherClasses() {
    const container = q('[data-classes]');
    let rows = [];

    const render = () => {
      fill(container, rows.map((c) => {
        const schedules = (c.allocations || []).map((a) => `<div class="item"><b>${U.esc(a.day)}</b> · ${U.esc(a.start_time)}–${U.esc(a.end_time)} · ${U.esc(a.room || '')}</div>`).join('');
        const today = c.today_schedules || [];
        const todaySchedule = today.length ? today.map((s,i) => {
          const active=!!s.active, complete=!!s.attendance_complete;
          const cls=!active ? 'danger' : (complete ? 'success' : 'warning');
          const label=!active ? 'Attendance unavailable' : (complete ? 'Attendance complete' : 'Mark Attendance');
          return `<div class="card pad" style="margin:8px 0;border-left:4px solid var(--${!active?'danger':complete?'success':'warning'});display:flex;justify-content:space-between;align-items:center;gap:12px">
            <div><b>${U.esc(s.start_time)}–${U.esc(s.end_time)}</b><div class="muted">${U.esc(s.kind||'regular')} · ${s.marked_count||0}/${s.student_count||0} marked</div></div>
            <button class="btn ${cls} small" data-attendance="${c.id}" data-start-time="${U.esc(s.start_time)}" data-end-time="${U.esc(s.end_time)}" ${active?'':'disabled'}>${label}</button>
          </div>`;
        }).join('') : `<div class="card pad" style="margin:10px 0;display:flex;justify-content:space-between;align-items:center"><div><b>Today</b><div class="muted">No class is currently scheduled for this course.</div></div><button class="btn danger small" disabled>Attendance unavailable</button></div>`;
        const current= today.find(s=>s.active);
        return `<article class="card pad">
          <h3>${U.esc(c.class_name)} · ${U.esc(c.batch)}</h3>
          <p class="muted">${U.esc(c.subject)} · ${U.esc(c.room || 'No room')}</p>
          <p><b>${c.student_count}</b> students</p>
          <div><b>Today's sessions</b>${todaySchedule}</div>
          <details><summary>Normal weekly schedule</summary><div style="margin-top:8px">${schedules || '<div class="empty">No schedule assigned.</div>'}</div></details>
          <div class="right" style="justify-content:flex-end;align-items:center;margin-top:14px">
            <span class="badge ${current ? (current.attendance_complete?'active':'pending') : 'inactive'}">${current ? (current.attendance_complete?'Attendance complete':'Class ongoing') : 'Outside class hours'}</span>
            <button class="btn secondary small" data-see-attendance="${c.id}">See Attendance</button>
          </div>
        </article>`;
      }).join('') || '<div class="empty">No classes assigned.</div>');
    };

    const refresh = async () => {
      try { rows = await Api.get('/teacher/classes'); render(); }
      catch (e) { U.toast(e.message || 'Could not load classes', 'error'); }
    };

    const openAttendance = async (classId, startTime, endTime) => {
      try {
        const d = await Api.get(`/teacher/classes/${classId}/attendance`, {start_time:startTime, end_time:endTime});
        if (!d.active) { await refresh(); return U.toast('Attendance is only available during class hours', 'error'); }

        // Keep all changes locally. Nothing is written to the database until Submit Attendance.
        const marks = new Map((d.students || []).map(s => [Number(s.id), s.status || null]));
        const modal = U.modal('Mark Attendance', `
          <div class="right" style="justify-content:space-between;align-items:center;margin-bottom:12px">
            <div class="muted">Date: ${U.date(d.date)} · ${U.esc(d.start_time)}–${U.esc(d.end_time)}</div>
            <div class="right"><span class="badge active">Class active</span><button type="button" class="btn primary small" data-present-all>Present All</button></div>
          </div>
          <div class="table"><table>
            <thead><tr><th>Student</th><th>ID</th><th>Attendance</th></tr></thead>
            <tbody data-attendance-body>
              ${(d.students || []).map(s => {
                const status=s.status || null;
                return `<tr>
                  <td><b>${U.esc(s.name)}</b></td>
                  <td>${U.esc(s.student_id)}</td>
                  <td>
                    <button type="button" class="btn ${status === 'present' ? 'secondary' : 'success'} small" data-mark="${s.id}" data-status="present">Present</button>
                    <button type="button" class="btn ${status === 'absent' ? 'secondary' : 'danger'} small" data-mark="${s.id}" data-status="absent">Absent</button>
                  </td>
                </tr>`;
              }).join('') || '<tr><td colspan="3" class="empty">No students allotted to this course.</td></tr>'}
            </tbody>
          </table></div>
          <div class="right" style="justify-content:space-between;align-items:center;margin-top:16px">
            <span class="muted" data-attendance-count>0 / ${(d.students || []).length} students marked</span>
            <button type="button" class="btn primary" data-submit-attendance disabled>Submit Attendance</button>
          </div>
        `);

        const countEl=modal.querySelector('[data-attendance-count]');
        const submitBtn=modal.querySelector('[data-submit-attendance]');
        const updateState=()=>{
          const total=(d.students || []).length;
          const marked=[...marks.values()].filter(Boolean).length;
          if(countEl) countEl.textContent=`${marked} / ${total} students marked`;
          if(submitBtn) submitBtn.disabled=total===0 || marked!==total;
        };
        updateState();

        modal.querySelector('[data-present-all]')?.addEventListener('click',()=>{
          (d.students||[]).forEach(s=>marks.set(Number(s.id),'present'));
          modal.querySelectorAll('[data-attendance-body] tr').forEach(row=>{
            row.querySelectorAll('[data-mark]').forEach(b=>{
              const selected=b.dataset.status==='present';
              b.classList.toggle('secondary',selected);
              b.classList.toggle('success',!selected && b.dataset.status==='present');
              b.classList.toggle('danger',!selected && b.dataset.status==='absent');
            });
          });
          updateState();
        });
        modal.querySelector('[data-attendance-body]')?.addEventListener('click', (e) => {
          const btn=e.target.closest('[data-mark]');
          if(!btn)return;
          const id=Number(btn.dataset.mark), status=btn.dataset.status;
          marks.set(id,status);
          const row=btn.closest('tr');
          row.querySelectorAll('[data-mark]').forEach(b=>{
            const selected=b.dataset.status===status;
            // The selected/marked button becomes grey. The other remains its normal Present/Absent colour.
            b.classList.toggle('secondary',selected);
            b.classList.toggle('success',!selected && b.dataset.status==='present');
            b.classList.toggle('danger',!selected && b.dataset.status==='absent');
          });
          updateState();
        });

        submitBtn?.addEventListener('click', async()=>{
          if(submitBtn.disabled)return;
          submitBtn.disabled=true;
          submitBtn.textContent='Submitting…';
          try{
            await Api.post(`/teacher/classes/${classId}/attendance`,{
              start_time:d.start_time, end_time:d.end_time,
              attendance:[...marks.entries()].map(([student_id,status])=>({student_id,status}))
            });
            U.toast('Attendance submitted successfully');
            modal.remove();
            await refresh();
          }catch(e){
            U.toast(e.message || 'Could not submit attendance','error');
            submitBtn.disabled=false;
            submitBtn.textContent='Submit Attendance';
            if(/class hours|outside/i.test(e.message||'')){modal.remove();refresh();}
          }
        });

        modal.querySelector('[data-close]')?.addEventListener('click',()=>modal.remove());
      } catch (e) { U.toast(e.message || 'Could not load attendance', 'error'); }
    };

    const openAttendanceHistory = async (classId) => {
      try {
        const c=rows.find(x=>Number(x.id)===Number(classId));
        let d=await Api.get(`/teacher/classes/${classId}/attendance/history`);
        const modal=U.modal(`Attendance History · ${c ? U.esc(c.class_name) : 'Course'}`, `
          <div class="form" style="margin-bottom:16px">
            <div>
              <label class="label">From date</label>
              <input class="input" type="date" data-history-from>
            </div>
            <div>
              <label class="label">To date</label>
              <input class="input" type="date" data-history-to>
            </div>
            <div class="full right" style="justify-content:flex-end">
              <button type="button" class="btn secondary small" data-history-clear>Clear</button>
              <button type="button" class="btn primary small" data-history-filter>Filter</button>
            </div>
          </div>
          <div data-history-results></div>
        `);

        const renderHistory=(data)=>{
          const target=modal.querySelector('[data-history-results]');
          if(!target)return;
          target.innerHTML=(data.history||[]).map(day=>`
            <div class="card pad" style="margin-bottom:12px">
              <div class="right" style="justify-content:space-between;align-items:center">
                <div><b>${U.date(day.date)}</b> <span class="muted">(${U.esc(day.day)})</span>${day.start_time?` <span class="badge active">${U.esc(day.start_time)}–${U.esc(day.end_time||'')}</span>`:' <span class="muted">Legacy/unspecified session</span>'}</div>
                <span class="badge active">Present ${day.present} · Absent ${day.absent}</span>
              </div>
              <div class="table" style="margin-top:10px"><table>
                <thead><tr><th>Student</th><th>ID</th><th>Status</th></tr></thead>
                <tbody>${(day.students||[]).map(st=>`
                  <tr><td><b>${U.esc(st.name)}</b></td><td>${U.esc(st.student_id)}</td>
                  <td><span class="badge ${st.status==='present'?'active':'due'}">${U.esc(st.status)}</span></td></tr>
                `).join('')}</tbody>
              </table></div>
            </div>
          `).join('') || '<div class="empty">No attendance records found for the selected dates.</div>';
        };
        renderHistory(d);

        modal.querySelector('[data-history-filter]')?.addEventListener('click',async()=>{
          try{
            const from=modal.querySelector('[data-history-from]').value;
            const to=modal.querySelector('[data-history-to]').value;
            if(from && to && from>to)return U.toast('From date cannot be after To date','error');
            d=await Api.get(`/teacher/classes/${classId}/attendance/history`,{from,to});
            renderHistory(d);
          }catch(e){U.toast(e.message||'Could not load attendance history','error');}
        });
        modal.querySelector('[data-history-clear]')?.addEventListener('click',async()=>{
          modal.querySelector('[data-history-from]').value='';
          modal.querySelector('[data-history-to]').value='';
          try{d=await Api.get(`/teacher/classes/${classId}/attendance/history`);renderHistory(d);}
          catch(e){U.toast(e.message||'Could not load attendance history','error');}
        });
        modal.querySelector('[data-close]')?.addEventListener('click',()=>modal.remove());
      }catch(e){U.toast(e.message||'Could not load attendance history','error');}
    };

    container?.addEventListener('click', (e) => {
      const attendance=e.target.closest('[data-attendance]');
      if(attendance && !attendance.disabled)openAttendance(Number(attendance.dataset.attendance),attendance.dataset.startTime,attendance.dataset.endTime);
      const history=e.target.closest('[data-see-attendance]');
      if(history)openAttendanceHistory(Number(history.dataset.seeAttendance));
    });

    await refresh();
    // Refresh only the class-hour status; do not reopen or alter an attendance sheet.
    setInterval(refresh, 60000);
  }

  async function openClassworkAttachment(id) {
    try {
      const r=await fetch(`${API}/classwork/attachments/${id}/download`,{credentials:'include'});
      if(!r.ok) { let message='Could not open attachment'; try { const body=await r.json(); message=body.message||body.error||message; } catch(_) {} throw Error(message); }
      const blob=await r.blob(); const url=URL.createObjectURL(blob); const tab=window.open(url,'_blank','noopener'); if(!tab){ const a=document.createElement('a'); a.href=url; a.download='attachment'; document.body.appendChild(a); a.click(); a.remove(); } setTimeout(()=>URL.revokeObjectURL(url),60000);
    } catch(e) { U.toast(e.message||'Could not open attachment','error'); }
  }

  async function workPage(kind) {
    const [classes, subjects] = await Promise.all([Api.get('/teacher/classes'), Api.get('/subjects')]);
    fill(q('[data-class]'), classes.map((c) => `<option value="${c.id}" data-subject-id="${c.subject_id}">${U.esc(c.class_name)} · ${U.esc(c.batch)} · ${U.esc(c.subject)}${c.course_type==='free'?' · FREE':' · PAID'}</option>`).join(''));
    fill(q('[data-subject]'), subjects.map((s) => `<option value="${s.id}">${U.esc(s.name)}</option>`).join(''));
    const body = q('[data-body]');
    let records = [];
    const load = async () => { records = await Api.get(`/${kind}`); fill(body, records.map((x) => kind === 'homework' ? `<tr><td>${U.date(x.homework_date)}</td><td>${U.esc(x.class_name)}</td><td>${U.esc(x.subject)}</td><td>${U.esc(x.title)}</td><td>${U.date(x.due_date)}</td><td><button class="btn warning small" data-edit="${x.id}">Edit</button> <button class="btn danger small" data-del="${x.id}">Delete</button></td></tr>` : `<tr><td>${U.date(x.work_date)}</td><td>${U.esc(x.class_name)}</td><td>${U.esc(x.subject)}</td><td>${U.esc(x.topic)}</td><td>${(x.attachments||[]).map(a=>`<button type="button" class="btn secondary small" data-download-classwork="${a.id}">📎 ${U.esc(a.filename)}</button>`).join(' ')||'<span class="muted">No files</span>'}</td><td><button class="btn warning small" data-edit="${x.id}">Edit</button> <button class="btn danger small" data-del="${x.id}">Delete</button></td></tr>`).join('') || tableEmpty(kind === 'homework' ? 6 : 6)); };
    q('[data-class]')?.addEventListener('change', (e) => { const opt = e.target.selectedOptions[0]; if (opt?.dataset.subjectId) q('[data-subject]').value = opt.dataset.subjectId; });
    const form = q('form[data-work-form]');
    form?.addEventListener('submit', async (e) => {
      e.preventDefault();
      // The HTML button may rely on the browser's default submit type, so
      // support both an explicit type="submit" and a plain <button>.
      const button=form.querySelector('button[type="submit"], button:not([type])');
      const status=q('[data-attachment-status]');
      const id=form.dataset.editId;
      const payload=formObj(form);
      const files=kind==='classwork' ? [...(form.querySelector('[name="attachments"]')?.files||[])] : [];
      delete payload.attachments;

      if (button) button.disabled=true;
      if (status) status.textContent=files.length ? `Uploading ${files.length} attachment${files.length===1?'':'s'}…` : '';

      // API phase: only actual save/upload failures are handled here.
      // Successful uploads must never be turned into an error because of a
      // later DOM refresh problem.
      try {
        if(id){
          await Api.put(`/${kind}/${id}`, payload);
          if(kind==='classwork' && files.length){
            await Api.uploadFields(`/classwork/${id}/attachments`, {file: files}, button);
          }
        } else if(kind==='classwork' && files.length){
          await Api.uploadFields('/classwork', {...payload, attachments: files}, button);
        } else {
          await Api.post(`/${kind}`, payload);
        }
      } catch (x) {
        if(status) status.textContent='';
        if(button) button.disabled=false;
        U.toast(x.message || (kind==='classwork' ? 'Could not save classwork' : 'Could not save homework'),'error');
        return;
      }

      // The server has confirmed success. From this point onward, UI work is
      // deliberately isolated from the save error handler.
      await saved(button);
      delete form.dataset.editId;
      if (button) button.textContent=kind==='homework' ? 'Add homework' : 'Add classwork';
      form.reset();
      if(kind==='classwork'){
        const dateInput=form.querySelector('[name="work_date"]');
        if(dateInput) dateInput.value=U.today();
        if(status) status.textContent='';
      }
      if(button) button.disabled=false;
      U.toast(files.length ? `Saved with ${files.length} attachment${files.length===1?'':'s'}` : kind === 'classwork' ? 'Classwork saved' : 'Homework saved');

      // Best-effort refresh. If this fails, the upload is still successful.
      try {
        await load();
      } catch (refreshError) {
        console.error('Classwork saved, but list refresh failed:', refreshError);
        U.toast('Saved successfully, but the classwork list could not refresh. Please reload the page.', 'warning');
      }
    });
    body?.addEventListener('click', async (e) => { const attachment=e.target.closest('[data-download-classwork]')?.dataset.downloadClasswork; if(attachment){ await openClassworkAttachment(attachment); return; } const id = e.target.dataset.del || e.target.dataset.edit; if (!id) return; if (e.target.dataset.del) { await Api.del(`/${kind}/${id}`); await fold(e.target); U.toast(kind === 'classwork' ? 'Classwork deleted' : 'Homework deleted'); load(); return; } const row = records.find((x) => String(x.id) === String(id)); if (!row) return; Object.entries(row).forEach(([k, v]) => { const input = form.querySelector(`[name="${k}"]`); if (input && v != null) input.value = v; }); form.dataset.editId = id; const submitButton=form.querySelector('button[type="submit"], button:not([type])'); if(submitButton) submitButton.textContent = kind === 'homework' ? 'Update homework' : 'Update classwork'; window.scrollTo({ top: 0, behavior: 'smooth' }); });
    await load();
  }

  async function studentList(kind) {
    const path = kind === 'routine' ? '/student/routine' : kind === 'homework' ? '/student/homework' : kind === 'classwork' ? '/student/classwork' : '/student/teacher';
    const rows = await Api.get(path);
    if (kind === 'routine') { const by = {}; rows.forEach((x) => (by[x.day] ??= []).push(x)); fill(q('[data-calendar]'), days.map((day) => `<div class="day"><b>${day}</b>${(by[day] || []).map((x) => `<div class="item"><b>${U.esc(x.subject)}</b><div>${U.esc(x.start_time)}–${U.esc(x.end_time)}${x.kind && x.kind!=='regular' ? ` · <span class="badge active">${U.esc(x.kind)}</span>` : ''}</div><div class="muted">${U.esc(x.class_name || '')} · ${U.esc(x.teacher_name || '')} · ${U.esc(x.room || '')}</div></div>`).join('') || '<div class="empty">No scheduled class.</div>'}</div>`).join('')); }
    if (kind === 'homework') fill(q('[data-body]'), rows.map((x) => `<tr><td>${U.date(x.homework_date)}</td><td>${U.esc(x.subject)}</td><td>${U.esc(x.teacher_name)}</td><td>${U.esc(x.title)}</td><td>${U.date(x.due_date)}</td><td>${U.esc(x.description)}</td></tr>`).join('') || tableEmpty(6));
    if (kind === 'classwork') fill(q('[data-body]'), rows.map((x) => `<tr><td>${U.date(x.work_date)}</td><td>${U.esc(x.subject)}</td><td>${U.esc(x.topic)}</td><td>${U.esc(x.description)}</td><td>${U.esc(x.teacher_name)}</td><td>${(x.attachments||[]).map(a=>`<button type="button" class="btn secondary small" data-download-classwork="${a.id}">📎 ${U.esc(a.filename)}</button>`).join(' ')||'<span class="muted">No files</span>'}</td></tr>`).join('') || tableEmpty(6));
    q('[data-body]')?.addEventListener('click', async (e) => { const id=e.target.closest('[data-download-classwork]')?.dataset.downloadClasswork; if(id) await openClassworkAttachment(id); });
    if (kind === 'teacher') fill(q('[data-teachers]'), rows.map((t) => `<article class="card pad teacher-card"><div class="teacher-card-main"><div class="teacher-card-info"><h3 style="margin:0">${U.esc(t.name)}</h3><div class="muted">${U.esc(t.subject || '')} · ${U.esc(t.qualification || '')}</div><p>Phone: ${U.esc(t.phone || '—')}</p><p>Email: ${U.esc(t.email || '—')}</p></div><img src="${U.photoUrl(t.photo)}" alt="${U.esc(t.name)} photo" class="passport-photo teacher-passport" loading="lazy" onerror="this.onerror=null;this.src='${U.photoUrl('')}';"></div><div class="teacher-card-class">Class: ${U.esc(t.class_name || '')} · ${U.esc(t.batch || '')}</div></article>`).join('') || '<div class="empty">No teacher assigned.</div>');
  }

  async function enquiries() {
    const status=q('[data-status]'), body=q('[data-body]');
    const load=async()=>{
      const rows=await Api.get('/admin/enquiries',{status:status?.value||''});
      fill(body,rows.map(e=>`<tr><td>${U.datetime(e.created_at)}</td><td data-swipe-handle><b>${U.esc(e.name)}</b></td><td>${U.esc(e.phone)}</td><td style="white-space:pre-wrap;max-width:360px">${U.esc(e.message)}</td><td><span class="badge ${e.status==='new'?'due':e.status==='resolved'?'paid':'active'}">${U.esc(e.status)}</span></td><td data-swipe-actions hidden><div class="right"><button type="button" class="btn warning small" data-enquiry-edit="${e.id}">Update</button><button type="button" class="btn danger small" data-enquiry-delete="${e.id}">Delete</button></div></td></tr>`).join('')||tableEmpty(6,'No enquiries yet. Messages sent from the public Contact form will appear here.'));
      body?.querySelectorAll('[data-enquiry-edit]').forEach(btn=>btn.onclick=async()=>{const item=rows.find(x=>String(x.id)===String(btn.dataset.enquiryEdit));if(!item)return;const m=U.modal('Update enquiry',`<form id="enquiryEdit" class="form"><div><label class="label">Name</label><input class="input" value="${U.esc(item.name)}" disabled></div><div><label class="label">Phone</label><input class="input" value="${U.esc(item.phone)}" disabled></div><div class="full"><label class="label">Message</label><textarea class="input" rows="5" disabled>${U.esc(item.message)}</textarea></div><div><label class="label">Status</label><select class="select" name="status"><option value="new" ${item.status==='new'?'selected':''}>New</option><option value="read" ${item.status==='read'?'selected':''}>Read</option><option value="resolved" ${item.status==='resolved'?'selected':''}>Resolved</option></select></div><div><label class="label">Admin note</label><textarea class="input" name="admin_note" rows="3">${U.esc(item.admin_note||'')}</textarea></div><div class="full right" style="justify-content:flex-end"><button class="btn primary">Save update</button></div></form>`);m.querySelector('#enquiryEdit').onsubmit=async ev=>{ev.preventDefault();const submit=ev.currentTarget.querySelector('button');if(submit.disabled)return;submit.disabled=true;try{await Api.put(`/admin/enquiries/${item.id}`,formObj(ev.currentTarget));await saved(submit);m.remove();U.toast('Enquiry updated');load()}catch(x){U.toast(x.message,'error')}finally{submit.disabled=false}};});
    };
    body?.addEventListener('click',async ev=>{
      const btn=ev.target.closest('[data-enquiry-delete]'); if(!btn)return;
      const id=btn.dataset.enquiryDelete;
      U.confirm('Delete enquiry?','This permanently deletes the selected enquiry.',async()=>{
        try{await Api.del(`/admin/enquiries/${id}`);await fold(btn);U.toast('Enquiry deleted');await load();}
        catch(err){U.toast(err.message||'Could not delete enquiry','error');}
      });
    });
    status?.addEventListener('change',load);
    q('[data-refresh-enquiries]')?.addEventListener('click',load);
    await load();
  }

  async function adminComplaints() {
    const body=q('[data-body]'), status=q('[data-status]'); let rows=[];
    const load=async()=>{
      rows=await Api.get('/complaints',{status:status?.value||''});
      fill(body,rows.map(c=>`<tr>
        <td data-swipe-handle data-label="Complaint"><b>${U.esc(c.subject)}</b><div class="muted complaint-description">${U.esc(c.description)}</div></td>
        <td data-label="Class">${U.esc(c.class_name || 'Not mentioned')}</td>
        <td data-label="Status"><span class="badge ${c.status==='resolved'?'paid':c.status==='in_progress'?'active':'due'}">${U.esc(c.status.replace('_',' '))}</span></td>
        <td data-swipe-actions hidden><div class="right"><button class="btn warning small" data-complaint-edit="${c.id}">Update</button><button class="btn danger small" data-complaint-delete="${c.id}">Delete</button></div></td>
      </tr>`).join('')||tableEmpty(4,'No complaints found.'));
    };
    status?.addEventListener('change',load);
    body?.addEventListener('click',async e=>{
      const deleteButton=e.target.closest('[data-complaint-delete]');
      if(deleteButton){const id=deleteButton.dataset.complaintDelete;U.confirm('Delete complaint?','This permanently deletes the selected complaint.',async()=>{try{await Api.del(`/complaints/${id}`);await fold(deleteButton);U.toast('Complaint deleted');await load();}catch(err){U.toast(err.message||'Could not delete complaint','error');}});return;}
      const id=e.target.closest('[data-complaint-edit]')?.dataset.complaintEdit;if(!id)return;
      const c=rows.find(x=>String(x.id)===String(id));if(!c)return;
      const m=U.modal('Update complaint',`<form id="complaintEdit" class="form">
        <div class="full"><label class="label">Complaint</label><div class="card pad complaint-readonly"><b>${U.esc(c.subject)}</b><p>${U.esc(c.description)}</p></div></div>
        <div><label class="label">Class</label><input class="input" value="${U.esc(c.class_name || 'Not mentioned')}" disabled></div>
        <div><label class="label">Status</label><select class="select" name="status"><option value="open" ${c.status==='open'?'selected':''}>Open</option><option value="in_progress" ${c.status==='in_progress'?'selected':''}>In progress</option><option value="resolved" ${c.status==='resolved'?'selected':''}>Resolved</option></select></div>
        <div class="full"><label class="label">Admin note</label><textarea class="input" name="admin_note" rows="3">${U.esc(c.admin_note||'')}</textarea></div>
        <div class="full right" style="justify-content:flex-end"><button type="button" class="btn secondary" data-close>Cancel</button><button class="btn primary" type="submit">Save update</button></div>
      </form>`);
      m.querySelector('#complaintEdit').onsubmit=async ev=>{ev.preventDefault();const btn=ev.currentTarget.querySelector('button[type="submit"]');btn.disabled=true;try{await Api.put(`/complaints/${id}`,formObj(ev.currentTarget));await saved(btn);m.remove();U.toast('Complaint updated');load()}catch(x){U.toast(x.message,'error')}finally{btn.disabled=false;}};
    });
    await load();
  }
  async function studentComplaints() {
    const body=q('[data-body]'), form=q('[data-complaint-form]'), mention=q('[name="mention_class"]'), classWrap=q('[data-class-wrap]'), classSelect=q('[name="class_id"]');
    try {
      const classes=await Api.get('/student/complaint-classes');
      fill(classSelect,'<option value="">Select class</option>'+classes.map(c=>`<option value="${c.id}">${U.esc(c.label)}${c.subject?` · ${U.esc(c.subject)}`:''}</option>`).join(''));
    } catch(e) { fill(classSelect,'<option value="">No assigned classes</option>'); }
    const syncClass=()=>{const on=Boolean(mention?.checked);if(classWrap)classWrap.hidden=!on;if(classSelect){classSelect.required=on;if(!on)classSelect.value='';}};
    mention?.addEventListener('change',syncClass); syncClass();
    const load=async()=>{
      const rows=await Api.get('/student/complaints');
      fill(body,rows.map(c=>`<tr><td>${U.date(c.complaint_date)}</td><td>${U.esc(c.subject)}</td><td>${U.esc(c.description)}</td><td>${U.esc(c.class_id?'Class mentioned':'Class not mentioned')}</td><td><span class="badge ${c.status==='resolved'?'paid':c.status==='in_progress'?'active':'due'}">${U.esc(c.status.replace('_',' '))}</span></td><td>${U.esc(c.admin_note||'—')}</td></tr>`).join('')||tableEmpty(6,'You have not submitted any complaints yet.'));
    };
    form?.addEventListener('submit',async e=>{e.preventDefault();const btn=form.querySelector('button[type="submit"]');if(btn)btn.disabled=true;try{const data=formObj(form);data.mention_class=Boolean(mention?.checked);if(!data.mention_class)delete data.class_id;await window.RMCTIMotion.withButtonProgress(btn, () => Api.post('/student/complaints', data));form.reset();form.querySelector('[name="complaint_date"]').value=U.today();syncClass();U.toast('Complaint submitted successfully');load()}catch(x){U.toast(x.message,'error')}finally{if(btn)btn.disabled=false}});
    const dateInput=form?.querySelector('[name="complaint_date"]');if(dateInput&&!dateInput.value)dateInput.value=U.today();await load();
  }
  async function attachmentsPage() {
    const isAdmin=document.body.dataset.role==='admin';
    const list=q(isAdmin?'[data-attachment-list]':'[data-notice-list]');
    const form=q('[data-attachment-form]');
    const target=form?.querySelector('[data-attachment-target]');
    const studentWrap=form?.querySelector('[data-attachment-student]');
    const classWrap=form?.querySelector('[data-attachment-class]');
    const studentSelect=form?.querySelector('[data-attachment-student-select]');
    const studentPicker=studentSelect ? StudentPicker.attach(studentSelect) : null;
    const classSelect=form?.querySelector('[data-attachment-class-select]');
    const load=async()=>{
      const rows=await Api.get('/attachments');
      if(!rows.length){fill(list,'<div class="empty">No files have been published yet.</div>');return;}
      fill(list,rows.map(x=>{
        const recipient=x.target_type==='student'?'One student':x.target_type==='class'?'One class':'Everyone';
        return `<article class="card pad" style="display:flex;justify-content:space-between;gap:14px;align-items:center;flex-wrap:wrap;margin-bottom:10px"><div><b>${U.esc(x.title)}</b><div class="muted">${U.esc(x.filename)} · ${U.esc(recipient)} · ${(Number(x.file_size)/1024/1024).toFixed(2)} MB · ${U.datetime(x.created_at)}</div></div><div class="right"><button type="button" class="btn secondary small" data-open-file="${x.id}">View / Open</button>${isAdmin?`<button type="button" class="btn danger small" data-delete-file="${x.id}">Delete</button>`:''}</div></article>`;
      }).join(''));
    };
    const loadRecipients=async()=>{
      if(!isAdmin)return;
      try{
        const [students,classes]=await Promise.all([Api.get('/students',{select:'1',status:'active',limit:500}),Api.get('/classes',{status:'active'})]);
        studentPicker.setOptions(students.map(s=>({value:s.id,label:`${s.name} (${s.student_id})`})));
        fill(classSelect,'<option value="">Select class</option>'+classes.map(c=>`<option value="${c.id}">${U.esc(c.class_name)} · ${U.esc(c.batch)} · ${U.esc(c.subject)}${c.course_type==='free'?' · FREE':' · PAID'}</option>`).join(''));
      }catch(e){U.toast(e.message||'Could not load recipients','error');}
    };
    const syncTarget=()=>{
      const type=target?.value||'all';
      if(studentWrap)studentWrap.style.display=type==='student'?'block':'none';
      if(classWrap)classWrap.style.display=type==='class'?'block':'none';
      if(studentPicker){studentPicker.setRequired(type==='student');if(type!=='student') studentPicker.setValue('');}
      if(classSelect)classSelect.required=type==='class';
    };
    target?.addEventListener('change',syncTarget);
    list?.addEventListener('click',async e=>{
      const open=e.target.closest('[data-open-file]')?.dataset.openFile;
      const del=e.target.closest('[data-delete-file]')?.dataset.deleteFile;
      if(del){U.confirm('Delete attachment?', 'This file will be permanently deleted from the institute notice board.', async()=>{try{await Api.del(`/admin/attachments/${del}`);await fold(e.target,'article');U.toast('File deleted');load();}catch(x){U.toast(x.message,'error')}});return;}
      if(!open)return;
      try{const r=await fetch(`${API}/attachments/${open}/download`,{credentials:'include'});if(!r.ok){let message='Could not open file';try{const body=await r.json();message=body.message||body.error||message;}catch(_){}throw Error(message);}const blob=await r.blob();const url=URL.createObjectURL(blob);window.open(url,'_blank','noopener');setTimeout(()=>URL.revokeObjectURL(url),60000);}catch(x){U.toast(x.message||'Could not open file','error')}
    });
    form?.addEventListener('submit',async e=>{
      e.preventDefault();const btn=form.querySelector('button[type="submit"]');btn.disabled=true;
      try{
        const fd=new FormData(form);
        if(fd.get('target_type')==='all'){fd.delete('target_student_id');fd.delete('target_class_id');}
        await Api.uploadForm('/admin/attachments', fd, btn);
        form.reset();syncTarget();U.toast('File sent successfully');await load();
      }catch(x){U.toast(x.message||'Could not upload file','error')}finally{btn.disabled=false;}
    });
    syncTarget();await loadRecipients();await load();
  }
  async function auditLogs() {
    const rows = await Api.get('/audit-logs');
    fill(q('[data-body]'), rows.map((x) => `<tr><td>${U.datetime(x.created_at)}</td><td>${U.esc(x.action)}</td><td>${U.esc(x.entity_type)}</td><td>${U.esc(x.entity_id || '—')}</td><td>${U.esc(x.description || '')}</td></tr>`).join('') || tableEmpty(5, 'No audit history yet.'));
  }

  async function studentFees() {
    const d = await Api.get('/student/dashboard'); const f = await Api.get(`/fees/student/${d.student.id}`);
    const totalDue=Number(f.total_due||0);
    const totalPaid=Number(f.total_paid||0);
    fill(q('[data-fees]'), `<div class="g3"><div><div class="muted">Current monthly fee</div><div class="statv">${U.money(f.current_monthly_fee)}</div></div><div><div class="muted">Total Paid</div><div class="statv">${U.money(f.total_paid ?? totalPaid)}</div><small class="muted">Actual cash received</small></div><div><div class="muted">Total Discount</div><div class="statv">${U.money(f.total_discount||0)}</div><small class="muted">Fee waivers / discounts</small></div><div><div class="muted">Total Remaining</div><div class="statv">${U.money(f.total_remaining ?? totalDue)}</div><small class="muted">After payments and discounts</small></div></div><div class="table" style="margin-top:18px"><table><thead><tr><th>Month</th><th>Original Fee</th><th>Paid</th><th>Discount</th><th>Remaining</th><th>Status</th><th>Payment Date</th><th>Receipt</th></tr></thead><tbody>${(f.history || []).map((h) => `<tr><td>${U.esc(h.month_label)}</td><td data-amount>${U.money(h.original_due ?? h.amount)}</td><td data-amount>${U.money(h.paid_amount)}</td><td data-amount>${U.money(h.discount_amount||0)}</td><td><b data-amount>${U.money(h.due_amount)}</b></td><td><span class="badge ${h.status === 'PAID' ? 'paid' : h.status === 'PARTIAL' ? 'partial' : h.status === 'DUE' ? 'due' : 'inactive'}">${U.esc(h.status)}</span></td><td>${h.payment_date ? U.date(h.payment_date) : '—'}</td><td>${U.esc(h.receipt_number || '—')}</td></tr>`).join('') || '<tr><td colspan="8" class="empty">No fee history.</td></tr>'}</tbody></table></div>`);
  }


  return { auth, dashboard, teachersPage, studentsPage, allClasses, registerPage, feeStructure, allocationPage, feePayment, receipts, receiptPrint, attachmentsPage, workPage, studentList, studentFees, teacherStudents, teacherClasses, auditLogs, studentDetails, adminComplaints, enquiries, studentComplaints, reportsPage, analyticsPage };
})();
