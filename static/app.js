"use strict";
/* ================= Constantes ================= */
const CATS=["Billetterie","Gastronomie","Loisirs","Voyages","Sport et bien-être","Culture","Services"];
const STATUS={pending:"En attente",validated:"Validée",ready:"Prête à retirer",delivered:"Remise",cancelled:"Annulée"};
const STOCK={ok:"Disponible",indispo:"Indisponible",rupture:"Rupture de stock"};
const RTYPES=["sortie","sport"];
const RSTATUS={pending:"En attente",approved:"Acceptée",paid:"Remboursée",refused:"Refusée",cancelled:"Annulée"};
const RPILL={pending:"pending",approved:"validated",paid:"ready",refused:"cancelled",cancelled:"cancelled"};
const defSite=()=>({nom:"CSE · Espace salariés",email:"cse@entreprise.test",tel:"01 00 00 00 00",adresse:"Local du CSE, bâtiment A, rez-de-chaussée",permanence:"Mardi et jeudi, de 12h à 14h"});
const defRules=()=>({sortie:{label:"Sorties",taux:50,plafond:40,annuel:150,actif:true},sport:{label:"Activités sportives et culturelles (ASC)",taux:50,plafond:0,annuel:200,actif:true,parPersonne:true,maxPers:4,pp1:1}});
let CONFIG={setup:false};
const eur=new Intl.NumberFormat("fr-FR",{style:"currency",currency:"EUR"});
const money=n=>eur.format(Math.round(n*100)/100);
const $=id=>document.getElementById(id);
const esc=s=>String(s==null?"":s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const uid=()=>Date.now().toString(36)+Math.random().toString(36).slice(2,7);
const initials=n=>n.split(/\s+/).map(w=>w[0]).join("").slice(0,2).toUpperCase();
const parseD=s=>{const p=String(s).split("-");return new Date(+p[0],+p[1]-1,+p[2]);};
const fmtDay=s=>s?parseD(s).toLocaleDateString("fr-FR",{day:"numeric",month:"long",year:"numeric"}):"";
const fmtStamp=iso=>{if(!iso)return "Jamais";try{return new Date(iso).toLocaleString("fr-FR",{dateStyle:"short",timeStyle:"short"});}catch(e){return iso;}};
const todayStr=()=>{const d=new Date();return d.getFullYear()+"-"+String(d.getMonth()+1).padStart(2,"0")+"-"+String(d.getDate()).padStart(2,"0");};
let toastTimer;
function toast(m){const t=$("toast");t.textContent=m;t.hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>{t.hidden=true;},2600);}

/* ================= Stockage local (repli mémoire) ================= */
const mem={};
const store={
  get(k,s){try{return (s?sessionStorage:localStorage).getItem(k);}catch(e){return mem[(s?"s:":"l:")+k]||null;}},
  set(k,v,s){try{(s?sessionStorage:localStorage).setItem(k,v);}catch(e){mem[(s?"s:":"l:")+k]=v;}},
  del(k,s){try{(s?sessionStorage:localStorage).removeItem(k);}catch(e){delete mem[(s?"s:":"l:")+k];}}
};

let db=null,cur=null,pollT=0,chatT=0;

/* ================= Client de l'API ================= */
async function api(method,url,body){
  let r;
  try{r=await fetch(url,{method,headers:{"Content-Type":"application/json","X-CSE":"1"},body:body===undefined?undefined:JSON.stringify(body),credentials:"same-origin"});}
  catch(e){throw new Error("Connexion au serveur impossible. Réessayez dans un instant.");}
  let data=null;try{data=await r.json();}catch(e){}
  if(!r.ok){
    if(r.status===401&&cur&&url!=="/api/login"){sessionLost();}
    throw new Error((data&&data.error)||("Erreur "+r.status));
  }
  return data;
}
async function reload(){
  const d=await api("GET","/api/bootstrap");
  const me=d.db.users.find(u=>u.id===d.me);
  db=d.db;cur=me||cur;
  return d;
}
async function save(method,url,body,okMsg){
  try{await api(method,url,body);}catch(e){return e.message;}
  try{await reload();}catch(e){}
  renderChrome();render();if(okMsg)toast(okMsg);
  return "";
}
async function act(method,url,body,okMsg){const err=await save(method,url,body,okMsg);if(err)toast(err);return !err;}
const MAXF=5*1024*1024;
const MAXI=2*1024*1024;
function checkImage(f){
  if(!f)return "";
  if(f.size>MAXI)return "L’image dépasse 2 Mo.";
  if(f.size===0)return "L’image est vide.";
  if(!/\.(jpe?g|png)$/i.test(f.name))return "Image : formats acceptés JPEG et PNG.";
  return "";
}
const thumb=(...o)=>{const x=o.find(v=>v&&v.img);return x?`<img class="thumb" src="/api/images/${esc(x.img)}" alt="" loading="lazy">`:`<span class="mono" aria-hidden="true">${esc(((o[o.length-1]||{}).nom||"?")[0]||"?")}</span>`;};
async function saveWithImage(method,url,body,file,remove,kind,okMsg,oid){
  try{
    const r=await api(method,url,body),id=oid||(r&&r.id)||url.split("/").pop();
    if(remove)await api("DELETE","/api/images/"+kind+"/"+id);
    else if(file){
      const x=await fetch("/api/images/"+kind+"/"+id,{method:"POST",credentials:"same-origin",headers:{"X-CSE":"1","Content-Type":"application/octet-stream","X-Filename":encodeURIComponent(file.name)},body:file});
      if(!x.ok){let d=null;try{d=await x.json();}catch(e){}throw new Error("Enregistré, mais l’image est refusée : "+((d&&d.error)||x.status));}
    }
  }catch(e){try{await reload();renderChrome();render();}catch(x){}return e.message;}
  try{await reload();}catch(e){}
  renderChrome();render();if(okMsg)toast(okMsg);return "";
}
function checkFiles(files,already){
  if(files.length+already>5)return "Maximum 5 pièces jointes par demande.";
  for(const f of files){
    if(f.size>MAXF)return "« "+f.name+" » dépasse 5 Mo.";
    if(f.size===0)return "« "+f.name+" » est vide.";
    if(!/\.(pdf|jpe?g|png)$/i.test(f.name))return "« "+f.name+" » : formats acceptés PDF, JPEG et PNG.";
  }
  return "";
}
async function uploadFile(rid,f){
  let r;
  try{r=await fetch("/api/refunds/"+rid+"/files",{method:"POST",credentials:"same-origin",headers:{"X-CSE":"1","Content-Type":"application/octet-stream","X-Filename":encodeURIComponent(f.name)},body:f});}
  catch(e){throw new Error("Connexion au serveur impossible.");}
  let d=null;try{d=await r.json();}catch(e){}
  if(!r.ok)throw new Error((d&&d.error)||"Envoi impossible ("+r.status+")");
  return d;
}
const viewBtn=(url,f)=>`<button class="link-btn" data-act="view" data-url="${esc(url)}" data-name="${esc(f.name)}" data-mime="${esc(f.mime)}">${esc(f.name)}</button>`;
const fileLinks=(r,own)=>(r.files||[]).map(f=>`<span>${viewBtn("/api/files/"+f.id,f)}${own&&r.statut==="pending"?` <button class="link-btn danger" data-act="f-del" data-id="${f.id}" aria-label="Retirer ${esc(f.name)}">×</button>`:""}</span>`).join("<br>");
function sessionLost(){if(!cur)return;cur=null;closeModal();showLogin();toast("Votre session a expiré. Reconnectez-vous.");}
function startPolling(){
  clearInterval(pollT);
  pollT=setInterval(async()=>{
    if(!cur||document.hidden||!$("modal").hidden)return;
    try{const before=JSON.stringify(db);await reload();if(JSON.stringify(db)!==before){renderChrome();refresh();}}catch(e){}
  },15000);
  clearInterval(chatT);
  chatT=setInterval(async()=>{
    if(!cur||document.hidden||!$("modal").hidden||(curRoute!=="messagerie"&&curRoute!=="admin-messages"&&!(botSt.open&&botSt.th)))return;
    try{const l=await api("GET","/api/messages");if(JSON.stringify(l)!==JSON.stringify(db.messages)){db.messages=l;renderChrome();refresh();}}catch(e){}
  },5000);
}

/* ================= Calculs ================= */
const totals=lines=>lines.reduce((t,l)=>{t.qte+=l.qte;t.cse+=l.pu*l.qte;t.pub+=l.pup*l.qte;t.sub+=(l.pup-l.pu)*l.qte;return t;},{qte:0,cse:0,pub:0,sub:0});
const live=()=>db.orders.filter(o=>o.statut!=="cancelled");
const thisYear=()=>new Date().getFullYear();
const usedBy=id=>live().filter(o=>o.userId===id&&(o.year==null||o.year===thisYear())).reduce((s,o)=>s+totals(o.lines).sub,0);
const byId=(arr,id)=>arr.find(x=>x.id===id);
const userName=id=>{const u=byId(db.users,id);return u?u.nom:"Salarié supprimé";};
const isAdmin=()=>cur&&cur.role==="admin";
const itemsOf=pid=>db.items.filter(i=>i.partnerId===pid);
const stockOf=i=>i.stock||"ok";
const pill=s=>`<span class="pill ${esc(s)}">${esc(STATUS[s]||s)}</span>`;
const safeLink=u=>/^https:\/\//.test(u||"")?u:"";

/* ================= Panier ================= */
let cart=[];
const cartKey=()=>"cse_cart_"+(cur?cur.id:"x");
function loadCart(){try{cart=JSON.parse(store.get(cartKey())||"[]");}catch(e){cart=[];}}
function saveCart(){store.set(cartKey(),JSON.stringify(cart));}
function cartLines(){
  const out=[];
  cart.forEach(c=>{const it=byId(db.items,c.itemId);if(!it||!it.actif||stockOf(it)!=="ok")return;const p=byId(db.partners,it.partnerId);if(!p||!p.actif)return;
    out.push({itemId:it.id,partnerId:p.id,partner:p.nom,nom:it.nom,qte:c.qte,pu:it.pu,pup:it.pup});});
  return out;
}
const cartCount=()=>cartLines().reduce((s,l)=>s+l.qte,0);
const cartBlocked=()=>cart.map(c=>byId(db.items,c.itemId)).filter(it=>it&&it.actif&&stockOf(it)!=="ok");

/* ================= Authentification ================= */
async function authenticate(email,pw){
  try{await api("POST","/api/login",{email:email.trim(),password:pw});await reload();return{user:cur};}
  catch(e){return{err:e.message};}
}
function showLogin(){
  clearInterval(pollT);
  $("app").hidden=true;$("login").hidden=false;$("password").value="";
  $("login-error").hidden=true;
}
function startSession(u,scroll){
  cur=u;loadCart();
  $("login").hidden=true;$("app").hidden=false;
  route(scroll!==false);startPolling();
  if(cur.mustChange)forcePassword();
}
async function logout(){forced=false;try{await api("POST","/api/logout",{});}catch(e){}cur=null;db=null;closeModal();showLogin();}

/* ================= Routage ================= */
const ui={pcat:"",pq:"",scat:"",sp:"",sq:"",qty:{},oq:"",ost:"",ap:"",rst:"",rq:"",dq:"",uq:"",cq:""};
const hitU=(uid,q)=>{q=(q||"").trim().toLowerCase();if(!q)return true;const u=byId(db.users,uid)||{};return (u.nom+" "+(u.mat||"")+" "+(u.email||"")).toLowerCase().includes(q);};
const sbar=(id,k,ph)=>`<div class="toolbar"><input type="search" id="${id}" data-bind="${k}" value="${esc(ui[k])}" placeholder="${ph}" aria-label="${ph}"></div>`;

const ROUTES={
  accueil:{fn:()=>vAccueil()},
  partenaires:{fn:()=>vPartenaires()},
  boutique:{fn:()=>vBoutique()},
  panier:{fn:()=>vPanier(),sal:true},
  commandes:{fn:()=>vMesCommandes(),sal:true},
  remboursements:{fn:()=>vRemboursements(),sal:true},
  droits:{fn:()=>vDroits(),sal:true},
  cheques:{fn:()=>vCheques(),sal:true},
  actualites:{fn:()=>vActus()},
  infos:{fn:()=>vInfos()},
  "admin-bord":{fn:()=>vAdminBord(),admin:true},
  "admin-commandes":{fn:()=>vAdminCommandes(),admin:true},
  "admin-remboursements":{fn:()=>vAdminRemboursements(),admin:true},
  "admin-prestataires":{fn:()=>vAdminPrestataires(),admin:true},
  "admin-articles":{fn:()=>vAdminArticles(),admin:true},
  "admin-salaries":{fn:()=>vAdminSalaries(),admin:true},
  "admin-droits":{fn:()=>vAdminDroits(),admin:true},
  "admin-cheques":{fn:()=>vAdminCheques(),admin:true},
  "admin-contenu":{fn:()=>vAdminContenu(),admin:true},
  "admin-connexions":{fn:()=>vAdminConnexions(),admin:true},
  messagerie:{fn:()=>vMessagerie(),sal:true},
  "admin-messages":{fn:()=>vAdminMessages(),admin:true}
};
const NAV=[["accueil","Accueil"],["partenaires","Partenaires"],["boutique","Boutique"],["actualites","Actualités et agenda"],["infos","Infos et contact"]];
const NAV_SAL=[["commandes","Mes commandes"],["remboursements","Remboursements"],["cheques","Chèques-vacances"],["droits","Mes droits"],["messagerie","Messagerie"]];
const NAV_ADM=[["admin-bord","Tableau de bord"],["admin-commandes","Commandes"],["admin-remboursements","Remboursements"],["admin-prestataires","Prestataires"],["admin-articles","Articles"],["admin-salaries","Salariés"],["admin-droits","Droits"],["admin-cheques","Chèques-vacances"],["admin-contenu","Contenu du site"],["admin-connexions","Connexions"],["admin-messages","Messages"]];
let curRoute="accueil";
function route(scroll){
  if(!cur)return;
  let h=location.hash.replace("#","")||"accueil";
  const r=ROUTES[h];
  if(!r||(r.admin&&!isAdmin())||(r.sal&&isAdmin()))h="accueil";
  curRoute=h;renderChrome();render();
  if(scroll){try{window.scrollTo(0,0);}catch(e){}}
}
function go(h){if(location.hash.replace("#","")===h)route(true);else location.hash=h;}
function render(){
  const warn="";
  $("view").innerHTML=warn+ROUTES[curRoute].fn();
  if(typeof chatAfterRender==="function")chatAfterRender();
}
function refresh(){
  const a=document.activeElement,id=a&&a.id,s=a&&a.selectionStart;
  render();
  if(id){const n=$(id);if(n){n.focus();try{n.setSelectionRange(s,s);}catch(e){}}}
}
function renderChrome(){
  const adm=isAdmin();
  $("site-name").textContent=db.site.nom||"CSE";
  const mb=$("mode");mb.hidden=true;
  $("avatar").textContent=initials(cur.nom);
  $("user-name").textContent=cur.nom;
  $("user-role").textContent=adm?"Administrateur":"Salarié · "+cur.mat;
  $("cart-link").hidden=adm;
  $("cart-count").textContent=cartCount();
  const nv=navHtml(adm);
  $("nav-main").innerHTML=nv.main;
  $("nav-admin-wrap").hidden=!adm;
  $("nav-admin").innerHTML=nv.admin;
  const s=db.site;
  botMount();
  $("foot").innerHTML=`<span><b>${esc(s.nom)}</b></span><span>${esc(s.adresse)}</span><span>${esc(s.email)} · ${esc(s.tel)}</span><span>${esc(s.permanence)}</span>`;
}

/* ================= Blocs communs ================= */
function budgetBlock(u){
  const sav=usedBy(u.id),n=live().filter(o=>o.userId===u.id&&(o.year==null||o.year===thisYear())).length;
  return `<h3>Vos économies avec le CSE</h3><div class="big num">${money(sav)}</div>
    <p class="mute" style="font-size:13px;margin-top:6px">${n?`économisés en ${thisYear()} sur ${n} commande${n>1?"s":""}.`:"Passez commande : les tarifs de la boutique sont déjà préférentiels."} Pas de plafond d’achat.</p>`;
}
const kpi=(l,v,n,acc)=>`<div class="kpi${acc?" accent":""}"><div class="l">${esc(l)}</div><div class="v num">${v}</div><div class="n">${n||""}</div></div>`;
function pCard(p,admin){
  const n=itemsOf(p.id).filter(i=>i.actif).length;
  const ct=safeLink(p.contact)?`<a href="${esc(p.contact)}" target="_blank" rel="noopener">Site du prestataire</a>`:(p.contact?esc(p.contact):"");
  return `<article class="card${p.actif?"":" off"}">
    <div class="card-top">${thumb(p)}<div><h4>${esc(p.nom)}</h4><span class="pill">${esc(p.cat)}</span></div></div>
    <p class="desc">${esc(p.desc)}</p>
    ${p.avantage?`<p class="perk">${esc(p.avantage)}</p>`:""}
    ${p.conditions?`<p class="cond">${esc(p.conditions)}</p>`:""}
    <div class="push"><span class="cond">${ct}</span>
    ${n?`<button class="btn small" data-act="offers" data-id="${p.id}">Voir ${n} offre${n>1?"s":""}</button>`:`<span class="pill">Avantage direct</span>`}</div>
    ${p.catalogue?`<div class="push"><button class="btn ghost small" data-act="view" data-url="${esc(catUrl(p.catalogue))}" data-name="${esc(p.catalogue.name)}" data-mime="application/pdf">Consulter le catalogue PDF</button></div>`:""}
    ${admin?`<div class="push" style="border-top:1px solid var(--line);padding-top:10px"><button class="link-btn" data-act="p-edit" data-id="${p.id}">Modifier</button><button class="link-btn" data-act="p-items" data-id="${p.id}">Gérer les articles</button><button class="link-btn" data-act="p-cat" data-id="${p.id}">Catalogue PDF</button><button class="link-btn danger" data-act="p-del" data-id="${p.id}">Supprimer</button></div>`:""}
  </article>`;
}

/* ================= Vues salarié ================= */
function donut(ru,used,yr){
  const cap=rCapAn(ru),R=46,C=2*Math.PI*R,pct=cap>0?Math.min(1,used/cap):0,left=Math.max(0,cap-used);
  const arc=cap>0?`<circle class="dn-v" cx="60" cy="60" r="${R}" stroke-dasharray="${(C*pct).toFixed(1)} ${C.toFixed(1)}" transform="rotate(-90 60 60)"/>`:"";
  const mid=cap>0?`<text x="60" y="58" class="dn-n">${money(left)}</text><text x="60" y="75" class="dn-s">restant</text>`:`<text x="60" y="65" class="dn-n" style="font-size:11px">Sans plafond</text>`;
  return `<div class="donut${ru.actif?"":" off"}"><svg viewBox="0 0 120 120" role="img" aria-label="${esc(ru.label)} : ${cap>0?money(used)+" utilisés sur "+money(cap):"sans plafond annuel"}"><circle class="dn-bg" cx="60" cy="60" r="${R}"/>${arc}${mid}</svg>
    <div class="dn-t"><b>${esc(ru.label)}</b><span>${cap>0?money(used)+" accordés sur "+money(cap)+" en "+yr:"Aucun plafond annuel en "+yr}</span><span class="mute">${ru.actif?esc(capTxt(ru).split(", ")[0]):"Demandes fermées"} · ${ru.taux} %</span></div></div>`;
}
function vAccueil(){
  const adm=isAdmin(),first=cur.nom.split(" ")[0];
  const news=[...db.news].sort((a,b)=>b.date.localeCompare(a.date)).slice(0,3);
  const ev=db.events.filter(e=>e.date>=todayStr()).sort((a,b)=>a.date.localeCompare(b.date)).slice(0,3);
  const parts=db.partners.filter(p=>p.actif).slice(0,3);
  const pending=db.orders.filter(o=>o.statut==="pending").length;
  const side=adm?`<h3>À traiter</h3><div class="big num">${pending}</div><p class="mute">commande${pending>1?"s":""} en attente · ${db.refunds.filter(r=>r.statut==="pending").length} remboursement(s) à traiter</p>`:budgetBlock(cur);
  const act=adm?`<a class="btn red" href="#admin-commandes">Gérer les commandes</a><a class="btn ghost-w" href="#admin-prestataires">Ajouter un prestataire</a>`
    :`<a class="btn red" href="#boutique">Commander</a><a class="btn ghost-w" href="#partenaires">Voir les partenaires</a>`;
  return bannerRupture()+bannerDroits()+`<section class="hero"><div><h1>Bonjour <em>${esc(first)}</em></h1>
    <p>${adm?"Pilotez les partenaires, les articles et les commandes du CSE depuis un seul endroit.":"Commandez chez nos partenaires : les tarifs CSE sont déjà préférentiels, sans plafond d’achat."}</p>
    <div class="hero-actions">${act}</div></div><div class="hero-card">${side}</div></section>
  <div class="tiles">
    <a class="tile" href="#boutique"><b>Boutique</b><span>Articles à tarif CSE</span></a>
    <a class="tile" href="#partenaires"><b>Partenaires</b><span>${db.partners.filter(p=>p.actif).length} prestataires</span></a>
    <a class="tile" href="${adm?"#admin-commandes":"#commandes"}"><b>${adm?"Commandes":"Mes commandes"}</b><span>${adm?"Suivre et valider":"Suivre mes achats"}</span></a>
    <a class="tile" href="${adm?"#admin-remboursements":"#remboursements"}"><b>Remboursements</b><span>${adm?"Traiter les demandes":"Sorties et ASC (activités sportives et culturelles)"}</span></a>
    <a class="tile" href="#infos"><b>Infos et contact</b><span>FAQ, documents, permanence</span></a>
  </div>
  ${adm?"":`<div class="section-title"><h3>Mes plafonds de remboursement</h3><a href="#remboursements">Faire une demande</a></div>
  <div class="donuts">${RTYPES.map(t=>donut(rulesOf(t),rUsed(cur.id,t,String(new Date().getFullYear()),""),new Date().getFullYear())).join("")}</div>`}
  <div class="section-title"><h3>Nos partenaires</h3><a href="#partenaires">Tout voir</a></div>
  <div class="grid">${parts.map(p=>pCard(p)).join("")}</div>
  <div class="two-col">
    <div><div class="section-title"><h3>Actualités</h3><a href="#actualites">Tout voir</a></div>
      ${news.map(n=>`<div class="news-item"><time>${esc(fmtDay(n.date))}</time><h4>${esc(n.titre)}</h4><p>${esc(n.texte)}</p></div>`).join("")||'<p class="mute">Aucune actualité.</p>'}</div>
    <div><div class="section-title"><h3>À venir</h3><a href="#actualites">Agenda</a></div>
      ${ev.map(evHtml).join("")||'<p class="mute">Aucun événement à venir.</p>'}</div>
  </div>`;
}
function evHtml(e){
  const d=parseD(e.date);
  return `<div class="event"><div class="date-box"><span>${esc(d.toLocaleDateString("fr-FR",{month:"short"}).replace(".",""))}</span><b>${d.getDate()}</b></div>
    <div><h4>${esc(e.titre)}</h4><p>${esc(e.lieu)}${e.texte?" · "+esc(e.texte):""}</p></div></div>`;
}
function chips(key,list,label){
  return `<div class="chip-row"><button class="chip" data-act="chip" data-k="${key}" data-v="" aria-pressed="${ui[key]===""}">Tout</button>`+
    list.map(c=>`<button class="chip" data-act="chip" data-k="${key}" data-v="${esc(c)}" aria-pressed="${ui[key]===c}">${esc(c)}</button>`).join("")+`</div>`;
}
function vPartenaires(){
  const q=ui.pq.toLowerCase();
  const adm=isAdmin();
  const list=db.partners.filter(p=>(p.actif||adm)&&(!ui.pcat||p.cat===ui.pcat)&&(!q||(p.nom+" "+p.desc+" "+p.avantage).toLowerCase().includes(q)));
  const cats=[...new Set(db.partners.filter(p=>p.actif||adm).map(p=>p.cat))];
  return `<div class="page-head"><div><h2>Nos <span>partenaires</span></h2><p>Billetterie, gastronomie, loisirs : les prestataires qui proposent un tarif CSE.</p></div>
    ${isAdmin()?'<button class="btn red" data-act="p-add">Ajouter un prestataire</button>':""}</div>
    <div class="toolbar"><input type="search" id="pq" data-bind="pq" value="${esc(ui.pq)}" placeholder="Rechercher un partenaire" aria-label="Rechercher un partenaire"></div>
    ${chips("pcat",cats)}
    ${list.length?`<div class="grid">${list.map(p=>pCard(p,adm)).join("")}</div>`:'<div class="empty">Aucun partenaire ne correspond à votre recherche.</div>'}`;
}
function vBoutique(){
  const adm=isAdmin(),q=ui.sq.toLowerCase();
  const parts=db.partners.filter(p=>p.actif);
  const list=db.items.filter(i=>{const p=byId(db.partners,i.partnerId);
    return p&&(adm||(i.actif&&p.actif))&&(!ui.sp||p.id===ui.sp)&&(!ui.scat||p.cat===ui.scat)&&(!q||(i.nom+" "+p.nom).toLowerCase().includes(q));});
  const cats=[...new Set(parts.filter(p=>itemsOf(p.id).some(i=>i.actif)).map(p=>p.cat))];
  const cards=list.map(i=>{
    const p=byId(db.partners,i.partnerId),q2=ui.qty[i.id]||1,save=i.pup-i.pu;
    const off=!i.actif||!p.actif,so=stockOf(i)!=="ok";
    const pct=save>0&&i.pup>0?Math.round(save/i.pup*100):0;
    return `<article class="card item${off||so?" off":""}"><div class="item-media">${thumb(i,p).replace('class="thumb"','class="item-img"').replace('class="mono"','class="item-mono"')}<span class="item-part">${esc(p.nom)}</span>${pct?`<span class="item-pct">−${pct} %</span>`:""}</div>
      <div class="item-body"><h4>${esc(i.nom)}</h4>${off?`<span class="pill">${i.actif?"Prestataire masqué":"Retiré de la vente"}</span>`:""}${so?`<span class="pill cancelled">${STOCK[stockOf(i)]}</span>`:""}
      <div class="price"><b class="num">${money(i.pu)}</b><s class="num">${money(i.pup)}</s></div>${save>0?`<div class="item-save">Vous économisez <b class="num">${money(save)}</b></div>`:""}</div>
      <div class="push${adm?" adm":""}">${adm?`<button class="btn small" data-act="i-edit" data-id="${i.id}">Modifier</button><button class="btn ghost small" data-act="i-toggle" data-id="${i.id}">${i.actif?"Retirer":"Remettre"}</button><button class="btn ghost small danger" data-act="i-del" data-id="${i.id}">Supprimer</button>`:so?`<button class="btn small" disabled>${STOCK[stockOf(i)]}</button>`:`<div class="stepper"><button data-act="qty" data-id="${i.id}" data-d="-1" aria-label="Moins">−</button><span class="num">${q2}</span><button data-act="qty" data-id="${i.id}" data-d="1" aria-label="Plus">+</button></div>
      <button class="btn red small" data-act="add" data-id="${i.id}">Ajouter au panier</button>`}</div></article>`;}).join("");
  return `<div class="page-head"><div><h2>La <span>boutique</span></h2><p>Chaque article affiche le prix CSE, le prix public et votre économie.</p></div>
    ${adm?'<button class="btn red" data-act="i-add">Ajouter un article</button>':'<a class="btn" href="#panier">Voir le panier</a>'}</div>
    <div class="toolbar"><input type="search" id="sq" data-bind="sq" value="${esc(ui.sq)}" placeholder="Rechercher un article" aria-label="Rechercher un article">
    <select id="sp" data-bind="sp" aria-label="Filtrer par partenaire"><option value="">Tous les partenaires</option>${parts.map(p=>`<option value="${p.id}"${ui.sp===p.id?" selected":""}>${esc(p.nom)}</option>`).join("")}</select></div>
    ${chips("scat",cats)}
    ${list.length?`<div class="grid">${cards}</div>`:'<div class="empty">Aucun article ne correspond à votre recherche.</div>'}`;
}
function vPanier(){
  const lines=cartLines(),t=totals(lines),over=false;
  const bl=cartBlocked(),notice=bl.length?`<div class="error">Certains articles ne peuvent plus être commandés : ${bl.map(i=>esc(i.nom)+" ("+STOCK[stockOf(i)].toLowerCase()+")").join(", ")}. <button class="link-btn danger" data-act="crm-blocked">Les retirer du panier</button></div>`:"";
  if(!lines.length)return `<div class="page-head"><div><h2>Mon <span>panier</span></h2></div></div>${notice}<div class="empty">Votre panier est vide.<br><br><a class="btn red" href="#boutique">Aller à la boutique</a></div>`;
  return `<div class="page-head"><div><h2>Mon <span>panier</span></h2><p>Vérifiez vos articles avant de valider la commande.</p></div></div>
  ${notice}
  <div class="cart-layout"><div class="table-wrap"><table style="min-width:520px"><thead><tr><th>Article</th><th class="r">Prix CSE</th><th>Quantité</th><th class="r">Total</th><th></th></tr></thead><tbody>
  ${lines.map(l=>`<tr><td><b>${esc(l.nom)}</b><br><span class="mute">${esc(l.partner)}</span></td><td class="r num">${money(l.pu)}</td>
    <td><div class="stepper"><button data-act="cdec" data-id="${l.itemId}" aria-label="Moins">−</button><span class="num">${l.qte}</span><button data-act="cinc" data-id="${l.itemId}" aria-label="Plus">+</button></div></td>
    <td class="r num"><b>${money(l.pu*l.qte)}</b></td><td class="actions"><button class="link-btn danger" data-act="crm" data-id="${l.itemId}">Retirer</button></td></tr>`).join("")}
  </tbody></table></div>
  <aside class="summary"><h3>Récapitulatif</h3>
    <div class="sum-row"><span>Prix public</span><span class="num">${money(t.pub)}</span></div>
    <div class="sum-row"><span>Économie CSE</span><span class="num sub-badge">−${money(t.sub)}</span></div>
    <div class="sum-row total"><span>À payer</span><span class="num">${money(t.cse)}</span></div>
    <p class="mute" style="font-size:13px;margin-top:14px">Tarifs CSE préférentiels : pas de budget à respecter, vous économisez ${money(t.sub)} sur cette commande.</p>
    <button class="btn red block" style="margin-top:14px" data-act="checkout"${over?" disabled":""}>Valider la commande</button></aside></div>`;
}
function vMesCommandes(){
  const mine=db.orders.filter(o=>o.userId===cur.id).sort((a,b)=>b.ref.localeCompare(a.ref));
  return `${bannerRupture()}<div class="page-head"><div><h2>Mes <span>commandes</span></h2><p>Suivez l’état de chaque commande.</p></div></div>
  <div class="hero-card" style="border:1.5px solid var(--ink);margin-bottom:22px">${budgetBlock(cur)}</div>
  ${mine.length?mine.map(o=>{const t=totals(o.lines);return `<section class="order"><div class="order-head"><span class="ref">${esc(o.ref)}</span><span class="mute grow">${o.date?esc(fmtStamp(o.date)):"Importée du tableur"}</span>${pill(o.statut)}</div>
    <table><thead><tr><th>Article</th><th class="r">Qté</th><th class="r">Total CSE</th><th class="r">Économie</th></tr></thead><tbody>
    ${o.lines.map(l=>`<tr><td>${esc(l.nom)}${orderOut(o).includes(l)?' <span class="pill bad">Indisponible</span>':""}<br><span class="mute">${esc(l.partner||"")}</span></td><td class="r num">${l.qte}</td><td class="r num">${money(l.pu*l.qte)}</td><td class="r num sub-badge">${money((l.pup-l.pu)*l.qte)}</td></tr>`).join("")}
    </tbody></table><div class="order-foot"><span><b class="num">${money(t.cse)}</b> à payer · prix public ${money(t.pub)}</span>
    ${o.statut==="pending"?`<button class="btn ghost small" data-act="cancel" data-id="${o.id}">Annuler la commande</button>`:""}</div>
    ${rupBlock(o)}<div class="order-docs">${docBtns(o)}</div></section>`;}).join("")
  :'<div class="empty">Vous n’avez pas encore passé de commande.<br><br><a class="btn red" href="#boutique">Aller à la boutique</a></div>'}`;
}
function vActus(){
  const news=[...db.news].sort((a,b)=>b.date.localeCompare(a.date));
  const ev=[...db.events].sort((a,b)=>a.date.localeCompare(b.date));
  const up=ev.filter(e=>e.date>=todayStr()),past=ev.filter(e=>e.date<todayStr()).reverse();
  return `<div class="page-head"><div><h2>Actualités et <span>agenda</span></h2></div></div><div class="two-col">
  <div><div class="section-title" style="margin-top:0"><h3>Actualités</h3></div>${news.map(n=>`<div class="news-item"><time>${esc(fmtDay(n.date))}</time><h4>${esc(n.titre)}</h4><p>${esc(n.texte)}</p></div>`).join("")||'<p class="mute">Aucune actualité.</p>'}</div>
  <div><div class="section-title" style="margin-top:0"><h3>À venir</h3></div>${up.map(evHtml).join("")||'<p class="mute">Aucun événement à venir.</p>'}
  ${past.length?`<div class="section-title"><h3>Passés</h3></div>${past.map(evHtml).join("")}`:""}</div></div>`;
}
function vInfos(){
  const s=db.site;
  const faq=[
    ["Comment passer une commande ?","Ouvrez la boutique, ajoutez les articles au panier, puis validez. Votre commande passe en attente, puis le CSE la valide."],
    ["Comment l’économie est-elle calculée ?","Elle correspond à la différence entre le prix public et le prix CSE, multipliée par la quantité. Les tarifs de la boutique sont déjà préférentiels : il n’y a pas de budget ni de plafond d’achat."],
    ["Où trouver mon bon de commande et ma facture ?","Dès que le CSE valide votre commande, un bon de commande en PDF apparaît dans « Mes commandes » : vous pouvez l’afficher, l’imprimer ou le télécharger. Une fois le paiement enregistré par le CSE, une facture portant la mention « PAYÉE » est disponible au même endroit."],
    ["Puis-je annuler une commande ?","Oui, tant qu’elle est en attente. Après validation, contactez le CSE. "],
    ["Où retirer ma commande ?","Au local du CSE, aux horaires de permanence, dès que le statut passe à « Prête à retirer »."],
    ["Comment demander un remboursement ?","Ouvrez la page Remboursements, choisissez « Sorties » ou « Activités sportives et culturelles (ASC) », indiquez la référence de votre justificatif ou joignez-le. Le CSE calcule le remboursement d’après ce justificatif, selon le taux et les plafonds qu’il a fixés."]
  ];
  return `<div class="page-head"><div><h2>Infos et <span>contact</span></h2></div></div><div class="two-col"><div>
  <div class="panel"><h3>Questions fréquentes</h3>${faq.map(f=>`<details><summary>${esc(f[0])}</summary><p>${esc(f[1])}</p></details>`).join("")}</div>
  <div class="panel"><h3>Documents</h3>${db.docs.map(d=>`<div class="doc"><div><b>${esc(d.titre)}</b><span>${esc(d.desc)}</span></div>${safeLink(d.url)?`<a class="btn small" href="${esc(d.url)}" target="_blank" rel="noopener">Ouvrir</a>`:'<span class="pill">Sur demande au CSE</span>'}</div>`).join("")||'<p class="mute">Aucun document.</p>'}</div></div>
  <div><div class="panel"><h3>Nous contacter</h3><dl class="contact-box">
    <dt>E-mail</dt><dd>${esc(s.email)}</dd><dt>Téléphone</dt><dd>${esc(s.tel)}</dd><dt>Adresse</dt><dd>${esc(s.adresse)}</dd><dt>Permanence</dt><dd>${esc(s.permanence)}</dd></dl></div></div></div>`;
}

/* ================= Vues administration ================= */
function vAdminBord(){
  const lv=live(),all=lv.reduce((a,o)=>{const t=totals(o.lines);a.cse+=t.cse;a.sub+=t.sub;return a;},{cse:0,sub:0});
  const pend=db.orders.filter(o=>o.statut==="pending"),prm=db.refunds.filter(r=>r.statut==="pending").length;
  const per={};lv.forEach(o=>o.lines.forEach(l=>{const k=l.partner||"Prestataire supprimé";per[k]=(per[k]||0)+l.pu*l.qte;}));
  const rows=Object.entries(per).sort((a,b)=>b[1]-a[1]),max=rows.length?rows[0][1]:1;
  return `<div class="page-head"><div><h2>Tableau de <span>bord</span></h2><p>Vue d’ensemble des commandes et des remboursements.</p></div></div>
  <div class="kpis">${kpi("À traiter",pend.length,"commande"+(pend.length>1?"s":"")+" en attente · "+prm+" remboursement(s)",true)}${kpi("Montant CSE",money(all.cse),lv.length+" commande"+(lv.length>1?"s":"")+" actives")}${kpi("Économies des salariés",money(all.sub),"hors commandes annulées")}${kpi("Prestataires",db.partners.filter(p=>p.actif).length,db.users.filter(u=>u.actif&&u.role==="salarie").length+" salariés actifs")}</div>
  <div class="two-col"><div class="panel"><h3>Commandes à valider</h3>
  ${pend.length?`<div class="table-wrap"><table style="min-width:480px"><tbody>${pend.map(o=>{const t=totals(o.lines);return `<tr><td><span class="ref">${esc(o.ref)}</span></td><td>${esc(userName(o.userId))}</td><td class="r num">${money(t.cse)}</td><td class="actions"><button class="btn red small" data-act="quick" data-id="${o.id}" data-s="validated">Valider</button> <button class="link-btn danger" data-act="quick" data-id="${o.id}" data-s="cancelled">Refuser</button></td></tr>`;}).join("")}</tbody></table></div>`:'<div class="empty">Aucune commande en attente.</div>'}</div>
  <div class="panel"><h3>Montant par prestataire</h3><div class="bars">${rows.map(r=>`<div class="bar-row"><div class="top"><span>${esc(r[0])}</span><span class="num">${money(r[1])}</span></div><div class="gauge"><i style="width:${Math.round(r[1]/max*100)}%"></i></div></div>`).join("")||'<p class="mute">Aucune commande.</p>'}</div></div></div>`;
}
function vAdminCommandes(){
  const q=ui.oq.toLowerCase();
  const list=adminOrders();
  const T=totals(list.reduce((a,o)=>a.concat(o.lines),[]));
  return `<div class="page-head"><div><h2>Gestion des <span>commandes</span></h2><p>Modifiez le statut de chaque commande salarié.</p></div></div>
  <div class="toolbar"><input type="search" id="oq" data-bind="oq" value="${esc(ui.oq)}" placeholder="N° de commande, nom du salarié, article…" aria-label="Rechercher par numéro de commande ou nom">
  <select id="ost" data-bind="ost" aria-label="Filtrer par statut"><option value="">Tous les statuts</option>${Object.keys(STATUS).map(s=>`<option value="${s}"${ui.ost===s?" selected":""}>${STATUS[s]}</option>`).join("")}</select>
  <span class="grow"></span><button class="btn ghost small" data-act="exp-csv">Exporter en CSV</button><button class="btn small" data-act="exp-pdf">Exporter en PDF</button></div>
  <div class="table-wrap"><table><thead><tr><th>Référence</th><th>Salarié</th><th>Articles</th><th class="r">Total CSE</th><th class="r">Économie</th><th>Statut</th><th>Paiement</th></tr></thead><tbody>
  ${list.map(o=>{const t=totals(o.lines);return `<tr><td><span class="ref">${esc(o.ref)}</span><br><span class="mute">${o.date?esc(fmtStamp(o.date)):"Import tableur"}</span></td>
    <td class="emp"><b>${esc(userName(o.userId))}</b><span>${esc((byId(db.users,o.userId)||{}).mat||"")}</span></td>
    <td>${o.lines.map(l=>`<div>${l.qte} × ${esc(l.nom)} <span class="mute">· ${esc(l.partner||"")}</span>${orderOut(o).includes(l)?' <span class="pill bad">indisponible</span>':""}</div>`).join("")}</td>
    <td class="r num"><b>${money(t.cse)}</b></td><td class="r num sub-badge">${money(t.sub)}</td>
    <td><select class="st-sel" data-chg="setstatus" data-id="${o.id}" aria-label="Statut de ${esc(o.ref)}"${o.paid?` disabled title="Commande payée et remise : statut définitif"`:""}>${Object.keys(STATUS).map(s=>`<option value="${s}"${o.statut===s?" selected":""}>${STATUS[s]}</option>`).join("")}</select></td>
    <td class="actions">${payCell(o)}</td></tr>`;}).join("")||`<tr><td colspan="7" class="empty">Aucune commande.</td></tr>`}
  </tbody>${list.length?`<tfoot><tr><td colspan="3">Total affiché</td><td class="r num">${money(T.cse)}</td><td class="r num sub-badge">${money(T.sub)}</td><td></td><td></td></tr></tfoot>`:""}</table></div>`;
}
function vAdminPrestataires(){
  return `<div class="page-head"><div><h2>Gestion des <span>prestataires</span></h2><p>Ajoutez un partenaire (billetterie, chocolatier, loisirs) puis ses articles.</p></div><div style="display:flex;gap:10px;flex-wrap:wrap"><button class="btn ghost" data-act="csv-import">Importer un catalogue</button><button class="btn red" data-act="p-add">Ajouter un prestataire</button></div></div>
  <div class="table-wrap"><table><thead><tr><th>Prestataire</th><th>Catégorie</th><th>Avantage</th><th class="r">Articles</th><th>Visibilité</th><th></th></tr></thead><tbody>
  ${db.partners.map(p=>`<tr><td><b>${esc(p.nom)}</b></td><td>${esc(p.cat)}</td><td>${esc(p.avantage)}</td><td class="r num">${itemsOf(p.id).length}</td><td><span class="pill ${p.actif?"ok":""}">${p.actif?"Visible":"Masqué"}</span></td>
  <td class="actions"><button class="link-btn" data-act="p-items" data-id="${p.id}">Articles</button><button class="link-btn" data-act="i-add" data-p="${p.id}">+ Article</button><button class="link-btn" data-act="p-edit" data-id="${p.id}">Modifier</button><button class="link-btn danger" data-act="p-del" data-id="${p.id}">Supprimer</button></td></tr>`).join("")||'<tr><td colspan="6" class="empty">Aucun prestataire.</td></tr>'}
  </tbody></table></div>`;
}
function vAdminArticles(){
  const list=db.items.filter(i=>!ui.ap||i.partnerId===ui.ap);
  return `<div class="page-head"><div><h2>Gestion des <span>articles</span></h2><p>La subvention est la différence entre prix public et prix CSE.</p></div><div style="display:flex;gap:10px;flex-wrap:wrap"><button class="btn ghost" data-act="csv-import">Importer un catalogue</button><button class="btn red" data-act="i-add">Ajouter un article</button></div></div>
  <div class="toolbar"><select id="ap" data-bind="ap" aria-label="Filtrer par prestataire"><option value="">Tous les prestataires</option>${db.partners.map(p=>`<option value="${p.id}"${ui.ap===p.id?" selected":""}>${esc(p.nom)}</option>`).join("")}</select></div>
  <div class="table-wrap"><table><thead><tr><th>Article</th><th>Prestataire</th><th class="r">Prix public</th><th class="r">Prix CSE</th><th class="r">Économie</th><th>Statut</th><th>Disponibilité</th><th></th></tr></thead><tbody>
  ${list.map(i=>{const p=byId(db.partners,i.partnerId);return `<tr><td><b>${esc(i.nom)}</b></td><td>${esc(p?p.nom:"—")}</td><td class="r num">${money(i.pup)}</td><td class="r num">${money(i.pu)}</td><td class="r num sub-badge">${money(i.pup-i.pu)}</td><td><span class="pill ${i.actif?"ok":""}">${i.actif?"En vente":"Retiré"}</span></td><td><select class="st-sel" data-chg="setstock" data-id="${i.id}" aria-label="Disponibilité de ${esc(i.nom)}">${Object.keys(STOCK).map(k=>`<option value="${k}"${stockOf(i)===k?" selected":""}>${STOCK[k]}</option>`).join("")}</select></td>
  <td class="actions"><button class="link-btn" data-act="i-edit" data-id="${i.id}">Modifier</button><button class="link-btn" data-act="i-toggle" data-id="${i.id}">${i.actif?"Retirer":"Remettre"}</button><button class="link-btn danger" data-act="i-del" data-id="${i.id}">Supprimer</button></td></tr>`;}).join("")||'<tr><td colspan="8" class="empty">Aucun article.</td></tr>'}
  </tbody></table></div>`;
}
function vAdminSalaries(){
  return `<div class="page-head"><div><h2>Gestion des <span>salariés</span></h2><p>Comptes de connexion des salariés et des administrateurs.</p></div><button class="btn red" data-act="u-add">Ajouter un salarié</button></div>
  ${sbar("uq","uq","Rechercher un salarié (nom, matricule, e-mail)")}<div class="table-wrap"><table><thead><tr><th>Nom</th><th>E-mail</th><th>Rôle</th><th class="r">Économies</th><th>Dernière connexion</th><th class="ac"></th></tr></thead><tbody>
  ${db.users.filter(u=>hitU(u.id,ui.uq)).map(u=>`<tr><td class="emp"><b>${esc(u.nom)}${u.actif?"":' <span class="pill bad">Désactivé</span>'}</b><span>${esc(u.mat||(u.role==="admin"?"Administrateur":"—"))}</span></td><td>${esc(u.email)}</td><td><span class="pill ${u.role==="admin"?"admin":""}">${u.role==="admin"?"Administrateur":"Salarié"}</span></td>
  <td class="r num">${u.role==="admin"?"—":money(usedBy(u.id))}</td><td>${esc(fmtStamp(u.lastLogin))}</td>
  <td class="actions"><div class="act-row"><button class="link-btn" data-act="u-edit" data-id="${u.id}">Modifier</button>${u.id!==cur.id?`<button class="link-btn" data-act="u-reset" data-id="${u.id}" title="Réinitialiser le mot de passe" aria-label="Réinitialiser le mot de passe de ${esc(u.nom)}">Mot de passe</button><button class="link-btn danger" data-act="u-del" data-id="${u.id}">Supprimer</button>`:""}</div></td></tr>`).join("")}
  </tbody></table></div><p class="mute" style="margin-top:10px;font-size:13px">Les mots de passe sont stockés sous forme d’empreinte PBKDF2 salée, jamais en clair.</p>`;
}
const CONTENT={
  news:{label:"Actualités",one:"l’actualité",fields:[{k:"titre",label:"Titre",req:1},{k:"date",label:"Date",type:"date",req:1},{k:"texte",label:"Texte",type:"textarea",req:1}],cols:n=>[n.titre,fmtDay(n.date)]},
  events:{label:"Agenda",one:"l’événement",fields:[{k:"titre",label:"Titre",req:1},{k:"date",label:"Date",type:"date",req:1},{k:"lieu",label:"Lieu",req:1},{k:"texte",label:"Détails",type:"textarea"}],cols:n=>[n.titre,fmtDay(n.date)]},
  docs:{label:"Documents",one:"le document",fields:[{k:"titre",label:"Titre",req:1},{k:"desc",label:"Description",type:"textarea"},{k:"url",label:"Lien (https://…)",hint:"Laissez vide pour afficher « Sur demande au CSE »."}],cols:n=>[n.titre,safeLink(n.url)?"Lien en ligne":"Sur demande"]}
};
function vAdminContenu(){
  const s=db.site;
  return `<div class="page-head"><div><h2>Contenu du <span>site</span></h2><p>Actualités, agenda, documents et coordonnées affichés aux salariés.</p></div></div>
  <div class="panel"><h3>Coordonnées du CSE</h3><p class="hint">${esc(s.nom)} · ${esc(s.email)} · ${esc(s.tel)}</p><button class="btn ghost small" data-act="site-edit">Modifier les coordonnées et le logo</button></div>
  ${Object.keys(CONTENT).map(k=>{const c=CONTENT[k];return `<div class="panel"><div class="section-title" style="margin:0 0 10px"><h3>${c.label}</h3><button class="btn red small" data-act="c-add" data-c="${k}">Ajouter</button></div>
  <div class="table-wrap"><table style="min-width:520px"><tbody>${db[k].map(n=>{const cc=c.cols(n);return `<tr><td><b>${esc(cc[0])}</b></td><td>${esc(cc[1])}</td><td class="actions"><button class="link-btn" data-act="c-edit" data-c="${k}" data-id="${n.id}">Modifier</button><button class="link-btn danger" data-act="c-del" data-c="${k}" data-id="${n.id}">Supprimer</button></td></tr>`;}).join("")||'<tr><td class="empty">Rien pour le moment.</td></tr>'}</tbody></table></div></div>`;}).join("")}`;
}
function vAdminConnexions(){
  return `<div class="page-head"><div><h2>Journal des <span>connexions</span></h2><p>Les 20 dernières tentatives de connexion.</p></div></div>
  <div class="table-wrap"><table style="min-width:480px"><thead><tr><th>Date</th><th>E-mail saisi</th><th>Résultat</th></tr></thead><tbody>
  ${db.logins.slice(0,20).map(l=>`<tr><td>${esc(fmtStamp(l.at))}</td><td>${esc(l.email)}</td><td><span class="pill ${l.ok?"ok":"bad"}">${l.ok?"Réussie":"Refusée"}</span></td></tr>`).join("")||'<tr><td colspan="3" class="empty">Aucune tentative enregistrée.</td></tr>'}</tbody></table></div>
  <p class="mute" style="margin-top:10px;font-size:13px">Après 5 échecs en 10 minutes pour une même adresse, les connexions sont temporairement bloquées.</p>`;
}

/* ================= Fenêtres et formulaires ================= */
let yesCb=null;
function openModal(html,wide){$("modal-body").parentElement.classList.toggle("wide",!!wide);$("modal-body").innerHTML=html;$("modal").hidden=false;const f=$("modal-body").querySelector("input:not([type=checkbox]),select,textarea,button");if(f)try{f.focus();}catch(e){}}
function closeModal(){$("modal-body").parentElement.classList.remove("wide");$("modal").hidden=true;$("modal-body").innerHTML="";yesCb=null;}
function openConfirm(text,label,cb){
  yesCb=cb;
  openModal(`<h3 id="modal-title">Confirmation</h3><p style="margin-bottom:18px">${esc(text)}</p><div class="row-actions"><button class="btn red" data-yes>${esc(label)}</button><button class="btn ghost" data-close>Annuler</button></div>`);
}
function fieldHtml(f,v){
  const id="mf_"+f.k;
  if(f.type==="checkbox")return `<div class="field check"><label><input type="checkbox" id="${id}"${v?" checked":""}> ${esc(f.label)}</label></div>`;
  let ctl;
  if(f.type==="textarea")ctl=`<textarea id="${id}" rows="3">${esc(v)}</textarea>`;
  else if(f.type==="file"){const ac=f.accept||"application/pdf,image/jpeg,image/png";ctl=dzHtml({id,accept:ac,multiple:!f.accept,title:/image\//.test(ac)&&!/pdf/.test(ac)?"Glissez une image ici":"Glissez vos fichiers ici",hint:""});}
  else if(f.type==="select")ctl=`<select id="${id}">${f.options.map(o=>`<option value="${esc(o.v)}"${o.v===v?" selected":""}>${esc(o.l)}</option>`).join("")}</select>`;
  else{const t=f.type==="password"?"password":f.type==="date"?"date":"text";ctl=`<input id="${id}" type="${t}"${f.type==="number"?' inputmode="decimal"':""}${f.ph?` placeholder="${esc(f.ph)}"`:""} value="${esc(v)}" autocomplete="off">`;}
  return `<div class="field"><label for="${id}">${esc(f.label)}${f.req?" *":""}</label>${ctl}${f.hint?`<small class="hint">${esc(f.hint)}</small>`:""}</div>`;
}
function openForm(o){
  const vals=o.values||{};
  openModal(`<h3 id="modal-title">${esc(o.title)}</h3><form id="mform" novalidate>${o.fields.map(f=>fieldHtml(f,vals[f.k])).join("")}<div class="error" id="merr" role="alert" hidden></div><div class="row-actions"><button class="btn red" type="submit">Enregistrer</button><button class="btn ghost" type="button" data-close>Annuler</button></div></form>`);
  $("mform").addEventListener("submit",async e=>{
    e.preventDefault();
    const out={};let err="";
    for(const f of o.fields){
      const el=$("mf_"+f.k);let v;
      if(f.type==="checkbox")v=el.checked;
      else if(f.type==="file")v=Array.from(el.files||[]);
      else if(f.type==="number"){v=el.value.trim()===""?NaN:parseFloat(el.value.replace(",","."));if(Number.isNaN(v)&&f.req){err=`Renseignez « ${f.label} » avec un nombre.`;break;}if(v<0){err=`« ${f.label} » ne peut pas être négatif.`;break;}}
      else{v=el.value.trim();if(f.req&&!v){err=`Renseignez « ${f.label} ».`;break;}}
      out[f.k]=v;
    }
    if(!err)err=await o.onSave(out)||"";
    if(err){$("merr").textContent=err;$("merr").hidden=false;return;}
    closeModal();
  });
}
function partnerForm(p){
  openForm({title:p?"Modifier le prestataire":"Ajouter un prestataire",values:p||{cat:CATS[0],actif:true},fields:[
    {k:"nom",label:"Nom du prestataire",req:1,ph:"Ex. UGC, Jeff de Bruges"},
    {k:"cat",label:"Catégorie",type:"select",options:CATS.map(c=>({v:c,l:c}))},
    {k:"desc",label:"Description",type:"textarea",req:1},
    {k:"avantage",label:"Avantage CSE",ph:"Ex. Places de cinéma à tarif réduit"},
    {k:"conditions",label:"Conditions et modalités",type:"textarea"},
    {k:"contact",label:"Lien du prestataire ou contact",ph:"https://… ou e-mail"},
    {k:"imgf",label:"Logo du prestataire",type:"file",accept:"image/jpeg,image/png",hint:"JPEG ou PNG, 2 Mo maximum (facultatif)."},
    ...(p&&p.img?[{k:"rmimg",label:"Supprimer le logo actuel",type:"checkbox"}]:[]),
    {k:"actif",label:"Visible par les salariés",type:"checkbox"}],
    onSave(v){
      const file=(v.imgf||[])[0],ie=checkImage(file);if(ie)return ie;
      const {imgf,rmimg,...data}=v;
      return saveWithImage(p?"PUT":"POST",p?"/api/partners/"+p.id:"/api/partners",data,file,rmimg,"partners",p?"Prestataire modifié":"Prestataire ajouté");
    }});
}
function itemForm(it,pid){
  if(!db.partners.length){toast("Ajoutez d’abord un prestataire");return;}
  openForm({title:it?"Modifier l’article":"Ajouter un article",values:it?{partnerId:it.partnerId,nom:it.nom,pup:it.pup,pu:it.pu,stock:stockOf(it),actif:it.actif}:{partnerId:pid||ui.ap||db.partners[0].id,stock:"ok",actif:true},fields:[
    {k:"partnerId",label:"Prestataire",type:"select",options:db.partners.map(p=>({v:p.id,l:p.nom}))},
    {k:"nom",label:"Nom de l’article",req:1,ph:"Ex. Place de cinéma (e-billet)"},
    {k:"pup",label:"Prix public (€)",type:"number",req:1,ph:"13.00"},
    {k:"pu",label:"Prix CSE (€)",type:"number",req:1,ph:"8.00",hint:"La subvention est calculée automatiquement."},
    {k:"stock",label:"Disponibilité",type:"select",options:Object.keys(STOCK).map(k=>({v:k,l:STOCK[k]}))},
    {k:"imgf",label:"Photo de l’article",type:"file",accept:"image/jpeg,image/png",hint:"JPEG ou PNG, 2 Mo maximum (facultatif). Sans photo, le logo du prestataire est affiché."},
    ...(it&&it.img?[{k:"rmimg",label:"Supprimer la photo actuelle",type:"checkbox"}]:[]),
    {k:"actif",label:"En vente",type:"checkbox"}],
    onSave(v){
      if(v.pu>v.pup)return "Le prix CSE doit être inférieur ou égal au prix public.";
      const file=(v.imgf||[])[0],ie=checkImage(file);if(ie)return ie;
      const {imgf,rmimg,...data}=v;
      return saveWithImage(it?"PUT":"POST",it?"/api/items/"+it.id:"/api/items",data,file,rmimg,"items",it?"Article modifié":"Article ajouté");
    }});
}
function userForm(u){
  openForm({title:u?"Modifier le salarié":"Ajouter un salarié",values:u?{nom:u.nom,email:u.email,mat:u.mat||"",role:u.role,plafond:u.plafond,actif:u.actif,mustChange:true}:{role:"salarie",actif:true,mustChange:true},fields:[
    {k:"nom",label:"Nom et prénom",req:1},
    {k:"email",label:"Adresse e-mail",req:1,ph:"prenom.nom@entreprise.fr"},
    {k:"mat",label:"Matricule",ph:"EMP003"},
    {k:"role",label:"Rôle",type:"select",options:[{v:"salarie",l:"Salarié"},{v:"admin",l:"Administrateur"}]},
    {k:"pw",label:u?"Nouveau mot de passe":"Mot de passe",type:"password",req:!u,hint:u?"Laissez vide pour le conserver.":"8 caractères minimum."},
    {k:"mustChange",label:"Demander un nouveau mot de passe à la prochaine connexion",type:"checkbox"},
    {k:"actif",label:"Compte actif",type:"checkbox"}],
    onSave(v){
      if(v.role==="salarie"&&!v.mat)return "Renseignez le matricule d’un salarié.";
      if(v.pw&&v.pw.length<8)return "Le mot de passe doit contenir au moins 8 caractères.";
      const data={nom:v.nom,email:v.email,mat:v.mat||"",role:v.role,plafond:0,actif:v.actif};
      if(v.pw){data.pw=v.pw;data.mustChange=v.mustChange;}
      return save(u?"PUT":"POST",u?"/api/users/"+u.id:"/api/users",data,u?"Salarié modifié":"Salarié ajouté");
    }});
}
function contentForm(k,n){
  const c=CONTENT[k];
  openForm({title:(n?"Modifier ":"Ajouter ")+c.one,values:n||{date:todayStr()},fields:c.fields,onSave(v){
    if(k==="docs"&&v.url&&!safeLink(v.url))return "Le lien doit commencer par https://";
    return save(n?"PUT":"POST",n?"/api/content/"+k+"/"+n.id:"/api/content/"+k,v,"Enregistré");}});
}
function siteForm(){
  openForm({title:"Coordonnées et logo du CSE",values:db.site,fields:[
    {k:"nom",label:"Nom affiché dans l’en-tête",req:1},{k:"email",label:"E-mail",req:1},{k:"tel",label:"Téléphone"},{k:"adresse",label:"Adresse du local"},{k:"permanence",label:"Permanence"},
    {k:"imgf",label:"Logo du CSE",type:"file",accept:"image/jpeg,image/png",hint:"JPEG ou PNG, 2 Mo maximum. Affiché dans l’en-tête et sur l’écran de connexion."},
    ...(db.site.logo?[{k:"rmimg",label:"Supprimer le logo actuel",type:"checkbox"}]:[])],
    onSave(v){
      const file=(v.imgf||[])[0],ie=checkImage(file);if(ie)return ie;
      const {imgf,rmimg,...data}=v;
      return saveWithImage("PUT","/api/site",data,file,rmimg,"site","Coordonnées enregistrées","logo");
    }});
}

/* ================= Remboursements (sorties et activités sportives) ================= */
const rulesOf=t=>db.refundRules[t];
const yearOf=iso=>String(iso||"").slice(0,4);
const rCapAn=ru=>ru.annuel*(ru.parPersonne?ru.maxPers:1);
const capTxt=ru=>ru.parPersonne?["par personne du foyer ("+ru.maxPers+" personnes au maximum)",ru.plafond>0?"plafonné à "+money(ru.plafond)+" par personne et par demande":"",ru.annuel>0?money(ru.annuel)+" maximum par personne et par an ("+money(rCapAn(ru))+" pour "+ru.maxPers+" personnes)":"sans plafond annuel"].filter(Boolean).join(", "):[ru.plafond>0?"plafonné à "+money(ru.plafond)+" par demande":"sans plafond par demande",ru.annuel>0?money(ru.annuel)+" maximum par an et par salarié":"sans plafond annuel"].join(", ");
const rpill=st=>`<span class="pill ${RPILL[st]}">${esc(RSTATUS[st]||st)}</span>`;
function rUsed(userId,type,year,exceptId){
  return db.refunds.filter(r=>r.userId===userId&&r.type===type&&r.id!==exceptId&&(r.statut==="approved"||r.statut==="paid")&&yearOf(r.created)===year).reduce((t,r)=>t+(r.accorde||0),0);
}
function rCap(r){
  const ru=rulesOf(r.type),n=ru.parPersonne?Math.max(1,Math.min(r.personnes||1,ru.maxPers)):1;let max=r.montant;
  if(ru.plafond>0)max=Math.min(max,ru.plafond*n);
  if(ru.annuel>0)max=Math.min(max,ru.annuel*n,Math.max(0,rCapAn(ru)-rUsed(r.userId,r.type,yearOf(r.created),r.id)));
  return Math.round(max*100)/100;
}
function rEstimate(r){const ru=rulesOf(r.type);return Math.round(Math.min(r.montant*ru.taux/100,rCap(r))*100)/100;}
function nextRmbRef(){const n=db.refunds.map(r=>parseInt((r.ref.match(/(\d+)$/)||[0,0])[1],10)).reduce((a,b)=>Math.max(a,b),0);return "RMB-"+new Date().getFullYear()+"-"+String(n+1).padStart(3,"0");}
const rAmount=r=>(r.statut==="approved"||r.statut==="paid")?`<b>${money(r.accorde)}</b>`:(r.statut==="pending"?`${r.montant>0?`<span class="mute">Estimé ${money(rEstimate(r))}</span>`:`<span class="mute">Calculé par le CSE</span>`}`:"—");

function vRemboursements(){
  const yr=String(new Date().getFullYear());
  const mine=db.refunds.filter(r=>r.userId===cur.id).sort((a,b)=>b.created.localeCompare(a.created));
  const cards=RTYPES.map(t=>{
    const ru=rulesOf(t),used=rUsed(cur.id,t,yr,""),pct=ru.annuel>0?Math.min(100,Math.round(used/rCapAn(ru)*100)):0;
    return `<article class="card${ru.actif?"":" off"}"><h4>${esc(ru.label)}</h4>
      <p class="desc">${ru.actif?`Remboursement de <b>${ru.taux} %</b> du montant payé, ${esc(capTxt(ru))}.`:"Les demandes sont fermées pour ce type de dépense."}</p>
      ${ru.annuel>0?`<div class="gauge" role="img" aria-label="${pct} % du plafond annuel utilisé"><i style="width:${pct}%"></i></div><div class="gauge-note"><span>${money(used)} accordés en ${yr}</span><span>reste ${money(Math.max(0,rCapAn(ru)-used))}</span></div>`:""}</article>`;}).join("");
  return `<div class="page-head"><div><h2>Mes <span>remboursements</span></h2><p>Sorties et ASC (activités sportives et culturelles) : demandez le remboursement d’une partie de la dépense.</p></div><button class="btn red" data-act="r-new">Nouvelle demande</button></div>
  <div class="contact-box" style="margin-bottom:20px;gap:4px"><b>Des plafonds propres aux remboursements</b><span class="mute">Chaque type de dépense a son plafond annuel : les sorties d’un côté, les ASC (activités sportives et culturelles) de l’autre. Les ASC se calculent par personne du foyer : 50 % du montant, dans la limite de 200 € par personne et par an, pour 4 personnes du même foyer au maximum. Ils n’ont aucun lien avec les achats de la boutique, dont les tarifs sont déjà préférentiels.</span></div>
  <div class="grid" style="grid-template-columns:repeat(auto-fit,minmax(260px,1fr));margin-bottom:26px">${cards}</div>
  <div class="table-wrap"><table style="min-width:760px"><thead><tr><th>Référence</th><th>Dépense</th><th class="r">Montant payé</th><th class="r">Remboursement</th><th>Statut</th><th></th></tr></thead><tbody>
  ${mine.map(r=>`<tr><td><span class="ref">${esc(r.ref)}</span></td><td><b>${esc(r.titre)}</b><br><span class="mute">${esc(rulesOf(r.type).label)}${rulesOf(r.type).parPersonne?" · "+(r.personnes||1)+" pers.":""} · ${esc(fmtDay(r.date))}</span>${r.justif||(r.files||[]).length?`<div style="margin-top:4px;font-size:13px">${r.justif?`<span class="mute">Justificatif : ${esc(r.justif)}</span><br>`:""}${fileLinks(r,true)}</div>`:""}</td>
    <td class="r num">${r.montant>0?money(r.montant):"—"}</td><td class="r num">${rAmount(r)}</td>
    <td>${rpill(r.statut)}${r.reponse?`<br><span class="mute" style="font-size:12px">${esc(r.reponse)}</span>`:""}</td>
    <td class="actions">${r.statut==="pending"?`${(r.files||[]).length<5?`<button class="link-btn" data-act="r-attach" data-id="${r.id}">Ajouter une pièce</button>`:""}<button class="link-btn danger" data-act="r-cancel" data-id="${r.id}">Annuler</button>`:(r.statut==="approved"?`<button class="link-btn danger" data-act="r-cancel" data-id="${r.id}">Annuler</button>`:"")}</td></tr>`).join("")||'<tr><td colspan="6" class="empty">Vous n’avez pas encore fait de demande.</td></tr>'}
  </tbody></table></div>`;
}
function vAdminRemboursements(){
  const yr=String(new Date().getFullYear());
  const pend=db.refunds.filter(r=>r.statut==="pending");
  const granted=db.refunds.filter(r=>(r.statut==="approved"||r.statut==="paid")&&yearOf(r.created)===yr).reduce((t,r)=>t+r.accorde,0);
  const rq=ui.rq.trim().toLowerCase(),list=db.refunds.filter(r=>(!ui.rst||r.statut===ui.rst)&&(!rq||(r.ref+" "+r.titre).toLowerCase().includes(rq)||hitU(r.userId,rq))).sort((a,b)=>b.created.localeCompare(a.created));
  return `<div class="page-head"><div><h2>Gestion des <span>remboursements</span></h2><p>Fixez le taux et les plafonds, puis traitez les demandes. Le montant accordé ne peut jamais dépasser le plafond.</p></div></div>
  <div class="kpis">${kpi("À traiter",pend.length,"demande"+(pend.length>1?"s":"")+" en attente",true)}${kpi("Accordé en "+yr,money(granted),"demandes acceptées ou remboursées")}${kpi("Demandes",db.refunds.length,"depuis l’ouverture")}${kpi("Types ouverts",RTYPES.filter(t=>rulesOf(t).actif).length,"sur "+RTYPES.length)}</div>
  <div class="panel"><h3>Règles de remboursement</h3><p class="hint">Un plafond à 0 signifie aucun plafond. Les règles s’appliquent aux demandes en attente ; les montants déjà accordés ne changent pas.</p>
  <div class="table-wrap"><table style="min-width:640px"><thead><tr><th>Type</th><th class="r">Taux</th><th class="r">Plafond par demande</th><th class="r">Plafond annuel</th><th>Statut</th><th></th></tr></thead><tbody>
  ${RTYPES.map(t=>{const ru=rulesOf(t);return `<tr><td><b>${esc(ru.label)}</b></td><td class="r num">${ru.taux} %</td><td class="r num">${ru.plafond>0?money(ru.plafond)+(ru.parPersonne?" / pers.":""):"Aucun"}</td><td class="r num">${ru.annuel>0?money(ru.annuel)+(ru.parPersonne?" / pers.<br><span class=\"mute\" style=\"font-size:12px\">"+money(rCapAn(ru))+" max. par foyer ("+ru.maxPers+" pers.)</span>":""):"Aucun"}</td><td><span class="pill ${ru.actif?"ok":""}">${ru.actif?"Ouvert":"Fermé"}</span></td><td class="actions"><button class="link-btn" data-act="rule-edit" data-t="${t}">Modifier</button></td></tr>`;}).join("")}
  </tbody></table></div></div>
  <div class="panel"><h3>Demandes</h3><div class="toolbar"><input type="search" id="rq" data-bind="rq" value="${esc(ui.rq)}" placeholder="N° de demande ou nom du salarié" aria-label="Rechercher par numéro de demande ou nom"><select id="rst" data-bind="rst" aria-label="Filtrer par statut"><option value="">Tous les statuts</option>${Object.keys(RSTATUS).map(k=>`<option value="${k}"${ui.rst===k?" selected":""}>${RSTATUS[k]}</option>`).join("")}</select></div>
  <div class="table-wrap"><table><thead><tr><th>Référence</th><th>Salarié</th><th>Dépense</th><th class="r">Payé</th><th class="r">Remboursement</th><th>Justificatif</th><th>Statut</th><th></th></tr></thead><tbody>
  ${list.map(r=>`<tr><td><span class="ref">${esc(r.ref)}</span><br><span class="mute">${esc(fmtStamp(r.created))}</span></td><td class="emp"><b>${esc(userName(r.userId))}</b><span>${esc((byId(db.users,r.userId)||{}).mat||"")}</span></td>
    <td><b>${esc(r.titre)}</b><br><span class="mute">${esc(rulesOf(r.type).label)}${rulesOf(r.type).parPersonne?" · "+(r.personnes||1)+" pers.":""} · ${esc(fmtDay(r.date))}</span>${r.note?`<br><span class="mute" style="font-size:12px">${esc(r.note)}</span>`:""}</td>
    <td class="r num">${r.montant>0?money(r.montant):"—"}</td><td class="r num">${rAmount(r)}</td><td>${r.justif?esc(r.justif)+"<br>":""}${fileLinks(r,false)||(r.justif?"":'<span class="mute">Aucun</span>')}</td><td>${rpill(r.statut)}</td>
    <td class="actions"><div class="act-row"><button class="btn small" data-act="r-process" data-id="${r.id}">Traiter</button>${r.statut==="approved"||r.statut==="paid"?`<button class="link-btn danger" data-act="r-admin-cancel" data-id="${r.id}">Annuler</button>`:""}</div></td></tr>`).join("")||'<tr><td colspan="8" class="empty">Aucune demande.</td></tr>'}
  </tbody></table></div></div>`;
}
function refundForm(){
  const types=RTYPES.filter(t=>rulesOf(t).actif);
  if(!types.length){toast("Les demandes de remboursement sont fermées");return;}
  openForm({title:"Nouvelle demande de remboursement",values:{type:types[0],date:todayStr(),personnes:"1"},fields:[
    {k:"type",label:"Type de dépense",type:"select",options:types.map(t=>({v:t,l:rulesOf(t).label}))},
    {k:"titre",label:"Intitulé",req:1,ph:"Ex. Séance de cinéma, cotisation club de natation"},
    {k:"date",label:"Date de l’activité",type:"date",req:1},
    {k:"personnes",label:"Personnes du foyer concernées (ASC)",type:"select",options:[1,2,3,4].map(n=>({v:String(n),l:n+(n>1?" personnes":" personne")})),hint:"ASC : 50 % par personne, dans la limite de 200 € par personne et par an (4 personnes du même foyer au maximum). Sans effet pour les sorties."},
    {k:"justif",label:"Référence du justificatif",ph:"N° de facture ou de reçu",hint:"Facultatif si vous joignez le justificatif ci-dessous. Le CSE calcule votre remboursement d’après ce justificatif : vous n’avez pas de montant à saisir."},
    {k:"files",label:"Pièces jointes (facture, reçu)",type:"file",hint:"PDF, JPEG ou PNG, 5 Mo maximum chacune, 5 fichiers au plus."},
    {k:"note",label:"Précisions",type:"textarea"}],
    onSave(v){
      if(v.date>todayStr())return "La date de l’activité ne peut pas être dans le futur.";
      const files=v.files||[];
      if(!v.justif&&!files.length)return "Indiquez la référence du justificatif ou joignez-le (PDF ou photo).";
      const fe=checkFiles(files,0);if(fe)return fe;
      return (async()=>{
        let r;
        try{r=await api("POST","/api/refunds",{type:v.type,titre:v.titre,date:v.date,justif:v.justif,note:v.note,personnes:(rulesOf(v.type).parPersonne?Number(v.personnes)||1:1)});}catch(e){return e.message;}
        const failed=[];
        for(const f of files){try{await uploadFile(r.id,f);}catch(e){failed.push(f.name+" : "+e.message);}}
        try{await reload();}catch(e){}
        renderChrome();render();
        toast("Demande "+r.ref+" envoyée. Le CSE calculera votre remboursement d’après votre justificatif"+(failed.length?". Pièce(s) non envoyée(s) : "+failed.join(" ; ")+". Ajoutez-les depuis la liste.":""));
        return "";
      })();
    }});
}
function ruleForm(t){
  const ru=rulesOf(t);
  openForm({title:"Règle : "+ru.label,values:{taux:ru.taux,plafond:ru.plafond,annuel:ru.annuel,maxPers:ru.maxPers,actif:ru.actif},fields:[
    {k:"taux",label:"Taux de remboursement (% du montant payé)",type:"number",req:1},
    {k:"plafond",label:ru.parPersonne?"Plafond par personne et par demande (€)":"Plafond par demande (€)",type:"number",req:1,hint:"0 pour ne fixer aucun plafond."},
    {k:"annuel",label:ru.parPersonne?"Plafond annuel par personne (€)":"Plafond annuel par salarié (€)",type:"number",req:1,hint:"0 pour ne fixer aucun plafond."},
    ...(ru.parPersonne?[{k:"maxPers",label:"Personnes du foyer au maximum",type:"number",req:1,hint:"Le plafond annuel du foyer vaut ce nombre × le plafond annuel par personne."}]:[]),
    {k:"actif",label:"Demandes ouvertes aux salariés",type:"checkbox"}],
    onSave(v){
      if(v.taux>100)return "Le taux ne peut pas dépasser 100 %.";
      if(ru.parPersonne&&!(Number.isInteger(v.maxPers)&&v.maxPers>=1&&v.maxPers<=10))return "Le nombre de personnes doit être un entier entre 1 et 10.";
      return save("PUT","/api/rules/"+t,v,"Règle enregistrée");
    }});
}
function cancelRefundForm(r){
  openForm({title:"Annuler "+r.ref,values:{reponse:""},fields:[
    {k:"reponse",label:"Message au salarié (facultatif)",type:"textarea",ph:"Ex. Erreur de saisie, justificatif à représenter.",hint:"Le remboursement de "+money(r.accorde)+" accordé à ce salarié est retiré et son plafond annuel est rétabli."}],
    onSave(v){      return save("PUT","/api/refunds/"+r.id,{statut:"cancelled",reponse:v.reponse},"Demande "+r.ref+" annulée");
    }});
}
function processForm(r){
  const ru=rulesOf(r.type);
  openForm({title:"Traiter "+r.ref,values:{statut:r.statut==="cancelled"?"pending":r.statut,montant:r.montant>0?r.montant:"",accorde:r.accorde>0?r.accorde:"",reponse:r.reponse||""},fields:[
    {k:"statut",label:"Décision",type:"select",options:["pending","approved","paid","refused"].map(k=>({v:k,l:RSTATUS[k]}))},
    {k:"montant",label:"Montant payé d’après le justificatif (€)",type:"number",hint:"Relevez le montant sur le justificatif du salarié"+(ru.parPersonne?" ("+(r.personnes||1)+" personne(s) du foyer)":"")+". Il est obligatoire pour accepter la demande."},
    {k:"accorde",label:"Montant accordé (€)",type:"number",hint:"Laissez vide : le CSE applique automatiquement le taux de "+ru.taux+" % et les plafonds ("+capTxt(ru)+"). Ou fixez un montant, sans dépasser le plafond."},
    {k:"reponse",label:"Message au salarié",type:"textarea"}],
    onSave(v){
      const ok=v.statut==="approved"||v.statut==="paid",m=Number.isNaN(v.montant)?r.montant:v.montant;
      let auto=0;
      if(ok){
        if(!(m>0))return "Indiquez le montant payé d’après le justificatif.";
        const cap=rCap({...r,montant:m});auto=Math.round(Math.min(m*ru.taux/100,cap)*100)/100;
        if(!Number.isNaN(v.accorde)&&v.accorde>cap+0.001)return "Le montant accordé dépasse le plafond applicable ("+money(cap)+").";
      }
      return save("PUT","/api/refunds/"+r.id,{statut:v.statut,montant:Number.isNaN(v.montant)?undefined:v.montant,accorde:ok&&!Number.isNaN(v.accorde)?v.accorde:undefined,reponse:v.reponse},"Demande "+r.ref+" : "+RSTATUS[v.statut].toLowerCase());
    }});
}

/* ================= Glisser-déposer, Excel et catalogues PDF ================= */
const DZ_ICON='<svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 16V4"/><path d="m7 9 5-5 5 5"/><path d="M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3"/></svg>';
function dzHtml(o){
  return `<label class="dz${o.cls?" "+o.cls:""}"${o.attrs?" "+o.attrs:""}><span class="dz-ico" aria-hidden="true">${DZ_ICON}</span><span class="dz-t"><b>${esc(o.title||"Glissez-déposez vos fichiers ici")}</b> <span>ou touchez pour parcourir</span></span>${o.hint?`<small>${esc(o.hint)}</small>`:""}<span class="dz-list" aria-live="polite"></span><input class="dz-in"${o.id?` id="${o.id}"`:""} type="file"${o.multiple?" multiple":""} accept="${esc(o.accept)}"></label>`;
}
function dzAccepts(f,accept){
  const toks=String(accept||"").split(",").map(s=>s.trim().toLowerCase()).filter(Boolean);
  if(!toks.length)return true;
  const n=f.name.toLowerCase(),t=(f.type||"").toLowerCase();
  return toks.some(k=>k.startsWith(".")?n.endsWith(k):k.endsWith("/*")?t.startsWith(k.slice(0,-1)):t===k);
}
function dzShow(inp){
  const z=inp.closest(".dz"),l=z&&z.querySelector(".dz-list");if(!l)return;
  const fs=Array.from(inp.files||[]);
  l.innerHTML=fs.map(f=>`<span class="dz-file">${esc(f.name)} <i>${f.size>=1048576?(f.size/1048576).toFixed(1)+" Mo":Math.max(1,Math.round(f.size/1024))+" Ko"}</i></span>`).join("");
  z.classList.toggle("has",fs.length>0);
}
(function(){
  const hasFiles=e=>e.dataTransfer&&Array.from(e.dataTransfer.types||[]).includes("Files");
  const zone=e=>e.target&&e.target.closest?e.target.closest(".dz"):null;
  const clear=keep=>document.querySelectorAll(".dz.over").forEach(x=>{if(x!==keep)x.classList.remove("over");});
  ["dragenter","dragover"].forEach(t=>document.addEventListener(t,e=>{
    if(!hasFiles(e))return;e.preventDefault();const z=zone(e);clear(z);
    if(z){z.classList.add("over");e.dataTransfer.dropEffect="copy";}else e.dataTransfer.dropEffect="none";
  }));
  document.addEventListener("dragleave",e=>{const z=zone(e);if(z&&!z.contains(e.relatedTarget))z.classList.remove("over");});
  document.addEventListener("drop",e=>{
    if(!hasFiles(e))return;e.preventDefault();clear(null);
    const z=zone(e),inp=z&&z.querySelector("input[type=file]");if(!inp)return;
    const all=Array.from(e.dataTransfer.files),ok=all.filter(f=>dzAccepts(f,inp.accept)).slice(0,inp.multiple?20:1);
    if(!ok.length){toast("Format non accepté. Formats attendus : "+inp.accept.replace(/application\/pdf/g,"PDF").replace(/image\/jpeg/g,"JPEG").replace(/image\/png/g,"PNG").replace(/text\/csv/g,"CSV").replace(/,/g,", "));return;}
    const dt=new DataTransfer();ok.forEach(f=>dt.items.add(f));inp.files=dt.files;
    inp.dispatchEvent(new Event("change",{bubbles:true}));
  });
  document.addEventListener("change",e=>{if(e.target&&e.target.classList&&e.target.classList.contains("dz-in"))dzShow(e.target);});
})();
async function inflateRaw(u8){
  const ds=new DecompressionStream("deflate-raw"),w=ds.writable.getWriter();w.write(u8);w.close();
  const rd=ds.readable.getReader(),parts=[];let n=0;
  for(;;){const {done,value}=await rd.read();if(done)break;n+=value.length;if(n>20*1048576){rd.cancel();throw new Error("zip");}parts.push(value);}
  const out=new Uint8Array(n);let o=0;parts.forEach(p=>{out.set(p,o);o+=p.length;});return out;
}
async function unzipXlsx(buf){
  const u8=new Uint8Array(buf),dv=new DataView(buf);let e=u8.length-22;
  while(e>=0&&dv.getUint32(e,true)!==0x06054b50)e--;
  if(e<0)throw new Error("zip");
  const n=dv.getUint16(e+10,true);let p=dv.getUint32(e+16,true);const out={},dec=new TextDecoder("utf-8");
  for(let i=0;i<n;i++){
    if(dv.getUint32(p,true)!==0x02014b50)break;
    const meth=dv.getUint16(p+10,true),cs=dv.getUint32(p+20,true),nl=dv.getUint16(p+28,true),el=dv.getUint16(p+30,true),cl=dv.getUint16(p+32,true),off=dv.getUint32(p+42,true);
    const name=dec.decode(u8.subarray(p+46,p+46+nl));p+=46+nl+el+cl;
    if(!/^xl\/(sharedStrings\.xml|workbook\.xml|_rels\/workbook\.xml\.rels|worksheets\/sheet\d+\.xml)$/.test(name))continue;
    const st=off+30+dv.getUint16(off+26,true)+dv.getUint16(off+28,true),raw=u8.subarray(st,st+cs);
    out[name]=dec.decode(meth===0?raw:await inflateRaw(raw));
  }
  return out;
}
async function xlsxToRows(buf){
  const z=await unzipXlsx(buf),P=new DOMParser(),xml=t=>P.parseFromString(t,"application/xml");
  const shared=[];
  if(z["xl/sharedStrings.xml"])xml(z["xl/sharedStrings.xml"]).querySelectorAll("si").forEach(si=>{shared.push(Array.from(si.getElementsByTagName("t")).filter(t=>!t.closest("rPh")).map(t=>t.textContent).join(""));});
  let path=null,sname="";
  if(z["xl/workbook.xml"]&&z["xl/_rels/workbook.xml.rels"]){
    const sh=xml(z["xl/workbook.xml"]).getElementsByTagName("sheet")[0];
    if(sh){
      const rid=sh.getAttribute("r:id")||sh.getAttributeNS("http://schemas.openxmlformats.org/officeDocument/2006/relationships","id");sname=sh.getAttribute("name")||"";
      Array.from(xml(z["xl/_rels/workbook.xml.rels"]).getElementsByTagName("Relationship")).forEach(r=>{if(r.getAttribute("Id")===rid){const t=r.getAttribute("Target").replace(/^\/?(xl\/)?/,"");path="xl/"+t;}});
    }
  }
  if(!path||!z[path])path=Object.keys(z).filter(k=>k.startsWith("xl/worksheets/")).sort()[0];
  if(!path)throw new Error("feuille");
  const rows=[];
  xml(z[path]).querySelectorAll("sheetData > row").forEach(r=>{
    const row=[];
    r.querySelectorAll(":scope > c").forEach(c=>{
      const ref=c.getAttribute("r")||"",m=/^([A-Z]+)/.exec(ref);let ci=row.length;
      if(m){ci=0;for(const ch of m[1])ci=ci*26+ch.charCodeAt(0)-64;ci--;}
      const t=c.getAttribute("t"),v=c.querySelector(":scope > v");let val="";
      if(t==="s")val=shared[parseInt(v&&v.textContent,10)]||"";
      else if(t==="inlineStr")val=Array.from(c.getElementsByTagName("t")).map(x=>x.textContent).join("");
      else if(v)val=v.textContent;
      while(row.length<ci)row.push("");row[ci]=val;
    });
    rows.push(row);
  });
  return{rows:rows.filter(r=>r.some(x=>String(x).trim()!=="")),sheet:sname};
}
const rowsToCsv=rows=>rows.map(r=>r.map(x=>{x=String(x==null?"":x);return /[;"\r\n]/.test(x)?'"'+x.replace(/"/g,'""')+'"':x;}).join(";")).join("\n");
const catUrl=c=>"/api/catalogs/"+c.id;
async function uploadCatalog(pid,f){
  let r;
  try{r=await fetch("/api/catalogs/partner/"+pid,{method:"POST",credentials:"same-origin",headers:{"X-CSE":"1","Content-Type":"application/octet-stream","X-Filename":encodeURIComponent(f.name)},body:f});}
  catch(e){throw new Error("Connexion au serveur impossible.");}
  let x=null;try{x=await r.json();}catch(e){}
  if(!r.ok)throw new Error((x&&x.error)||"Envoi impossible ("+r.status+")");
  return x;
}
function catalogModal(p){
  const c=p.catalogue;
  openModal(`<h3 id="modal-title">Catalogue de ${esc(p.nom)}</h3>
  ${c?`<div class="contact-box" style="margin-bottom:14px;gap:8px"><div>Catalogue actuel : ${viewBtn(catUrl(c),{name:c.name,mime:"application/pdf"})} <span class="mute">(${Math.max(1,Math.round(c.size/1024))} Ko)</span></div><div><button class="btn ghost small danger" data-act="cat-del" data-id="${p.id}">Retirer le catalogue</button></div></div>`:'<p class="mute" style="margin-bottom:14px">Aucun catalogue pour ce prestataire.</p>'}
  ${dzHtml({id:"cat-file",accept:"application/pdf,.pdf",title:"Glissez le catalogue PDF ici",hint:"PDF, 5 Mo maximum. Les salariés pourront le consulter sur le site."})}
  <div class="error" id="cat-err" role="alert" hidden></div><div class="row-actions"><button class="btn ghost" data-close>Fermer</button></div>`);
  $("cat-file").addEventListener("change",async e=>{
    const f=e.target.files&&e.target.files[0],er=$("cat-err");if(!f)return;er.hidden=true;
    const msg=!/\.pdf$/i.test(f.name)?"Le catalogue doit être un fichier PDF.":f.size>MAXF?"Fichier trop lourd (5 Mo maximum).":f.size===0?"Le fichier est vide.":"";
    if(msg){er.textContent=msg;er.hidden=false;e.target.value="";dzShow(e.target);return;}
    try{await uploadCatalog(p.id,f);await reload();renderChrome();render();closeModal();toast("Catalogue enregistré");}
    catch(x){er.textContent=x.message;er.hidden=false;}
  });
}
document.addEventListener("change",async e=>{
  const inp=e.target,z=inp&&inp.closest?inp.closest('.dz[data-dz="d-up"]'):null;if(!z)return;
  const k=z.dataset.k,fs=Array.from(inp.files||[]);inp.value="";dzShow(inp);if(!fs.length)return;
  const have=((cur.droits&&cur.droits.docs)||[]).filter(x=>x.kind===k).length;
  if(have+fs.length>4){toast("Maximum 4 fichiers par justificatif.");return;}
  const err=checkFiles(fs,0);if(err){toast(err);return;}
  z.classList.add("busy");let ok=0;
  try{for(const f of fs){await uploadDroits(k,f);ok++;}}catch(x){toast(x.message);}
  if(ok){try{await reload();}catch(x){}renderChrome();render();toast(ok>1?ok+" justificatifs envoyés":"Justificatif envoyé");}else z.classList.remove("busy");
});

/* ================= Import CSV (articles et catalogue prestataires) ================= */
const norm=s=>String(s==null?"":s).normalize("NFD").replace(/[\u0300-\u036f]/g,"").toLowerCase().replace(/[^a-z0-9]/g,"");
const COLS={partner:["prestataire","partenaire","fournisseur"],cat:["categorie"],desc:["description"],avantage:["avantage","avantagecse"],conditions:["conditions","modalites"],contact:["contact","lien","site"],
  nom:["article","nomdelarticle","nomarticle","produit","libelle","designation"],pup:["prixpublic","prixunitairepublic","prixpublicttc"],pu:["prixcse","prixunitairecse","tarifcse"],stock:["disponibilite","stock","etatdustock"]};
const mapStock=v=>{const n=norm(v);return n.includes("rupture")?"rupture":(n.includes("indispo")?"indispo":"ok");};
const IMPORT_MODEL="Prestataire;Catégorie;Article;Prix public;Prix CSE\nUGC;Billetterie;Place de cinéma (e-billet);13,00;8,00\nJeff de Bruges;Gastronomie;Ballotin de chocolats (500g);34,00;22,00";
function parseCsv(text){
  text=text.replace(/^\uFEFF/,"");
  const first=text.split(/\r?\n/)[0]||"",cnt=c=>first.split(c).length-1;
  const d=(cnt(";")>=cnt(",")&&cnt(";")>=cnt("\t"))?";":(cnt("\t")>cnt(",")?"\t":",");
  const rows=[];let row=[],f="",q=false;
  for(let i=0;i<text.length;i++){
    const c=text[i];
    if(q){if(c==='"'){if(text[i+1]==='"'){f+='"';i++;}else q=false;}else f+=c;}
    else if(c==='"')q=true;
    else if(c===d){row.push(f);f="";}
    else if(c==="\n"||c==="\r"){if(c==="\r"&&text[i+1]==="\n")i++;row.push(f);rows.push(row);row=[];f="";}
    else f+=c;
  }
  if(f!==""||row.length){row.push(f);rows.push(row);}
  return rows.filter(r=>r.some(x=>x.trim()!==""));
}
const toNum=s=>parseFloat(String(s).replace(/[€\s]/g,"").replace(",","."));
function analyzeImport(text,defPid){
  const rows=parseCsv(text);
  if(rows.length<2)return{err:"Le fichier doit contenir une ligne d’en-têtes et au moins une ligne de données."};
  const heads=rows[0].map(norm),idx={};
  Object.keys(COLS).forEach(k=>{idx[k]=heads.findIndex(h=>COLS[k].includes(h));});
  if(idx.nom<0&&idx.partner<0)return{err:"Colonnes introuvables. Utilisez au moins « Prestataire » ou « Article » (voir le modèle)."};
  if(idx.nom>=0&&(idx.pup<0||idx.pu<0))return{err:"Pour importer des articles, ajoutez les colonnes « Prix public » et « Prix CSE »."};
  const defP=byId(db.partners,defPid);
  const np={},up={},ni={},ui2={},skipped=[],out=[];let unchanged=0;
  for(let i=1;i<rows.length;i++){
    const r=rows[i],n=i+1,get=k=>idx[k]>=0?String(r[idx[k]]||"").trim():"";
    let pname=get("partner")||(defP?defP.nom:"");
    if(!pname){skipped.push(`Ligne ${n} : prestataire manquant`);continue;}
    const pkey=pname.toLowerCase(),ex=db.partners.find(p=>p.nom.toLowerCase()===pkey);
    const cat=CATS.find(c=>norm(c)===norm(get("cat")));
    const fields={};["desc","avantage","conditions","contact"].forEach(k=>{if(get(k))fields[k]=get(k);});
    if(cat)fields.cat=cat;
    if(ex){if(Object.keys(fields).length)up[ex.id]=Object.assign(up[ex.id]||{},fields);}
    else np[pkey]=Object.assign(np[pkey]||{nom:pname,cat:"Services",desc:"",avantage:"",conditions:"",contact:""},fields);
    const nom=get("nom"),stk=get("stock")?mapStock(get("stock")):null;
    const rowOut={partner:pname,cat:cat||null,desc:get("desc"),avantage:get("avantage"),conditions:get("conditions"),contact:get("contact")};
    if(nom){
      const pup=toNum(get("pup")),pu=toNum(get("pu"));
      if(Number.isNaN(pup)||Number.isNaN(pu)||pup<0||pu<0){skipped.push(`Ligne ${n} : prix invalide pour « ${nom} »`);continue;}
      if(pu>pup){skipped.push(`Ligne ${n} : prix CSE supérieur au prix public pour « ${nom} »`);continue;}
      Object.assign(rowOut,{nom,pup,pu,stock:stk});
      const tgt=ex&&db.items.find(it=>it.partnerId===ex.id&&it.nom.toLowerCase()===nom.toLowerCase());
      if(tgt){if(tgt.pup===pup&&tgt.pu===pu&&(!stk||stk===stockOf(tgt))){unchanged++;delete ui2[tgt.id];}else ui2[tgt.id]={item:tgt,pup,pu,stock:stk};}
      else ni[pkey+"|"+nom.toLowerCase()]={pkey,nom,pup,pu,stock:stk||"ok"};
    }
    out.push(rowOut);
  }
  return{rows:out,newPartners:Object.values(np),updPartners:Object.keys(up).map(id=>({id,f:up[id]})),newItems:Object.values(ni),updItems:Object.values(ui2),unchanged,skipped};
}
async function applyImport(r){
  const res=await api("POST","/api/import",{rows:r.rows});
  await reload();return res;
}
let impRes=null;
function impPreview(){
  const text=$("imp-text").value,go=$("imp-go"),box=$("imp-prev");
  impRes=null;go.disabled=true;
  if(!text.trim()){box.innerHTML="";return;}
  const r=analyzeImport(text,$("imp-def").value);
  if(r.err){box.innerHTML=`<div class="error">${esc(r.err)}</div>`;return;}
  impRes=r;
  const n=r.newItems.length+r.updItems.length+r.newPartners.length+r.updPartners.length;
  box.innerHTML=`<div class="contact-box" style="margin-bottom:12px;gap:4px"><div>Prestataires : <b class="num">${r.newPartners.length}</b> nouveaux · <b class="num">${r.updPartners.length}</b> mis à jour</div>
    <div>Articles : <b class="num">${r.newItems.length}</b> nouveaux · <b class="num">${r.updItems.length}</b> mis à jour · <b class="num">${r.unchanged}</b> inchangés</div></div>`+
    (r.skipped.length?`<div class="error">${r.skipped.length} ligne(s) ignorée(s) :<br>${r.skipped.slice(0,6).map(esc).join("<br>")}${r.skipped.length>6?"<br>…":""}</div>`:"")+
    (n===0?'<p class="mute" style="margin-bottom:12px">Rien à importer : tout est déjà à jour.</p>':"");
  go.disabled=n===0;
}
async function readCsvFile(f){
  const buf=await f.arrayBuffer();let t=new TextDecoder("utf-8").decode(buf);
  if(t.includes(String.fromCharCode(65533)))t=new TextDecoder("windows-1252").decode(buf);
  return t;
}
let impPdf=null;
function impMode(){
  const go=$("imp-go");
  if(impPdf){const pid=$("imp-def").value;go.textContent="Rattacher le catalogue";go.disabled=!pid;
    $("imp-prev").innerHTML=`<div class="contact-box" style="margin-bottom:12px;gap:4px"><div>Catalogue PDF : <b>${esc(impPdf.name)}</b></div><div class="mute" style="font-size:13px">${pid?"Il sera consultable par les salariés sur la page de ce prestataire.":"Choisissez le prestataire auquel rattacher ce catalogue."}</div></div>`;return true;}
  go.textContent="Importer";return false;
}
function importModal(){
  impPdf=null;
  openModal(`<h3 id="modal-title">Importer un catalogue</h3>
  <p class="mute" style="font-size:13px;margin-bottom:14px">Déposez un fichier <b>CSV</b> ou <b>Excel (.xlsx)</b> pour ajouter ou mettre à jour des prestataires et des articles, ou un <b>PDF</b> pour joindre le catalogue à un prestataire. Colonnes reconnues : Prestataire, Catégorie, Description, Avantage, Conditions, Contact, Article, Prix public, Prix CSE, Disponibilité (disponible, indisponible, rupture).</p>
  ${dzHtml({id:"imp-file",accept:".csv,.xlsx,.txt,.pdf,text/csv,text/plain,application/pdf,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",title:"Glissez votre catalogue ici",hint:"CSV, Excel (.xlsx) ou PDF · 2 Mo maximum"})}
  <div class="field"><label for="imp-text">Ou collez le contenu CSV</label><textarea id="imp-text" rows="4" placeholder="Prestataire;Article;Prix public;Prix CSE"></textarea></div>
  <div class="field"><label for="imp-def">Prestataire par défaut</label><select id="imp-def"><option value="">Aucun</option>${db.partners.map(p=>`<option value="${p.id}">${esc(p.nom)}</option>`).join("")}</select><small class="hint">Utilisé pour les lignes sans colonne « Prestataire » et pour rattacher un catalogue PDF.</small></div>
  <div id="imp-prev"></div>
  <div class="row-actions"><button class="btn red" id="imp-go" type="button" disabled>Importer</button><button class="btn ghost" type="button" id="imp-model">Insérer un modèle</button><button class="btn ghost" type="button" data-close>Annuler</button></div>`);
  const fail=m=>{$("imp-prev").innerHTML=`<div class="error">${esc(m)}</div>`;$("imp-go").disabled=true;};
  $("imp-file").addEventListener("change",async e=>{
    const f=e.target.files&&e.target.files[0];if(!f)return;
    impPdf=null;impRes=null;
    try{
      if(f.size>2*1048576&&!/\.pdf$/i.test(f.name))return fail("Fichier trop lourd (2 Mo maximum).");
      if(/\.pdf$/i.test(f.name)||f.type==="application/pdf"){
        if(f.size>MAXF)return fail("Catalogue trop lourd (5 Mo maximum).");
        impPdf=f;$("imp-text").value="";const d=$("imp-def");if(!d.value){const m=db.partners.find(p=>norm(f.name).includes(norm(p.nom))&&norm(p.nom).length>2);if(m)d.value=m.id;}
        impMode();return;
      }
      if(/\.xlsx$/i.test(f.name)){
        let r;try{r=await xlsxToRows(await f.arrayBuffer());}catch(x){return fail("Lecture du classeur impossible. Enregistrez-le au format .xlsx standard ou en CSV.");}
        if(!r.rows.length)return fail("La première feuille du classeur est vide.");
        $("imp-text").value=rowsToCsv(r.rows);impPreview();return;
      }
      if(/\.xls$/i.test(f.name))return fail("Le format .xls (ancien Excel) n’est pas pris en charge : enregistrez le classeur au format .xlsx ou CSV.");
      $("imp-text").value=await readCsvFile(f);impPreview();
    }catch(x){fail("Lecture du fichier impossible. Collez son contenu ci-dessous.");}
  });
  $("imp-text").addEventListener("input",()=>{impPdf=null;impPreview();});
  $("imp-def").addEventListener("change",()=>{if(!impMode())impPreview();});
  $("imp-model").addEventListener("click",()=>{impPdf=null;$("imp-text").value=IMPORT_MODEL;impPreview();});
  $("imp-go").addEventListener("click",async()=>{
    const go=$("imp-go");
    if(impPdf){
      const pid=$("imp-def").value;if(!pid)return;go.disabled=true;
      try{await uploadCatalog(pid,impPdf);await reload();closeModal();renderChrome();render();toast("Catalogue PDF rattaché au prestataire");}
      catch(e){go.disabled=false;$("imp-prev").insertAdjacentHTML("beforeend",`<div class="error">${esc(e.message)}</div>`);}
      return;
    }
    if(!impRes)return;const r=impRes;go.disabled=true;
    try{const s=await applyImport(r);closeModal();renderChrome();render();
      toast(`Import terminé : ${s.newItems} article(s) ajouté(s), ${s.updItems} mis à jour`+(s.skipped?`, ${s.skipped} ligne(s) ignorée(s)`:""));}
    catch(e){go.disabled=false;$("imp-prev").insertAdjacentHTML("beforeend",`<div class="error">${esc(e.message)}</div>`);}
  });
}
/* ================= Export des commandes (CSV et PDF) ================= */
let dlApi=null;
function adminOrders(){
  const q=ui.oq.toLowerCase();
  return db.orders.filter(o=>(!ui.ost||o.statut===ui.ost)&&(!q||(o.ref+" "+userName(o.userId)+" "+o.lines.map(l=>l.nom+" "+(l.partner||"")).join(" ")).toLowerCase().includes(q))).sort((a,b)=>b.ref.localeCompare(a.ref));
}
const num2=n=>(Math.round(n*100)/100).toFixed(2).replace(".",",");
const eurTxt=n=>{const s=(Math.round(Math.abs(n)*100)/100).toFixed(2),p=s.split(".");return (n<0?"-":"")+p[0].replace(/\B(?=(\d{3})+(?!\d))/g," ")+","+p[1]+" €";};
const orderDate=o=>o.date?fmtStamp(o.date):"Import tableur";
const orderWho=o=>{const u=byId(db.users,o.userId);return u?u.nom:"Salarié supprimé";};
function ordersCsv(list){
  const q=v=>'"'+String(v).replace(/"/g,'""')+'"';
  const head=["Référence","Date","Statut","Nom du salarié","Matricule","Prestataire","Article","Quantité souhaitée","Prix unitaire CSE (€)","Total CSE (€)","Prix unitaire public (€)","Subvention CSE (€)"];
  const rows=[];let tq=0,tc=0,ts=0;
  list.forEach(o=>{const u=byId(db.users,o.userId)||{};o.lines.forEach(l=>{
    const tot=l.pu*l.qte,sub=(l.pup-l.pu)*l.qte;tq+=l.qte;tc+=tot;ts+=sub;
    rows.push([o.ref,orderDate(o),STATUS[o.statut]||o.statut,orderWho(o),u.mat||"",l.partner||"",l.nom,l.qte,num2(l.pu),num2(tot),num2(l.pup),num2(sub)]);});});
  rows.push(["TOTAL","","","","","","",tq,"",num2(tc),"",num2(ts)]);
  return "﻿"+[head].concat(rows).map(r=>r.map(q).join(";")).join("\r\n");
}
/* --- PDF minimal sans bibliothèque (Helvetica, A4 paysage) --- */
const HW=[278,278,355,556,556,889,667,191,333,333,389,584,278,333,278,278,556,556,556,556,556,556,556,556,556,556,278,278,584,584,584,556,1015,667,667,722,722,667,611,778,722,278,500,667,556,833,722,778,667,778,722,667,611,722,667,944,667,667,611,278,278,278,469,556,333,556,556,500,556,556,278,556,556,222,222,500,222,833,556,556,556,556,333,500,278,556,500,722,500,500,500,334,260,334,584];
function cw(ch,bold){
  let c=ch.charCodeAt(0);
  if(c<32||c>126){const b=ch.normalize("NFD").charCodeAt(0);c=(b>=32&&b<=126)?b:-1;}
  return (c<0?556:HW[c-32])*(bold?1.06:1);
}
const tw=(s,size,bold)=>{let w=0;for(const ch of s)w+=cw(ch,bold);return w*size/1000;};
const WINANSI={"€":0x80,"…":0x85,"‘":0x91,"’":0x92,"“":0x93,"”":0x94,"–":0x96,"—":0x97};
function pdfByte(ch){
  const c=ch.charCodeAt(0);
  if(c>=32&&c<=126)return c;
  if(c>=160&&c<=255)return c;
  if(c===0x202f||c===0x2009)return 32;
  return WINANSI[ch]!==undefined?WINANSI[ch]:63;
}
function wrapText(s,size,maxW,bold){
  const words=String(s).split(/\s+/).filter(Boolean),lines=[];let cur="";
  for(const w of words){const t=cur?cur+" "+w:w;if(!cur||tw(t,size,bold)<=maxW)cur=t;else{lines.push(cur);cur=w;}}
  if(cur)lines.push(cur);
  if(!lines.length)lines.push("");
  const out=[];
  lines.forEach(l=>{if(tw(l,size,bold)<=maxW){out.push(l);return;}let c="";for(const ch of l){if(tw(c+ch,size,bold)>maxW){out.push(c);c=ch;}else c+=ch;}if(c)out.push(c);});
  return out;
}
class Pdf{
  constructor(w,h){this.w=w;this.h=h;this.pages=[];this.cur=null;this.title="Document";this.newPage();}
  newPage(){this.cur=[];this.pages.push(this.cur);}
  hex(s){let o="";for(const ch of String(s))o+=pdfByte(ch).toString(16).padStart(2,"0");return o;}
  text(x,y,s,size,o){
    o=o||{};if(s===""||s==null)return;
    const bold=!!o.bold,w=tw(String(s),size,bold),c=o.color||[0,0,0];
    if(o.align==="right")x-=w;else if(o.align==="center")x-=w/2;
    this.cur.push(c.join(" ")+" rg BT /"+(bold?"F2":"F1")+" "+size+" Tf "+x.toFixed(2)+" "+y.toFixed(2)+" Td <"+this.hex(s)+"> Tj ET");
  }
  line(x1,y1,x2,y2,wd,c){this.cur.push((c||[0.8,0.8,0.8]).join(" ")+" RG "+(wd||0.5)+" w "+x1.toFixed(2)+" "+y1.toFixed(2)+" m "+x2.toFixed(2)+" "+y2.toFixed(2)+" l S");}
  rect(x,y,w,h,c){this.cur.push(c.join(" ")+" rg "+x.toFixed(2)+" "+y.toFixed(2)+" "+w.toFixed(2)+" "+h.toFixed(2)+" re f");}
  build(){
    const n=this.pages.length,objs=[];
    objs[1]="<< /Type /Catalog /Pages 2 0 R >>";
    objs[2]="<< /Type /Pages /Kids ["+this.pages.map((_,i)=>(6+2*i)+" 0 R").join(" ")+"] /Count "+n+" >>";
    objs[3]="<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>";
    objs[4]="<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>";
    this.pages.forEach((p,i)=>{
      const st=p.join("\n");
      objs[5+2*i]="<< /Length "+st.length+" >>\nstream\n"+st+"\nendstream";
      objs[6+2*i]="<< /Type /Page /Parent 2 0 R /MediaBox [0 0 "+this.w+" "+this.h+"] /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents "+(5+2*i)+" 0 R >>";
    });
    let out="%PDF-1.4\n";const offs=[];
    for(let i=1;i<objs.length;i++){offs[i]=out.length;out+=i+" 0 obj\n"+objs[i]+"\nendobj\n";}
    const xr=out.length;
    out+="xref\n0 "+objs.length+"\n0000000000 65535 f \n";
    for(let i=1;i<objs.length;i++)out+=String(offs[i]).padStart(10,"0")+" 00000 n \n";
    out+="trailer\n<< /Size "+objs.length+" /Root 1 0 R /Info << /Title <"+this.hex(this.title)+"> >> >>\nstartxref\n"+xr+"\n%%EOF\n";
    const u=new Uint8Array(out.length);for(let i=0;i<out.length;i++)u[i]=out.charCodeAt(i)&255;
    return new Blob([u],{type:"application/pdf"});
  }
}
function ordersPdf(list){
  const W=842,H=595,M=36,BOT=46,R=W-M,LH=11;
  const RED=[0.784,0.063,0.18],GRAY=[0.93,0.93,0.93],PINK=[0.99,0.9,0.91],INK=[0.08,0.08,0.08],MUTE=[0.4,0.4,0.4];
  const X={art:M+10,prov:M+320,qte:M+540,pu:M+620,tot:M+700,sub:R-6};
  const stamp=new Date().toLocaleString("fr-FR",{dateStyle:"short",timeStyle:"short"});
  const pdf=new Pdf(W,H);pdf.title="Commandes du CSE";
  let tq=0,tc=0,ts=0;
  list.forEach(o=>o.lines.forEach(l=>{tq+=l.qte;tc+=l.pu*l.qte;ts+=(l.pup-l.pu)*l.qte;}));
  const filt=[ui.ost?"statut : "+STATUS[ui.ost]:"",ui.oq?"recherche : « "+ui.oq+" »":""].filter(Boolean).join(" · ");
  let y=H-M;
  const colHead=()=>{
    pdf.rect(M,y-16,W-2*M,16,GRAY);const t=y-11.5,o={bold:1,color:INK};
    pdf.text(X.art,t,"Article",8,o);pdf.text(X.prov,t,"Prestataire",8,o);
    pdf.text(X.qte,t,"Qté souhaitée",8,Object.assign({align:"right"},o));pdf.text(X.pu,t,"Prix unitaire CSE",8,Object.assign({align:"right"},o));
    pdf.text(X.tot,t,"Total CSE",8,Object.assign({align:"right"},o));pdf.text(X.sub,t,"Subvention",8,Object.assign({align:"right"},o));
    y-=22;
  };
  const startPage=first=>{
    if(!first){pdf.newPage();y=H-M;}
    else{
      pdf.text(M,y-14,"Commandes du CSE",18,{bold:1,color:RED});
      pdf.text(R,y-14,"Exporté le "+stamp,9,{align:"right",color:MUTE});
      y-=26;
      if(filt){pdf.text(M,y-2,"Filtres : "+filt,9,{color:MUTE});y-=14;}
      pdf.text(M,y-2,list.length+" commande"+(list.length>1?"s":"")+"  ·  Quantité totale : "+tq+"  ·  Total CSE : "+eurTxt(tc)+"  ·  Subvention CSE : "+eurTxt(ts),10,{bold:1,color:INK});
      y-=22;
    }
    colHead();
  };
  startPage(true);
  const cap=H-2*M-60;
  list.forEach(o=>{
    const u=byId(db.users,o.userId)||{},t=totals(o.lines);
    const rows=o.lines.map(l=>({l,art:wrapText(l.nom,9,X.prov-X.art-10,false),prov:wrapText(l.partner||"",9,X.qte-X.prov-60,false)}));
    const hs=rows.map(r=>Math.max(r.art.length,r.prov.length)*LH+5);
    const need=20+hs.reduce((a,b)=>a+b,0);
    const head=cont=>{
      pdf.rect(M,y-16,W-2*M,16,PINK);
      pdf.text(M+4,y-11.5,o.ref+"   "+orderWho(o)+(u.mat?" ("+u.mat+")":"")+"   "+orderDate(o)+"   "+(STATUS[o.statut]||o.statut)+(cont?"   (suite)":""),9,{bold:1,color:INK});
      pdf.text(R-6,y-11.5,"Total commande : "+eurTxt(t.cse),9,{bold:1,align:"right",color:RED});
      y-=20;
    };
    if(y-(20+hs[0])<BOT||(need<=cap&&y-need<BOT))startPage(false);
    head(false);
    rows.forEach((r,i)=>{
      if(y-hs[i]<BOT){startPage(false);head(true);}
      const l=r.l,top=y-9;
      r.art.forEach((s,k)=>pdf.text(X.art,top-k*LH,s,9,{color:INK}));
      r.prov.forEach((s,k)=>pdf.text(X.prov,top-k*LH,s,9,{color:MUTE}));
      pdf.text(X.qte,top,String(l.qte),9,{align:"right",color:INK});
      pdf.text(X.pu,top,eurTxt(l.pu),9,{align:"right",color:INK});
      pdf.text(X.tot,top,eurTxt(l.pu*l.qte),9,{align:"right",bold:1,color:INK});
      pdf.text(X.sub,top,eurTxt((l.pup-l.pu)*l.qte),9,{align:"right",color:INK});
      y-=hs[i];pdf.line(M+4,y+2,R-4,y+2,0.4);
    });
    y-=6;
  });
  if(y-26<BOT)startPage(false);
  pdf.rect(M,y-18,W-2*M,18,RED);
  const w={bold:1,color:[1,1,1]};
  pdf.text(M+10,y-12.5,"TOTAL",9,w);
  pdf.text(X.qte,y-12.5,String(tq),9,Object.assign({align:"right"},w));
  pdf.text(X.tot,y-12.5,eurTxt(tc),9,Object.assign({align:"right"},w));
  pdf.text(X.sub,y-12.5,eurTxt(ts),9,Object.assign({align:"right"},w));
  pdf.pages.forEach((p,i)=>{pdf.cur=p;pdf.text(M,24,"Commandes du CSE · exporté le "+stamp,8,{color:MUTE});pdf.text(R,24,"Page "+(i+1)+" / "+pdf.pages.length,8,{align:"right",color:MUTE});});
  return pdf.build();
}
async function saveFile(data,filename){
  if(dlApi){
    try{await dlApi.save({filename,data});toast("Fichier enregistré : "+filename);}
    catch(e){if(!e||e.code!=="declined")toast("Enregistrement impossible : "+((e&&e.message)||"refusé"));}
    return;
  }
  const blob=data instanceof Blob?data:new Blob([data],{type:"text/csv;charset=utf-8"});
  const url=URL.createObjectURL(blob),a=document.createElement("a");
  a.href=url;a.download=filename;document.body.appendChild(a);a.click();
  setTimeout(()=>{URL.revokeObjectURL(url);a.remove();},1500);
}
const exportName=ext=>"commandes-cse-"+todayStr()+"."+ext;

/* ================= Bon de commande et facture (PDF) ================= */
const DOC_OK=o=>o&&o.statut!=="pending"&&o.statut!=="cancelled";
function orderDocPdf(o,kind){
  const W=595,H=842,M=44,R=W-M,RED=[0.776,0.051,0.247],INK=[0.016,0.012,0.039],MUTE=[0.4,0.4,0.4],GRAY=[0.96,0.94,0.95];
  const fac=kind==="facture",u=byId(db.users,o.userId)||{},s=db.site||{};
  const pdf=new Pdf(W,H),num=(fac?"FAC-":"BC-")+o.ref,b={bold:1};
  pdf.title=(fac?"Facture ":"Bon de commande ")+o.ref;
  const t=totals(o.lines);
  pdf.rect(0,H-14,W,14,RED);
  pdf.text(M,H-52,s.nom||"CSE",16,{bold:1,color:INK});
  [s.adresse,s.email,s.tel].filter(Boolean).forEach((x,i)=>pdf.text(M,H-70-i*12,x,9,{color:MUTE}));
  pdf.text(R,H-52,fac?"FACTURE":"BON DE COMMANDE",18,{bold:1,color:RED,align:"right"});
  pdf.text(R,H-70,"N° "+num,10,{bold:1,align:"right",color:INK});
  pdf.text(R,H-83,"Commande du "+(o.date?fmtStamp(o.date):"—"),9,{align:"right",color:MUTE});
  if(fac&&o.paid)pdf.text(R,H-95,"Payée le "+fmtStamp(o.paid),9,{align:"right",color:MUTE});
  let y=H-132;
  pdf.rect(M,y-62,R-M,70,GRAY);
  pdf.text(M+12,y-8,"SALARIÉ",8,{bold:1,color:RED});
  pdf.text(M+12,y-24,u.nom||"Salarié",12,{bold:1,color:INK});
  pdf.text(M+12,y-39,[u.mat?"Matricule "+u.mat:"",u.email||""].filter(Boolean).join("  ·  "),9,{color:MUTE});
  pdf.text(M+12,y-53,"Référence de commande : "+o.ref,9,{color:MUTE});
  if(fac&&o.paid){
    const bx=R-120,by=y-52;
    [[bx,by,bx+104,by],[bx,by+40,bx+104,by+40],[bx,by,bx,by+40],[bx+104,by,bx+104,by+40]].forEach(l=>pdf.line(l[0],l[1],l[2],l[3],2.2,RED));
    pdf.text(bx+52,by+13,"PAYÉE",20,{bold:1,color:RED,align:"center"});
  }
  y-=92;
  const X={art:M+8,qte:R-190,pu:R-110,tot:R-8};
  const head=()=>{pdf.rect(M,y-18,R-M,22,INK);
    pdf.text(X.art,y-11,"Article",9,{bold:1,color:[1,1,1]});pdf.text(X.qte,y-11,"Qté",9,{bold:1,color:[1,1,1],align:"right"});
    pdf.text(X.pu,y-11,"Prix CSE",9,{bold:1,color:[1,1,1],align:"right"});pdf.text(X.tot,y-11,"Total CSE",9,{bold:1,color:[1,1,1],align:"right"});y-=22;};
  head();
  o.lines.forEach(l=>{
    const nm=wrapText(l.nom,10,X.qte-X.art-50,true),h=Math.max(30,nm.length*12+16);
    if(y-h<150){pdf.newPage();y=H-60;head();}
    nm.forEach((x,i)=>pdf.text(X.art,y-14-i*12,x,10,{bold:1,color:INK}));
    pdf.text(X.art,y-14-nm.length*12+1,l.partner||"",8.5,{color:MUTE});
    pdf.text(X.qte,y-14,String(l.qte),10,{align:"right",color:INK});
    pdf.text(X.pu,y-14,eurTxt(l.pu),10,{align:"right",color:INK});
    pdf.text(X.tot,y-14,eurTxt(l.pu*l.qte),10,{align:"right",color:INK,bold:1});
    y-=h;pdf.line(M,y,R,y,0.5,[0.85,0.85,0.85]);
  });
  if(y<170){pdf.newPage();y=H-60;}
  y-=22;
  const row=(lab,val,o2)=>{o2=o2||{};pdf.text(R-190,y,lab,o2.big?12:10,{bold:o2.big,color:o2.color||INK});pdf.text(R-8,y,val,o2.big?12:10,{bold:o2.big,align:"right",color:o2.color||INK});y-=o2.big?20:16;};
  row("Prix public",eurTxt(t.pub),{color:MUTE});
  row("Économie CSE","- "+eurTxt(t.sub),{color:RED});
  pdf.line(R-190,y+8,R,y+8,1,INK);y-=4;
  row(fac?"Total payé":"Total à payer",eurTxt(t.cse),{big:1});
  y-=14;
  const note=fac
    ?["Facture acquittée : règlement reçu"+(o.paid?" le "+fmtStamp(o.paid):"")+". Merci.","Document établi par le CSE pour les achats groupés réservés aux salariés. Il ne vaut pas facture du prestataire."]
    :["Bon de commande validé par le CSE. Le règlement s’effectue auprès du CSE ; une facture portant la mention « PAYÉE » vous sera remise dès réception du paiement.","Retrait au local du CSE, aux horaires de permanence"+(s.permanence&&s.permanence!=="À définir"?" ("+s.permanence+")":"")+"."];
  note.forEach(n=>wrapText(n,9,R-M,false).forEach(x=>{pdf.text(M,y,x,9,{color:MUTE});y-=12;}));
  pdf.pages.forEach((p,i)=>{pdf.cur=p;pdf.line(M,40,R,40,0.5,[0.85,0.85,0.85]);pdf.text(M,28,(s.nom||"CSE")+" · "+num,8,{color:MUTE});pdf.text(R,28,"Page "+(i+1)+" / "+pdf.pages.length,8,{align:"right",color:MUTE});});
  return pdf.build();
}
const payCell=o=>o.paid?`<span class="pill ok">Payée · remise</span>`:(DOC_OK(o)?`<button class="btn small" data-act="pay" data-id="${o.id}">Marquer payée</button>`:`<span class="mute">—</span>`);
let docCur=null;
function showOrderDoc(id,kind){
  const o=byId(db.orders,id);
  if(!o||!DOC_OK(o)||(o.userId!==cur.id&&cur.role!=="admin")||(kind==="facture"&&!o.paid)){toast("Document indisponible");return;}
  if(docCur&&docCur.url)URL.revokeObjectURL(docCur.url);
  const blob=orderDocPdf(o,kind),name=(kind==="facture"?"facture-":"bon-de-commande-")+o.ref+".pdf";
  docCur={blob,name,url:URL.createObjectURL(blob)};
  const inline=navigator.pdfViewerEnabled!==false&&!/iPhone|iPad|iPod|Android/i.test(navigator.userAgent||"");
  openModal(`<h3 id="modal-title">${kind==="facture"?"Facture":"Bon de commande"} ${esc(o.ref)}</h3>${inline?`<iframe class="viewer" src="${esc(docCur.url)}" title="${esc(name)}"></iframe>`:`<div class="empty" style="padding:22px">L’aperçu n’est pas disponible sur cet appareil : ouvrez le PDF ou téléchargez-le, puis imprimez-le depuis votre lecteur PDF.</div>`}
  <div class="row-actions"><button class="btn red" id="doc-print">Imprimer</button><button class="btn ghost" id="doc-dl">Télécharger le PDF</button><a class="btn ghost" href="${esc(docCur.url)}" target="_blank" rel="noopener">Ouvrir dans un nouvel onglet</a><button class="btn ghost" data-close>Fermer</button></div>`);
  const mp=document.getElementById("doc-print"),md=document.getElementById("doc-dl");
  if(mp)mp.onclick=printOrderDoc;
  if(md)md.onclick=()=>{if(docCur)saveFile(docCur.blob,docCur.name);};
}
function printOrderDoc(){
  if(!docCur)return;
  const f=document.querySelector("iframe.viewer");
  try{if(!f)throw 0;f.contentWindow.focus();f.contentWindow.print();}catch(e){if(!window.open(docCur.url,"_blank")){saveFile(docCur.blob,docCur.name);toast("PDF téléchargé : ouvrez-le pour l’imprimer");}}
}
const docBtns=o=>!DOC_OK(o)?(o.statut==="pending"?'<span class="mute" style="font-size:13px">Bon de commande disponible après validation</span>':""):
  `<button class="btn small" data-act="doc-view" data-id="${o.id}" data-k="bon">Bon de commande (PDF)</button>`+(o.paid?` <button class="btn red small" data-act="doc-view" data-id="${o.id}" data-k="facture">Facture · PAYÉE</button>`:` <span class="pill">Paiement en attente</span>`);

/* ================= Article en rupture dans une commande ================= */
const lineOut=l=>{const i=byId(db.items,l.itemId);return !!i&&(i.actif===false||stockOf(i)!=="ok");};
const orderOut=o=>(o.statut==="pending"||o.statut==="validated")?o.lines.filter(lineOut):[];
const outWhy=l=>{const i=byId(db.items,l.itemId);return i.actif===false?"retiré de la boutique":STOCK[stockOf(i)].toLowerCase();};
function bannerRupture(){
  if(isAdmin())return "";
  const os=db.orders.filter(o=>o.userId===cur.id&&orderOut(o).length);
  if(!os.length)return "";
  const names=[...new Set(os.flatMap(o=>orderOut(o).map(l=>l.nom)))];
  return `<div class="alert-rup" role="alert"><b>Attention : ${names.length>1?"des articles de vos commandes ne sont plus disponibles":"un article de votre commande n’est plus disponible"}.</b> ${esc(names.join(", "))}. <a href="#commandes">Modifier ou annuler ma commande</a></div>`;
}
function rupBlock(o){
  const u=orderOut(o);
  if(!u.length)return "";
  return `<div class="alert-rup" role="alert"><b>${u.length>1?"Articles indisponibles":"Article indisponible"} :</b> ${u.map(l=>esc(l.nom)+" ("+outWhy(l)+")").join(", ")}.<br>
  ${o.paid?"Cette commande est déjà payée : contactez le CSE pour la modifier ou obtenir un remboursement.":"Retirez-le de votre commande ou annulez-la."}
  ${o.paid?"":`<div class="rup-act"><button class="btn red small" data-act="drop-un" data-id="${o.id}">Retirer ${u.length>1?"ces articles":"cet article"} de la commande</button><button class="btn ghost small" data-act="cancel" data-id="${o.id}">Annuler la commande</button></div>`}</div>`;
}

/* ================= Actions ================= */
function addToCart(id,n){const c=cart.find(x=>x.itemId===id);if(c)c.qte+=n;else cart.push({itemId:id,qte:n});saveCart();}
let attachRid=null,forced=false;
function showTemp(r){
  openModal(`<h3 id="modal-title">Mot de passe provisoire</h3><p style="margin-bottom:12px">Communiquez ce mot de passe à <b>${esc(r.nom)}</b> (${esc(r.email)}). Il devra en choisir un nouveau à sa prochaine connexion.</p><p style="font-size:26px;letter-spacing:.06em;margin:14px 0"><code>${esc(r.temp)}</code></p><p class="mute" style="font-size:13px;margin-bottom:16px">Il ne sera plus affiché après la fermeture de cette fenêtre.</p><div class="row-actions"><button class="btn red" data-copy="${esc(r.temp)}">Copier</button><button class="btn ghost" data-close>Fermer</button></div>`);
}
function forcePassword(){
  forced=true;
  openForm({title:"Choisissez votre mot de passe",values:{},fields:[
    {k:"current",label:"Mot de passe provisoire actuel",type:"password",req:1},
    {k:"nw",label:"Nouveau mot de passe",type:"password",req:1,hint:"8 caractères minimum."},
    {k:"nw2",label:"Confirmer le nouveau mot de passe",type:"password",req:1}],
    onSave(v){
      if(v.nw!==v.nw2)return "Les deux mots de passe ne correspondent pas.";
      if(v.nw.length<8)return "Le nouveau mot de passe doit contenir au moins 8 caractères.";
      return api("POST","/api/me/password",{current:v.current,new:v.nw}).then(async()=>{forced=false;try{await reload();}catch(e){}renderChrome();toast("Mot de passe enregistré");return "";}).catch(e=>e.message);
    }});
  const c=$("modal-body").querySelector("[data-close]");
  if(c){c.textContent="Se déconnecter";c.removeAttribute("data-close");c.addEventListener("click",()=>{forced=false;logout();});}
}

/* ================= Droits au CSE : situation, justificatifs, barème ================= */
const SIT={seul:"Seul(e)",marie:"Marié(e)",pacse:"Pacsé(e)",concubin:"Concubin(e) / union libre"};
const DPILL={validated:["ok","Validé"],pending:["","En vérification"],refused:["bad","Refusé"],missing:["bad","À fournir"]};
const ETAT={validated:["ok","Dossier validé"],pending:["","En cours de vérification"],incomplete:["bad","Dossier à compléter"]};
const KIND_HELP={famille:"Livret de famille (pages parents et enfants) ou attestation d’enregistrement du PACS.",domicile:"Facture récente (électricité, eau, internet…) ou quittance de loyer de moins de 3 mois.",paie:"Dernière fiche de paie : la classification (ex. C6) doit être lisible."};
const dpill=st=>{const p=DPILL[st]||["",st];return `<span class="pill ${p[0]}">${p[1]}</span>`;};
const kg=n=>{const m=/^([A-I])(\d+)$/.exec(n||"");return m?"groupe "+m[1]+", classe "+m[2]:"";};
function openViewer(url,name,mime){
  const pdf=mime==="application/pdf";
  const body=pdf?`<iframe class="viewer" src="${esc(url)}" title="${esc(name)}"></iframe>`:`<div class="viewer img"><img src="${esc(url)}" alt="${esc(name)}"></div>`;
  openModal(`<h3 id="modal-title">${esc(name)}</h3>${body}<div class="row-actions"><a class="btn ghost" href="${esc(url)}" target="_blank" rel="noopener">Ouvrir dans un nouvel onglet</a><button class="btn red" data-close>Fermer</button></div>${pdf?'<p class="mute" style="font-size:13px;margin-top:8px">Si le document ne s’affiche pas (certains téléphones n’affichent que la première page), utilisez « Ouvrir dans un nouvel onglet ».</p>':""}`,true);
}
function estBlock(d){return "";}
function declForm(u,d,adminMode){
  const dd=d||{};
  openForm({title:adminMode?"Droits de "+u.nom:"Ma situation",values:{situation:dd.situation||"seul",enfants:dd.enfants||0,nes:(dd.enfantsNes||[]).join(", "),classif:dd.classif||""},fields:[
    {k:"situation",label:"Situation familiale",type:"select",options:Object.keys(SIT).map(k=>({v:k,l:SIT[k]}))},
    {k:"enfants",label:"Enfants à charge",type:"number",req:1,hint:"Nombre entier."},
    {k:"nes",label:"Années de naissance des enfants",ph:"Ex. 2012, 2018",hint:"Une année par enfant. Dans le calcul des chèques-vacances, un enfant ayant atteint 16 ans dans l’année n’ouvre plus droit au supplément."},
    {k:"classif",label:"Classification (fiche de paie)",req:1,ph:"Ex. C6",hint:"Convention collective de la métallurgie : lettre du groupe (A à I) + classe (1 à 18). Technicien : C6."}],
    onSave(v){
      if(!Number.isInteger(v.enfants))return "Le nombre d’enfants doit être un entier.";
      const nes=parseNes(v.nes),yr=new Date().getFullYear();
      if(nes.some(y=>Number.isNaN(y)||y<yr-40||y>yr))return "Les années de naissance doivent comporter 4 chiffres (ex. 2012), séparées par des virgules.";
      if(nes.length!==v.enfants)return v.enfants?"Indiquez l’année de naissance de chacun des "+v.enfants+" enfant"+(v.enfants>1?"s":"")+" à charge.":"Aucune année de naissance n’est attendue sans enfant à charge.";
      nes.sort((a,b)=>a-b);
      const body={situation:v.situation,enfants:v.enfants,enfantsNes:nes,classif:v.classif};
      return save("PUT",adminMode?"/api/users/"+u.id+"/droits":"/api/me/droits",body,"Situation enregistrée");
    }});
}
let dKind=null;
async function uploadDroits(kind,f){
  let r;
  try{r=await fetch("/api/droits/files/"+kind,{method:"POST",credentials:"same-origin",headers:{"X-CSE":"1","Content-Type":"application/octet-stream","X-Filename":encodeURIComponent(f.name)},body:f});}
  catch(e){throw new Error("Connexion au serveur impossible.");}
  let x=null;try{x=await r.json();}catch(e){}
  if(!r.ok)throw new Error((x&&x.error)||"Envoi impossible ("+r.status+")");
  return x;
}
function bannerDroits(){
  if(isAdmin()||!cur.droits||cur.droits.etat==="validated")return "";
  const d=cur.droits,t=d.etat==="pending"?"Votre dossier de droits est en cours de vérification par le CSE.":"Complétez votre dossier de droits (situation et justificatifs) pour que vos droits (chèques-vacances) soient calculés.";
  return `<div class="error" style="background:var(--soft);border-color:var(--line);color:var(--ink);margin-bottom:14px">${t} <a href="#droits">Mes droits</a></div>`;
}
function vDroits(){
  const u=cur,d=u.droits||{requis:[],docs:[]},et=ETAT[d.etat]||ETAT.incomplete,decl=!!(d.situation&&d.classif);
  const rows=d.requis.map(q=>{
    const docs=d.docs.filter(x=>x.kind===q.kind);
    return `<div class="panel" style="margin-bottom:12px"><h3>${esc(q.label)} ${dpill(q.statut)}</h3><p class="hint">${esc(KIND_HELP[q.kind])}</p>
    ${docs.map(x=>`<div style="margin:6px 0">${viewBtn("/api/dfiles/"+x.id,x)} ${dpill(x.statut)}${x.note?` <span class="mute">— ${esc(x.note)}</span>`:""}${x.statut!=="validated"?` <button class="link-btn danger" data-act="d-del" data-id="${x.id}" aria-label="Retirer ${esc(x.name)}">×</button>`:""}</div>`).join("")}
    ${docs.length<4?dzHtml({accept:"application/pdf,image/jpeg,image/png,.pdf,.jpg,.jpeg,.png",multiple:true,cls:"dz-direct",attrs:`data-dz="d-up" data-k="${q.kind}"`,title:"Déposez vos justificatifs ici",hint:"PDF, JPEG ou PNG · 5 Mo maximum · "+(4-docs.length)+" fichier"+(4-docs.length>1?"s":"")+" possible"+(4-docs.length>1?"s":"")}):""}</div>`;}).join("");
  return `<div class="page-head"><div><h2>Mes <span>droits</span></h2><p>Votre situation familiale, votre classification et vos justificatifs servent à calculer vos droits, notamment vos chèques-vacances.</p></div><button class="btn red" data-act="d-decl">${decl?"Modifier ma situation":"Renseigner ma situation"}</button></div>
  <div class="panel" style="margin-bottom:16px"><h3>Ma déclaration <span class="pill ${et[0]}">${et[1]}</span></h3>
  ${decl?`<p>${esc(SIT[d.situation])} · ${d.enfants} enfant${d.enfants>1?"s":""} à charge${(d.enfantsNes||[]).length?" (nés en "+d.enfantsNes.join(", ")+")":""} · classification <b>${esc(d.classif)}</b> <span class="mute">(${esc(kg(d.classif))})</span></p>`:`<p class="mute">Indiquez votre situation familiale, votre nombre d’enfants à charge et votre classification (convention collective de la métallurgie, visible sur la fiche de paie, ex. C6).</p>`}
  ${estBlock(d)}
  ${db.bareme.requireDossier&&d.etat!=="validated"?'<p class="mute" style="font-size:13px"><b>Les remboursements et les chèques-vacances restent bloqués tant que le dossier n’est pas validé ; la boutique ne demande aucun justificatif.</b></p>':""}</div>
  ${decl?`<div class="section-title"><h3>Justificatifs à fournir</h3></div>${rows}`:""}`;
}

function vAdminDroits(){
  const b=db.bareme,sal=db.users.filter(u=>u.role==="salarie");
  const queue=sal.filter(u=>u.droits&&u.droits.docs.length);
  const todo=sal.filter(u=>u.droits&&u.droits.etat!=="validated");
  return `<div class="page-head"><div><h2>Droits et <span>justificatifs</span></h2><p>Vérifiez les justificatifs des salariés. Les tarifs de la boutique sont préférentiels : il n’y a pas de budget à fixer.</p></div><button class="btn ghost" data-act="b-edit">Paramètres du dossier</button></div>
  <p class="mute" style="margin-bottom:12px">Dossier validé obligatoire pour les remboursements (sorties, ASC) : <b>${b.requireDossier?"oui":"non"}</b>.</p>
  <div class="section-title"><h3>Dossiers des salariés (${todo.length} à traiter)</h3></div>
  ${sbar("dq","dq","Rechercher un salarié (nom, matricule)")}<div class="table-wrap"><table><thead><tr><th>Salarié</th><th>Déclaration</th><th>Justificatifs</th><th>État</th><th></th></tr></thead><tbody>
  ${sal.filter(u=>hitU(u.id,ui.dq)).map(u=>{const d=u.droits||{requis:[],docs:[]},et=ETAT[d.etat]||ETAT.incomplete;
    return `<tr><td><b>${esc(u.nom)}</b><br><span class="mute">${esc(u.mat||"")}</span></td>
    <td>${d.situation?esc(SIT[d.situation])+" · "+d.enfants+" enf.<br>Classif. <b>"+esc(d.classif)+"</b>":'<span class="mute">Non renseignée</span>'}</td>
    <td>${d.docs.map(x=>`<div style="margin-bottom:4px">${esc(({famille:"Famille",domicile:"Domicile",paie:"Paie"})[x.kind])} : ${viewBtn("/api/dfiles/"+x.id,x)} ${dpill(x.statut)}${x.statut!=="validated"?` <button class="link-btn" data-act="d-ok" data-id="${x.id}">Valider</button>`:""}${x.statut!=="refused"?` <button class="link-btn danger" data-act="d-no" data-id="${x.id}">Refuser</button>`:""}${x.note?`<br><span class="mute">${esc(x.note)}</span>`:""}</div>`).join("")||'<span class="mute">Aucun</span>'}</td>
    <td><span class="pill ${et[0]}">${et[1]}</span></td>
    <td class="actions"><button class="link-btn" data-act="d-set" data-id="${u.id}">Modifier</button></td></tr>`;}).join("")||'<tr><td colspan="5" class="empty">Aucun salarié.</td></tr>'}
  </tbody></table></div>`;
}
function baremeForm(){
  const b=db.bareme;
  openForm({title:"Paramètres du dossier",values:{requireDossier:b.requireDossier},fields:[
    {k:"requireDossier",label:"Dossier validé obligatoire pour demander un remboursement (la boutique n’en exige jamais)",type:"checkbox"}],
    onSave(v){return save("PUT","/api/bareme",{tiers:b.tiers,couple:b.couple,enfant:b.enfant,enfantMax:b.enfantMax,requireDossier:v.requireDossier},"Paramètres enregistrés");}});
}
function reviewForm(id,ok){
  const f=db.users.flatMap(u=>(u.droits?u.droits.docs:[])).find(x=>x.id===id);
  if(ok){act("PUT","/api/dfiles/"+id+"/review",{statut:"validated"},"Justificatif validé");return;}
  openForm({title:"Refuser « "+(f?f.name:"")+" »",values:{note:""},fields:[{k:"note",label:"Motif (affiché au salarié)",req:1,ph:"Ex. Document illisible, page manquante"}],
    onSave(v){return save("PUT","/api/dfiles/"+id+"/review",{statut:"refused",note:v.note},"Justificatif refusé");}});
}

/* ================= Chèques-vacances (proposés par le CSE) ================= */
const CVCH={proposed:["","Proposé"],wanted:["pending","Souhaité"],declined:["cancelled","Décliné"],delivered:["ready","Remis"]};
const cvpill=c=>{const p=CVCH[c]||["",c];return `<span class="pill ${p[0]}">${p[1]}</span>`;};
const myOffer=()=>db.cvOffers.find(o=>o.userId===cur.id);
const CV_AGE=16;
function parseNes(raw){return String(raw||"").split(/[\s,;]+/).filter(Boolean).map(x=>/^\d{4}$/.test(x)?+x:NaN);}
/* Enfants comptés dans le supplément : on exclut tout enfant ayant atteint (ou dépassé) 16 ans au cours de l’année de référence ; année inconnue = compté. */
function cvKids(d,year){const nes=d.enfantsNes||[];return nes.filter(y=>year-y<CV_AGE).length+Math.max(0,(d.enfants||0)-nes.length);}
function cvBreak(u){
  const d=u.droits||{},cv=db.cv,p=/^([A-I])(\d+)$/.exec(d.classif||"");
  if(!p||!d.situation)return null;
  const t=cv.tiers.find(x=>x.cmin<=+p[2]&&+p[2]<=x.cmax);if(!t)return null;
  const couple=["marie","pacse","concubin"].includes(d.situation),ok=cvKids(d,(db.cv.year||new Date().getFullYear())),k=Math.min(ok,cv.enfantMax),excl=Math.max(0,(d.enfants||0)-ok);
  return {base:t.base,couple:couple?cv.coupleEur:0,kids:k*cv.enfantEur,nk:k,excl,pBase:t.pct,pCouple:couple?cv.couple:0,pKids:k*cv.enfant};
}
function vCheques(){
  const o=myOffer(),cv=db.cv,b=cvBreak(cur),calc=o&&o.total!=null;
  const prov=o&&o.dossier!=="validated"&&o.choix!=="delivered";
  return `<div class="page-head"><div><h2>Chèques-<span>vacances</span></h2><p>Le CSE vous propose chaque année des chèques-vacances, calculés selon votre classification et votre situation familiale.</p></div></div>
  ${!calc?`<div class="panel"><p>Votre droit sera calculé dès que votre situation et votre classification seront renseignées (et couvertes par le barème).</p><p style="margin-top:10px"><a class="btn red" href="#droits">Renseigner mes droits</a></p></div>`:`
  <div class="panel" style="margin-bottom:16px"><h3>Votre offre ${cv.year} ${cvpill(o.choix)}</h3>
  <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px;margin:10px 0">${kpi("Votre droit",money(o.total),"en chèques-vacances")}${kpi("Pris en charge par le CSE",money(o.charge),o.pct+" %")}${kpi("Reste à payer",money(o.payer),"par vous",true)}</div>
  ${b&&o.choix!=="delivered"?`<p class="mute" style="font-size:13px">Calcul : classification ${esc(cur.droits.classif)} → ${money(b.base)}${b.couple?" + "+money(b.couple)+" (couple)":""}${b.kids?" + "+money(b.kids)+" ("+b.nk+" enfant"+(b.nk>1?"s":"")+" de moins de 16 ans)":""}${b.excl?" ; "+b.excl+" enfant"+(b.excl>1?"s":"")+" de 16 ans ou plus non compté"+(b.excl>1?"s":""):""}. Prise en charge : ${b.pBase} %${b.pCouple?" + "+b.pCouple+" points":""}${b.pKids?" + "+b.pKids+" points":""}, plafonnée à ${cv.maxPct} %.</p>`:""}
  <p style="margin:10px 0"><b>Sans obligation d’achat</b> : vous choisissez d’en bénéficier ou non. Cette offre est indépendante des remboursements et des activités.</p>
  ${prov?`<p class="mute" style="font-size:13px">Montant provisoire, confirmé à la remise une fois votre dossier de droits validé. <a href="#droits">Mes droits</a></p>`:""}
  ${o.choix==="delivered"?`<p class="mute">Chèques-vacances remis.</p>`:`<div class="row-actions">
    ${o.choix!=="wanted"&&cv.actif?`<button class="btn red" data-act="cv-yes">Je souhaite en bénéficier (${money(o.payer)})</button>`:""}
    ${o.choix!=="declined"?`<button class="btn ghost" data-act="cv-no">Non merci</button>`:""}
    ${o.choix==="wanted"||o.choix==="declined"?`<button class="link-btn" data-act="cv-reset">Annuler mon choix</button>`:""}</div>
    ${!cv.actif&&o.choix==="proposed"?`<p class="mute">L’opération est fermée pour le moment.</p>`:""}`}</div>`}`;
}
function vAdminCheques(){
  const cv=db.cv,offers=db.cvOffers.slice().sort((a,b)=>userName(a.userId).localeCompare(userName(b.userId)));
  const sum=f=>offers.filter(f).reduce((t,o)=>({charge:t.charge+o.charge,payer:t.payer+o.payer,n:t.n+1}),{charge:0,payer:0,n:0});
  const w=sum(o=>(o.choix==="wanted"||o.choix==="delivered")&&o.total!=null);
  return `<div class="page-head"><div><h2>Chèques-<span>vacances</span></h2><p>Offre ${cv.year} du CSE : droit calculé pour chaque salarié selon le barème, sans obligation d’achat.</p></div><button class="btn red" data-act="cv-edit">Modifier le barème</button></div>
  <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin-bottom:16px">${kpi("Salariés intéressés",String(w.n),"sur "+offers.length)}${kpi("Coût pour le CSE",money(w.charge),"prise en charge")}${kpi("À encaisser",money(w.payer),"restes à payer",true)}</div>
  <div class="panel" style="margin-bottom:16px"><h3>Barème ${cv.actif?'<span class="pill ok">Ouvert</span>':'<span class="pill bad">Fermé</span>'}</h3>
  <div class="table-wrap"><table style="min-width:420px"><thead><tr><th>Classification (métallurgie)</th><th class="r">Droit de base</th><th class="r">Prise en charge CSE</th></tr></thead><tbody>
  ${cv.tiers.map(t=>`<tr><td>Classes ${t.cmin} à ${t.cmax}</td><td class="r num">${money(t.base)}</td><td class="r num">${t.pct} %</td></tr>`).join("")}
  <tr><td>Couple (marié, pacsé, concubin)</td><td class="r num">+ ${money(cv.coupleEur)}</td><td class="r num">+ ${cv.couple} points</td></tr>
  <tr><td>Par enfant à charge (jusqu’à ${cv.enfantMax})</td><td class="r num">+ ${money(cv.enfantEur)}</td><td class="r num">+ ${cv.enfant} points</td></tr>
  <tr><td>Prise en charge maximale</td><td></td><td class="r num">${cv.maxPct} %</td></tr></tbody></table></div>
  <p class="mute" style="font-size:13px">Exemple : C6, marié, 2 enfants de moins de 16 ans → 500 € de chèques-vacances, 90 % pris en charge, 50 € à payer. Le supplément enfant ne compte pas les enfants ayant atteint 16 ans dans l’année.</p></div>
  ${sbar("cq","cq","Rechercher un salarié (nom, matricule)")}<div class="table-wrap"><table><thead><tr><th>Salarié</th><th class="r">Droit</th><th class="r">CSE</th><th class="r">Reste à payer</th><th>Dossier</th><th>Choix</th><th></th></tr></thead><tbody>
  ${offers.filter(o=>hitU(o.userId,ui.cq)).map(o=>{const u=byId(db.users,o.userId)||{},et=ETAT[o.dossier]||ETAT.incomplete;return `<tr><td><b>${esc(u.nom||"—")}</b><br><span class="mute">${esc(u.mat||"")}${u.droits&&u.droits.classif?" · "+esc(u.droits.classif):""}</span></td>
  <td class="r num">${o.total!=null?money(o.total):"—"}</td><td class="r num">${o.total!=null?money(o.charge)+' <span class="mute">('+o.pct+" %)</span>":"—"}</td><td class="r num"><b>${o.total!=null?money(o.payer):"—"}</b></td>
  <td><span class="pill ${et[0]}">${et[1]}</span></td><td>${cvpill(o.choix)}</td>
  <td class="actions">${o.choix==="wanted"?`<button class="link-btn" data-act="cv-done" data-id="${o.id}">Marquer remis</button>`:""}</td></tr>`;}).join("")||'<tr><td colspan="7" class="empty">Aucun salarié.</td></tr>'}</tbody></table></div>`;
}
function cvForm(){
  const cv=db.cv;
  openForm({title:"Barème des chèques-vacances",values:{tiers:cv.tiers.map(t=>t.cmin+"-"+t.cmax+":"+t.base+":"+t.pct).join("\n"),coupleEur:cv.coupleEur,enfantEur:cv.enfantEur,couple:cv.couple,enfant:cv.enfant,enfantMax:cv.enfantMax,maxPct:cv.maxPct,actif:cv.actif},fields:[
    {k:"tiers",label:"Tranches de classes (une par ligne)",type:"textarea",req:1,hint:"Format « classe min - classe max : droit en € : % pris en charge ». Ex. 1-6:400:70"},
    {k:"coupleEur",label:"Droit supplémentaire pour un couple (€)",type:"number",req:1},
    {k:"enfantEur",label:"Droit supplémentaire par enfant (€)",type:"number",req:1},
    {k:"couple",label:"Points de prise en charge en plus pour un couple",type:"number",req:1},
    {k:"enfant",label:"Points de prise en charge en plus par enfant",type:"number",req:1},
    {k:"enfantMax",label:"Enfants pris en compte (maximum)",type:"number",req:1},
    {k:"maxPct",label:"Prise en charge maximale (%)",type:"number",req:1,hint:"95 % au plus."},
    {k:"actif",label:"Opération ouverte aux souhaits des salariés",type:"checkbox"}],
    onSave(v){
      const tl=[];
      for(const ln of v.tiers.split(/\n/).map(x=>x.trim()).filter(Boolean)){
        const m=/^(\d{1,2})\s*-\s*(\d{1,2})\s*:\s*([\d.,]+)\s*:\s*(\d{1,2})\s*%?$/.exec(ln);
        if(!m)return "Ligne invalide : « "+ln+" ». Format attendu : 1-6:400:70";
        tl.push({cmin:+m[1],cmax:+m[2],base:parseFloat(m[3].replace(",",".")),pct:+m[4]});
      }
      if(![v.couple,v.enfant,v.maxPct,v.enfantMax].every(Number.isInteger))return "Les points, le nombre d’enfants et le taux maximum doivent être des entiers.";
      return save("PUT","/api/cv",{tiers:tl,coupleEur:v.coupleEur,enfantEur:v.enfantEur,couple:v.couple,enfant:v.enfant,enfantMax:v.enfantMax,maxPct:v.maxPct,actif:v.actif},"Barème enregistré");
    }});
}


/* ================= Icônes, thème, logo, navigation ================= */
const ICONS={"home": "<path d=\"M3 11l9-8 9 8\"/><path d=\"M5 10v10h14V10\"/>", "handshake": "<path d=\"M3 21V8l9-5 9 5v13\"/><path d=\"M9 21v-7h6v7\"/>", "bag": "<path d=\"M6 7h12l1 14H5L6 7z\"/><path d=\"M9 7a3 3 0 016 0\"/>", "news": "<rect x=\"3\" y=\"4\" width=\"18\" height=\"17\" rx=\"2\"/><path d=\"M3 9h18M8 2v4M16 2v4\"/>", "info": "<circle cx=\"12\" cy=\"12\" r=\"9\"/><path d=\"M12 11v6M12 7.5v.5\"/>", "box": "<path d=\"M21 8l-9-5-9 5 9 5 9-5z\"/><path d=\"M3 8v8l9 5 9-5V8M12 13v8\"/>", "euro": "<circle cx=\"12\" cy=\"12\" r=\"9\"/><path d=\"M15.5 9a4 4 0 100 6M7.5 11h5M7.5 13.5h5\"/>", "sun": "<circle cx=\"12\" cy=\"12\" r=\"4\"/><path d=\"M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4\"/>", "shield": "<path d=\"M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6l8-3z\"/><path d=\"M9 12l2 2 4-4\"/>", "grid": "<rect x=\"3\" y=\"3\" width=\"7\" height=\"7\" rx=\"1\"/><rect x=\"14\" y=\"3\" width=\"7\" height=\"7\" rx=\"1\"/><rect x=\"3\" y=\"14\" width=\"7\" height=\"7\" rx=\"1\"/><rect x=\"14\" y=\"14\" width=\"7\" height=\"7\" rx=\"1\"/>", "store": "<path d=\"M3 9l1.5-5h15L21 9\"/><path d=\"M3 9a3 3 0 006 0 3 3 0 006 0 3 3 0 006 0\"/><path d=\"M5 12v8h14v-8\"/>", "tag": "<path d=\"M3 12V4h8l10 10-8 8L3 12z\"/><circle cx=\"7.5\" cy=\"8.5\" r=\"1\"/>", "users": "<circle cx=\"9\" cy=\"8\" r=\"3.5\"/><path d=\"M2.5 20c.5-4 3-6 6.5-6s6 2 6.5 6\"/><path d=\"M16 4.5a3.5 3.5 0 010 7M18 14.5c2 .6 3.3 2.4 3.5 5.5\"/>", "edit": "<path d=\"M4 20h4L19 9l-4-4L4 16v4z\"/><path d=\"M13.5 6.5l4 4\"/>", "layers": "<path d=\"M12 3l9 5-9 5-9-5 9-5z\"/><path d=\"M3 13l9 5 9-5\"/>", "clock": "<circle cx=\"12\" cy=\"12\" r=\"9\"/><path d=\"M12 7v5l3 2\"/>", "moon": "<path d=\"M20 14.5A8.5 8.5 0 019.5 4 8.5 8.5 0 1020 14.5z\"/>", "plus": "<path d=\"M12 5v14M5 12h14\"/>", "trash": "<path d=\"M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3\"/>", "check": "<path d=\"M5 12.5l4.5 4.5L19 7\"/>", "x": "<path d=\"M6 6l12 12M18 6L6 18\"/>", "download": "<path d=\"M12 3v12M7 10l5 5 5-5M4 20h16\"/>", "upload": "<path d=\"M12 16V4M7 9l5-5 5 5M4 20h16\"/>", "eye": "<path d=\"M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z\"/><circle cx=\"12\" cy=\"12\" r=\"3\"/>", "key": "<circle cx=\"8\" cy=\"15\" r=\"4\"/><path d=\"M11 12l9-9M16 7l3 3\"/>", "logout": "<path d=\"M9 4H5a1 1 0 00-1 1v14a1 1 0 001 1h4M15 8l4 4-4 4M19 12H9\"/>", "login": "<path d=\"M15 4h4a1 1 0 011 1v14a1 1 0 01-1 1h-4M10 8l-4 4 4 4M6 12h10\" transform=\"translate(24 0) scale(-1 1)\"/>", "cart": "<circle cx=\"9\" cy=\"20\" r=\"1.5\"/><circle cx=\"18\" cy=\"20\" r=\"1.5\"/><path d=\"M2 3h3l2.5 12h11L21 7H6\"/>", "menu": "<path d=\"M4 6h16M4 12h16M4 18h16\"/>", "print": "<path d=\"M7 9V3h10v6M7 17H4v-7h16v7h-3\"/><rect x=\"7\" y=\"14\" width=\"10\" height=\"7\"/>", "image": "<rect x=\"3\" y=\"4\" width=\"18\" height=\"16\" rx=\"2\"/><circle cx=\"9\" cy=\"10\" r=\"1.5\"/><path d=\"M21 16l-5-5-9 9\"/>"};
const ico=n=>ICONS[n]?`<svg class="ico" viewBox="0 0 24 24" aria-hidden="true">${ICONS[n]}</svg>`:"";
const NAV_ICON={messagerie:"chat",accueil:"home",partenaires:"handshake",boutique:"bag",actualites:"news",infos:"info",commandes:"box",remboursements:"euro",cheques:"sun",droits:"shield",
  "admin-bord":"grid","admin-commandes":"box","admin-remboursements":"euro","admin-prestataires":"store","admin-articles":"tag","admin-salaries":"users","admin-droits":"shield","admin-cheques":"sun","admin-contenu":"edit","admin-connexions":"clock","admin-messages":"chat"};
const NAV_GROUPS=[["Gestion",["admin-bord","admin-commandes","admin-remboursements"]],["Catalogue",["admin-prestataires","admin-articles"]],["Salariés",["admin-salaries","admin-droits","admin-cheques","admin-messages"]],["Site",["admin-contenu","admin-connexions"]]];
const NAV_LBL={};
const NAV_SHORT={"admin-contenu":"Contenu","admin-connexions":"Connexions"};
function navHtml(adm){
  if(!adm&&cur){const u=chUnreadTotal(false);if(u)NAV_LBL.messagerie="Messagerie ("+u+")";else delete NAV_LBL.messagerie;}
  const link=(k,l)=>`<a href="#${k}"${k===curRoute?' aria-current="page"':""}>${ico(NAV_ICON[k])}<span>${esc(l)}</span></a>`;
  const main=NAV.concat(adm?[]:NAV_SAL).map(x=>link(x[0],NAV_LBL[x[0]]||x[1])).join("");
  const label=k=>{const x=NAV_ADM.find(y=>y[0]===k);if(k==="admin-messages"){const n=botAll().filter(m=>m.statut==="new").length;return "Messages"+(n?" ("+n+")":"");}return NAV_SHORT[k]||(x?x[1]:k);};
  const admin=adm?NAV_GROUPS.map(g=>`<div class="nav-group"><span class="nav-gl">${g[0]}</span>${g[1].map(k=>link(k,label(k))).join("")}</div>`).join(""):"";
  return {main,admin};
}
/* thème clair / sombre */
function applyTheme(t){
  document.documentElement.dataset.theme=t;
  const b=document.getElementById("theme");
  if(b){b.innerHTML=ico(t==="dark"?"sun":"moon");b.setAttribute("aria-label",t==="dark"?"Passer au mode clair":"Passer au mode sombre");b.title=b.getAttribute("aria-label");}
}
function initTheme(){
  let t=null;try{t=localStorage.getItem("cse_theme");}catch(e){}
  if(t!=="dark"&&t!=="light")t=(window.matchMedia&&matchMedia("(prefers-color-scheme: dark)").matches)?"dark":"light";
  applyTheme(t);
}
/* logo du site */
let _logoShown=null;
function applyLogo(){
  const url=logoUrl();if(url===_logoShown)return;_logoShown=url;
  document.querySelectorAll(".logo-mark").forEach(m=>{
    if(url){m.classList.add("has-img");m.innerHTML=`<img class="logo-img" alt="" src="${esc(url)}">`;}
    else if(m.classList.contains("has-img")){m.classList.remove("has-img");m.textContent="C";}
  });
}
/* icônes automatiques sur les boutons */
const BTN_ICONS=[[/^(retirer|remettre)( de la vente| en vente)?$/i,"eye"],[/ajouter au panier|commander|panier/i,"cart"],[/supprimer|retirer/i,"trash"],[/refuser|non merci|annuler|fermer|ignorer/i,"x"],
  [/se déconnecter/i,"logout"],[/se connecter|connexion/i,"login"],[/mot de passe|réinitialiser/i,"key"],[/export|télécharger|csv|pdf/i,"download"],
  [/modifier|éditer|changer/i,"edit"],[/importer|envoyer|joindre|fichier|photo|logo|image/i,"upload"],[/ouvrir|voir |^voir|aperçu/i,"eye"],[/imprimer/i,"print"],
  [/valider|accepter|marquer|enregistrer|remis|payé|je souhaite|confirmer|terminer/i,"check"],[/ajouter|nouveau|nouvelle|créer|renseigner|faire une|déclarer/i,"plus"],[/modifier|éditer|changer/i,"edit"]];
function decorate(){
  document.querySelectorAll(".btn:not([data-ico]),.link-btn:not([data-ico])").forEach(b=>{
    if(b.classList.contains("toggle-pw")||b.id==="theme"||b.id==="menu-btn"||b.closest(".qty"))return;
    b.dataset.ico="1";
    const t=(b.textContent||"").trim();if(!t||t.length>60)return;
    const r=BTN_ICONS.find(x=>x[0].test(t));if(!r)return;
    b.insertAdjacentHTML("afterbegin",ico(r[1]));
  });
}
function labelTables(){
  document.querySelectorAll("main table:not([data-lab])").forEach(t=>{
    t.dataset.lab="1";
    t.querySelectorAll("td.actions").forEach(td=>{if(td.children.length&&!td.querySelector(":scope>.act-row")){const d=document.createElement("div");d.className="act-row";while(td.firstChild)d.appendChild(td.firstChild);td.appendChild(d);}});
    const hs=Array.from(t.querySelectorAll("thead th")).map(h=>{const x=(h.textContent||"").trim();if(/^(Dépense|Article)$/.test(x))h.classList.add("w");return x;});
    if(!hs.length)return;
    t.querySelectorAll("tbody tr,tfoot tr").forEach(tr=>{let i=0;Array.from(tr.children).forEach(td=>{const sp=td.colSpan||1;if(hs[i]&&sp===1){td.setAttribute("data-l",hs[i]);if(/^(Dépense|Article)$/.test(hs[i]))td.classList.add("main");if(hs[i]==="Justificatif")td.classList.add("nw");}i+=sp;});});
  });
}
function initUi(){
  try{initTheme();}catch(e){return;}
  if(typeof MutationObserver==="undefined")return;
  const tb=document.getElementById("theme");
  if(tb)tb.addEventListener("click",()=>{const t=document.documentElement.dataset.theme==="dark"?"light":"dark";try{localStorage.setItem("cse_theme",t);}catch(e){}applyTheme(t);});
  const mb=document.getElementById("menu-btn");
  if(mb){mb.innerHTML=ico("menu")+'<span class="lbl">Menu</span>';mb.addEventListener("click",()=>{const o=document.body.classList.toggle("menu-open");mb.setAttribute("aria-expanded",o?"true":"false");});}
  window.addEventListener("hashchange",()=>document.body.classList.remove("menu-open"));
  let q=0;const run=()=>{q=0;try{decorate();labelTables();applyLogo();}catch(e){}};
  new MutationObserver(()=>{if(!q)q=requestAnimationFrame(run);}).observe(document.body,{childList:true,subtree:true,attributes:true,attributeFilter:["hidden"]});
  run();
}
const logoUrl=()=>{try{const l=(typeof db!=="undefined"&&db&&db.site&&db.site.logo)||(typeof CONFIG!=="undefined"&&CONFIG&&CONFIG.logo);return l?"/api/logo/"+l:"";}catch(e){return "";}};
initUi();

const A={
  "exp-csv"(){const l=adminOrders();if(!l.length){toast("Aucune commande à exporter");return;}saveFile(ordersCsv(l),exportName("csv"));},
  "exp-pdf"(){const l=adminOrders();if(!l.length){toast("Aucune commande à exporter");return;}saveFile(ordersPdf(l),exportName("pdf"));},
  "cv-edit"(){cvForm();},
  "cv-yes"(){act("POST","/api/cv/choice",{choix:"accept"},"Votre souhait est enregistré");},
  "cv-no"(){act("POST","/api/cv/choice",{choix:"decline"},"C’est noté : aucune obligation");},
  "cv-reset"(){act("POST","/api/cv/choice",{choix:"reset"},"Choix annulé");},
  "cv-done"(d){openConfirm("Marquer ces chèques-vacances comme remis (et le reste à payer encaissé) ?","Marquer remis",()=>{act("PUT","/api/cv/requests/"+d.id+"/deliver",{},"Chèques-vacances marqués comme remis");});},
  view(d){openViewer(d.url,d.name,d.mime);},
  "d-decl"(){declForm(cur,cur.droits,false);},
  "d-add"(d){dKind=d.k;const i=$("d-file");i.value="";i.click();},
  "d-del"(d){openConfirm("Retirer ce justificatif ?","Retirer",()=>{act("DELETE","/api/dfiles/"+d.id,undefined,"Justificatif retiré");});},
  "d-ok"(d){reviewForm(d.id,true);},
  "d-no"(d){reviewForm(d.id,false);},
  "d-set"(d){const u=byId(db.users,d.id);declForm(u,u.droits,true);},
  "b-edit"(){baremeForm();},
  chip(d){ui[d.k]=d.v;refresh();},
  offers(d){ui.sp=d.id;ui.scat="";ui.sq="";go("boutique");},
  qty(d){ui.qty[d.id]=Math.max(1,Math.min(20,(ui.qty[d.id]||1)+(+d.d)));refresh();},
  add(d){const n=ui.qty[d.id]||1;addToCart(d.id,n);ui.qty[d.id]=1;renderChrome();refresh();toast(n+" article"+(n>1?"s":"")+" ajouté"+(n>1?"s":"")+" au panier");},
  cinc(d){addToCart(d.id,1);renderChrome();refresh();},
  cdec(d){const c=cart.find(x=>x.itemId===d.id);if(c){c.qte--;if(c.qte<=0)cart=cart.filter(x=>x!==c);saveCart();}renderChrome();refresh();},
  crm(d){cart=cart.filter(x=>x.itemId!==d.id);saveCart();renderChrome();refresh();},
  checkout(){
    if(cartBlocked().length){toast("Retirez d’abord les articles indisponibles");return;}
    const lines=cartLines();if(!lines.length)return;
    api("POST","/api/orders",{lines:lines.map(l=>({itemId:l.itemId,qte:l.qte}))}).then(async o=>{
      cart=[];saveCart();await reload();renderChrome();toast("Commande "+o.ref+" envoyée au CSE");go("commandes");
    }).catch(async e=>{toast(e.message);try{await reload();renderChrome();refresh();}catch(x){}});
  },
  cancel(d){openConfirm("Annuler cette commande ?","Annuler la commande",()=>{act("PATCH","/api/orders/"+d.id,{statut:"cancelled"},"Commande annulée");});},
  "doc-view"(d){showOrderDoc(d.id,d.k);},"doc-print"(){printOrderDoc();},"doc-dl"(){if(docCur)saveFile(docCur.blob,docCur.name);},
  pay(d){const o=byId(db.orders,d.id);if(o)act("PATCH","/api/orders/"+o.id,{paid:true},"Commande "+o.ref+" : paiement enregistré");},
  "drop-un"(d){const o=byId(db.orders,d.id);if(!o)return;openConfirm("Retirer l’article indisponible ?","Retirer de la commande",()=>{act("PATCH","/api/orders/"+o.id,{dropUnavailable:true},"Commande "+o.ref+" mise à jour");});},
  quick(d){const o=byId(db.orders,d.id);if(o)act("PATCH","/api/orders/"+o.id,{statut:d.s},"Commande "+o.ref+" : "+STATUS[d.s].toLowerCase());},
  "p-add"(){partnerForm();},
  "p-edit"(d){partnerForm(byId(db.partners,d.id));},
  "p-cat"(d){const p=byId(db.partners,d.id);if(p)catalogModal(p);},
  "cat-del"(d){openConfirm("Retirer le catalogue de ce prestataire ?","Retirer",async()=>{try{await api("DELETE","/api/catalogs/partner/"+d.id);await reload();renderChrome();render();toast("Catalogue retiré");}catch(e){toast(e.message);}});},
  "p-del"(d){const p=byId(db.partners,d.id);openConfirm(`Supprimer ${p.nom} et ses ${itemsOf(p.id).length} article(s) ? Les commandes déjà passées sont conservées.`,"Supprimer",async()=>{if(await act("DELETE","/api/partners/"+p.id,undefined,"Prestataire supprimé")){cart=cart.filter(c=>byId(db.items,c.itemId));saveCart();renderChrome();}});},
  "i-add"(d){itemForm(null,d.p);},
  "csv-import"(){importModal();},
  "crm-blocked"(){cart=cart.filter(c=>{const it=byId(db.items,c.itemId);return it&&stockOf(it)==="ok";});saveCart();renderChrome();refresh();},
  "r-new"(){refundForm();},
  "r-attach"(d){attachRid=d.id;const i=$("r-file");i.value="";i.click();},
  "f-del"(d){openConfirm("Retirer cette pièce jointe ?","Retirer",()=>{act("DELETE","/api/files/"+d.id,undefined,"Pièce retirée");});},
  "u-reset"(d){const u=byId(db.users,d.id);openConfirm("Générer un mot de passe provisoire pour "+u.nom+" ? Ses sessions en cours seront fermées.","Réinitialiser",async()=>{
    try{const r=await api("POST","/api/users/"+u.id+"/reset",{});try{await reload();}catch(e){}render();showTemp(r);}catch(e){toast(e.message);}});},
  "r-cancel"(d){const r0=byId(db.refunds,d.id);openConfirm(r0&&r0.statut==="approved"?"Annuler cette demande acceptée ? Le remboursement accordé sera retiré.":"Annuler cette demande de remboursement ?","Annuler la demande",()=>{act("POST","/api/refunds/"+d.id+"/cancel",{},"Demande annulée");});},
  "r-admin-cancel"(d){const r=byId(db.refunds,d.id);if(r)cancelRefundForm(r);},
  "r-process"(d){processForm(byId(db.refunds,d.id));},
  "rule-edit"(d){ruleForm(d.t);},
  "i-edit"(d){itemForm(byId(db.items,d.id));},
  "i-toggle"(d){const i=byId(db.items,d.id);if(i)act("PUT","/api/items/"+i.id,{actif:!i.actif},i.actif?"Article retiré de la vente":"Article remis en vente");},
  "p-items"(d){ui.ap=d.id;go("admin-articles");},
  "i-del"(d){const i=byId(db.items,d.id);openConfirm(`Supprimer l’article « ${i.nom} » ?`,"Supprimer",async()=>{if(await act("DELETE","/api/items/"+i.id,undefined,"Article supprimé")){cart=cart.filter(c=>c.itemId!==i.id);saveCart();renderChrome();}});},
  "u-add"(){userForm();},
  "u-edit"(d){userForm(byId(db.users,d.id));},
  "u-del"(d){
    const u=byId(db.users,d.id);
    if(u===cur){toast("Vous ne pouvez pas supprimer votre propre compte");return;}
    if(db.orders.some(o=>o.userId===u.id)){toast("Ce salarié a des commandes : désactivez son compte à la place");return;}
    openConfirm(`Supprimer le compte de ${u.nom} ?`,"Supprimer",()=>{act("DELETE","/api/users/"+u.id,undefined,"Compte supprimé");});
  },
  "c-add"(d){contentForm(d.c);},
  "c-edit"(d){contentForm(d.c,byId(db[d.c],d.id));},
  "c-del"(d){const n=byId(db[d.c],d.id);openConfirm(`Supprimer « ${n.titre} » ?`,"Supprimer",()=>{act("DELETE","/api/content/"+d.c+"/"+n.id,undefined,"Supprimé");});},
  "site-edit"(){siteForm();}
};
const CHG={setstock(d,el){const i=byId(db.items,d.id);if(i){const n=el.value==="ok"?0:db.orders.filter(o=>(o.statut==="pending"||o.statut==="validated")&&o.lines.some(l=>l.itemId===i.id)).length;act("PUT","/api/items/"+i.id,{stock:el.value},i.nom+" : "+STOCK[el.value].toLowerCase()+(n?" · "+n+" commande"+(n>1?"s":"")+" concernée"+(n>1?"s":"")+", salariés prévenus":""));}},setstatus(d,el){const o=byId(db.orders,d.id);if(o)act("PATCH","/api/orders/"+o.id,{statut:el.value},"Commande "+o.ref+" : "+STATUS[el.value].toLowerCase());}};

/* ================= Événements ================= */

/* ================= Événements ================= */
const view=$("view");
view.addEventListener("click",e=>{const b=e.target.closest("[data-act]");if(!b)return;e.preventDefault();const f=A[b.dataset.act];if(f)f(b.dataset,b);});
view.addEventListener("input",e=>{const k=e.target.dataset.bind;if(k&&e.target.tagName!=="SELECT"){ui[k]=e.target.value;refresh();}});
view.addEventListener("change",e=>{
  const t=e.target;
  if(t.dataset.bind){ui[t.dataset.bind]=t.value;refresh();}
  else if(t.dataset.chg){CHG[t.dataset.chg](t.dataset,t);}
});
$("modal").addEventListener("click",e=>{
  const cp=e.target.closest("[data-copy]");
  if(cp){try{navigator.clipboard.writeText(cp.dataset.copy).then(()=>toast("Copié"),()=>toast("Copie refusée : recopiez-le à la main"));}catch(x){toast("Copie refusée : recopiez-le à la main");}return;}
  if(forced)return;
  if(e.target.closest("[data-close]")||e.target===$("modal")){closeModal();return;}
  if(e.target.closest("[data-yes]")){const cb=yesCb;closeModal();if(cb)cb();}
});
document.addEventListener("keydown",e=>{if(e.key==="Escape"&&!$("modal").hidden&&!forced)closeModal();});
window.addEventListener("hashchange",()=>route(true));
$("logout").addEventListener("click",logout);
$("chpw").addEventListener("click",()=>{
  openForm({title:"Changer mon mot de passe",values:{},fields:[
    {k:"current",label:"Mot de passe actuel",type:"password",req:1},
    {k:"nw",label:"Nouveau mot de passe",type:"password",req:1,hint:"8 caractères minimum."},
    {k:"nw2",label:"Confirmer le nouveau mot de passe",type:"password",req:1}],
    onSave(v){
      if(v.nw!==v.nw2)return "Les deux mots de passe ne correspondent pas.";
      if(v.nw.length<8)return "Le nouveau mot de passe doit contenir au moins 8 caractères.";
      return api("POST","/api/me/password",{current:v.current,new:v.nw}).then(()=>{toast("Mot de passe modifié");return "";}).catch(e=>e.message);
    }});
});
$("r-file").addEventListener("change",async e=>{
  const f=e.target.files&&e.target.files[0],rid=attachRid;e.target.value="";
  if(!f||!rid)return;
  const rr=byId(db.refunds,rid),err=checkFiles([f],((rr&&rr.files)||[]).length);
  if(err){toast(err);return;}
  try{await uploadFile(rid,f);await reload();renderChrome();render();toast("Pièce jointe ajoutée");}catch(x){toast(x.message);}
});
$("d-file").addEventListener("change",async e=>{
  const f=e.target.files&&e.target.files[0],k=dKind;e.target.value="";
  if(!f||!k)return;
  const err=checkFiles([f],0);if(err){toast(err);return;}
  try{await uploadDroits(k,f);await reload();renderChrome();render();toast("Justificatif envoyé");}catch(x){toast(x.message);}
});
$("forgot").addEventListener("click",()=>{
  const m=$("forgot-msg"),c=[CONFIG.contactEmail,CONFIG.contactTel].filter(Boolean).join(" · ");
  m.textContent="Contactez le CSE"+(c?" ("+c+")":"")+" : un administrateur vous donnera un mot de passe provisoire, que vous remplacerez dès votre connexion.";
  m.hidden=false;
});
$("toggle-pw").addEventListener("click",function(){const p=$("password"),s=p.type==="password";p.type=s?"text":"password";this.textContent=s?"Masquer":"Afficher";});
$("login-form").addEventListener("submit",async e=>{
  e.preventDefault();
  const email=$("email").value,pw=$("password").value,err=$("login-error");
  if(!email.trim()||!pw){err.textContent="Renseignez votre adresse e-mail et votre mot de passe.";err.hidden=false;return;}
  const btn=$("login-btn");btn.disabled=true;btn.textContent="Vérification…";
  const r=await authenticate(email,pw);
  btn.disabled=false;btn.textContent="Se connecter";
  if(r.err){err.textContent=r.err;err.hidden=false;return;}
  startSession(r.user,true);
});

$("setup-form").addEventListener("submit",async e=>{
  e.preventDefault();
  const err=$("setup-error"),nom=$("s-nom").value.trim(),email=$("s-email").value.trim(),pw=$("s-pw").value;
  const fail=m=>{err.textContent=m;err.hidden=false;};
  if(!nom||!email||!pw)return fail("Renseignez tous les champs.");
  if(pw.length<8)return fail("Le mot de passe doit contenir au moins 8 caractères.");
  if(pw!==$("s-pw2").value)return fail("Les deux mots de passe ne correspondent pas.");
  const btn=$("setup-btn");btn.disabled=true;
  try{
    await api("POST","/api/setup",{nom,email,pw});
    await api("POST","/api/login",{email,password:pw});
    await reload();CONFIG.setup=false;$("setup-form").hidden=true;$("login-part").hidden=false;
    startSession(cur,true);
  }catch(x){fail(x.message);}
  btn.disabled=false;
});

/* ================= Assistant du CSE (réponses automatiques + message à un membre du CSE) ================= */
ICONS.chat='<path d="M21 12a8 8 0 01-11.6 7.1L4 20l1-4.6A8 8 0 1121 12z"/><path d="M8.5 11h7M8.5 14h4"/>';
ICONS.send='<path d="M4 12l16-8-6 16-3-7-7-1z"/>';
ICONS.person='<circle cx="12" cy="8" r="4"/><path d="M4 21c.7-4.5 4-7 8-7s7.3 2.5 8 7"/>';
const botAll=()=>db.messages||db.msgs||[];
const botMine=()=>botAll().filter(m=>cur&&m.userId===cur.id).slice().sort((a,b)=>String(b.created).localeCompare(String(a.created)));
var botSt={uid:null,open:false,log:[],ready:false};
const botNorm=s=>" "+String(s||"").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g,"").replace(/[’'`-]/g," ").replace(/[^a-z0-9 ]/g," ").replace(/\s+/g," ").trim()+" ";
const botSeenKey=()=>"cse_botseen_"+(cur?cur.id:"");
const botSeen=()=>{try{return localStorage.getItem(botSeenKey())||"";}catch(e){return "";}};
const botUnseen=()=>chUnreadTotal(false);
const botMarkSeen=()=>{try{localStorage.setItem(botSeenKey(),new Date().toISOString());}catch(e){}};
const BOT_ST={new:["","Envoyé"],done:["ok","Traité"]};
const botLink=(h,l)=>`<a href="#${h}" data-bot-go="${h}">${esc(l)}</a>`;
function botDroits(){try{return typeof droitsInfo==="function"?droitsInfo(cur):cur.droits;}catch(e){return null;}}
function botOffer(){try{return typeof myOffer==="function"?myOffer():null;}catch(e){return null;}}
const botSite=()=>db.site||{};
function botPerm(){const s=botSite();return `<p><b>Permanence du CSE</b> : ${esc(s.permanence||"à définir")}</p><p>${esc(s.adresse||"")}</p><p>${s.tel?esc(s.tel):""}${s.tel&&s.email?" · ":""}${s.email?`<a href="mailto:${esc(s.email)}">${esc(s.email)}</a>`:""}</p>`;}
function botCv(){
  const o=botOffer(),cv=db.cv||{tiers:[]},y=new Date().getFullYear();
  let h=`<p>Le CSE propose chaque année des chèques-vacances, <b>sans obligation d’achat</b>. Votre droit dépend de votre classification et de votre situation familiale.</p>`;
  if(o&&o.total!=null)h+=`<p><b>Votre offre ${y}</b> : droit de ${money(o.total)}, ${o.pct} % pris en charge par le CSE (${money(o.charge)}), <b>reste à payer ${money(o.payer)}</b>.</p>`;
  else h+=`<p>Votre droit sera calculé dès que votre situation et votre classification seront renseignées : ${botLink("droits","Mes droits")}.</p>`;
  if(cv.tiers&&cv.tiers.length)h+=`<p class="bot-sm">Barème : ${cv.tiers.map(t=>`classes ${t.cmin}-${t.cmax} : ${money(t.base)} à ${t.pct} %`).join(" · ")}. Supplément couple ${money(cv.coupleEur||0)} et par enfant ${money(cv.enfantEur||0)} ; les enfants ayant atteint 16 ans dans l’année ne comptent plus.</p>`;
  return h+`<p>${botLink("cheques","Voir ma page Chèques-vacances")}</p>`;
}
function botEnf(){return `<p>Dans le calcul des chèques-vacances, <b>un enfant qui atteint 16 ans (ou plus) dans l’année n’ouvre plus droit au supplément enfant</b>. Indiquez l’année de naissance de chaque enfant dans ${botLink("droits","Mes droits")} ; si elle manque, l’enfant reste compté.</p>`;}
function botRemb(){
  const y=String(new Date().getFullYear());
  const rows=RTYPES.map(t=>{const ru=rulesOf(t);if(!ru)return "";const used=rUsed(cur.id,t,y,"");
    return `<li><b>${esc(ru.label)}</b> : ${ru.taux} % du montant payé, ${esc(capTxt(ru))}${ru.annuel>0?` — déjà accordé ${money(used)}, <b>reste ${money(Math.max(0,rCapAn(ru)-used))}</b>`:""}${ru.actif?"":" (demandes fermées)"}</li>`;}).join("");
  return `<p>Les remboursements concernent les <b>sorties</b> et les <b>activités sportives et culturelles (ASC)</b>. Chaque type a son plafond, sans lien avec la boutique.</p><ul>${rows}</ul><p>Joignez votre justificatif à la demande : ${botLink("remboursements","Faire une demande")}</p>`;
}
function botDr(){
  const d=botDroits()||{},st={validated:"validé",pending:"en vérification",refused:"refusé",missing:"à fournir"};
  if(!d.situation||!d.classif)return `<p>Votre situation (famille, enfants, classification) n’est pas encore renseignée. Complétez-la dans ${botLink("droits","Mes droits")} : elle sert au calcul de vos chèques-vacances.</p>`;
  const req=(d.requis||[]).map(q=>`<li>${esc(q.label)} : <b>${st[q.statut]||esc(q.statut)}</b></li>`).join("");
  return `<p>Pièces demandées pour votre dossier :</p><ul>${req}</ul><p>Vous pouvez les déposer par glisser-déposer (PDF, JPEG ou PNG, 5 Mo) dans ${botLink("droits","Mes droits")}. Une déclaration modifiée remet les pièces validées en vérification.</p>`;
}
function botBout(){const n=(db.orders||[]).filter(o=>o.userId===cur.id&&o.statut!=="cancelled").length;
  return `<p>Les articles de la ${botLink("boutique","boutique")} sont déjà au <b>tarif préférentiel CSE</b> : pas de budget ni de plafond d’achat. Ajoutez-les au panier puis validez votre commande ; le retrait se fait au local du CSE.</p><p>${n?`Vous avez ${n} commande${n>1?"s":""} : `:""}${botLink("commandes","Suivre mes commandes")}</p>`;}
function botPresta(){const l=(db.partners||[]).filter(p=>p.actif!==false).map(p=>esc(p.nom)).slice(0,8);return `<p>Prestataires partenaires : ${l.length?l.join(", "):"aucun pour le moment"}. Certains proposent un catalogue à consulter (PDF) sur la page ${botLink("partenaires","Partenaires")}.</p>`;}
function botAgenda(){const t=new Date().toISOString().slice(0,10),ev=(db.events||[]).filter(e=>e.date>=t).sort((a,b)=>a.date.localeCompare(b.date)).slice(0,3);
  return ev.length?`<p>Prochaines dates :</p><ul>${ev.map(e=>`<li><b>${esc(e.titre)}</b> — ${esc(fmtDay(e.date))}${e.lieu?", "+esc(e.lieu):""}</li>`).join("")}</ul><p>${botLink("actualites","Actualités et agenda")}</p>`:`<p>Aucun événement à venir pour l’instant. ${botLink("actualites","Actualités et agenda")}</p>`;}
const BOT_TOPICS=[
 {id:"perm",chip:"Horaires de permanence",k:["permanence","horaire","horaires","heure","heures","ouvert","ouverture","ouvre","quand","local","passer","venir","adresse","bureau","ou se trouve"],a:botPerm},
 {id:"contact",chip:"Coordonnées du CSE",k:["contact","joindre","telephone","tel","mail","email","coordonnees","appeler","numero","courriel"],a:botPerm},
 {id:"enf",k:["16 ans","enfant","enfants","majeur","age","supplement"],a:botEnf},
 {id:"cv",chip:"Chèques-vacances",k:["cheque","cheques","vacances","cv","ancv"],a:botCv},
 {id:"remb",chip:"Remboursements",k:["rembours","remboursement","remboursements","remboursees","sortie","sorties","asc","sport","sportive","culturelle","activite","activites","subvention","plafond","taux"],a:botRemb},
 {id:"dr",chip:"Mes droits et justificatifs",k:["droit","droits","justificatif","justificatifs","dossier","document","documents","piece","pieces","livret","fiche de paie","paie","domicile","situation","classification","pacs","declaration"],a:botDr},
 {id:"bout",chip:"Boutique et commandes",k:["boutique","commande","commandes","acheter","achat","article","articles","panier","prix","tarif","tarifs","retrait","livraison","cadeau","chocolat","chocolats","cinema"],a:botBout},
 {id:"presta",chip:"Prestataires et catalogues",k:["prestataire","prestataires","partenaire","partenaires","catalogue","catalogues","offre","offres","avantage","avantages"],a:botPresta},
 {id:"agenda",chip:"Agenda et actualités",k:["agenda","evenement","evenements","actualite","actualites","prochain","prochaine","date limite","noel"],a:botAgenda},
 {id:"mdp",k:["mot de passe","mdp","connexion","connecter","identifiant","password","oublie"],a:()=>`<p>Pour changer votre mot de passe, utilisez le bouton « Mot de passe » en haut de la page. Mot de passe oublié ? Demandez à un membre du CSE de le réinitialiser : il vous remettra un mot de passe provisoire à changer à la première connexion.</p>`,human:true},
 {id:"human",k:["membre","humain","quelqu un","parler","conseiller","personne","secretaire","tresorier","elu","elus","representant","ecrire","message","messages","reclamation","probleme","aider"],human:"go"},
 {id:"hello",k:["bonjour","salut","hello","coucou","bonsoir"],a:()=>`<p>Bonjour ! Posez-moi votre question sur vos droits, les remboursements, les chèques-vacances, la boutique ou les horaires de permanence.</p>`},
 {id:"merci",k:["merci","parfait","super","genial"],a:()=>`<p>Avec plaisir ! N’hésitez pas si vous avez une autre question.</p>`},
 {id:"aide",k:["aide","help","menu","que peux tu","sais tu faire"],a:()=>`<p>Je peux vous renseigner sur vos droits et justificatifs, les chèques-vacances, les remboursements (sorties et ASC), la boutique, les prestataires, l’agenda et les horaires de permanence. Pour tout le reste, un membre du CSE vous répond.</p>`}
];
function botMatch(text){
  const n=botNorm(text);let best=null,bs=0;
  BOT_TOPICS.forEach(t=>{let s=0;t.k.forEach(k=>{const kk=botNorm(k);if(n.includes(kk))s+=kk.trim().length>=5?2:1;});if(s>bs){bs=s;best=t;}});
  return bs>0?best:null;
}
const botChipsMain=()=>[...BOT_TOPICS.filter(t=>t.chip).slice(0,7).map(t=>({l:t.chip,q:t.chip})),{l:"Contacter un membre du CSE",act:"contact"}];
function botPush(who,html,extra){botSt.log.push(Object.assign({who,html},extra||{}));botDraw();}
function botReply(text){
  const t=botMatch(text);
  if(t&&t.human==="go"){botPush("bot","<p>Bien sûr : je transmets votre message à un membre du CSE, qui vous répondra directement ici.</p>");botContact(text);return;}
  if(t){let h="";try{h=t.a();}catch(e){h="<p>Je n’ai pas pu calculer cette réponse.</p>";}
    botPush("bot",h,{chips:t.human?[{l:"Contacter un membre du CSE",act:"contact"}]:[{l:"Contacter un membre du CSE",act:"contact"},{l:"Autre question",act:"menu"}]});return;}
  botPush("bot","<p>Je n’ai pas de réponse précise à cette question. Je peux la transmettre à un membre du CSE, ou vous pouvez choisir un sujet ci-dessous.</p>",{chips:[{l:"Envoyer ma question au CSE",act:"contact",q:text},...botChipsMain().slice(0,4)]});
}
function botContact(prefill){
  botPush("bot",`<form class="bot-contact" data-bot-form><label>Sujet<input name="sujet" maxlength="120" required value="${esc(String(prefill||"").slice(0,120))}" placeholder="Ex. Question sur mon dossier"></label><label>Votre message<textarea name="texte" maxlength="1000" rows="4" required placeholder="Décrivez votre demande…">${esc(prefill||"")}</textarea></label><div class="bot-err" role="alert" hidden></div><div class="bot-btns"><button class="btn red small" type="submit">Envoyer au CSE</button><button class="btn ghost small" type="button" data-bot-act="menu">Annuler</button></div></form>`,{form:true});
}
function botMine_(){
  const l=botMine();botMarkSeen();botBadge();
  botPush("bot",l.length?`<p>Vos conversations avec le CSE :</p>`+l.slice(0,5).map(m=>{const la=chLast(m),u=chUnread(m,false);return `<div class="bot-msg" data-th-open="${m.id}" role="button" tabindex="0"><div><span class="ref">${esc(m.ref)}</span> <span class="pill ${u?"pending":(BOT_ST[m.statut]||[""])[0]}">${u?u+" nouveau"+(u>1?"x":""):(m.statut==="done"?"Réponse reçue":"En attente")}</span></div><b>${esc(m.sujet)}</b><p class="bot-sm">${la.role==="admin"?"<b>CSE :</b> ":"Vous : "}${esc(String(la.texte).slice(0,140))}${String(la.texte).length>140?"…":""}</p></div>`;}).join(""):"<p>Vous n’avez encore envoyé aucun message.</p>",{chips:(l.length?[{l:"Ouvrir la conversation",act:"msgr"}]:[]).concat([{l:"Écrire au CSE",act:"contact"}])});
}
function botThOpen(id){botSt.th=id;botSt.thSig="";botThDraw(true);}
function botThDraw(force){
  const p=document.getElementById("bot");if(!p)return;
  let box=document.getElementById("bot-th");
  if(!box){box=document.createElement("div");box.id="bot-th";box.className="bot-th";p.appendChild(box);}
  const m=botSt.th&&chMine(false).find(x=>x.id===botSt.th);
  if(!m){botSt.th=null;p.classList.remove("th-mode");box.innerHTML="";return;}
  p.classList.add("th-mode");
  if(botSt.open&&chUnread(m,false)){chFil(m).forEach(x=>{if(x.role==="admin")x.lu=true;});chatRead(m.id);setTimeout(()=>{renderChrome();},0);}
  const sig=JSON.stringify(chFil(m).map(x=>[x.id,x.lu]));
  if(!force&&sig===botSt.thSig)return;botSt.thSig=sig;
  const a=document.activeElement,keep=a&&a.id==="bot-thin",pos=keep?a.selectionStart:0;
  box.innerHTML=`<div class="bot-thh"><button type="button" class="bot-chip" data-th="back" aria-label="Retour à l’assistant">${ico("back")}</button><b>${esc(m.sujet)}</b><a href="#messagerie" data-th="wide" data-bot-go="messagerie">Agrandir</a></div><div class="ch-log" id="bot-thlog">${chBubbles(m,false)}</div><div class="ch-row"><textarea id="bot-thin" rows="2" maxlength="1000" placeholder="Votre message… (Entrée pour envoyer)" aria-label="Votre message">${esc(chtSt.draft[m.id]||"")}</textarea><button type="button" class="btn red small" data-th="send" aria-label="Envoyer">${ico("send")}</button></div>`;
  const lg=document.getElementById("bot-thlog");if(lg)lg.scrollTop=lg.scrollHeight;
  if(keep){const n=document.getElementById("bot-thin");if(n){n.focus();try{n.setSelectionRange(pos,pos);}catch(e){}}}
}
async function botThSend(){
  const id=botSt.th,t=(chtSt.draft[id]||"").trim();if(!id||!t||chtSt.busy)return;
  chtSt.busy=true;const err=await chatPost(id,t);chtSt.busy=false;
  if(err){toast(err);return;}
  chtSt.draft[id]="";renderChrome();botThDraw(true);
  const n=document.getElementById("bot-thin");if(n&&window.innerWidth>760)try{n.focus();}catch(e){}
}
function botGreet(){
  const f=(cur.nom||"").split(" ")[0];
  botPush("bot",`<p>Bonjour ${esc(f)} 👋 Je suis l’assistant du CSE. Je réponds à vos questions sur vos droits, les remboursements, les chèques-vacances ou les horaires de permanence, et je peux écrire à un membre du CSE pour vous.</p>`,{chips:botChipsMain()});
}
function botDraw(){
  const lg=document.getElementById("bot-log");if(!lg)return;
  lg.innerHTML=botSt.log.map((m,i)=>`<div class="bot-m ${m.who==='bot'?'cse':'me'}"><div class="bot-b">${m.html}</div>${m.chips&&i===botSt.log.length-1?`<div class="bot-chips">${m.chips.map((c,j)=>`<button type="button" class="bot-chip" data-bot-chip="${j}">${esc(c.l)}</button>`).join("")}</div>`:""}</div>`).join("");
  lg.scrollTop=lg.scrollHeight;
}
function botBadge(){const f=document.getElementById("bot-fab");if(!f)return;if(botSt.th&&botSt.open)botThDraw();const n=botUnseen();f.classList.toggle("has-new",n>0);f.setAttribute("aria-label",(botSt.open?"Fermer":"Ouvrir")+" l’assistant du CSE"+(n?" ("+n+" réponse"+(n>1?"s":"")+" reçue"+(n>1?"s":"")+")":""));}
function botToggle(open){
  botSt.open=open===undefined?!botSt.open:open;
  const p=document.getElementById("bot"),f=document.getElementById("bot-fab");if(!p)return;
  p.hidden=!botSt.open;f.setAttribute("aria-expanded",botSt.open?"true":"false");
  if(botSt.open){if(!botSt.log.length){botGreet();if(botUnseen())botMine_();}botDraw();const q=document.getElementById("bot-q");if(q&&window.innerWidth>760)try{q.focus();}catch(e){}}
  botBadge();
}
function botMount(){
  try{
    if(!cur||isAdmin()){const a=document.getElementById("bot-fab"),b=document.getElementById("bot");if(a)a.remove();if(b)b.remove();botSt.open=false;botSt.uid=null;botSt.log=[];return;}
    if(botSt.uid!==cur.id){botSt.uid=cur.id;botSt.log=[];botSt.open=false;}
    if(!document.getElementById("bot-fab")){
      const f=document.createElement("button");f.id="bot-fab";f.type="button";f.className="bot-fab";f.setAttribute("aria-expanded","false");f.setAttribute("aria-controls","bot");
      f.innerHTML=ico("chat")+'<span class="lbl">Assistant</span><i class="bot-dot" aria-hidden="true"></i>';
      const p=document.createElement("section");p.id="bot";p.className="bot";p.hidden=true;p.setAttribute("role","dialog");p.setAttribute("aria-label","Assistant du CSE");
      p.innerHTML=`<header class="bot-h"><span class="bot-av">${ico("chat")}</span><div><b>Assistant du CSE</b><span>Réponses immédiates · un membre du CSE si besoin</span></div><button type="button" class="bot-x" id="bot-x" aria-label="Fermer l’assistant">${ico("x")}</button></header>
      <div class="bot-log" id="bot-log" aria-live="polite"></div>
      <div class="bot-tools"><button type="button" class="bot-chip" data-bot-act="contact">${ico("person")} Contacter un membre du CSE</button><button type="button" class="bot-chip" data-bot-act="mine">Mes messages</button></div>
      <form class="bot-in" id="bot-form" autocomplete="off"><input id="bot-q" maxlength="200" placeholder="Posez votre question…" aria-label="Votre question"><button class="btn red small" type="submit" aria-label="Envoyer">${ico("send")}</button></form>`;
      document.body.appendChild(f);document.body.appendChild(p);
      f.addEventListener("click",()=>botToggle());
      p.addEventListener("click",e=>{
        if(e.target.closest("#bot-x")){botToggle(false);return;}
        const th=e.target.closest("[data-th]");
        if(th){const k=th.dataset.th;if(k==="back"){botSt.th=null;botThDraw();}else if(k==="send")botThSend();else if(k==="wide"){chtSt.sel=botSt.th;botSt.th=null;botThDraw();if(window.innerWidth<=760)botToggle(false);if(location.hash==="#messagerie")render();}return;}
        const to=e.target.closest("[data-th-open]");if(to){botThOpen(to.dataset.thOpen);return;}
        const g=e.target.closest("[data-bot-go]");if(g){if(window.innerWidth<=760)botToggle(false);return;}
        const ch=e.target.closest("[data-bot-chip]");
        if(ch){const last=botSt.log[botSt.log.length-1],c=last&&last.chips&&last.chips[+ch.dataset.botChip];if(c)botChip(c);return;}
        const a=e.target.closest("[data-bot-act]");if(a)botChip({act:a.dataset.botAct,l:a.textContent.trim()});
      });
      p.addEventListener("submit",async e=>{
        e.preventDefault();
        if(e.target.id==="bot-form"){const q=document.getElementById("bot-q"),v=q.value.trim();if(!v)return;q.value="";botPush("me","<p>"+esc(v)+"</p>");botReply(v);return;}
        if(e.target.matches("[data-bot-form]")){
          const fm=e.target,er=fm.querySelector(".bot-err"),btn=fm.querySelector("[type=submit]");er.hidden=true;btn.disabled=true;
          let err="";try{err=await botSendMsg(fm.sujet.value.trim(),fm.texte.value.trim());}catch(x){err=x.message||"Envoi impossible.";}
          btn.disabled=false;
          if(err){er.textContent=err;er.hidden=false;return;}
          const idx=botSt.log.findIndex(m=>m.form);if(idx>=0)botSt.log.splice(idx,1);
          botPush("bot","<p>✅ Votre message a bien été transmis à l’équipe du CSE. Vous pouvez poursuivre l’échange dans votre messagerie.</p>",{chips:[{l:"Ouvrir la conversation",act:"msgr"},{l:"Autre question",act:"menu"}]});
        }
      });
      p.addEventListener("input",e=>{if(e.target.id==="bot-thin"&&botSt.th)chtSt.draft[botSt.th]=e.target.value;});
      p.addEventListener("keydown",e=>{if(e.target.id==="bot-thin"&&e.key==="Enter"&&!e.shiftKey&&!e.isComposing){e.preventDefault();botThSend();}});
      document.addEventListener("keydown",e=>{if(e.key==="Escape"&&botSt.open&&document.getElementById("modal").hidden)botToggle(false);});
    }
    botBadge();
  }catch(e){}
}
function botChip(c){
  if(c.act==="contact"){botPush("me","<p>"+esc(c.l||"Contacter un membre du CSE")+"</p>");botSt.log=botSt.log.filter(m=>!m.form);botContact(c.q||"");return;}
  if(c.act==="mine"){botMine_();return;}
  if(c.act==="msgr"){const l=botMine(),id=(chtSt.sel&&l.some(m=>m.id===chtSt.sel))?chtSt.sel:(l[0]&&l[0].id);if(id)botThOpen(id);else botMine_();return;}
  if(c.act==="menu"){botPush("bot","<p>Sur quel sujet puis-je vous aider ?</p>",{chips:botChipsMain()});return;}
  botPush("me","<p>"+esc(c.l)+"</p>");botReply(c.q||c.l);
}
ICONS.back='<path d="M15 5l-7 7 7 7"/>';
/* ================= Messagerie : conversations salarié ↔ CSE ================= */
var chtSt={sel:null,f:"todo",q:"",draft:{},busy:false};
const chFil=m=>(m.fil&&m.fil.length)?m.fil:[{id:m.id+"a",role:"salarie",texte:m.texte,created:m.created,lu:true}].concat(m.reponse?[{id:m.id+"b",role:"admin",texte:m.reponse,created:m.answered||m.created,lu:true}]:[]);
const chLast=m=>{const f=chFil(m);return f[f.length-1];};
const chUnread=(m,adm)=>chFil(m).filter(x=>x.role===(adm?"salarie":"admin")&&!x.lu).length;
const chMine=adm=>botAll().filter(m=>adm||(cur&&m.userId===cur.id));
const chUnreadTotal=adm=>chMine(adm).reduce((n,m)=>n+chUnread(m,adm),0);
const chHtml=t=>esc(t).replace(/\n/g,"<br>");
const chHour=iso=>{try{return new Date(iso).toLocaleTimeString("fr-FR",{hour:"2-digit",minute:"2-digit"});}catch(e){return "";}};
const chShort=iso=>{try{const d=new Date(iso);return d.toDateString()===new Date().toDateString()?chHour(iso):d.toLocaleDateString("fr-FR",{day:"2-digit",month:"2-digit"});}catch(e){return "";}};
const chDay=iso=>{try{const t=new Date(iso).toLocaleDateString("fr-FR",{weekday:"long",day:"numeric",month:"long"});return t.charAt(0).toUpperCase()+t.slice(1);}catch(e){return "";}};
const CH_QUICK=["Bien reçu, nous traitons votre demande.","Pouvez-vous nous donner plus de précisions ?","Votre demande est validée, merci.","Passez à la permanence du CSE pour finaliser."];
function chList(adm){
  let l=chMine(adm);
  if(adm){
    const q=botNorm(chtSt.q).trim();
    if(q)l=l.filter(m=>botNorm(userName(m.userId)+" "+m.ref+" "+m.sujet).includes(q));
    if(chtSt.f==="todo")l=l.filter(m=>m.statut==="new");
  }
  return l.slice().sort((a,b)=>String(chLast(b).created).localeCompare(String(chLast(a).created)));
}
function chBubbles(m,adm){
  const f=chFil(m),own=adm?"admin":"salarie";let day="",h="",lastOwn=-1;
  f.forEach((x,i)=>{if(x.role===own)lastOwn=i;});
  f.forEach((x,i)=>{
    const d=chDay(x.created);if(d!==day){day=d;h+=`<div class="ch-day"><span>${esc(d)}</span></div>`;}
    const mine=x.role===own;
    h+=`<div class="ch-m ${mine?"me":"them"}"><div class="ch-b">${chHtml(x.texte)}</div><div class="ch-t">${mine?"":esc(adm?userName(m.userId):"CSE")+" · "}${esc(chHour(x.created))}${mine&&i===lastOwn?(x.lu?" · Lu":" · Envoyé"):""}</div></div>`;
  });
  return h;
}
function chThread(m,adm){
  const h=chBubbles(m,adm);
  const st=adm?(m.statut==="new"?["pending","À répondre"]:["ok","Traité"]):(m.statut==="new"?["pending","En attente de réponse"]:["ok","Répondu"]);
  return `<div class="ch-head"><button class="ch-back" data-act="ch-back" aria-label="Retour aux conversations">${ico("back")}</button><div class="ch-hm"><b>${esc(m.sujet)}</b><span>${adm?esc(userName(m.userId))+" · "+esc((byId(db.users,m.userId)||{}).mat||"")+" · ":""}${esc(m.ref)}</span></div><span class="pill ${st[0]}">${st[1]}</span>${adm?(m.statut==="new"?`<button class="btn small" data-act="ch-done" data-id="${m.id}">Marquer traité</button>`:`<button class="btn small ghost" data-act="ch-open" data-id="${m.id}">Rouvrir</button>`):""}</div>
  <div class="ch-log" id="chat-log" tabindex="0" aria-label="Messages de la conversation">${h}</div>
  <div class="ch-comp">${adm?`<div class="ch-quick">${CH_QUICK.map((t,i)=>`<button type="button" data-act="ch-quick" data-i="${i}">${esc(t)}</button>`).join("")}</div>`:""}<div class="ch-row"><textarea id="chat-in" rows="2" maxlength="1000" placeholder="${adm?"Répondre au salarié…":"Écrire au CSE…"} (Entrée pour envoyer)" aria-label="Votre message">${esc(chtSt.draft[m.id]||"")}</textarea><button class="btn red" data-act="ch-send" aria-label="Envoyer">${ico("send")}</button></div></div>`;
}
function vChat(adm){
  const l=chList(adm);
  let sel=chtSt.sel?chMine(adm).find(m=>m.id===chtSt.sel):null;
  if(!sel){chtSt.sel=null;if(window.innerWidth>860&&l.length){sel=l[0];chtSt.sel=sel.id;}}
  const todo=botAll().filter(m=>m.statut==="new").length;
  const items=l.map(m=>{
    const la=chLast(m),u=chUnread(m,adm),mineLast=la.role===(adm?"admin":"salarie");
    return `<button class="ch-it${m.id===chtSt.sel?" on":""}${u?" unread":""}" data-act="ch-sel" data-id="${m.id}"><span class="ch-av">${esc(adm?initials(userName(m.userId)):"CSE")}</span><span class="ch-im"><span class="ch-il"><b>${esc(adm?userName(m.userId):m.sujet)}</b><time>${esc(chShort(la.created))}</time></span><span class="ch-is">${adm?esc(m.sujet)+" — ":""}${mineLast?"Vous : ":""}${esc(la.texte)}</span></span>${u?`<span class="ch-n" aria-label="${u} non lu">${u}</span>`:(m.statut==="new"&&adm?'<span class="ch-n todo" aria-label="À répondre"></span>':"")}</button>`;
  }).join("");
  const top=adm?`<div class="ch-flt"><button class="${chtSt.f==="todo"?"on":""}" data-act="ch-flt" data-f="todo">À répondre${todo?" ("+todo+")":""}</button><button class="${chtSt.f==="all"?"on":""}" data-act="ch-flt" data-f="all">Toutes</button></div><input type="search" id="ch-q" value="${esc(chtSt.q)}" placeholder="Rechercher un nom, un sujet…" aria-label="Rechercher une conversation">`
    :`<button class="btn red" data-act="ch-new">${ico("chat")} Nouvelle conversation</button>`;
  return `<div class="page-head"><div><h2>${adm?"Messages des <span>salariés</span>":"Ma <span>messagerie</span>"}</h2><p>${adm?"Discutez avec les salariés : chaque réponse apparaît chez eux, et leurs relances ici.":"Échangez directement avec l’équipe du CSE. Vous retrouvez ici toutes vos conversations."}</p></div></div>
  <div class="chat-app${sel?" has-sel":""}"><aside class="ch-side" aria-label="Conversations"><div class="ch-top">${top}</div><div class="ch-items">${items||`<p class="ch-empty">${adm?(chtSt.f==="todo"?"Aucune conversation à traiter. 🎉":"Aucune conversation."):"Aucune conversation pour le moment."}</p>`}</div></aside>
  <section class="ch-main">${sel?chThread(sel,adm):`<div class="ch-none">${ico("chat")}<p>Sélectionnez une conversation${adm?"":" ou démarrez-en une nouvelle"}.</p></div>`}</section></div>`;
}
const vMessagerie=()=>vChat(false);
const vAdminMessages=()=>vChat(true);
/* accès aux données : isolés pour pouvoir être remplacés (version autonome de démonstration) */
async function chatPost(id,t){try{await api("POST","/api/messages/"+id+"/reply",{texte:t});}catch(e){return e.message;}try{await reload();}catch(x){}return "";}
function chatRead(id){api("POST","/api/messages/"+id+"/read").catch(()=>{});}
async function chatSend(){
  const id=chtSt.sel,t=(chtSt.draft[id]||"").trim();if(!id||!t||chtSt.busy)return;
  chtSt.busy=true;
  const err=await chatPost(id,t);
  chtSt.busy=false;
  if(err){toast(err);return;}
  chtSt.draft[id]="";renderChrome();render();
  const i=document.getElementById("chat-in");if(i&&window.innerWidth>860)try{i.focus();}catch(e){}
}
function chatAfterRender(){
  const on=curRoute==="messagerie"||curRoute==="admin-messages";
  if(document.body&&document.body.classList)document.body.classList.toggle("on-chat",on);
  if(!on)return;
  const lg=document.getElementById("chat-log");if(lg)lg.scrollTop=lg.scrollHeight;
  const adm=isAdmin(),m=chtSt.sel&&chMine(adm).find(x=>x.id===chtSt.sel);
  if(m&&chUnread(m,adm)&&!document.hidden){
    chFil(m).forEach(x=>{if(x.role===(adm?"salarie":"admin"))x.lu=true;});
    chatRead(m.id);renderChrome();refresh();
  }
}
Object.assign(A,{
  "ch-sel"(d){chtSt.sel=d.id;render();},
  "ch-back"(){chtSt.sel=null;render();},
  "ch-flt"(d){chtSt.f=d.f;chtSt.sel=null;render();},
  "ch-send"(){chatSend();},
  "ch-quick"(d){const id=chtSt.sel;if(!id)return;chtSt.draft[id]=CH_QUICK[+d.i]||"";render();const i=document.getElementById("chat-in");if(i)try{i.focus();}catch(e){}},
  "ch-new"(){openForm({title:"Nouvelle conversation",values:{sujet:"",texte:""},fields:[{k:"sujet",label:"Sujet",req:1,max:120},{k:"texte",label:"Votre message",type:"textarea",req:1,max:1000}],onSave:v=>botSendMsg(v.sujet.trim(),v.texte.trim())});},
  "ch-done"(d){botAnswerMsg(d.id,null,"done").then(e=>{if(e)toast(e);});},
  "ch-open"(d){botAnswerMsg(d.id,null,"new").then(e=>{if(e)toast(e);});}
});
view.addEventListener("input",e=>{
  if(e.target.id==="ch-q"){chtSt.q=e.target.value;refresh();}
  else if(e.target.id==="chat-in"&&chtSt.sel)chtSt.draft[chtSt.sel]=e.target.value;
});
view.addEventListener("keydown",e=>{if(e.target.id==="chat-in"&&e.key==="Enter"&&!e.shiftKey&&!e.isComposing){e.preventDefault();chatSend();}});
async function botSendMsg(sujet,texte){let r;try{r=await api("POST","/api/messages",{sujet,texte});}catch(e){return e.message;}try{await reload();}catch(x){}if(r&&r.id)chtSt.sel=r.id;renderChrome();if(curRoute==="messagerie")render();return "";}
async function botAnswerMsg(id,rep,st){const m=botAll().find(x=>x.id===id);return save("PUT","/api/messages/"+id,{reponse:rep===null?(m?m.reponse:""):rep,statut:rep?"done":st},rep!==null?"Réponse envoyée":"");}

/* ================= Démarrage ================= */
(async function(){
  try{CONFIG=await api("GET","/api/config");}catch(e){}
  $("login-part").hidden=!!CONFIG.setup;$("setup-form").hidden=!CONFIG.setup;
  if(CONFIG.siteName){document.title=CONFIG.siteName;}
  try{applyLogo();}catch(e){}
  try{await reload();startSession(cur,false);}catch(e){showLogin();}
})();
