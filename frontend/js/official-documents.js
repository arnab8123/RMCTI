(() => {
  const form = document.getElementById('official-document-form');
  const status = document.getElementById('official-document-status');
  const submit = form.querySelector('button[type="submit"]');
  const registration = form.elements.registration_number;
  const fileInput = form.elements.file;
  const maxFileSize = 10 * 1024 * 1024;

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (submit.disabled) return;

    const registrationNumber = registration.value.trim();
    if (!registrationNumber) {
      status.textContent = 'Enter a registration number.';
      registration.focus();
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
        registration_number: registrationNumber,
        file
      }, submit);
      status.textContent = 'Official document uploaded.';
      form.reset();
    } catch (error) {
      status.textContent = error.message || 'Could not upload the document. Please try again.';
    } finally {
      submit.disabled = false;
    }
  });
})();
