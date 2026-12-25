#!/usr/bin/env python3
"""Prüfungen für Stichblock (Repository wizard-block). Aufruf: python3 pruefungen/pruefen.py [--bilder ORDNER]
Startet die App lokal, spielt sie in der Handyansicht durch und meldet jeden Fehler. Ende mit 0 heißt alles grün.
Braucht: pip install playwright (ab 1.45) und Google Chrome oder Chromium. Dauert drei bis vier Minuten."""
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
    # 9. Ganze Partien in jeder Ausgabe, mit dem Finger gespielt und getrennt nachgerechnet (WB-004)
    # Alles Erwartete steht hier als feste Zahl oder eigene Rechnung, nichts davon kommt aus der App.
    # Ausgaben werden über ihre Kennung gewählt (data-v, data-k), nicht über den sichtbaren Namen.
    ARTEN = {'Klassik': ('classic', 'standard', 'open', ''), 'Verdeckter Tipp': ('classic', 'standard', 'hidden', ''), 'Geheime Vorhersage': ('classic', 'standard', 'secret', ''),
             'Einfarbig': ('classic', 'einfarbig', 'open', ''), 'Maximus': ('classic', 'maximus', 'open', ''), 'Jubiläum': ('jubi', '', 'open', ''), 'Junior': ('junior', '', '', ''),
             'Extreme': ('extreme', '', '', ''), 'Extreme, Grundwert 5': ('extreme', '', '', 'extremeBase5'), 'Extreme, langes Spiel': ('extreme', '', '', 'extremeLong')}
    SECHZIG = {3: 20, 4: 15, 5: 12, 6: 10, 7: 8, 8: 7, 9: 6, 10: 6}
    RUNDEN = {'Klassik': SECHZIG, 'Jubiläum': SECHZIG, 'Verdeckter Tipp': SECHZIG, 'Geheime Vorhersage': SECHZIG, 'Einfarbig': {3: 12, 4: 12}, 'Maximus': {n: 5 for n in range(3, 11)},
              'Junior': {3: 8, 4: 8, 5: 7, 6: 6}, 'Extreme': {3: 6, 4: 4, 5: 5}, 'Extreme, Grundwert 5': {3: 6}, 'Extreme, langes Spiel': {4: 8, 5: 10}}
    def karten(art, n, r):
        """Karten in Runde r, gezählt ab 1"""
        if art.startswith('Extreme'): return None
        return {3: 20, 4: 15, 5: 12, 6: 10, 7: 8, 8: 7, 9: 6, 10: 6}[n] if art == 'Maximus' else r + 3 if art == 'Einfarbig' else r
    # Tabelle „Wertung“ der Spezifikation. Klassik, Junior: Ansage, Stiche. Jubiläum: Ansage, Wolke, Stiche. Siegel: farbig, schwarz, weiß. Schwarzmagier: schwarze Siegel der anderen
    WERTUNG = {('Klassik', 0, 0): 20, ('Klassik', 3, 3): 50, ('Klassik', 3, 1): -20, ('Klassik', 1, 4): -30,
               ('Jubiläum', 2, 1, 3): 50, ('Jubiläum', 2, -1, 1): 30, ('Jubiläum', 2, -1, 2): -10, ('Jubiläum', 2, 1, 1): -20,
               ('Junior', 0, 0): 1, ('Junior', 1, 1): 1, ('Junior', 3, 3): 3, ('Junior', 3, 2): 0,
               ('Extreme', 2, 1, 1): 11, ('Extreme', 0, 0, 0): 0, ('Extreme', 'Schwarzmagier', 0): 4, ('Extreme', 'Schwarzmagier', 3): 1, ('Extreme', 'Schwarzmagier', 5): 0,
               ('Extreme, Grundwert 5', 'Schwarzmagier', 0): 5, ('Extreme, Grundwert 5', 'Schwarzmagier', 3): 2, ('Extreme, Grundwert 5', 'Schwarzmagier', 6): 0,
               ('Extreme, langes Spiel', 'Schwarzmagier', 0, 'erste Hälfte'): 4, ('Extreme, langes Spiel', 'Schwarzmagier', 0, 'zweite Hälfte'): 5}
    gesehen = {}  # Zeile der Tabelle -> (Punkte auf dem Bildschirm, Partie und Runde)
    def zeile(art, n, r, d, i):
        """Eingabe eines Spielers als Zeile der Tabelle „Wertung“"""
        if 'magier' in d:
            if d['magier'] != i: return ('Extreme', d['c'][i], d['b'][i], d['w'][i])
            z = (art, 'Schwarzmagier', sum(d['b'])); return z + (('erste' if r <= RUNDEN[art][n] / 2 else 'zweite') + ' Hälfte',) if art == 'Extreme, langes Spiel' else z
        if art == 'Junior': return (art, d['a'][i], d['t'][i])
        if d['wolke'] and d['wolke'][0] == i: return ('Jubiläum', d['a'][i], d['wolke'][1], d['t'][i])
        return ('Klassik', d['a'][i], d['t'][i])
    def rechne(art, n, r, d, i):
        """Eigene Rechnung nach den Regeln, unabhängig von roundScore der App"""
        if 'magier' in d:
            if d['magier'] != i: return 2 * d['c'][i] + 3 * d['b'][i] + 4 * d['w'][i]
            fuenf = art == 'Extreme, Grundwert 5' or (art == 'Extreme, langes Spiel' and r > RUNDEN[art][n] / 2)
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
        if art.startswith('Extreme'):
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
            s.namen = NAMEN[:n]; s.extreme = art.startswith('Extreme'); s.anzahl = RUNDEN[art][n]; s.d, s.r, s.f, s.jetzt = [], 1, [], None; s.titel = f'{art} mit {n} Spielern'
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
    zu(ganz('AK-4', 'Extreme', 3, saat=12, fest={1: ex(0, [0, 2, 0], [0, 0, 0], [0, 1, 0]), 2: ex(1, [2, 0, 0], [1, 0, 2], [1, 0, 0]), 3: ex(2, [0, 1, 0], [2, 3, 0], [0, 0, 0])}))
    zu(ganz('AK-4 und AK-5', 'Extreme, Grundwert 5', 3, 'light', saat=14, zwischen=extreme_korrektur, fest={1: ex(0, [0, 2, 0], [0, 0, 0], [0, 1, 0]), 2: ex(1, [1, 0, 0], [1, 0, 2], [0, 0, 0]), 3: ex(2, [0, 1, 0], [2, 4, 0], [0, 0, 0])}))
    zu(ganz('AK-4', 'Extreme, langes Spiel', 5, saat=15, fest={5: ex(3, [1, 0, 0, 0, 2], [0] * 5, [0, 1, 0, 0, 0]), 6: ex(0, [0, 0, 1, 0, 0], [0] * 5, [0, 0, 1, 0, 0])}))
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
    e, m = Partie(pg, 'Extreme', 4, saat=23), Partie(pg, 'Maximus', 3, saat=24); neu = geraet9('light')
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
    rand('Extreme', 5, 'Mehr als 6 schwarze Siegel sperren das Werten', siegel, fest={1: ex(4, [0] * 5, [3, 3, 0, 0, 0], [0] * 5)})
    pg.context.close()
    b.close()
print(f'\n{len(fehler)} Fehler' if fehler else '\nAlles grün'); sys.exit(1 if fehler else 0)
