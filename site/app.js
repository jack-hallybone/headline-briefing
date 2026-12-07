// Headlines older than this are never shown, whatever data.json holds. If the
// scheduled fetch stops, the page empties itself as the last items age out.
const MAX_AGE_MS = 24 * 60 * 60 * 1000;
// Longest gap between scheduled fetches (16:13 to 06:13 UTC) is 14 hours.
const STALE_AFTER_MS = 15 * 60 * 60 * 1000;
const DATA_URL = 'data/data.json';
const READ_KEY = 'read-headlines';

// Tiny DOM builder. 'text' sets textContent, so feed text is never parsed as HTML.
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === 'class') node.className = value;
    else if (key === 'text') node.textContent = value;
    else node.setAttribute(key, value);
  }
  node.append(...children.filter((child) => child != null));
  return node;
}

// --- Read tracking -------------------------------------------------------
// Only the ids of headlines you've opened, in this browser only, pruned on
// every load to the ids still on the page, so it never outlives the feed.
let readIds = new Set();

function saveRead() {
  try { localStorage.setItem(READ_KEY, JSON.stringify([...readIds])); } catch { /* non-fatal */ }
}

function loadRead(items) {
  let stored = [];
  try {
    const raw = JSON.parse(localStorage.getItem(READ_KEY) || '[]');
    if (Array.isArray(raw)) stored = raw.filter((id) => typeof id === 'string');
  } catch { /* storage unavailable or corrupt */ }
  const current = new Set(items.map((item) => item.id));
  readIds = new Set(stored.filter((id) => current.has(id)));
  saveRead();
}

function markRead(id) {
  if (!readIds.has(id)) {
    readIds.add(id);
    saveRead();
  }
}

// --- Rendering ------------------------------------------------------------
function ageMs(iso) {
  const time = Date.parse(iso || '');
  return Number.isFinite(time) ? Date.now() - time : NaN;
}

function relativeTime(iso) {
  const minutes = Math.round(ageMs(iso) / 60000);
  if (!Number.isFinite(minutes)) return '';
  if (minutes < 1) return 'just now';
  if (minutes < 60) return minutes + (minutes === 1 ? ' minute ago' : ' minutes ago');
  const hours = Math.round(minutes / 60);
  return hours + (hours === 1 ? ' hour ago' : ' hours ago');
}

function isSafeUrl(url) {
  try {
    return ['http:', 'https:'].includes(new URL(url).protocol);
  } catch {
    return false;
  }
}

function renderItem(item) {
  const body = el('div', { class: 'item-body' });
  if (item.summary) body.append(el('p', { class: 'summary', text: item.summary }));
  body.append(el('p', { class: 'url-display', text: isSafeUrl(item.link) ? item.link : 'Link unavailable' }));

  const details = el('details', { class: 'item' },
    el('summary', {},
      el('div', { class: 'time-line', text: relativeTime(item.published) }),
      el('h3', { class: 'headline', text: item.title })),
    body);

  if (readIds.has(item.id)) details.classList.add('read');
  details.addEventListener('toggle', () => {
    if (!details.open) {
      markRead(item.id);
      details.classList.add('read');
    }
  });
  return details;
}

function showMessage(text) {
  document.getElementById('content').replaceChildren(el('p', { class: 'empty-state', text }));
}

function render(data) {
  // The page's own 24-hour cut, independent of when data.json was built.
  const items = (Array.isArray(data.items) ? data.items : [])
    .filter((item) => ageMs(item.published) >= 0 && ageMs(item.published) <= MAX_AGE_MS);
  loadRead(items);

  const generatedAge = ageMs(data.generated_at);
  const updated = Number.isFinite(generatedAge)
    ? 'Updated ' + relativeTime(data.generated_at) + (generatedAge > STALE_AFTER_MS ? ' (out of date)' : '')
    : '';

  if (!items.length) {
    document.getElementById('meta').textContent = updated;
    showMessage('No headlines from the last 24 hours.');
    return;
  }

  const groups = new Map();
  for (const source of data.sources || []) groups.set(source, []);
  for (const item of items) {
    if (!groups.has(item.source)) groups.set(item.source, []);
    groups.get(item.source).push(item);
  }

  const sections = [];
  for (const [source, sourceItems] of groups) {
    if (!sourceItems.length) continue;
    sections.push(el('section', { class: 'group' },
      el('h2', { class: 'source-label', text: source }),
      ...sourceItems.map(renderItem)));
  }
  document.getElementById('content').replaceChildren(...sections);

  document.getElementById('meta').textContent = [updated,
    items.length + ' headlines from ' + sections.length + ' sources'].filter(Boolean).join(' · ');

  if (Array.isArray(data.failed) && data.failed.length) {
    document.getElementById('errors').textContent = 'Some feeds did not load: ' + data.failed.join(', ');
  }
}

async function load() {
  try {
    const res = await fetch(DATA_URL, { cache: 'no-store' });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    render(await res.json());
  } catch {
    document.getElementById('meta').textContent = '';
    showMessage('Could not load headlines right now.');
  }
}

// The previous version installed a service worker and kept copies of the page
// and its data in the browser. Remove both, so nothing old lingers on devices.
// Only this app's own: every project on this github.io address shares one origin.
const APP_SCOPE = new URL('./', location.href).href;
if ('serviceWorker' in navigator) {
  navigator.serviceWorker.getRegistrations()
    .then((registrations) => registrations
      .filter((r) => r.scope.startsWith(APP_SCOPE))
      .forEach((r) => r.unregister()))
    .catch(() => {});
}
if ('caches' in window) {
  caches.keys()
    .then((names) => names.filter((n) => n.startsWith('headline-briefing-')).forEach((n) => caches.delete(n)))
    .catch(() => {});
}

load();
