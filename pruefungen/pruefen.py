#!/usr/bin/env python3
"""Prüfungen für Stichblock (Repository wizard-block). Aufruf: python3 pruefungen/pruefen.py [--bilder ORDNER]
Startet die App lokal, spielt sie in der Handyansicht durch und meldet jeden Fehler. Ende mit 0 heißt alles grün.
Braucht: pip install playwright (ab 1.45) und Google Chrome oder Chromium. Dauert rund zwanzig Minuten."""
import base64, functools, http.server, json, os, re, shutil, sys, threading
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
    # 7. Kein Spiel geht verloren (WB-003)
    # Partien wie aus der App: alle Ausgaben, laufend, beendet und vorzeitig gewertet, dazu beschädigte
    BAU = """() => {
      window.partie = (nr, o = {}) => { const ed = o.edition || 'classic', namen = o.namen || ['Anna', 'Ben', 'Clara'], n = namen.length;
        const g = { id: 'p' + nr, created: 1700000000000 + nr * 1000, edition: ed, mode: o.mode || 'standard', bidMode: 'open', plusMinus: false, hellsehen: false, bomb: ed === 'jubi', cloud: ed === 'jubi',
          extremeLong: false, extremeBase5: false, players: namen.map((x, i) => ({ name: x, color: COLORS[i] })), firstDealer: 0, rounds: [], current: 0 };
        tagPlayers(g.players); const anz = o.runden || 2;
        for (let r = 0; r < anz; r++) { const rd = newRound(g, r); rd.done = true; rd.phase = 'tricks'; if (ed !== 'extreme') rd.tricks = rd.tricks.map((_, i) => i ? 0 : cardsIn(g, r)); g.rounds.push(rd); }
        if (o.laeuft) { g.current = anz; g.rounds.push(newRound(g, anz)); } else { g.current = o.vorzeitig ? anz : anz - 1; g.finished = g.created + 500; }
        return g; };
      window.viele = (von, bis, o) => Array.from({ length: bis - von }, (_, k) => partie(von + k, o));
      window.sicherung = d => JSON.stringify(Object.assign({ app: 'wizard-block', format: 1, history: [], game: null, paused: [] }, d));
      window.kaputt = () => { const m = f => { const g = partie(900 + Math.random()); f(g); return g; };
        return [null, 7, 'x', {}, [], m(g => delete g.players), m(g => g.players = []), m(g => g.players.length = 2), m(g => g.players[1] = null), m(g => delete g.players[0].name), m(g => g.edition = 'unbekannt'), m(g => g.edition = 'constructor'),
          m(g => delete g.rounds), m(g => g.rounds = []), m(g => g.rounds[0] = null), m(g => delete g.rounds[0].bids), m(g => g.rounds[1].tricks = [1]), m(g => g.rounds[0].tricks[1] = null), m(g => g.rounds[0].bids[0] = '<b>1</b>'), m(g => g.current = 9), m(g => { g.edition = 'extreme'; delete g.rounds[0].ex; })]; };
      window.kaputtLaeuft = () => { const m = f => { const g = partie(950 + Math.random(), { laeuft: true }); f(g); return g; }; return [m(g => g.current = 3), m(g => delete g.current), m(g => g.rounds.pop())]; };
    }"""
    def neu7(stand=None, thema='dark', mitte=''):
        """Frisches Gerät, auf Wunsch mit Spielstand (JavaScript-Ausdruck), geladen wie bei einem echten Start"""
        c = b.new_context(viewport={'width': 390, 'height': 844}, has_touch=True, is_mobile=True, locale='de-DE'); pg = c.new_page(); pg.js = []
        pg.on('pageerror', lambda e: pg.js.append(str(e))); pg.goto(URL); pg.evaluate(BAU)
        if stand: pg.evaluate("s => localStorage.setItem('wizard-block-v1', JSON.stringify(Object.assign({}, store, s)))", pg.evaluate(f'() => ({{ theme: "{thema}", ...({stand}) }})')); lade(pg)
        return pg
    def lade(pg): pg.reload(); pg.wait_for_timeout(200); pg.evaluate(BAU)
    def tipp(pg, act, k=0): pg.locator(f'#app [data-act="{act}"], #layer [data-act="{act}"]').nth(k).click(); pg.wait_for_timeout(120)
    def heim(pg): pg.evaluate("() => { ui.sheet = null; ui.view = null; ui.screen = 'home'; render(); }"); pg.wait_for_timeout(250)
    def zahl(pg): return pg.evaluate("() => { const s = JSON.parse(localStorage.getItem('wizard-block-v1')); return [s.history.length, s.paused.length, s.game ? s.game.id : null]; }")
    def spiele_ein(pg, ausdruck):
        pg.evaluate(f'() => {{ window.datei = {ausdruck}; }}'); text = pg.evaluate('datei')
        pg.evaluate("() => { document.querySelectorAll('.toast').forEach(t => t.remove()); }")
        pg.set_input_files('#importfile', {'name': 's.json', 'mimeType': 'application/json', 'buffer': text.encode()}); pg.wait_for_timeout(350)
        return pg.locator('.toast').inner_text() if pg.locator('.toast').count() else '(keine Meldung)'
    def start_ok(pg): return pg.get_by_text('Letzte Spiele').count() == 1 and not pg.js
    def gleich(ist, soll, was): ok(ist == soll, was + ('' if ist == soll else f' (ist {ist}, erwartet {soll})'))
    def bild7(pg, n):
        if BILDER: BILDER.mkdir(parents=True, exist_ok=True); pg.wait_for_timeout(500); pg.screenshot(path=str(BILDER / f'{n}.png'))

    pg = neu7("{ game: partie(1, { laeuft: true, namen: ['Dora', 'Emil', 'Fritz'] }), history: viele(10, 13) }"); heim(pg)
    vorher = pg.evaluate('JSON.stringify(store.game)')
    tipp(pg, 'viewhist'); tipp(pg, 'rematch'); gleich(pg.evaluate('store.game.players.map(p => p.name).join()'), 'Anna,Ben,Clara', 'AK-1: Revanche startet')
    revanche = pg.evaluate('store.game.id'); heim(pg)
    ok(pg.get_by_text('Unterbrochen').count() == 1 and pg.get_by_text('Dora, Emil, Fritz').count() == 1, 'AK-1: das laufende Spiel steht unter „Unterbrochen“')
    lade(pg); heim(pg)
    if pg.locator('[data-act="resumepaused"]').count():
        tipp(pg, 'resumepaused'); ok(pg.evaluate('JSON.stringify(store.game)') == vorher, 'AK-2: das unterbrochene Spiel geht unverändert weiter')
        gleich(pg.evaluate('store.paused.map(g => g.id)'), [revanche], 'AK-2: dafür ist die Revanche unterbrochen')
    else: ok(False, 'AK-2: es gibt nichts zum Weiterspielen')
    pg.context.close()
    pg = neu7("{ history: viele(10, 12) }"); tipp(pg, 'viewhist'); tipp(pg, 'rematch'); gleich(zahl(pg)[:2], [2, 0], 'Revanche ohne laufendes Spiel: nichts kommt unter „Unterbrochen“')
    pg.evaluate("() => { store.game.rounds[0].done = true; store.game.rounds[0].tricks = [1, 0, 0]; finishGame(); }"); tipp(pg, 'rematch'); gleich(zahl(pg)[:2], [3, 0], 'Revanche nach dem Ende: die Partie steht genau einmal im Verlauf'); pg.context.close()

    pg = neu7("{ history: viele(0, 60).reverse(), game: partie(99, { laeuft: true }) }")
    pg.evaluate('finishGame()'); heim(pg); gleich(pg.locator('.kpis b').first.inner_text(), '61', 'AK-3: nach 60 Partien und einer weiteren zeigt die Startseite 61'); lade(pg); gleich(zahl(pg)[0], 61, 'AK-3: auch nach dem Neuladen')
    ok(start_ok(pg), 'AK-3: vorzeitig gewertete Partie gilt nicht als beschädigt'); pg.context.close()
    pg = neu7("{ history: viele(0, 200).reverse(), game: partie(999, { laeuft: true }) }"); pg.evaluate('finishGame()'); pg.wait_for_timeout(150)
    gleich([zahl(pg)[0], pg.evaluate('store.history[0].id'), pg.evaluate('store.history[199].id')], [200, 'p999', 'p1'], 'Verlauf hält 200, die älteste fällt heraus')
    ok('älteste' in (pg.locator('.toast').inner_text() if pg.locator('.toast').count() else ''), 'und eine Meldung sagt es'); pg.context.close()

    pg = neu7("{ paused: viele(0, 10, { laeuft: true }), game: partie(99, { laeuft: true }) }"); heim(pg); tipp(pg, 'newgame'); heim(pg)
    gleich(pg.locator('[data-act="resumepaused"]').count(), 11, 'AK-4: elf Spiele stehen unter „Unterbrochen“'); lade(pg); gleich(pg.locator('[data-act="resumepaused"]').count(), 11, 'AK-4: auch nach dem Neuladen')
    ok(pg.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'viele unterbrochene Spiele passen in 390 px'); pg.context.close()

    for thema in ['dark', 'light']:
        pg = neu7("{ history: viele(0, 2) }", thema)
        m = spiele_ein(pg, "sicherung({ history: [...viele(20, 32), ...kaputt()], paused: [...viele(40, 42, { laeuft: true }), ...kaputtLaeuft()], game: { id: 'k' } })")
        gleich(re.findall(r'\d+', m), ['14', '25'], f'AK-5: Meldung nennt 14 übernommene und 25 beschädigte, {thema} („{m}“)')
        k = pg.locator('.toast').evaluate("t => { const r = t.getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth && t.scrollWidth <= t.clientWidth + 1; }") if pg.locator('.toast').count() else False
        ok(k, f'AK-5: Meldung ist bei 390 px ganz lesbar, {thema}'); bild7(pg, f'wb003_{thema}_meldung')
        ok(start_ok(pg), f'AK-5: Startseite öffnet sich, {thema}'); lade(pg); heim(pg); ok(start_ok(pg), f'AK-5: auch nach dem Neuladen, {thema}'); gleich(zahl(pg), [14, 1, 'p40'], f'AK-5: die brauchbaren sind da, {thema}')
        ok(pg.evaluate('document.documentElement.scrollWidth <= innerWidth'), f'AK-5: Startseite passt in 390 px, {thema}'); bild7(pg, f'wb003_{thema}_start'); pg.context.close()

    pg = neu7("{ history: viele(0, 2), game: partie(5, { laeuft: true }), paused: viele(6, 8, { laeuft: true }), lastNames: ['Anna'] }"); vorher = pg.evaluate("localStorage.getItem('wizard-block-v1')")
    for was, d in [('nur beschädigte', "sicherung({ history: kaputt(), paused: kaputtLaeuft(), game: {}, lastNames: 5 })"), ('Verlauf ist keine Liste', "sicherung({ history: { a: 1 }, paused: 'x' })"), ('Diagnosecode beschädigt', "encodeGame({ id: 'k' })")]:
        m = spiele_ein(pg, d); ok('ichts übernommen' in m, f'AK-6: {was}: Meldung sagt, dass nichts übernommen wurde („{m}“)'); ok(pg.evaluate("localStorage.getItem('wizard-block-v1')") == vorher, f'AK-6: {was}: alles unverändert')
    for was, d, soll in [('keine Sicherung', "'{\"a\":1}'", 'Keine Stichblock-Sicherung'), ('leere Datei', "''", 'Datei konnte nicht gelesen werden'), ('null', "'null'", 'Keine Stichblock-Sicherung')]:
        gleich(spiele_ein(pg, d), soll, f'{was}: Meldung wie bisher'); ok(pg.evaluate("localStorage.getItem('wizard-block-v1')") == vorher, f'{was}: alles unverändert')
    ok(not pg.js, 'AK-6: keine Fehler' + ': '.join([''] + pg.js[:2]))
    gleich(spiele_ein(pg, "'Feedback\\n\\nDiagnosecode:\\n' + encodeGame(partie(70, { laeuft: true, namen: ['Jörg', 'Ben', 'Zoë'] }))"), '1 Spiel wiederhergestellt', 'Diagnosecode lässt sich einspielen'); gleich(zahl(pg), [2, 3, 'p5'], 'und das laufende Spiel bleibt'); pg.context.close()

    pg = neu7("{ history: [partie(1), ...kaputt(), partie(2)], paused: [...kaputtLaeuft(), partie(3, { laeuft: true })], game: { id: 'k', players: 5 }, lastNames: [5, null, 'Anna'] }")
    ok(start_ok(pg), 'AK-7: Startseite öffnet sich trotz beschädigter Einträge auf dem Gerät' + ': '.join([''] + pg.js[:2])); gleich(zahl(pg), [2, 1, None], 'AK-7: alle übrigen Spiele sind da')
    ok('25 beschädigte' in (pg.locator('.toast').inner_text() if pg.locator('.toast').count() else ''), 'AK-7: eine Meldung nennt die entfernten Einträge'); lade(pg); ok(start_ok(pg) and not pg.locator('.toast').count(), 'AK-7: danach startet die App ohne Meldung')
    tipp(pg, 'newgame'); ok(not pg.js, 'AK-7: neues Spiel lässt sich anlegen'); pg.context.close()
    pg = neu7("{ history: null, paused: 'x', game: 0 }"); ok(start_ok(pg), 'AK-7: auch wenn ganze Listen beschädigt sind' + ': '.join([''] + pg.js[:2])); pg.context.close()

    pg = neu7(); m = spiele_ein(pg, "sicherung({ history: viele(0, 250) })"); gleich(re.findall(r'\d+', m), ['200', '50', '200'], f'AK-8: 200 übernommen, 50 nicht („{m}“)')
    gleich([zahl(pg)[0], pg.evaluate('store.history[0].id'), pg.evaluate('store.history[199].id')], [200, 'p249', 'p50'], 'AK-8: die 200 neuesten bleiben')
    m = spiele_ein(pg, "sicherung({ history: viele(0, 250) })"); gleich(zahl(pg)[0], 200, 'AK-8: noch einmal eingespielt ohne Doppelte'); ok('wiederhergestellt' not in m and '50' in m, f'AK-8: Meldung beim zweiten Mal („{m}“)')
    m = spiele_ein(pg, "sicherung({ history: viele(300, 310) })"); gleich(re.findall(r'\d+', m), ['10', '10'], f'AK-8: Meldung nennt auch vorhandene Spiele, die herausfallen („{m}“)'); pg.context.close()
    pg = neu7(); spiele_ein(pg, "sicherung({ history: viele(0, 3) })"); gleich(spiele_ein(pg, "sicherung({ history: viele(0, 3) })"), 'Alles war schon vorhanden', 'dieselbe Sicherung zweimal: Meldung wie bisher'); gleich(zahl(pg)[0], 3, 'dieselbe Sicherung zweimal: keine Doppelten'); pg.context.close()

    alles = """{ history: [partie(1, { runden: 20 }), partie(2, { edition: 'jubi' }), partie(3, { edition: 'junior', runden: 8 }), partie(4, { edition: 'extreme', runden: 6 }), partie(5, { mode: 'einfarbig' }), partie(6, { mode: 'maximus', runden: 5 }), partie(7, { vorzeitig: true }), partie(8, { namen: 'ABCDEFGHIJ'.split(''), runden: 6 })],
      paused: ['classic', 'jubi', 'junior', 'extreme'].map((e, i) => partie(20 + i, { edition: e, laeuft: true })), game: partie(30, { edition: 'jubi', laeuft: true }) }"""
    pg = neu7(alles); vorher = pg.evaluate("localStorage.getItem('wizard-block-v1')"); lade(pg)
    ok(pg.evaluate("localStorage.getItem('wizard-block-v1')") == vorher and pg.evaluate('JSON.stringify(store)') == vorher, 'AK-9: Partien aller Ausgaben bleiben beim Laden Zeichen für Zeichen gleich'); ok(not pg.locator('.toast').count() and not pg.js, 'AK-9: ohne Meldung und Fehler'); pg.context.close()
    alt = "[partie(50, { edition: 'jubi', laeuft: true }), partie(51, { laeuft: true })].map(g => { g.players.forEach(p => { delete p.tag; delete p.color; }); delete g.firstDealer; g.rounds.forEach(r => { delete r.cloud; delete r.bomb; delete r.tipped; delete r.trump; delete r.ex; }); return g; })"
    pg = neu7(); m = spiele_ein(pg, f"sicherung({{ history: [partie(1)], paused: {alt} }})"); gleich(m, '3 Spiele wiederhergestellt', 'Partien ohne später ergänzte Angaben gelten als vollständig')
    for k in range(2):
        heim(pg); tipp(pg, 'resumepaused'); tipp(pg, 'confirmbids'); tipp(pg, 'tab', 1); ok(not pg.js, f'und lassen sich weiterspielen ({k + 1})' + ': '.join([''] + pg.js[:2]))
    pg.context.close()
    # 8. Die Leiste „Runde, Tabelle“ liegt nie über Spielern oder Knöpfen (WB-002)
    BAU8 = """() => {
      window.leiste = () => document.querySelector('.nav').getBoundingClientRect();
      // Spiel wie aus der App: n Spieler, Runde nr, Vorhersage oder Stiche
      window.spiel8 = o => { const g = partie(500, { edition: o.ed || 'classic', mode: o.mode, laeuft: true, runden: o.runden || 1, namen: (o.lang ? ['Maximiliane-Sofi', 'Bartholomäus-Jan', 'Friederike-Luise'] : ['Anna', 'Ben', 'Clara', 'Dora', 'Emil', 'Fritz', 'Gerda', 'Hans', 'Ida', 'Jörg']).slice(0, o.n || 3) });
        if (!o.runden) { g.rounds = [newRound(g, 0)]; g.current = 0; }
        Object.assign(g, { plusMinus: !!o.pm, hellsehen: !!o.hell, bidMode: o.bid || 'open' }); const rd = g.rounds[g.current]; rd.phase = o.phase || 'bid';
        if (rd.bids && (o.phase === 'tricks' || o.pm)) rd.bids = rd.bids.map(() => 0);
        if (o.minus) g.rounds.forEach((r, k) => { if (r.done && r.bids) { r.bids = r.bids.map(() => cardsIn(g, k)); r.tricks = r.tricks.map(() => 0); } });
        store.game = g; ui.screen = 'game'; ui.tab = 'round'; ui.sheet = null; ui.view = null; save(); render(); window.scrollTo(0, 0); };
      window.name8 = e => (e.dataset.act || e.className) + (e.dataset.i || '');
      // Knöpfe ganz über der Leiste, an deren Mitte etwas anderes liegt, und Stellen der Leiste, an denen Inhalt liegt
      window.verdeckt = () => { const top = leiste().top, f = [];
        document.querySelectorAll('#app [data-act]').forEach(e => { if (e.closest('.nav') || e.disabled) return; const r = e.getBoundingClientRect(); if (r.top < 0 || r.bottom > top || !r.width) return;
          const x = r.left + r.width / 2, y = r.top + r.height / 2; if (x < 0 || x > innerWidth) return; const t = document.elementFromPoint(x, y); if (!t || t.closest('[data-act]') !== e) f.push(name8(e)); });
        for (let y = top + 1; y < innerHeight; y += 7) for (let x = 1; x < innerWidth; x += 13) { const t = document.elementFromPoint(x, y); if (!t || !t.closest('.nav, #adbar')) { f.push('Inhalt neben der Leiste bei ' + x + ',' + Math.round(y)); y = 1e5; break; } }
        return f; };
      window.sitz = () => { const l = leiste(), w = document.getElementById('adbar').getBoundingClientRect(); return l.left === 0 && l.right === document.documentElement.clientWidth && Math.abs(l.bottom - (w.height ? w.top : innerHeight)) < 0.6; };
      window.zeilen8 = () => [...document.querySelectorAll('.pl, .exw')];
    }"""
    def neu8(breite, hoehe, premium, thema='dark'):
        c = b.new_context(viewport={'width': breite, 'height': hoehe}, has_touch=True, is_mobile=breite < 1000, locale='de-DE', reduced_motion='reduce'); pg = c.new_page(); pg.js = []
        pg.on('pageerror', lambda e: pg.js.append(str(e))); pg.goto(URL); pg.evaluate("([t, p]) => { store.theme = t; store.premiumTest = p; save(); }", [thema, premium]); lade(pg); pg.evaluate(BAU8); return pg
    def scroll8(pg):
        """Alle Scrollstellen: Knöpfe frei, kein Inhalt in der Leiste, ihr Bild bleibt Punkt für Punkt gleich"""
        ende = pg.evaluate('document.documentElement.scrollHeight - innerHeight'); f = []; bilder = set()
        for y in sorted({*range(0, max(ende, 0) + 1, 90), max(ende, 0)}):
            pg.evaluate('y => window.scrollTo(0, y)', y); f += [f'{x} bei {y}' for x in pg.evaluate('verdeckt()')]
            top = pg.evaluate('leiste().top'); v = pg.viewport_size
            bilder.add(pg.screenshot(clip={'x': 0, 'y': top, 'width': v['width'], 'height': v['height'] - top}))
        if len(bilder) > 1: f.append('Inhalt scheint durch')
        for k in range(pg.evaluate('zeilen8().length')):
            pg.evaluate("k => zeilen8()[k].scrollIntoView({ block: 'center' })", k)
            if not pg.evaluate("k => { const r = zeilen8()[k].getBoundingClientRect(); return r.top >= 0 && r.bottom <= leiste().top; }", k): f.append(f'Zeile {k + 1} nie ganz sichtbar')
        pg.evaluate('window.scrollTo(0, 1e6)')
        if pg.evaluate("ui.tab === 'round' && [...document.querySelectorAll('#app .btn, #app .hint, #app .linkbtn')].some(e => e.getBoundingClientRect().bottom > leiste().top)"): f.append('Ende der Seite verdeckt')
        if pg.evaluate('document.documentElement.scrollWidth > innerWidth'): f.append('ragt seitlich heraus')
        pg.evaluate('window.scrollTo(0, 0)'); return f
    def frei8(pg, was):
        f = scroll8(pg); ok(not f, was + (': ' + ', '.join(f[:4]) if f else ''))
    for premium in [False, True]:
        art = 'ohne Werbung' if premium else 'mit Werbung'
        pg = neu8(390, 844, premium)
        for ed in ['classic', 'jubi', 'junior']:
            for phase in ['bid', 'tricks']:
                for o in [{}, {'pm': 1, 'lang': 1, 'runden': 9, 'minus': 1}]:
                    pg.evaluate('o => spiel8(o)', {'ed': ed, 'phase': phase, **o}); was = f'{ed} {phase}{" mit allen Merkmalen" if o else ""}, {art}'
                    m = pg.evaluate("(() => { const z = zeilen8().map(e => e.getBoundingClientRect()); return [z.length, z.every(r => r.top >= 0 && r.bottom <= leiste().top), Math.round(leiste().top - z[z.length - 1].bottom)]; })()")
                    ok(m[:2] == [3, True], f'AK-1: alle drei Zeilen ohne Scrollen ganz zu sehen, {was} ({m[2]} px Luft)')
                    if o: continue
                    feld = 'bids' if phase == 'bid' else 'tricks'; gut = True
                    for i in range(3):
                        for act, soll in [('inc', 1), ('dec', 0)]:
                            if not gut: break  # ein Tipp daneben hat schon etwas anderes geöffnet
                            pg.evaluate("([i, f]) => { store.game.rounds[store.game.current][f][i] = 0; }", [i, feld]) if act == 'inc' else None
                            r = pg.locator(f'.stp [data-act="{act}"][data-i="{i}"]').bounding_box(); pg.touchscreen.tap(r['x'] + r['width'] / 2, r['y'] + r['height'] / 2); pg.wait_for_timeout(30)
                            gut = gut and pg.evaluate("([i, f]) => store.game.rounds[store.game.current][f][i]", [i, feld]) == soll
                    ok(gut and pg.evaluate('scrollY') == 0, f'AK-1: jedes Plus und Minus lässt sich antippen, {was}')
        ok(not pg.js, f'AK-1: keine Fehler, {art}' + ': '.join([''] + pg.js[:2])); pg.context.close()
        for hoehe in [844, 664]:
            pg = neu8(390, hoehe, premium)
            for o in [{'n': 3}, {'n': 3, 'phase': 'tricks', 'ed': 'jubi'}, {'n': 6}, {'n': 10, 'phase': 'tricks', 'runden': 2}, {'n': 3, 'ed': 'extreme'}, {'n': 5, 'ed': 'extreme'}, {'n': 4, 'bid': 'hidden'}, {'n': 3, 'bid': 'secret', 'phase': 'tricks'}, {'n': 3, 'hell': 1}]:
                pg.evaluate('o => spiel8(o)', o); frei8(pg, f'AK-2 bis AK-4: {" ".join(f"{k}={v}" for k, v in o.items())}, 390 x {hoehe}, {art}')
            pg.evaluate("spiel8({ n: 6, runden: 9 })"); tipp(pg, 'tab', 1); frei8(pg, f'AK-2, AK-3: Tabelle, 390 x {hoehe}, {art}'); ok(pg.evaluate('sitz()'), f'AK-5: Leiste sitzt ohne Lücke, 390 x {hoehe}, {art}')
            pg.context.close()
    for hoehe in [844, 664]:
        pg = neu8(390, hoehe, False); pg.evaluate("spiel8({ n: 4 })"); vorher = pg.evaluate('leiste().bottom')
        tipp(pg, 'inc'); pg.locator('#adbar [data-act="paywall"]').click(); pg.wait_for_timeout(100); tipp(pg, 'premtest'); pg.wait_for_timeout(400); pg.evaluate("document.querySelectorAll('.toast').forEach(t => t.remove())")
        gleich([pg.evaluate('leiste().bottom'), pg.evaluate('sitz()')], [hoehe, True], f'AK-5: Werbung verschwindet, die Leiste sitzt am unteren Rand, 390 x {hoehe}'); frei8(pg, f'AK-5: danach nichts verdeckt, 390 x {hoehe}')
        pg.evaluate("() => { store.premiumTest = false; save(); applyAds(); render(); }"); gleich([pg.evaluate('leiste().bottom'), pg.evaluate('sitz()')], [vorher, True], f'AK-5: Werbung erscheint, die Leiste sitzt wieder darüber, 390 x {hoehe}'); frei8(pg, f'AK-5: auch dann nichts verdeckt, 390 x {hoehe}')
        werte = pg.evaluate('JSON.stringify(store.game)'); tipp(pg, 'tab', 1); ok(pg.locator('.pl').count() == 0 and pg.locator('.nav .on').inner_text().strip() == 'Tabelle', f'AK-6: Tabelle ist da und erkennbar aktiv, 390 x {hoehe}')
        tipp(pg, 'tab', 0); ok(pg.locator('.nav .on').inner_text().strip() == 'Runde' and pg.evaluate('JSON.stringify(store.game)') == werte and pg.locator('.pl').count() == 4, f'AK-6: zurück in der Runde sind alle Eingaben da, 390 x {hoehe}')
        ok(pg.evaluate("[...document.querySelectorAll('.nav button')].every(e => e.getBoundingClientRect().height >= 44)"), f'Knöpfe der Leiste sind mindestens 44 px hoch, 390 x {hoehe}')
        lade(pg); pg.evaluate(BAU8); ok(pg.evaluate('JSON.stringify(store.game)') == werte, f'AK-7: laufendes Spiel ist nach dem Laden unverändert, 390 x {hoehe}'); ok(not pg.js, 'AK-5 bis AK-7: keine Fehler' + ': '.join([''] + pg.js[:2])); pg.context.close()
    # Randfälle: andere Fenster, höhere Werbefläche, unterer Sicherheitsrand, Meldungen
    for breite, hoehe in [(320, 568), (375, 667), (430, 932), (1280, 800), (844, 390)]:
        pg = neu8(breite, hoehe, False, 'light')
        for o in [{'n': 3, 'pm': 1, 'lang': 1, 'runden': 9, 'minus': 1}, {'n': 6, 'phase': 'tricks', 'runden': 9}, {'n': 5, 'ed': 'extreme', 'runden': 3}]:
            pg.evaluate('o => spiel8(o)', o); frei8(pg, f'{breite} x {hoehe}: nichts verdeckt, {o.get("ed", "classic")} mit {o["n"]} Spielern')
        pg.context.close()
    for premium, ad, rand in [(False, 90, 0), (False, 60, 34), (True, 0, 34)]:
        pg = neu8(390, 844, premium); pg.evaluate("([a, r]) => { const s = document.documentElement.style; if (a) s.setProperty('--ad', a + 'px'); s.setProperty('--safe-b', r + 'px'); spiel8({ n: 6 }); }", [ad, rand])
        was = f'Werbefläche {ad} px, Sicherheitsrand {rand} px'; ok(pg.evaluate('sitz()') and pg.evaluate("document.querySelector('.nav button').getBoundingClientRect().bottom") <= 844 - ad - rand, f'{was}: Leiste sitzt richtig'); frei8(pg, f'{was}: nichts verdeckt')
        for text in ['Kurze Meldung', 'Eine lange Meldung, die über mehrere Zeilen geht und trotzdem frei über der Leiste stehen muss']:
            pg.evaluate('t => toast(t)', text); ok(pg.evaluate("document.querySelector('.toast').getBoundingClientRect().bottom <= leiste().top"), f'{was}: Meldung steht über der Leiste ({len(text)} Zeichen)')
        pg.evaluate("document.querySelectorAll('.toast').forEach(t => t.remove())"); tipp(pg, 'menu')
        ok(pg.evaluate("!!document.elementFromPoint(195, leiste().top + 20).closest('.ov')"), f'{was}: offenes Fenster liegt über der Leiste'); pg.context.close()
    if BILDER:
        for thema in ['dark', 'light']:
            for premium in [False, True]:
                pg = neu8(390, 844, premium, thema); art = 'premium' if premium else 'werbung'
                for n, o in [('vorhersage', {'pm': 1, 'runden': 2}), ('stiche', {'phase': 'tricks', 'lang': 1, 'runden': 9, 'minus': 1}), ('extreme', {'ed': 'extreme'})]: pg.evaluate('o => spiel8(o)', o); bild7(pg, f'wb002_{thema}_{art}_{n}')
                pg.evaluate("spiel8({ n: 6, runden: 9 })"); pg.evaluate('window.scrollTo(0, 230)'); bild7(pg, f'wb002_{thema}_{art}_gescrollt'); tipp(pg, 'tab', 1); bild7(pg, f'wb002_{thema}_{art}_tabelle'); pg.context.close()
    # 9. Ganze Partien in jeder Ausgabe, mit dem Finger gespielt und getrennt nachgerechnet (WB-004)
    # Alles Erwartete steht hier als feste Zahl oder eigene Rechnung, nichts davon kommt aus der App.
    # Ausgaben werden über ihre Kennung gewählt (data-v, data-k), nicht über den sichtbaren Namen.
    ARTEN = {'Klassik': ('classic', 'standard', 'open', ''), 'Verdeckter Tipp': ('classic', 'standard', 'hidden', ''), 'Geheime Vorhersage': ('classic', 'standard', 'secret', ''),
             'Einfarbig': ('classic', 'einfarbig', 'open', ''), 'Maximus': ('classic', 'maximus', 'open', ''), 'Jubiläum': ('jubi', '', 'open', ''), 'Junior': ('junior', '', '', ''),
             'Extrem': ('extreme', '', '', ''), 'Extrem, Grundwert 5': ('extreme', '', '', 'extremeBase5'), 'Extrem, langes Spiel': ('extreme', '', '', 'extremeLong')}
    SECHZIG = {3: 20, 4: 15, 5: 12, 6: 10, 7: 8, 8: 7, 9: 6, 10: 6}
    RUNDEN = {'Klassik': SECHZIG, 'Jubiläum': SECHZIG, 'Verdeckter Tipp': SECHZIG, 'Geheime Vorhersage': SECHZIG, 'Einfarbig': {3: 12, 4: 12}, 'Maximus': {n: 5 for n in range(3, 11)},
              'Junior': {3: 8, 4: 8, 5: 7, 6: 6}, 'Extrem': {3: 6, 4: 4, 5: 5}, 'Extrem, Grundwert 5': {3: 6}, 'Extrem, langes Spiel': {4: 8, 5: 10}}
    def karten(art, n, r):
        """Karten in Runde r, gezählt ab 1"""
        if art.startswith('Extrem'): return None
        return {3: 20, 4: 15, 5: 12, 6: 10, 7: 8, 8: 7, 9: 6, 10: 6}[n] if art == 'Maximus' else r + 3 if art == 'Einfarbig' else r
    # Tabelle „Wertung“ der Spezifikation. Klassik, Junior: Ansage, Stiche. Jubiläum: Ansage, Wolke, Stiche. Siegel: farbig, schwarz, weiß. Schwarzmagier: schwarze Siegel der anderen
    WERTUNG = {('Klassik', 0, 0): 20, ('Klassik', 3, 3): 50, ('Klassik', 3, 1): -20, ('Klassik', 1, 4): -30,
               ('Jubiläum', 2, 1, 3): 50, ('Jubiläum', 2, -1, 1): 30, ('Jubiläum', 2, -1, 2): -10, ('Jubiläum', 2, 1, 1): -20,
               ('Junior', 0, 0): 1, ('Junior', 1, 1): 1, ('Junior', 3, 3): 3, ('Junior', 3, 2): 0,
               ('Extrem', 2, 1, 1): 11, ('Extrem', 0, 0, 0): 0, ('Extrem', 'Schwarzmagier', 0): 4, ('Extrem', 'Schwarzmagier', 3): 1, ('Extrem', 'Schwarzmagier', 5): 0,
               ('Extrem, Grundwert 5', 'Schwarzmagier', 0): 5, ('Extrem, Grundwert 5', 'Schwarzmagier', 3): 2, ('Extrem, Grundwert 5', 'Schwarzmagier', 6): 0,
               ('Extrem, langes Spiel', 'Schwarzmagier', 0, 'erste Hälfte'): 4, ('Extrem, langes Spiel', 'Schwarzmagier', 0, 'zweite Hälfte'): 5}
    gesehen = {}  # Zeile der Tabelle -> (Punkte auf dem Bildschirm, Partie und Runde)
    def zeile(art, n, r, d, i):
        """Eingabe eines Spielers als Zeile der Tabelle „Wertung“"""
        if 'magier' in d:
            if d['magier'] != i: return ('Extrem', d['c'][i], d['b'][i], d['w'][i])
            z = (art, 'Schwarzmagier', sum(d['b'])); return z + (('erste' if r <= RUNDEN[art][n] / 2 else 'zweite') + ' Hälfte',) if art == 'Extrem, langes Spiel' else z
        if art == 'Junior': return (art, d['a'][i], d['t'][i])
        if d['wolke'] and d['wolke'][0] == i: return ('Jubiläum', d['a'][i], d['wolke'][1], d['t'][i])
        return ('Klassik', d['a'][i], d['t'][i])
    def rechne(art, n, r, d, i):
        """Eigene Rechnung nach den Regeln, unabhängig von roundScore der App"""
        if 'magier' in d:
            if d['magier'] != i: return 2 * d['c'][i] + 3 * d['b'][i] + 4 * d['w'][i]
            fuenf = art == 'Extrem, Grundwert 5' or (art == 'Extrem, langes Spiel' and r > RUNDEN[art][n] / 2)
            return max(0, (5 if fuenf else 4) - sum(d['b']))
        a, t = d['a'][i], d['t'][i]
        if art == 'Junior': return 0 if a != t else 1 if t == 0 else t
        if d['wolke'] and d['wolke'][0] == i: a += d['wolke'][1]
        return 20 + 10 * t if a == t else -10 * abs(a - t)
    class Zufall:
        """Fester Zufall, jeder Lauf ist gleich"""
        def __init__(s, saat): s.x = saat * 7919 + 17
        def bis(s, n): s.x = (s.x * 1103515245 + 12345) % 2 ** 31; return (s.x >> 12) % (n + 1)
    def wuerfle(z, art, n, r, geber, pm):
        """Eine gültige Runde: Ansagen, Stiche, Bombe, Wolke oder Siegel"""
        if art.startswith('Extrem'):
            d = {'magier': z.bis(n) - 1, 'c': [z.bis(3) for _ in range(n)], 'b': [0] * n, 'w': [z.bis(2) for _ in range(n)]}
            for _ in range(z.bis(6)): d['b'][z.bis(n - 1)] += 1
            if d['magier'] >= 0: d['c'][d['magier']] = d['b'][d['magier']] = d['w'][d['magier']] = 0
            return d
        k = karten(art, n, r); jubi = art == 'Jubiläum'; d = {'bombe': jubi and z.bis(2) == 0, 't': [0] * n, 'wolke': None}
        for _ in range(k - d['bombe']): d['t'][z.bis(n - 1)] += 1
        d['a'] = [t if z.bis(1) else min(k, max(0, t + z.bis(4) - 2)) for t in d['t']]
        if pm and sum(d['a']) == k: d['a'][geber] += 1 if d['a'][geber] < k else -1
        mit = [i for i in range(n) if d['t'][i]]
        if jubi and mit and z.bis(2): p = mit[z.bis(len(mit) - 1)]; d['wolke'] = (p, -1 if d['a'][p] and z.bis(1) else 1)
        return d
    BAU9 = """() => {
      const text = (e, s) => { const x = s ? e.querySelector(s) : e; return x ? x.textContent.replace(/\\s+/g, ' ').trim() : null; };
      const zahl = t => { const m = /[−-]?\\d+/.exec(t || ''); return m ? Number(m[0].replace('−', '-')) : t; };
      const alle = (s, f) => [...document.querySelectorAll(s)].filter(e => e.getClientRects().length).map(f);
      // Merkt sich, ob die App ein weiches Rollen gestartet hat (heute nur nach „Nächste Runde“). Am Rollen selbst ändert das nichts.
      let rollt = false;
      for (const [o, f] of [[window, 'scrollTo'], [window, 'scroll'], [window, 'scrollBy'], [Element.prototype, 'scrollIntoView']]) {
        const echt = o[f]; o[f] = function (...a) { if (a[0] && a[0].behavior === 'smooth') rollt = true; return echt.apply(this, a); }; }
      // Hält die rollende Seite an und wartet, bis sie steht. Nach dem Anhalten springt sie noch einmal nach, oft erst zwei Bilder später.
      window.ruhe9 = async () => { const bis = performance.now() + 3000; scrollTo({ top: scrollY, behavior: 'instant' });
        for (let y = scrollY, still = 0; still < 3;) { await new Promise(requestAnimationFrame); if (scrollY === y) still++; else { y = scrollY; still = 0; } if (performance.now() > bis) return false; }
        rollt = false; return true; };
      // Wartet, bis das Element frei liegt, und gibt seine Mitte zurück, sonst den Grund. klick9 sagt danach, ob der Tipp dort ankam.
      window.frei9 = async s => { if (rollt && !await ruhe9()) return 'steht nicht still, die Seite rollt'; const bis = performance.now() + 3000; let grund = 'ist nicht da';
        for (;;) {
          if (document.querySelector('.ov.out')) return []; // ein Fenster schließt sich noch
          for (const e of document.querySelectorAll(s)) for (const holen of [false, true]) {
            if (holen) e.scrollIntoView({ block: 'center', behavior: 'instant' });
            const r = e.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2, t = document.elementFromPoint(x, y);
            if (!r.width || !t || !e.contains(t)) { grund = 'ist verdeckt'; continue; }
            if (e.disabled) { grund = 'ist gesperrt'; break; }
            window.klick9 = new Promise(gut => { document.addEventListener('click', v => { const a = e.contains(v.target) ? '' : 'Tipp landet daneben'; setTimeout(() => gut(a), 0); }, { capture: true, once: true }); setTimeout(() => gut('Tipp kommt nicht an'), 2000); });
            return [x, y];
          }
          if (performance.now() > bis) return grund;
          await new Promise(w => setTimeout(w, 15));
        } };
      window.wert9 = s => { const e = document.querySelector(s); return e ? Number(text(e).replace('·', '0')) : null; };
      window.runde9 = () => ({ nr: zahl(text(document, '#app .gauge.sm .gbig')), von: text(document, '#app .gauge.sm text:last-of-type'), geber: alle('#app .pl', e => e).filter(e => e.querySelector('.badge.dl')).map(e => text(e, '.nm b')),
        name: alle('#app .pl .nm b, #app .exw .nm b', e => text(e)), punkte: alle('#app .pl .nm > span > span:last-child, #app .exw .nm div', e => zahl(text(e))), ansage: alle('#app .bidchip b', e => text(e)),
        werte: alle('#app .val', e => text(e)), an: alle('#app .sw.on, #app .chip.on, #app .seg .on, #app .mage.on', e => text(e)), getippt: alle('#app .secbtn', e => e.classList.contains('done')) });
      window.knopf9 = s => { const e = document.querySelector(s), h = e.parentElement.querySelector('.hint'); return [!e.disabled, h ? text(h) : '']; };
      window.ergebnis9 = () => ({ nr: zahl(text(document, '#layer .ov:not(.out) h3')), liste: alle('#layer .ov:not(.out) .rk', e => [zahl(text(e, '.pos')), e.querySelector('.nm').firstChild.textContent, zahl(text(e, '.delta')), zahl(text(e, '.sc'))]) });
      window.rang9 = () => alle('#app .rrow', e => [zahl(text(e, '.rpos')), text(e, '.rtop b'), zahl(text(e, 'em'))]);
      window.ende9 = () => ({ sieger: text(document, '#app .lcard .lnm b'), punkte: zahl(text(document, '#app .lcard .lsc b')), runden: [zahl(text(document, '#app .shead .smeta')), zahl(text(document, '#app .lcard .kpis b'))], liste: rang9() });
      window.block9 = () => alle('#app .blk tr.edr', e => [...e.querySelectorAll('.tot')].map(x => zahl(text(x))));
      window.start9 = () => ({ laeuft: alle('#app .hero .v', e => text(e)), pause: alle('#app [data-act="resumepaused"]', e => text(e, '.t') + ' ' + text(e, '.s')).sort(), verlauf: alle('#app [data-act="viewhist"]', e => text(e)) });
    }"""
    class Abbruch(Exception): pass
    def geraet9(thema='dark'):
        """Leeres Gerät. Die Uhr läuft normal, lässt sich aber vorstellen."""
        c = b.new_context(viewport={'width': 390, 'height': 844}, has_touch=True, is_mobile=True, locale='de-DE', reduced_motion='reduce'); c.set_default_timeout(5000); c.clock.install(); c.add_init_script(f'({BAU9})()')
        pg = c.new_page(); pg.js = []; pg.on('pageerror', lambda e: pg.js.append(str(e))); pg.goto(URL); pg.evaluate("t => { store.theme = t; applyTheme(); save(); render(); }", thema); return pg
    def tippe(pg, wo):
        """Mit dem Finger auf die Mitte eines sichtbaren, freien Bedienelements, erst wenn die Seite steht"""
        m = pg.evaluate('s => frei9(s)', wo)
        if m == []: pg.context.clock.fast_forward(300); m = pg.evaluate('s => frei9(s)', wo)  # das Schließen dauert 220 ms, die Uhr springt darüber hinweg
        if isinstance(m, str): raise Abbruch(f'{wo} {m}')
        pg.touchscreen.tap(*m); m = pg.evaluate('() => klick9')
        if m: raise Abbruch(f'{wo}: {m}')
    def akt(act, **d): return f'[data-act="{act}"]' + ''.join(f'[data-{k}="{v}"]' for k, v in d.items())
    def stelle(pg, ctx, i, feld, ziel):
        """Zahl eintragen: kleine Schritte mit Plus und Minus, große über die Zahlenauswahl"""
        wo = dict(ctx=ctx, i=i, f=feld); wert = lambda: pg.evaluate('s => wert9(s)', '.val' + akt('pad', **wo)); ist = wert()
        if ist is None: raise Abbruch(f'Feld {feld} von Spieler {i + 1} fehlt')
        if abs(ziel - ist) > 2: tippe(pg, akt('pad', **wo)); tippe(pg, '#layer ' + akt('padset', v=ziel)); ist = wert()
        for _ in range(4):
            if ist == ziel: return
            tippe(pg, akt('inc' if ziel > ist else 'dec', **wo)); ist = wert()
        raise Abbruch(f'Feld {feld} von Spieler {i + 1} zeigt {ist} statt {ziel}')
    def schalte(pg, wo, an):
        if pg.locator(wo).evaluate("e => e.classList.contains('on')") != an: tippe(pg, wo)
    NAMEN = ['Anna', 'Ben', 'Clara', 'Dora', 'Emil', 'Fritz', 'Gerda', 'Hans', 'Ida', 'Jörg']
    def waehle(pg, art, n, pm=False, namen=None, erster=0):
        """Von der Startseite aus ein Spiel anlegen, bis kurz vor „Spiel starten“"""
        ed, mode, bid, extra = ARTEN[art]; tippe(pg, akt('newgame')); tippe(pg, akt('ed', v=ed))
        for _ in range(n - 3): tippe(pg, akt('padd'))
        for i, name in enumerate(namen or []): tippe(pg, f'[data-name="{i}"]'); pg.keyboard.type(name)
        if mode: tippe(pg, akt('mode', v=mode))
        if bid: tippe(pg, akt('bidmode', v=bid)); schalte(pg, akt('toggle', k='plusMinus'), pm)
        if ed == 'jubi': schalte(pg, akt('toggle', k='bomb'), True); schalte(pg, akt('toggle', k='cloud'), True)
        if ed == 'extreme': schalte(pg, akt('toggle', k='extremeBase5' if n == 3 else 'extremeLong'), bool(extra))
        if erster: tippe(pg, akt('dealer', i=erster))
    class Partie:
        """Eine Partie auf dem Bildschirm und daneben die eigene Rechnung. Abweichungen sammelt f, immer mit Runde."""
        def __init__(s, pg, art, n, pm=False, erster=0, saat=1, fest=None):
            s.pg, s.art, s.n, s.pm, s.erster, s.z, s.fest = pg, art, n, pm, erster, Zufall(saat), fest or {}
            s.namen = NAMEN[:n]; s.extreme = art.startswith('Extrem'); s.anzahl = RUNDEN[art][n]; s.d, s.r, s.f, s.jetzt = [], 1, [], None; s.titel = f'{art} mit {n} Spielern'
        def gleich(s, ist, soll, was):
            if ist != soll: s.f.append(f'Runde {s.r}: {was} (ist {ist}, erwartet {soll})')
        def geber(s, r): return (s.erster + r - 1) % s.n
        def folge(s, r): return list(range(s.n)) if s.extreme else [(s.geber(r) + k) % s.n for k in range(1, s.n + 1)]
        def summen(s): return [sum(rechne(s.art, s.n, r + 1, d, i) for r, d in enumerate(s.d)) for i in range(s.n)]
        def rang(s):
            """Platz und Spieler, bei Gleichstand derselbe Platz und danach einer weniger"""
            t = s.summen(); besser = (lambda a, b: a < b) if s.extreme else (lambda a, b: a > b)
            platz = [1 + sum(besser(x, t[i]) for x in t) for i in range(s.n)]; return [(platz[i], i, t[i]) for i in sorted(range(s.n), key=lambda i: (platz[i], i))]
        def lege_an(s): waehle(s.pg, s.art, s.n, s.pm, s.namen, s.erster); tippe(s.pg, akt('start')); return s
        def kopf(s):
            """Rundenseite vor der Eingabe: Runde, Karten, Reihenfolge, Geber, Punkte bisher"""
            s.pg.evaluate("scrollTo({ top: 0, behavior: 'instant' })")  # sonst rollt die Seite nach „Nächste Runde“ noch
            x = s.pg.evaluate('runde9()'); k = karten(s.art, s.n, s.r); t = s.summen(); folge = s.folge(s.r)
            s.gleich([x['nr'], x['von']], [s.r, f'von {s.anzahl}' + ('' if k is None else f' · {k} Karte' + 'n' * (k > 1))], 'Runde und Karten')
            s.gleich(x['name'], [s.namen[i] for i in folge], 'Reihenfolge der Spieler'); s.gleich(x['punkte'], [t[i] for i in folge], 'Punkte bisher auf der Rundenseite')
            if not s.extreme: s.gleich(x['geber'], [s.namen[s.geber(s.r)]], 'Geber')
        def ansagen(s, d, nur=99):
            pg = s.pg; bid = ARTEN[s.art][2]
            for i in s.folge(s.r)[:nur]:
                if bid in ('hidden', 'secret'): tippe(pg, akt('pass', i=i)); tippe(pg, akt('passshow')); tippe(pg, akt('passset', v=d['a'][i]))
                else: stelle(pg, 'live', i, 'bids', d['a'][i])
            if nur < 99: return
            tippe(pg, akt('confirmbids')); s.gleich(pg.evaluate('runde9().ansage'), ['●' if bid == 'secret' else str(d['a'][i]) for i in s.folge(s.r)], 'Ansagen in der Stichrunde')
        def stiche(s, d, ctx='live', nur=99):
            pg = s.pg; folge = s.folge(s.r)
            if s.extreme:
                for i in folge: schalte(pg, akt('mage', ctx=ctx, i=i), d['magier'] == i)
                for i in folge[:nur]:
                    if i != d['magier']: [stelle(pg, ctx, i, f, d[f][i]) for f in 'cbw']
                return
            if s.art == 'Jubiläum': schalte(pg, akt('bomb', ctx=ctx), d['bombe'])
            for i in folge[:nur]: stelle(pg, ctx, i, 'tricks', d['t'][i])
            if s.art == 'Jubiläum' and nur == 99:
                p, v = d['wolke'] or (-1, 0); schalte(pg, akt('cloudp', ctx=ctx, i=p), True)
                if v: schalte(pg, akt('cloudd', ctx=ctx, v=v), True)
                if v and ctx == 'live': s.gleich(pg.evaluate('runde9().ansage')[folge.index(p)], str(d['a'][p] + v), 'Ansage nach der Wolke')
        def ergebnis(s):
            """Fenster nach „Runde werten“: Platz, Rundenpunkte und Gesamtpunkte jedes Spielers"""
            r = len(s.d); d = s.d[-1]; x = s.pg.evaluate('ergebnis9()'); s.gleich(x['nr'], r, 'Ergebnis der Runde')
            s.gleich(x['liste'], [[p, s.namen[i], rechne(s.art, s.n, r, d, i), t] for p, i, t in s.rang()], 'Platz, Name, Rundenpunkte, Gesamtpunkte')
            for _, name, punkte, _ in x['liste']:
                if name in s.namen: gesehen.setdefault(zeile(s.art, s.n, r, d, s.namen.index(name)), (punkte, f'{s.titel}, Runde {r}'))
        def plan(s):
            """Eingaben der laufenden Runde: feste Vorgabe oder gewürfelt"""
            if not s.jetzt: s.jetzt = s.fest.get(s.r) or wuerfle(s.z, s.art, s.n, s.r, s.geber(s.r), s.pm)
            return s.jetzt
        def halb(s):
            """Runde nur zur Hälfte eintragen, gibt zurück, was auf dem Bildschirm steht"""
            d = s.plan(); s.kopf()
            if not s.extreme: s.ansagen(d)
            s.stiche(d, nur=s.n // 2); return s.pg.evaluate('runde9()')
        def runde(s, weiter=False, laden=()):
            """Eine ganze Runde. weiter: sie ist schon halb eingetragen. laden: Stellen, an denen die Seite neu geladen wird"""
            pg, d = s.pg, s.plan()
            def neu(wo, lies='runde9()'):
                if wo in laden: x = pg.evaluate(lies); lade(pg); s.gleich(pg.evaluate(lies), x, f'nach dem Neuladen ({wo})')
            if not weiter:
                s.kopf()
                if not s.extreme:
                    if 'Vorhersage' in laden: s.ansagen(d, 2)
                    neu('Vorhersage'); s.ansagen(d)
            if 'Stiche' in laden: s.stiche(d, nur=2)
            neu('Stiche'); s.stiche(d); tippe(pg, akt('score')); s.d.append(d); s.jetzt = None; neu('Ergebnis', 'ergebnis9()'); s.ergebnis(); s.bild('ergebnis', s.r == s.anzahl); tippe(pg, akt('next')); s.r += 1
        def spiele(s, bis=99, laden={}):
            while s.r <= min(bis, s.anzahl): s.runde(laden=laden.get(s.r, ()))
            if bis >= s.anzahl: s.ende()
        def ende(s):
            """Siegerseite: Sieger, Punkte, Rundenzahl, Rangliste"""
            x = s.pg.evaluate('ende9()'); rang = s.rang(); vorn = [s.namen[i] for p, i, _ in rang if p == 1]; s.r = len(s.d)
            s.gleich(x, {'sieger': ' & '.join(vorn), 'punkte': rang[0][2], 'runden': [len(s.d)] * 2, 'liste': [[p, s.namen[i], t] for p, i, t in rang]}, 'Siegerseite'); s.bild('sieger', len(s.d) == s.anzahl)
        def bild(s, was, an=True):
            if an and BILDER: s.pg.screenshot(path=str(BILDER / ('wb004_' + re.sub(r'[^a-z0-9]+', '_', f'{s.titel} {was}'.lower().replace('ä', 'ae')) + '.png')))
        def beende(s): tippe(s.pg, akt('menu')); tippe(s.pg, akt('finishnow')); tippe(s.pg, akt('dofinish')); s.ende()
        def korrigiere(s, r, neu, weg, speichern=True):
            """Frühere Runde über das Menü oder den Block ändern, speichern oder abbrechen"""
            pg = s.pg; vorher = pg.evaluate('runde9()'); speicher = pg.evaluate('JSON.stringify(store.game)'); jetzt = s.r
            if weg == 'menü': tippe(pg, akt('menu')); tippe(pg, akt('pickround')); tippe(pg, '#layer ' + akt('editround', r=r - 1))
            else: s.zum_block(); tippe(pg, '#app ' + akt('editround', r=r - 1))
            s.r = r
            if not s.extreme: [stelle(pg, 'edit', i, 'bids', neu['a'][i]) for i in s.folge(r)]
            s.stiche(neu, 'edit'); s.r = jetzt; s.bild('korrektur', speichern); tippe(pg, '#layer ' + (akt('saveedit') if speichern else akt('close') + '.btn'))
            if speichern: s.d[r - 1] = neu
            else: s.gleich(pg.evaluate('JSON.stringify(store.game)'), speicher, f'Abbrechen beim Ändern von Runde {r} ändert nichts am Speicher')
            if weg != 'menü': s.block(); s.bild('block'); tippe(pg, akt('tab', v='round'))
            t = s.summen(); s.gleich(pg.evaluate('runde9()'), {**vorher, 'punkte': [t[i] for i in s.folge(s.r)]}, f'laufende Runde nach dem Ändern von Runde {r}{"" if speichern else " und Abbrechen"}')
        def zum_block(s):
            tippe(s.pg, akt('tab', v='table')); tippe(s.pg, akt('stattab', v='block'))
            if s.pg.locator('.lockb').count(): tippe(s.pg, '.lockb'); tippe(s.pg, akt('premtest')); s.pg.evaluate("document.querySelectorAll('.toast').forEach(t => t.remove())")
        def block(s):
            """Tabelle „Block“: laufende Summe jedes Spielers nach jeder Runde"""
            soll, t = [], [0] * s.n
            for r, d in enumerate(s.d): t = [t[i] + rechne(s.art, s.n, r + 1, d, i) for i in range(s.n)]; soll.append(t)
            s.gleich(s.pg.evaluate('block9()'), soll, 'Summen im Block')
        def versuch(s, tun, was):
            """Führt einen Ablauf aus und meldet ihn. Jeder Fehler nennt Ausgabe und Runde."""
            try: tun(s)
            except Exception as e: s.f.append(f'Runde {s.r}: {str(e).splitlines()[0]}')
            if s.pg.js: s.f.append(f'Runde {s.r}: Fehler in der App: {s.pg.js[0]}')
            ok(not s.f, f'{was}: {s.titel}, {len(s.d)} von {s.anzahl} Runden' + (': ' + ' | '.join(s.f[:3]) + (f' und {len(s.f) - 3} weitere' if len(s.f) > 3 else '') if s.f else '')); s.f = []
    def tr(a, t, bombe=False, wolke=None): return {'a': a, 't': t, 'bombe': bombe, 'wolke': wolke}
    def ex(magier, c, b, w): return {'magier': magier, 'c': c, 'b': b, 'w': w}
    # AK-1 bis AK-4: ganze Partien. Feste Runden sorgen dafür, dass jede Zeile der Tabelle „Wertung“ vorkommt.
    def ganz(ak, art, n, thema='dark', offline=False, zwischen=None, laden={}, **o):
        pg = geraet9(thema)
        if offline: pg.evaluate('navigator.serviceWorker.ready.then(() => true)'); lade(pg); pg.context.set_offline(True)
        s = Partie(pg, art, n, **o)
        def tun(s):
            s.lege_an()
            if zwischen: zwischen(s)
            s.spiele(laden=laden)
        s.versuch(tun, ak); return s
    zu = lambda s: s.pg.context.close()
    zu(ganz('AK-1', 'Klassik', 3, laden={4: ['Vorhersage'], 7: ['Stiche'], 9: ['Ergebnis']}, fest={1: tr([0, 0, 1], [0, 0, 1]), 5: tr([3, 2, 0], [3, 1, 1]), 6: tr([3, 1, 1], [1, 4, 1])}))
    zu(ganz('AK-1', 'Klassik', 6, 'light', pm=True, erster=4, saat=2))
    zu(ganz('AK-2', 'Klassik', 10, 'light', offline=True, pm=True, saat=3, laden={3: ['Stiche']}))
    zu(ganz('AK-2', 'Verdeckter Tipp', 5, pm=True, erster=1, saat=4))
    zu(ganz('AK-2', 'Geheime Vorhersage', 6, 'light', saat=5, laden={2: ['Vorhersage', 'Stiche']}))
    zu(ganz('AK-2', 'Einfarbig', 4, saat=6))
    zu(ganz('AK-2', 'Maximus', 5, 'light', saat=7))
    zu(ganz('AK-2', 'Junior', 3, saat=8, fest={3: tr([0, 1, 1], [0, 1, 2]), 5: tr([3, 3, 1], [3, 2, 0])}))

    def jubi_korrektur(s):  # AK-5 mitten in der ganzen Partie: Runde 9 ist halb eingetragen
        s.spiele(8); vorher = s.halb()
        s.korrigiere(5, tr([4, 0, 0, 1], [3, 0, 1, 1], wolke=(0, -1)), 'menü', speichern=False); s.korrigiere(5, tr([2, 1, 0, 0], [1, 1, 1, 1], True, (3, 1)), 'menü')
        s.korrigiere(2, tr([0, 2, 0, 0], [0, 2, 0, 0]), 'block'); s.runde(weiter=True)
    zu(ganz('AK-3 und AK-5', 'Jubiläum', 4, saat=10, zwischen=jubi_korrektur, fest={
        3: tr([1, 1, 0, 0], [1, 1, 0, 0], True), 4: tr([1, 0, 1, 2], [2, 0, 1, 0], True, (0, 1)), 5: tr([2, 1, 1, 1], [3, 1, 1, 0], wolke=(0, 1)), 6: tr([2, 2, 1, 1], [2, 1, 2, 1], wolke=(1, -1)),
        7: tr([3, 1, 2, 1], [3, 1, 2, 1], wolke=(2, -1)), 8: tr([1, 2, 1, 2], [2, 2, 2, 1], True, (3, 1))}))

    def extreme_korrektur(s):
        s.spiele(4); s.halb(); s.korrigiere(1, ex(2, [1, 0, 0], [0, 1, 0], [0, 2, 0]), 'menü', speichern=False)
        s.korrigiere(3, ex(1, [4, 0, 0], [1, 0, 1], [0, 0, 3]), 'menü'); s.korrigiere(1, ex(-1, [0, 1, 2], [0, 0, 2], [1, 0, 0]), 'block'); s.runde(weiter=True)
    zu(ganz('AK-4', 'Extrem', 3, saat=12, fest={1: ex(0, [0, 2, 0], [0, 0, 0], [0, 1, 0]), 2: ex(1, [2, 0, 0], [1, 0, 2], [1, 0, 0]), 3: ex(2, [0, 1, 0], [2, 3, 0], [0, 0, 0])}))
    zu(ganz('AK-4 und AK-5', 'Extrem, Grundwert 5', 3, 'light', saat=14, zwischen=extreme_korrektur, fest={1: ex(0, [0, 2, 0], [0, 0, 0], [0, 1, 0]), 2: ex(1, [1, 0, 0], [1, 0, 2], [0, 0, 0]), 3: ex(2, [0, 1, 0], [2, 4, 0], [0, 0, 0])}))
    zu(ganz('AK-4', 'Extrem, langes Spiel', 5, saat=15, fest={5: ex(3, [1, 0, 0, 0, 2], [0] * 5, [0, 1, 0, 0, 0]), 6: ex(0, [0, 0, 1, 0, 0], [0] * 5, [0, 0, 1, 0, 0])}))
    for z9, soll in WERTUNG.items():
        ist, wo = gesehen.get(z9, (None, 'in keiner Partie vorgekommen')); ok(ist == soll, f'Wertung {", ".join(map(str, z9))} ergibt {soll} ({wo})' + ('' if ist == soll else f' (ist {ist})'))

    # AK-2: Rundenzahl für jede Zeile der Tabelle „Runden“, dazu die Karten der ersten Runde
    pg = geraet9()
    for art, reihe in RUNDEN.items():
        f = []; zuletzt = max(reihe)
        for n, runden in reihe.items():
            try:
                if n == min(reihe) or art == 'Maximus': waehle(pg, art, n)
                else: tippe(pg, akt('padd'))
                x = pg.locator('.sticky .sum').inner_text()
                if not x.startswith(f'{runden} Runden · {n} Spieler'): f.append(f'mit {n} Spielern steht beim Anlegen „{x}“, erwartet {runden} Runden')
                if n < zuletzt and art != 'Maximus': continue  # nur bei Maximus hängen die Karten an der Spielerzahl
                tippe(pg, akt('start')); x = pg.evaluate('runde9().von'); k = karten(art, n, 1); soll = f'von {runden}' + ('' if k is None else f' · {k} Karte' + 'n' * (k > 1))
                if x != soll: f.append(f'mit {n} Spielern steht in Runde 1 „{x}“, erwartet „{soll}“')
                tippe(pg, akt('home'))
            except Exception as e: f.append(f'mit {n} Spielern, Runde 1: {str(e).splitlines()[0]}'); heim(pg); break
        ok(not f, f'AK-2: Zahl der Runden, {art} mit {", ".join(map(str, reihe))} Spielern' + (': ' + ' | '.join(f[:3]) if f else ''))
    ok(not pg.js, 'AK-2: keine Fehler' + ': '.join([''] + pg.js[:2])); pg.context.close()

    # AK-6: halbe Runde, anderes Spiel, fortsetzen und zu Ende spielen
    pg = geraet9(); ende = '.btn' + akt('leaveend'); start = akt('resumepaused', k=0)
    a, j, v = Partie(pg, 'Jubiläum', 6, pm=True, erster=2, saat=20), Partie(pg, 'Junior', 5, erster=4, saat=21), Partie(pg, 'Klassik', 4, saat=22)
    def halb_a(s):
        s.lege_an(); s.spiele(3); s.steht = s.halb(); tippe(pg, akt('home'))
    def halb_j(s):  # hier ist erst ein Teil der Ansagen da, dazu wird die Seite neu geladen
        s.lege_an(); s.spiele(2); s.kopf(); s.ansagen(s.plan(), 3); s.steht = pg.evaluate('runde9()'); tippe(pg, akt('home')); tippe(pg, akt('resume')); s.gleich(pg.evaluate('runde9()'), s.steht, 'nach „Weiterspielen“')
        lade(pg); s.gleich(pg.evaluate('runde9()'), s.steht, 'nach dem Neuladen'); tippe(pg, akt('home'))
    def weiter_a(s): tippe(pg, start); s.gleich(pg.evaluate('runde9()'), s.steht, 'nach dem Fortsetzen'); s.runde(weiter=True); s.spiele(); tippe(pg, ende)
    def weiter_j(s):
        tippe(pg, start); s.gleich(pg.evaluate('runde9()'), s.steht, 'nach dem Fortsetzen'); d = s.plan(); s.ansagen(d); s.stiche(d, nur=2); tippe(pg, akt('backbids'))
        s.gleich(pg.evaluate('runde9().werte'), [str(d['a'][i]) for i in s.folge(s.r)], 'Ansagen nach „Zurück zur Vorhersage“'); tippe(pg, akt('confirmbids')); s.runde(weiter=True); s.spiele(); tippe(pg, ende)
    a.versuch(halb_a, 'AK-6: halbe Runde, dann zur Startseite'); j.versuch(halb_j, 'AK-6: währenddessen ein anderes Spiel'); a.versuch(weiter_a, 'AK-6: fortgesetzt und zu Ende gespielt'); j.versuch(weiter_j, 'AK-6: das andere Spiel auch')
    def vorzeitig(s): s.lege_an(); s.spiele(3); s.halb(); s.beende(); tippe(pg, ende)
    v.versuch(vorzeitig, 'Vorzeitig beendet, die halbe Runde zählt nicht')

    # AK-7: über die Einstellungen sichern und auf einem leeren Gerät einspielen: drei beendete Partien, eine unterbrochene, eine laufende
    e, m = Partie(pg, 'Extrem', 4, saat=23), Partie(pg, 'Maximus', 3, saat=24); neu = geraet9('light')
    for s in (e, m): s.versuch(halb_a, 'AK-7: halbe Runde vor dem Sichern')
    alt = pg.evaluate('({ ...start9(), spiele: store.history })')
    def einspielen(s):
        s.gleich(neu.evaluate('start9()'), {'laeuft': [], 'pause': [], 'verlauf': []}, 'das neue Gerät ist leer'); tippe(pg, akt('settings')); tippe(neu, akt('settings'))
        with pg.expect_download() as datei: tippe(pg, akt('export'))
        with neu.expect_file_chooser() as wahl: tippe(neu, akt('import'))
        wahl.value.set_files({'name': 'sicherung.json', 'mimeType': 'application/json', 'buffer': Path(datei.value.path()).read_bytes()}); neu.wait_for_selector('.toast'); s.gleich(neu.locator('.toast').inner_text(), '5 Spiele wiederhergestellt', 'Meldung')
        lade(neu); tippe(neu, akt('home')); x = neu.evaluate('({ ...start9(), spiele: store.history })')
        s.gleich([len(x['verlauf']), len(x['laeuft']), len(x['pause'])], [3, 1, 1], 'Zahl der Spiele'); s.gleich([x['verlauf'], x['spiele']], [alt['verlauf'], alt['spiele']], 'beendete Partien')
    def angesehen(k):
        def tun(s): s.pg = neu; tippe(neu, akt('viewhist', k=k)); s.ende(); tippe(neu, ende)
        return tun
    def zu_ende(wo):
        def tun(s): s.pg = neu; tippe(neu, wo); s.gleich(neu.evaluate('runde9()'), s.steht, 'Punkte und halbe Eingaben auf dem neuen Gerät'); s.runde(weiter=True); s.spiele(); tippe(neu, ende)
        return tun
    m.versuch(einspielen, 'AK-7: gesichert und eingespielt')
    for k, s in enumerate([v, j, a]): s.versuch(angesehen(k), 'AK-7: beendete Partie auf dem neuen Gerät')
    e.versuch(zu_ende(akt('resume')), 'AK-7: auf dem neuen Gerät zu Ende gespielt'); m.versuch(zu_ende(start), 'AK-7: auf dem neuen Gerät zu Ende gespielt'); pg.context.close(); neu.context.close()

    # Randfälle: Gleichstand, alle im Minus, gesperrte Eingaben
    pg = geraet9('light')
    def rand(art, n, was, tun, **o): Partie(pg, art, n, **o).versuch(lambda s: (s.lege_an(), tun(s)), was); heim(pg)
    def gesperrt(s, act, wort):
        frei, grund = s.pg.evaluate('s => knopf9(s)', akt(act)); s.gleich([frei, wort in grund], [False, True], f'gesperrt mit Grund „{wort}“, angezeigt „{grund}“')
    rand('Klassik', 3, 'Gleichstand an der Spitze', lambda s: (s.spiele(1), s.halb(), s.beende(), s.gleich([s.pg.evaluate('ende9()')['sieger'], [x[0] for x in s.pg.evaluate('rang9()')]], ['Anna & Ben', [1, 1, 3]], 'zwei Sieger, danach Platz 3')), fest={1: tr([0, 0, 0], [0, 0, 1])})
    rand('Klassik', 3, 'Alle im Minus, vorn liegt der kleinste Verlust', lambda s: (s.spiele(2), s.beende(), s.gleich([s.pg.evaluate('ende9()')[k] for k in ('sieger', 'punkte')], ['Clara', -20], 'Sieger')), fest={1: tr([1, 1, 0], [0, 0, 1]), 2: tr([2, 0, 1], [0, 2, 0])})
    def plus_minus(s):
        for i in s.folge(1): stelle(s.pg, 'live', i, 'bids', 0)
        g = s.geber(1); s.gleich(s.pg.evaluate('s => knopf9(s)', akt('confirmbids'))[0], True, 'Summe 0 bei einer Karte ist erlaubt'); tippe(s.pg, akt('inc', i=g)); s.gleich(s.pg.evaluate('runde9().werte'), ['0'] * 4, 'der Geber kommt mit Plus nicht auf die verbotene 1')
        s.runde(); s.runde(); g = s.geber(3); folge = s.folge(3); stelle(s.pg, 'live', folge[0], 'bids', 1)
        tippe(s.pg, akt('pad', i=g)); m = s.pg.evaluate("() => { const e = document.querySelector('#layer [data-act=\"padset\"][data-v=\"2\"]'), r = e.getBoundingClientRect(); return [e.disabled, r.left + r.width / 2, r.top + r.height / 2]; }"); s.gleich(m[0], True, 'die verbotene 2 ist in der Auswahl gesperrt')
        s.pg.touchscreen.tap(m[1], m[2]); s.pg.wait_for_timeout(80); s.gleich(s.pg.evaluate('runde9().werte')[-1], '0', 'Tipp auf die gesperrte 2 ändert nichts'); tippe(s.pg, '#layer ' + akt('padset', v=3))
        stelle(s.pg, 'live', folge[0], 'bids', 0); gesperrt(s, 'confirmbids', 'Summe darf nicht 3 sein')
    rand('Klassik', 4, 'Plus/Minus Eins: der Geber kann die verbotene Zahl nicht ansagen', plus_minus, pm=True, saat=30, fest={1: tr([0] * 4, [1, 0, 0, 0])})
    def nur_hinweis(s):
        for i in s.folge(1): tippe(s.pg, akt('pass', i=i)); tippe(s.pg, akt('passshow')); tippe(s.pg, akt('passset', v=int(i == 0)))
        frei, grund = s.pg.evaluate('s => knopf9(s)', akt('confirmbids')); s.gleich([frei, 'Summe ergibt genau 1' in grund], [True, True], f'nur ein Hinweis, angezeigt „{grund}“'); s.runde()
    for art in ['Verdeckter Tipp', 'Geheime Vorhersage']: rand(art, 3, 'Plus/Minus Eins ist hier nur ein Hinweis', nur_hinweis, pm=True, fest={1: tr([1, 0, 0], [1, 0, 0])})
    def bombe_wolke(s):
        s.spiele(1); s.kopf(); s.ansagen(s.plan()); schalte(s.pg, akt('bomb', ctx='live'), False); stelle(s.pg, 'live', 0, 'tricks', 2)
        tippe(s.pg, akt('cloudp', i=1)); tippe(s.pg, akt('cloudd', v=-1)); gesperrt(s, 'score', 'Vorhersage kann nicht unter 0 fallen'); tippe(s.pg, akt('cloudd', v=1)); gesperrt(s, 'score', 'mindestens einen Stich')
        tippe(s.pg, akt('bomb', ctx='live')); gesperrt(s, 'score', '1 Stich zu viel'); stelle(s.pg, 'live', 0, 'tricks', 0); gesperrt(s, 'score', 'Noch 1 Stich zu verteilen'); s.runde(weiter=True)
    rand('Jubiläum', 3, 'Bombe in Runde 1 ohne Stich, Wolke sperrt das Werten', bombe_wolke, fest={1: tr([0, 1, 0], [0, 0, 0], True), 2: tr([1, 0, 0], [1, 0, 0], True, (0, -1))})
    def siegel(s): s.kopf(); stelle(s.pg, 'live', 0, 'b', 4); stelle(s.pg, 'live', 1, 'b', 3); gesperrt(s, 'score', 'Höchstens 6 schwarze Siegel'); s.runde()
    rand('Extrem', 5, 'Mehr als 6 schwarze Siegel sperren das Werten', siegel, fest={1: ex(4, [0] * 5, [3, 3, 0, 0, 0], [0] * 5)})
    pg.context.close()
    # 10. Eigene Wörter statt fremder Marken (WB-005)
    # Rundgang durch alle Ansichten und Fenster. Jede Station nennt Texte, die dort stehen müssen, sonst stünde der Rundgang unbemerkt woanders.
    FREMD = re.compile(r'wizard|block der wahrheit|schwarze auge|extreme|amigo|catan', re.I)
    ZEILE = 'Punkteblock für Wizard'
    HINWEIS = 'Inoffizielle Fan-App. Wizard ist eine Marke ihres jeweiligen Inhabers. Stichblock steht in keiner Verbindung zu AMIGO oder anderen Spieleverlagen.'
    BAU10 = """() => {
      // Alles Sichtbare und Vorgelesene: Texte, dazu Beschriftungen, Platzhalter und Eingaben. Kennungen in data-… gehören nicht dazu.
      window.text10 = () => { const t = [document.title], w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
        while (w.nextNode()) if (!w.currentNode.parentElement.closest('script, style')) t.push(w.currentNode.data);
        document.querySelectorAll('body *').forEach(e => { ['aria-label', 'title', 'alt', 'placeholder'].forEach(a => e.hasAttribute(a) && t.push(e.getAttribute(a))); if (e.value) t.push(e.value); });
        return t.map(x => x.replace(/\\s+/g, ' ').trim()).filter(Boolean); };
      window.zu10 = () => { ui.sheet = null; ui.shown = null; document.querySelector('#layer').innerHTML = ''; document.querySelectorAll('.toast').forEach(t => t.remove()); };
      window.fenster10 = s => { zu10(); ui.sheet = s; renderLayer(); };
      window.seite10 = (s, o = {}) => { zu10(); ui.view = null; ui.screen = s; Object.assign(ui, o); render(); };
      window.spiel10 = (o, phase) => { const g = partie(600, Object.assign({ laeuft: true, runden: 1 }, o)); Object.assign(g, { bidMode: o.bid || 'open', hellsehen: !!o.hell, plusMinus: !!o.pm });
        if (o.hell) { g.rounds = [newRound(g, 0)]; g.current = 0; } g.rounds[g.current].phase = phase || 'bid'; store.game = g; seite10('game', { tab: 'round', statTab: 'rank' }); };
    }"""
    # WB-008: Wo wirkt die Regel gegen den Zoom beim Doppeltipp nicht? Geht man vom Element nach oben, muss spätestens der nächste scrollende Bereich (er zählt mit, sonst html) „manipulation“ tragen.
    BAU11 = """() => {
      window.ohne11 = () => { const fertig = new Map(), f = new Set();
        const name = e => e.localName + (e.id ? '#' + e.id : typeof e.className === 'string' && e.className.trim() ? '.' + e.className.trim().split(/\\s+/)[0] : '');
        const wirkt = e => { if (!e) return false; if (fertig.has(e)) return fertig.get(e); const s = getComputedStyle(e);
          const w = s.touchAction === 'manipulation' || (e !== document.documentElement && !/auto|scroll/.test(s.overflowX + s.overflowY) && wirkt(e.parentElement)); fertig.set(e, w); return w; };
        for (const e of document.querySelectorAll('html, body, body *')) { if (!e.getClientRects().length) continue; if (!wirkt(e)) f.add(name(e));
          const t = getComputedStyle(e).touchAction; if (t !== 'auto' && t !== 'manipulation' && !t.includes('pinch-zoom')) f.add(name(e) + ' sperrt mit ' + t); }
        for (let y = 2; y < innerHeight; y += 14) for (let x = 2; x < innerWidth; x += 14) { const e = document.elementFromPoint(x, y); if (e && !wirkt(e)) f.add('Fläche bei ' + x + ',' + y + ' (' + name(e) + ')'); }
        return [...f]; };
      // Scrollende Bereiche, die gerade zu sehen sind
      window.rollt11 = () => [...document.querySelectorAll('body *')].filter(e => e.getClientRects().length && /auto|scroll/.test(getComputedStyle(e).overflowX + getComputedStyle(e).overflowY)).map(e => e.className || e.localName);
    }"""
    # WB-006: Tippflächen und Kontrast. Gemessen wird die Fläche, die wirklich auslöst, und der Kontrast nach WCAG 2.1 gegen die ungünstigste Farbe unter dem Text.
    BAU12 = r"""() => {
      const NAMEN = ['Anna', 'Ben', 'Clara', 'Dora', 'Emil', 'Fritz', 'Gerda', 'Hans', 'Ida', 'Jörg'], LANGE = ['Maximiliane-Sofi', 'Moritz', 'Miriam', 'Al', 'Bartholomäus-Jan', 'Bo', 'Hannah', 'Yvonne', 'Thomas', 'Wilhelmine'];
      // Spiel mit den Merkmalen der Randfälle: lange Namen, zweistellige Zahlen, tief im Minus, Bombe und Wolke, Schwarzmagier
      window.spiel12 = (o = {}) => { zu10(); const ed = o.ed || 'classic', g = partie(500, { edition: ed, mode: o.mode, laeuft: true, runden: o.runden || 1, namen: (o.namen ? LANGE : NAMEN).slice(0, o.n || 3) });
        if (o.runden === 0 || o.hell) { g.rounds = [newRound(g, 0)]; g.current = 0; } Object.assign(g, { plusMinus: !!o.pm, hellsehen: !!o.hell, bidMode: o.bid || 'open' });
        if (o.minus) g.rounds.forEach((r, k) => { if (r.done) { r.bids = r.bids.map(() => cardsIn(g, k)); r.tricks = r.tricks.map((_, i) => i ? 0 : cardsIn(g, k)); if (o.einig) r.bids = r.tricks.slice(); } });
        const rd = g.rounds[g.current], d = dealerOf(g, g.current); rd.phase = o.phase || 'bid';
        if (o.magier) g.rounds.forEach(r => { r.ex.mage = 0; r.ex.b[1] = 2; }); if (o.wolke) { rd.bomb = true; rd.cloud = { p: 0, d: 1 }; g.rounds[g.current - 1].cloud = { p: 1, d: -1 }; }
        if (rd.bids) { rd.bids = rd.bids.map((_, i) => o.leer ? null : o.viel ? Math.min(10, cardsIn(g, g.current)) : 0); if (o.viel) rd.tricks = rd.tricks.map((_, i) => i ? 1 : cardsIn(g, g.current)); if (o.verboten) { rd.bids = rd.bids.map(() => 0); rd.bids[d] = cardsIn(g, g.current); } if (o.tipp) rd.tipped = rd.bids.map((_, i) => !i || o.tipp > 1); } else if (o.viel) { rd.ex.c = rd.ex.c.map((_, i) => i ? 12 : 0); rd.ex.w = rd.ex.w.map((_, i) => i ? 10 : 0); }
        store.game = g; seite10('game', { tab: 'round', statTab: 'rank' }); };
      window.bearb12 = falsch => { const r = store.game.current - 1, draft = JSON.parse(JSON.stringify(store.game.rounds[r])); if (falsch) draft.tricks = draft.tricks.map(() => 5); fenster10({ type: 'edit', r, draft }); };
      const rund = x => Math.round(x * 100) / 100, wort = e => (e.getAttribute('aria-label') || e.placeholder || e.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 28);
      window.wer12 = e => { const p = e.closest('.pl, .exw, .prow'); return (e.dataset.act || e.className || e.localName) + (e.dataset.f ? ' ' + e.dataset.f : '') + ' „' + wort(e) + '“' + (p ? ' bei ' + ((p.querySelector('.nm b') || {}).textContent || 'Zeile ' + ([...p.parentNode.children].indexOf(p) + 1)) : ''); };
      const ZIEL = '[data-act], a[href], input, textarea';
      // Alles, was man antippen kann. Liegt ein Fenster darüber, zählt nur das Fenster mit der Werbefläche. Die Fläche neben dem Fenster und Links mitten im Text zählen nicht.
      window.ziele12 = () => { const auf = document.querySelector('#layer .ov, #layer .full'); return [...document.querySelectorAll(ZIEL)].filter(e => e.getClientRects().length && e.type !== 'file' && e.dataset.act !== 'ovclose' && !e.closest('.lockc') && (!auf || e.closest('#layer, #adbar')) && !(e.matches('a[href]') && e.closest('p, li, h1, h2, h3') && !e.closest('.nav, .legal'))); };
      const trifft = (e, x, y) => { const t = document.elementFromPoint(x, y); return !!t && t.closest(ZIEL) === e; };
      // Gezeichnete Fläche, soweit sie in ihrem scrollenden Bereich und auf dem Bildschirm liegt
      const gezeichnet = e => { let { left, right, top, bottom } = e.getBoundingClientRect(); for (let p = e.parentElement; p && p !== document.body; p = p.parentElement) if (/auto|scroll/.test(getComputedStyle(p).overflowX)) { const q = p.getBoundingClientRect(); left = Math.max(left, q.left); right = Math.min(right, q.right); } return { left: Math.max(left, 0), right: Math.min(right, innerWidth), top: Math.max(top, 0), bottom: Math.min(bottom, innerHeight) }; };
      const strecke = (e, x, y, dx, dy) => { let n = 0; while (n < 70 && trifft(e, x + dx * (n + 1), y + dy * (n + 1))) n++; return n; };
      window.mass12 = e => { e.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' }); const r = gezeichnet(e), x = (r.left + r.right) / 2, y = (r.top + r.bottom) / 2; if (!trifft(e, x, y)) return [0, 0]; return [strecke(e, x, y, -1, 0) + strecke(e, x, y, 1, 0) + 1, strecke(e, x, y, 0, -1) + strecke(e, x, y, 0, 1) + 1]; };
      // Stellen auf dem gezeichneten Knopf, die etwas anderes auslösen. Außerhalb der runden Ecken ist nichts gezeichnet.
      const daneben = e => { const r = gezeichnet(e), b = r.right - r.left, h = r.bottom - r.top, s = getComputedStyle(e).borderTopLeftRadius, k = Math.min(b / 2, h / 2, s.endsWith('%') ? 1e4 : parseFloat(s) || 0), f = [], sx = Math.max(5, b / 14), sy = Math.max(5, h / 9);
        for (let y = r.top + 1; y < r.bottom - 1; y += sy) for (let x = r.left + 1; x < r.right - 1; x += sx) { const cx = Math.max(r.left + k - x, x - (r.right - k), 0), cy = Math.max(r.top + k - y, y - (r.bottom - k), 0); if (Math.hypot(cx, cy) > k - 1 && cx && cy) continue; if (!trifft(e, x, y)) { const t = document.elementFromPoint(x, y), z = t && t.closest(ZIEL); f.push(z ? wer12(z) : 'nichts'); } }
        return f; };
      window.klein12 = (schmal = 44) => { document.querySelectorAll('.toast').forEach(t => t.remove()); const f = [], sy = scrollY, sh = document.querySelector('#layer .sh'), st = sh && sh.scrollTop; ziele12().forEach(e => { const [b, h] = mass12(e), min = e.closest('.ex') && e.matches('button') ? schmal : 44; if (b < min || h < 44) f.push(`${wer12(e)} ist ${b} x ${h} px`); const d = daneben(e); if (d.length) f.push(`auf ${wer12(e)} löst ein Tipp ${d[0]} aus`); }); scrollTo(0, sy); if (sh) sh.scrollTop = st; return f; };

      const farben = s => [...s.matchAll(/rgba?\(([^)]*)\)|color\(srgb ([^)]*)\)/g)].map(m => { const z = (m[1] || m[2]).split(/[\s,\/]+/).filter(Boolean).map(Number); return m[1] ? [z[0], z[1], z[2], z[3] ?? 1] : [z[0] * 255, z[1] * 255, z[2] * 255, z[3] ?? 1]; });
      const auf = (o, u) => [0, 1, 2].map(i => o[i] * o[3] + u[i] * (1 - o[3])).concat(1), hell = c => { const [r, g, b] = c.map(v => { v /= 255; return v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; }); return .2126 * r + .7152 * g + .0722 * b; };
      const verhaeltnis = (a, b) => { const x = hell(a), y = hell(b); return (Math.max(x, y) + .05) / (Math.min(x, y) + .05); };
      // Alle Farben, die unter einem Element liegen können: von außen nach innen gelegt, bei Verläufen jede Farbe des Verlaufs
      const lage = (g, s) => { let l = g; const c = farben(s.backgroundColor)[0]; if (c && c[3]) l = l.map(u => auf(c, u)); if (/gradient/.test(s.backgroundImage) && !/text/.test(s.webkitBackgroundClip + s.backgroundClip)) l = farben(s.backgroundImage).flatMap(v => l.map(u => auf(v, u))); return [...new Map(l.map(x => [x.map(Math.round).join(), x])).values()].slice(0, 40); };
      const unter = e => { const k = []; for (let p = e; p; p = p.parentElement) k.unshift(p); let g = [[255, 255, 255, 1]]; k.forEach(p => { g = lage(g, getComputedStyle(p)); if (p === document.body) { const v = getComputedStyle(p, '::before'); if (v.content !== 'none') g = lage(g, v); } }); return g; };
      const FREI = '.av, .lockc, .bl, .plock i, [disabled], script, style';  // Ausnahmen der Spezifikation: Anfangsbuchstaben, unscharfe Premium-Inhalte, gesperrte Knöpfe
      window.blass12 = () => { const f = new Set(), fenster = document.querySelector('#layer .ov, #layer .full');
        const pruef = (e, text, c, s) => { let d = 1, px = parseFloat(s.fontSize); for (let p = e; p; p = p.parentElement) d *= +getComputedStyle(p).opacity; const m = e.ownerSVGElement && e.getScreenCTM(); if (m) px *= m.a;
          const min = px >= 24 || (px >= 18.66 && +s.fontWeight >= 700) ? 3 : 4.5, v = Math.min(...unter(e).flatMap(u => c.map(o => verhaeltnis(auf([o[0], o[1], o[2], o[3] * d], u), u)))); if (v < min) f.add(`„${text.slice(0, 30)}“ (${(e.className.baseVal ?? e.className) || e.parentElement.className || e.localName}) hat ${rund(v)} statt ${min}`); };
        const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT), b = document.createRange();
        while (w.nextNode()) { const n = w.currentNode, e = n.parentElement, t = n.data.replace(/\s+/g, ' ').trim(); if (!t || e.closest(FREI) || (fenster && !e.closest('#layer, #adbar, .toast'))) continue; b.selectNodeContents(n); if (!b.getClientRects().length) continue; const s = getComputedStyle(e); if (s.visibility === 'hidden') continue;
          pruef(e, t, farben(e.ownerSVGElement ? s.fill : farben(s.webkitTextFillColor)[0][3] ? s.webkitTextFillColor : s.backgroundImage), s); }
        document.querySelectorAll('input, textarea').forEach(e => { if (!e.getClientRects().length || e.type === 'file' || (fenster && !e.closest('#layer'))) return; const s = getComputedStyle(e), p = getComputedStyle(e, '::placeholder'); if (e.placeholder) pruef(e, e.placeholder, farben(p.color).map(c => [c[0], c[1], c[2], c[3] * p.opacity]), s); pruef(e, 'Eingabe', farben(s.color), s); });
        return [...f]; };
    }"""
    offen11, rollt11, offen12 = [], set(), []
    def lesbar12(pg, wo):
        """AK-1 bis AK-3 und AK-6 an einer Ansicht: jede Tippfläche groß genug und eindeutig, jeder Text kräftig genug"""
        f = pg.evaluate('blass12()') + pg.evaluate('w => klein12(w)', 44 if pg.viewport_size['width'] >= 390 else 38)
        if f: offen12.append(wo); ok(False, f'WB-006, {wo}, {pg.viewport_size["width"]} px, {pg.evaluate("document.documentElement.dataset.theme || matchMedia(`(prefers-color-scheme: dark)`).matches")}: ' + ' | '.join(f[:4]) + (f' und {len(f) - 4} weitere' if len(f) > 4 else ''))
        return not f
    def neu10(stand=None, thema='dark', breite=390):
        pg = neu7(stand or '{}', thema); pg.set_viewport_size({'width': breite, 'height': 844}); pg.emulate_media(reduced_motion='reduce'); pg.evaluate(BAU10); pg.evaluate(BAU11); pg.evaluate(BAU12); return pg
    stationen = [0]
    def schau(pg, wo, muss=(), erlaubt=(), tun=None):
        """Eine Station: erst hingehen, dann muss jeder genannte Text dastehen und kein fremder Name außer den erlaubten"""
        if tun: pg.evaluate(tun)
        t = pg.evaluate('text10()'); ganz10 = ' '.join(t); stationen[0] += 1; rest = list(erlaubt); f = [f'„{m}“ fehlt' for m in muss if m not in ganz10]
        for x in t:
            if x in rest: rest.remove(x)  # jeder erlaubte Text zählt genau einmal
            elif FREMD.search(x): f.append(f'fremder Name in „{x[:80]}“')
        f += [f'„{x[:40]}“ fehlt' for x in rest] + [f'Fehler in der App: {x}' for x in pg.js[:1]]
        if f: ok(False, f'WB-005, {wo}: ' + ' | '.join(f[:4]))
        o = pg.evaluate('ohne11()'); rollt11.update(pg.evaluate('rollt11()'))
        if o: offen11.append(wo); ok(False, f'WB-008, Doppeltipp zoomt, {wo}: ' + ', '.join(o[:4]) + (f' und {len(o) - 4} weitere' if len(o) > 4 else ''))
        lesbar12(pg, wo); return not f
    def reihe(was, gut): ok(all(gut), f'{was}: {len(gut)} Ansichten' + ('' if all(gut) else f', {gut.count(False)} davon mit Fehler'))
    PARTIEN = [('Klassik', "{}"), ('Klassik · Einfarbig', "{ mode: 'einfarbig' }"), ('Klassik · Maximus', "{ mode: 'maximus' }"), ('Jubiläum', "{ edition: 'jubi' }"), ('Junior', "{ edition: 'junior' }"), ('Extrem', "{ edition: 'extreme' }")]
    ALLE = "PARTIEN.map((o, i) => partie(700 + i, o))"
    mit = lambda js: js.replace('PARTIEN', '[' + ', '.join(o for _, o in PARTIEN) + ']')

    # AK-1: Startseite in allen Zuständen, die Knöpfe sitzen wie in Version 1.3.3
    for thema in ['dark', 'light']:
        gut = []
        for wo, stand in [('leer', None), ('mit beendeten Spielen', mit(f'{{ history: {ALLE} }}')), ('mit laufendem Spiel', '{ game: partie(1, { laeuft: true }) }'), ('mit Premium', '{ premiumTest: true, game: partie(1, { laeuft: true }) }'),
                          ('mit unterbrochenem Spiel', mit("{ paused: PARTIEN.map((o, i) => partie(720 + i, { ...o, laeuft: true })) }"))]:
            pg = neu10(stand, thema); heim(pg); gut.append(schau(pg, f'Startseite {wo}, {thema}', ['Stichblock', 'Letzte Spiele'], [ZEILE]))
            gleich([pg.locator('#app .h1 + .lead').inner_text(), pg.locator('#app .top').inner_text().strip(), pg.locator('#app .title').count()], [ZEILE, '', 0], f'AK-1: „{ZEILE}“ steht unter „Stichblock“, die Kopfzeile hat keinen Titel und keine leere Überschrift, {wo}, {thema}')
            gleich(pg.evaluate("['settings', 'rules'].map(a => { const r = document.querySelector(`#app .top [data-act=${a}]`).getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; })"), [[18, 14, 44, 44], [328, 14, 44, 44]], f'AK-1: Einstellungen und Regeln sitzen an derselben Stelle, {wo}, {thema}')
            if stand is None: ok('Klassik, Jubiläum, Junior oder Extrem' in pg.evaluate('text10()'), f'Karte „Neue Partie“ nennt die neuen Namen, {thema}')
            bild7(pg, f'wb005_{thema}_start_{wo.replace(" ", "_")}'); pg.context.close()
        reihe(f'AK-5: Startseite ohne fremde Namen, {thema}', gut)
    pg = neu10('{ game: partie(1, { laeuft: true }) }'); gut = []
    for wo, js in [('Android', "window.canHintInstall = () => true"), ('iPhone', "Object.defineProperty(navigator, 'userAgent', { value: 'iPhone', configurable: true })"), ('mit Knopf', "installPrompt = { prompt() {}, userChoice: Promise.resolve({}) }")]:
        pg.evaluate('() => { ' + js + "; seite10('home'); }"); gut.append(schau(pg, f'Startseite, Hinweis zum Installieren, {wo}', ['Als App installieren'], [ZEILE]))
    reihe('AK-5: Hinweis zum Installieren', gut); pg.context.close()

    # AK-2: Einrichten, Namen und Untertitel in ganzer Länge
    KARTEN = [['Klassik', 'Grundspiel mit 60 Karten, auch Deluxe'], ['Jubiläum', '20, 25 und 30 Jahre mit Sonderkarten'], ['Junior', 'Ab 8 Jahren, ein Punkt je Stich'], ['Extrem', 'Siegel, Schwarzmagier und Strafpunkte']]
    for breite in [390, 320]:
        for thema in ['dark', 'light']:
            pg = neu10(None, thema, breite); tipp(pg, 'newgame'); was = f'{breite} px, {thema}'
            gleich(pg.evaluate("[...document.querySelectorAll('.ed')].map(e => [e.querySelector('.n').textContent, e.querySelector('.d').textContent])"), KARTEN, f'AK-2: Ausgaben und Untertitel, {was}')
            f = pg.evaluate("""() => { const f = [], b = document.createRange();
              document.querySelectorAll('.ed .n, .ed .d').forEach(e => { b.selectNodeContents(e); const k = e.closest('.ed').getBoundingClientRect(), s = getComputedStyle(e);
                for (const r of b.getClientRects()) { if (r.left < k.left + 8 || r.right > k.right - 8 || r.top < k.top || r.bottom > k.bottom - 8) f.push(e.textContent + ' ragt heraus');
                  const t = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); if (!t || !e.contains(t)) f.push(e.textContent + ' ist verdeckt'); }
                if (e.scrollWidth > e.clientWidth || s.textOverflow === 'ellipsis') f.push(e.textContent + ' ist abgeschnitten'); });
              if (document.documentElement.scrollWidth > innerWidth) f.push('Seite zu breit'); return f; }""")
            ok(not f, f'AK-2: jeder Name und Untertitel ganz lesbar, {was}' + (': ' + ', '.join(f[:3]) if f else '')); bild7(pg, f'wb005_{thema}_einrichten_{breite}'); pg.context.close()
    pg = neu10(); gut = []
    for ed in ['classic', 'jubi', 'junior', 'extreme']:
        for n in [2, 3, 5, 7, 10, 11]:
            for mode in ['standard', 'einfarbig', 'maximus'] if ed == 'classic' else ['standard']:
                for bid in ['open', 'hidden', 'secret'] if ed in ('classic', 'jubi') else ['open']:
                    muss = ['Spielversion', 'Klassik', 'Junior', 'Extrem']
                    if n in (7, 10) and ed in ('classic', 'jubi'): muss.append(f'Das Spiel ist eigentlich für 3 bis 6 Spieler gedacht. Gespielt wird, bis alle 60 Karten verteilt sind: {60 // n} Runden.')
                    if ed == 'classic': muss += ['Spielmodus', 'Einfarbig', 'Maximus']
                    if n == 11: muss.append({'classic': 'Klassik', 'jubi': 'Jubiläum', 'junior': 'Junior', 'extreme': 'Extrem'}[ed] + ' geht mit höchstens')
                    pg.evaluate("([ed, n, mode, bid]) => { store.setup = { ...defaultSetup(), edition: ed, mode, bidMode: bid, players: Array.from({ length: n }, (_, i) => ({ name: '', color: COLORS[i % 10] })) }; seite10('setup'); }", [ed, n, mode, bid])
                    gut.append(schau(pg, f'Einrichten {ed}, {mode}, {bid}, {n} Spieler', muss))
    reihe('AK-4 und AK-5: Einrichten in jeder Ausgabe und Variante', gut)
    pg.evaluate("() => { store.setup = { ...defaultSetup(), players: Array.from({ length: 7 }, (_, i) => ({ name: '', color: COLORS[i] })) }; seite10('setup'); [...document.querySelectorAll('#app .hint')].find(e => e.textContent.startsWith('Das Spiel ist')).scrollIntoView({ block: 'center' }); }"); bild7(pg, 'wb005_dark_einrichten_7_spieler'); pg.context.close()

    # AK-3 bis AK-5: jede Ausgabe von der Runde bis zur Siegerseite, mit und ohne Premium
    for premium in [False, True]:
        pg = neu10(f'{{ premiumTest: {str(premium).lower()} }}', 'light' if premium else 'dark'); art = 'mit Premium' if premium else 'ohne Premium'
        for name, o in PARTIEN:
            gut = []; ext = 'extreme' in o; frei = 'jubi' in o or o == '{}'
            def st(wo, muss, tun): gut.append(schau(pg, f'{name}, {wo}, {art}', muss, (), f'() => {{ {tun}; }}'))
            def kopf10(wo): gleich(pg.locator('#app .title').inner_text(), name, f'AK-3: Kopfzeile {wo}, {art}')
            st('Vorhersage', ['Runde', name], f'spiel10({o})'); kopf10('der Runde')
            if not ext: st('Stiche', ['Stiche verteilt'], f"spiel10({o}, 'tricks')")
            if ext: st('Zahlenauswahl', ['Farbige Siegel wählen'], "fenster10({ type: 'pad', ctx: 'live', r: 1, i: 0, f: 'c' })")
            else: st('Zahlenauswahl', ['Gewonnene Stiche wählen'], "fenster10({ type: 'pad', ctx: 'live', r: 1, i: 0, f: 'tricks' })")
            if frei:
                for bid in ['hidden', 'secret']:
                    st(f'Vorhersage {bid}', ['Tippen'], f"spiel10({{ ...{o}, bid: '{bid}' }})"); st(f'Handy weitergeben {bid}', ['Handy an'], "fenster10({ type: 'pass', i: 0, stage: 'hand' })"); st(f'Tipp {bid}', ['dein Tipp'], "fenster10({ type: 'pass', i: 0, stage: 'pick' })")
                    st(f'Stiche {bid}', ['Stiche verteilt'], f"spiel10({{ ...{o}, bid: '{bid}' }}, 'tricks')")
                st('Plus/Minus Eins', ['nicht'], f'spiel10({{ ...{o}, pm: 1 }})')
                st('Trumpf wählen', ['Nur zur Anzeige, für die Wertung nicht nötig. Bei einem aufgedeckten Zauberer wählt der Geber.'], f"spiel10({o}); fenster10({{ type: 'trump' }})")
                if name == 'Klassik' and not premium: bild7(pg, 'wb005_dark_trumpf')
            if o == '{}': st('Hellsehen', ['Haltet eure Karte an die Stirn'], 'spiel10({ hell: 1 })')
            st('Menü', [f'{name} · 3 Spieler · Runde 2 von'], f"spiel10({o}); fenster10({{ type: 'menu' }})")
            st('Ergebnis der Runde', ['Runde 1 gewertet'], "fenster10({ type: 'result', r: 0 })"); st('Runde korrigieren', ['Welche Runde willst du ändern?'], "fenster10({ type: 'pickround' })")
            st('Runde bearbeiten', ['Runde 1 bearbeiten'], "fenster10({ type: 'edit', r: 0, draft: JSON.parse(JSON.stringify(store.game.rounds[0])) })")
            for tab, muss in [('rank', 'Rangliste'), ('block', 'Σ'), ('chart', 'Punkteverlauf')]:
                st(f'Tabelle {tab}', [muss] + ([] if premium or tab == 'rank' else ['Premium freischalten']) + (['Rundenblock'] if tab == 'block' and not premium else []), f"seite10('game', {{ tab: 'table', statTab: '{tab}' }})"); kopf10(f'der Tabelle {tab}')
                if tab == 'block' and name == 'Klassik': bild7(pg, f'wb005_tabelle_block_{"premium" if premium else "gesperrt"}')
            for i in range(3): st(f'Spielerdetails {i + 1}', [f'{name} · 1 Runde'], f"fenster10({{ type: 'player', i: {i} }})")
            pg.evaluate("seite10('home')"); gut.append(schau(pg, f'{name}, Startseite, {art}', ['Laufendes Spiel', name], [ZEILE]))
            pg.evaluate('finishGame()'); datum = pg.evaluate("new Date().toLocaleDateString('de-DE')"); gut.append(schau(pg, f'{name}, Siegerseite, {art}', ['Endstand', f'{name} · {datum}'])); st('Spielerdetails nach dem Ende', [f'{name} · 1 Runde'], "fenster10({ type: 'player', i: 0 })")
            pg.evaluate("seite10('home')"); gut.append(schau(pg, f'{name}, Letzte Spiele, {art}', [f'{name} · 3 Spieler · {datum}'], [ZEILE]))
            pg.evaluate(f"() => {{ store.paused = [partie(650, {{ ...{o}, laeuft: true }})]; seite10('home'); }}"); gut.append(schau(pg, f'{name}, Unterbrochen, {art}', ['Unterbrochen', f'{name} · Anna, Ben, Clara'], [ZEILE])); pg.evaluate('() => { store.paused = []; }')
            reihe(f'AK-3 und AK-5: {name}, {art}', gut)
        gut = []
        for wo, muss, fenster in [('Einstellungen', 'Rechtliches', 'settings'), ('Premium-Fenster', 'Rundenblock Jede Runde mit Ansage und Stichen nachlesen.', 'paywall'), ('Regeln', 'Regeln und Wertung', 'rules')]: gut.append(schau(pg, f'{wo}, {art}', [muss], [HINWEIS] if fenster == 'settings' else (), f"() => {{ seite10('setup'); fenster10({{ type: '{fenster}' }}); }}"))
        bild7(pg, f'wb005_regeln_{"light" if premium else "dark"}')
        for ed in ['classic', 'jubi', 'junior', 'extreme']:
            pg.evaluate("ed => { store.game = null; store.setup.edition = ed; fenster10({ type: 'rules' }); }", ed); gut.append(schau(pg, f'Regeln {ed}, {art}', ['Maximus:', 'Letzte Runde ohne Trumpf.']))
            erst = {'classic': 'Klassik', 'jubi': 'Jubiläumsedition', 'junior': 'Junior', 'extreme': 'Extrem'}[ed]; k = pg.locator('.rules h4').all_inner_texts()
            gleich([k[0], sorted(k)], [erst, ['Extrem', 'Jubiläumsedition', 'Junior', 'Klassik', 'Varianten']], f'AK-4: Überschriften der Regeln, {ed} zuerst, {art}')
        for wo, muss, tun in [('Feedback ohne Spiel', 'Was ist dir aufgefallen?', "fenster10({ type: 'feedback', withGame: true })"), ('Feedback mit Spiel', 'Spielstand anhängen', "spiel10({}); fenster10({ type: 'feedback', withGame: true })"), ('Text kopieren', 'Markiere den Text', "fenster10({ type: 'fbcopy', text: '' })")]: gut.append(schau(pg, f'{wo}, {art}', [muss], (), f'() => {{ {tun}; }}'))
        for act, titel, wo in [('discard', 'Spiel verwerfen?', 'menu'), ('finishnow', 'Jetzt beenden?', 'menu')]:
            pg.evaluate("w => { spiel10({}); fenster10({ type: w }); }", wo); tipp(pg, act); gut.append(schau(pg, f'Nachfrage „{titel}“, {art}', [titel]))
        pg.evaluate("() => { store.game = null; store.history = [partie(1)]; store.paused = [partie(2, { laeuft: true })]; seite10('home'); }")
        for act, titel in [('delpaused', 'Spiel löschen?'), ('clearhist', 'Verlauf leeren?')]: tipp(pg, act); gut.append(schau(pg, f'Nachfrage „{titel}“, {art}', [titel], [ZEILE])); pg.evaluate("zu10()")
        reihe(f'AK-4 und AK-5: übrige Fenster, {art}', gut)
        if not premium: pg.evaluate("() => { store.game = null; seite10('home'); fenster10({ type: 'paywall' }); }"); bild7(pg, 'wb005_dark_premium')
        pg.context.close()
    # Netz unter dem Rundgang: der Quelltext, auch für Texte, die nur in der Store-Hülle oder als Meldung erscheinen. Klein geschriebene Kennungen wie wizard-block-v1 bleiben.
    code, stelle10, treffer = seite.replace(ZEILE, '', 1).replace(HINWEIS, '', 1), 'Anfang der Datei', []
    for z in code.split('\n'):
        m = re.match(r'(?:async )?(?:function|const|let) (\w+)', z); stelle10 = m.group(1) if m else stelle10
        treffer += [f'{stelle10}: „{x}“' for x in re.findall(r'Wizard|WIZARD|Block der Wahrheit|Schwarze Auge|\bExtreme\b|Catan', z)]
    ok(not treffer, 'AK-10: keine fremden Namen im Quelltext der App' + (', sondern in ' + ', '.join(treffer[:5]) if treffer else '')); ok(stationen[0] > 350, f'Der Rundgang hat {stationen[0]} Ansichten geprüft')

    # Lange Namen passen: Bogen der Startseite, Kopfzeilen und Listen bei 390 und 320 px
    for breite in [390, 320]:
        pg = neu10(mit("{ game: partie(1, { mode: 'einfarbig', laeuft: true, namen: ['Anna', 'Ben', 'Clara', 'Dora'] }), history: PARTIEN.map((o, i) => partie(700 + i, { ...o, namen: ['Maximiliane-Sofi', 'Ben', 'Clara'] })), paused: PARTIEN.map((o, i) => partie(720 + i, { ...o, laeuft: true })) }"), 'light', breite); f = []
        for wo, tun in [('Startseite', "seite10('home')"), ('Runde', "seite10('game', { tab: 'round' })"), ('Menü', "fenster10({ type: 'menu' })"), ('Spielerdetails', "fenster10({ type: 'player', i: 0 })"), ('Siegerseite', "() => { zu10(); ui.view = store.history[1]; ui.screen = 'end'; render(); }")]:
            pg.evaluate(tun); pg.wait_for_timeout(60)
            f += [f'{wo}: {x}' for x in pg.evaluate("""() => { const f = document.documentElement.scrollWidth > innerWidth ? ['Seite zu breit'] : [];
              document.querySelectorAll('.title, .sh p.s, .lst .s').forEach(e => { const b = document.createRange(); b.selectNodeContents(e); for (const r of b.getClientRects()) if (r.right > innerWidth && !e.closest('.itm')) f.push(e.textContent + ' ragt heraus'); });
              document.querySelectorAll('.top').forEach(e => { if (e.getBoundingClientRect().height > 50) f.push('Kopfzeile bricht um'); });
              const g = document.querySelector('#app .gauge:not(.sm) svg'); if (g) { const k = g.querySelectorAll('text'), h = [...k].map(t => t.getBoundingClientRect()), s = [...g.querySelectorAll('.sg')].map(t => t.getBoundingClientRect());
                h.forEach((r, i) => { if (s.some(x => x.left < r.right && x.right > r.left && x.top < r.bottom && x.bottom > r.top)) f.push('„' + k[i].textContent + '“ stößt an den Bogen'); }); }
              return f; }""")]
            bild7(pg, f'wb005_lang_{breite}_{wo.lower().replace("ü", "ue")}')
        ok(not f and not pg.js, f'AK-3: Namen mit Modus passen, {breite} px' + (': ' + ' | '.join((f + pg.js)[:4]) if f or pg.js else '')); pg.context.close()

    # Spieler, die selbst so heißen, behalten ihren Namen
    eigen = "['Wizard', 'Block der Wahrhe', 'Extreme']"; pg = neu10(f"{{ history: [partie(1, {{ namen: {eigen} }})], game: partie(2, {{ laeuft: true, namen: {eigen} }}), paused: [partie(3, {{ laeuft: true, namen: {eigen} }})] }}")
    n = {}
    for wo, tun in [('Runde', "seite10('game', { tab: 'round' })"), ('Tabelle', "seite10('game', { tab: 'table', statTab: 'rank' })"), ('Startseite', "seite10('home')"), ('Siegerseite', "() => { zu10(); ui.view = store.history[0]; ui.screen = 'end'; render(); }")]: pg.evaluate(tun); t = ' '.join(pg.evaluate('text10()')); n[wo] = [x in t for x in ['Wizard', 'Block der Wahrhe', 'Extreme']]
    gleich(n, {k: [True] * 3 for k in n}, 'Spielernamen bleiben, wie sie eingegeben sind'); pg.context.close()

    # AK-6: Rechtstexte, Hilfe und Manifest
    FUSS = 'Stichblock ist eine inoffizielle Fan-App. Wizard ist eine Marke ihres jeweiligen Inhabers. Stichblock steht in keiner Verbindung zu AMIGO Spiel + Freizeit GmbH oder anderen Spieleverlagen.'
    for f, erlaubt, muss in [('datenschutz.html', [FUSS], []), ('impressum.html', [FUSS], []),
                             ('nutzungsbedingungen.html', [FUSS, 'Stichblock ist ein digitaler Punkteblock für Stichspiele wie Wizard.', 'Wizard und die Namen der Spielversionen sind Marken ihrer jeweiligen Inhaber und werden nur beschreibend verwendet.'], ['schaltet den Rundenblock, den Punkteverlauf und die Trefferwerte frei']),
                             ('support.html', [FUSS, 'Stichblock ist eine inoffizielle Fan-App und steht in keiner Verbindung zu AMIGO oder anderen Spieleverlagen.'], ['Stichblock, der Punkteblock für Stichspiele', 'Klassik (auch Deluxe), Jubiläum mit Bombe und Wolke, Junior und Extrem. Dazu die Varianten Plus/Minus Eins, Verdeckter Tipp, Geheime Vorhersage, Hellsehen, Einfarbig und Maximus.', 'der Rundenblock mit allen Runden'])]:
        pg = b.new_page(); pg.goto(URL + f); t = re.sub(r'\s+', ' ', pg.title() + ' ' + pg.inner_text('body')); m = [f'„{x[:50]}“ fehlt' for x in erlaubt + muss if x not in t]
        for x in erlaubt: t = t.replace(x, '', 1)
        m += [f'fremder Name in „…{t[max(0, x.start() - 30):x.end() + 20]}…“' for x in FREMD.finditer(t)]; ok(not m, f'AK-6: {f}' + (': ' + ' | '.join(m[:3]) if m else ' nennt fremde Namen nur an erlaubten Stellen')); pg.close()
    m = json.loads((ROOT / 'manifest.webmanifest').read_text()); gleich([m['name'], m['short_name'], m['description']], ['Stichblock', 'Stichblock', 'Punkteblock für Stichspiele, mit allen Versionen und Varianten.'], 'Manifest: Name bleibt, Beschreibung ist neutral')

    # AK-7: Stand der Version 1.3.3 mit Spielen aller Ausgaben, Einstellungen und Namen. AK-8: Sicherung und Spielcode daraus
    ALT = mit("{ history: PARTIEN.map((o, i) => partie(700 + i, o)), paused: PARTIEN.map((o, i) => partie(720 + i, { ...o, laeuft: true })), game: partie(740, { mode: 'maximus', laeuft: true }), lastNames: ['Anna', 'Ben'], premiumTest: true, hintOff: true, lastBackup: 1700000000000, setup: { ...defaultSetup(), edition: 'extreme' } }")
    pg = neu10(ALT, 'light'); vorher = pg.evaluate("localStorage.getItem('wizard-block-v1')"); lade(pg); pg.evaluate(BAU10)
    ok(len(vorher) > 5000 and pg.evaluate("localStorage.getItem('wizard-block-v1')") == vorher and pg.evaluate('JSON.stringify(store)') == vorher, 'AK-7: Spiele, Punkte und Einstellungen sind nach dem Laden Zeichen für Zeichen gleich'); ok(not pg.js and not pg.locator('.toast').count(), 'AK-7: ohne Meldung und Fehler')
    namen = [n for n, _ in PARTIEN]; heim(pg); punkte10 = pg.evaluate('store.history.map(g => num(ranking(g)[0].score))')
    gleich(pg.evaluate("[...document.querySelectorAll('[data-act=\"viewhist\"]')].map(e => [e.querySelector('.s').textContent.split(' · 3 Spieler')[0], e.querySelector('.r').textContent])"), [[a, x] for a, x in zip(namen, punkte10)], 'AK-7: alte beendete Spiele tragen die neuen Namen, die Punkte stimmen')
    gleich(pg.evaluate("[...document.querySelectorAll('[data-act=\"resumepaused\"] .s')].map(e => e.textContent)"), [f'{n} · Anna, Ben, Clara' for n in namen], 'AK-7: alte unterbrochene Spiele auch')
    SICHER = "JSON.stringify({ app: 'wizard-block', format: 1, exported: '2026-12-25T10:00:00.000Z', version: '1.3.3', history: store.history, paused: store.paused, game: store.game, lastNames: store.lastNames }, null, 1)"
    datei, code10 = pg.evaluate(SICHER), pg.evaluate('encodeGame(store.game)'); alt_h = pg.evaluate('JSON.stringify(store.history)'); pg.context.close()
    pg = neu10(); gleich(spiele_ein(pg, json.dumps(datei)), '13 Spiele wiederhergestellt', 'AK-8: Sicherung aus Version 1.3.3 wird übernommen'); gleich(sorted(pg.evaluate('[...store.paused, store.game].map(g => g.id)')), [f'p{k}' for k in [*range(720, 726), 740]], 'AK-8: die unterbrochenen und das laufende Spiel sind da')
    gleich(sorted(pg.evaluate('store.history'), key=lambda g: g['id']), sorted(json.loads(alt_h), key=lambda g: g['id']), 'AK-8: Punkte und Runden sind unverändert'); pg.context.close()
    pg = neu10(); gleich(spiele_ein(pg, json.dumps('Feedback zu Stichblock\n\nSpiel: Wizard, Runde 3 von 5, 3 Spieler\n\nDiagnosecode:\n' + code10)), '1 Spiel wiederhergestellt', 'AK-8: Spielcode aus Version 1.3.3 wird übernommen')
    vorher = pg.evaluate("localStorage.getItem('wizard-block-v1')"); gleich(spiele_ein(pg, "'{\"app\":\"andere-app\",\"history\":[]}'"), 'Keine Stichblock-Sicherung', 'AK-8: fremde Datei wird abgelehnt'); ok(pg.evaluate("localStorage.getItem('wizard-block-v1')") == vorher, 'AK-8: dabei ändert sich nichts'); bild7(pg, 'wb005_dark_falsche_datei'); pg.context.close()

    # AK-9: Feedback nennt die Ausgabe mit dem neuen Namen
    pg = neu10(); f = []
    pg.evaluate("() => Object.defineProperty(navigator, 'share', { value: async d => { window.geteilt = d.text; }, configurable: true })")
    for name, o in PARTIEN:
        pg.evaluate(f"() => {{ window.geteilt = ''; spiel10({o}); fenster10({{ type: 'feedback', withGame: false }}); }}"); tipp(pg, 'fbsend'); t = pg.evaluate('geteilt')
        if f'Spiel: {name}, Runde 2 von' not in t or FREMD.search(t): f.append(f'{name}: „{t[-60:]}“')
    ok(not f, 'AK-9: Feedback nennt jede Ausgabe mit dem neuen Namen' + (': ' + ' | '.join(f[:3]) if f else '')); pg.context.close()

    # 11. Schnelles Tippen zoomt die Seite nicht (WB-008)
    # Den Zoom beim Doppeltipp macht nur Safari, Chromium stellt ihn nicht nach. Geprüft wird deshalb die Regel, die ihn abschaltet, und dass Tippen, Wischen und Zoomen mit zwei Fingern bleiben.
    ok(not offen11, f'AK-2 und AK-3: Regel gegen den Zoom beim Doppeltipp wirkt in allen {stationen[0]} Ansichten des Rundgangs' + (f', in {len(offen11)} nicht' if offen11 else ''))
    ok({'sh', 'tbls', 'textarea'} <= rollt11, f'AK-3: darunter Fenster, breite Tabelle und Textfeld ({", ".join(sorted(rollt11))})')
    ohne = lambda text, wo=None: re.sub(r'([^{}]*)\{touch-action:manipulation\}', lambda m: '' if wo is None else ','.join(x for x in m[1].split(',') if x.strip() != wo) + '{touch-action:manipulation}', text)
    def neu11(breite=390, hoehe=844, thema='dark', premium=False, html=None):
        """Handy mit BAU8, BAU10 und BAU11, auf Wunsch mit einer geänderten Fassung der App"""
        if html is not None: ersatz['/'] = (200, html.encode())
        pg = neu8(breite, hoehe, premium, thema); pg.evaluate(BAU10); pg.evaluate(BAU11); pg.evaluate(BAU12); ersatz.clear(); return pg
    LAGE = "() => { const s = document.querySelector('#layer .sh'), v = visualViewport; return [v.scale, v.offsetLeft, v.offsetTop, scrollX, scrollY, s ? s.scrollTop : null]; }"
    def mitte11(pg, wo):
        """Mitte eines Bedienelements, vorher in den sichtbaren Bereich geholt"""
        return pg.evaluate("s => { const e = document.querySelector(s); e.scrollIntoView({ block: 'center', behavior: 'instant' }); const r = e.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }", wo)
    def schnell(pg, punkte11, pause):
        for x, y in punkte11: pg.touchscreen.tap(x, y); pg.wait_for_timeout(pause)
        pg.wait_for_timeout(120)
    zeigt = lambda pg, w: pg.evaluate("s => document.querySelector(s).textContent", '.val' + akt('pad', **w))

    # AK-1: fünfmal Plus, dreimal Minus, überall, wo gezählt wird
    BEARBEITEN = "fenster10({ type: 'edit', r: store.game.current - 1, draft: JSON.parse(JSON.stringify(store.game.rounds[store.game.current - 1])) })"
    for breite, thema in [(390, 'dark'), (320, 'light')]:
        pg = neu11(breite, 844, thema)
        for was, o, feld, ctx in [('Vorhersage, 3 Spieler', {'n': 3, 'runden': 9}, 'bids', 'live'), ('Stiche, 3 Spieler', {'n': 3, 'runden': 9, 'phase': 'tricks'}, 'tricks', 'live'), ('Vorhersage, 10 Spieler', {'n': 10, 'runden': 5}, 'bids', 'live'), ('Stiche, 10 Spieler', {'n': 10, 'runden': 5, 'phase': 'tricks'}, 'tricks', 'live'),
                                  ('farbige Siegel', {'ed': 'extreme', 'runden': 2}, 'c', 'live'), ('schwarze Siegel', {'ed': 'extreme', 'runden': 2}, 'b', 'live'), ('weiße Siegel, 5 Spieler', {'ed': 'extreme', 'n': 5, 'runden': 2}, 'w', 'live'),
                                  ('Vorhersage beim Bearbeiten', {'runden': 9}, 'bids', 'edit'), ('Stiche beim Bearbeiten', {'runden': 9}, 'tricks', 'edit'), ('Siegel beim Bearbeiten', {'ed': 'extreme', 'n': 5, 'runden': 2}, 'c', 'edit')]:
            f = []; n = o.get('n', 3)
            for i, pause in [(0, 60), (1, 120), (n - 1, 200)]:
                pg.evaluate("([o, i, feld, ctx]) => { zu10(); spiel8(o); const g = store.game, rd = g.rounds[ctx === 'edit' ? g.current - 1 : g.current]; (rd[feld] || rd.ex[feld])[i] = 0; render(); }", [o, i, feld, ctx])
                if ctx == 'edit': pg.evaluate(BEARBEITEN)
                w = dict(ctx=ctx, i=i, f=feld); plus = mitte11(pg, akt('inc', **w)); minus = mitte11(pg, akt('dec', **w)); vorher = pg.evaluate(LAGE); ist = [zeigt(pg, w)]
                schnell(pg, [plus] * 5, pause); ist.append(zeigt(pg, w)); schnell(pg, [minus] * 3, pause); ist.append(zeigt(pg, w))
                if ist != ['0', '5', '2']: f.append(f'Spieler {i + 1}, Pause {pause} ms: {ist} statt 0, 5, 2')
                if pg.evaluate(LAGE) != vorher: f.append(f'Spieler {i + 1}: Zoom oder Scrollposition ändert sich ({vorher} zu {pg.evaluate(LAGE)})')
            ok(not f and not pg.js, f'AK-1: fünfmal schnell Plus, dreimal Minus zählt jeden Tipp, {was}, {breite} px, {thema}' + (': ' + ' | '.join((f + pg.js)[:3]) if f or pg.js else ''))
        pg.context.close()
    pg = neu11(); feld0 = dict(ctx='live', i=0, f='bids')
    # Der Geber: 10 Karten, die anderen sagen zusammen 7 an, also darf er nicht 3 sagen
    pg.evaluate("() => { spiel8({ n: 3, runden: 9, pm: 1 }); const g = store.game, k = dealerOf(g, g.current); g.rounds[g.current].bids = [0, 1, 2].map(i => i === k ? 0 : i === (k + 1) % 3 ? 7 : 0); render(); }")
    w = dict(ctx='live', i=pg.evaluate('dealerOf(store.game, store.game.current)'), f='bids'); plus, minus = mitte11(pg, akt('inc', **w)), mitte11(pg, akt('dec', **w)); ist = []
    for _ in range(3): schnell(pg, [plus], 60); ist.append(zeigt(pg, w))
    schnell(pg, [plus] * 2, 60); ist.append(zeigt(pg, w)); schnell(pg, [minus] * 3, 60); ist.append(zeigt(pg, w)); gleich(ist, ['1', '2', '4', '6', '2'], 'AK-1: der Geber überspringt mit Plus/Minus Eins weiter die verbotene 3')
    # Randfälle: noch leer, an den Grenzen, abwechselnd, knapp daneben, auf Namen und Punkte, freie Fläche
    for act, soll in [('inc', ['·', '0', '2']), ('dec', ['·', '0', '0'])]:
        pg.evaluate("() => { spiel8({ n: 3, runden: 9 }); store.game.rounds[9].bids[0] = null; render(); }"); m = mitte11(pg, akt(act, **feld0)); ist = [zeigt(pg, feld0)]; schnell(pg, [m], 60); ist.append(zeigt(pg, feld0)); schnell(pg, [m] * 2, 60); ist.append(zeigt(pg, feld0)); gleich(ist, soll, f'Noch leere Zahl: der erste Tipp auf {"Plus" if act == "inc" else "Minus"} setzt 0')
    pg.evaluate("() => { spiel8({ n: 3, runden: 9 }); store.game.rounds[9].bids = [10, 0, 0]; render(); }"); zweiter = {**feld0, 'i': 1}
    a, z, x, plus = (pg.locator('#app ' + akt(*w[:1], **w[1])).evaluate("e => { const r = e.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }") for w in [('dec', feld0), ('inc', zweiter), ('dec', zweiter), ('inc', feld0)]); lage = pg.evaluate(LAGE)
    schnell(pg, [plus] * 5, 60); schnell(pg, [x] * 5, 60); gleich([pg.evaluate('store.game.rounds[9].bids'), pg.evaluate(LAGE)], [[10, 0, 0], lage], 'An der Obergrenze und bei 0 ändert schnelles Tippen nichts')
    schnell(pg, [a, z] * 4, 60); gleich([pg.evaluate('store.game.rounds[9].bids'), pg.evaluate(LAGE)], [[6, 4, 0], lage], 'Schnell abwechselnd bei zwei Spielern zählt jeder Tipp')
    stand = pg.evaluate('JSON.stringify(store)'); orte = pg.evaluate("""() => { const p = document.querySelector('#app .pl'), r = p.getBoundingClientRect(), m = e => { const q = e.getBoundingClientRect(); return [q.left + q.width / 2, q.top + q.height / 2]; };
      return [m(p.querySelector('.nm b')), m(p.querySelector('.nm > span > span:last-child')), [r.left + 3, r.top + 3], [6, r.top + r.height / 2], [innerWidth - 5, r.bottom + 4], (q => [q.left - 7, q.top + q.height / 2])(p.querySelector('.stp').getBoundingClientRect())].filter(([x, y]) => !document.elementFromPoint(x, y).closest('[data-act]')); }""")
    ok(len(orte) == 6, 'Sechs Stellen neben den Knöpfen sind frei')
    for m in orte[:5]: schnell(pg, [m] * 3, 60)
    gleich([pg.evaluate('JSON.stringify(store)') == stand, pg.evaluate('ui.sheet'), pg.evaluate(LAGE)], [True, None, lage], 'Schnell auf Namen, Punkte und freie Fläche getippt: nichts ändert sich'); schnell(pg, [orte[5]] * 3, 60)
    gleich([pg.evaluate('store.game.rounds[9].bids') in ([6, 4, 0], [6, 1, 0]), pg.evaluate(LAGE)], [True, lage], 'Knapp neben Minus: der Browser zählt alle drei Tipps oder keinen'); ok(not pg.js, 'Schnelles Tippen: keine Fehler' + ': '.join([''] + pg.js[:2])); pg.context.close()

    # AK-4 bis AK-6: Wischen, Zahlenauswahl und Zoomen mit zwei Fingern, verglichen mit derselben App ohne die Regel
    LANG = "Object.assign(store, { premiumTest: true }); spiel8({ n: 10, runden: 5 })"
    def finger(pg, spuren):
        """Ein oder zwei Finger ziehen: je Finger Anfang und Weg. Zum Schluss kurz halten, damit nichts nachrollt"""
        k = pg.context.new_cdp_session(pg); sende = lambda art, t: k.send('Input.dispatchTouchEvent', {'type': art, 'touchPoints': [{'x': x + dx * t, 'y': y + dy * t, 'id': i} for i, (x, y, dx, dy) in enumerate(spuren)] if art != 'touchEnd' else []})
        sende('touchStart', 0)
        for t in [*range(1, 11), 10, 10, 10, 10, 10, 10]: sende('touchMove', t / 10); pg.wait_for_timeout(16)
        sende('touchEnd', 1); pg.wait_for_timeout(150)
    def wische(pg, tun, wo, lies, dx=0, dy=0):
        """Mit einem Finger wischen, gibt zurück, wie weit gescrollt wurde"""
        pg.evaluate(f'() => {{ zu10(); {tun}; }}'); pg.wait_for_timeout(100); m = pg.evaluate("s => { const r = document.querySelector(s).getBoundingClientRect(); return [r.left + r.width / 2, (Math.max(r.top, 0) + Math.min(r.bottom, innerHeight - 140)) / 2]; }", wo); vorher = pg.evaluate(lies)
        finger(pg, [(*m, dx, dy)]); return round(pg.evaluate(lies) - vorher)
    def verhalten(pg):
        g = {'Seite': wische(pg, LANG, '#app .pl', 'scrollY', dy=-200), 'Fenster': wische(pg, LANG + "; fenster10({ type: 'rules' })", '#layer .sh', "document.querySelector('#layer .sh').scrollTop", dy=-200)}
        block = LANG + "; seite10('game', { tab: 'table', statTab: 'block' })"; g['Tabelle seitwärts'] = wische(pg, block, '.tbls', "document.querySelector('.tbls').scrollLeft", dx=-150); g['Seite über der Tabelle'] = wische(pg, block.replace('n: 10, runden: 5', 'n: 3, runden: 19'), '.tbls', 'scrollY', dy=-100)
        pg.evaluate("() => { zu10(); spiel8({ n: 3, runden: 9 }); }"); val = '.val' + akt('pad', **feld0)
        schnell(pg, [mitte11(pg, val)], 60); auf = pg.evaluate("[ui.sheet && ui.sheet.type, document.querySelectorAll('#layer [data-act=padset]').length]"); schnell(pg, [mitte11(pg, '#layer ' + akt('padset', v=7))], 400); g['Auswahl'] = [*auf, zeigt(pg, feld0), pg.evaluate('ui.sheet')]
        for pause in (60, 200): pg.evaluate("() => { zu10(); spiel8({ n: 3, runden: 9 }); }"); schnell(pg, [mitte11(pg, val)] * 2, pause); pg.wait_for_timeout(400); g[f'Zahl doppelt getippt, Pause {pause} ms'] = [pg.evaluate('ui.sheet && ui.sheet.type'), pg.evaluate('store.game.rounds[9].bids')]
        pg.evaluate("() => { zu10(); fenster10({ type: 'feedback', withGame: false }); }"); schnell(pg, [mitte11(pg, '#fbtext')], 60); pg.keyboard.type('Hallo Welt'); schnell(pg, [mitte11(pg, '#fbtext')] * 2, 60); g['Textfeld'] = pg.evaluate("[document.activeElement.id, document.querySelector('#fbtext').value]"); return g
    pg = neu11(); neu = verhalten(pg); ok(not pg.js, 'AK-4 und AK-5: keine Fehler' + ': '.join([''] + pg.js[:2])); pg.context.close(); pg = neu11(html=ohne(seite)); alt = verhalten(pg); pg.context.close()
    for k, mind in [('Seite', 150), ('Fenster', 150), ('Tabelle seitwärts', 40), ('Seite über der Tabelle', 40)]: ok(neu[k] >= mind and abs(neu[k] - alt[k]) <= 20, f'AK-4: mit einem Finger scrollt: {k} ({neu[k]} px, ohne die Regel {alt[k]} px)')
    gleich(neu['Auswahl'], ['pad', 11, '7', None], 'AK-5: ein Tipp auf die Zahl öffnet die Auswahl, die gewählte Zahl steht da')
    for k in neu:
        if 'doppelt' in k or k == 'Textfeld': gleich(neu[k], alt[k], f'AK-5: {k}: wie ohne die Regel')
    gleich(neu['Textfeld'], ['fbtext', 'Hallo Welt'], 'Textfeld: Cursor setzen und schreiben geht')
    gleich(re.findall(r'<meta name="viewport"[^>]*>', seite), ['<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover, user-scalable=no">'], 'AK-6: die Zeile viewport ist unverändert')
    ziehen11 = ''.join(re.findall(r'/\* ===== Reihenfolge ziehen \(WB-012\) =====.*?(?=/\* ===== Aktionen)', seite, re.S))  # was dort gilt, prüft Abschnitt 17
    m = re.findall(r'touchstart|touchmove|touchend|touchcancel|pointerdown|pointermove|gesturestart|gesturechange|dblclick|touchAction|touch-action:\s*(?!\s|manipulation)[^;}]*', seite.replace(ziehen11, '')); ok(bool(ziehen11) and not m, 'AK-6: außer dem Ziehen in Runde 1 (WB-012) fängt kein Code Berührungen ab, keine andere Regel sperrt' + (': ' + ', '.join(m[:4]) if m else ''))
    pg = neu11(html=seite.replace(', user-scalable=no', '')); weit = []  # Chromium beachtet user-scalable=no, Safari nicht. Ohne diese Angabe zeigt sich, ob die Regel selbst den Zoom mit zwei Fingern lässt
    for tun in [LANG, LANG + "; fenster10({ type: 'rules' })", LANG + "; seite10('game', { tab: 'table', statTab: 'block' })"]:
        pg.evaluate(f'() => {{ zu10(); {tun}; }}'); pg.wait_for_timeout(100); finger(pg, [(170, 400, -60, 0), (220, 400, 60, 0)]); weit.append(round(pg.evaluate('visualViewport.scale'), 1)); finger(pg, [(60, 400, 105, 0), (330, 400, -105, 0)])
    ok(all(x > 1.5 for x in weit), f'AK-6: mit zwei Fingern lässt sich zoomen, in der Runde, im Fenster und in der Tabelle ({weit})'); pg.context.close()

    # AK-8: Die Messung schlägt an, wenn die Regel ganz oder nur in einem scrollenden Bereich fehlt
    for was, wo, tun in [('ganz', None, LANG), ('nur im Fenster', '.sh', LANG + "; fenster10({ type: 'rules' })"), ('nur in der Tabelle', '.tbls', LANG + "; seite10('game', { tab: 'table', statTab: 'block' })"), ('nur im Textfeld', 'textarea', "fenster10({ type: 'feedback', withGame: false })")]:
        x = ohne(seite, wo); pg = neu11(html=x); pg.evaluate(f'() => {{ zu10(); {tun}; }}'); m = pg.evaluate('ohne11()'); ok(x != seite and m, f'AK-8: Fehlt die Regel {was}, fällt es auf ({len(m)} Stellen)'); pg.context.close()
    # 12. Tippflächen und Lesbarkeit (WB-006). Der Rundgang aus Abschnitt 10 hat schon jede Ansicht bei 390 px gemessen, hier kommen 320 px, beide Aussehen und die Randfälle dazu.
    STAT12 = [
        ('Startseite leer', "store.game = null; store.history = []; store.paused = []; seite10('home')"),
        ('Startseite mit Spielen', "store.game = partie(1, { laeuft: true }); store.history = [partie(2), partie(3, { edition: 'extreme' })]; store.paused = [partie(4, { laeuft: true }), partie(5, { laeuft: true, mode: 'einfarbig' })]; seite10('home')"),
        ('Startseite, neue Partie mit Verlauf', "store.game = null; store.paused = []; seite10('home')"),
        ('Startseite mit Hinweis zum Installieren', "window.canHintInstall = () => true; store.game = partie(1, { laeuft: true }); seite10('home')"),
        ('Startseite mit Knopf zum Installieren', "installPrompt = { prompt() {}, userChoice: Promise.resolve({}) }; seite10('home')"),
        *[(f'Einrichten {ed} {mode}, {n} Spieler', f"installPrompt = null; window.canHintInstall = () => false; store.game = null; store.history = [partie(2, {{ namen: ['Al', 'Maximiliane-Sofi', 'Jo'] }})]; store.setup = {{ ...defaultSetup(), edition: '{ed}', mode: '{mode}', players: Array.from({{ length: {n} }}, (_, i) => ({{ name: i % 2 ? 'Name ' + i : '', color: COLORS[i % 10] }})) }}; seite10('setup')")
          for ed, mode, n in [('classic', 'standard', 3), ('classic', 'einfarbig', 5), ('classic', 'maximus', 10), ('jubi', 'standard', 6), ('junior', 'standard', 2), ('extreme', 'standard', 3), ('extreme', 'standard', 5)]],
        *[(f'Runde {was}', f'spiel12({o})') for was, o in [
            ('Klassik, Vorhersage', '{}'), ('Klassik, Runde 1, noch offen', '{ runden: 0 }'), ('Extrem, Runde 1, noch offen', "{ ed: 'extreme', runden: 0 }"), ('Klassik, Vorhersage leer', '{ leer: 1 }'), ('Klassik, Stiche', "{ phase: 'tricks' }"), ('Plus/Minus Eins, verboten gewählt', '{ pm: 1, runden: 9, verboten: 1 }'), ('Plus/Minus Eins, andere Zahl', '{ pm: 1, runden: 9, namen: 1, viel: 1 }'),
            ('Minuspunkte', "{ phase: 'tricks', runden: 15, minus: 1, namen: 1 }"), ('10 Spieler, Vorhersage', '{ n: 10, runden: 5, viel: 1 }'), ('10 Spieler, Stiche', "{ n: 10, runden: 5, phase: 'tricks', viel: 1 }"), ('zu viele Stiche', "{ phase: 'tricks', runden: 3, viel: 1 }"), ('fester Trumpf', "{ mode: 'maximus' }"),
            ('Verdeckt', "{ bid: 'hidden' }"), ('Verdeckt, getippt', "{ bid: 'hidden', tipp: 1 }"), ('Geheim, Stiche', "{ bid: 'secret', phase: 'tricks' }"), ('Geheim, Hinweis unter dem Knopf', "{ bid: 'secret', pm: 1, runden: 9, verboten: 1, tipp: 2 }"), ('Hellsehen', '{ hell: 1 }'),
            ('Jubiläum, Vorhersage', "{ ed: 'jubi' }"), ('Jubiläum, Bombe und Wolke', "{ ed: 'jubi', phase: 'tricks', wolke: 1, runden: 11, n: 5 }"), ('Junior, Stiche', "{ ed: 'junior', phase: 'tricks' }"),
            ('Extrem', "{ ed: 'extreme' }"), ('Extrem, 5 Spieler, Schwarzmagier', "{ ed: 'extreme', n: 5, runden: 3, namen: 1, magier: 1, viel: 1 }")]],
        *[(f'Fenster {was}', f"spiel12({o}); " + {'bearb': 'bearb12()', 'falsch': 'bearb12(true)'}.get(s, f'fenster10({s})')) for was, o, s in [
            ('Zahlenauswahl', '{ runden: 9, pm: 1 }', "{ type: 'pad', ctx: 'live', r: 9, i: dealerOf(store.game, 9), f: 'bids' }"), ('Zahlenauswahl Extrem', "{ ed: 'extreme' }", "{ type: 'pad', ctx: 'live', r: 1, i: 0, f: 'c' }"),
            ('Handy weitergeben', "{ bid: 'hidden' }", "{ type: 'pass', i: 0, stage: 'hand' }"), ('verdeckter Tipp', "{ bid: 'hidden', runden: 9 }", "{ type: 'pass', i: 0, stage: 'pick' }"),
            ('Ergebnis', '{ runden: 4, n: 6 }', "{ type: 'result', r: 3 }"), ('Ergebnis Extrem', "{ ed: 'extreme', runden: 3 }", "{ type: 'result', r: 2 }"), ('Menü', '{}', "{ type: 'menu' }"), ('Reihenfolge ändern', '{ runden: 0, n: 10, namen: 1 }', "{ type: 'ordnen' }"), ('Reihenfolge ändern, Extrem', "{ ed: 'extreme', runden: 0, n: 3 }", "{ type: 'ordnen' }"), ('Nachfrage', '{}', "{ type: 'confirm', title: 'Spiel verwerfen?', text: 'Alle Eingaben dieses Spiels gehen verloren.', yes: 'dodiscard', yesLabel: 'Verwerfen' }"),
            ('Trumpf', '{}', "{ type: 'trump' }"), ('Runde korrigieren', '{ runden: 6 }', "{ type: 'pickround' }"), ('Runde bearbeiten', '{ runden: 9, namen: 1 }', 'bearb'), ('Runde bearbeiten, Fehler', '{ runden: 9, n: 10 }', 'falsch'), ('Runde bearbeiten, Hinweis', '{ runden: 9, pm: 1, minus: 1, n: 3, einig: 1 }', 'bearb'),
            ('Runde bearbeiten Jubiläum', "{ ed: 'jubi', runden: 3, wolke: 1 }", 'bearb'), ('Runde bearbeiten Extrem', "{ ed: 'extreme', runden: 3, magier: 1, n: 5 }", 'bearb'), ('Premium', '{}', "{ type: 'paywall' }"), ('Einstellungen', '{}', "{ type: 'settings' }"),
            ('Feedback', '{}', "{ type: 'feedback', withGame: true }"), ('Text kopieren', '{}', "{ type: 'fbcopy', text: 'Text' }"), ('Spielerdetails', '{ runden: 6 }', "{ type: 'player', i: 0 }"), ('Regeln', '{}', "{ type: 'rules' }")]],
        *[(f'Tabelle {tab}, {was}', f"spiel12({o}); seite10('game', {{ tab: 'table', statTab: '{tab}' }})") for tab in ['rank', 'block', 'chart'] for was, o in [('Klassik', "{ runden: 9, phase: 'tricks' }"), ('Extrem mit 5', "{ ed: 'extreme', runden: 3, n: 5, magier: 1 }"), ('10 Spieler, Minus', '{ n: 10, runden: 5, minus: 1 }')]],
        ('Tabelle ohne Runde', "spiel12({ runden: 0 }); seite10('game', { tab: 'table', statTab: 'rank' })"),
        ('Siegerseite', "ui.view = partie(8, { runden: 20 }); zu10(); ui.screen = 'end'; render()"), ('Siegerseite Extrem', "ui.view = partie(8, { edition: 'extreme', runden: 6 }); zu10(); ui.screen = 'end'; render()"),
        ('Meldung', "seite10('home'); toast('Kurze Meldung')")]
    ok(not offen12, f'AK-1 bis AK-3, AK-6: auch im Rundgang aus Abschnitt 10 ist jede Tippfläche groß genug und jeder Text lesbar' + (f', nicht in {len(offen12)} Ansichten' if offen12 else ''))
    # AK-1 bis AK-3 und AK-6: jede Ansicht, 390 und 320 px, hell und dunkel, mit und ohne Premium
    for breite in [390, 320]:
        for thema in ['light', 'dark']:
            for premium in [False, True]:
                pg = neu11(breite, 844, thema, premium); gut = []; f = []
                for wo, tun in STAT12:
                    pg.evaluate(f'() => {{ zu10(); {tun}; }}'); gut.append(lesbar12(pg, wo))
                    if pg.evaluate('document.documentElement.scrollWidth > innerWidth || (s => s && s.scrollWidth > s.clientWidth)(document.querySelector("#layer .sh"))'): f.append(wo)
                art = f'{breite} px, {thema}, {"mit" if premium else "ohne"} Premium'; reihe(f'AK-1 bis AK-3, AK-6: Tippflächen und Kontrast, {art}', gut); ok(not f and not pg.js, f'Keine Ansicht ist breiter als der Bildschirm, keine Fehler, {art}' + (': ' + ', '.join(f + pg.js[:2]) if f or pg.js else '')); pg.context.close()
    # AK-1 bis AK-3 mit echten Berührungen: Ein Finger ist breit, und der Browser rückt ihn auf das nächste Element, das er für tippbar hält. Das sieht die Messung der Lage oben nicht.
    # Je Ansicht das erste und das letzte Element jeder Art, knapp vor dem Rand seiner Fläche links, rechts, oben und unten (breite Knöpfe werden beim Drücken bis zu 3 % kleiner). Was in derselben Größe schon in einer anderen Ansicht dran war, wird nicht wiederholt. Gesperrte Knöpfe lösen nichts aus.
    FINGER12 = """() => { const T = '[data-act], a[href], input, textarea', trifft = (e, x, y) => { const t = document.elementFromPoint(x, y); return !!t && t.closest(T) === e; };
      window.traf12 = null; addEventListener('click', e => { window.traf12 = e.target.closest(T) || e.target; e.preventDefault(); e.stopImmediatePropagation(); }, true);
      window.proben12 = () => { const art = new Map(); ziele12().filter(e => !e.disabled).forEach(e => { const k = [e.dataset.act || e.localName, e.dataset.f, e.dataset.ctx].join(), l = art.get(k) || []; art.set(k, [l[0] || e, e]); }); window.Z12 = [...new Set([...art.values()].flat())]; return Z12.length; };
      window.schon12 = new Set();
      window.rand12 = k => { const e = Z12[k]; mass12(e); const r = e.getBoundingClientRect(), x = (Math.max(r.left, 0) + Math.min(r.right, innerWidth)) / 2, y = (Math.max(r.top, 0) + Math.min(r.bottom, innerHeight)) / 2, weit = (dx, dy) => { let n = 0; while (n < 400 && trifft(e, x + dx * (n + 1), y + dy * (n + 1))) n++; return Math.max(n - 1 - Math.floor(n * .04), 0); };
        const [l, re, o, u] = [weit(-1, 0), weit(1, 0), weit(0, -1), weit(0, 1)], art = [e.dataset.act || e.localName, e.dataset.f, e.dataset.ctx, l, re, o, u].join(); if (schon12.has(art)) return []; schon12.add(art);
        return [['links', x - l, y], ['rechts', x + re, y], ['oben', x, y - o], ['unten', x, y + u]]; };
      window.antwort12 = k => new Promise(r => { let n = 0; const s = () => traf12 || n++ > 30 ? r(traf12 === Z12[k] ? '' : traf12 ? wer12(traf12) : 'nichts') : setTimeout(s, 8); s(); }); }"""
    def finger12(pg, wo):
        """Tippt mit einem Finger von 20 px Breite auf die Ränder jeder Fläche und nennt, was sonst auslöst. Die App selbst bekommt die Tipps nicht."""
        if not pg.evaluate('!!window.proben12'): pg.evaluate(FINGER12); pg.cdp12 = pg.context.new_cdp_session(pg)
        f = []; n = 0
        for k in range(pg.evaluate("() => { document.querySelectorAll('.toast').forEach(t => t.remove()); return proben12(); }")):
            raender = pg.evaluate('k => rand12(k)', k); n += len(raender) > 0
            for seite12, x, y in raender:
                pg.evaluate('() => { window.traf12 = null; }')
                pg.cdp12.send('Input.dispatchTouchEvent', {'type': 'touchStart', 'touchPoints': [{'x': x, 'y': y, 'radiusX': 10, 'radiusY': 10}]}); pg.cdp12.send('Input.dispatchTouchEvent', {'type': 'touchEnd', 'touchPoints': []}); a = pg.evaluate('k => antwort12(k)', k)
                if a: f.append(f'{wo}: {pg.evaluate("k => wer12(Z12[k])", k)}, Rand {seite12}, löst {a} aus')
        return n, f
    for breite in [390, 320]:
        pg = neu11(breite, 844, 'light'); f = []; n12 = 0
        for wo, tun in STAT12: pg.evaluate(f'() => {{ zu10(); {tun}; }}'); n, g12 = finger12(pg, wo); n12 += n; f += g12
        ok(n12 > 100 and not f and not pg.js, f'AK-1 bis AK-3: {n12} Tippflächen lösen auch mit echten Berührungen bis an den Rand aus, {breite} px' + (f': {len(f)} nicht, ' + ' | '.join((f + pg.js)[:4]) if f or pg.js else '')); pg.context.close()
    # Gegenprobe: Zahl und „Leeren“ wie in 1.3.6, gleich groß, aber keine Knöpfe. Die Lage stimmt, erst der Finger zeigt den Fehler.
    alt12 = seite.replace('<button data-act="clearhist">Leeren</button>', '<a data-act="clearhist">Leeren</a>').replace('.sec button{', '.sec a{cursor:pointer;').replace("""<button class="val ${v === null ? 'nil' : ''}" data-act="pad\"""", """<span class="val ${v === null ? 'nil' : ''}" data-act="pad\"""").replace("""'·' : v}</button>""", """'·' : v}</span>""").replace('.stp button::after,.mbtn::after', '.stp button::after,.stp .val::after,.mbtn::after').replace('.stp .val:active{transform:none}', '')  # schon eine Regel mit :active macht ein Element für Chrome tippbar
    pg = neu11(390, 844, 'light', html=alt12); f = []; m = []
    for wo in ['Startseite mit Spielen', 'Runde Klassik, Stiche', 'Runde Extrem', 'Fenster Runde bearbeiten']: pg.evaluate(f'() => {{ zu10(); {dict(STAT12)[wo]}; }}'); m += pg.evaluate('klein12()'); f.append(finger12(pg, wo)[1])
    ok(not m and pg.locator('#layer span.val').count() > 0 and all(f) and 'clearhist' in f[0][0] and all('pad ' in g12[0] for g12 in f[1:]), f'AK-12: Sind Zahl und „Leeren“ keine Knöpfe, fällt es auf ({[len(x) for x in f]} Stellen, zum Beispiel {(f[1] or ["keine"])[0]})'); pg.context.close()
    # AK-4: Extrem. Alles zu sehen, die Karte bleibt niedrig, jeder Tipp trifft den richtigen Zähler, auch am Rand der gezeichneten Knöpfe
    for wo in ['live', 'edit']:
        pg = neu11(390, 844, 'light'); pg.evaluate("spiel12({ ed: 'extreme', n: 5, runden: 3, namen: 1, viel: 1 })"); r12 = 3 if wo == 'live' else 2
        if wo == 'edit': pg.evaluate('bearb12()')
        k = pg.evaluate("w => [...document.querySelectorAll((w === 'edit' ? '#layer' : '#app') + ' .exw')].map(e => [Math.round(e.getBoundingClientRect().height), e.innerText.replace(/\\s+/g, ' ')])", wo)
        ok(len(k) == 5 and all(h <= 170 for h, _ in k), f'AK-4: Karte bei Extrem höchstens 170 px hoch, {wo} ({[h for h, _ in k]})')
        ok(all(all(w in t for w in ['Strafpunkte bisher', 'Diese Runde: ', 'Farbig ×2', 'Schwarz ×3', 'Weiß ×4']) for _, t in k), f'AK-4: Name, Strafpunkte, diese Runde und drei beschriftete Zähler stehen da, {wo}'); f = []
        for i in [0, 4]:
            for feld in 'cbw':
                lies = "([w, r, i, f]) => { const x = (w === 'edit' ? ui.sheet.draft : store.game.rounds[r]).ex; return [x.c[i], x.b[i], x.w[i]]; }"
                pg.evaluate("([w, r]) => { const x = (w === 'edit' ? ui.sheet.draft : store.game.rounds[r]).ex; ['c', 'b', 'w'].forEach(f => x[f] = x[f].map(() => 0)); }", [wo, r12])
                for act, anteil, soll in [('inc', .15, 1), ('inc', .5, 2), ('inc', .85, 3), ('dec', .15, 2), ('dec', .5, 1), ('dec', .85, 0)]:
                    x, y = mitte11(pg, akt(act, ctx=wo, i=i, f=feld)); b12 = pg.evaluate('s => document.querySelector(s).getBoundingClientRect().width', akt(act, ctx=wo, i=i, f=feld)); schnell(pg, [(x + (anteil - .5) * b12, y)], 20); ist = pg.evaluate(lies, [wo, r12, i, feld])
                    if ist != [soll if feld == z else 0 for z in 'cbw']: f.append(f'{act} {feld} bei Spieler {i + 1}: {ist}')
        ok(not f and not pg.js, f'AK-2: jeder Tipp auf Minus und Plus bei Extrem trifft den richtigen Zähler, {wo}' + (': ' + ' | '.join((f + pg.js)[:3]) if f or pg.js else '')); pg.context.close()
    # AK-2: „Nach oben“ und „Entfernen“ liegen dicht nebeneinander
    pg = neu11(); pg.evaluate("() => { store.game = null; store.setup = { ...defaultSetup(), players: ['A', 'B', 'C', 'D'].map((x, i) => ({ name: x, color: COLORS[i] })) }; seite10('setup'); }"); r = pg.locator('[data-act="pup"][data-i="2"]').bounding_box()
    schnell(pg, [(r['x'] + r['width'] - 2, r['y'] + 17)], 40); gleich(pg.evaluate("store.setup.players.map(p => p.name).join('')"), 'ACBD', 'AK-2: der rechte Rand von „Nach oben“ verschiebt'); r = pg.locator('[data-act="pdel"][data-i="2"]').bounding_box()
    schnell(pg, [(r['x'] + 2, r['y'] + 17)], 40); gleich(pg.evaluate("store.setup.players.map(p => p.name).join('')"), 'ACD', 'AK-2: der linke Rand von „Entfernen“ entfernt'); pg.context.close()
    # AK-8: Bei 320 px ist jeder Name bis sechs Buchstaben ganz zu lesen, nichts liegt übereinander, die Werbung passt in ihre Fläche
    for thema in ['light', 'dark']:
        pg = neu11(320, 844, thema); f = []
        for namen in [['Hannah', 'Moritz', 'Yvonne'], ['WWWWWW', 'MMMMMM', 'Jürgen'], ['Anna', 'Andrea', 'Maximiliane-Sofi', 'Al', 'Bo', 'Thomas', 'Miriam', 'Jo', 'Ida', 'Ulrike']]:
            for o in ["{}", "{ phase: 'tricks', runden: 5, minus: 1 }", "{ pm: 1, runden: 5 }", "{ ed: 'jubi', phase: 'tricks', runden: 3, wolke: 1, viel: 1 }", "{ bid: 'hidden', tipp: 1 }", "{ ed: 'junior', phase: 'tricks' }"]:
                if len(namen) > 6 and 'junior' in o: continue
                pg.evaluate(f"namen => {{ spiel12({{ ...{o}, n: namen.length }}); store.game.players.forEach((p, i) => p.name = namen[i]); tagPlayers(store.game.players); render(); }}", namen)
                f += pg.evaluate("""() => { const f = [], b = document.createRange(), kasten = e => e.getBoundingClientRect(), schneidet = (a, b) => a.left < b.right - .5 && b.left < a.right - .5 && a.top < b.bottom - .5 && b.top < a.bottom - .5;
                  document.querySelectorAll('.pl .nm b, .gmeta .gn').forEach(e => { if (e.textContent.length <= 6 && e.scrollWidth > e.clientWidth) f.push(e.textContent + ' ist abgeschnitten'); });
                  document.querySelectorAll('.pl, .sbar, .gmeta .pill, #adbar').forEach(z => { const k = kasten(z), felder = [...z.querySelectorAll('.av, .bidchip, .stp, .secbtn, .badge, .tag, .adtag, .adcta')], w = document.createTreeWalker(z, NodeFilter.SHOW_TEXT);
                    while (w.nextNode()) { const n = w.currentNode, e = n.parentElement; if (!n.data.trim()) continue; b.selectNodeContents(n); const kurz = e.closest('.nm b, .gn') && e.scrollWidth > e.clientWidth; for (const q of b.getClientRects()) { if (kurz) continue;
                      if (q.left < k.left - .5 || q.right > k.right + .5 || q.top < k.top - .5 || q.bottom > k.bottom + .5) f.push(`„${n.data.trim()}“ ragt aus ${z.className || z.id}`); felder.forEach(x => { if (!x.contains(n) && schneidet(q, kasten(x))) f.push(`„${n.data.trim()}“ liegt unter ${x.className}`); }); } } });
                  return f; }""")
        ok(not f and not pg.js, f'AK-8: Namen bis sechs Buchstaben ganz lesbar, nichts verdeckt, Werbung passt, 320 px, {thema}' + (': ' + ' | '.join(sorted(set(f + pg.js))[:4]) if f or pg.js else '')); pg.context.close()
    # Randfall lange Namen ohne Leerzeichen: In jeder Ansicht bleibt alles in seiner Karte, seinem Fenster und auf dem Bildschirm. Gewollt gekürzte Texte und die Blocktabelle, die seitlich scrollt, zählen nicht.
    NAMEN12 = """() => { window.namen12 = namen => { const u = l => l.forEach((p, i) => p.name = namen[i % namen.length]); [store.game, ui.view, ...store.history, ...store.paused].filter(Boolean).forEach(g => { u(g.players); tagPlayers(g.players); }); if (ui.screen === 'setup') u(store.setup.players); const s = ui.sheet; render(); if (s) { ui.sheet = s; renderLayer(); } };
      window.ragt12 = () => { const f = new Set(), b = document.createRange(), w = document.createTreeWalker(document.querySelector('#layer .ov, #layer .full') || document.body, NodeFilter.SHOW_TEXT), sh = document.querySelector('#layer .sh');
        while (w.nextNode()) { const n = w.currentNode, e = n.parentElement; if (!n.data.trim() || !e.getClientRects().length || e.closest('script, style, svg, .lockc')) continue; let l = 0, r = innerWidth, frei = false;
          for (let p = e; p && p !== document.body; p = p.parentElement) { const s = getComputedStyle(p); if (s.textOverflow === 'ellipsis' || (/auto|scroll/.test(s.overflowX) && p !== sh)) { frei = true; break; } if (p.matches('.card, .sh, .btn, .pill, .chip')) { const q = p.getBoundingClientRect(); l = Math.max(l, q.left); r = Math.min(r, q.right); } }
          if (frei) continue; b.selectNodeContents(n); for (const q of b.getClientRects()) if (q.left < l - .5 || q.right > r + .5) f.add(`„${n.data.trim().slice(0, 24)}“ (${e.className || e.localName}) ragt ${Math.round(Math.max(l - q.left, q.right - r))} px hinaus`); }
        // Ergebnis: Punkte und Punktestand enden vor dem Rand der Karte, der Name läuft nicht in sie hinein, und nur der Name darf mitten im Wort umbrechen
        document.querySelectorAll('.rk').forEach(z => { const k = z.closest('.card').getBoundingClientRect(), nm = z.querySelector('.nm'), kl = nm.querySelector('small'), wer = nm.firstChild.data; b.selectNodeContents(z.querySelector('.sc')); if (b.getBoundingClientRect().right > k.right - 10) f.add(`Punktestand von ${wer} endet bei ${Math.round(b.getBoundingClientRect().right)} px, die Karte bei ${Math.round(k.right)} px`);
          b.selectNodeContents(nm); if (b.getBoundingClientRect().right > z.querySelector('.delta').getBoundingClientRect().left + .5) f.add(`${wer} läuft in die Punkte`); for (const m of kl.textContent.matchAll(/\\S+/g)) { b.setStart(kl.firstChild, m.index); b.setEnd(kl.firstChild, m.index + m[0].length); if (b.getClientRects().length > 1) f.add(`„${m[0]}“ bei ${wer} bricht im Wort um`); } });
        if (sh && sh.scrollWidth > sh.clientWidth) f.add(`das Fenster lässt sich ${sh.scrollWidth - sh.clientWidth} px seitlich schieben`); if (document.documentElement.scrollWidth > innerWidth) f.add(`die Seite ist ${document.documentElement.scrollWidth} px breit`); return [...f]; }; }"""
    ERG12 = [(f'Ergebnis {was}', f"spiel12({o}); fenster10({{ type: 'result', r: {r} }})") for was, o, r in [('Klassik, Minuspunkte', '{ runden: 15, minus: 1 }', 14), ('Jubiläum', "{ ed: 'jubi', runden: 4 }", 3), ('Junior', "{ ed: 'junior', runden: 3 }", 2), ('Extrem, Schwarzmagier', "{ ed: 'extreme', runden: 3, magier: 1, n: 5 }", 2)]]
    for breite in [320, 360, 390]:
        pg = neu11(breite, 844, 'light'); pg.evaluate(NAMEN12); f = []
        for namen in [['Bartholomaeus', 'Maximilianeklara', 'Clara'], ['Maximilian', 'Maximiliane', 'Hannah'], ['WWWWWWWWWWWWWWWW']]:
            for wo, tun in STAT12 + ERG12: pg.evaluate(f'() => {{ zu10(); {tun}; }}'); pg.evaluate('n => namen12(n)', namen); f += [f'{wo}: {x}' for x in pg.evaluate('ragt12()')]
        ok(not f and not pg.js, f'Lange Namen: in {len(STAT12 + ERG12)} Ansichten bleibt alles in Karte, Fenster und Bildschirm, {breite} px' + (f': {len(f)} Stellen, ' + ' | '.join((f + pg.js)[:4]) if f or pg.js else '')); pg.context.close()
    # Gegenprobe: Die Ergebniszeile wie in 1.3.7
    alt12 = re.sub(r'@media \(max-width:399px\)\{\.rk.*\n@media \(max-width:359px\)\{\.card\.rkl.*\n', '', seite).replace('.rk .nm{flex:1;min-width:0;overflow-wrap:anywhere;', '.rk .nm{flex:1;'); m = []
    for breite in [320, 360]:
        pg = neu11(breite, 844, 'light', html=alt12); pg.evaluate(NAMEN12); pg.evaluate(f"() => {{ {dict(STAT12)['Fenster Ergebnis']}; }}"); pg.evaluate('n => namen12(n)', ['Maximilianeklara', 'Ben', 'Clara']); m.append([x for x in pg.evaluate('ragt12()') if x.startswith('Punktestand')]); pg.context.close()
    ok(alt12.count('.rk') < seite.count('.rk') and all(m), f'Lange Namen: Rutscht der Punktestand aus der Karte, fällt es auf ({(m[0] or ["nichts"])[0]})')
    # AK-9: Schalter mit Namen, Rolle und Zustand, so wie der Browser sie Vorleseprogrammen meldet
    pg = neu11(); f = []; zahl12 = 0
    for tun in ["store.game = null; store.setup = { ...defaultSetup(), edition: 'jubi' }; seite10('setup')", "store.setup = { ...defaultSetup(), edition: 'classic' }; seite10('setup')", "store.setup = { ...defaultSetup(), edition: 'extreme' }; seite10('setup')", "store.setup = { ...defaultSetup(), edition: 'extreme', players: COLORS.slice(0, 4).map(c => ({ name: '', color: c })) }; seite10('setup')",
                "spiel12({ ed: 'jubi', phase: 'tricks' })", "spiel12({ ed: 'jubi', phase: 'tricks' }); bearb12()", "spiel12(); fenster10({ type: 'feedback', withGame: true })"]:
        pg.evaluate(f'() => {{ zu10(); {tun}; }}'); wo12 = '#layer' if pg.locator('#layer .sh').count() else '#app'; namen = pg.evaluate("w => [...document.querySelectorAll(w + ' .sw')].map(e => e.closest('.tg').querySelector('b').textContent)", wo12)
        if not namen: f.append('kein Schalter bei ' + tun[:40])
        for x in namen:
            zahl12 += 1; s12 = lambda an: pg.locator(wo12).get_by_role('switch', name=x, exact=True, checked=an).count(); an = pg.evaluate("([w, x]) => [...document.querySelectorAll(w + ' .sw')].find(e => e.closest('.tg').querySelector('b').textContent === x).classList.contains('on')", [wo12, x])
            if [s12(an), s12(not an)] != [1, 0]: f.append(f'{x}: Zustand {an} wird nicht gemeldet')
            pg.locator(wo12).get_by_role('switch', name=x, exact=True).click(); pg.wait_for_timeout(60)
            if [s12(an), s12(not an)] != [0, 1]: f.append(f'{x}: nach dem Umschalten stimmt der Zustand nicht')
    ok(not f and zahl12 >= 9 and not pg.js, f'AK-9: {zahl12} Schalter nennen Namen, Rolle und Zustand, auch nach dem Umschalten' + (': ' + ' | '.join((f + pg.js)[:4]) if f or pg.js else '')); pg.context.close()
    # AK-10: Hilfe und Rechtstexte folgen dem Aussehen des Geräts
    for breite in [390, 320]:
        for thema in ['light', 'dark']:
            c = b.new_context(viewport={'width': breite, 'height': 844}, has_touch=True, is_mobile=True, locale='de-DE', color_scheme=thema); pg = c.new_page(); gut = []
            for datei12 in recht: pg.goto(URL + datei12); pg.evaluate(BAU12); gut.append(lesbar12(pg, f'{datei12}, {thema}') and pg.evaluate("document.querySelectorAll('.nav a').length === 5 && ziele12().length === 5 && document.documentElement.scrollWidth <= innerWidth"))
            ok(all(gut), f'AK-10: Hilfe und Rechtstexte lesbar, Menüzeile groß genug, {breite} px, {thema}'); c.close()
    # AK-6: Unter einem Knopf mit Schatten beginnt der Hinweis erst, wo der Schatten ausläuft. Den Schatten selbst rechnet die Messung oben nicht mit.
    pg = neu11(390, 844, 'light'); m = []
    for wo in ['Runde Extrem', 'Runde Geheim, Hinweis unter dem Knopf', 'Fenster Runde bearbeiten, Hinweis']: pg.evaluate(f'() => {{ zu10(); {dict(STAT12)[wo]}; }}'); m += pg.evaluate("[...document.querySelectorAll('.btn:not([disabled]) + .hint')].filter(e => e.textContent && (!ui.sheet || e.closest('#layer'))).map(e => Math.round(e.getBoundingClientRect().top - e.previousElementSibling.getBoundingClientRect().bottom))")
    ok(len(m) == 3 and min(m) >= 20, f'AK-6: Hinweise stehen unter dem Schatten des Knopfs ({m} px Abstand)'); pg.context.close()
    # AK-7: Nebentext bleibt heller als der Haupttext, die orangen Flächen und Balken behalten ihre Farbe
    FARBEN = {'light': ['#D0814B', '#DE9A6C', '#F0C7A8', '#3F8F63', '#C2493D'], 'dark': ['#D98B56', '#E6A57A', '#6E4A35', '#6CC191', '#EE7F70']}
    for thema, soll in FARBEN.items():
        pg = neu11(390, 844, thema); gleich(pg.evaluate("['--g-done1', '--g-done2', '--g-cur', '--ok-f', '--bad-f'].map(x => getComputedStyle(document.documentElement).getPropertyValue(x).trim())"), soll, f'AK-7: Bogen und Balken in den bisherigen Farben, {thema}')
        m = pg.evaluate("() => { spiel12(); const f = s => getComputedStyle(document.querySelector(s)).color.match(/\\d+/g).map(Number).reduce((a, b) => a + b) / 3; return [f('.sbar .l'), f('.pl .nm b')]; }"); ok(abs(m[0] - m[1]) > 50, f'AK-7: Nebentext hebt sich vom Haupttext ab, {thema} ({m[0]:.0f} zu {m[1]:.0f})'); pg.context.close()
    # AK-12: Die Messung schlägt an und nennt das Element
    for was, alt12, neu12, stelle12 in [('Tippfläche auf 40 px', '.mbtn::after,.mage::after{inset:-6px}', '.mbtn::after,.mage::after{inset:-3px}', 'pup „Nach oben“'), ('Zähler auf 40 px', '.stp .val::after{inset:-7px -2px}', '.stp .val::after{inset:-1px 1px}', 'pad bids'), ('altes Grau', '--muted:#61646B', '--muted:#8C8F96', 'Pkt.')]:
        pg = neu11(390, 844, 'light', html=seite.replace(alt12, neu12)); m = []
        for tun in ["store.game = null; seite10('setup')", 'spiel12({ runden: 9 })']: pg.evaluate(f'() => {{ zu10(); {tun}; }}'); m += pg.evaluate('klein12().concat(blass12())')
        ok(alt12 in seite and any(stelle12 in x for x in m), f'AK-12: {was} fällt auf ({len(m)} Stellen, zum Beispiel {m[0] if m else "keine"})'); pg.context.close()
    if BILDER:
        for thema in ['light', 'dark']:
            pg = neu11(390, 844, thema)
            for wo, tun in STAT12:
                if wo in ('Startseite mit Spielen', 'Runde Klassik, Stiche', 'Runde Extrem', 'Fenster Runde bearbeiten', 'Fenster Premium'): pg.evaluate(f'() => {{ zu10(); {tun}; }}'); bild7(pg, f'wb006_{thema}_{re.sub(r"[^a-z]+", "_", wo.lower())}')
            pg.context.close()
    # 13. Mehrere Fenster und voller Speicher (WB-009)
    # Zwei oder drei Tabs desselben Browsers, bedient mit echten Berührungen. „taub“ heißt: Der Browser meldet diesem Fenster die Änderung nicht, es merkt sie erst beim Tippen.
    LS13 = 'wizard-block-v1'
    VOR13 = """window.geschrieben = 0; window.taub = false; window.voll = false; window.weg = false;
      window.addEventListener('storage', e => { if (window.taub) e.stopImmediatePropagation(); }, true);
      document.addEventListener('visibilitychange', e => { if (e.isTrusted) e.stopImmediatePropagation(); }, true); // der Wechsel zwischen den Tabs im Test zählt nicht
      { const echt = Storage.prototype.setItem; Storage.prototype.setItem = function (k, v) { if (window.voll) throw new DOMException('voll', 'QuotaExceededError'); if (k === 'wizard-block-v1') window.geschrieben++; return echt.call(this, k, v); }; }
      Object.defineProperty(document, 'hidden', { get: () => window.weg, configurable: true });"""
    def fenster13(stand='{}', n=2, thema='dark', breite=390, html=None, vor='', hoehe=844):
        """n Tabs mit demselben Spielstand. Die erste Seite legt ihn an, danach laden alle neu."""
        c = b.new_context(viewport={'width': breite, 'height': hoehe}, has_touch=True, is_mobile=True, locale='de-DE', reduced_motion='reduce'); c.set_default_timeout(5000); c.clock.install(); c.add_init_script(VOR13 + vor); c.add_init_script(f'({BAU9})()')
        alle = []
        if html is not None: ersatz['/'] = (200, html.encode())
        for k in range(n):
            pg = c.new_page(); pg.js = []; pg.on('pageerror', lambda e, pg=pg: pg.js.append(str(e))); pg.goto(URL); alle.append(pg)
            if not k and not vor: pg.evaluate(BAU); pg.evaluate("s => localStorage.setItem('wizard-block-v1', JSON.stringify({ ...store, ...s }))", pg.evaluate(f'() => ({{ theme: "{thema}", ...({stand}) }})'))
            helfer13(pg, not vor)
        ersatz.clear(); return alle
    tippe12 = tippe
    def tippe(pg, wo): pg.bring_to_front(); tippe12(pg, wo)  # Fenster im Hintergrund zeichnet der Browser nur einmal je Sekunde
    def helfer13(pg, neu=True):
        if neu: pg.reload()
        for x in (BAU, BAU8, BAU10, BAU11, BAU12): pg.evaluate(x)
    def sp13(pg): return json.loads(pg.evaluate("localStorage.getItem('wizard-block-v1')"))
    def fertig13(g): return sum(1 for r in g['rounds'] if r['done']) if g else 0
    def meldung13(pg): return pg.locator('.toast').inner_text() if pg.locator('.toast').count() else ''
    def ruhig13(*alle):
        for pg in alle: pg.evaluate("() => document.querySelectorAll('.toast').forEach(t => t.remove())")
    def warte13(pg, bis, was='der neue Stand kommt an'):
        try: pg.wait_for_function(bis, timeout=3000)
        except Exception: raise Abbruch(f'{was}: nicht nach 3 Sekunden')
    def runde13(pg, wer=0, runden=1, weiter=True):
        """Mit dem Finger: Vorhersagen bleiben bei 0, ein Spieler macht alle Stiche, werten, weiter"""
        for _ in range(runden):
            tippe(pg, '#app ' + akt('confirmbids')); stelle(pg, 'live', wer, 'tricks', pg.evaluate('cardsIn(store.game, store.game.current)')); tippe(pg, '#app ' + akt('score'))
            if weiter: tippe(pg, '#layer ' + akt('next'))
    def menue13(pg, *acts):
        tippe(pg, akt('menu'))
        for x in acts: tippe(pg, '#layer ' + akt(x))
    def fall13(was, tun, *a, **o):
        """Ein Ablauf. tun bekommt die Fenster und gibt die Fehler zurück, auch ein Abbruch zählt als Fehler."""
        global letzte13
        try: alle = fenster13(*a, **o)
        except Exception as e: ersatz.clear(); ok(False, f'{was}: Fenster öffnen sich nicht ({str(e).splitlines()[0]})'); return
        try: f = [x for x in tun(*alle) if x]
        except Exception as e: f = ['abgebrochen: ' + str(e).split('\n')[0]]
        f += [f'Fehler in der App: {x}' for pg in alle for x in pg.js[:1]]; alle[0].context.close(); letzte13 = f
        if was: ok(not f, was + (': ' + ' | '.join(f[:4]) if f else ''))
    def soll13(ist, soll, was): return '' if ist == soll else f'{was}: {ist} statt {soll}'
    LAUF = "{ game: partie(1, { laeuft: true, runden: 1 }) }"
    EVA = "paused: [partie(5, { laeuft: true, namen: ['Eva', 'Finn', 'Gabi'] })]"

    # AK-1: Dasselbe Spiel in Runde 2, Fenster 1 spielt bis Runde 5, in Fenster 2 wird irgendetwas getippt
    def ak1(taub, wo):
        def tun(a, z):
            z.evaluate(f'() => {{ window.taub = {json.dumps(taub)}; }}'); runde13(a, runden=3)
            if not taub: warte13(z, 'store.game.current === 4')
            vorher = sp13(a)['game']
            for w in wo: tippe(z, w); yield soll13(sp13(z)['game'] == vorher, True, f'nach dem Tipp auf {w} ist das Spiel unverändert')
            for pg in (a, z): helfer13(pg); yield soll13([fertig13(pg.evaluate('store.game')), pg.evaluate('store.game.current')], [4, 4], 'nach dem Neuladen gewertete Runden und aktuelle Runde')
        return tun
    for wo in [[akt('tab', v='table')], [akt('menu')], [akt('home')], [akt('inc', i=0)], [akt('confirmbids')], ['#adbar ' + akt('paywall')]]: fall13(f'AK-1: verpasste Änderung, Tipp auf {wo[0]}: keine Runde geht verloren', ak1(True, wo), LAUF)
    fall13('AK-1: gemeldete Änderung, mehrere Tipps in Fenster 2: keine Runde geht verloren', ak1(False, [akt('tab', v='table'), akt('home'), akt('resume')]), LAUF)
    def nur_save(a, z):
        z.evaluate('() => { window.taub = true; }'); runde13(a, runden=2); vorher = sp13(a)
        z.evaluate('() => save()'); yield soll13(sp13(z) == vorher, True, 'save() lässt den neueren Stand stehen'); warte13(z, 'store.game.current === 3', 'und übernimmt ihn danach')
        z.evaluate('() => { window.taub = true; }'); runde13(a); vorher = sp13(a)['game']; z.evaluate("() => { window.dispatchEvent(new Event('appinstalled')); }"); s = sp13(z)
        yield soll13([s['game'] == vorher, s.get('hintOff')], [True, True], 'Schreiben ohne Tipp nach dem Installieren')
    fall13('AK-1: auch Schreiben ohne Tipp überschreibt nichts', nur_save, LAUF)

    # AK-2: Fenster 2 läuft mit, ohne Neuladen, ohne Sprung, ohne Meldung, ohne zurückzuschreiben
    def ak2(a, z):
        tippe(z, akt('tab', v='table')); z.evaluate('() => { window.scrollTo(0, 220); window.geschrieben = 0; }'); y = z.evaluate('scrollY'); runde13(a, runden=2); warte13(z, 'store.game.current === 3')
        yield soll13([z.evaluate('ui.tab'), z.evaluate('scrollY'), z.locator('.nav .on').inner_text().strip()], ['table', y, 'Tabelle'], '„Tabelle“ bleibt gewählt, die Ansicht springt nicht'); yield soll13(y > 100, True, 'die Tabelle war gescrollt')
        yield soll13(z.evaluate('geschrieben'), 0, 'Übernehmen schreibt nicht zurück'); yield soll13(meldung13(z), '', 'keine Meldung')
        tippe(a, akt('tab', v='table')); yield soll13(z.evaluate('rang9()'), a.evaluate('rang9()'), 'gleiche Punkte in der Tabelle'); tippe(a, akt('tab', v='round')); tippe(z, akt('tab', v='round'))
        runde13(a, 1, weiter=False); warte13(z, "!!ui.sheet && ui.sheet.type === 'result'", 'Fenster 2 zeigt „Runde gewertet“'); yield soll13(z.evaluate('ergebnis9()'), a.evaluate('ergebnis9()'), 'gleiches Ergebnis'); tippe(a, '#layer ' + akt('next'))
        warte13(z, 'store.game.current === 4 && !ui.sheet', 'Fenster 2 geht mit in die nächste Runde'); yield soll13(z.evaluate('runde9()'), a.evaluate('runde9()'), 'gleiche Runde und Punkte'); yield soll13(meldung13(z), '', 'keine Meldung')
    fall13('AK-2: Fenster 2 zeigt dieselbe Runde und dieselben Punkte ohne Neuladen', ak2, "{ game: partie(1, { laeuft: true, runden: 1, namen: ['Anna', 'Ben', 'Clara', 'Dora', 'Emil', 'Fritz'] }) }")

    # AK-3: Spiel in Fenster 1 beendet, unterbrochen oder verworfen
    ENDEN = [('beendet', lambda a: menue13(a, 'finishnow', 'dofinish'), [1, 0]), ('unterbrochen', lambda a: (tippe(a, akt('home')), tippe(a, akt('newgame'))), [0, 1]), ('verworfen', lambda a: menue13(a, 'discard', 'dodiscard'), [0, 0])]
    def ak3(wort, ende13, zahlen, taub):
        def tun(a, z):
            z.evaluate(f'() => {{ window.taub = {json.dumps(taub)}; }}'); ende13(a)
            if taub: tippe(z, akt('tab', v='table'))
            warte13(z, "ui.screen === 'home'", 'Fenster 2 geht zur Startseite'); m = meldung13(z); yield soll13([wort in m, 'anderen Fenster' in m], [True, True], f'Meldung „{m}“')
            for mal in ('gleich', 'nach einem Tipp', 'nach dem Neuladen'):
                s = z.evaluate('start9()'); yield soll13([len(s['verlauf']), len(s['pause']), s['laeuft']], zahlen + [[]], f'Startseite {mal}: „Letzte Spiele“, „Unterbrochen“, laufend')
                if mal == 'gleich': tippe(z, akt('settings')); tippe(z, akt('settheme', v='light'))
                elif mal == 'nach einem Tipp': helfer13(z)
        return tun
    for wort, ende13, zahlen in ENDEN:
        for taub in (False, True): fall13(f'AK-3: Spiel in Fenster 1 {wort}{", erst beim Tippen bemerkt" if taub else ""}: Startseite, Meldung, nichts doppelt', ak3(wort, ende13, zahlen, taub), LAUF)
    def hinten(a, z):
        z.evaluate('() => { window.weg = true; }'); menue13(a, 'finishnow', 'dofinish'); warte13(z, "ui.screen === 'home'"); yield soll13(meldung13(z), '', 'im Hintergrund noch keine Meldung')
        z.evaluate("() => { window.weg = false; document.dispatchEvent(new Event('visibilitychange')); }"); yield soll13('beendet' in meldung13(z), True, 'Meldung beim Zurückkehren')
    fall13('AK-3: Fenster 2 im Hintergrund zeigt die Meldung erst beim Zurückkehren', hinten, LAUF)

    # AK-4: Der Tipp auf eine veraltete Ansicht zählt nicht, der nächste wirkt
    def ak4(a, z):
        z.evaluate('() => { window.taub = true; }'); runde13(a); tippe(z, akt('tab', v='table')); m = meldung13(z)
        yield soll13([z.evaluate('ui.tab'), z.evaluate('store.game.current')], ['round', 2], 'neuer Stand da, Tipp nicht ausgeführt'); yield soll13('anderen Fenster' in m, True, f'Meldung „{m}“'); yield soll13(z.evaluate('runde9()'), a.evaluate('runde9()'), 'gleiche Ansicht')
        tippe(z, akt('tab', v='table')); yield soll13(z.evaluate('ui.tab'), 'table', 'der nächste Tipp wirkt'); tippe(z, akt('tab', v='round')); tippe(z, akt('inc', i=1)); yield soll13(sp13(z)['game']['rounds'][2]['bids'], [0, 1, 0], 'auch Plus zählt danach genau einmal')
        a.evaluate('() => { window.taub = true; }'); tippe(z, akt('inc', i=1)); tippe(a, akt('inc', i=0)); yield soll13(sp13(a)['game']['rounds'][2]['bids'], [0, 2, 0], 'umgekehrt genauso')
    fall13('AK-4: ein Tipp auf den alten Stand wird nicht ausgeführt, eine Meldung sagt es', ak4, LAUF)

    # AK-5: Gelöschtes kommt nicht zurück
    def ak5(taub):
        def tun(a, z):
            z.evaluate(f'() => {{ window.taub = {json.dumps(taub)}; }}'); tippe(a, akt('delpaused', k=0)); tippe(a, akt('dodelpaused')); tippe(a, akt('clearhist')); tippe(a, akt('doclear'))
            if not taub: warte13(z, '!store.history.length')
            tippe(z, akt('settings')); tippe(z, akt('settings') if taub else akt('settheme', v='light'))
            for pg in (a, z): s = sp13(pg); yield soll13([len(s['history']), len(s['paused'])], [0, 0], 'Verlauf und „Unterbrochen“ im Speicher')
            helfer13(z); yield soll13(z.evaluate('start9()'), {'laeuft': [], 'pause': [], 'verlauf': []}, 'nach dem Neuladen')
        return tun
    for taub in (False, True): fall13(f'AK-5: Gelöschtes kommt nicht zurück{", erst beim Tippen bemerkt" if taub else ""}', ak5(taub), "{ history: viele(10, 13), " + EVA + " }")

    # AK-6: Offene Fragen schließen sich, wenn sich genau das ändert, worauf sie sich beziehen
    GANZ = "{ game: partie(1, { laeuft: true, runden: 2 }), history: viele(10, 13), " + EVA + " }"
    zur13 = lambda pg: tippe(pg, akt('home'))
    FRAGEN = [('Spiel löschen?', lambda z: (zur13(z), tippe(z, akt('delpaused', k=0))), 'dodelpaused', lambda a: (zur13(a), tippe(a, akt('delpaused', k=0)), tippe(a, akt('dodelpaused')))), ('Verlauf leeren?', lambda z: (zur13(z), tippe(z, akt('clearhist'))), 'doclear', lambda a: menue13(a, 'finishnow', 'dofinish')),
              ('Spiel verwerfen?', lambda z: menue13(z, 'discard'), 'dodiscard', runde13), ('Jetzt beenden?', lambda z: menue13(z, 'finishnow'), 'dofinish', runde13)]
    def ak6(frage, auf13, ja, aendere, taub):
        def tun(a, z):
            auf13(z); yield soll13(z.locator('#layer h3').inner_text(), frage, 'Frage offen'); z.evaluate(f'() => {{ window.taub = {json.dumps(taub)}; }}'); aendere(a); vorher = sp13(a)
            if taub: tippe(z, '#layer ' + akt(ja))
            warte13(z, '!ui.sheet', 'die Frage schließt sich'); m = meldung13(z); s = sp13(z); yield soll13(bool(m), True, 'Meldung'); yield soll13([s['game'], s['history'], s['paused']] == [vorher['game'], vorher['history'], vorher['paused']], True, 'nichts gelöscht, nichts beendet')
        return tun
    for frage, auf13, ja, aendere in FRAGEN:
        for taub in (False, True): fall13(f'AK-6: „{frage}“ schließt sich mit Meldung{", erst beim Tippen bemerkt" if taub else ""}', ak6(frage, auf13, ja, aendere, taub), GANZ)
    def dora(taub):
        def tun(a, z):
            tippe(z, akt('delpaused', k=0)); z.evaluate(f'() => {{ window.taub = {json.dumps(taub)}; }}'); tippe(a, akt('resume')); zur13(a); tippe(a, akt('newgame'))
            if taub: tippe(z, '#layer ' + akt('dodelpaused')); yield soll13(len(sp13(z)['paused']), 2, 'der erste Tipp löscht nichts')
            warte13(z, 'store.paused.length === 2'); yield soll13(z.evaluate('!!ui.sheet && ui.sheet.type'), 'confirm', 'die Frage nach Eva bleibt offen'); tippe(z, '#layer ' + akt('dodelpaused')); yield soll13([g['players'][0]['name'] for g in sp13(z)['paused']], ['Dora'], 'gelöscht ist nur Eva')
        return tun
    for taub in (False, True): fall13(f'AK-6: Kommt ein anderes unterbrochenes Spiel dazu, löscht „Löschen“ nur das gemeinte{", erst beim Tippen bemerkt" if taub else ""}', lambda a, z, t=taub: ([zur13(a), zur13(z)] and dora(t)(a, z)), "{ game: partie(1, { laeuft: true, namen: ['Dora', 'Emil', 'Fritz'] }), " + EVA + " }")

    # AK-7: Eine offene Korrektur bleibt, solange ihre Runde gleich bleibt
    def korrigiere13(pg, r, ziel): menue13(pg, 'pickround'); tippe(pg, '#layer ' + akt('editround', r=r)); stelle(pg, 'edit', 1, 'bids', ziel)
    def ak7(taub):
        def tun(a, z):
            korrigiere13(z, 0, 1); z.evaluate(f'() => {{ window.taub = {json.dumps(taub)}; }}'); runde13(a, runden=2)
            if taub: tippe(z, akt('saveedit')); yield soll13('anderen Fenster' in meldung13(z), True, 'Meldung')
            warte13(z, 'store.game.current === 4'); yield soll13(z.evaluate("ui.sheet && ui.sheet.type === 'edit' && wert9('#layer .val[data-i=\"1\"][data-f=\"bids\"]')"), 1, 'die Korrektur ist noch offen'); vorher = sp13(a)['game']; tippe(z, akt('saveedit')); vorher['rounds'][0]['bids'][1] = 1
            yield soll13(sp13(z)['game'] == vorher, True, 'gespeichert sind die Korrektur und die neuen Runden'); warte13(a, 'store.game.rounds[0].bids[1] === 1', 'Fenster 1 bekommt die Korrektur')
        return tun
    for taub in (False, True): fall13(f'AK-7: Korrektur bleibt offen, während Fenster 1 weiterspielt{", erst beim Tippen bemerkt" if taub else ""}', ak7(taub), GANZ)
    def gleiche_runde(a, z):
        korrigiere13(z, 0, 1); tippe(z, '#layer ' + akt('pad', i=2, f='bids')); korrigiere13(a, 0, 0); stelle(a, 'edit', 2, 'bids', 1); tippe(a, akt('saveedit')); warte13(z, '!ui.sheet', 'die Korrektur schließt sich, auch unter der Zahlenauswahl'); m = meldung13(z)
        yield soll13('Runde 1' in m, True, f'Meldung „{m}“'); tippe(z, akt('tab', v='table')); yield soll13(sp13(z)['game']['rounds'][0]['bids'], [0, 0, 1], 'es gilt der Stand aus Fenster 1')
    fall13('AK-7: dieselbe Runde in Fenster 1 geändert: Die Korrektur schließt sich mit Meldung', gleiche_runde, GANZ)
    def spiel_zu_ende(a, z):
        korrigiere13(z, 0, 1); menue13(a, 'finishnow', 'dofinish'); warte13(z, "!ui.sheet && ui.screen === 'home'", 'die Korrektur schließt sich'); yield soll13('beendet' in meldung13(z), True, 'Meldung'); s = sp13(z); yield soll13([len(s['history']), s['history'][0]['rounds'][0]['bids'][1]], [4, 0], 'es gilt der Stand aus Fenster 1')
    fall13('AK-7: Spiel in Fenster 1 zu Ende: Die Korrektur schließt sich mit Meldung', spiel_zu_ende, GANZ)

    # AK-8: Beim Anlegen bleiben Eingabefeld, Tastatur und Namen
    def ak8(taub):
        def tun(a, z):
            zur13(z); tippe(z, akt('newgame')); warte13(a, "ui.screen === 'home'"); tippe(a, akt('resumepaused', k=0)); warte13(z, '!!store.game'); z.evaluate(f'() => {{ window.taub = {json.dumps(taub)}; }}')
            z.locator('[data-name="0"]').tap(); z.keyboard.type('Mi'); z.evaluate("() => { document.activeElement.id = 'feld13'; }"); runde13(a); z.keyboard.type('ra'); tippe(a, akt('menu')); tippe(a, akt('theme')); z.keyboard.type('bel')
            yield soll13(z.evaluate("[document.activeElement.id, document.activeElement.value]"), ['feld13', 'Mirabel'], 'dasselbe Eingabefeld ist aktiv'); warte13(z, "document.documentElement.dataset.theme === 'light'", 'das Aussehen zieht mit')
            for k, x in [(1, 'Nils'), (2, 'Olga')]: z.locator(f'[data-name="{k}"]').tap(); z.keyboard.type(x)
            zur13(a); tippe(a, akt('resume')); runde13(a); vorher = sp13(a)['game']; tippe(z, akt('start'))
            if taub: yield soll13(z.evaluate("[ui.screen, ...store.setup.players.map(p => p.name)]"), ['setup', 'Mirabel', 'Nils', 'Olga'], 'der erste Tipp zählt nicht, die Namen bleiben'); tippe(z, akt('start'))
            s = sp13(z); yield soll13([p['name'] for p in s['game']['players']], ['Mirabel', 'Nils', 'Olga'], 'Namen im neuen Spiel'); yield soll13(any(g == vorher for g in s['paused']), True, 'das Spiel aus Fenster 1 steht mit allen Runden unter „Unterbrochen“')
        return tun
    for taub in (False, True): fall13(f'AK-8: Namen tippen, während Fenster 1 spielt und umstellt{", ohne Meldung vom Browser" if taub else ""}', ak8(taub), LAUF)
    def zwei_anlegen(a, z):
        tippe(z, akt('newgame')); tippe(a, akt('newgame')); z.locator('[data-name="0"]').tap(); z.keyboard.type('Zoe'); tippe(a, akt('ed', v='extreme')); a.locator('[data-name="0"]').tap(); a.keyboard.type('Adam'); z.keyboard.type('y')
        for pg, soll in [(a, ['extreme', 'Adam']), (z, ['classic', 'Zoey'])]: yield soll13(pg.evaluate('[store.setup.edition, store.setup.players[0].name]'), soll, 'jedes Fenster behält seine Angaben')
    fall13('AK-8: zwei Fenster legen gleichzeitig ein Spiel an', zwei_anlegen)

    # AK-9 bis AK-11: Der Speicher des Browsers ist wirklich voll, gefüllt bis auf das letzte Zeichen
    FUELLE = "() => { let n = 4194304, k = 0; while (n >= 1) { try { localStorage.setItem('fremd' + k, 'x'.repeat(n)); k++; } catch (e) { n = Math.floor(n / 2); } } return k; }"
    LEERE = "() => Object.keys(localStorage).filter(k => k.startsWith('fremd')).forEach(k => localStorage.removeItem(k))"
    HINWEIS = "() => [...document.querySelectorAll('.nots')].map(e => { const r = e.getBoundingClientRect(), n = document.querySelector('#app .top').getBoundingClientRect(); return [r.width > 0, r.top + scrollY >= 0, r.bottom <= n.top, e.innerText.includes('nicht gespeichert'), e.innerText.includes('verloren'), e.querySelectorAll('[data-act=\"export\"]').length]; })"
    GUT13 = [[True, True, True, True, True, 1]]
    def ak9(a):
        a.evaluate("() => { store.game.players[0].name = 'Anna'; window.meldungen = 0; new MutationObserver(l => l.forEach(m => m.addedNodes.forEach(n => { if (n.className && n.className.startsWith('toast')) window.meldungen++; }))).observe(document.body, { childList: true }); }")
        yield soll13(a.evaluate(HINWEIS), [], 'vorher kein Hinweis'); a.evaluate(FUELLE); runde13(a, runden=2); yield soll13(a.evaluate(HINWEIS), GUT13, 'im Spiel: ein Hinweis, oben, verdeckt nichts, mit Text und Knopf')
        for x in ['tab', 'home', 'resume']: tippe(a, akt(x)); yield soll13(a.evaluate(HINWEIS), GUT13, f'nach {x}')
        yield soll13(a.evaluate('meldungen'), 0, 'keine Meldung bei jedem Tipp'); yield soll13(fertig13(sp13(a)['game']) < 3, True, 'der Speicher ist wirklich voll')
        with a.expect_download() as datei: tippe(a, '#hinweis ' + akt('export'))
        text = Path(datei.value.path()).read_bytes(); g = a.evaluate('store.game'); yield soll13([fertig13(g), json.loads(text)['game'] == g], [3, True], 'AK-10: die Datei enthält auch die nicht gespeicherten Runden'); yield soll13(a.evaluate(HINWEIS), GUT13, 'nach dem Sichern steht der Hinweis weiter da')
        frisch = fenster13(n=1)[0]; frisch.set_input_files('#importfile', {'name': 's.json', 'mimeType': 'application/json', 'buffer': text}); warte13(frisch, '!!store.game', 'AK-10: einspielen'); yield soll13(sp13(frisch)['game'] == g, True, 'AK-10: in einem frischen Browser ist alles da'); frisch.context.close()
        a.evaluate(LEERE); tippe(a, akt('inc', i=1)); yield soll13(a.evaluate(HINWEIS), [], 'AK-11: der Hinweis verschwindet von selbst'); g = a.evaluate('store.game'); helfer13(a); yield soll13([a.evaluate('store.game') == g, fertig13(g)], [True, 3], 'AK-11: nach dem Neuladen ist alles da')
    fall13('AK-9 bis AK-11: voller Speicher: Hinweis einmal oben, Sicherung vollständig, Hinweis geht von selbst', ak9, LAUF, 1)
    GESPERRT = "Object.defineProperty(window, 'localStorage', { get() { throw new DOMException('gesperrt', 'SecurityError'); } });"
    def gesperrt13(a):
        tippe(a, akt('newgame')); tippe(a, akt('start')); runde13(a, runden=2); yield soll13(a.evaluate(HINWEIS), GUT13, 'Hinweis steht da'); yield soll13(fertig13(a.evaluate('store.game')), 2, 'die App bleibt spielbar')
    fall13('Speichern ganz gesperrt: Hinweis wie bei vollem Speicher, die App bleibt spielbar', gesperrt13, n=1, vor=GESPERRT)
    def beide_voll(a, z):
        z.evaluate('() => { window.voll = true; }'); runde13(z, runden=2); runde13(a); warte13(z, "document.querySelectorAll('[data-act=\"ladestand\"]').length === 1", 'der Hinweis nennt beide Wege'); yield soll13('anderen Fenster' in meldung13(z), True, 'Meldung')
        yield soll13([fertig13(z.evaluate('store.game')), fertig13(sp13(z)['game'])], [3, 2], 'die Runden aus Fenster 2 sind noch da, der gespeicherte Stand auch'); z.evaluate('() => { window.voll = false; }'); tippe(z, akt('inc', i=1)); yield soll13([z.evaluate('store.game.rounds[3].bids[1]'), fertig13(sp13(z)['game'])], [1, 2], 'Fenster 2 bleibt spielbar und überschreibt nichts')
        with z.expect_download() as datei: tippe(z, '#hinweis ' + akt('export'))
        yield soll13(fertig13(json.loads(Path(datei.value.path()).read_bytes())['game']), 3, 'die Sicherung enthält sie'); tippe(z, akt('ladestand')); yield soll13([fertig13(z.evaluate('store.game')), z.evaluate(HINWEIS), z.evaluate('store.game') == sp13(a)['game']], [2, [], True], '„Anderen Stand laden“ übernimmt den gespeicherten Stand'); tippe(z, akt('inc', i=1)); yield soll13(sp13(z)['game']['rounds'][2]['bids'][1], 1, 'danach speichert Fenster 2 wieder')
    fall13('Voller Speicher und zwei Fenster: Nicht gespeicherte Runden verschwinden nicht von selbst', beide_voll, LAUF)
    def nur_einstellung(a, z):
        z.evaluate('() => { window.voll = true; }'); menue13(z, 'theme'); yield soll13(z.evaluate(HINWEIS), GUT13, 'Hinweis'); runde13(a); warte13(z, 'store.game.current === 2', 'ohne eigene Runden übernimmt Fenster 2 den neuen Stand'); yield soll13(z.evaluate(HINWEIS), [], 'Hinweis weg')
    fall13('Voller Speicher, aber keine Runde offen: Fenster 2 übernimmt den neuen Stand', nur_einstellung, LAUF)
    # Tippflächen, Kontrast und Breite des Hinweises, dazu die Bilder für die Übergabe
    for breite in (390, 320):
        for thema in ('light', 'dark'):
            def aussehen(a, z):
                def bild13(pg, n):
                    if BILDER: BILDER.mkdir(parents=True, exist_ok=True); pg.wait_for_timeout(400); pg.screenshot(path=str(BILDER / f'wb009_{thema}_{breite}_{n}.png'))
                def sauber13(pg, wo): return [f'{wo}: {x}' for x in pg.evaluate('blass12()') + pg.evaluate('w => klein12(w)', 44 if breite >= 390 else 38) + ([] if pg.evaluate('document.documentElement.scrollWidth <= innerWidth') else ['zu breit'])]
                z.evaluate('() => { window.taub = true; }'); runde13(a); tippe(z, akt('tab', v='table')); bild13(z, 'ak4_meldung'); k = z.locator('.toast').evaluate('t => { const r = t.getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth && t.scrollWidth <= t.clientWidth + 1 && r.top >= document.querySelector("#app .top").getBoundingClientRect().bottom && r.bottom < document.querySelector("#app .pl").getBoundingClientRect().top; }'); yield soll13(k, True, 'Meldung ganz lesbar, zwischen Kopfzeile und Spielern'); ruhig13(z)
                a.evaluate('() => { window.voll = true; }'); runde13(a); bild13(a, 'hinweis_spiel'); yield from sauber13(a, 'Hinweis im Spiel'); yield soll13(a.locator('#hinweis button').bounding_box()['height'] >= 44, True, 'Knopf mindestens 44 px hoch'); zur13(a); bild13(a, 'hinweis_start'); yield from sauber13(a, 'Hinweis auf der Startseite')
                yield soll13(a.locator('#hinweis').get_attribute('role'), 'alert', 'Vorleseprogramme melden den Hinweis'); z.evaluate('() => { window.taub = false; }'); tippe(z, akt('inc', i=0)); warte13(a, 'getrennt'); ruhig13(a); bild13(a, 'hinweis_zwei_fenster'); yield from sauber13(a, 'Hinweis bei zwei Fenstern')
                z.evaluate('() => { window.taub = false; }'); a.evaluate('() => { window.voll = false; }'); tippe(a, akt('ladestand')); tippe(a, akt('resume')); menue13(a, 'finishnow', 'dofinish'); warte13(z, "ui.screen === 'home'"); bild13(z, 'ak3_meldung'); k = z.locator('.toast').evaluate('t => { const r = t.getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth && t.scrollWidth <= t.clientWidth + 1; }'); yield soll13(k, True, 'Meldung ganz lesbar')
            fall13(f'AK-9: Hinweis und Meldungen lesbar, Knöpfe groß genug, {breite} px, {thema}', aussehen, LAUF, 2, thema, breite)

    # Randfälle
    def zurueck13(ereignis):
        def tun(a, z): z.evaluate('() => { window.taub = true; }'); runde13(a, runden=2); z.evaluate(ereignis); yield soll13([z.evaluate('store.game.current'), z.evaluate('runde9()') == a.evaluate('runde9()')], [3, True], 'zeigt den neuen Stand')
        return tun
    fall13('Fenster 2 kommt aus dem Hintergrund: neuer Stand ohne Tipp', zurueck13("() => { document.dispatchEvent(new Event('visibilitychange')); }"), LAUF)
    fall13('Fenster 2 kommt über „Zurück“ wieder: neuer Stand ohne Tipp', zurueck13("() => { window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true })); }"), LAUF)
    def gewertet(taub):
        def tun(a, z):
            runde13(a, weiter=False); warte13(z, '!!ui.sheet'); z.evaluate(f'() => {{ window.taub = {json.dumps(taub)}; }}'); tippe(a, '#layer ' + akt('next')); runde13(a)
            if taub: tippe(z, '#layer ' + akt('next'))
            warte13(z, 'store.game.current === 3 && !ui.sheet', 'Fenster 2 steht in Runde 4'); yield soll13([sp13(z)['game']['current'], fertig13(sp13(z)['game'])], [3, 3], 'gespeichert')
        return tun
    for taub in (False, True): fall13(f'„Runde gewertet“ in beiden Fenstern offen: Fenster 2 springt nicht zurück{", erst beim Tippen bemerkt" if taub else ""}', gewertet(taub), LAUF)
    def verdeckt13(taub):
        def tun(a, z):
            tippe(z, akt('pass', i=0)); tippe(z, akt('passshow')); z.evaluate(f'() => {{ window.taub = {json.dumps(taub)}; }}'); tippe(a, akt('pass', i=1)); tippe(a, akt('passshow')); tippe(a, akt('passset', v=2))
            if taub: tippe(z, '#layer ' + akt('passset', v=1))
            warte13(z, '!ui.sheet && !document.querySelector(".full")', 'die Vorhersage schließt sich'); yield soll13(bool(meldung13(z)), True, 'Meldung'); g = sp13(z)['game']['rounds'][1]; yield soll13([g['bids'][1], g['tipped']], [2, [False, True, False]], 'nur der Tipp aus Fenster 1 zählt'); yield soll13(z.evaluate("[...document.querySelectorAll('#app .pl')].some(e => /[^.\\d]2(?!\\d| Karten)/.test(e.innerText.replace(/\\d+\\.|-?\\d+ Pkt\\./g, '')))"), False, 'keine Ansage zu sehen')
        return tun
    for taub in (False, True): fall13(f'Verdeckte Vorhersage in Fenster 2 schließt sich, ohne eine Ansage zu zeigen{", erst beim Tippen bemerkt" if taub else ""}', verdeckt13(taub), "{ game: { ...partie(1, { laeuft: true, runden: 1 }), bidMode: 'hidden' } }")
    def letzte(taub):
        def tun(a, z):
            runde13(a, weiter=False); warte13(z, '!!ui.sheet'); z.evaluate(f'() => {{ window.taub = {json.dumps(taub)}; }}'); tippe(a, '#layer ' + akt('next'))
            if taub: tippe(z, '#layer ' + akt('next'))
            warte13(z, "ui.screen === 'home'"); s = sp13(z); yield soll13([len(s['history']), s['game'], len(z.evaluate('start9().verlauf'))], [1, None, 1], 'das Spiel steht einmal im Verlauf')
        return tun
    for taub in (False, True): fall13(f'Letzte Runde in beiden Fenstern: ein Eintrag im Verlauf{", erst beim Tippen bemerkt" if taub else ""}', letzte(taub), "{ game: partie(1, { laeuft: true, runden: 19 }) }")
    def altes_spiel(a, z):
        zur13(z); tippe(z, akt('viewhist', k=1)); vorher = z.evaluate('ende9()'); runde13(a); warte13(z, 'store.game.current === 3'); yield soll13([z.evaluate('ui.screen'), z.evaluate('ende9()') == vorher, meldung13(z)], ['end', True, ''], 'das alte Spiel bleibt offen')
        zur13(a); tippe(a, akt('clearhist')); tippe(a, akt('doclear')); warte13(z, '!store.history.length'); yield soll13([z.evaluate('ui.screen'), z.evaluate('ende9()') == vorher], ['end', True], 'auch wenn der Verlauf geleert ist'); tippe(z, akt('leaveend')); yield soll13([len(sp13(z)['history']), len(z.evaluate('start9().verlauf'))], [0, 0], 'der Eintrag kommt nicht zurück')
    fall13('Altes Spiel in Fenster 2 bleibt offen', altes_spiel, GANZ)
    def eingespielt(a, z):
        text = a.evaluate("sicherung({ history: viele(50, 54), paused: viele(60, 62, { laeuft: true }) })"); a.set_input_files('#importfile', {'name': 's.json', 'mimeType': 'application/json', 'buffer': text.encode()}); warte13(z, 'store.history.length === 7'); yield soll13(z.evaluate('partien(store)') == a.evaluate('partien(store)'), True, 'Fenster 2 hat alle Spiele')
    fall13('Sicherung in Fenster 1 eingespielt: Fenster 2 übernimmt alle Spiele', eingespielt, GANZ)
    def hell13(a, z): menue13(a, 'theme'); warte13(z, "document.documentElement.dataset.theme === 'light'"); yield soll13([meldung13(z), z.evaluate('ui.screen')], ['', 'game'], 'ohne Meldung')
    fall13('Hell und dunkel umgestellt: Fenster 2 zieht mit, ohne Meldung', hell13, LAUF)
    def unlesbar(wie):
        def tun(a, z): vorher = z.evaluate('JSON.stringify(store)'); a.evaluate(wie); z.wait_for_timeout(150); yield soll13(z.evaluate('JSON.stringify(store)') == vorher, True, 'Fenster 2 behält seinen Stand'); tippe(z, akt('tab', v='table')); yield soll13([z.evaluate('ui.tab'), sp13(z)['game'] == json.loads(vorher)['game'], meldung13(z)], ['table', True, ''], 'und speichert ihn beim nächsten Tipp wieder')
        return tun
    for was, wie in [('leer', '() => localStorage.clear()'), ('kein JSON', "() => localStorage.setItem('wizard-block-v1', '{\"game\":')"), ('null', "() => localStorage.setItem('wizard-block-v1', 'null')"), ('ohne Verlauf', "() => localStorage.setItem('wizard-block-v1', '{\"history\":5}')")]: fall13(f'Speicher unlesbar oder leer ({was}): Das offene Fenster verliert nichts', unlesbar(wie), LAUF)
    def drei(a, z, d):
        d.evaluate('() => { window.taub = true; }'); runde13(a); warte13(z, 'store.game.current === 2'); runde13(z); warte13(a, 'store.game.current === 3'); tippe(d, akt('home')); yield soll13([d.evaluate('store.game.current'), d.evaluate('ui.screen')], [3, 'game'], 'Fenster 3 übernimmt'); runde13(d); warte13(a, 'store.game.current === 4'); warte13(z, 'store.game.current === 4')
        yield soll13([x.evaluate('runde9()') == a.evaluate('runde9()') for x in (z, d)] + [fertig13(sp13(a)['game'])], [True, True, 4], 'alle drei zeigen dasselbe')
    fall13('Drei Fenster, abwechselnd gespielt', drei, LAUF, 3)
    def notiz13(a, z):
        zur13(z); tippe(z, akt('settings')); tippe(z, akt('feedback')); z.locator('#fbtext').tap(); z.keyboard.type('Beim Werten '); runde13(a); warte13(z, 'store.game.current === 3'); z.keyboard.type('ruckelt es'); yield soll13(z.evaluate("[document.activeElement.id, document.activeElement.value]"), ['fbtext', 'Beim Werten ruckelt es'], 'Text und Tastatur')
    fall13('Feedback in Fenster 2 tippen, während Fenster 1 spielt: Der Text bleibt', notiz13, GANZ)
    # AK-13: Gegenproben. Ein Fenster, das ungeprüft zurückschreibt, und eine App, die bei vollem Speicher schweigt, fallen auf.
    ALT13 = [('Fenster schreibt ungeprüft zurück', [("if (raw !== gelesen && raw !== neu && lesbar(raw))", 'if (false)'), ('if (abgleich(true)) return;', '')], lambda: [(ak1(True, [akt('tab', v='table')]), LAUF, 2), (ak5(True), "{ history: viele(10, 13), " + EVA + " }", 2)]), ('App schweigt bei vollem Speicher', [("'' : getrennt ?", "'' : true ? '' : getrennt ?")], lambda: [(ak9, LAUF, 1)])]
    for was, tausch, laeufe in ALT13:
        alt13 = seite; da = all(x in seite for x, _ in tausch); g13 = []
        for x, y in tausch: alt13 = alt13.replace(x, y)
        for tun, stand13, n13 in laeufe(): fall13('', tun, stand13, n13, html=alt13); g13.append(letzte13)
        ok(da and all(g13), f'AK-13: {was}: fällt auf ({(g13[0] or ["nichts"])[0][:110]})')
    # 14. Alle Spiele erreichbar, alle Sieger genannt (WB-007)
    BAU14 = """() => {
      const text = (e, s) => { const x = s ? e.querySelector(s) : e; return x ? x.textContent.replace(/\\s+/g, ' ').trim() : null; }; window.text14 = text;
      // Beendetes oder laufendes Spiel, in dem genau die ersten „vorne“ Spieler gleichauf vorn liegen
      window.gleichauf = (nr, namen, vorne, o = {}) => { const g = partie(nr, Object.assign({ namen }, o)); if (g.finished) g.finished = g.created + nr * 864e5;
        g.rounds.forEach(r => { if (!r.done) return; if (o.edition === 'extreme') r.ex.c = r.ex.c.map((_, i) => i < vorne ? 0 : 2); else { r.bids = r.bids.map(() => 0); r.tricks = r.tricks.map((_, i) => i < vorne ? 0 : 1); } }); return g; };
      window.reihe14 = n => Array.from({ length: n }, (_, k) => gleichauf(n - k, ['S' + (n - k), 'Bo', 'Cem'], 1)); // neueste zuerst, jedes mit eigenem Sieger
      window.frei14 = e => { if (!e) return false; const r = e.getBoundingClientRect(), w = document.getElementById('adbar').getBoundingClientRect(); return r.height > 0 && r.top >= 0 && r.bottom <= (w.height ? w.top : innerHeight); };
      window.knoepfe14 = () => [...document.querySelectorAll('#app [data-act="alle"], #app [data-act="weniger"]')].map(e => text(e));
      window.liste14 = () => [...document.querySelectorAll('#app [data-act="viewhist"]')].map(e => text(e, '.t').replace(/ gewinnt$/, ''));
      window.hin14 = s => { document.querySelector(s).scrollIntoView({ block: 'center', behavior: 'instant' }); return [scrollY, document.querySelector(s).getBoundingClientRect().top]; };
      window.lage14 = s => { const e = document.querySelector(s); return e ? [scrollY, e.getBoundingClientRect().top] : null; };
      // Was seitlich nicht stimmt: Breite der Seite, Kacheln, Zeilen
      window.breite14 = () => { const f = [], k = [...document.querySelectorAll('#app .hero .kpis > div')].map(e => e.getBoundingClientRect()), h = document.querySelector('#app .hero').getBoundingClientRect(), b = document.createRange();
        if (document.documentElement.scrollWidth > innerWidth) f.push('Seite ist ' + document.documentElement.scrollWidth + ' px breit');
        if (k.length && Math.max(...k.map(r => r.width)) - Math.min(...k.map(r => r.width)) > .5) f.push('Kacheln ungleich breit: ' + k.map(r => Math.round(r.width))); if (k.some(r => r.left < h.left || r.right > h.right - 10)) f.push('Kachel ragt heraus');
        document.querySelectorAll('#app .hero .kpis b').forEach(e => { b.selectNodeContents(e); const r = b.getBoundingClientRect(), q = e.parentElement.getBoundingClientRect(), s = getComputedStyle(e), zu = r.width > e.getBoundingClientRect().width + .1;
          if (zu && (/gleichauf|&/.test(e.textContent) || s.textOverflow !== 'ellipsis' || s.overflowX !== 'hidden')) f.push('Kachel schneidet „' + e.textContent + '“ ab'); if (!zu && (r.left < q.left || r.right > q.right)) f.push('Text ragt aus der Kachel'); });
        document.querySelectorAll('#app [data-act="viewhist"]').forEach(e => { const t = e.querySelector('.t'), z = parseFloat(getComputedStyle(t).lineHeight) || 19, r = e.querySelector('.r').getBoundingClientRect(), q = e.getBoundingClientRect(); b.selectNodeContents(t); const voll = b.getBoundingClientRect().height;
          const zeilen = Math.round(t.getBoundingClientRect().height / z); if (zeilen > 2) f.push(zeilen + ' Zeilen Namen'); if (voll > t.getBoundingClientRect().height + 3 && getComputedStyle(t).webkitLineClamp !== '2') f.push('abgeschnitten ohne …'); if (r.right > q.right || r.left < t.getBoundingClientRect().right) f.push('Punkte liegen falsch'); });
        return [...new Set(f)]; };
      // Text unten im Bogen: berührt keinen Balken und bleibt in der Zeichnung
      window.bogen14 = () => { const t = [...document.querySelectorAll('#app .hero .gauge text')].pop(), k = t.getBBox(), f = [], m = t.getScreenCTM();
        document.querySelectorAll('#app .hero .gauge .sg').forEach(e => { const zu = e.getScreenCTM().inverse().multiply(m); for (let x = 0; x <= 40; x++) for (const y of [177, 183, 188, 191.5]) { const p = new DOMPoint(k.x + k.width * x / 40, y).matrixTransform(zu); if (e.localName === 'path' ? e.isPointInStroke(p) : e.isPointInFill(p)) { f.push('Text liegt auf einem Balken'); return; } } });
        if (k.x < 0 || k.x + k.width > 300) f.push('Text ragt aus der Zeichnung'); return [text(t), [...new Set(f)].join()]; };
    }"""
    def hier14(tun):  # Hilfen laden und auf die Startseite gehen, dann der Ablauf
        def lauf(*alle):
            for pg in alle: pg.evaluate(BAU14)
            heim(alle[0]); yield from tun(*alle)
        return lauf
    def fall14(was, tun, stand, n=1, **o):  # stand darf die Hilfen aus BAU14 nutzen
        fall13(was, hier14(tun), f'(({BAU14})(), {stand})', n, **o)
    zeile14 = lambda k: '#app ' + akt('viewhist', k=k); alle14, weniger14 = '#app ' + akt('alle'), '#app ' + akt('weniger')
    def namen14(n, bis=None): return [f'S{k}' for k in range(n, 0, -1)][:bis]
    LANG14 = ['Maximiliane-Sofi', 'Bartholomäus-Jan', 'Friederike-Luise']; BREIT14 = ['W' * 16, 'M' * 16]

    # AK-1 bis AK-3: 25 Zeilen, der Knopf nennt die echte Zahl, auf und wieder zu ohne Sprung
    def auf_zu(n):
        def tun(a):
            yield soll13(a.evaluate('liste14()'), namen14(n, 25), 'zu'); yield soll13(a.evaluate('knoepfe14()'), [f'Alle {n} Spiele anzeigen'] if n > 25 else [], 'Knopf')
            if n <= 25: return
            vorher = a.evaluate('s => hin14(s)', alle14); letzte = a.evaluate('s => lage14(s)', zeile14(24)); tippe(a, alle14); yield soll13(a.evaluate('s => lage14(s)', zeile14(24)), letzte, 'die Ansicht springt nicht'); yield soll13(a.evaluate('scrollY'), vorher[0], 'Stelle')
            yield soll13(a.evaluate('liste14()'), namen14(n), 'aufgeklappt'); yield soll13(a.evaluate('knoepfe14()'), ['Weniger anzeigen'], 'Knopf aufgeklappt'); yield soll13(a.evaluate("document.querySelector('#app').lastElementChild.dataset.act"), 'weniger', 'der Knopf steht am Ende')
            a.evaluate('s => hin14(s)', weniger14); tippe(a, weniger14); yield soll13([a.evaluate('liste14()'), a.evaluate('knoepfe14()'), a.evaluate('s => frei14(document.querySelector(s))', alle14)], [namen14(n, 25), [f'Alle {n} Spiele anzeigen'], True], 'wieder zu, Knopf im Bild')
            tippe(a, alle14); a.reload(); a.evaluate(BAU14); heim(a); yield soll13(len(a.evaluate('liste14()')), 25, 'nach dem Neustart zu'); yield soll13('alle' in sp13(a), False, 'nicht gespeichert')
        return tun
    for n in (0, 1, 25, 26, 60, 200): fall14(f'WB-007, AK-1 bis AK-3: {n} beendete Spiele', auf_zu(n), f'{{ history: reihe14({n}) }}')
    fall14('WB-007, AK-1 bis AK-3: 60 Spiele bei 320 px, ohne Werbefläche, mit laufendem und unterbrochenem Spiel', auf_zu(60), "{ history: reihe14(60), premiumTest: true, game: partie(900, { laeuft: true }), " + EVA + " }", breite=320, hoehe=568, thema='light')

    # AK-4 und AK-5: Jede Zeile öffnet ihr Spiel, zurück geht es an dieselbe Stelle
    def hin_und_zurueck(offen, zeilen, n=60):
        def tun(a):
            if offen: tippe(a, alle14)
            for nr, k in enumerate(zeilen):
                stelle14 = a.evaluate('s => hin14(s)', zeile14(k)); tag = a.evaluate("s => text14(document.querySelector(s), '.s').split(' · ').pop()", zeile14(k)); punkte14 = a.evaluate("s => text14(document.querySelector(s), '.r')", zeile14(k)); tippe(a, zeile14(k))
                e = a.evaluate('ende9()'); yield soll13([e['sieger'], str(e['punkte']), a.evaluate("text14(document, '#app .top .title').split(' · ').pop()"), sorted(x[1] for x in e['liste'])], [f'S{n - k}', punkte14, tag, sorted([f'S{n - k}', 'Bo', 'Cem'])], f'Zeile {k + 1} öffnet ihr Spiel')
                yield soll13(a.evaluate('scrollY'), 0, 'das Spiel beginnt oben'); tippe(a, '#app .ibtn' + akt('leaveend') if nr % 2 else '#app .btn' + akt('leaveend'))
                yield soll13([len(a.evaluate('liste14()')), a.evaluate('s => lage14(s)', zeile14(k)), a.evaluate('s => frei14(document.querySelector(s))', zeile14(k))], [n if offen else 25, stelle14, True], f'zurück an Zeile {k + 1}')
        return tun
    for br, ho, th, prem in ((390, 844, 'dark', 'false'), (320, 568, 'light', 'true')):
        fall14(f'WB-007, AK-4 und AK-5: aufgeklappt, sechs Zeilen hin und zurück, {br} px', hin_und_zurueck(True, [0, 24, 25, 40, 58, 59]), f'{{ history: reihe14(60), premiumTest: {prem} }}', breite=br, hoehe=ho, thema=th)
    fall14('WB-007, AK-5: zugeklappt bleibt zugeklappt', hin_und_zurueck(False, [0, 13, 24]), '{ history: reihe14(60) }')
    def beendet(a):
        tippe(a, alle14); a.evaluate('s => hin14(s)', zeile14(40)); tippe(a, zeile14(40)); tippe(a, akt('rematch')); a.evaluate('finishGame()'); tippe(a, '#app .btn' + akt('leaveend')); yield soll13([a.evaluate('scrollY'), a.evaluate('store.history.length')], [0, 61], 'die Startseite beginnt oben')
    fall14('WB-007, AK-5: Nach einem gerade beendeten Spiel beginnt die Startseite oben, auch nach einer Revanche', beendet, '{ history: reihe14(60) }')
    def verschoben(a, z):
        tippe(a, alle14); a.evaluate('s => hin14(s)', zeile14(40)); tippe(a, zeile14(40)); z.evaluate('finishGame()'); warte13(a, 'store.history.length === 61'); tippe(a, '#app .btn' + akt('leaveend')); yield soll13([a.evaluate('liste14()[41]'), a.evaluate('s => frei14(document.querySelector(s))', zeile14(41))], ['S20', True], 'dieselbe Partie ist im Bild')
        tippe(a, zeile14(41)); tippe(z, akt('leaveend')); tippe(z, akt('clearhist')); tippe(z, akt('doclear')); warte13(a, '!store.history.length'); tippe(a, '#app .btn' + akt('leaveend')); yield soll13([a.evaluate('ui.screen'), a.evaluate('liste14()'), a.evaluate('knoepfe14()')], ['home', [], []], 'auch wenn die Liste inzwischen leer ist')
    fall14('WB-007, AK-5: Ein anderes Fenster ergänzt oder leert die Liste, während ein altes Spiel offen ist', verschoben, "{ history: reihe14(60), game: gleichauf(900, ['Neu', 'Bo', 'Cem'], 1, { laeuft: true }) }", 2)
    def zuruecktaste(a):
        a.add_init_script("window.Capacitor = { isNativePlatform: () => true, getPlatform: () => 'android', Plugins: { App: { addListener: (n, f) => { if (n === 'backButton') window.taste14 = f; }, exitApp: () => { window.aus14 = true; } } } };")
        a.reload(); a.evaluate(BAU14); tippe(a, alle14); vorher = a.evaluate('s => hin14(s)', zeile14(45)); tippe(a, zeile14(45)); a.evaluate('taste14()'); yield soll13([a.evaluate('ui.screen'), len(a.evaluate('liste14()')), a.evaluate('s => lage14(s)', zeile14(45))], ['home', 60, vorher], 'wie das Haus oben')
        a.evaluate('() => scrollTo(0, 0)'); tippe(a, akt('newgame')); a.evaluate('() => scrollTo(0, 200)'); a.evaluate('taste14()'); yield soll13([a.evaluate('ui.screen'), a.evaluate('scrollY'), a.evaluate('!!window.aus14')], ['home', 0, False], 'aus „Neues Spiel“ nach oben'); a.evaluate('taste14()'); yield soll13(a.evaluate('!!window.aus14'), True, 'auf der Startseite schließt sie die App')
    fall14('WB-007, AK-5: Die Zurück-Taste der Hülle (nachgestellt) verhält sich wie das Haus', zuruecktaste, '{ history: reihe14(60) }')

    # Randfälle der Liste
    def leeren(a): tippe(a, alle14); a.evaluate('() => scrollTo(0, 0)'); tippe(a, akt('clearhist')); tippe(a, '#layer ' + akt('doclear')); yield soll13([a.evaluate('liste14()'), a.evaluate('knoepfe14()'), a.get_by_text('Abgeschlossene Spiele erscheinen hier.').count()], [[], [], 1], 'leer ohne Knopf')
    fall14('WB-007: „Leeren“ bei aufgeklappter Liste', leeren, '{ history: reihe14(60) }')
    def eingespielt14(a):
        tippe(a, alle14); yield soll13(spiele_ein(a, 'sicherung({ history: reihe14(110).slice(0, 50) })'), '50 Spiele wiederhergestellt', 'Meldung'); yield soll13([a.evaluate('liste14()'), a.evaluate('knoepfe14()')], [namen14(110), ['Weniger anzeigen']], 'aufgeklappt'); a.evaluate('s => hin14(s)', weniger14); tippe(a, weniger14); yield soll13(a.evaluate('knoepfe14()'), ['Alle 110 Spiele anzeigen'], 'Zahl im Knopf')
    fall14('WB-007: Sicherung einspielen bei aufgeklappter Liste', eingespielt14, '{ history: reihe14(60) }')

    # AK-6 bis AK-10: Gleichstand in Zeile, Kachel und Bogen. {Namen: Spiele} -> Zeilen, Kachel, Text im Bogen
    def g14(namen, vorne, nr=1, **o): return f"gleichauf({nr}, {json.dumps(namen)}, {vorne}, {json.dumps(o)})"
    EBC, ZEHN = ['Eva', 'Bo', 'Cem'], NAMEN
    STAENDE14 = [  # was, Verlauf, laufendes Spiel, Zeilen, Kachel (Liste: eine davon), Bogen
        ('ein Sieger', [g14(EBC, 1)], '', ['Eva gewinnt'], 'Eva', None),
        ('zwei Sieger', [g14(EBC, 2)], '', ['Eva & Bo gewinnen'], 'Eva & Bo', None),
        ('ein geteilter und ein eigener Sieg', [g14(EBC, 2, 2), g14(['Bo', 'Eva', 'Cem'], 1)], '', ['Eva & Bo gewinnen', 'Bo gewinnt'], 'Bo', None),
        ('je ein eigener Sieg', [g14(EBC, 1, 2), g14(['Bo', 'Eva', 'Cem'], 1)], '', ['Eva gewinnt', 'Bo gewinnt'], 'Eva & Bo', None),
        ('drei Sieger', [g14(EBC, 3)], '', ['Eva & Bo & Cem gewinnen'], '3 gleichauf', None),
        ('zehn Sieger', [g14(ZEHN, 10, runden=6)], '', [' & '.join(ZEHN) + ' gewinnen'], '10 gleichauf', None),
        ('Extrem, wenig Punkte gewinnen', [g14(EBC, 2, edition='extreme')], '', ['Eva & Bo gewinnen'], 'Eva & Bo', None),
        ('gleicher Name zweimal auf Platz 1', [g14(['Eva', 'Eva', 'Bo'], 2, 2), g14(['Bo', 'Cem', 'Eva'], 1)], '', ['Eva & Eva gewinnen', 'Bo gewinnt'], 'Eva & Bo', None),
        ('Sonderzeichen', [g14(['<b>A</b>', 'B&amp;"', 'C'], 2)], '', ['<b>A</b> & B&amp;" gewinnen'], ['<b>A</b> & B&amp;"', '2 gleichauf'], None),
        ('Namen wie Wörter der Sprache', [g14(['__proto__', '7', 'constructor'], 1, 2), g14(['7', 'Bo', 'Cem'], 1)], '', ['__proto__ gewinnt', '7 gewinnt'], ['__proto__ & 7', '2 gleichauf'], None),
        ('ein langer Name', [g14(LANG14, 1)], '', [f'{LANG14[0]} gewinnt'], LANG14[0], None),
        ('zwei lange Namen', [g14(LANG14, 2)], '', [f'{LANG14[0]} & {LANG14[1]} gewinnen'], '2 gleichauf', None),
        ('zwei breite Namen', [g14(BREIT14 + ['C'], 2)], '', [f'{BREIT14[0]} & {BREIT14[1]} gewinnen'], '2 gleichauf', None),
        ('zehn lange Namen', [g14([x + 'nnnnnn-Lottaaaa' for x in 'ABCDEFGHIJ'], 10, runden=6)], '', None, '10 gleichauf', None),
        ('laufend, einer führt', [], g14(EBC, 1, laeuft=True), [], None, ['Eva führt']),
        ('laufend, zwei gleichauf', [], g14(EBC, 2, laeuft=True), [], None, ['Eva & Bo gleichauf']),
        ('laufend, drei gleichauf', [], g14(EBC, 3, laeuft=True), [], None, ['3 gleichauf']),
        ('laufend, zehn gleichauf', [], g14(ZEHN, 10, laeuft=True), [], None, ['10 gleichauf']),
        ('laufend, zwei lange Namen', [], g14(LANG14, 2, laeuft=True), [], None, ['2 gleichauf']),
        ('laufend, ein langer Name', [], g14(LANG14, 1, laeuft=True), [], None, 'Maximilian'),
        ('laufend, ein breiter Name', [], g14(BREIT14 + ['C'], 1, laeuft=True), [], None, 'WWW'),
        ('laufend, Extrem', [], g14(EBC, 2, laeuft=True, edition='extreme'), [], None, ['Eva & Bo gleichauf']),
        ('laufend, fünf Runden', [], g14(LANG14, 1, laeuft=True, mode='maximus'), [], None, 'Maximilian'),
        ('laufend, acht Runden und mehr', [], g14(['Anna-Lena', 'Bo', 'C'] + ['X', 'Y', 'Z'], 2, laeuft=True), [], None, ['Anna-Lena & Bo gleichauf', '2 gleichauf']),
        ('laufend, ohne Wertung', [], "(g => { g.rounds = [newRound(g, 0)]; g.current = 0; return g; })(partie(5, { laeuft: true }))", [], None, ['Noch keine Wertung'])]
    def stand14(verlauf, laeuft): return f'{{ history: [{", ".join(verlauf)}], game: {laeuft or "null"} }}'
    def zeigt(zeilen, kachel, bogen):
        def tun(a):
            ist = a.evaluate("[...document.querySelectorAll('#app [data-act=\"viewhist\"] .t')].map(e => text14(e))")
            if zeilen is not None: yield soll13(ist, zeilen, 'Zeilen')
            if kachel:
                k = a.evaluate("text14(document, '#app .hero .kpis > div:last-child b')"); yield soll13(k in kachel if isinstance(kachel, list) else k == kachel, True, f'Kachel zeigt „{k}“')
            if bogen:
                t, f = a.evaluate('bogen14()'); yield f; yield soll13(t in bogen if isinstance(bogen, list) else t.startswith(bogen) and t.endswith(' führt'), True, f'Bogen zeigt „{t}“')
            yield ', '.join(a.evaluate('breite14()'))
            if zeilen and len(zeilen) and ' & ' in zeilen[0]: tippe(a, zeile14(0)); yield soll13(a.evaluate('ende9().sieger') + ' gewinnen', zeilen[0], 'wie die Siegerseite')
        return tun
    for br, th in ((390, 'dark'), (320, 'light')):
        for was, verlauf, laeuft, zeilen, kachel, bogen in STAENDE14:
            if br == 320 and kachel == 'Eva & Bo': kachel = ['Eva & Bo', '2 gleichauf']
            fall14(f'WB-007, AK-6 bis AK-10: {was}, {br} px', zeigt(zeilen, kachel, bogen), stand14(verlauf, laeuft), breite=br, thema=th)
    def drehen(a):
        yield soll13(a.evaluate("text14(document, '#app .hero .kpis > div:last-child b')"), '2 gleichauf', 'schmal'); a.set_viewport_size({'width': 844, 'height': 390}); a.wait_for_timeout(150); yield soll13(a.evaluate("text14(document, '#app .hero .kpis > div:last-child b')"), 'Annika & Bert', 'quer'); yield ', '.join(a.evaluate('breite14()'))
        a.set_viewport_size({'width': 320, 'height': 844}); a.wait_for_timeout(150); yield soll13(a.evaluate("text14(document, '#app .hero .kpis > div:last-child b')"), '2 gleichauf', 'wieder schmal')
    fall14('WB-007, AK-8: Beim Drehen erscheint die passende Fassung', drehen, stand14([g14(['Annika', 'Bert', 'C'], 2)], ''), breite=320)

    # Beide Knöpfe: Tippfläche und Kontrast wie überall (WB-006)
    for th in ('dark', 'light'):
        for br in (390, 320):
            def gross(a):
                a.evaluate(BAU12); yield '' if lesbar12(a, 'Alle anzeigen') else 'Knopf zum Aufklappen'; tippe(a, alle14); yield '' if lesbar12(a, 'Weniger anzeigen') else 'Knopf zum Zuklappen'; yield ', '.join(a.evaluate('breite14()'))
            fall14(f'WB-007: Knöpfe sind groß und lesbar genug, {br} px, {th}', gross, '{ history: reihe14(27) }', breite=br, thema=th)

    # AK-12: Gegenproben. Fest 25 Zeilen und nur der erste Sieger fallen auf.
    ALT14 = [('Liste zeigt fest 25', ('ui.alle ? anz : HIST_KURZ', 'HIST_KURZ'), auf_zu(60), '{ history: reihe14(60) }'), ('Zeile nennt nur den ersten Sieger', ('esc(namen(erste))} ${', 'esc(erste[0].name)} ${'), zeigt(['Eva & Bo gewinnen'], None, None), stand14([g14(EBC, 2)], '')),
        ('Kachel zählt nur den ersten Sieger', ('new Set(vorn(hg)', 'new Set(vorn(hg).slice(0, 1)'), zeigt(None, 'Bo', None), stand14([g14(EBC, 2, 2), g14(['Bo', 'Eva', 'Cem'], 1)], '')), ('Bogen nennt nur den ersten', ('fuehrung(vorn(g))', 'fuehrung(vorn(g).slice(0, 1))'), zeigt([], None, ['Eva & Bo gleichauf']), stand14([], g14(EBC, 2, laeuft=True))),
        ('Zurück landet immer oben', ('window.scrollTo(0, z ? z.y : 0);\n  if (!z) return;', 'window.scrollTo(0, 0); return;'), hin_und_zurueck(True, [40]), '{ history: reihe14(60) }')]
    for was, (x, y), tun, stand in ALT14: fall14('', tun, stand, html=seite.replace(x, y)); ok(seite.count(x) == 1 and bool(letzte13), f'WB-007, AK-12: {was}: fällt auf ({(letzte13 or ["nichts"])[0][:110]})')
    # 15. Der Geber bleibt dieselbe Person, Premium wirbt nur mit Premium (WB-010)
    # Tisch führt neben dem Bildschirm eine eigene Liste mit Personen (Farbe und Name). Der Geber ist darin eine Person, kein Platz.
    BAU15 = """() => {
      const farbe = e => e.querySelector('.av').style.background, name = e => e.lastChild.textContent;
      window.tisch15 = () => ({ reihe: [...document.querySelectorAll('#app .prow')].map(e => [farbe(e), e.querySelector('input').value]), wahl: [...document.querySelectorAll('#app [data-act="dealer"]')].map(e => [farbe(e), name(e)]), an: [...document.querySelectorAll('#app [data-act="dealer"].on')].map(farbe) });
      window.gibt15 = () => (document.querySelector('#app .gmeta .pill') || { textContent: '' }).textContent.replace(/\\s+/g, ' ').trim();
      // Texte, die seitlich oder unten aus ihrer Karte ragen
      window.ragt15 = (karte, s) => { const k = document.querySelector(karte).getBoundingClientRect(), b = document.createRange(); return [...document.querySelectorAll(s)].filter(e => { b.selectNodeContents(e); return [...b.getClientRects()].some(r => r.left < k.left || r.right > k.right || r.bottom > k.bottom); }).map(e => e.textContent); };
    }"""
    MAX15 = {'classic': 10, 'jubi': 10, 'junior': 6, 'extreme': 5}
    class Tisch:
        def __init__(s, pg, namen=NAMEN[:4], geber=None):
            s.pg = pg; s.f = []; pg.evaluate(BAU15); waehle(pg, 'Klassik', len(namen), namen=namen); s.ed = 'classic'
            s.leute = [list(x) for x in pg.evaluate('tisch15().reihe')]; s.geber = s.leute[0]; s.pruef('zu Beginn')
            if geber is not None: s.gibt(geber)
        def wer(s): return s.leute.index(s.geber) if s.geber in s.leute else None
        def pruef(s, was):
            t = s.pg.evaluate('tisch15()'); wahl = [[f, n or f'Spieler {i + 1}'] for i, (f, n) in enumerate(s.leute)]
            for ist, soll, w in [(t['reihe'], s.leute, 'Mitspieler'), (t['wahl'], wahl, 'Auswahl'), (t['an'], [s.geber[0]], 'Geber')]:
                if ist != soll: s.f.append(f'{was}: {w} {ist} statt {soll}')
        def hoch(s, i): tippe(s.pg, akt('pup', i=i)); s.leute[i - 1], s.leute[i] = s.leute[i], s.leute[i - 1]; s.pruef(f'Platz {i + 1} nach oben')
        def weg(s, i):
            tippe(s.pg, akt('pdel', i=i)); fort = s.leute.pop(i)
            if fort is s.geber: s.geber = s.leute[i % len(s.leute)]  # es gibt die nächste Person, nach der letzten die erste
            s.pruef(f'Platz {i + 1} entfernt')
        def dazu(s, vorschlag=None):
            """Neue Person über den Knopf oder die Vorschlagszeile. Die Farbe vergibt die App, sie muss frei sein, solange es freie gibt."""
            tippe(s.pg, akt('padd') if vorschlag is None else akt('recent', v=vorschlag)); leer = next((p for p in s.leute if not p[1]), None)
            if vorschlag and leer: leer[1] = vorschlag
            else: s.leute.append([s.pg.evaluate('tisch15().reihe.pop()[0]'), vorschlag or ''])
            s.pruef('jemand kommt dazu')
        def gibt(s, i): tippe(s.pg, akt('dealer', i=i)); s.geber = s.leute[i]; s.pruef(f'Platz {i + 1} als Geber gewählt')
        def version(s, ed):
            tippe(s.pg, akt('ed', v=ed)); s.ed = ed; del s.leute[MAX15[ed]:]
            if not any(p is s.geber for p in s.leute): s.geber = s.leute[0]
            s.pruef(f'Spielversion {ed}')
        def heisst(s, i, name): tippe(s.pg, f'[data-name="{i}"]'); s.pg.keyboard.press('Control+A'); s.pg.keyboard.press('Delete'); s.pg.keyboard.type(name); s.leute[i][1] = name; s.pruef(f'Platz {i + 1} umbenannt')
        def spiele(s, art='Klassik', runden=2, pm=False, saat=50):
            """Starten und auf der Rundenseite nachsehen: Reihenfolge, Marke „Geber“, Punkte, jede Runde gibt die nächste Person"""
            p = Partie(s.pg, art, len(s.leute), pm, next(i for i, x in enumerate(s.leute) if x is s.geber), saat); p.namen = [n or f'Spieler {i + 1}' for i, (_, n) in enumerate(s.leute)]; schalte(s.pg, akt('toggle', k='plusMinus'), pm) if not p.extreme and art != 'Junior' else None
            tippe(s.pg, akt('start'))
            for _ in range(runden):
                if not p.extreme: s.f.append(soll13(s.pg.evaluate('gibt15()').endswith(p.namen[p.geber(p.r)] + ' gibt'), True, f'Runde {p.r}: oben steht „{s.pg.evaluate("gibt15()")}“'))
                p.runde()
            s.f += p.f; return p
    def tisch(was, tun, stand='{}', **o):
        """Ein Ablauf beim Anlegen. tun bekommt die Seite und gibt die Fehler zurück."""
        fall13(was, tun, stand, 1, **o)
    def ab15(*schritte, **o):
        """Clara gibt, dann die Schritte (Name, Werte). Am Ende steht der Geber fest da."""
        def tun(a):
            t = Tisch(a, o.get('namen', NAMEN[:4]), o.get('geber', 2))
            for name, *werte in schritte: getattr(t, name)(*werte)
            yield from t.f
            if 'ende' in o: yield soll13(a.evaluate("[...document.querySelectorAll('#app [data-act=\"dealer\"].on')].map(e => e.lastChild.textContent)"), [o['ende']], 'markiert')
        return tun
    # AK-1 bis AK-4
    for i in (0, 1, 3): tisch(f'WB-010, AK-1: Clara gibt, {NAMEN[i]} wird entfernt', ab15(('weg', i), ende='Clara'))
    for i in (1, 2, 3): tisch(f'WB-010, AK-2: Clara gibt, {NAMEN[i]} rückt nach oben', ab15(('hoch', i), ende='Clara'))
    tisch('WB-010, AK-2: Clara gibt und rückt bis ganz nach oben, danach die anderen an ihr vorbei', ab15(('hoch', 2), ('hoch', 1), ('hoch', 1), ('hoch', 3), ('hoch', 2), ('hoch', 1), ende='Clara'))
    tisch('WB-010, AK-3: Clara gibt und wird entfernt', ab15(('weg', 2), ende='Dora')); tisch('WB-010, AK-3: Dora gibt und wird entfernt', ab15(('weg', 3), geber=3, ende='Anna'))
    for i in (1, 2, 3): tisch(f'WB-010, AK-4: Kein Geber gewählt, {NAMEN[i]} rückt nach oben', ab15(('hoch', i), geber=None, ende='Anna'))
    # AK-5: in jeder Spielversion umsortiert, entfernt, gestartet und gespielt
    def gespielt(art, n, ed):
        def tun(a):
            t = Tisch(a, NAMEN[:n + 1], 2); t.hoch(3); t.weg(0); t.hoch(2); t.version(ed) if ed != 'classic' else None
            if art in ('Einfarbig', 'Maximus'): tippe(a, akt('mode', v=ARTEN[art][1]))
            if art in ('Verdeckter Tipp', 'Geheime Vorhersage'): tippe(a, akt('bidmode', v=ARTEN[art][2]))
            t.pruef('vor dem Start'); t.spiele(art, 3); yield from t.f
        return tun
    for art, n in [('Klassik', 4), ('Klassik', 9), ('Verdeckter Tipp', 4), ('Geheime Vorhersage', 3), ('Einfarbig', 4), ('Maximus', 5), ('Jubiläum', 6), ('Junior', 5), ('Extrem', 4)]: tisch(f'WB-010, AK-5: Umsortiert, dann gespielt: {art} mit {n} Spielern', gespielt(art, n, ARTEN[art][0]))
    # AK-6: Haben alle anderen 0 angesagt, ist bei einer Karte die 1 nur in der Auswahl des Gebers gesperrt
    def verboten(a):
        t = Tisch(a, NAMEN[:4], 2); t.hoch(2); t.weg(3); t.dazu(); t.heisst(3, 'Emil'); t.hoch(3); schalte(a, akt('toggle', k='plusMinus'), True); tippe(a, akt('start')); yield from t.f; zu = []
        for i in range(4):
            tippe(a, akt('pad', ctx='live', i=i, f='bids')); zu += [t.leute[i][1]] if a.evaluate("document.querySelector('#layer [data-act=\"padset\"][data-v=\"1\"]').disabled") else []; tippe(a, '#layer ' + akt('padset', v=0))
        yield soll13(zu, ['Clara'], 'die 1 ist gesperrt bei')
        g = t.leute.index(t.geber); tippe(a, akt('inc', i=g)); yield soll13(a.evaluate('s => wert9(s)', '.val' + akt('pad', i=g)), 0, 'Plus beim Geber'); tippe(a, akt('inc', i=(g + 1) % 4)); yield soll13(a.evaluate('s => wert9(s)', '.val' + akt('pad', i=(g + 1) % 4)), 1, 'Plus bei der nächsten Person')
    tisch('WB-010, AK-6: Nach dem Umsortieren ist die verbotene Zahl genau beim Geber gesperrt', verboten)
    # AK-7: Extrem nimmt höchstens fünf, Junior sechs
    for i in range(6): tisch(f'WB-010, AK-7: Sechs spielen, {NAMEN[i]} gibt, dann Extrem und zurück', ab15(('version', 'extreme'), ('version', 'classic'), namen=NAMEN[:6], geber=i, ende=NAMEN[i] if i < 5 else 'Anna'))
    for i in (5, 6, 9): tisch(f'WB-010, AK-7: Zehn spielen, {NAMEN[i]} gibt, dann Jubiläum und Junior', ab15(('hoch', 9), ('hoch', 1), ('version', 'jubi'), ('version', 'junior'), namen=NAMEN[:10], geber=i))
    # Randfälle
    tisch('WB-010: Dreimal hintereinander entfernen, jedes Mal den Geber', ab15(('weg', 3), ('weg', 3), ('weg', 3), namen=NAMEN[:6], geber=3, ende='Anna'))
    tisch('WB-010: Dreimal entfernen, mal davor, mal danach, mal den Geber', ab15(('weg', 0), ('weg', 4), ('weg', 2), namen=NAMEN[:6], geber=3, ende='Emil'))
    tisch('WB-010: Gleiche Namen, der Geber behält seine Farbe', ab15(('hoch', 2), ('hoch', 1), ('weg', 1), ('hoch', 2), namen=['Anna', 'Anna', 'Anna', 'Dora'], geber=2))
    tisch('WB-010: Leere Namen, „Spieler 3“ rückt nach oben und heißt „Spieler 2“', ab15(('hoch', 2), namen=[], geber=2, ende='Spieler 2'))
    def drei_spieler(a): t = Tisch(a, [], 1); yield soll13(a.locator('#app ' + akt('pdel')).count(), 0, 'Entfernen gibt es nicht'); t.hoch(1); t.hoch(2); t.hoch(2); yield from t.f
    tisch('WB-010: Drei Spieler, nur schieben', drei_spieler)
    def benannt(a): t = Tisch(a, ['Anna', 'Ben'], 1); t.dazu('Zoe'); t.dazu('Yan'); t.heisst(1, 'Benno'); t.hoch(3); t.hoch(1); t.dazu(); t.heisst(0, ''); t.dazu('Vera'); yield from t.f; yield soll13([t.geber[1], len(t.leute)], ['Vera', 5], 'am Ende')
    tisch('WB-010: Umbenennen, hinzufügen und Vorschlag antippen lassen die Markierung', benannt, "{ lastNames: ['Zoe', 'Yan', 'Vera'] }")
    def nochmal(a):
        t = Tisch(a, NAMEN[:4], 2); t.hoch(2); yield from t.f; t.spiele(runden=1); menue13(a, 'finishnow', 'dofinish'); tippe(a, '#app ' + akt('rematch')); yield soll13(a.evaluate('gibt15()').split(' ')[-2:], ['Ben', 'gibt'], 'Revanche: es gibt die nächste Person')
        tippe(a, akt('home')); tippe(a, akt('newgame')); yield soll13(a.evaluate("[...document.querySelectorAll('#app [data-act=\"dealer\"]')].map(e => e.classList.contains('on'))"), [True, False, False], 'neues Spiel: der erste Platz gibt')
    tisch('WB-010: Revanche und neues Spiel beginnen wie bisher', nochmal)
    def nebenbei(a, z):
        t = Tisch(a, NAMEN[:4], 2); t.hoch(2); z.evaluate("() => { store.theme = store.theme === 'dark' ? 'light' : 'dark'; save(); }"); warte13(a, 'store.theme === "light"'); t.pruef('nach der Änderung im anderen Fenster'); t.weg(0); t.hoch(2); yield from t.f
    fall13('WB-010: Ein zweites Fenster ändert etwas, Reihenfolge und Geber bleiben', nebenbei, '{}', 2)
    def zufaellig(saat):
        def tun(a):
            z = Zufall(saat); t = Tisch(a, NAMEN[:5], z.bis(4))
            for k in range(45):
                n = len(t.leute); w = z.bis(11)
                if w < 5: t.hoch(1 + z.bis(n - 2))
                elif w < 8 and n > 3: t.weg(z.bis(n - 1))
                elif w < 10 and n < MAX15[t.ed]: t.dazu(); t.heisst(n, f'P{k}')
                elif w == 10: t.gibt(z.bis(n - 1))
                else: t.version(list(MAX15)[z.bis(3)])
                if t.f: yield f'Schritt {k + 1}: ' + t.f[0]; return
        return tun
    for saat in (1, 2, 3): tisch(f'WB-010: 45 zufällige Schritte beim Anlegen, Folge {saat}', zufaellig(saat), breite=390 if saat < 3 else 320, thema='dark' if saat < 3 else 'light')
    # AK-8: Ohne Premium verspricht nichts das Korrigieren
    BLOCK15, FENSTER15 = 'Alle Runden mit Ansage und Stichen nachlesen und korrigieren.', 'Jede Runde nachlesen und nachträglich korrigieren.'
    def werbung15(a, foto=False):
        a.evaluate(BAU15); tippe(a, akt('tab', v='table')); tippe(a, akt('stattab', v='block'))
        def schau15(karte, alt, wo):
            t = a.locator(karte).text_content(); zeile = a.evaluate("([k, a]) => [...document.querySelectorAll(k + ' span')].map(e => e.textContent).find(x => /Runde/.test(x)) || ''", [karte, alt]); w = re.findall(r'(?i)\S*(?:korrig|korrek|änder|bearbeit)\S*', t)
            return [soll13(w, [], f'{wo} verspricht'), soll13([x in zeile for x in ('Runde', 'Ansage', 'Stichen', 'nachlesen')], [True] * 4, f'{wo} beschreibt „{zeile}“'), soll13(len(zeile) <= len(alt), True, f'{wo}: Satz ist nicht länger als der alte')]
        yield from schau15('#app .lockw', BLOCK15, 'das gesperrte Feld'); yield soll13(a.evaluate("ragt15('#app .lockb', '#app .lockb > span, #app .lockb > b')"), [], 'ragt aus dem Feld'); yield '' if lesbar12(a, 'Block gesperrt') else 'Feld nicht lesbar'
        if foto and BILDER: a.screenshot(path=str(BILDER / f'wb010_{a.evaluate("store.theme")}_{a.viewport_size["width"]}_block.png'))
        tippe(a, '#app .lockb'); yield from schau15('#layer .pwl', FENSTER15, 'das Premium-Fenster'); yield soll13(a.evaluate("ragt15('#layer .pwl', '#layer .pwl span, #layer .pwl b')"), [], 'ragt aus der Karte'); yield '' if lesbar12(a, 'Premium') else 'Fenster nicht lesbar'
        if foto and BILDER: a.evaluate("() => document.querySelector('#layer .sh').scrollTo(0, 0)"); a.screenshot(path=str(BILDER / f'wb010_{a.evaluate("store.theme")}_{a.viewport_size["width"]}_premium.png'))
    for th in ('dark', 'light'):
        for br in (390, 320):
            tisch(f'WB-010, AK-8: Premium verspricht kein Korrigieren, {br} px, {th}', lambda a: werbung15(a, True), "{ game: partie(1, { laeuft: true, runden: 3 }) }", breite=br, thema=th)
    def mit_premium(a): p = Partie(a, 'Klassik', 3, saat=62); p.lege_an(); p.spiele(2); p.zum_block(); yield soll13('antippen zum Bearbeiten' in a.locator('#app').inner_text(), True, 'der Hinweis unter dem Block'); yield from p.f
    tisch('WB-010: Mit Premium steht unter dem Block weiter, dass man Runden antippen kann', mit_premium)
    # AK-9: Korrigieren über das Menü geht ohne Premium
    def ohne_premium(a):
        p = Partie(a, 'Klassik', 4, erster=2, saat=61); p.lege_an(); p.spiele(3); yield soll13(a.evaluate('[isPremium(), !!store.premiumTest]'), [False, False], 'Premium'); p.korrigiere(2, tr([1, 0, 0, 1], [1, 0, 1, 0]), 'menü'); yield soll13([a.locator('.pw').count(), a.locator('.lockb').count(), a.evaluate('isPremium()')], [0, 0, False], 'ohne Premium-Fenster'); p.runde(); yield from p.f
    tisch('WB-010, AK-9: Runde ohne Premium im Menü korrigiert, alles neu gerechnet', ohne_premium)
    # Bilder für die Übergabe
    if BILDER:
        for th in ('dark', 'light'):
            def fotos(a):
                t = Tisch(a, NAMEN[:4], 2); foto = lambda n: (a.evaluate("() => scrollTo(0, document.querySelector('#app .prow').closest('.card').offsetTop - 60)"), a.wait_for_timeout(100), a.screenshot(path=str(BILDER / f'wb010_{th}_390_{n}.png')))
                foto('1_vorher'); t.hoch(3); foto('2_geschoben'); t.weg(0); foto('3_entfernt'); yield from t.f
            tisch(f'WB-010: Bilder, {th}', fotos, thema=th)
    # AK-11: Gegenproben. Bleibt der Geber am Platz oder steht der alte Satz da, fällt es auf.
    PLATZ15 = '((s, tun) => { tun(s.players); if (s.firstDealer >= s.players.length) s.firstDealer = 0; })('
    ALT15 = [('Geber bleibt beim Schieben am Platz', "case 'pup': { const i = +d.i; reihe(", "case 'pup': { const i = +d.i; " + PLATZ15, ab15(('hoch', 3)), '{}'), ('Geber bleibt beim Entfernen am Platz', "case 'pdel': reihe(", "case 'pdel': " + PLATZ15, ab15(('weg', 0)), '{}'),
        ('altes Versprechen im Block', 'Alle Runden mit Ansage und Stichen nachlesen.', BLOCK15, werbung15, "{ game: partie(1, { laeuft: true, runden: 3 }) }"), ('altes Versprechen im Premium-Fenster', 'Jede Runde mit Ansage und Stichen nachlesen.', FENSTER15, werbung15, "{ game: partie(1, { laeuft: true, runden: 3 }) }")]
    for was, x, y, tun, stand in ALT15: tisch('', tun, stand, html=seite.replace(x, y)); ok(seite.count(x) == 1 and bool(letzte13) and 'abgebrochen' not in letzte13[0], f'WB-010, AK-11: {was}: fällt auf ({(letzte13 or ["nichts"])[0][:110]})')
    # 16. Einwilligung für Werbung (WB-011)
    # Nachgestellte Store-App. AdMob antwortet mit den Angaben des Pakets 8.3.0, schreibt jeden Aufruf mit und zeichnet das Banner als echte Fläche über die Seite.
    # plan: je Aufruf 'fehler' oder 'wartet' (bis gib16 antwortet), sonst gut. stand: Antwort der Abfrage. form und wahl: was das erste Formular und das aus den Einstellungen daran ändern.
    # Wie auf Android verschwindet ein Banner erst kurz nach der Antwort auf removeBanner. Kommt vorher ein neues showBanner, antwortet es nie.
    BAU16 = """
      { const o = %s, plan = window.plan16 = o.plan || {}, stand = window.stand16 = { status: 'REQUIRED', isConsentFormAvailable: true, canRequestAds: false, privacyOptionsRequirementStatus: 'REQUIRED', ...o.stand };
        const form = window.form16 = { status: 'OBTAINED', canRequestAds: true, ...o.form }, wahl = window.wahl16 = { ...o.wahl }, ruf = window.ruf16 = [], hoert = {}, wartet = {}; window.fremd16 = [];
        addEventListener('unhandledrejection', e => fremd16.push(String(e.reason))); { const alt = console.error; console.error = (...a) => { fremd16.push(a.join(' ')); alt(...a); }; }
        window.melde16 = (n, d) => (hoert[n] || []).forEach(f => f(d));
        const antwort = (n, gut) => plan[n] === 'fehler' ? Promise.reject(new Error(n)) : plan[n] === 'wartet' ? new Promise((ja, nein) => { wartet[n] = x => x === false ? nein(new Error(n)) : ja(gut()); }) : Promise.resolve().then(gut);
        window.gib16 = (n, x) => { const f = wartet[n]; delete wartet[n]; delete plan[n]; f(x); };
        const da = () => document.getElementById('banner16'), auskunft = () => { const { isConsentFormAvailable, ...rest } = stand; return rest; };
        window.zeigt16 = () => ({ banner: !!da(), eigen: !!document.querySelector('html.ads #adbar .house') && document.getElementById('adbar').innerText.includes('Stichblock Premium') && !da(), flaeche: getComputedStyle(document.getElementById('adbar')).display !== 'none' });
        const AdMob = {
          requestConsentInfo: () => { ruf.push('abfrage'); return antwort('abfrage', () => ({ ...stand })); },
          showConsentForm: () => { ruf.push('formular'); return antwort('formular', () => { Object.assign(stand, form); return auskunft(); }); },
          showPrivacyOptionsForm: () => { ruf.push('wahl'); return antwort('wahl', () => { Object.assign(stand, wahl); }); },
          resetConsentInfo: () => { ruf.push('reset'); return Promise.resolve(); },
          trackingAuthorizationStatus: () => { ruf.push('trackingstand'); return antwort('trackingstand', () => ({ status: o.tracking || 'notDetermined' })); },
          requestTrackingAuthorization: () => { ruf.push('trackingfrage'); return antwort('trackingfrage', () => undefined); },
          initialize: () => { ruf.push('initialize'); return antwort('initialize', () => undefined); },
          showBanner: () => { ruf.push('banner'); if (da()) return new Promise(() => {}); return antwort('banner', () => { const e = document.createElement('div'); e.id = 'banner16'; e.textContent = 'Testanzeige'; e.style.cssText = 'position:fixed;left:0;right:0;bottom:0;height:62px;background:#fff;color:#000;z-index:9999;text-align:center;line-height:62px'; document.documentElement.append(e); setTimeout(() => { if (e.isConnected) melde16('bannerAdSizeChanged', { width: 390, height: 62 }); }, 20); }); },
          removeBanner: () => { ruf.push('weg'); return antwort('weg', () => { setTimeout(() => { if (da()) da().remove(); melde16('bannerAdSizeChanged', { width: 0, height: 0 }); }, 60); }); },
          addListener: (n, f) => { (hoert[n] = hoert[n] || []).push(f); return Promise.resolve({ remove() {} }); } };
        window.Capacitor = { isNativePlatform: () => true, getPlatform: () => o.os || 'android', Plugins: o.ohne ? {} : { AdMob } };
        if (!localStorage.getItem('wizard-block-v1')) localStorage.setItem('wizard-block-v1', JSON.stringify({ theme: o.thema || 'dark', premium: !!o.premium })); }"""
    def fall16(was, tun, html=None, breite=390, **o): fall13(was, tun, '{}', 1, o.get('thema', 'dark'), breite, html, BAU16 % json.dumps(o))
    ZEILE16, SEITE16 = '#layer ' + akt('werbewahl'), 'Einstellungen für Werbung'
    START16, IPHONE16 = ['abfrage', 'formular', 'initialize', 'banner'], ['abfrage', 'formular', 'trackingstand', 'trackingfrage', 'initialize', 'banner']
    DARF16 = dict(status='OBTAINED', canRequestAds=True)
    def rufe16(a, soll, wo):
        """Genau diese Aufrufe in dieser Reihenfolge, auch eine halbe Sekunde später kommt keiner dazu"""
        try: a.wait_for_function('n => ruf16.length >= n', arg=len(soll), timeout=2500)
        except Exception: pass
        a.wait_for_timeout(500); return soll13(a.evaluate('ruf16'), soll, wo + ', Aufrufe')
    def unten16(a, soll, wo):
        z = a.evaluate('zeigt16()'); ist = 'Banner' if z['banner'] else 'eigene Fläche' if z['eigen'] else 'leere Fläche' if z['flaeche'] else 'nichts'
        return soll13(ist, soll, wo + ', unten') or soll13(a.evaluate('fremd16'), [], wo + ', Konsole')
    def einst16(a):
        """Einstellungen frisch öffnen und die Einträge unter „Rechtliches“ lesen"""
        a.evaluate('() => { ui.sheet = null; renderLayer(); }'); a.context.clock.fast_forward(300); a.wait_for_timeout(50); tippe(a, '#app ' + akt('settings'))
        return a.evaluate("[...document.querySelectorAll('#layer .menu')].pop().innerText.split('\\n').map(x => x.trim()).filter(Boolean)")
    def zeile16(a, soll, wo): z = einst16(a); return soll13(z[:2] if soll else [SEITE16 in z], ['Datenschutz', SEITE16] if soll else [False], wo + ', Rechtliches')
    def bedienbar16(a): a.evaluate('() => { ui.sheet = null; renderLayer(); }'); a.context.clock.fast_forward(300); tippe(a, akt('newgame')); ist = a.evaluate('ui.screen'); a.evaluate("() => { ui.screen = 'home'; render(); }"); return soll13(ist, 'setup', 'App ist bedienbar')
    def ablauf16(rufe, unten, zeile, wo='nach dem Start'):
        def tun(a): yield rufe16(a, rufe, wo); yield unten16(a, unten, wo); yield zeile16(a, zeile, wo); yield bedienbar16(a)
        return tun
    # AK-1: Reihenfolge, und vor dem Ende des Formulars lädt nichts
    def erst_formular(a):
        yield rufe16(a, ['abfrage', 'formular'], 'Formular offen'); yield unten16(a, 'eigene Fläche', 'Formular offen'); yield bedienbar16(a); a.evaluate("() => gib16('formular')")
        yield rufe16(a, IPHONE16 if a.evaluate('Capacitor.getPlatform()') == 'ios' else START16, 'danach'); yield unten16(a, 'Banner', 'danach'); yield soll13(a.evaluate("document.documentElement.style.getPropertyValue('--ad')"), '62px', 'Höhe der Fläche')
    for os16, soll16 in (('android', START16), ('ios', IPHONE16)):
        fall16(f'WB-011, AK-1: Reihenfolge beim Start, {os16}', ablauf16(soll16, 'Banner', True), os=os16)
        fall16(f'WB-011, AK-1: Vor dem Ende des Formulars lädt nichts, {os16}', erst_formular, os=os16, plan={'formular': 'wartet'})
    def fragt_noch(a): yield rufe16(a, IPHONE16[:4], 'Tracking-Frage offen'); yield unten16(a, 'eigene Fläche', 'Tracking-Frage offen'); a.evaluate("() => gib16('trackingfrage')"); yield rufe16(a, IPHONE16, 'danach'); yield unten16(a, 'Banner', 'danach')
    fall16('WB-011, AK-1: Auf dem iPhone wartet das Banner auf die Tracking-Frage', fragt_noch, os='ios', plan={'trackingfrage': 'wartet'})
    fall16('WB-011, AK-1: Ist die Tracking-Frage schon beantwortet, kommt sie nicht noch einmal', ablauf16([x for x in IPHONE16 if x != 'trackingfrage'], 'Banner', True), os='ios', tracking='denied')
    fall16('WB-011, AK-1: Scheitert die Tracking-Frage, lädt das Banner trotzdem', ablauf16(IPHONE16, 'Banner', True), os='ios', plan={'trackingfrage': 'fehler'})
    # AK-2 bis AK-5: was nach Abfrage und Formular gilt. Stand der Abfrage, Formular, Plan -> Aufrufe, Fläche, Zeile
    for os16 in ('android', 'ios'):
        voll16 = START16 if os16 == 'android' else IPHONE16; ohne16 = [x for x in voll16 if x != 'formular']
        for was, stand16, form16, plan16, rufe, unten, da16 in [
            ('AK-2: nach dem Formular nicht erlaubt', {}, dict(status='REQUIRED', canRequestAds=False), {}, ['abfrage', 'formular'], 'eigene Fläche', True),
            ('AK-2: nach der Abfrage nicht erlaubt, kein Formular da', dict(isConsentFormAvailable=False), {}, {}, ['abfrage'], 'eigene Fläche', True),
            ('AK-2: Status unbekannt, nicht erlaubt', dict(status='UNKNOWN', isConsentFormAvailable=False, privacyOptionsRequirementStatus='UNKNOWN'), {}, {}, ['abfrage'], 'eigene Fläche', False),
            ('AK-3: Abfrage scheitert', {}, {}, {'abfrage': 'fehler'}, ['abfrage'], 'eigene Fläche', False),
            ('AK-3: Formular scheitert, vorher nicht erlaubt', {}, {}, {'formular': 'fehler'}, ['abfrage', 'formular'], 'eigene Fläche', True),
            ('AK-3: Formular scheitert, vorher schon erlaubt', dict(canRequestAds=True), {}, {'formular': 'fehler'}, voll16, 'Banner', True),
            ('AK-4: Einwilligung schon da', DARF16, {}, {}, ohne16, 'Banner', True),
            ('AK-4: keine Einwilligung nötig', dict(status='NOT_REQUIRED', canRequestAds=True, privacyOptionsRequirementStatus='NOT_REQUIRED'), {}, {}, ohne16, 'Banner', False),
            ('AK-5: Zeile fehlt bei UNKNOWN', dict(DARF16, privacyOptionsRequirementStatus='UNKNOWN'), {}, {}, ohne16, 'Banner', False)]:
            fall16(f'WB-011, {was}, {os16}', ablauf16(rufe, unten, da16), os=os16, stand=stand16, form=form16, plan=plan16)
    def neu_gestartet(a): yield rufe16(a, ['abfrage'], 'erster Start'); a.add_init_script("delete window.plan16.abfrage;"); a.reload(); yield rufe16(a, START16, 'zweiter Start'); yield unten16(a, 'Banner', 'zweiter Start')
    fall16('WB-011, AK-3: Nach einer gescheiterten Abfrage fragt der nächste Start neu', neu_gestartet, plan={'abfrage': 'fehler'})
    # AK-6 bis AK-8: Das Formular aus den Einstellungen
    def wahl16(danach, unten, vorher='Banner', start=['abfrage', 'initialize', 'banner'], zeile=True, zu=False):
        """Zeile zweimal schnell antippen, das Formular bleibt offen, dann schließen"""
        def tun(a):
            yield rufe16(a, start, 'nach dem Start'); yield unten16(a, vorher, 'nach dem Start'); yield zeile16(a, True, 'nach dem Start'); ruhig13(a); m = a.evaluate('s => { document.querySelector(s).scrollIntoView({ block: "center" }); return frei9(s); }', ZEILE16)
            a.touchscreen.tap(*m); a.touchscreen.tap(*m); yield rufe16(a, start + ['wahl'], 'Formular offen'); yield unten16(a, vorher, 'Formular offen')
            if zu: a.evaluate('() => { ui.sheet = null; renderLayer(); }')
            a.evaluate("() => gib16('wahl')"); yield rufe16(a, start + ['wahl'] + danach, 'danach'); yield unten16(a, unten, 'danach'); yield soll13(a.evaluate('ui.sheet && ui.sheet.type'), None if zu else 'settings', 'Einstellungen'); yield soll13(meldung13(a), '', 'Meldung')
            yield zeile16(a, zeile, 'danach')
        return tun
    NEIN16, OFFEN16 = dict(status='REQUIRED', canRequestAds=False), {'wahl': 'wartet'}
    for os16, davor in (('android', []), ('ios', ['trackingstand', 'trackingfrage'])):
        start16 = ['abfrage'] + davor + ['initialize', 'banner']
        fall16(f'WB-011, AK-6 und AK-7: Werbung bleibt erlaubt, das Banner lädt einmal neu, {os16}', wahl16(['abfrage', 'weg', 'banner'], 'Banner', start=start16), os=os16, stand=DARF16, plan=OFFEN16)
        fall16(f'WB-011, AK-7: Widerrufen, das Banner verschwindet, {os16}', wahl16(['abfrage', 'weg'], 'eigene Fläche', start=start16), os=os16, stand=DARF16, wahl=dict(status='OBTAINED', canRequestAds=False), plan=OFFEN16)
        fall16(f'WB-011, AK-7: Erstmals erlaubt, das Banner erscheint, {os16}', wahl16(['abfrage'] + davor + ['initialize', 'banner'], 'Banner', 'eigene Fläche', ['abfrage', 'formular']), os=os16, form=NEIN16, wahl=DARF16, plan=OFFEN16)
    fall16('WB-011, AK-7: Weiter nicht erlaubt, die eigene Fläche bleibt', wahl16(['abfrage'], 'eigene Fläche', 'eigene Fläche', ['abfrage', 'formular']), form=NEIN16, plan=OFFEN16)
    fall16('WB-011, AK-7: Einstellungen geschlossen, während das Formular offen ist', wahl16(['abfrage', 'weg', 'banner'], 'Banner', zu=True), stand=DARF16, plan=OFFEN16)
    fall16('WB-011, AK-7: Danach ist keine Auswahl mehr nötig, die Zeile fehlt', wahl16(['abfrage', 'weg', 'banner'], 'Banner', zeile=False), stand=DARF16, wahl=dict(privacyOptionsRequirementStatus='NOT_REQUIRED'), plan=OFFEN16)
    def ohne_antwort(a):
        yield rufe16(a, ['abfrage', 'formular'], 'Formular offen'); yield zeile16(a, True, 'Formular offen'); tippe(a, ZEILE16); ende = ['abfrage', 'formular', 'wahl', 'abfrage', 'initialize', 'banner']; yield rufe16(a, ende, 'nach der Auswahl'); yield unten16(a, 'Banner', 'nach der Auswahl')
        a.evaluate("() => { form16.canRequestAds = false; gib16('formular'); }"); yield rufe16(a, ende, 'späte Antwort'); yield unten16(a, 'Banner', 'späte Antwort')
    fall16('WB-011, AK-7: Das erste Formular antwortet nie, die Auswahl in den Einstellungen gilt', ohne_antwort, wahl=DARF16, plan={'formular': 'wartet'})
    def neu_lesen_scheitert(a):
        s = ['abfrage', 'initialize', 'banner']; yield rufe16(a, s, 'nach dem Start'); yield zeile16(a, True, 'nach dem Start'); a.evaluate("() => { plan16.abfrage = 'fehler'; }"); tippe(a, ZEILE16); s += ['wahl', 'abfrage', 'weg']; yield rufe16(a, s, 'ohne Antwort'); yield unten16(a, 'eigene Fläche', 'ohne Antwort'); yield zeile16(a, True, 'ohne Antwort')
        a.evaluate('() => { delete plan16.abfrage; }'); tippe(a, ZEILE16); yield rufe16(a, s + ['wahl', 'abfrage', 'banner'], 'zweiter Versuch'); yield unten16(a, 'Banner', 'zweiter Versuch')
    fall16('WB-011: Lässt sich der Stand nach der Auswahl nicht lesen, lädt keine Werbung, ein neuer Versuch geht', neu_lesen_scheitert, stand=DARF16)
    def geht_nicht(start, unten):
        def tun(a):
            yield rufe16(a, start, 'nach dem Start'); yield zeile16(a, True, 'nach dem Start'); ruhig13(a); tippe(a, ZEILE16); yield rufe16(a, start + ['wahl'], 'gescheitert'); yield soll13(meldung13(a), 'Gerade nicht verfügbar, bitte später erneut', 'Meldung')
            yield soll13(a.evaluate("(() => { const t = document.querySelector('.toast').getBoundingClientRect(), b = document.getElementById('banner16'); return t.left >= 0 && t.right <= innerWidth && t.bottom <= (b ? b.getBoundingClientRect().top : innerHeight); })()"), True, 'Meldung ganz zu sehen')
            yield unten16(a, unten, 'gescheitert'); yield zeile16(a, True, 'gescheitert'); a.evaluate('() => { delete plan16.wahl; }'); tippe(a, ZEILE16); yield rufe16(a, start + ['wahl', 'wahl', 'abfrage'] + (['weg', 'banner'] if unten == 'Banner' else []), 'zweiter Versuch')
        return tun
    for br in (390, 320): fall16(f'WB-011, AK-8: Formular lässt sich nicht öffnen, {br} px', geht_nicht(['abfrage', 'initialize', 'banner'], 'Banner'), breite=br, stand=DARF16, plan={'wahl': 'fehler'})
    fall16('WB-011, AK-8: Formular lässt sich nicht öffnen, ohne Werbung', geht_nicht(['abfrage', 'formular'], 'eigene Fläche'), form=NEIN16, plan={'wahl': 'fehler'})
    # AK-9: Premium beim Start, während jedes Schritts und danach
    def premium16(a, an): a.evaluate('v => setPremium(v)', an)
    def erst_premium(a): yield rufe16(a, [], 'mit Premium'); yield unten16(a, 'nichts', 'mit Premium'); yield zeile16(a, False, 'mit Premium'); premium16(a, False); yield rufe16(a, START16, 'Premium endet'); yield unten16(a, 'Banner', 'Premium endet'); yield zeile16(a, True, 'Premium endet')
    fall16('WB-011, AK-9: Mit Premium kein Aufruf, danach wie bei jedem Start', erst_premium, premium=True)
    def mittendrin(schritt, vorher, nachher):
        def tun(a):
            yield rufe16(a, vorher, f'{schritt} offen'); premium16(a, True); yield rufe16(a, vorher, 'Premium aktiv'); a.evaluate('n => gib16(n)', schritt); yield rufe16(a, vorher + (['weg'] if schritt == 'banner' else []), 'Schritt fertig'); yield unten16(a, 'nichts', 'mit Premium'); yield zeile16(a, False, 'mit Premium'); yield soll13(a.evaluate("document.documentElement.style.getPropertyValue('--ad')"), '', 'Höhe der Fläche')
            premium16(a, False); yield rufe16(a, vorher + (['weg'] if schritt == 'banner' else []) + nachher, 'Premium endet'); yield unten16(a, 'Banner', 'Premium endet')
        return tun
    for k, schritt in enumerate(IPHONE16): fall16(f'WB-011, AK-9: Premium wird während „{schritt}“ aktiv und endet wieder', mittendrin(schritt, IPHONE16[:k + 1], ['banner'] if schritt == 'banner' else IPHONE16[k + 1:] if schritt != 'trackingstand' else ['initialize', 'banner']), os='ios', plan={schritt: 'wartet'})
    def wahl_premium(a):
        s = ['abfrage', 'initialize', 'banner']; yield rufe16(a, s, 'nach dem Start'); yield zeile16(a, True, 'nach dem Start'); tippe(a, ZEILE16); premium16(a, True); s += ['wahl', 'weg']; yield rufe16(a, s, 'Premium aktiv'); a.evaluate("() => gib16('wahl')"); yield rufe16(a, s, 'Formular zu'); yield unten16(a, 'nichts', 'Formular zu'); yield zeile16(a, False, 'Formular zu')
        premium16(a, False); yield rufe16(a, s + ['abfrage'], 'Premium endet'); yield unten16(a, 'eigene Fläche', 'Premium endet')
    fall16('WB-011, AK-9: Premium wird während der Auswahl aktiv, danach gilt die neue Wahl', wahl_premium, stand=DARF16, wahl=dict(canRequestAds=False), plan=OFFEN16)
    def hin_her(a): yield rufe16(a, START16, 'nach dem Start'); premium16(a, True); premium16(a, False); premium16(a, True); yield rufe16(a, START16 + ['weg'], 'Premium aktiv'); yield unten16(a, 'nichts', 'Premium aktiv'); premium16(a, False); yield rufe16(a, START16 + ['weg', 'banner'], 'Premium endet'); yield unten16(a, 'Banner', 'Premium endet')
    fall16('WB-011, AK-9: Premium an und aus, auch schnell nacheinander', hin_her)
    # AK-10: applyAds mehrmals, zu jedem Zeitpunkt
    def mehrmals(a):
        for name, n in (('abfrage', 1), ('formular', 2), ('initialize', 3), ('banner', 4)):
            a.evaluate('() => { applyAds(); applyAds(); applyAds(); }'); yield rufe16(a, START16[:n], f'{name} offen'); a.evaluate('n => gib16(n)', name)
        a.evaluate('() => { applyAds(); applyAds(); }'); yield rufe16(a, START16, 'am Ende'); yield unten16(a, 'Banner', 'am Ende')
    fall16('WB-011, AK-10: Mehrmals angestoßen, eine Abfrage, ein Formular, ein Banner', mehrmals, plan={x: 'wartet' for x in START16})
    # AK-11: Im Browser bleibt alles beim Alten
    def browser16(a):
        netz16 = []; a.on('request', lambda r: netz16.append(r.url) if not r.url.startswith((URL, 'data:', 'blob:')) else None); a.reload(); helfer13(a, False); prem = a.evaluate('isPremium()'); flaeche = "[document.documentElement.classList.contains('ads'), document.querySelector('#adbar').innerText.includes('Stichblock Premium')]"
        yield soll13(a.evaluate(flaeche)[0], not prem, 'eigene Fläche'); yield zeile16(a, False, 'im Browser'); a.evaluate('() => { store.premiumTest = !store.premiumTest; save(); applyAds(); render(); }'); yield soll13(a.evaluate(flaeche), [prem, True], 'eigene Fläche nach dem Wechsel'); yield zeile16(a, False, 'nach dem Wechsel'); a.wait_for_timeout(400); yield soll13(netz16, [], 'fremde Adressen')
    for prem in ('false', 'true'): fall13(f'WB-011, AK-11: Browser ohne Hülle, Premium {prem}', browser16, f'{{ premiumTest: {prem} }}', 1)
    # Randfälle
    fall16('WB-011: AdMob fehlt in der Hülle', ablauf16([], 'eigene Fläche', False), ohne=True)
    fall16('WB-011: Banner scheitert', ablauf16(START16, 'eigene Fläche', True), plan={'banner': 'fehler'})
    fall16('WB-011: initialize scheitert und läuft nicht noch einmal', ablauf16(START16[:3], 'eigene Fläche', True), plan={'initialize': 'fehler'})
    def laedt_nicht(a): yield rufe16(a, START16, 'nach dem Start'); a.evaluate("() => { document.getElementById('banner16').remove(); melde16('bannerAdSizeChanged', { width: 0, height: 0 }); melde16('bannerAdFailedToLoad', { code: 3, message: 'No fill' }); }"); yield rufe16(a, START16, 'keine Anzeige'); yield unten16(a, 'eigene Fläche', 'keine Anzeige'); yield soll13(a.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--ad')"), '60px', 'Höhe der Fläche')
    fall16('WB-011: Google hat keine Anzeige, unten steht die eigene Fläche statt einer leeren', laedt_nicht)
    def schon_offen(a): yield zeile16(a, False, 'Abfrage offen'); a.evaluate("() => gib16('abfrage')"); yield rufe16(a, START16, 'danach'); yield soll13(a.evaluate('ui.sheet.type'), 'settings', 'Einstellungen'); yield zeile16(a, True, 'neu geöffnet')
    fall16('WB-011: Einstellungen sind schon offen, wenn die Abfrage fertig wird', schon_offen, plan={'abfrage': 'wartet'})
    def nichts_gespeichert(a): yield rufe16(a, START16, 'nach dem Start'); vorher = a.evaluate("localStorage.getItem('wizard-block-v1')"); yield zeile16(a, True, 'Zeile'); tippe(a, ZEILE16); a.wait_for_timeout(700); yield soll13(a.evaluate("[localStorage.length, localStorage.getItem('wizard-block-v1')]"), [1, vorher], 'Speicher')
    fall16('WB-011: Die Einwilligung wird nicht gespeichert', nichts_gespeichert)
    # Zeile ganz lesbar, groß genug und nicht verdeckt. Dazu die Bilder für die Übergabe.
    def ansehen(a):
        yield rufe16(a, START16, 'nach dem Start'); yield zeile16(a, True, 'Zeile'); th, br = a.evaluate('store.theme'), a.viewport_size['width']; a.evaluate("s => { document.querySelector(s).scrollIntoView({ block: 'center' }); }", ZEILE16); yield '' if lesbar12(a, 'Einstellungen mit Werbung') else 'nicht lesbar'
        yield soll13(a.evaluate("s => { const e = document.querySelector(s), r = e.getBoundingClientRect(), t = document.createRange(); t.selectNodeContents(e.lastChild); const x = [...t.getClientRects()], b = document.getElementById('banner16').getBoundingClientRect(); return [r.height >= 44, x.length, x.every(q => q.left >= r.left && q.right <= r.right), r.bottom <= b.top, e.scrollWidth <= e.clientWidth]; }", ZEILE16), [True, 1, True, True, True], 'hoch genug, eine Zeile, ganz im Knopf, frei vom Banner, nichts abgeschnitten')
        if BILDER: a.wait_for_timeout(200); a.screenshot(path=str(BILDER / f'wb011_{th}_{br}_einstellungen.png'))
        a.evaluate("() => { const s = document.querySelector('#layer .sh'); s.scrollTo(0, s.scrollHeight); }"); yield soll13(a.evaluate("document.querySelector('#layer .vers').getBoundingClientRect().bottom <= document.getElementById('banner16').getBoundingClientRect().top"), True, 'das Ende der Einstellungen liegt über dem Banner')
    for th in ('dark', 'light'):
        for br in (390, 320): fall16(f'WB-011, AK-5: Zeile lesbar, groß und frei, {br} px, {th}', ansehen, breite=br, thema=th)
    # AK-12: Datenschutzerklärung, online und offline
    c = b.new_context(viewport={'width': 390, 'height': 844}); pg = c.new_page(); pg.goto(URL); pg.evaluate('navigator.serviceWorker.ready.then(() => true)'); pg.wait_for_timeout(400)
    for netz in ('online', 'offline'):
        c.set_offline(netz == 'offline'); pg.goto(URL + 'datenschutz.html'); t = pg.evaluate("(() => { let e = [...document.querySelectorAll('h2')].find(x => x.textContent.startsWith('3.')), t = ''; while ((e = e.nextElementSibling) && e.localName !== 'h2') t += e.textContent + ' '; return t; })()")
        saetze = re.split(r'(?<=[.:]) (?=[A-ZÄÖÜ„])', t); system = [x for x in saetze if 'Systemeinstellung' in x]
        f = [x for x in [soll13('lädt erst nach der Einwilligungsabfrage' in t, True, 'erst nach der Abfrage'), soll13('ändern oder widerrufen: unter „Einstellungen“, „Einstellungen für Werbung“' in t, True, 'Weg in der App'), soll13([('Tracking' in x, 'Werbe-ID' in x, 'willig' in x) for x in system], [(True, True, False)], 'Systemeinstellungen nur für Tracking und Werbe-ID'),
            soll13('Stand: 10. November 2026' in pg.inner_text('.meta'), False, 'alter Stand'), soll13(pg.evaluate('document.documentElement.scrollWidth <= innerWidth'), True, 'passt in die Breite')] if x]
        ok(not f, f'WB-011, AK-12: Datenschutzerklärung nennt Abfrage und Widerruf, {netz}' + (': ' + ' | '.join(f) if f else ''))
    c.close()
    # AK-14: Gegenproben. Jede stellt einen alten Fehler wieder her und muss auffallen.
    ALT16 = [('Banner ohne Blick auf canRequestAds', 'const darfWerben = () => ads.info.canRequestAds === true;', 'const darfWerben = () => true;', ablauf16(['abfrage', 'formular'], 'eigene Fläche', True), dict(form=NEIN16)),
        ('initialize läuft zuerst', "  if (!ads.gefragt) return 'abfrage';", "  if (!ads.start) return 'start';\n  if (!ads.gefragt) return 'abfrage';", ablauf16(START16, 'Banner', True), {}), ('Zeile fehlt', '${werbeWahl() ?', '${false ?', ablauf16(START16, 'Banner', True), {}),
        ('Banner lädt nach der Auswahl nicht neu', 'ads.neu = adShown || !!ads.lauf;', 'ads.neu = false;', wahl16(['abfrage', 'weg', 'banner'], 'Banner'), dict(stand=DARF16, plan=OFFEN16)), ('Premium zählt nur beim Anstoßen', "  if (isPremium()) return adShown ? 'weg' : '';", '', mittendrin('formular', IPHONE16[:2], IPHONE16[2:]), dict(os='ios', plan={'formular': 'wartet'})),
        ('zweites applyAds wartet nicht', "A && !ads.lauf ? adsSchritt() : ''", "A ? adsSchritt() : ''", mehrmals, dict(plan={x: 'wartet' for x in START16})), ('neues Banner kommt zu früh', "  if (ads.pause) return 'pause';\n", '', wahl16(['abfrage', 'weg', 'banner'], 'Banner'), dict(stand=DARF16, plan=OFFEN16))]
    for was, x, y, tun, o in ALT16: fall16('', tun, html=seite.replace(x, y), **o); ok(seite.count(x) == 1 and bool(letzte13) and 'abgebrochen' not in letzte13[0], f'WB-011, AK-14: {was}: fällt auf ({(letzte13 or ["nichts"])[0][:110]})')
    # 17. Reihenfolge in Runde 1 ändern (WB-012)
    # Runde1 führt neben dem Bildschirm eine eigene Liste mit Personen (Farbe, Kürzel, Name) in der gezeigten Reihenfolge. Außer bei Extrem gibt, wer darin unten steht.
    BAU17 = """() => {
      const karten = () => [...document.querySelectorAll('#app .pl, #app .exw')], text = e => e.textContent.replace(/\\s+/g, ' ').trim();
      window.lage17 = () => ({ leute: karten().map(e => { const a = e.querySelector('.av'); return [a.style.background, a.textContent, e.querySelector('.nm b').textContent]; }), nr: karten().map(e => text(e.querySelector('.nm .badge:not(.dl):not(.or):not(.no)') || { textContent: '' })),
        marke: karten().map((e, k) => e.querySelector('.badge.dl') ? k : -1).filter(k => k >= 0), gibt: text(document.querySelector('#app .gmeta .pill .gn')) });
      window.satz17 = () => { const e = document.querySelector('#app .uhint'); if (!e || !e.textContent) return ''; const r = document.createRange(); r.selectNodeContents(e); const q = [...r.getClientRects()]; return text(e) + (q.length === 1 && q[0].left >= 0 && q[0].right <= innerWidth ? '' : ' (abgeschnitten)'); };
      // Bleibt etwas abgehoben, verschoben oder in Arbeit?
      window.rest17 = () => [...karten().filter(e => e.matches('.zug, .weicht') || !['none', 'matrix(1, 0, 0, 1, 0, 0)'].includes(getComputedStyle(e).transform)).map(e => 'verschoben: ' + e.querySelector('.nm b').textContent), ...(zug ? ['die Geste läuft noch'] : [])];
      window.hoch17 = () => { const e = document.querySelector('#app .zug'); if (!e) return null; const s = getComputedStyle(e).boxShadow, a = karten().find(x => x !== e); return { name: e.querySelector('.nm b').textContent, sichtbar: s !== getComputedStyle(a).boxShadow && +getComputedStyle(e).zIndex > 0, oben: e.getBoundingClientRect().top }; };
      window.reihe17 = () => karten().map(e => [e.getBoundingClientRect().top, e.querySelector('.nm b').textContent, e.matches('.zug')]).sort((a, b) => a[0] - b[0]); // so, wie es gerade aussieht
      window.punkt17 = (k, wo) => { const e = karten()[k]; e.scrollIntoView({ block: 'center', behavior: 'instant' }); const r = e.querySelector(wo).getBoundingClientRect(); return [r.left + Math.min(r.width / 2, 30), r.top + r.height / 2]; };
      window.grenzen17 = () => [0, document.querySelector('.nav').getBoundingClientRect().top];
      window.knoepfe17 = () => [...document.querySelectorAll('#app [data-act]')].map(e => { const r = e.getBoundingClientRect(); return [Math.round(r.top + (e.closest('.nav') ? 0 : scrollY)), e.dataset.act === 'pass' || e.closest('.gmeta') ? 0 : Math.round(r.left)]; });
      window.fenster17 = () => [...document.querySelectorAll('#layer .ordz')].map(e => [e.querySelector('.av').textContent, e.querySelector('.nm').firstChild.textContent, [...e.querySelectorAll('button')].map(b => b.dataset.act).join()]);
    }"""
    SATZ17 = 'Zum Umsortieren Namen gedrückt halten'
    class Runde1:
        """Ein Spiel in Runde 1. finger führt echte Berührungen, maus die Maus. Jeder Schritt vergleicht den Bildschirm mit der eigenen Liste."""
        def __init__(s, pg, art='Klassik', n=4, namen=None, erster=0, pm=False, anlegen=True):
            s.pg, s.art, s.n, s.f, s.ex, s.pm = pg, art, n, [], art.startswith('Extrem'), pm; pg.evaluate(BAU17); s.cdp = pg.context.new_cdp_session(pg)
            if anlegen: waehle(pg, art, n, pm, namen or NAMEN[:n], erster); schalte(pg, akt('toggle', k='plusMinus'), pm) if ARTEN[art][0] in ('classic', 'jubi') else None; tippe(pg, akt('start'))
            s.leute = pg.evaluate('lage17().leute'); s.geber = s.leute[erster] if s.ex else None
            if anlegen: s.soll([x[2] for x in s.leute], (namen or NAMEN[:n]) if s.ex else [(namen or NAMEN[:n])[(erster + k) % n] for k in range(1, n + 1)], 'zu Beginn')
        def soll(s, ist, soll, was):
            if ist != soll: s.f.append(f'{was}: {ist} statt {soll}')
        def pruef(s, was):
            x = s.pg.evaluate('lage17()'); s.soll(x['leute'], s.leute, f'{was}, Reihenfolge'); s.soll(x['nr'], [''] * s.n if s.ex else [f'{k}.' for k in range(1, s.n + 1)], f'{was}, Nummern')
            s.soll([x['gibt'], x['marke']], [s.geber[2], []] if s.ex else [s.leute[-1][2], [s.n - 1]], f'{was}, Geber'); s.soll(s.pg.evaluate('rest17()'), [], f'{was}, danach'); s.soll(s.pg.evaluate('ui.sheet'), None, f'{was}, offenes Fenster')
        def finger(s, art, *punkte): s.cdp.send('Input.dispatchTouchEvent', {'type': art, 'touchPoints': [{'x': x, 'y': y, 'id': i} for i, (x, y) in enumerate(punkte)]})
        def greif(s, k, wo='.nm', dauer=620): s.xy = s.pg.evaluate('([k, wo]) => punkt17(k, wo)', [k, wo]); s.pg.wait_for_timeout(60); s.finger('touchStart', s.xy); s.pg.wait_for_timeout(dauer)
        def fuehre(s, dx, dy, schritte=8):
            x, y = s.xy
            for t in range(1, schritte + 1): s.finger('touchMove', (x + dx * t / schritte, y + dy * t / schritte)); s.pg.wait_for_timeout(16)
            s.xy = [x + dx, y + dy]
        def bis(s, ziel):
            """Zieht die gegriffene Karte an den Platz ziel, am Rand wartet der Finger, bis die Seite weit genug gescrollt ist"""
            o, u = s.pg.evaluate('grenzen17()')
            for _ in range(400):
                platz = [x[2] for x in s.pg.evaluate('reihe17()')].index(True)
                if platz == ziel: return
                s.xy[1] = max(o + 12, min(u - 12, s.xy[1] + (12 if ziel > platz else -12))); s.finger('touchMove', s.xy); s.pg.wait_for_timeout(16)
            raise Abbruch(f'Platz {ziel + 1} nicht erreicht, die Karte liegt auf {platz + 1}')
        def los(s): s.finger('touchEnd'); s.pg.wait_for_timeout(60)
        def merke(s, von, nach): s.leute.insert(nach, s.leute.pop(von))
        def zieh(s, von, nach, wo='.nm'):
            s.greif(von, wo); h = s.pg.evaluate('hoch17()'); s.soll([h and h['name'], h and h['sichtbar']], [s.leute[von][2], True], f'Platz {von + 1} abgehoben')
            s.bis(nach); s.los(); s.merke(von, nach); s.pruef(f'Platz {von + 1} auf {nach + 1} gezogen')
        def fest(s, was):
            """Etwas ist eingetragen: Halten und Ziehen bewirkt nichts, der Satz und der Eintrag im Menü sind weg"""
            s.pg.evaluate(BAU17); s.soll([s.pg.evaluate('satz17()'), s.pg.evaluate('offen(store.game)')], ['', False], f'{was}: Satz und Stand'); vorher = s.pg.evaluate('lage17()')
            for k in (0, s.n - 1): s.greif(k); s.soll(s.pg.evaluate('hoch17()'), None, f'{was}: Platz {k + 1} hebt sich ab'); s.fuehre(0, 90 if not k else -90); s.los(); s.pg.evaluate('() => { ui.sheet = null; renderLayer(); }')
            s.soll(s.pg.evaluate('lage17()'), vorher, f'{was}: nach dem Ziehen'); tippe(s.pg, akt('menu')); s.soll(s.pg.locator('#layer ' + akt('ordnen')).count(), 0, f'{was}: Eintrag im Menü'); s.pg.evaluate('() => { ui.sheet = null; renderLayer(); }'); s.pg.context.clock.fast_forward(300)
        def noch_offen(s, was): s.pg.evaluate(BAU17); s.soll([s.pg.evaluate('satz17()'), s.pg.evaluate('offen(store.game)')], [SATZ17, True], f'{was}: Satz und Stand')
        def partie(s, runden=3, saat=70):
            """Weiterspielen und getrennt nachrechnen. Reihenfolge und Geber jeder Runde folgen aus der eigenen Liste."""
            p = Partie(s.pg, s.art, s.n, s.pm, 0, saat); platz = [x[2] for x in s.pg.evaluate('({ leute: store.game.players.map(p => [0, 0, p.name]) })')['leute']]; p.namen = platz
            namen17 = [x[2] for x in s.leute]; p.erster = platz.index(s.geber[2] if s.ex else namen17[-1]); s.soll([platz[i] for i in p.folge(1)], namen17, 'Runde 1, erwartete Reihenfolge')
            for r in range(runden):
                gibt = namen17[(namen17.index(s.geber[2]) + r) % s.n] if s.ex else namen17[(r - 1) % s.n]
                s.soll(s.pg.evaluate("document.querySelector('#app .gmeta .gn').textContent"), gibt, f'Runde {r + 1}, es gibt'); p.runde()
            s.f += p.f
    def runde17(was, tun, stand='{}', n=1, **o):
        """Ein Ablauf. tun bekommt die Fenster und gibt die Fehler zurück."""
        fall13('WB-012, ' + was if was else '', tun, stand, n, **o)
    def ab17(*schritte, spiele=0, **o):
        def tun(a):
            t = Runde1(a, **o); t.pruef('zu Beginn')
            for von, nach in schritte: t.zieh(von, nach)
            if spiele: t.partie(spiele)
            yield from t.f
        return tun
    # AK-1: abheben, folgen, Platz machen
    def folgt(a):
        t = Runde1(a); t.greif(3, dauer=250); yield soll13(a.evaluate('hoch17()'), None, 'nach 0,25 Sekunden abgehoben'); a.wait_for_timeout(450); h = a.evaluate('hoch17()'); yield soll13([h and h['name'], h and h['sichtbar']], ['Anna', True], 'nach 0,7 Sekunden abgehoben')
        y0 = a.evaluate('scrollY'); t.fuehre(4, -90); h2 = a.evaluate('hoch17()'); weg = h['oben'] - h2['oben'] + y0 - a.evaluate('scrollY'); yield soll13(abs(weg - 90 + y0 - a.evaluate('scrollY')) <= 3, True, f'die Karte folgt dem Finger (90 px, Karte {weg})'); yield soll13([x[1] for x in a.evaluate('reihe17()')], ['Ben', 'Clara', 'Anna', 'Dora'], 'die anderen machen Platz')
        t.fuehre(0, 90); yield soll13([x[1] for x in a.evaluate('reihe17()')], ['Ben', 'Clara', 'Dora', 'Anna'], 'und rücken zurück'); t.los(); t.pruef('am alten Platz abgelegt'); yield from t.f
    runde17('AK-1: Die Karte hebt sich nach einer halben Sekunde ab, folgt dem Finger, die anderen machen Platz', folgt)
    # AK-2 und AK-3
    def dora_oben(a): t = Runde1(a); t.zieh(2, 0); yield from t.f; yield soll13([x[2] for x in a.evaluate('lage17().leute')], ['Dora', 'Ben', 'Clara', 'Anna'], 'untereinander')
    runde17('AK-2: Dora ganz nach oben, Nummern, Farben und Kürzel stimmen', dora_oben)
    def anna_oben(a): t = Runde1(a); t.zieh(3, 0); yield from t.f; x = a.evaluate('lage17()'); yield soll13([x['gibt'], x['marke'], x['leute'][3][2], a.locator('#app .badge.dl').count()], ['Dora', [3], 'Dora', 1], 'Geber')
    runde17('AK-3: Anna von unten nach oben, Dora gibt', anna_oben)
    for art in ('Jubiläum', 'Junior', 'Maximus', 'Einfarbig'): runde17(f'AK-3: Wer unten steht, gibt, {art}', ab17((3, 1), (0, 3), art=art, erster=2))
    # AK-4: Eingetragen wird an der Karte mit dem Namen, nicht über den Platz im Speicher
    def an_der_karte(a):
        t = Runde1(a); t.zieh(2, 0); t.zieh(3, 1); karte = lambda name, x: f'#app .pl:has(.nm b:text-is("{name}")) ' + x
        def frei17(wo): m = a.locator(wo); m.scroll_into_view_if_needed(); m.tap(); a.wait_for_timeout(50)
        for name in ('Anna', 'Clara'): frei17(karte(name, akt('inc')))
        tippe(a, akt('confirmbids')); frei17(karte('Anna', akt('inc'))); tippe(a, akt('score')); yield soll13({x[1]: x[2] for x in a.evaluate('ergebnis9().liste')}, {'Anna': 30, 'Ben': 20, 'Dora': 20, 'Clara': -10}, 'Punkte'); yield from t.f
    runde17('AK-4: Punkte aus Runde 1 stehen bei der richtigen Person', an_der_karte)
    for art, n, schritte in [('Klassik', 4, [(2, 0)]), ('Klassik', 3, [(0, 2), (1, 0)]), ('Jubiläum', 5, [(4, 0), (1, 3)]), ('Junior', 6, [(5, 2), (0, 4)]), ('Einfarbig', 4, [(3, 0)]), ('Maximus', 5, [(1, 4), (0, 2)]), ('Klassik', 10, [(9, 0), (0, 5)])]:
        runde17(f'AK-4: Umsortiert und drei Runden gespielt, {art} mit {n} Spielern', ab17(*schritte, art=art, n=n, erster=1, spiele=3), thema='light' if n == 5 else 'dark')
    # AK-5
    def verboten17(a):
        t = Runde1(a, pm=True); t.zieh(3, 1); t.zieh(0, 2); yield from t.f; zu = []; platz = a.evaluate("[...document.querySelectorAll('#app .pl')].map(e => e.querySelector('[data-act=\"pad\"]').dataset.i)")
        for k, i in enumerate(platz): tippe(a, akt('pad', ctx='live', i=i, f='bids')); zu += [t.leute[k][2]] if a.evaluate("document.querySelector('#layer [data-act=\"padset\"][data-v=\"1\"]').disabled") else []; tippe(a, '#layer ' + akt('padset', v=0))
        yield soll13([zu, t.leute[-1][2]], [['Dora'], 'Dora'], 'die 1 ist gesperrt bei'); yield soll13(a.locator('#app .pl .badge.or').count(), 1, 'Zahl der Hinweise „nicht 1“')
    runde17('AK-5: Plus/Minus Eins sperrt die Zahl bei der Person, die unten steht', verboten17)
    # AK-6: Wischen, kurz tippen, Knöpfe halten
    def wischen17(a):
        t = Runde1(a, n=10); vorher = a.evaluate('JSON.stringify(store.game)')
        for wo in ('.nm', '.av', '.nm b'): t.greif(5, wo, 0); y = a.evaluate('scrollY'); t.fuehre(0, -150, 10); t.soll(a.evaluate('hoch17()'), None, 'beim Wischen abgehoben'); t.los(); a.wait_for_timeout(120); yield soll13(a.evaluate('scrollY') - y >= 100, True, f'Wischen über {wo} scrollt'); t.pruef(f'gewischt über {wo}')
        t.greif(5, dauer=200); t.fuehre(0, -120, 10); a.wait_for_timeout(700); t.soll(a.evaluate('hoch17()'), None, 'nach dem Wischen liegen gelassen und abgehoben'); t.los(); t.pruef('erst gewartet, dann gewischt')
        for dauer in (0, 60, 300): t.greif(2, dauer=dauer); t.los(); t.pruef(f'{dauer} ms getippt')
        yield soll13(a.evaluate('JSON.stringify(store.game)'), vorher, 'Spielstand')
        for act in ('dec', 'pad', 'inc'):
            wo = '#app ' + akt(act, i=3); m = a.evaluate("s => { const e = document.querySelector(s); e.scrollIntoView({ block: 'center' }); const r = e.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }", wo); t.finger('touchStart', m); a.wait_for_timeout(700); t.soll(a.evaluate('hoch17()'), None, f'{act} gehalten hebt ab'); t.los(); a.evaluate('() => { ui.sheet = null; renderLayer(); }'); t.soll(a.evaluate('lage17().leute'), t.leute, f'{act} gehalten'); a.context.clock.fast_forward(300)
        tippe(a, '#app ' + akt('pad', i=3)); tippe(a, '#layer ' + akt('padset', v=0)); w = a.evaluate('store.game.rounds[0].bids[3]'); yield soll13(w, 0, 'Zahl'); tippe(a, '#app ' + akt('inc', i=3)); yield soll13(a.evaluate('store.game.rounds[0].bids[3]'), 1, 'Plus'); yield from t.f
    runde17('AK-6: Wischen scrollt, Tippen und gehaltene Knöpfe sortieren nichts um', wischen17)
    # AK-7: Jede Art, etwas einzutragen, macht die Reihenfolge fest. Was nichts einträgt, lässt sie offen.
    def eintrag(*tipps, **o):
        def tun(a):
            t = Runde1(a, **o); t.noch_offen('vorher')
            for x in tipps: tippe(a, x)
            t.fest('nach dem Eintrag'); lade(a); helfer13(a, False); t.cdp = a.context.new_cdp_session(a); t.fest('nach dem Neuladen')
            tippe(a, akt('home')); tippe(a, akt('newgame')); tippe(a, akt('home')); tippe(a, akt('resumepaused', k=0)); t.fest('unterbrochen und fortgesetzt'); yield from t.f
        return tun
    PLUS, MINUS, NULL17 = '#app ' + akt('inc', i=2), '#app ' + akt('dec', i=2), ['#app ' + akt('pad', i=1), '#layer ' + akt('padset', v=0)]
    TIPP17 = ['#app ' + akt('pass', i=1), akt('passshow'), akt('passset', v=0)]
    for was, tipps, o in [('Plus', [PLUS], {}), ('Plus und wieder auf 0', [PLUS, MINUS], {}), ('in der Auswahl 0 gewählt', NULL17, {}), ('Vorhersagen fertig und zurück', [akt('confirmbids'), akt('backbids')], {}), ('verdeckter Tipp 0', TIPP17, dict(art='Verdeckter Tipp')), ('geheimer Tipp 0', TIPP17, dict(art='Geheime Vorhersage')),
        ('Extrem, erstes Siegel und zurück', ['#app ' + akt('inc', i=1, f='w'), '#app ' + akt('dec', i=1, f='w')], dict(art='Extrem')), ('Extrem, Schwarzmagier gewählt und abgewählt', ['#app ' + akt('mage', i=0)] * 2, dict(art='Extrem')), ('Extrem, Siegel 0 in der Auswahl', ['#app ' + akt('pad', i=0, f='c'), '#layer ' + akt('padset', v=0)], dict(art='Extrem'))]: runde17(f'AK-7: Fest nach: {was}', eintrag(*tipps, **o))
    def spaeter17(a):
        t = Runde1(a); t.zieh(1, 0); p = Partie(a, 'Klassik', 4, saat=71); p.namen = a.evaluate('store.game.players.map(p => p.name)'); p.runde(); t.leute = a.evaluate('lage17().leute'); t.fest('Runde 2, noch nichts angesagt'); yield from t.f + p.f
    runde17('AK-7: In Runde 2 geht es nicht mehr', spaeter17)
    def zaehlt_nicht(a):
        t = Runde1(a); schritte = [('Minus bei 0', [MINUS]), ('Auswahl geöffnet und geschlossen', ['#app ' + akt('pad', i=1)]), ('Trumpf gewählt', [akt('trump'), '#layer ' + akt('settrump', v='red')]), ('Menü und Tabelle angesehen', [akt('tab', v='table'), akt('tab', v='round')])]
        for was, tipps in schritte: [tippe(a, x) for x in tipps]; a.evaluate('() => { ui.sheet = null; renderLayer(); }'); a.context.clock.fast_forward(300); t.noch_offen(was)
        t.zieh(0, 3); yield soll13(a.evaluate('store.game.rounds[0].trump'), 'red', 'Trumpf bleibt'); yield from t.f
    runde17('AK-7: Minus bei 0, abgebrochene Auswahl und Trumpf zählen nicht als Eintrag', zaehlt_nicht)
    def abgebrochen17(a): t = Runde1(a, art='Verdeckter Tipp'); tippe(a, '#app ' + akt('pass', i=1)); tippe(a, '#layer ' + akt('close')); t.noch_offen('Übergabe abgebrochen'); t.zieh(3, 0); yield from t.f
    runde17('AK-7: Eine abgebrochene Übergabe zählt nicht als Eintrag', abgebrochen17)
    # AK-8: Der Satz ist ganz zu lesen, nach dem Eintrag springt nichts
    def satz(tipps, **o):
        def tun(a):
            t = Runde1(a, **o); t.noch_offen('offen'); yield soll13(a.evaluate("(() => { const s = document.querySelector('#app .uhint').getBoundingClientRect(), k = document.querySelector('#app .pl, #app .exw').getBoundingClientRect(); return s.bottom <= k.top; })()"), True, 'der Satz steht frei über der Liste')
            vorher = a.evaluate('knoepfe17()')
            for x in tipps: tippe(a, x)
            a.context.clock.fast_forward(300); yield soll13(a.evaluate('satz17()'), '', 'Satz danach'); yield soll13(a.evaluate('knoepfe17()'), vorher, 'Lage der Knöpfe'); yield from t.f
        return tun
    for br in (390, 320):
        for was, tipps, o in [('Plus', [PLUS], {}), ('Plus/Minus Eins', [PLUS], dict(pm=True)), ('0 gewählt', NULL17, dict(n=10)), ('verdeckter Tipp', TIPP17, dict(art='Verdeckter Tipp')), ('Extrem', ['#app ' + akt('inc', i=1, f='c')], dict(art='Extrem'))]: runde17(f'AK-8: Satz lesbar, danach springt nichts: {was}, {br} px', satz(tipps, **o), breite=br)
    # AK-9: Weite Wege mit Mitscrollen, mit Werbefläche. Danach liegt die Karte frei.
    def weit17(art, n):
        def tun(a):
            t = Runde1(a, art=art, n=n)
            for von, nach in [(n - 1, 0), (0, n - 1), (n // 2, 0), (1, n - 1), (n - 1, n // 2)]:
                rand = nach in (0, n - 1); t.greif(von); t.bis(nach)
                if rand: a.wait_for_timeout(700); t.soll([x[2] for x in a.evaluate('reihe17()')].index(True), nach, f'{von + 1} auf {nach + 1}, am Rand gewartet')
                t.los(); t.merke(von, nach); t.pruef(f'{von + 1} auf {nach + 1}')
                if rand: t.soll(a.evaluate("k => { const r = [...document.querySelectorAll('#app .pl, #app .exw')][k].getBoundingClientRect(); return r.top >= 0 && r.bottom <= document.querySelector('.nav').getBoundingClientRect().top; }", nach), True, f'{von + 1} auf {nach + 1}: die Karte liegt ganz frei')
            yield from t.f
        return tun
    for br, ho in [(390, 844), (320, 568), (844, 390)]: runde17(f'AK-9: Zehn Spieler, jeder Platz erreichbar, {br} x {ho}', weit17('Klassik', 10), breite=br, hoehe=ho)
    runde17('AK-9: Extrem mit fünf Spielern, 320 x 568', weit17('Extrem', 5), breite=320, hoehe=568)
    # AK-10: Jeder Abbruch stellt alles zurück, auch was danach noch vom Finger kommt, ändert nichts. Der nächste Versuch geht.
    def abbruch(wie, zurueck=None):
        def tun(a):
            t = Runde1(a); vorher = a.evaluate('JSON.stringify(store)')
            for warten in (True, False):  # während des Ziehens und noch beim Halten
                t.greif(3, dauer=620 if warten else 200)
                if warten: t.fuehre(0, -140); t.soll(bool(a.evaluate('hoch17()')), True, 'vorher abgehoben')
                wie(a, t); a.wait_for_timeout(60); t.soll(a.evaluate('rest17()'), [], 'gleich nach dem Abbruch'); a.wait_for_timeout(500); None if wie is anruf else t.los(); zurueck and zurueck(a); a.wait_for_timeout(100); t.pruef('nach dem Abbruch'); t.soll(a.evaluate('JSON.stringify(store)'), vorher, 'Speicher')
            t.zieh(3, 0); yield from t.f
        return tun
    def zweiter(a, t): t.finger('touchStart', t.xy, [t.xy[0] + 90, 500]); a.wait_for_timeout(40); t.finger('touchMove', t.xy, [t.xy[0] + 90, 480])
    def app_weg(a, t): a.evaluate("() => { window.weg = true; document.dispatchEvent(new Event('visibilitychange')); }")
    def anruf(a, t): t.finger('touchCancel')
    def app_da(a): a.evaluate("() => { window.weg = false; document.dispatchEvent(new Event('visibilitychange')); }")
    runde17('AK-10: Zweiter Finger bricht ab', abbruch(zweiter)); runde17('AK-10: App-Wechsel bricht ab', abbruch(app_weg, app_da)); runde17('AK-10: Anruf bricht ab', abbruch(anruf))
    runde17('AK-10: Fenster verliert den Fokus', abbruch(lambda a, t: a.evaluate("() => { window.dispatchEvent(new Event('blur')); }"))); runde17('AK-10: Drehen bricht ab', abbruch(lambda a, t: a.set_viewport_size({'width': 844, 'height': 390}), lambda a: a.set_viewport_size({'width': 390, 'height': 844})))
    # AK-11 und AK-12: das Fenster, mit dem Finger, mit der Tastatur und so, wie ein Vorleseprogramm es liest
    def zeilen17(t): n = t.n; return [[x[1], x[2], 'runter' if not k else 'hoch' if k == n - 1 else 'hoch,runter'] for k, x in enumerate(t.leute)]
    def fenster_auf(a): tippe(a, akt('menu')); tippe(a, '#layer ' + akt('ordnen'))
    def fenster17(**o):
        def tun(a):
            t = Runde1(a, **o); fenster_auf(a); n = t.n; yield soll13(a.evaluate('fenster17()'), zeilen17(t), 'Fenster zu Beginn')
            for act, k in [('hoch', n - 1), ('hoch', 1), ('runter', 0), ('runter', n - 2), ('hoch', n - 2)]:
                tippe(a, '#layer ' + akt(act, k=k)); t.merke(k, k + (-1 if act == 'hoch' else 1)); yield soll13(a.evaluate('fenster17()'), zeilen17(t), f'{act} auf Platz {k + 1}')
            tippe(a, '#layer ' + akt('close') + '.btn'); a.context.clock.fast_forward(300); t.pruef('nach dem Schließen'); t.zieh(0, n - 1); fenster_auf(a); yield soll13(a.evaluate('fenster17()'), zeilen17(t), 'nach dem Ziehen'); yield from t.f
        return tun
    for o in [{}, dict(n=3), dict(n=10), dict(art='Extrem', erster=2), dict(art='Junior', n=6)]: runde17(f'AK-11: Fenster „Reihenfolge ändern“ wirkt wie das Ziehen {o or ""}', fenster17(**o), breite=320 if o.get('n') == 10 else 390)
    def tastatur(a):
        t = Runde1(a); a.keyboard.press('Tab'); a.focus('#app ' + akt('menu')); a.keyboard.press('Enter'); a.focus('#layer ' + akt('ordnen')); a.keyboard.press('Enter'); yield soll13(a.evaluate('document.activeElement.textContent'), 'Reihenfolge ändern', 'Fokus nach dem Öffnen')
        name = lambda: a.evaluate("[document.activeElement.getAttribute('aria-label'), document.getElementById('ansage').textContent]"); a.get_by_role('button', name='Nach oben: Dora').focus()
        for k, soll in [(2, ['Nach oben: Dora', 'Dora, Platz 2 von 4']), (1, ['Nach unten: Dora', 'Dora, Platz 1 von 4'])]: a.keyboard.press('Enter'); t.merke(k, k - 1); yield soll13(name(), soll, 'Fokus und Ansage')
        for k in (0, 1, 2): a.keyboard.press('Space'); t.merke(k, k + 1); yield soll13(name(), [f'Nach {"unten" if k < 2 else "oben"}: Dora', f'Dora, Platz {k + 2} von 4'], 'Fokus und Ansage')
        yield soll13([a.get_by_role('button', name=re.compile('^Nach (oben|unten): ')).count(), a.get_by_role('status').count() >= 1], [6, True], 'Knöpfe mit Namen, Ansage als Statusmeldung')
        yield soll13(a.evaluate("[...document.querySelectorAll('#layer .ordz button')].filter(e => { const r = e.getBoundingClientRect(); return r.width < 44 || r.height < 44; }).length"), 0, 'Knöpfe unter 44 px'); a.evaluate('() => { ui.sheet = null; renderLayer(); }'); a.context.clock.fast_forward(300); t.pruef('danach'); yield from t.f
    runde17('AK-12: Mit der Tastatur: Name, Ansage und Fokus bleiben bei der Person', tastatur)
    def im_bild(a):
        t = Runde1(a, n=10); fenster_auf(a)
        for k in range(9): tippe(a, '#layer ' + akt('runter', k=k)); yield soll13(a.evaluate("k => { const r = document.querySelectorAll('#layer .ordz')[k].getBoundingClientRect(); return r.top >= 0 && r.bottom <= document.getElementById('adbar').getBoundingClientRect().top; }", k + 1), True, f'Platz {k + 2} zu sehen')
    runde17('AK-12: Die Person bleibt im Fenster zu sehen, zehn Spieler, 320 x 568', im_bild, breite=320, hoehe=568)
    # AK-13
    def handy17(art):
        def tun(a):
            t = Runde1(a, art=art); t.zieh(3, 0); t.zieh(1, 3)
            for x in t.leute:
                m = a.locator(f'#app .pl:has(.nm b:text-is("{x[2]}")) [data-act="pass"]'); i = m.get_attribute('data-i'); tippe(a, '#app ' + akt('pass', i=i)); yield soll13(a.locator('#layer h2').inner_text(), f'Handy an {x[2]}', 'Übergabe'); tippe(a, akt('passshow')); tippe(a, akt('passset', v=1 if x[2] == 'Clara' else 0))
            yield soll13({p[0]: p[1] for p in a.evaluate('store.game.players.map((p, i) => [p.name, store.game.rounds[0].bids[i]])')}, {'Anna': 0, 'Ben': 0, 'Clara': 1, 'Dora': 0}, 'Tipps'); yield from t.f
        return tun
    for art in ('Verdeckter Tipp', 'Geheime Vorhersage'): runde17(f'AK-13: {art}, das Handy geht an den richtigen Namen', handy17(art)); runde17(f'AK-13: {art}, umsortiert und gespielt', ab17((0, 3), (1, 0), art=art, n=5, spiele=3))
    # AK-14
    for n, erster, schritte in [(4, 0, [(3, 0)]), (4, 2, [(2, 0), (3, 1)]), (3, 1, [(0, 2)]), (5, 4, [(4, 1), (0, 4)])]: runde17(f'AK-14: Extrem mit {n} Spielern, {NAMEN[erster]} bleibt Geber, danach reihum', ab17(*schritte, art='Extrem', n=n, erster=erster, spiele=3))
    # AK-15
    def neu_geladen(netz):
        def tun(a):
            t = Runde1(a); t.zieh(2, 0)
            if not netz: a.evaluate('navigator.serviceWorker.ready.then(() => true)'); lade(a); a.context.set_offline(True)
            for von, nach in [(3, 1), (0, 2)]: lade(a); helfer13(a, False); a.evaluate(BAU17); t.cdp = a.context.new_cdp_session(a); t.pruef('nach dem Laden'); t.noch_offen('nach dem Laden'); t.zieh(von, nach)
            yield from t.f
        return tun
    runde17('AK-15: Neu geladen, die Reihenfolge ist da und lässt sich weiter ändern', neu_geladen(True)); runde17('AK-15: Offline gestartet, dasselbe', neu_geladen(False))
    # AK-16: Spiele aus 1.3.12 kennen den Merker nicht. Laden ändert nichts an ihnen, offen ist nur Runde 1 mit lauter Nullen.
    ALT17 = """(() => { const neu = (nr, o, f) => { const g = partie(nr, { namen: ['Anna', 'Ben', 'Clara', 'Dora'], ...o, laeuft: true, runden: 1 }); g.rounds = [newRound(g, 0)]; g.current = 0; g.bidMode = (o || {}).bid || 'open'; if (f) f(g.rounds[0], g); return g; };
      return { offen: [neu(1), neu(2, { edition: 'jubi' }), neu(3, { edition: 'junior' }), neu(4, { edition: 'extreme' }), neu(5, { bid: 'hidden' }), neu(6, {}, rd => { rd.trump = 'red'; }), neu(7, { mode: 'maximus' })],
        fest: [neu(11, {}, rd => { rd.bids[1] = 1; }), neu(12, {}, rd => { rd.phase = 'tricks'; rd.tricks = [0, 0, 0, 0]; }), neu(13, {}, rd => { rd.tricks = [0, 0, 0, 0]; }), neu(14, { bid: 'hidden' }, rd => { rd.tipped[2] = true; }), neu(15, { bid: 'secret' }, rd => { rd.tipped[0] = true; }),
          neu(16, { edition: 'extreme' }, rd => { rd.ex.w[2] = 1; }), neu(17, { edition: 'extreme' }, rd => { rd.ex.mage = 0; }), partie(18, { laeuft: true, runden: 1 }), partie(19, { edition: 'extreme', laeuft: true, runden: 2 })] }; })()"""
    def alte(a):
        alle = a.evaluate(ALT17); f = []
        for art in ('offen', 'fest'):
            for g in alle[art]:
                a.evaluate("g => localStorage.setItem('wizard-block-v1', JSON.stringify({ ...store, history: [partie(90), partie(91, { edition: 'extreme' })], paused: [partie(92, { laeuft: true })], game: g }))", g); vorher = sp13(a); helfer13(a); jetzt = sp13(a)
                f.append(soll13([jetzt[x] for x in ('game', 'paused', 'history')] == [vorher[x] for x in ('game', 'paused', 'history')], True, f'{g["id"]}: nach dem Laden unverändert')); f.append(soll13(a.evaluate('offen(store.game)'), art == 'offen', f'{g["id"]}: offen'))
        for g in alle['offen'][:5]:
            a.evaluate("g => localStorage.setItem('wizard-block-v1', JSON.stringify({ ...store, game: g }))", g); helfer13(a); t = Runde1(a, 'Extrem' if g['edition'] == 'extreme' else 'Klassik', 4, anlegen=False); t.geber = t.leute[0] if t.ex else None; t.zieh(3, 1); f += t.f
        for g in alle['fest'][:2] + alle['fest'][5:7]: a.evaluate("g => localStorage.setItem('wizard-block-v1', JSON.stringify({ ...store, game: g }))", g); helfer13(a); t = Runde1(a, n=4, anlegen=False); t.fest(g['id']); f += t.f
        yield from f
    runde17('AK-16: Spiele aus der Version davor: unverändert, offen nur in Runde 1 mit lauter Nullen', alte)
    # Randfälle
    def liegt(a):
        t = Runde1(a); vorher = a.evaluate('JSON.stringify(store)'); a.evaluate("() => { window.geklickt = 0; document.addEventListener('click', () => geklickt++, true); }")
        t.greif(1); t.los(); t.pruef('gehalten und losgelassen'); t.greif(1); t.fuehre(0, 60); t.fuehre(0, -60); t.los(); t.pruef('zurückgelegt'); yield soll13([a.evaluate('JSON.stringify(store)') == vorher, a.evaluate('geklickt')], [True, 0], 'Speicher gleich, kein Tipp ausgelöst'); yield from t.f
    runde17('Halten ohne Bewegung und Zurücklegen ändern nichts', liegt)
    def woanders(a):
        t = Runde1(a); a.evaluate("() => { window.geklickt = 0; document.addEventListener('click', () => geklickt++, true); }")
        for wo, von in [('#app ' + akt('inc', i=1), 0), ('#app .val', 2), ('#adbar', 1), ('#app ' + akt('confirmbids'), 0)]:
            t.greif(von); m = a.evaluate("s => { const r = document.querySelector(s).getBoundingClientRect(); return [r.left + r.width / 2, Math.min(r.top + r.height / 2, innerHeight - 5)]; }", wo); t.fuehre(m[0] - t.xy[0], m[1] - t.xy[1]); a.wait_for_timeout(700); ziel = [x[2] for x in a.evaluate('reihe17()')].index(True); t.los(); t.merke(von, ziel); t.pruef(f'über {wo} losgelassen')
        t.greif(0); t.fuehre(280, 90); ziel = [x[2] for x in a.evaluate('reihe17()')].index(True); t.los(); t.merke(0, ziel); t.pruef('neben der Liste losgelassen'); yield soll13([a.evaluate('geklickt'), a.evaluate('store.game.rounds[0].bids')], [0, [0] * 4], 'kein Knopf ausgelöst'); yield from t.f
    runde17('Über Plus, Zahl, Werbefläche, Knopf und neben der Liste losgelassen: der nächste Platz gilt', woanders)
    runde17('Gleiche Namen: Person, Farbe und Kürzel bleiben zusammen', ab17((3, 0), (2, 1), (0, 3), namen=['Anna', 'Anna', 'Dora', 'Anna']))
    runde17('Lange Namen, 320 px', ab17((3, 0), (1, 3), namen=['Maximiliane-Sofi', 'Bartholomäus-Jan', 'WWWWWWWWWWWWWWWW', 'Friederike-Luise'], pm=True), breite=320)
    def hellsehen17(a): waehle(a, 'Klassik', 4, namen=NAMEN[:4]); schalte(a, akt('toggle', k='hellsehen'), True); tippe(a, akt('start')); t = Runde1(a, anlegen=False); t.noch_offen('Hellsehen'); t.zieh(3, 0); yield from t.f
    runde17('Hellsehen', hellsehen17)
    def am_kreis(a): t = Runde1(a); t.zieh(3, 0, '.av'); t.zieh(0, 2, '.nm > span'); yield from t.f
    runde17('Auch der Farbkreis und die Zeile unter dem Namen lassen sich greifen', am_kreis)
    def gemischt(saat, art, n):
        def tun(a):
            z = Zufall(saat); t = Runde1(a, art=art, n=n, erster=z.bis(n - 1))
            for k in range(16):
                von, nach = z.bis(n - 1), z.bis(n - 1)
                if z.bis(2): t.zieh(von, nach)
                elif von: fenster_auf(a); tippe(a, '#layer ' + akt('hoch', k=von)); t.merke(von, von - 1); tippe(a, '#layer ' + akt('close') + '.btn'); a.context.clock.fast_forward(300); t.pruef('im Fenster nach oben')
                if t.f: yield f'Schritt {k + 1}: ' + t.f[0]; return
            t.partie(2, saat); yield from t.f
        return tun
    for saat, art, n in [(1, 'Klassik', 5), (2, 'Extrem', 5), (3, 'Jubiläum', 7)]: runde17(f'16 zufällige Schritte, ziehen und Fenster gemischt, {art} mit {n} Spielern', gemischt(saat, art, n))
    def revanche17(a):
        t = Runde1(a); t.zieh(3, 0); t.partie(1); namen17 = [x[2] for x in t.leute]; menue13(a, 'finishnow', 'dofinish'); tippe(a, '#app ' + akt('rematch')); x = a.evaluate('lage17()'); yield soll13(x['gibt'], namen17[0], 'es gibt die nächste Person'); r = Runde1(a, anlegen=False); r.noch_offen('Revanche'); r.zieh(2, 0); r.partie(2, 77); yield from t.f + r.f
    runde17('Revanche: Runde 1 ist wieder offen', revanche17)
    def maus17(a):
        t = Runde1(a)
        def zug17(von, nach, warten=620):
            x, y = a.evaluate("k => punkt17(k, '.nm')", von); a.mouse.move(x, y); a.mouse.down(); a.wait_for_timeout(warten)
            for _ in range(60):
                r = [q[2] for q in a.evaluate('reihe17()')]
                if True not in r or r.index(True) == nach: break
                y += 10 if nach > r.index(True) else -10; a.mouse.move(x, y); a.wait_for_timeout(16)
        zug17(3, 1); a.mouse.up(); a.wait_for_timeout(60); t.merke(3, 1); t.pruef('mit der Maus gezogen'); x, y = a.evaluate("k => punkt17(k, '.nm')", 0); a.mouse.move(x, y); a.mouse.down(); a.mouse.move(x, y + 80); a.wait_for_timeout(700); a.mouse.up(); t.pruef('ohne Halten gezogen'); zug17(0, 2); a.keyboard.press('Escape'); t.soll(a.evaluate('rest17()'), [], 'nach Escape'); a.mouse.up(); t.pruef('mit Escape abgebrochen'); yield from t.f
    runde17('Maus am Rechner: Halten und Ziehen, Escape bricht ab', maus17, breite=1000, hoehe=800)
    def bewegt(a):
        a.emulate_media(reduced_motion='no-preference'); t = Runde1(a); a.wait_for_timeout(900)
        for von, nach in [(3, 0), (0, 2), (1, 3)]: t.greif(von); t.bis(nach); a.wait_for_timeout(250); t.los(); a.wait_for_timeout(350); t.merke(von, nach); t.pruef(f'{von + 1} auf {nach + 1}')
        yield from t.f
    runde17('Mit Bewegung: Die Karten gleiten an ihren Platz und liegen dann richtig', bewegt)
    def zoom17(a):
        a.evaluate("() => document.querySelector('meta[name=viewport]').setAttribute('content', 'width=device-width, initial-scale=1, viewport-fit=cover')"); t = Runde1(a); x, y = a.evaluate("k => punkt17(k, '.nm')", 1); schnell(a, [(x, y)] * 3, 60); t.pruef('dreimal schnell getippt'); yield soll13(round(a.evaluate('visualViewport.scale'), 1), 1.0, 'Zoom nach dem Doppeltipp')
        finger(a, [(x + 60, y, -50, 0), (x + 90, y, 80, 0)]); yield soll13(a.evaluate('visualViewport.scale') > 1.3, True, 'zwei Finger auf den Namen zoomen'); yield soll13(a.evaluate('rest17()'), [], 'danach'); yield from t.f
    runde17('Doppelt tippen auf einen Namen zoomt nicht, zwei Finger zoomen weiter', zoom17)
    # Zweites Fenster (WB-009): Was dort eingetragen ist, gilt. klick17 bedient das andere Fenster, ohne dass dieses den Fokus verliert.
    def klick17(pg, wo): pg.evaluate('s => { document.querySelector(s).click(); }', wo)
    def nebenher(taub, im_fenster):
        def tun(a, z):
            t = Runde1(a); warte13(z, "!!store.game && store.game.players.length === 4"); tippe(z, akt('resume')); z.evaluate(BAU17); z.evaluate('t => { window.taub = t; }', taub); s = Runde1(z, anlegen=False)
            if im_fenster: fenster_auf(z)
            else: s.greif(3); s.fuehre(0, -140); s.soll(bool(z.evaluate('hoch17()')), True, 'abgehoben')
            klick17(a, PLUS); vorher = sp13(a)['game']
            if not taub: warte13(z, 'store.game.fest === true'); yield soll13([z.evaluate('ui.sheet'), z.evaluate('rest17()')], [None, []], 'Fenster zu, nichts abgehoben')
            if im_fenster and taub: tippe(z, '#layer ' + akt('hoch', k=2))
            elif not im_fenster: s.los()
            z.wait_for_timeout(100); yield soll13([sp13(z)['game'] == vorher, z.evaluate('store.game.rounds[0].bids[2]')], [True, 1], 'der Stand von dort gilt'); yield soll13(meldung13(z) != '' if taub or im_fenster else True, True, 'eine Meldung sagt es'); ruhig13(z); s.fest('danach'); yield from t.f + s.f
        return tun
    for taub in (False, True):
        for im in (False, True): runde17(f'Zweites Fenster trägt etwas ein, {"„Reihenfolge ändern“ ist offen" if im else "während hier gezogen wird"}{", erst beim Loslassen bemerkt" if taub else ""}', nebenher(taub, im), n=2)
    def auswahl_offen(a, z):
        t = Runde1(a); warte13(z, '!!store.game'); tippe(z, akt('resume')); tippe(z, '#app ' + akt('pad', i=2)); wer = z.locator('#layer h3').inner_text(); t.zieh(1, 0); z.bring_to_front(); warte13(z, '!ui.sheet'); yield soll13([wer, 'Auswahl ist geschlossen' in meldung13(z), sp13(z)['game']['rounds'][0]['bids']], ['Clara', True, [0] * 4], 'Auswahl'); yield from t.f
    runde17('Zweites Fenster sortiert um, während hier eine Zahl gewählt wird: Die Auswahl schließt sich', auswahl_offen, n=2)
    # Bilder für die Übergabe
    if BILDER:
        for th in ('dark', 'light'):
            for br, ho, art, n in [(390, 844, 'Klassik', 4), (320, 568, 'Klassik', 4), (390, 844, 'Extrem', 4), (320, 568, 'Extrem', 4), (320, 568, 'Klassik', 10)]:
                def fotos17(a):
                    foto = lambda nr: (a.wait_for_timeout(350), a.screenshot(path=str(BILDER / f'wb012_{th}_{br}_{art.lower()}{n}_{nr}.png'))); t = Runde1(a, art=art, n=n); a.evaluate("() => scrollTo(0, document.querySelector('#app .uhint').offsetTop - 60)"); foto('1_offen'); t.greif(n - 1); t.bis(1); foto('2_ziehen'); t.los(); t.merke(n - 1, 1); foto('3_losgelassen')
                    fenster_auf(a); foto('4_fenster'); tippe(a, '#layer ' + akt('close') + '.btn'); a.context.clock.fast_forward(300); tippe(a, '#app ' + akt('inc', i=1)); a.evaluate("() => scrollTo(0, document.querySelector('#app .uhint').offsetTop - 60)"); foto('5_eingetragen'); yield from t.f
                runde17(f'Bilder, {art} mit {n}, {br} px, {th}', fotos17, breite=br, hoehe=ho, thema=th)
    # AK-17: Gegenproben. Jede stellt einen Fehler her und muss auffallen.
    def nur_wischen(a): t = Runde1(a, n=10); t.greif(5, dauer=0); t.fuehre(0, -150, 10); t.soll(a.evaluate('hoch17()'), None, 'beim Wischen abgehoben'); t.los(); a.wait_for_timeout(120); t.pruef('gewischt'); yield from t.f
    SPERRE17 = "  if (g.fest || g.current !== 0 || g.rounds.length > 1 || rd.done || rd.phase === 'tricks') return false;"
    GEGEN17 = [('ohne Sperre nach dem ersten Eintrag', SPERRE17, '  return true;', eintrag(PLUS)), ('eine gewählte 0 zählt nicht als Eintrag', 'if (g.fest || ', 'if (', eintrag(*NULL17)), ('die Marke „Geber“ bleibt bei der Person', "if (g.edition === 'extreme') reihe(", 'if (true) reihe(', anna_oben), ('schon ein Wischen sortiert um', 'HALTEN = 450', 'HALTEN = 0', nur_wischen),
        ('der Geber wechselt bei Extrem', "  if (g.edition === 'extreme') reihe(g, ps => ps.splice(0, ps.length, ...leute));", "  if (g.edition === 'extreme') g.players.splice(0, leute.length, ...leute);", ab17((3, 0), art='Extrem')), ('kein Mitscrollen', "if (ziel !== y) window.scrollTo({ top: ziel, behavior: 'instant' });", '', weit17('Klassik', 10)),
        ('zweiter Finger bricht nicht ab', 'if (e.touches.length > 1) zugWeg();', '', abbruch(zweiter)), ('Zeile verschwindet nach dem Eintrag', "satz = r ? '' :", "satz = r || !frei ? '' :", satz([PLUS]))]
    for was, x, y, tun in GEGEN17: runde17('', tun, html=seite.replace(x, y)); ok(seite.count(x) == 1 and bool(letzte13) and ('abgebrochen' not in letzte13[0] or was == 'kein Mitscrollen'), f'WB-012, AK-17: {was}: fällt auf ({(letzte13 or ["nichts"])[0][:110]})')
    # 18. Plus und Minus sitzen mittig (WB-013)
    # Gemessen wird am Bildschirmfoto in vierfacher Auflösung: Wo liegt das gezeichnete Zeichen, wo die Mitte des Knopfs? Das hängt an keiner Angabe im Code.
    ZU18 = .75  # so weit darf die Mitte danebenliegen, Browser runden Flächen auf ganze Punkte
    BAU18 = """() => {
      window.knoepfe18 = () => [...document.querySelectorAll((document.querySelector('#layer .ov') ? '#layer' : '#app') + ' .stp button:not(.val)')];
      window.hin18 = k => { const e = knoepfe18()[k]; e.scrollIntoView({ block: 'center', behavior: 'instant' }); return kasten18(k); };
      window.kasten18 = k => { const e = knoepfe18()[k], r = e.getBoundingClientRect(); return { x: r.left, y: r.top, b: r.width, h: r.height, plus: e.dataset.act === 'inc', klein: !!e.closest('.sm, .ex'), wer: wer12(e) }; };
      window.wert18 = k => { const t = knoepfe18()[k].parentNode.querySelector('.val').textContent; return t === '·' ? null : Number(t); };
      window.lage18 = () => [...document.querySelectorAll('.stp, .stp button')].map(e => { const r = e.getBoundingClientRect(); return [r.left, r.top + scrollY, r.width, r.height].map(x => Math.round(x * 100) / 100).join(' ') + (e.matches('.val') ? ' ' + getComputedStyle(e).fontSize : '') + (e.matches('button') ? ' ' + getComputedStyle(e).backgroundColor : ''); });
      window.flaeche18 = () => knoepfe18().map(e => mass12(e));
    }"""
    LUPE18 = """async ([png, links, oben, r]) => {
      const bild = await createImageBitmap(await (await fetch('data:image/png;base64,' + png)).blob()), c = new OffscreenCanvas(bild.width, bild.height).getContext('2d', { willReadFrequently: true }); c.drawImage(bild, 0, 0);
      const d = c.getImageData(0, 0, bild.width, bild.height).data, farbe = (x, y) => [0, 1, 2].map(i => d[(y * bild.width + x) * 4 + i]), weit = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
      const mx = links * 4, my = oben * 4, x0 = Math.ceil(mx - r * 4), x1 = Math.floor(mx + r * 4), y0 = Math.ceil(my - r * 4), y1 = Math.floor(my + r * 4), zahl = new Map();
      for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) { const k = farbe(x, y).join(); zahl.set(k, (zahl.get(k) || 0) + 1); }
      const grund = [...zahl].sort((a, b) => b[1] - a[1])[0][0].split(',').map(Number); let strich = grund; for (const k of zahl.keys()) { const f = k.split(',').map(Number); if (weit(f, grund) > weit(strich, grund)) strich = f; }
      const an = (x, y) => weit(farbe(x, y), grund) > weit(strich, grund) / 2; let l = 1e9, re = -1, o = 1e9, u = -1;
      for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) if (an(x, y)) { l = Math.min(l, x); re = Math.max(re, x + 1); o = Math.min(o, y); u = Math.max(u, y + 1); }
      if (re < 0 || weit(strich, grund) < 60) return null;
      let dick = 0; const arm = Math.round(l + (re - l) / 5); for (let y = o; y < u; y++) dick += an(arm, y); // Dicke des waagerechten Strichs, links vom senkrechten
      return { dx: (l + re) / 2 / 4 - links, dy: (o + u) / 2 / 4 - oben, breit: (re - l) / 4, hoch: (u - o) / 4, dick: dick / 4, farbe: strich.join() }; }"""
    def geraet18(breite=390, thema='dark', html=None, schrift=True):
        c = b.new_context(viewport={'width': breite, 'height': 844}, device_scale_factor=4, has_touch=True, is_mobile=True, locale='de-DE', reduced_motion='reduce', service_workers='allow' if html is None and schrift else 'block'); c.set_default_timeout(5000)
        if not schrift: c.route('**/fonts/**', lambda r: r.abort())
        if html is not None: ersatz['/'] = (200, html.encode())
        pg = c.new_page(); pg.js = []; pg.on('pageerror', lambda e: pg.js.append(str(e))); pg.goto(URL); ersatz.clear(); bau18(pg, thema); return pg
    def bau18(pg, thema='dark'):
        for x in (BAU, BAU10, BAU11, BAU12, BAU18): pg.evaluate(x)
        pg.evaluate("t => { store.theme = t; applyTheme(); }", thema)
    lupe18 = b.new_page()
    def zeichen18(pg, k):
        """Ein Knopf: Lage, Größe und Farbe des Zeichens. Der Ausschnitt beginnt auf einem ganzen Punkt, sonst rundet das Foto selbst."""
        r = pg.evaluate('k => hin18(k)', k); return lies18(pg, r)
    def lies18(pg, r):
        x, y = int(r['x']) - 2, int(r['y']) - 2; foto = pg.screenshot(clip={'x': x, 'y': y, 'width': int(r['b']) + 6, 'height': int(r['h']) + 6})
        m = lupe18.evaluate(LUPE18, [base64.b64encode(foto).decode(), r['x'] - x + r['b'] / 2, r['y'] - y + r['h'] / 2, min(r['b'], r['h']) * .35]); return r, m
    def daneben18(r, m):
        if not m: return f'{r["wer"]}: kein Zeichen zu sehen'
        f = [f'{abs(m[a]):.2f} px zu weit {wort[m[a] > 0]}' for a, wort in (('dx', ('links', 'rechts')), ('dy', ('oben', 'unten'))) if abs(m[a]) > ZU18]; return f'{r["wer"]}: ' + ' und '.join(f) if f else ''
    def paar18(minus, plus, klein):
        """AK-3: Minus und Plus gleich breit, gleich dick, gleiche Farbe, höchstens 2 px größer oder kleiner als die Schriftzeichen bis 1.3.13 (gemessen 9,5 und 10,5 px, klein 8 und 9 px)"""
        f = [f'Plus und Minus verschieden: {w} {plus[a]} und {minus[a]}' for a, w in (('breit', 'Breite'), ('dick', 'Dicke')) if abs(plus[a] - minus[a]) > .25] + ([] if plus['farbe'] == minus['farbe'] else ['Plus und Minus in verschiedener Farbe'])
        return f + [f'{w} ist {m["breit"]} px breit, bisher {alt}' for w, m, alt in (('Minus', minus, 8 if klein else 9.5), ('Plus', plus, 9 if klein else 10.5)) if abs(m['breit'] - alt) > 2]
    def schau18(pg, tun, anzahl):
        """Alle Plus und Minus einer Ansicht. Liefert die Fehler und die größte Abweichung."""
        pg.evaluate('() => { ' + tun + ' }'); pg.wait_for_timeout(80); n = pg.evaluate('knoepfe18().length'); f = [] if n == anzahl else [f'{n} Knöpfe statt {anzahl}']; alle = [zeichen18(pg, k) for k in range(n)]; f += [x for x in (daneben18(r, m) for r, m in alle) if x]
        if all(m for _, m in alle): f += [f'{alle[k][0]["wer"]}: {x}' for k in range(0, n, 2) for x in paar18(alle[k][1], alle[k + 1][1], alle[k][0]['klein'])]
        return f + pg.js[:1], max([max(abs(m['dx']), abs(m['dy'])) for _, m in alle if m] or [0])
    def mitte18(was, pg, tun, anzahl):
        f, w = schau18(pg, tun, anzahl); ok(not f, f'WB-013, {was}: {anzahl} Knöpfe, höchstens {w:.2f} px daneben' + (': ' + ' | '.join(f[:4]) + (f' und {len(f) - 4} weitere' if len(f) > 4 else '') if f else ''))
    ORTE18 = [('Vorhersage, 3 Spieler, noch leer', 'spiel12({ n: 3, runden: 8, leer: true });', 6), ('Vorhersage, 3 Spieler', 'spiel12({ n: 3, runden: 8 });', 6), ('Vorhersage, 10 Spieler an der Obergrenze', 'spiel12({ n: 10, runden: 5, viel: true });', 20),
              ('Stiche, 3 Spieler', "spiel12({ n: 3, runden: 8, phase: 'tricks' });", 6), ('Stiche, 10 Spieler an der Obergrenze', "spiel12({ n: 10, runden: 5, phase: 'tricks', viel: true });", 20),
              ('Extrem, 3 Spieler', "spiel12({ ed: 'extreme', runden: 2 });", 18), ('Extrem, 5 Spieler, zweistellig', "spiel12({ ed: 'extreme', n: 5, runden: 2, viel: true });", 30),
              ('Runde bearbeiten, 3 Spieler', 'spiel12({ n: 3, runden: 8 }); bearb12();', 12), ('Runde bearbeiten, 10 Spieler', 'spiel12({ n: 10, runden: 5 }); bearb12();', 40), ('Runde bearbeiten in Extrem', "spiel12({ ed: 'extreme', runden: 2 }); bearb12();", 18)]
    def ansichten18():
        for breite18 in (390, 320):
            for thema18 in ('dark', 'light'):
                pg = geraet18(breite18, thema18)
                for was, tun, n in ORTE18: mitte18(f'AK-{2 if "Extrem" in was or "bearbeiten" in was else 1}: {was}, {breite18} px, {thema18}', pg, tun, n)
                pg.context.close()
    ansichten18()
    def ohne_schrift18():
        pg = geraet18(schrift=False); ok(pg.evaluate("![...document.fonts].some(f => f.status === 'loaded')"), 'WB-013, Randfall: Die Schrift ist wirklich nicht geladen')
        for k in (1, 5, 7): mitte18(f'Randfall: Schrift nicht geladen, {ORTE18[k][0]}', pg, *ORTE18[k][1:])
        pg.context.close()
    ohne_schrift18()
    def offline18():
        pg = geraet18(); pg.evaluate('navigator.serviceWorker.ready.then(() => true)'); pg.wait_for_timeout(300); pg.context.set_offline(True); pg.reload(); bau18(pg); mitte18('Randfall: offline gestartet, ' + ORTE18[1][0], pg, *ORTE18[1][1:]); pg.context.close()
    offline18()
    def gedrueckt18():
        pg = geraet18()
        for was, tun, _ in (ORTE18[1], ORTE18[5], ORTE18[7]):
            pg.evaluate('() => { ' + tun + ' }'); f = []
            for k in (0, 1):
                v = pg.evaluate('k => hin18(k)', k); pg.mouse.move(v['x'] + v['b'] / 2, v['y'] + v['h'] / 2); pg.mouse.down(); pg.wait_for_timeout(350); r, m = lies18(pg, pg.evaluate('k => kasten18(k)', k)); pg.mouse.up(); pg.wait_for_timeout(80)
                f += [x for x in (daneben18(r, m), '' if r['b'] < v['b'] - 1 else f'{r["wer"]}: wird beim Drücken nicht kleiner') if x]
            ok(not f, f'WB-013, Randfall: gedrückt bleibt das Zeichen in der Mitte, {was}' + (': ' + ' | '.join(f) if f else ''))
        pg.context.close()
    gedrueckt18()
    def tippen18():
        """AK-4: Mitte, Enden der Striche und Rand lösen genau einen Schritt aus"""
        pg = geraet18()
        for was, tun, k0 in [(ORTE18[1][0], ORTE18[1][1], 2), (ORTE18[3][0], ORTE18[3][1], 2), (ORTE18[5][0], ORTE18[5][1], 8), (ORTE18[7][0], ORTE18[7][1], 4), (ORTE18[9][0], ORTE18[9][1], 8)]:
            pg.evaluate('() => { ' + tun + ' }'); f = []; r = pg.evaluate('k => hin18(k)', k0 + 1); rx, ry = r['b'] / 2 - 1.5, r['h'] / 2 - 1.5
            if pg.evaluate('k => wert18(k)', k0) is None:  # aus „·“ macht der erste Tipp wie bisher 0
                schnell(pg, [(r['x'] + r['b'] / 2, r['y'] + r['h'] / 2)], 50); x = pg.evaluate('k => wert18(k)', k0); x == 0 or f.append(f'aus „·“ wird {x}')
            for wo, x, y in [('Mitte', 0, 0), ('linkes Ende', -4.5, 0), ('rechtes Ende', 4.5, 0), ('oberes Ende', 0, -4.5), ('unteres Ende', 0, 4.5), ('Rand links', -rx, 0), ('Rand rechts', rx, 0), ('Rand oben', 0, -ry), ('Rand unten', 0, ry)]:
                for k, schritt in ((k0 + 1, 1), (k0, -1)):
                    r = pg.evaluate('k => hin18(k)', k); vorher = pg.evaluate('k => wert18(k)', k); pg.touchscreen.tap(r['x'] + r['b'] / 2 + x, r['y'] + r['h'] / 2 + y); pg.wait_for_timeout(60); nachher = pg.evaluate('k => wert18(k)', k)
                    if nachher != vorher + schritt: f.append(f'{r["wer"]}, {wo}: aus {vorher} wird {nachher}')
            r = pg.evaluate('k => hin18(k)', k0 + 1); pg.evaluate('k => wert18(k)', k0) and f.append('steht danach nicht auf 0'); schnell(pg, [(r['x'] + r['b'] / 2, r['y'] + r['h'] / 2)] * 5, 50); x = pg.evaluate('k => wert18(k)', k0)
            if x != 5: f.append(f'fünfmal schnell Plus ergibt {x}')
            n = pg.evaluate('knoepfe18().length') // 2; namen = [pg.locator('#layer' if 'bearbeiten' in was else '#app').get_by_role('button', name=w, exact=True).count() for w in ('mehr', 'weniger')]
            if namen != [n, n]: f.append(f'AK-5: „mehr“ und „weniger“ {namen} mal statt je {n}')
            if pg.evaluate("knoepfe18().some(e => e.textContent.trim() || [...e.children].some(x => x.getAttribute('aria-hidden') !== 'true'))"): f.append('AK-5: Das Zeichen wird zusätzlich vorgelesen')
            ok(not f and not pg.js, f'WB-013, AK-4 und AK-5: {was}' + (': ' + ' | '.join((f + pg.js)[:4]) if f or pg.js else ''))
        pg.context.close()
    tippen18()
    # AK-7: Gegenprobe. Mit Textzeichen wie bis 1.3.13 muss jede Ansicht auffallen. AK-3: Knöpfe, Zahlen und Tippflächen liegen dabei genau gleich.
    def gegenprobe18():
        text = seite; einmal = []
        for x, y in [('${zeichen(I.minus)}', '−'), ('${zeichen(I.plus)}', '+'), ('place-items:center;box-shadow:0 1px 2px rgba(0,0,0,.06)}', 'place-items:center;font-size:21px;font-weight:500;box-shadow:0 1px 2px rgba(0,0,0,.06)}'), ('.stp.sm button:not(.val){width:34px;height:34px}', '.stp.sm button:not(.val){width:34px;height:34px;font-size:18px}'), ('width:100%;height:36px;border-radius:999px}', 'width:100%;height:36px;border-radius:999px;font-size:18px}')]: einmal.append(text.count(x)); text = text.replace(x, y)
        ok(einmal == [1] * 5, f'WB-013, AK-7: Die Gegenprobe findet ihre Stellen {einmal if einmal != [1] * 5 else ""}'.strip())
        for breite18 in (390, 320):
            neu, alt = geraet18(breite18), geraet18(breite18, html=text)
            for was, tun, n in ORTE18:
                if breite18 == 390 and '3 Spieler' in was and 'leer' not in was or was == ORTE18[9][0] and breite18 == 390: f, w = schau18(alt, tun, n); ok(sum('px zu weit unten' in x for x in f) == n, f'WB-013, AK-7: Textzeichen fallen auf, {was} ({f[0] if f else "nichts"})')
                lage = []
                for pg in (neu, alt): pg.evaluate('() => { ' + tun + ' }'); pg.wait_for_timeout(60); lage.append([pg.evaluate('lage18()'), pg.evaluate('flaeche18()')])
                ok(lage[0] == lage[1] and len(lage[0][1]) == n, f'WB-013, AK-3 und AK-4: {was}, {breite18} px: Knöpfe, Zahlen und Tippflächen wie in der Version davor' + ('' if lage[0] == lage[1] else f' ({next((x for x in zip(lage[0][0] + lage[0][1], lage[1][0] + lage[1][1]) if x[0] != x[1]), "")})'))
            neu.context.close(); alt.context.close()
    gegenprobe18()
    if BILDER:
        def bilder18():
            BILDER.mkdir(parents=True, exist_ok=True)
            for thema18 in ('dark', 'light'):
                for breite18 in (390, 320):
                    pg = geraet18(breite18, thema18)
                    for name18, k in [('vorhersage', 1), ('stiche', 3), ('extrem', 5), ('bearbeiten', 7)]: pg.evaluate('() => { ' + ORTE18[k][1] + ' scrollTo(0, 0); }'); pg.wait_for_timeout(300); pg.evaluate("() => { const s = document.querySelector('#layer .sh'); if (s) s.scrollTo(0, 0); }"); pg.screenshot(path=str(BILDER / f'wb013_{thema18}_{breite18}_{name18}.png'))
                    pg.context.close()
        bilder18()
    lupe18.close()
    b.close()
print(f'\n{len(fehler)} Fehler' if fehler else '\nAlles grün'); sys.exit(1 if fehler else 0)
