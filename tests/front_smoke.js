// Test de bout en bout du front-end (Node 18+, sans navigateur) contre un serveur lancé :
//   node tests/front_smoke.js http://127.0.0.1:8080
const fs = require('fs'), vm = require('vm'), path = require('path');
globalThis.File = globalThis.File || require('buffer').File;
const BASE = process.argv[2] || 'http://127.0.0.1:8080';
function makeClient(email, pw) {
  let jar = '';
  const stub = () => new Proxy(function () {}, {
    get: (t, k) => k === 'dataset' ? {} : k === 'querySelector' ? () => null : k === 'classList' ? { add() {}, remove() {} } : (k === 'value' ? '' : stub()),
    set: () => true, apply: () => stub() });
  const ctx = {
    console, File, Blob, setTimeout, clearTimeout, setInterval: () => 0, clearInterval() {}, Intl, Date, Math, JSON, Promise, Array, Object, String, Number, Uint8Array, TextEncoder,
    requestAnimationFrame: f => f(),
    fetch: async (u, o = {}) => {
      const r = await fetch(BASE + u, Object.assign({}, o, { headers: Object.assign({}, o.headers, jar ? { Cookie: jar } : {}) }));
      const sc = r.headers.get('set-cookie'); if (sc) { const v = sc.split(';')[0]; jar = v === 'cse_session=' ? '' : v; }
      return r;
    },
    document: { getElementById: () => stub(), addEventListener() {}, hidden: false },
    window: { addEventListener() {}, scrollTo() {} }, location: { hash: '' }, navigator: {} };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(path.join(__dirname, '..', 'static', 'app.js'), 'utf8') + '\n;globalThis.__x={A,CHG,ROUTES,api,reload,get db(){return db},get cur(){return cur},set cur(v){cur=v},authenticate,adminOrders,ordersCsv,ordersPdf,uploadFile,checkFiles,fileLinks,uploadDroits,openViewer,vDroits,vAdminDroits,bannerDroits,vCheques,vAdminCheques,addToCart,cartLines,totals,usedBy,isAdmin,loadCart,toast:(m)=>m,get TESTS(){return TESTS}};', ctx);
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
  // export des commandes
  const lst = a.adminOrders(); ok(lst.length > 0, 'commandes à exporter');
  const csv = a.ordersCsv(lst); ok(csv.startsWith('\uFEFF"Référence"') && csv.includes('Quantité souhaitée') && csv.includes('Camille Laurent') && csv.includes('"TOTAL"'), 'CSV : salarié, quantité, total');
  const pdfBlob = a.ordersPdf(lst); const buf = Buffer.from(await pdfBlob.arrayBuffer());
  ok(buf.slice(0, 5).toString() === '%PDF-' && buf.slice(-6).toString().includes('%%EOF'), 'PDF généré');
  // pièces jointes d'un remboursement
  const rr = await c.api('POST', '/api/refunds', { type: 'sortie', titre: 'Cinéma', date: '2026-01-10', montant: 20, justif: '' });
  const pdf = new File(['%PDF-1.4\n%%EOF'], 'facture.pdf', { type: 'application/pdf' });
  ok(c.checkFiles([pdf], 0) === '', 'pièce jointe valide');
  ok(c.checkFiles([new File(['x'], 'virus.exe')], 0) !== '', 'format .exe refusé côté interface');
  await c.uploadFile(rr.id, pdf); await c.reload();
  const rf = c.db.refunds.find(x => x.id === rr.id);
  ok(rf.files.length === 1 && rf.files[0].name === 'facture.pdf', 'pièce jointe enregistrée');
  ok(c.fileLinks(rf, true).includes('/api/files/' + rf.files[0].id), 'lien de la pièce affiché');
  let bad = false; try { await c.uploadFile(rr.id, new File(['MZ-pas-un-pdf'], 'faux.pdf')); } catch (e) { bad = true; } ok(bad, 'faux PDF refusé par le serveur');
  await a.reload(); ok(a.db.refunds.find(x => x.id === rr.id).files.length === 1, "l'admin voit la pièce jointe");
  // droits : déclaration, justificatifs, validation, barème
  ok(c.bannerDroits().includes('#droits'), 'bandeau « dossier à compléter »');
  await c.api('PUT', '/api/me/droits', { situation: 'pacse', enfants: 1, enfantsNes: [new Date().getFullYear() - 4], classif: 'C6' }); await c.reload();
  ok(c.vDroits().includes('Livret de famille') && c.vDroits().includes('Dernière fiche de paie') && !c.vDroits().includes('Justificatif de domicile'), 'pièces demandées : famille + paie');
  const d1 = await c.uploadDroits('famille', new File(['%PDF-1.4\n%%EOF'], 'pacs.pdf'));
  const d2 = await c.uploadDroits('paie', new File(['%PDF-1.4\n%%EOF'], 'paie.pdf'));
  let wrong = false; try { await c.uploadDroits('domicile', new File(['%PDF-1.4\n%%EOF'], 'dom.pdf')); } catch (e) { wrong = true; } ok(wrong, 'justificatif non demandé refusé');
  await c.reload(); ok(c.vDroits().includes('data-act="view"') && c.vDroits().includes('En vérification'), 'visualiseur proposé, dossier en vérification');
  await a.reload(); ok(a.vAdminDroits().includes('Camille') && a.vAdminDroits().includes('data-act="d-ok"'), 'file de vérification côté admin');
  await a.api('PUT', '/api/dfiles/' + d1.id + '/review', { statut: 'validated' }); await a.api('PUT', '/api/dfiles/' + d2.id + '/review', { statut: 'validated' });
  await c.reload(); ok(c.cur.droits.etat === 'validated' && c.cur.plafond === 300 + 100 + 75 && c.cur.budgetSource === 'bareme', 'budget calculé par le barème (475 €)');
  ok(c.fileLinks({ files: [{ id: 'x', name: 'a.pdf', mime: 'application/pdf' }], statut: 'validated' }, false).includes('data-act="view"'), 'pièces de remboursement ouvrables dans le site');
  // chèques-vacances : proposés par le CSE (pacsé, 1 enfant de 4 ans, C6 : 300 + 100 + 50 = 450 €, 90 % pris en charge)
  await c.reload(); const of = c.cur && c.db.cvOffers[0]; ok(of.total === 450 && of.pct === 90 && of.payer === 45, 'offre calculée par le CSE : 450 € dont 45 € à payer');
  ok(c.vCheques().includes('Camille') === false && c.vCheques().includes('450'), 'page chèques-vacances salarié');
  await c.api('POST', '/api/cv/choice', { choix: 'accept' }); await a.reload(); ok(a.vAdminCheques().includes('data-act="cv-done"') || a.vAdminCheques().includes('Souhaité'), 'souhait visible côté admin');
  // réinitialisation du mot de passe
  const emp = a.db.users.find(u => u.email.startsWith('mehdi'));
  const rs = await a.api('POST', '/api/users/' + emp.id + '/reset', {});
  const m = makeClient(); await sleep(300);
  r = await m.authenticate('mehdi.benali@cse.test', rs.temp); ok(r.user && r.user.mustChange, 'connexion avec mot de passe provisoire : changement exigé');
  let blocked = false; try { await m.api('POST', '/api/orders', { lines: [{ itemId: 'i_ugc1', qte: 1 }] }); } catch (e) { blocked = true; } ok(blocked, 'actions bloquées tant que le mot de passe n’est pas changé');
  await m.api('POST', '/api/me/password', { current: rs.temp, new: 'Nouveau-mdp-123' }); await m.reload(); ok(!m.cur.mustChange, 'mot de passe changé');
  // déconnexion
  await c.api('POST', '/api/logout', {}); let gone = false; try { await c.reload(); } catch (e) { gone = true; } ok(gone, 'session fermée après déconnexion');
  console.log(log.join('\n'));
})().catch(e => { console.error(e.message); process.exit(1); });
