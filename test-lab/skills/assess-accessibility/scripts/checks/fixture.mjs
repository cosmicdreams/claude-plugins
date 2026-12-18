// Fulfilled by Playwright. None of these controls send a request.
export const fixture = `<!doctype html>
<html lang="en"><meta charset="utf-8"><title>Accessibility negative control</title>
<style>
  body { margin: 12px; }
  #hidden-stop { opacity: 0; }
  #first:focus { outline: none; }
  #zoom { overflow: hidden; width: 145px; height: 22px; white-space: nowrap; }
  #spacing { overflow: hidden; width: 104px; white-space: nowrap; }
  #wide { width: 420px; }
  .collapse:not(.show) { display: none; }
  .collapsing { overflow: hidden; }
  @media (orientation: landscape) and (max-height: 450px) { h1 { display: none; } }
</style>
<main>
  <h1>Negative control</h1>
  <button id="first" tabindex="2" aria-label="Different name">First button</button>
  <p id="zoom">Text grows here</p>
  <p id="spacing" tabindex="-1">Spacing sample</p>
  <div id="wide">Fixed width</div>
  <button id="hidden-stop" aria-hidden="true" tabindex="3">Hidden from assistive technology</button>
  <input id="unlabeled">
  <button aria-label="Search, Massport"> SEARCH   MASSPORT! </button>
  <a id="space-broken" role="button" href="#space-panel" aria-expanded="false" aria-controls="space-panel">Enter-only button</a>
  <div id="space-panel" hidden>Expandable content</div>
  <div id="click-only" role="button" tabindex="0" aria-expanded="false" aria-controls="click-panel">Click-only button</div>
  <div id="click-panel" class="collapse">Expandable content</div>
  <p style="color:#aaa;background:#fff">Low contrast sample</p>
  <button style="border:2px solid #eee; background:#fff">Low contrast border</button>
  <button id="low-focus">Low contrast focus outline</button>
  <style>#low-focus:focus { outline:2px solid #eee; outline-offset:2px; }</style>

  <button id="deferred-move">Delayed focus move</button>
  <button>After delayed move</button>
  <button>Second after delayed move</button>
  <input id="deferred-landing" aria-label="Visible landing field">
  <button id="focus-move">Moves focus</button>
  <button id="trap">Traps Tab</button>
  <button id="broken" aria-expanded="false" aria-controls="always">Broken trigger</button>
  <div id="always">Visible despite collapsed state</div>
  <button id="menu" aria-haspopup="menu" aria-expanded="false" aria-controls="popup">Open menu</button>
  <div id="popup" role="menu" hidden><button role="menuitem">Menu item</button></div>
  <button id="hover" aria-controls="tooltip">Show tooltip</button>
  <div id="tooltip" role="tooltip" hidden>Persistent and cannot be dismissed</div>
  <label for="change">Change focus</label>
  <select id="change"><option>One</option><option>Two</option></select>
  <div id="shortcut">Unchanged</div>
</main>
<script>
  const get = id => document.getElementById(id);
  // A collapse that animates for 600 ms, during which it ignores input, as Bootstrap's does.
  let busy = false;
  const animate = (panel, open) => {
    busy = true;
    panel.classList.remove('collapse', 'show');
    panel.classList.add('collapsing');
    const height = panel.scrollHeight + 'px';
    panel.animate([{ height: open ? '0px' : height }, { height: open ? height : '0px' }], { duration: 600 })
      .finished.then(() => {
        panel.classList.remove('collapsing');
        panel.classList.add('collapse');
        if (open) panel.classList.add('show');
        busy = false;
      });
  };
  get('focus-move').addEventListener('focus', () => { location.hash = 'spacing'; });
  get('deferred-move').addEventListener('focus', () => setTimeout(() => get('deferred-landing').focus(), 250));
  get('space-broken').onclick = event => {
    event.preventDefault();
    get('space-broken').setAttribute('aria-expanded', 'true');
    get('space-panel').hidden = false;
  };
  // Animated, and operable by mouse only: Enter does nothing, so it must fail.
  get('click-only').onclick = () => {
    if (busy) return;
    get('click-only').setAttribute('aria-expanded', 'true');
    animate(get('click-panel'), true);
  };
  get('trap').addEventListener('keydown', event => {
    if (event.key === 'Tab') event.preventDefault();
  });
  get('menu').onclick = () => {
    get('popup').hidden = false;
    get('menu').setAttribute('aria-expanded', 'true');
    get('popup').firstElementChild.focus();
  };
  get('hover').onmouseenter = () => get('tooltip').hidden = false;
  get('change').onchange = () => get('first').focus();
  document.addEventListener('keydown', event => {
    if (event.key === 'a' && event.target === document.body) get('shortcut').textContent = 'Changed';
  });
</script></html>`;

// Positive control for the keyboard detectors: nothing here is a keyboard trap or a change of
// context. A button pulls focus into an off-screen field after a delay, as an expanding search
// field does, so a fast traversal sees focus move while it is several stops further on. Another
// button swallows the first Tab only, as headless Firefox does at the top of the document; one
// unchanged stop is not a trap when Tab and Shift+Tab then leave it. An accordion animates and
// ignores input while it does, and a filter writes its value to the address in the same document.
// Two focus crops must not fail: a link at the foot of a card panel that grows by script when the
// card takes focus, and a sort button the scripted state clicks, leaving the pointer on it, whose
// hover style equals its focus style.
export const cleanFixture = `<!doctype html>
<html lang="en"><meta charset="utf-8"><title>Accessibility positive control</title>
<style>
  .collapse:not(.show) { display: none; }
  .collapsing { overflow: hidden; }
  .card { position: relative; width: 320px; height: 230px; border: 1px solid #333; }
  .reveal { position: absolute; left: 0; right: 0; top: 44px; height: 0; overflow: clip; }
  .reveal p { margin: 8px; height: 120px; }
  .reveal a { display: inline-block; margin: 8px; }
  .reveal a:focus { outline: none; box-shadow: 0 0 0 4px rgba(38, 124, 211, .5); }
  #sort-button { border: 1px solid #0b2a4a; background: #fff; color: #0b2a4a; }
  #sort-button:hover, #sort-button:focus { background: #0b2a4a; color: #fff; outline: none; }
</style>
<main>
  <h1>Positive control</h1>
  <a id="top-link" href="#one">First link</a>
  <div class="card" id="animated-card"><p>Parking</p><div class="reveal"><p>Garage rates and hours.</p>
    <a href="#one">Learn more about parking</a></div></div>
  <button type="button" id="sort-button">Sort by name</button>
  <button id="deferred">Delayed focus</button>
  <input id="deferred-target" aria-label="Off-screen field" style="position:absolute;left:-9999px">
  <a href="#two">Second link</a>
  <button type="button">Plain button</button>
  <button type="button" id="once">Holds focus once</button>
  <a href="#three">Third link</a>
  <div id="intro-panel" class="collapse show"><p>Introductory panel</p><p>It closes as the page loads</p></div>
  <button type="button" id="animated-accordion" aria-expanded="false" aria-controls="accordion-panel">Animated accordion</button>
  <div id="accordion-panel" class="collapse"><p>Accordion content</p></div>
  <button type="button" id="focus-card" aria-expanded="false" aria-controls="focus-card-panel">Card that opens on focus</button>
  <div id="focus-card-panel" class="collapse"><p>Card content</p></div>
  <label for="sort">Sort</label>
  <select id="sort"><option value="">Any order</option><option value="name">Name</option></select>
  <form id="ajax-form"><label for="year">Year</label>
  <select id="year" name="year"><option value="">Any year</option><option value="2025">2025</option></select></form>
  <p id="one">One</p><p id="two">Two</p><p id="three">Three</p>
</main>
<script>
  const get = id => document.getElementById(id);
  // A collapse that animates for 600 ms and ignores input meanwhile, as Bootstrap's does. One
  // runs as the page loads, so a key pressed straight after loading is swallowed; Enter works
  // once it has finished.
  let busy = false;
  const animate = (panel, open) => {
    busy = true;
    panel.classList.remove('collapse', 'show');
    panel.classList.add('collapsing');
    const height = panel.scrollHeight + 'px';
    panel.animate([{ height: open ? '0px' : height }, { height: open ? height : '0px' }], { duration: 600 })
      .finished.then(() => {
        panel.classList.remove('collapsing');
        panel.classList.add('collapse');
        if (open) panel.classList.add('show');
        busy = false;
      });
  };
  animate(get('intro-panel'), false);
  get('animated-accordion').onclick = () => {
    if (busy) return;
    const open = get('animated-accordion').getAttribute('aria-expanded') !== 'true';
    get('animated-accordion').setAttribute('aria-expanded', String(open));
    animate(get('accordion-panel'), open);
  };
  // Opens itself, animated, when focused; Enter toggles it once the animation ends.
  get('focus-card').addEventListener('focus', () => {
    if (busy || get('focus-card').getAttribute('aria-expanded') === 'true') return;
    get('focus-card').setAttribute('aria-expanded', 'true');
    animate(get('focus-card-panel'), true);
  });
  get('focus-card').onclick = () => {
    if (busy) return;
    const open = get('focus-card').getAttribute('aria-expanded') !== 'true';
    get('focus-card').setAttribute('aria-expanded', String(open));
    animate(get('focus-card-panel'), open);
  };
  // An AJAX filter: the form is replaced 50 ms later, and focus moves to the new copy of the
  // control once the request completes, as Drupal Views does.
  const bindYear = () => get('year').addEventListener('change', () => setTimeout(() => {
    const value = get('year').value;
    get('ajax-form').innerHTML = get('ajax-form').innerHTML.replace('id="year"', 'id="year--2"');
    get('year--2').value = value;
    get('year--2').id = 'year';
    bindYear();
    setTimeout(() => get('year').focus(), 200);
  }, 50));
  bindYear();
  // A jQuery-style panel: its height is written every frame, so a screenshot cannot fast-forward it.
  get('animated-card').addEventListener('focusin', () => {
    const panel = get('animated-card').querySelector('.reveal');
    if (panel.style.height) return;
    const start = performance.now();
    const step = now => {
      const t = Math.min(1, (now - start) / 700);
      panel.style.height = Math.round(180 * t * t) + 'px';
      if (t < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  });
  get('sort-button').onclick = () => get('top-link').focus();
  get('sort').onchange = () => history.replaceState(null, '', '?sort=' + get('sort').value);
  document.getElementById('once').addEventListener('keydown', event => {
    if (event.key === 'Tab') event.preventDefault();
  }, { once: true });
  document.getElementById('deferred').addEventListener('focus', () => {
    setTimeout(() => document.getElementById('deferred-target').focus(), 250);
  });
</script></html>`;

// Negative control for the motion and form checks, run on its own because it never holds still:
// a carousel that advances every 900 ms with no pause control, a block that flashes five times a
// second, a form that marks an empty required field only by colour, and a button that drops focus
// to the page body with another button still after it.
export const motionFixture = `<!doctype html>
<html lang="en"><meta charset="utf-8"><title>Motion negative control</title>
<style>
  #carousel { position: relative; width: 600px; height: 180px; overflow: hidden; }
  #track { display: flex; width: 1800px; transition: transform .3s; }
  #track div { width: 600px; height: 180px; color: #fff; font: 32px sans-serif; }
  #flash { width: 400px; height: 300px; margin-top: 20px; background: #000; }
  .bad { border: 2px solid #d00; }
</style>
<main>
  <h1>Motion negative control</h1>
  <div id="carousel" aria-roledescription="carousel" aria-label="Featured">
    <div id="track"><div style="background:#164">Slide one</div><div style="background:#a41">Slide two</div><div style="background:#14a">Slide three</div></div>
  </div>
  <div id="flash"></div>
  <form id="colour-form" novalidate><label for="colour-name">Name</label>
    <input id="colour-name" name="name" required><button>Send</button></form>
  <button id="drop">Drops focus</button>
  <button>After dropped focus</button>
</main>
<script>
  let slide = 0;
  setInterval(() => { slide = (slide + 1) % 3; document.getElementById('track').style.transform = 'translateX(' + (-600 * slide) + 'px)'; }, 900);
  let on = false;
  setInterval(() => { on = !on; document.getElementById('flash').style.background = on ? '#fff' : '#000'; }, 100);
  document.getElementById('drop').addEventListener('focus', () => document.getElementById('drop').blur());
  document.getElementById('colour-form').addEventListener('submit', event => {
    event.preventDefault();
    const field = document.getElementById('colour-name');
    field.classList.toggle('bad', !field.value);
  });
</script></html>`;

// Reloads itself two seconds after loading, with no input.
export const reloadFixture = `<!doctype html>
<html lang="en"><meta charset="utf-8"><title>Reload negative control</title>
<main><h1>Reload negative control</h1><p>This page reloads itself.</p></main>
<script>setTimeout(() => location.reload(), 2000);</script></html>`;

// Chromium exposes a renderer crash command without requiring a network request.
export async function crashFixture(context, page) {
  const devtools = await context.newCDPSession(page);
  const crashed = page.waitForEvent('crash', { timeout: 5000 });
  void devtools.send('Page.crash').catch(() => {});
  await crashed;
}
