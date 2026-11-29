/* Shared presentation bindings; workflow values and task ownership stay in each app. */
document.querySelectorAll('.tool-field').forEach(field => {
    const input = field.querySelector('input,select,textarea');
    if (input && !input.hasAttribute('aria-label')) input.setAttribute('aria-label', field.querySelector('span').textContent);
});
document.querySelectorAll('[data-value]').forEach(input => {
    input.addEventListener('input', () => {
        document.getElementById(input.dataset.value).textContent = input.value;
    });
});
document.querySelectorAll('[data-checkbox]').forEach(button => {
    const input = document.getElementById(button.dataset.checkbox);
    button.addEventListener('click', () => {
        input.checked = !input.checked;
        button.setAttribute('aria-pressed', String(input.checked));
        input.dispatchEvent(new Event('change', { bubbles: true }));
    });
});
document.querySelectorAll('.tool-toggle:not([data-checkbox])').forEach(button => {
    button.addEventListener('click', () => button.setAttribute('aria-pressed', String(button.classList.contains('on'))));
});
document.querySelectorAll('[data-range-value]').forEach(output => {
    const input = document.getElementById(output.dataset.rangeValue);
    const sync = () => { output.value = input.value; };
    input.addEventListener('input', sync);
    input.addEventListener('change', sync);
    sync();
});
document.querySelectorAll('[data-live-value]').forEach(input => {
    const output = document.createElement('output');
    output.setAttribute('for', input.id);
    input.after(output);
    const sync = () => { output.value = input.value; };
    input.addEventListener('input', sync);
    sync();
});
