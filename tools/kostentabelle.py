#!/usr/bin/env python3
"""Kostentabelle für Claude Code: Claude neben jedem weiteren Dienst, Datum und Uhrzeit in der Kopfzeile.

In die Antwort gehört **nur die Tabelle** (stdout). Die Zeile mit » davor geht nach stderr und ist eine
Kontrollzeile für Claude selbst: Sie nennt, wie viele Antworten zur Runde gezählt wurden und ab wann –
daran erkennt man sofort, wenn der Beginn der Runde falsch bestimmt wurde.

Aufruf:  python3 tools/kostentabelle.py [-v] [--ttl5]
  -v      zusätzlich Summen je Tag und je Modell
  --ttl5  Cache-Schreibpreis für 5-Minuten-Cache statt 1 Stunde
  --eichen <usd>  Eichfaktor neu setzen: Anthropics Gesamtsumme für DIESE Sitzung (aus get_session,
          external_metadata.usage.cost_usd). Siehe Abschnitt „Eichung" weiter unten im Skript.

Fremdkosten (Bildgenerierung, Hosting, fremde APIs) kommen aus tools/fremdkosten.json:
  [{"ts": "2026-09-08T17:20:00Z", "usd": 0.34, "dienst": "RouteLLM", "was": "gpt_image2 Panda"}, ...]
Für jeden Namen unter "dienst" entsteht automatisch eine Spalte – neue Dienste brauchen keine
Änderung am Skript, nur einen Eintrag. Fehlt die Datei, bleibt es bei der Claude-Spalte.

Zwei Feinheiten, die leicht falsch gemacht werden:
 1. Jede Nachricht wird EINMAL gezählt (nach message.id entdoppeln) – sonst etwa das Dreifache.
 2. „diese Frage" = alle Antworten ab dem letzten ECHTEN Nutzerbeitrag. Das Protokoll führt vieles
    als `user`, was keine Frage ist: Werkzeugergebnisse, aber auch die Zeile „[Image: original …]",
    die entsteht, sobald Claude selbst ein Bild ansieht, dazu Aufgaben-Meldungen, Slash-Befehle und
    die Zusammenfassung nach einer Kompaktierung. Maßgeblich ist deshalb allein `origin.kind ==
    "human"` – die Heuristik über die Blocktypen zählte am 9.9.2026 eine Runde mit 87 Antworten als
    8 und meldete 1,31 $ statt 14,91 $ (Faktor 11), weil dazwischen vier Bilder angesehen wurden.
"""
import json, os, glob, collections, datetime, sys, zoneinfo

# $ je Million Token: Eingabe, Ausgabe, Cache schreiben (1 h / 5 min), Cache lesen
PREISE = {
    'claude-fable-5-1': (10, 50, 20.0, 12.5, 0.25),
    'claude-opus-5':    (5,  25, 10.0,  6.25, 0.5),
    'claude-sonnet-5':  (2,  10,  4.0,  2.5,  0.2),
    'claude-haiku-4-5': (1,   5,  2.0,  1.25, 0.1),
}
STD  = (5, 25, 10.0, 6.25, 0.5)                 # Rückfall für unbekannte Modelle
# Stunden Abstand zu UTC; stellt sich selbst auf Sommer- und Winterzeit um
TZ = int(datetime.datetime.now(zoneinfo.ZoneInfo('Europe/Berlin')).utcoffset().total_seconds() // 3600)
TTL5 = '--ttl5' in sys.argv                     # Standard: 1-Stunden-Cache, so läuft diese Umgebung

base = os.path.expanduser('~/.claude/projects')
slug = os.getcwd().replace('/', '-')
files = glob.glob(f'{base}/{slug}/*.jsonl') or glob.glob(f'{base}/*/*.jsonl')
f = max(files, key=os.path.getmtime)

# MASCHINELL: Zeilen, die das Protokoll als `user` führt, ohne dass jemand etwas getippt hat.
# `isMeta` trägt unter anderem die Zeile „[Image: original …]", die beim Ansehen eines Bildes entsteht.
MASCHINELL = ('isMeta', 'isCompactSummary', 'isVisibleInTranscriptOnly')
MARKER = ('<task-notification>', '<command-name>', '<local-command-stdout>', '<wake ', '<webhook-payload>')

def menschlich(d, m):
    if (d.get('origin') or {}).get('kind') == 'human': return True
    if any(d.get(k) for k in MASCHINELL): return False
    c = m.get('content')                        # Ersatzregel für Protokolle ohne `origin`
    if isinstance(c, str): txt = c
    elif isinstance(c, list):
        if any(b.get('type') == 'tool_result' for b in c if isinstance(b, dict)): return False
        if not any(b.get('type') == 'text' for b in c if isinstance(b, dict)): return False
        txt = ' '.join(b.get('text', '') for b in c if isinstance(b, dict) and b.get('type') == 'text')
    else: return False
    return not txt.lstrip().startswith(MARKER)

seen, last_user, ersatz, ORIGIN_GEFUNDEN = {}, None, None, False
for line in open(f):
    try: d = json.loads(line)
    except: continue
    t, m = d.get('type'), d.get('message', {})
    if t == 'user':
        if (d.get('origin') or {}).get('kind') == 'human':
            last_user = d.get('timestamp'); ORIGIN_GEFUNDEN = True
        elif menschlich(d, m): ersatz = d.get('timestamp')
    if t == 'assistant' and m.get('usage'):     # je Nachricht nur die letzte Fassung zählen
        seen[m.get('id') or d.get('uuid')] = (d.get('timestamp', ''), m.get('model'), m['usage'])
# Kennt das Protokoll `origin` gar nicht (andere Claude-Code-Fassung), gilt die Ersatzregel.
# Ohne diesen Rückfall stünde bei „diese Frage" stillschweigend 0,00 $.
if last_user is None: last_user = ersatz

def cost(model, u):
    p = PREISE.get(model, STD)
    cw = p[3] if TTL5 else p[2]
    return ((u.get('input_tokens', 0) or 0) * p[0]
            + (u.get('output_tokens', 0) or 0) * p[1]
            + (u.get('cache_creation_input_tokens', 0) or 0) * cw
            + (u.get('cache_read_input_tokens', 0) or 0) * p[4]) / 1e6

jetzt = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=TZ)
heute_lokal = jetzt.strftime('%Y-%m-%d')
def lokal(ts):                                  # Tagesgrenze in Ortszeit, nicht in UTC
    try: return (datetime.datetime.fromisoformat(ts.replace('Z', '+00:00'))
                 + datetime.timedelta(hours=TZ)).strftime('%Y-%m-%d')
    except: return ''

# ---------- Eichung: das Protokoll kennt nicht alle Abrechnungen ----------
# Gemessen am 11.9.2026 gegen Anthropics eigene Abrechnung (get_session -> external_metadata.usage):
# im Protokoll fehlten 92 % der reinen Eingabe-, 40 % der Ausgabe-, 26 % der Cache-Schreib- und 10 %
# der Cache-Lese-Token. **Die Preise oben stimmen** (Opus 5: 5/25 $, Fable 5.1: 10/50 $ mit Cache-Lesen
# zu 0,25 $, geprüft an der Modellreferenz); falsch ist allein die Erfassung. Ohne Eichung ist der
# gerechnete Betrag also eine **Untergrenze** – hier lag er 22 % zu niedrig.
# tools/eichung.json hält den Faktor je Sitzung fest. Er gilt nur für die Sitzung, in der er gemessen
# wurde: eine andere Sitzung hat ein anderes Verhältnis, deshalb wird ein fremder Faktor nicht benutzt.
# Neu eichen (nur Claude kann die Zahl beschaffen, sie steht in get_session):
#     python3 tools/kostentabelle.py --eichen 740.21
SITZUNG   = os.path.basename(f)[:-6]
EICHDATEI = os.path.join('tools', 'eichung.json')

def roh_gesamt():
    return sum(cost(mo, u) for _, mo, u in seen.values())

if '--eichen' in sys.argv:
    ziel = float(sys.argv[sys.argv.index('--eichen') + 1].replace(',', '.'))
    roh = roh_gesamt()
    if roh <= 0:
        print('Nichts zu eichen: das Protokoll ergibt 0,00 $.', file=sys.stderr); sys.exit(1)
    json.dump({'sitzung': SITZUNG, 'stand': jetzt.strftime('%Y-%m-%dT%H:%M'),
               'anthropic_usd': round(ziel, 2), 'log_usd': round(roh, 2),
               'faktor': round(ziel / roh, 4),
               'quelle': 'get_session -> external_metadata.usage.cost_usd'},
              open(EICHDATEI, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(f'geeicht: {ziel:.2f} $ / {roh:.2f} $ = Faktor {ziel / roh:.4f}', file=sys.stderr)

def eichung_lesen():
    try: e = json.load(open(EICHDATEI, encoding='utf-8'))
    except Exception: return 1.0, 'ungeeicht – der Betrag ist eine Untergrenze (tools/eichung.json fehlt)'
    if e.get('sitzung') != SITZUNG:
        return 1.0, ('ungeeicht – die Eichung gehört zu Sitzung ' + str(e.get('sitzung'))[:8]
                     + '…, nicht zu dieser; der Betrag ist eine Untergrenze')
    fk = float(e.get('faktor', 1.0))
    return fk, f"Eichfaktor {fk:.4f} (gemessen {e.get('stand', '?')[:10]}: {e.get('anthropic_usd')} $ laut Anthropic)"

FAKTOR, EICHTEXT = eichung_lesen()

c_ges   = FAKTOR * roh_gesamt()
c_heute = FAKTOR * sum(cost(mo, u) for ts, mo, u in seen.values() if lokal(ts) == heute_lokal)
runde   = [ts for ts, _, _ in seen.values() if last_user and ts >= last_user]
c_frage = FAKTOR * sum(cost(mo, u) for ts, mo, u in seen.values() if last_user and ts >= last_user)

# Kontrollzeile auf stderr – **nicht** in der Tabelle, die geht wörtlich in die Antwort. Sie macht den
# Wert prüfbar: Am 9.9.2026 stand hier eine Runde mit 87 Antworten als „8 Antworten seit 16:16" da, und
# genau das wäre aufgefallen. Wer die Zahl liest, sieht sofort, ob der Beginn der Runde stimmt.
def hinweis(t):
    print('» ' + t, file=sys.stderr)
hinweis(f'diese Frage: {len(runde)} Antworten seit {(last_user or "?")[11:19]} UTC'
        + ('' if last_user else ' – KEIN Nutzerbeitrag gefunden, Betrag ist 0'))
hinweis(EICHTEXT)
if last_user and not ORIGIN_GEFUNDEN:
    hinweis('Achtung: kein Eintrag mit origin.kind=="human" – die Ersatzregel greift. Wenn Claude Code '
            'sein Protokollformat geändert hat, bitte tests/kosten.py laufen lassen.')

# Weitere Spalten: selbst gepflegte Fremdkosten (Bildgenerierung, andere Dienste, was auch immer)
# tools/fremdkosten.json: [{"ts": "...Z", "usd": 0.34, "dienst": "RouteLLM", "was": "gpt_image2 Panda"}, ...]
# Für jeden Dienst, der dort auftaucht, entsteht automatisch eine eigene Spalte.
fremd = collections.defaultdict(lambda: [0.0, 0.0, 0.0])   # Dienst -> [Frage, heute, gesamt]
offen = set()                                              # Dienste mit Eintraegen ohne Betrag
for datei, standard in (('fremdkosten.json', None), ('routellm.json', 'RouteLLM')):
    try: eintraege = json.load(open(os.path.join('tools', datei)))
    except Exception: continue
    for e in eintraege:
        roh, ts = e.get('usd'), e.get('ts', '')
        name = e.get('dienst') or standard or 'Sonstige'
        if roh is None: offen.add(name); continue      # Eintrag ohne Betrag: Spalte als unvollständig kennzeichnen
        usd = float(roh)
        d = fremd[name]
        d[2] += usd
        if lokal(ts) == heute_lokal: d[1] += usd
        if last_user and ts >= last_user: d[0] += usd

# Auf dem Telefon passen höchstens drei Zusatzspalten; der Rest wird zu „Sonstige" zusammengefasst
dienste = sorted(fremd, key=lambda k: -fremd[k][2])
if len(dienste) > 3:
    rest = dienste[3:]
    for k in rest:
        for i in range(3): fremd['Sonstige'][i] += fremd[k][i]
        del fremd[k]
    dienste = dienste[:3] + ['Sonstige']

de = lambda x: f'{x:.2f}'.replace('.', ',')
ct = lambda x: f'{x*100:.1f}'.replace('.', ',')
# Einheit je Spalte: Dollar, sobald der Gesamtwert der Spalte einen Dollar erreicht, sonst Cent
def zelle(wert, gesamt): return f'{de(wert)} $' if gesamt >= 1 else f'{ct(wert)} ct'

for d in offen: fremd[d]                                   # leere Spalte anlegen, damit der Dienst sichtbar wird
dienste = sorted(set(dienste) | offen, key=lambda k: (-fremd[k][2], k))
kopf  = [jetzt.strftime('%d.%m. %H:%M'), 'Claude'] + [d + ' ?' if d in offen else d for d in dienste]
zeile = ['diese Frage', 'heute', 'dieser Chat']
werte = [[c_frage, c_heute, c_ges]] + [fremd[d] for d in dienste]
print('| ' + ' | '.join(kopf) + ' |')
print('|---' + '|---:' * (len(kopf) - 1) + '|')
for r in range(3):
    zellen = [zelle(werte[s][r], werte[s][2]) for s in range(len(werte))]
    print(f'| {zeile[r]} | ' + ' | '.join(zellen) + ' |')

if '-v' in sys.argv:
    days, mods = collections.Counter(), collections.Counter()
    for ts, mo, u in seen.values():
        days[lokal(ts)] += FAKTOR * cost(mo, u); mods[mo] += FAKTOR * cost(mo, u)
    print()
    print('Tage:   ', {d: round(c, 2) for d, c in sorted(days.items())})
    print('Modelle:', {m: round(c, 2) for m, c in mods.items()})
