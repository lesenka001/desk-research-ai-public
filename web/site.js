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
