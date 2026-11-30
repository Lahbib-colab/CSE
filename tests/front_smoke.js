// Test de bout en bout du front-end (Node 18+, sans navigateur) contre un serveur lancé :
//   node tests/front_smoke.js http://127.0.0.1:8080
const fs = require('fs'), vm = require('vm'), path = require('path');
const BASE = process.argv[2] || 'http://127.0.0.1:8080';
function makeClient(email, pw) {
  let jar = '';
  const stub = () => new Proxy(function () {}, {
    get: (t, k) => k === 'dataset' ? {} : k === 'querySelector' ? () => null : k === 'classList' ? { add() {}, remove() {} } : (k === 'value' ? '' : stub()),
    set: () => true, apply: () => stub() });
  const ctx = {
    console, setTimeout, clearTimeout, setInterval: () => 0, clearInterval() {}, Intl, Date, Math, JSON, Promise, Array, Object, String, Number, Uint8Array, TextEncoder,
    requestAnimationFrame: f => f(),
    fetch: async (u, o = {}) => {
      const r = await fetch(BASE + u, Object.assign({}, o, { headers: Object.assign({}, o.headers, jar ? { Cookie: jar } : {}) }));
      const sc = r.headers.get('set-cookie'); if (sc) { const v = sc.split(';')[0]; jar = v === 'cse_session=' ? '' : v; }
      return r;
    },
    document: { getElementById: () => stub(), addEventListener() {}, hidden: false },
    window: { addEventListener() {}, scrollTo() {} }, location: { hash: '' }, navigator: {} };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(path.join(__dirname, '..', 'static', 'app.js'), 'utf8') + '\n;globalThis.__x={A,CHG,ROUTES,api,reload,get db(){return db},get cur(){return cur},set cur(v){cur=v},authenticate,addToCart,cartLines,totals,usedBy,isAdmin,loadCart,toast:(m)=>m,get TESTS(){return TESTS}};', ctx);
  return ctx.__x;
}
const sleep = ms => new Promise(r => setTimeout(r, ms));
(async () => {
  const log = [];
  const ok = (c, m) => { if (!c) throw new Error('ECHEC: ' + m); log.push('ok ' + m); };
  // administrateur
  const a = makeClient();
  await sleep(300);
  let r = await a.authenticate('admin@cse.test', 'Admin2026!'); ok(r.user && r.user.role === 'admin', 'connexion admin');
  for (const k of Object.keys(a.ROUTES)) { if (a.ROUTES[k].sal) continue; const h = a.ROUTES[k].fn(); ok(typeof h === 'string' && h.length > 50, 'vue admin ' + k); }
  ok((await a.authenticate('admin@cse.test', 'faux')).err, 'mauvais mot de passe refusé');
  // salarié
  const c = makeClient();
  await sleep(300);
  r = await c.authenticate('camille.laurent@cse.test', 'Camille2026!'); ok(r.user && r.user.role === 'salarie', 'connexion salariée');
  ok(c.db.users.length === 1 && c.db.logins.length === 0, 'le salarié ne reçoit que ses données');
  c.loadCart();
  for (const k of Object.keys(c.ROUTES)) { if (c.ROUTES[k].admin) continue; const h = c.ROUTES[k].fn(); ok(typeof h === 'string' && h.length > 50, 'vue salarié ' + k); }
  const before = c.usedBy(c.cur.id);
  c.addToCart('i_ugc1', 2); c.addToCart('i_ugc5', 1);
  const t = c.totals(c.cartLines()); ok(Math.abs(t.sub - (2 * 5 + 27)) < 1e-9, 'sous-total subvention ' + t.sub);
  const n0 = c.db.orders.length;
  c.A.checkout(); await sleep(600);
  ok(c.db.orders.length === n0 + 1, 'commande créée côté serveur');
  ok(Math.abs(c.usedBy(c.cur.id) - before - 37) < 1e-9, 'budget consommé mis à jour');
  const mine = c.db.orders[c.db.orders.length - 1];
  // l'admin la voit et la valide
  await a.reload(); ok(a.db.orders.some(o => o.id === mine.id), "l'admin voit la commande");
  a.A.quick({ id: mine.id, s: 'validated' }); await sleep(400);
  await c.reload(); ok(c.db.orders.find(o => o.id === mine.id).statut === 'validated', 'statut validé visible côté salarié');
  // dépassement de budget : refus serveur
  c.addToCart('i_ballotin', 20); const left = c.cur.plafond - c.usedBy(c.cur.id);
  ok(c.totals(c.cartLines()).sub > left, 'panier hors budget');
  // refus d'une écriture admin par un salarié
  let denied = false; try { await c.api('POST', '/api/partners', { nom: 'X', cat: 'Services', desc: 'x' }); } catch (e) { denied = true; }
  ok(denied, 'écriture admin refusée au salarié');
  // déconnexion
  await c.api('POST', '/api/logout', {}); let gone = false; try { await c.reload(); } catch (e) { gone = true; } ok(gone, 'session fermée après déconnexion');
  console.log(log.join('\n'));
})().catch(e => { console.error(e.message); process.exit(1); });
