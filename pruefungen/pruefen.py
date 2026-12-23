#!/usr/bin/env python3
"""Prüfungen für Stichblock (Repository wizard-block). Aufruf: python3 pruefungen/pruefen.py [--bilder ORDNER]
Startet die App lokal, spielt sie in der Handyansicht durch und meldet jeden Fehler. Ende mit 0 heißt alles grün.
Braucht: pip install playwright und Google Chrome oder Chromium."""
import functools, http.server, os, re, shutil, sys, threading
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT = Path(__file__).resolve().parent.parent
BILDER = Path(sys.argv[sys.argv.index('--bilder') + 1]) if '--bilder' in sys.argv else None
fehler = []
def ok(b, was):
    print(('ok     ' if b else 'FEHLER ') + was)
    if not b: fehler.append(was)
ersatz = {}          # Pfad -> (Status, Inhalt): spielt einen neuen Stand oder einen Fehler des Servers nach
umleiten = [False]   # wie die Vorschau bei Cloudflare: /impressum.html leitet auf /impressum um, /index.html auf /
class H(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
    def end_headers(self): self.send_header('Cache-Control', 'no-cache'); super().end_headers()  # sonst antwortet offline der Browser selbst
    def do_GET(self):
        pfad, _, rest = self.path.partition('?')
        if umleiten[0]:
            if pfad.endswith('.html'):
                self.send_response(307); self.send_header('Location', re.sub(r'(index)?\.html$', '', pfad) + ('?' + rest if rest else ''))
                self.send_header('Content-Length', '0'); self.end_headers(); return
            if pfad != '/' and '.' not in pfad: pfad += '.html'; self.path = pfad
        if pfad == '/index.html': pfad = '/'
        if pfad in ersatz:
            status, inhalt = ersatz[pfad]
            self.send_response(status); self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(inhalt))); self.end_headers(); self.wfile.write(inhalt); return
        super().do_GET()
srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(H, directory=str(ROOT)))
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f'http://localhost:{srv.server_address[1]}/'

# 1. Dateien: Browserversion und Store-Hülle zeigen denselben Stand
for f in ['index.html', 'datenschutz.html', 'impressum.html', 'nutzungsbedingungen.html', 'support.html', 'manifest.webmanifest']:
    ok((ROOT / f).read_bytes() == (ROOT / 'app/www' / f).read_bytes(), f'{f} ist in app/www derselbe Stand')
sw = (ROOT / 'sw.js').read_text()
fehlt = [p for p in re.findall(r"'\./([^']+)'", sw.split('];')[0]) if not (ROOT / p).exists()]
ok(not fehlt, 'alle Dateien der Offline-Liste sind da' + (': es fehlen ' + ', '.join(fehlt) if fehlt else ''))

chrome = next((p for p in map(shutil.which, ['google-chrome', 'chromium', 'chromium-browser']) if p), None)
with sync_playwright() as p:
    b = p.chromium.launch(executable_path=chrome) if chrome else p.chromium.launch()
    # 2. Punkte: feste Beispiele aus den Spielregeln
    pg = b.new_page(); pg.goto(URL)
    def punkte(ed, bid, trick):
        return pg.evaluate("""([ed,b,t]) => { const g = {edition: ed, mode:'standard', bidMode:'open', players:[{},{},{}],
          rounds:[{done:true, bids:[b,0,0], tricks:[t,0,0], cloud:{p:-1,d:0}}]}; return roundScore(g,0,0); }""", [ed, bid, trick])
    for ed, bid, tr, soll in [('classic', 0, 0, 20), ('classic', 3, 3, 50), ('classic', 3, 1, -20), ('classic', 1, 4, -30), ('junior', 0, 0, 1), ('junior', 2, 2, 2), ('junior', 2, 1, 0)]:
        ist = punkte(ed, bid, tr); ok(ist == soll, f'Punkte {ed}: angesagt {bid}, gemacht {tr} ergibt {soll}' + ('' if ist == soll else f' (ist {ist})'))
    pg.close()
    # 3. Ablauf am Handy, hell und dunkel
    for thema in ['dark', 'light']:
        c = b.new_context(viewport={'width': 390, 'height': 844}, has_touch=True, is_mobile=True, locale='de-DE')
        pg = c.new_page(); js = []
        pg.on('pageerror', lambda e: js.append(str(e))); pg.on('console', lambda m: js.append(m.text) if m.type == 'error' else None)
        def bild(n):
            if BILDER: BILDER.mkdir(parents=True, exist_ok=True); pg.wait_for_timeout(600); pg.screenshot(path=str(BILDER / f'{thema}_{n}.png'))
        def breit(n): ok(pg.evaluate('document.documentElement.scrollWidth <= innerWidth'), f'{thema}: {n} passt in 390 px Breite')
        pg.goto(URL); pg.evaluate("t => { store.theme = t; save(); }", thema); pg.reload(); pg.wait_for_selector('#app, body')
        breit('Start'); bild('1_start')
        pg.evaluate("""() => { store.setup.players.forEach((p,i) => p.name = ['Anna','Ben','Clara'][i]); startGame(store.setup); render(); }"""); pg.wait_for_timeout(300)
        ok(pg.evaluate('!!store.game && ui.screen === "game"'), f'{thema}: Spiel startet'); breit('Spiel'); bild('2_spiel')
        pg.reload(); pg.wait_for_timeout(300)
        ok(pg.evaluate('!!store.game && store.game.players[0].name === "Anna"'), f'{thema}: Spielstand übersteht das Neuladen')
        ok(pg.get_by_text('Anna').first.is_visible(), f'{thema}: Spieler sind sichtbar')
        ok(not js, f'{thema}: keine Fehler in der Konsole' + (': ' + ' | '.join(js[:3]) if js else ''))
        c.close()
    # 4. Offline: App startet ohne Netz
    c = b.new_context(viewport={'width': 390, 'height': 844}); pg = c.new_page(); pg.goto(URL)
    pg.evaluate('navigator.serviceWorker.ready.then(() => true)'); pg.reload(); pg.wait_for_timeout(500)
    c.set_offline(True); pg.reload(); ok(pg.evaluate("typeof roundScore === 'function'"), 'App startet ohne Internet'); c.set_offline(False); c.close()
    # 5. Offline kommt der zuletzt geöffnete Stand (WB-001), einmal wie bei GitHub Pages, einmal mit Umleitung wie in der Vorschau
    seite = (ROOT / 'index.html').read_text()
    recht = {f: re.search(r'<h1[^>]*>(.*?)</h1>', (ROOT / f).read_text(), re.S).group(1).strip()
             for f in ['datenschutz.html', 'impressum.html', 'nutzungsbedingungen.html', 'support.html']}
    def stand(n): return re.sub(r"const APP_VERSION = '[^']+'", f"const APP_VERSION = '{n}'", seite).encode()
    for art in ['', 'mit Umleitung: ']:
        umleiten[0] = bool(art); ersatz.clear()
        c = b.new_context(viewport={'width': 390, 'height': 844}); pg = c.new_page()
        def auf(pfad=''):
            try: pg.goto(URL + pfad); pg.wait_for_timeout(250)
            except Exception as e: return 'Fehler: ' + str(e).split('\n')[0]
            return pg.evaluate("typeof APP_VERSION === 'string' ? 'App ' + APP_VERSION : (document.querySelector('h1') || document.body).innerText.trim()")
        def pruef(pfad, soll, was):
            ist = auf(pfad); ok(ist == soll, art + was + ('' if ist == soll else f' (ist {ist[:90]}, erwartet {soll})'))
        def netz(an): c.set_offline(not an)
        auf(); pg.evaluate('navigator.serviceWorker.ready.then(() => true)'); pg.wait_for_timeout(300)
        netz(False)
        for f, titel in recht.items(): pruef(f, titel, f'AK-2: {f} zeigt offline den eigenen Text, ohne vorher geöffnet zu sein')
        netz(True); ersatz['/'] = (200, stand('9.9.9')); pruef('', 'App 9.9.9', 'neuer Stand kommt mit Internet an')
        netz(False)
        for pfad in ['', 'index.html', '?x=1', 'index.html?x=1']: pruef(pfad, 'App 9.9.9', f'AK-1: neuer Stand startet offline unter /{pfad}')
        netz(True); ersatz['/'] = (200, stand('9.9.10')); auf('?x=1'); netz(False)
        pruef('', 'App 9.9.10', 'AK-1: auch mit Anhang geöffnet wird der neue Stand gemerkt')
        netz(True); ersatz['/impressum.html'] = (200, b'<!DOCTYPE html><meta charset="utf-8"><h1>Impressum neu</h1>'); auf('impressum.html?x=1'); netz(False)
        pruef('', 'App 9.9.10', 'AK-3: nach einem Rechtstext startet offline die App')
        pruef('impressum.html', 'Impressum neu', 'AK-2: Rechtstext zeigt offline den zuletzt geöffneten Stand')
        for status in [404, 500]:
            netz(True); ersatz['/'] = ersatz['/support.html'] = (status, b'<h1>Fehlerseite</h1>'); auf(); auf('support.html'); netz(False)
            pruef('', 'App 9.9.10', f'AK-5: Antwort {status} ersetzt die gespeicherte App nicht')
            pruef('support.html', recht['support.html'], f'AK-5: Antwort {status} ersetzt den gespeicherten Rechtstext nicht')
        netz(True); c.close()
    umleiten[0] = False; ersatz.clear()
    # 6. Nur eigene Offline-Speicher aufräumen, andere Apps liegen unter derselben Adresse
    c = b.new_context(); pg = c.new_page(); pg.goto(URL + 'support.html'); pg.evaluate("Promise.all(['andere-app', 'wizard-block-v0'].map(n => caches.open(n))).then(() => true)")
    pg.goto(URL); pg.evaluate('navigator.serviceWorker.ready.then(() => true)'); pg.wait_for_timeout(500)
    namen = pg.evaluate('caches.keys()')
    ok('andere-app' in namen, 'Offline-Speicher anderer Apps bleibt erhalten'); ok('wizard-block-v0' not in namen, 'alter eigener Offline-Speicher wird aufgeräumt'); c.close()
    for f in ['datenschutz.html', 'impressum.html', 'nutzungsbedingungen.html', 'support.html']:
        pg = b.new_page(); r = pg.goto(URL + f); ok(r.ok and len(pg.inner_text('body')) > 200, f'{f} ist erreichbar'); pg.close()
    b.close()
print(f'\n{len(fehler)} Fehler' if fehler else '\nAlles grün'); sys.exit(1 if fehler else 0)
