// Test 3.55: Kopfzeile unter der iPhone-Statusleiste und die Quadrate am Größenregler.
// iOS deckt den Streifen der Statusleiste (59 px) in installierten Web-Apps einfarbig ab. Was aus der
// Kopfzeile nach oben herausragt, ist dort weg – so waren die Tiere auf den Reitern geköpft (25.12.2026).
//   Chromium-Test; Aufruf aus dem Repo-Verzeichnis: node tests/app_kopf.mjs <ausgabeverzeichnis>
import { chromium } from 'playwright';
import fs from 'node:fs';
const [,, out = '/tmp'] = process.argv; fs.mkdirSync(out, { recursive: true });
const b = await chromium.launch({ executablePath: process.env.PW_CHROMIUM || '/opt/pw-browsers/chromium-1194/chrome-linux/chrome', args: ['--no-sandbox'] });
const page = await (await b.newContext({ viewport: { width: 393, height: 852 }, deviceScaleFactor: 3, isMobile: true, hasTouch: true })).newPage();
const errors = []; page.on('pageerror', e => errors.push(e.message)); page.on('console', m => { if (m.type() === 'error') errors.push('console: ' + m.text()); });
let fails = 0;
const check = (name, cond, extra = '') => { console.log((cond ? 'OK  ' : 'FAIL') + ' ' + name + (extra ? ' – ' + extra : '')); if (!cond) fails++; };
const LEISTE = 59;   // Statusleiste eines iPhones mit Dynamic Island in CSS-Pixeln

const cdp = await page.context().newCDPSession(page);
await cdp.send('Emulation.setSafeAreaInsetsOverride', { insets: { top: LEISTE, bottom: 34 } });
await page.goto('http://localhost:8766/index.html', { waitUntil: 'networkidle' });
await page.evaluate(() => localStorage.clear());
await page.reload({ waitUntil: 'networkidle' }); await page.waitForTimeout(500);
// Vier Zettel mit vier verschiedenen Tieren, der letzte aktiv – wie auf dem Bildschirmfoto
await page.evaluate(() => {
  const tiere = ['rabbit', 'brunocomic', 'fox', 'panda'];
  tiere.forEach((tier, i) => {
    if (i) zettelDazu();
    state.fastener = 'photo'; applyFastener(); setFastenerLook({ decor: tier });
    textEl.value = 'Do. Wasseruhr ablesen'; onTextChanged(); flush();
  });
});
await page.waitForTimeout(600);
const m = await page.evaluate(() => ({
  oben: parseFloat(getComputedStyle(document.querySelector('.top')).paddingTop),
  tiere: [...document.querySelectorAll('#zettelwahl .tier')].map(e => Math.round(e.getBoundingClientRect().top * 10) / 10),
  ring: Math.min(...[...document.querySelectorAll('#zettelwahl button')].map(e => e.getBoundingClientRect().top)) - 2,
  knopf: Math.round(window.innerHeight - document.querySelector('.actions button').getBoundingClientRect().top),
}));
check('die Statusleiste ist nachgestellt', m.oben >= LEISTE, 'Abstand oben ' + m.oben + ' px');
check('vier Reiter tragen ein Tier', m.tiere.length === 4, JSON.stringify(m.tiere));
check('kein Tier ragt unter die Statusleiste', m.tiere.length > 0 && m.tiere.every(y => y >= LEISTE), JSON.stringify(m.tiere) + ' gegen ' + LEISTE);
check('der Ring des aktiven Reiters auch nicht', m.ring >= LEISTE, String(m.ring));

const q = await page.evaluate(() => [...document.querySelectorAll('.scale .blatt')].map(e => {
  const r = e.getBoundingClientRect(), s = getComputedStyle(e);
  return { text: e.textContent.trim(), b: Math.round(r.width), h: Math.round(r.height), grund: s.backgroundColor };
}));
check('die Quadrate sind gezeichnet, kein Schriftzeichen (iOS macht aus ▪ ein dunkles Emoji)',
  q.length === 2 && q.every(e => e.text === '' && e.b === e.h && e.b > 0 && e.grund !== 'rgba(0, 0, 0, 0)'), JSON.stringify(q));
check('das rechte Quadrat ist größer als das linke', q.length === 2 && q[1].b > q[0].b, q.map(e => e.b).join(' < '));

// Fürs Auge: die Abdeckung, die iOS über die Statusleiste legt, mitzeichnen
// (und das Banner „Zettel 4 angelegt“ wegnehmen, es läge genau über den Reitern)
await page.evaluate(() => { document.getElementById('update').hidden = true; });
await page.evaluate(h => { const d = document.createElement('div'); d.style.cssText = `position:fixed;left:0;right:0;top:0;height:${h}px;background:#141416;z-index:99`; document.body.appendChild(d); }, LEISTE);
await page.screenshot({ path: `${out}/kopf_oben.png` });
await page.evaluate(() => window.scrollTo(0, 9999)); await page.waitForTimeout(300);
await page.screenshot({ path: `${out}/kopf_unten.png` });
console.log('Hauptknopf sichtbar um', m.knopf, 'px');
check('keine Fehler in der Konsole', errors.length === 0, errors.join(' | '));
await b.close();
console.log(fails ? fails + ' FEHLER' : 'alles in Ordnung');
if (fails) process.exit(1);
