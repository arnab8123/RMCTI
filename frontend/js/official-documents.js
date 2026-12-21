(() => {
  const form = document.getElementById('official-document-form');
  const status = document.getElementById('official-document-status');
  const submit = form.querySelector('button[type="submit"]');
  const student = form.elements.student_id;
  const course = form.elements.course_id;
  const picker = StudentPicker.attach(student);
  const studentSearch = picker.input;
  studentSearch.disabled = true;
  let students = [];
  const fileInput = form.elements.file;
  const list = document.getElementById('official-document-list');
  const listStatus = document.getElementById('official-document-list-status');
  const selectAll = document.getElementById('official-document-select-all');
  const deleteSelected = document.getElementById('official-document-delete-selected');
  const maxFileSize = 10 * 1024 * 1024;
  const batchSize = 100;
  const labels = {result: 'Result', registration_certificate: 'Registration Certificate', admit_card: 'Admit Card', certificate: 'Certificate'};
  const selection = new Set();
  let documents = [];
  let busy = false;

  function updateControls() {
    selectAll.disabled = busy || !documents.length;
    selectAll.checked = Boolean(documents.length) && selection.size === documents.length;
    selectAll.indeterminate = selection.size > 0 && selection.size < documents.length;
    deleteSelected.disabled = busy || !selection.size;
    list.querySelectorAll('button, input').forEach(control => { control.disabled = busy; });
  }

  function renderDocuments() {
    if (!documents.length) {
      list.innerHTML = '<tr><td colspan="7" class="empty">No official documents uploaded.</td></tr>';
      updateControls();
      return;
    }
    list.innerHTML = documents.map((document, index) => {
      const type = labels[document.document_type];
      const name = `${type} for ${document.student_id} (${document.course_name})`;
      return `<tr>
        <td><input type="checkbox" data-select-document="${index}" aria-label="${U.esc(`Select ${name}`)}" ${selection.has(document) ? 'checked' : ''}></td>
        <td>${U.esc(document.student_id)}</td>
        <td>${U.esc(document.course_name)}</td>
        <td>${U.esc(type)}</td>
        <td>${U.esc(document.filename)}${document.storage !== 'R2' ? '<br><small>Migration required</small>' : ''}</td>
        <td>${U.esc(document.uploaded_at ? U.datetime(document.uploaded_at) : '—')}</td>
        <td><button class="btn danger small" type="button" data-delete-document="${index}" data-hold-confirm aria-label="${U.esc(`Delete ${name}`)}">Delete</button></td>
      </tr>`;
    }).join('');
    updateControls();
  }

  async function loadDocuments() {
    const refreshed = await Api.get('/admin/official-documents');
    if (busy) {
      // A batch can partially succeed. Keep skipped or replaced documents visible.
      const key = doc => JSON.stringify([doc.document_type, doc.student_id, doc.course_id]);
      const remaining = new Set(refreshed.map(key));
      await window.RMCTIMotion.collapse(documents.flatMap((doc, i) =>
        remaining.has(key(doc)) ? [] : [list.rows[i]]));
    }
    documents = refreshed;
    selection.clear();
    renderDocuments();
  }

  selectAll.addEventListener('change', () => {
    selection.clear();
    if (selectAll.checked) documents.forEach(document => selection.add(document));
    list.querySelectorAll('[data-select-document]').forEach(box => { box.checked = selectAll.checked; });
    updateControls();
  });

  list.addEventListener('change', (event) => {
    const checkbox = event.target.closest('[data-select-document]');
    if (!checkbox) return;
    const document = documents[Number(checkbox.dataset.selectDocument)];
    if (checkbox.checked) selection.add(document);
    else selection.delete(document);
    updateControls();
  });

  async function deleteDocuments(button, targets) {
    if (busy || !targets.length || submit.disabled) return;
    busy = true;
    submit.disabled = true;
    updateControls();
    let removed = 0;
    let skipped = 0;
    let pending = 0;
    try {
      await window.RMCTIMotion.withButtonProgress(button, async report => {
        for (let offset = 0; offset < targets.length; offset += batchSize) {
          const batch = targets.slice(offset, offset + batchSize);
          const entries = batch.map(({document_type, student_id, course_id, revision}) => ({document_type, student_id, course_id, revision}));
          const result = await Api.post('/admin/official-documents/delete', {documents: entries});
          removed += result.deleted;
          skipped += result.skipped;
          pending += result.cleanup_pending;
          report(Math.min(offset + batch.length, targets.length) / targets.length);
        }
      }, 'Deleting');
      listStatus.textContent = [
        `Deleted ${removed} document${removed === 1 ? '' : 's'}.`,
        skipped ? `${skipped} changed or were already deleted. Review the refreshed list before retrying.` : '',
        pending ? 'Some R2 objects are queued for cleanup.' : '',
      ].filter(Boolean).join(' ');
      U.toast(listStatus.textContent, skipped || pending ? 'warning' : 'success');
    } catch (error) {
      listStatus.textContent = `${removed ? `Deleted ${removed} before the request stopped. ` : ''}${error.message || 'Could not delete the selected documents.'}`;
      U.toast(listStatus.textContent, 'error');
    }
    try {
      await loadDocuments();
    } catch (error) {
      selection.clear();
      documents = [];
      renderDocuments();
      listStatus.textContent += ` Could not refresh the list. ${error.message}`;
    } finally {
      busy = false;
      submit.disabled = false;
      updateControls();
    }
  }

  list.addEventListener('click', (event) => {
    const button = event.target.closest('[data-delete-document]');
    if (button) deleteDocuments(button, [documents[Number(button.dataset.deleteDocument)]]);
  });
  deleteSelected.addEventListener('click', () => deleteDocuments(deleteSelected, [...selection]));

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (submit.disabled) return;

    if (!student.value || !course.value) {
      status.textContent = 'Select a student and course.';
      studentSearch.focus();
      return;
    }
    const file = fileInput.files[0];
    if (!file || !/\.(pdf|jpe?g|png)$/i.test(file.name) || !file.size || file.size > maxFileSize) {
      status.textContent = 'Select a PDF, JPG, or PNG file up to 10 MB.';
      fileInput.focus();
      return;
    }

    submit.disabled = true;
    status.textContent = 'Uploading document…';
    try {
      await Api.uploadFields('/admin/official-documents', {
        document_type: form.elements.document_type.value,
        student_id: student.value,
        course_id: course.value,
        file
      }, submit);
      status.textContent = 'Official document uploaded.';
      U.toast(status.textContent);
      form.reset();
      picker.setValue('');
      updateCourses();
      loadDocuments().catch(error => { listStatus.textContent = error.message; });
    } catch (error) {
      status.textContent = error.message || 'Could not upload the document. Please try again.';
    } finally {
      submit.disabled = false;
    }
  });

  function updateCourses() {
    const choices = students.find(item => item.id === student.value)?.courses || [];
    course.replaceChildren(new Option(choices.length ? 'Select a course' : 'No enrolled or completed courses', ''), ...choices.map(item => new Option(item.name, item.id)));
    course.dispatchEvent(new Event('change', {bubbles: true}));
  }

  student.addEventListener('change', updateCourses);
  document.addEventListener('DOMContentLoaded', () => {
    Api.get('/admin/official-documents/students').then(items => {
      students = items;
      picker.setOptions(items.map(item => ({value:item.id, label:`${item.name} (${item.id})`})));
      studentSearch.disabled = false;
      student.dispatchEvent(new Event('change', {bubbles: true}));
    }).catch(error => { status.textContent = error.message; });
    loadDocuments().catch(error => {
      list.innerHTML = '<tr><td colspan="7" class="empty">Could not load official documents.</td></tr>';
      listStatus.textContent = error.message;
    });
  }, {once: true});
})();
