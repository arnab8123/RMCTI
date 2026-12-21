/* Keep the real select as the form value while making its visible field searchable. */
window.StudentPicker = (() => {
  let sequence = 0;

  function attach(select, {placeholder = 'Search or select a student', required = select.required} = {}) {
    const id = select.id || `student-picker-${++sequence}`;
    select.id = id;
    const label = select.previousElementSibling;
    const wrapper = document.createElement('div');
    wrapper.className = 'student-picker';
    const control = document.createElement('div');
    control.className = 'student-picker-control';
    const input = document.createElement('input');
    input.id = `${id}-search`;
    input.type = 'text';
    input.placeholder = placeholder;
    input.autocomplete = 'off';
    input.setAttribute('role', 'combobox');
    input.setAttribute('aria-autocomplete', 'list');
    input.setAttribute('aria-label', 'Student');
    const options = document.createElement('div');
    options.id = `${id}-options`;
    options.className = 'student-picker-options';
    options.setAttribute('role', 'listbox');
    options.setAttribute('aria-label', 'Students');
    options.hidden = true;
    input.setAttribute('aria-controls', options.id);
    input.setAttribute('aria-expanded', 'false');
    if (label?.tagName === 'LABEL') label.htmlFor = input.id;
    select.before(wrapper);
    control.append(input);
    wrapper.append(control, options, select);
    select.hidden = true;
    select.required = false;
    let choices = [];
    let requiredSelection = required;

    function validate() {
      input.required = requiredSelection;
      input.setCustomValidity((requiredSelection || input.value.trim()) && !select.value ? 'Select a student from the list.' : '');
    }
    function close() {
      options.hidden = true;
      input.setAttribute('aria-expanded', 'false');
    }
    function positionModalOptions() {
      if (!wrapper.closest('[data-add-course-student]')) return;
      const rect = control.getBoundingClientRect();
      const below = window.innerHeight - rect.bottom - 14;
      const above = rect.top - 14;
      const opensUp = below < 150 && above > below;
      options.classList.toggle('opens-up', opensUp);
      options.style.maxHeight = `${Math.max(48, Math.min(250, opensUp ? above : below))}px`;
    }
    function render(query = '') {
      const term = query.trim().toLowerCase();
      const matches = choices.filter(item => item.search.includes(term));
      options.replaceChildren(...matches.map(item => {
        const button = document.createElement('button');
        button.type = 'button';
        button.setAttribute('role', 'option');
        button.setAttribute('aria-selected', String(item.value === select.value));
        button.dataset.value = item.value;
        button.textContent = item.label;
        return button;
      }));
      if (!matches.length) {
        const empty = document.createElement('div');
        empty.className = 'empty';
        empty.textContent = 'No matching students.';
        options.append(empty);
      }
      const wasHidden = options.hidden;
      options.hidden = false;
      input.setAttribute('aria-expanded', 'true');
      positionModalOptions();
      if (wasHidden) window.RMCTIMotion?.openFrom(options, input);
    }
    function open() {
      if (!options.hidden) return;
      render();
      input.select();
    }
    function setValue(value = '', notify = false) {
      select.value = String(value);
      input.value = choices.find(item => item.value === select.value)?.label || '';
      validate();
      if (notify) select.dispatchEvent(new Event('change', {bubbles:true}));
    }
    function setOptions(items, selected = select.value) {
      choices = items.map(item => ({value:String(item.value), label:item.label, search:`${item.label} ${item.search || ''}`.toLowerCase()}));
      select.replaceChildren(new Option('Select a student',''), ...choices.map(item => new Option(item.label,item.value)));
      setValue(selected);
      close();
    }
    input.addEventListener('focus', open);
    input.addEventListener('click', () => { open(); if (select.value) input.select(); });
    input.addEventListener('input', () => {
      const selected = select.value;
      select.value = '';
      validate();
      if (selected) select.dispatchEvent(new Event('change',{bubbles:true}));
      render(input.value);
    });
    options.addEventListener('click', event => {
      const option = event.target.closest('[data-value]');
      if (!option) return;
      setValue(option.dataset.value, true);
      input.focus();
      close();
    });
    wrapper.addEventListener('focusout', event => {
      if (!wrapper.contains(event.relatedTarget)) {
        close();
        if (!select.value) { input.value = ''; validate(); }
      }
    });
    wrapper.addEventListener('keydown', event => {
      if (event.key === 'Escape') { event.preventDefault(); input.focus(); close(); }
      else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        if (options.hidden) render();
        const entries = [...options.querySelectorAll('[role=option]')];
        const index = entries.indexOf(document.activeElement);
        const step = event.key === 'ArrowDown' ? 1 : -1;
        entries[index < 0 ? (step > 0 ? 0 : entries.length - 1) : Math.max(0, Math.min(entries.length - 1,index + step))]?.focus();
      } else if (event.key === 'Enter' && event.target === input) {
        event.preventDefault();
        if (options.hidden) render();
        else options.querySelector('[role=option]')?.click();
      }
    });
    select.form?.addEventListener('reset', () => setTimeout(() => { setValue(select.value); close(); }, 0));
    validate();
    return {input, setOptions, setValue, setRequired(value) {requiredSelection = Boolean(value); validate();}};
  }
  return {attach};
})();
