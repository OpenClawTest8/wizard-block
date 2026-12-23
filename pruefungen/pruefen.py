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
    for was, d, soll in [('keine Sicherung', "'{\"a\":1}'", 'Keine Wizard-Block-Sicherung'), ('leere Datei', "''", 'Datei konnte nicht gelesen werden'), ('null', "'null'", 'Keine Wizard-Block-Sicherung')]:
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
    b.close()
print(f'\n{len(fehler)} Fehler' if fehler else '\nAlles grün'); sys.exit(1 if fehler else 0)
