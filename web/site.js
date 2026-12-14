document.addEventListener('click', async (event) => {
  const link = event.target.closest('[data-more]');
  if (!link || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  if (link.dataset.busy) return;
  link.dataset.busy = 'true';
  link.setAttribute('aria-disabled', 'true');
  link.textContent = 'Загрузка…';
  try {
    const url = new URL(link.href);
    url.searchParams.set('fragment', '1');
    const response = await fetch(url, {headers: {'Accept': 'text/html'}});
    if (!response.ok) throw new Error('history unavailable');
    const doc = new DOMParser().parseFromString(await response.text(), 'text/html');
    const days = doc.getElementById('history-days');
    const more = doc.getElementById('history-more');
    if (!days || !more) throw new Error('invalid history response');
    const target = document.getElementById('history-days');
    const first = days.firstElementChild;
    target.append(...days.children);
    document.getElementById('history-more').replaceWith(more);
    if (first) {
      first.querySelector('h2').setAttribute('tabindex', '-1');
      first.querySelector('h2').focus({preventScroll:true});
    }
  } catch (error) {
    link.textContent = 'Повторить загрузку';
    link.removeAttribute('aria-disabled');
    delete link.dataset.busy;
    let message = document.getElementById('history-error');
    if (!message) {
      message = document.createElement('p');
      message.id = 'history-error';
      message.className = 'more-error';
      message.setAttribute('role', 'alert');
      link.after(message);
    }
    message.textContent = 'Не удалось загрузить историю. Попробуйте еще раз.';
  }
});

document.getElementById('clear-audience')?.addEventListener('click', () => {
  const form = document.getElementById('crm-search-form');
  if (form.dataset.busy) return;
  form.elements.query.value = '';
  form.elements.query.focus();
});

let copyAttempt = 0;
document.addEventListener('click', async (event) => {
  const button = event.target.closest('[data-copy]');
  if (!button) return;
  const status = document.getElementById('copy-status');
  const attempt = ++copyAttempt;
  status.textContent = '';
  try {
    await navigator.clipboard.writeText(button.dataset.copy);
    if (attempt === copyAttempt) status.textContent = 'Скопировано';
  } catch (error) {
    if (attempt === copyAttempt) {
      status.textContent = 'Не удалось скопировать. Выделите номер и скопируйте вручную.';
    }
  }
});

document.getElementById('crm-search-form')?.addEventListener('submit', async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  if (form.dataset.busy) return;
  const status = document.getElementById('search-status');
  const target = document.getElementById('crm-search-results');
  const button = form.querySelector('button[type="submit"]');
  const clear = document.getElementById('clear-audience');
  const label = button.innerHTML;
  form.dataset.busy = 'true';
  button.disabled = true;
  clear.disabled = true;
  button.textContent = 'Ищем похожие ЦА…';
  target.setAttribute('aria-busy', 'true');
  target.replaceChildren();
  status.textContent = 'Сравниваем потребительское поведение. Обычно это занимает 10–15 секунд, ожидание — до минуты.';
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 61000);
  try {
    const response = await fetch('/crm-search', {
      method: 'POST', headers: {'Content-Type': 'application/x-www-form-urlencoded'},
      body: new URLSearchParams({query: form.elements.query.value}), signal: controller.signal
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'Поиск временно недоступен.');
    // HTML is rendered/escaped on our server, never taken directly from the model.
    target.innerHTML = result.html;
    status.textContent = 'Поиск завершен.';
    target.focus({preventScroll:true});
  } catch (error) {
    status.textContent = error.name === 'AbortError'
      ? 'Время ожидания истекло. Попробуйте еще раз.' : error.message;
  } finally {
    clearTimeout(timer);
    delete form.dataset.busy;
    button.disabled = false;
    clear.disabled = false;
    button.innerHTML = label;
    target.removeAttribute('aria-busy');
  }
});
