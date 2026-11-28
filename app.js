const screens = ['home', 'upload', 'results'];
function showScreen() {
  const requested = location.hash.slice(1);
  const current = screens.includes(requested) ? requested : 'home';
  document.querySelectorAll('.screen').forEach(section => { section.hidden = section.id !== current; });
  document.querySelectorAll('[data-nav]').forEach(link => {
    const active = link.dataset.nav === (current === 'results' ? 'upload' : current);
    link.classList.toggle('active', active);
    if (active) link.setAttribute('aria-current', 'page'); else link.removeAttribute('aria-current');
  });
  const titles = {home:'Главная',upload:'Загрузка документа',results:'Пример результата'};
  document.title = `${titles[current]} — ПисьмоCheck`;
  window.scrollTo({top:0,behavior:'instant'});
}
window.addEventListener('hashchange', showScreen);
showScreen();
