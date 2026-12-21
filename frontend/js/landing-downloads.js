(() => {
    const dialog = document.getElementById('landingDownloadDialog');
    const title = document.getElementById('landingDownloadTitle');
    const form = document.getElementById('landingDownloadForm');
    const fields = form.querySelector('fieldset');
    const submit = document.getElementById('landingDownloadSubmit');
    const feedback = document.getElementById('landingDownloadFeedback');
    const due = document.getElementById('landingDownloadDue');
    const message = document.getElementById('landingDownloadMessage');
    let documentType;
    let activeRequest;
    let returnFocus;

    function setDisclosure(button, content, open) {
        button.setAttribute('aria-expanded', String(open));
        content.hidden = !open;
    }

    function setFeedback(state = '', text = '') {
        feedback.dataset.state = state;
        due.hidden = state !== 'due';
        message.textContent = text;
    }

    function setField(name, visible) {
        const input = form.elements[name];
        input.closest('.landing-download-field').hidden = !visible;
        input.disabled = !visible;
    }

    function downloadFilename(response, documentType) {
        const disposition = response.headers.get('Content-Disposition') || '';
        const encoded = disposition.match(/(?:^|;)\s*filename\*=UTF-8''([^;]+)/i);
        const plain = disposition.match(/(?:^|;)\s*filename=(?:"([^"]*)"|([^;]+))/i);
        let filename = plain?.[1] || plain?.[2];
        if (encoded) {
            try {
                filename = decodeURIComponent(encoded[1]);
            } catch {
                // Keep the regular filename when the extended value cannot be decoded.
            }
        }
        const extensions = {
            'application/pdf': '.pdf',
            'image/jpeg': '.jpg',
            'image/png': '.png',
            'application/zip': '.zip',
        };
        const contentType = response.headers.get('Content-Type')?.split(';', 1)[0];
        const defaultName = documentType.replaceAll('_', '-') + (extensions[contentType] || '');
        return filename?.split(/[\\/]/).pop().trim() || defaultName;
    }

    function openDownload(option, officialButton) {
        returnFocus = officialButton;
        documentType = option.dataset.documentType;
        const receipt = documentType === 'receipt';
        const studentDocument = receipt || documentType === 'id_card';
        title.textContent = `Download ${option.textContent.trim()}`;
        form.reset();
        setFeedback();
        setField('student_id', true);
        setField('course_id', false);
        setField('password', studentDocument);
        setField('month', receipt);
        dialog.showModal();
        window.RMCTIMotion?.openFrom(dialog, officialButton);
        form.elements.student_id.focus();
    }

    document.querySelectorAll('[data-official-menu]').forEach(menu => {
        const officialButton = menu.querySelector('[data-official-toggle]');
        const panel = menu.querySelector('[data-official-panel]');
        const downloadButton = menu.querySelector('[data-download-toggle]');
        const options = menu.querySelector('[data-download-options]');

        function closeOfficial() {
            setDisclosure(officialButton, panel, false);
            setDisclosure(downloadButton, options, false);
        }

        officialButton.addEventListener('click', () => {
            if (!panel.hidden) {
                closeOfficial();
                return;
            }
            setDisclosure(officialButton, panel, true);
            window.RMCTIMotion?.openFrom(panel, officialButton);
        });
        downloadButton.addEventListener('click', () => {
            setDisclosure(downloadButton, options, options.hidden);
            if (!options.hidden) window.RMCTIMotion?.openFrom(options, downloadButton);
        });
        menu.addEventListener('focusout', event => {
            if (event.relatedTarget && !menu.contains(event.relatedTarget)) closeOfficial();
        });
        document.addEventListener('click', event => {
            if (!menu.contains(event.target)) closeOfficial();
        });
        menu.addEventListener('keydown', event => {
            if (event.key !== 'Escape' || panel.hidden) return;
            event.preventDefault();
            if (!options.hidden) {
                setDisclosure(downloadButton, options, false);
                downloadButton.focus();
            } else {
                closeOfficial();
                officialButton.focus();
            }
        });
        options.addEventListener('click', event => {
            const option = event.target.closest('[data-document-type]');
            if (!option) return;
            closeOfficial();
            openDownload(option, officialButton);
        });
    });

    document.getElementById('landingDownloadClose').addEventListener('click', () => dialog.close());
    dialog.addEventListener('close', () => {
        activeRequest?.abort();
        activeRequest = null;
        fields.disabled = false;
        submit.textContent = 'Download';
        form.reset();
        setFeedback();
        if (returnFocus?.getClientRects().length) returnFocus.focus();
    });

    form.addEventListener('input', () => setFeedback());
    form.elements.student_id.addEventListener('input', () => {
        form.elements.course_id.replaceChildren(new Option('Select a course', ''));
        setField('course_id', false);
    });
    form.elements.course_id.addEventListener('change', () => {
        if (form.elements.course_id.value) form.requestSubmit();
    });
    form.addEventListener('submit', async event => {
        event.preventDefault();
        if (activeRequest || !documentType) return;

        const studentDocument = documentType === 'id_card' || documentType === 'receipt';
        const endpoint = studentDocument ? 'student-documents' : 'official-documents';
        const payload = {document_type: documentType};
        if (studentDocument) {
            payload.student_id = form.elements.student_id.value.trim();
            payload.password = form.elements.password.value;
            if (documentType === 'receipt') payload.month = form.elements.month.value;
        } else {
            payload.student_id = form.elements.student_id.value.trim();
            if (form.elements.course_id.value) payload.course_id = Number(form.elements.course_id.value);
        }

        const controller = new AbortController();
        activeRequest = controller;
        fields.disabled = true;
        submit.textContent = 'Preparing download…';
        setFeedback();

        try {
            const response = await fetch(`${LANDING_API}/public/${endpoint}/download`, {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify(payload),
                credentials: 'omit',
                cache: 'no-store',
                signal: controller.signal,
            });
            const contentType = response.headers.get('Content-Type') || '';
            if (!response.ok || /application\/json|text\/html/i.test(contentType)) {
                const error = await response.json().catch(() => ({}));
                if (activeRequest !== controller) return;
                if (response.ok && !studentDocument && Array.isArray(error.data?.courses)) {
                    form.elements.course_id.replaceChildren(new Option('Select a course', ''), ...error.data.courses.map(course => new Option(course.name, course.id)));
                    setField('course_id', true);
                    setFeedback('success', 'Choose the course whose document you want to download.');
                } else if (documentType === 'receipt' && error.code === 'FEE_DUE') {
                    setFeedback('due', error.message || 'The fee is due for this month.');
                } else {
                    setFeedback('error', error.message || 'Could not download the document. Please try again.');
                }
                return;
            }

            const blob = await response.blob();
            if (activeRequest !== controller) return;
            const url = URL.createObjectURL(blob);
            const link = document.createElement('a');
            link.href = url;
            link.download = downloadFilename(response, documentType);
            document.body.append(link);
            link.click();
            link.remove();
            setTimeout(() => URL.revokeObjectURL(url), 1000);
            form.elements.password.value = '';
            setFeedback('success', 'Your download has started.');
        } catch {
            if (activeRequest === controller) {
                setFeedback('error', 'Could not download the document. Please try again.');
            }
        } finally {
            if (activeRequest === controller) {
                activeRequest = null;
                fields.disabled = false;
                submit.textContent = 'Download';
            }
        }
    });
})();
