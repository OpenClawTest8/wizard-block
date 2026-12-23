// Stichblock: Offline-Speicher. Bei jeder neuen Version VERSION erhöhen.
const NAME = 'wizard-block-';
const VERSION = NAME + 'v10';
const FILES = ['./index.html', './datenschutz.html', './nutzungsbedingungen.html', './impressum.html', './support.html', './manifest.webmanifest', './icons/icon-192.png', './icons/icon-512.png',
  './icons/icon-maskable-512.png', './icons/apple-touch-icon.png', './icons/favicon-32.png',
  './fonts/plus-jakarta-sans-latin-wght-normal.woff2', './fonts/plus-jakarta-sans-latin-ext-wght-normal.woff2',
  './bilder/leerer-verlauf.webp'];
const APP = './index.html';

// Platz einer Seite im Speicher: ohne Anhang (?x=1), mit und ohne .html. Unbekannte Seiten haben keinen.
function platz(url) {
  const basis = new URL('./', location).pathname, pfad = new URL(url).pathname;
  if (!pfad.startsWith(basis)) return null;
  const name = pfad.slice(basis.length) || 'index.html';
  const datei = './' + (name.endsWith('.html') ? name : name + '.html');
  return FILES.includes(datei) ? datei : null;
}
// Antworten nach einer Umleitung nimmt der Browser für Seiten nicht an, deshalb neu verpacken.
function sauber(r) {
  return r.redirected ? new Response(r.body, { status: r.status, statusText: r.statusText, headers: r.headers }) : r;
}
async function lege(schluessel, r) {
  await (await caches.open(VERSION)).put(schluessel, sauber(r));
}
async function hole(schluessel) {
  return (await caches.open(VERSION)).match(schluessel);
}

// Am Zwischenspeicher des Browsers vorbei, sonst könnte hier noch der alte Stand landen.
self.addEventListener('install', e => {
  e.waitUntil(Promise.all(FILES.map(async f => {
    const r = await fetch(f, { cache: 'reload' });
    if (!r.ok) throw new Error(f + ': ' + r.status);
    await lege(f, r);
  })).then(() => self.skipWaiting()));
});
// Nur eigene alte Speicher löschen: Andere Apps liegen unter derselben Adresse.
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k.startsWith(NAME) && k !== VERSION).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});
// Seite: erst Netz (damit Updates ankommen), sonst Speicher. Rest: erst Speicher.
self.addEventListener('fetch', e => {
  const req = e.request;
  if (req.method !== 'GET' || new URL(req.url).origin !== location.origin) return;
  if (req.mode === 'navigate') {
    const p = platz(req.url);
    e.respondWith(fetch(req).then(r => {
      if (r.ok && p) e.waitUntil(lege(p, r.clone()).catch(() => {}));
      return r;
    }, async err => {
      const r = (p && await hole(p)) || await hole(APP);
      if (r) return r;
      throw err;
    }));
    return;
  }
  e.respondWith(hole(req).then(hit => hit || fetch(req).then(r => {
    if (r.ok) e.waitUntil(lege(req, r.clone()).catch(() => {}));
    return r;
  })));
});
