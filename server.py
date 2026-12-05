#!/usr/bin/env python3
"""Serveur du site CSE : API JSON, authentification, base SQLite et fichiers statiques.

Bibliothèque standard uniquement (Python 3.9 ou plus récent). Aucune installation requise.

Démarrage : python3 server.py, puis ouvrir le site : la première visite propose de créer
le compte administrateur (ou définir CSE_ADMIN_EMAIL et CSE_ADMIN_PASSWORD avant le démarrage).
"""
import argparse
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
import traceback
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

BASE = Path(__file__).resolve().parent
STATIC = BASE / "static"
DB_PATH = Path(os.environ.get("CSE_DB", str(BASE / "data" / "cse.sqlite3")))
SECURE_COOKIES = os.environ.get("CSE_SECURE_COOKIES") == "1"
SESSION_HOURS = int(os.environ.get("CSE_SESSION_HOURS", "12"))
PBKDF2_ITERS = 240_000
MAX_BODY = 1_000_000
MAX_FILE = 5 * 1024 * 1024
MAX_FILES_PER_REFUND = 5
MAX_IMAGE = 2 * 1024 * 1024
SITUATIONS = {"seul": "Seul(e)", "marie": "Marié(e)", "pacse": "Pacsé(e)", "concubin": "Concubin(e) / union libre"}
COUPLE = ("marie", "pacse", "concubin")
KINDS = {"famille": "Livret de famille ou attestation de PACS", "domicile": "Justificatif de domicile", "paie": "Dernière fiche de paie"}
# Convention collective nationale de la métallurgie (classification 2024) : groupe d'emplois -> classes
GROUP_CLASSES = {"A": (1, 2), "B": (3, 4), "C": (5, 6), "D": (7, 8), "E": (9, 10), "F": (11, 12), "G": (13, 14), "H": (15, 16), "I": (17, 18)}
MAX_DOCS_PER_KIND = 4
TEMP_ALPHABET = "abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"

CATS = ["Billetterie", "Gastronomie", "Loisirs", "Voyages", "Sport et bien-être", "Culture", "Services"]
ORDER_STATUS = {"pending": "En attente", "validated": "Validée", "ready": "Prête à retirer", "delivered": "Remise", "cancelled": "Annulée"}
STOCK = {"ok": "Disponible", "indispo": "Indisponible", "rupture": "Rupture de stock"}
REFUND_STATUS = {"pending": "En attente", "approved": "Acceptée", "paid": "Remboursée", "refused": "Refusée", "cancelled": "Annulée"}
REFUND_TYPES = ["sortie", "sport"]
SITE_DEFAULT = {
    "nom": "CSE · Espace salariés",
    "email": "cse@entreprise.test",
    "tel": "01 00 00 00 00",
    "adresse": "Local du CSE",
    "permanence": "À définir",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE, nom TEXT NOT NULL, mat TEXT,
  role TEXT NOT NULL CHECK (role IN ('admin','salarie')),
  plafond_c INTEGER NOT NULL DEFAULT 0, actif INTEGER NOT NULL DEFAULT 1,
  pw_hash TEXT NOT NULL, created TEXT NOT NULL, must_change INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created TEXT NOT NULL, expires TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS login_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, email TEXT NOT NULL, ok INTEGER NOT NULL, ip TEXT);
CREATE INDEX IF NOT EXISTS idx_login_email ON login_log(email, at);
CREATE TABLE IF NOT EXISTS partners (
  id TEXT PRIMARY KEY, nom TEXT NOT NULL, cat TEXT NOT NULL, descr TEXT NOT NULL DEFAULT '',
  avantage TEXT NOT NULL DEFAULT '', conditions TEXT NOT NULL DEFAULT '', contact TEXT NOT NULL DEFAULT '',
  actif INTEGER NOT NULL DEFAULT 1, seq INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS items (
  id TEXT PRIMARY KEY, partner_id TEXT NOT NULL REFERENCES partners(id) ON DELETE CASCADE,
  nom TEXT NOT NULL, pup_c INTEGER NOT NULL, pu_c INTEGER NOT NULL,
  stock TEXT NOT NULL DEFAULT 'ok', actif INTEGER NOT NULL DEFAULT 1, seq INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS cv_tiers (
  id INTEGER PRIMARY KEY AUTOINCREMENT, cmin INTEGER NOT NULL, cmax INTEGER NOT NULL, base_c INTEGER NOT NULL DEFAULT 0, pct INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS cv_requests (
  id TEXT PRIMARY KEY, ref TEXT NOT NULL UNIQUE, user_id TEXT NOT NULL REFERENCES users(id),
  epargne_c INTEGER NOT NULL, abond_c INTEGER NOT NULL, total_c INTEGER NOT NULL, pct INTEGER NOT NULL,
  statut TEXT NOT NULL, reponse TEXT NOT NULL DEFAULT '', created TEXT NOT NULL, year INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS messages (
  id TEXT PRIMARY KEY, ref TEXT NOT NULL UNIQUE, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  sujet TEXT NOT NULL, texte TEXT NOT NULL, statut TEXT NOT NULL DEFAULT 'new', reponse TEXT NOT NULL DEFAULT '',
  created TEXT NOT NULL, answered TEXT);
CREATE TABLE IF NOT EXISTS chat_msgs (
  id TEXT PRIMARY KEY, thread_id TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE, author_id TEXT NOT NULL,
  role TEXT NOT NULL, texte TEXT NOT NULL, created TEXT NOT NULL, lu INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS idx_chat_thread ON chat_msgs(thread_id, created);
CREATE TABLE IF NOT EXISTS images (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, owner_id TEXT NOT NULL, mime TEXT NOT NULL, data BLOB NOT NULL, created TEXT NOT NULL,
  UNIQUE(kind, owner_id));
CREATE TABLE IF NOT EXISTS catalogs (
  id TEXT PRIMARY KEY, partner_id TEXT NOT NULL UNIQUE REFERENCES partners(id) ON DELETE CASCADE,
  name TEXT NOT NULL, mime TEXT NOT NULL, size INTEGER NOT NULL, data BLOB NOT NULL, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS orders (
  id TEXT PRIMARY KEY, ref TEXT NOT NULL UNIQUE, user_id TEXT NOT NULL REFERENCES users(id),
  statut TEXT NOT NULL, created TEXT, year INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS idx_orders_user ON orders(user_id);
CREATE TABLE IF NOT EXISTS order_lines (
  id INTEGER PRIMARY KEY AUTOINCREMENT, order_id TEXT NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  item_id TEXT, partner_id TEXT, partner TEXT NOT NULL, nom TEXT NOT NULL,
  qte INTEGER NOT NULL, pu_c INTEGER NOT NULL, pup_c INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS refund_rules (
  type TEXT PRIMARY KEY, label TEXT NOT NULL, taux REAL NOT NULL, plafond_c INTEGER NOT NULL,
  annuel_c INTEGER NOT NULL, actif INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS refunds (
  id TEXT PRIMARY KEY, ref TEXT NOT NULL UNIQUE, user_id TEXT NOT NULL REFERENCES users(id),
  type TEXT NOT NULL, titre TEXT NOT NULL, date TEXT NOT NULL, montant_c INTEGER NOT NULL,
  justif TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', statut TEXT NOT NULL,
  accorde_c INTEGER NOT NULL DEFAULT 0, reponse TEXT NOT NULL DEFAULT '', created TEXT NOT NULL, processed TEXT);
CREATE INDEX IF NOT EXISTS idx_refunds_user ON refunds(user_id);
CREATE TABLE IF NOT EXISTS attachments (
  id TEXT PRIMARY KEY, refund_id TEXT NOT NULL REFERENCES refunds(id) ON DELETE CASCADE,
  user_id TEXT NOT NULL, name TEXT NOT NULL, mime TEXT NOT NULL, size INTEGER NOT NULL,
  data BLOB NOT NULL, created TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_att_refund ON attachments(refund_id);
CREATE TABLE IF NOT EXISTS rights_docs (
  id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind TEXT NOT NULL, name TEXT NOT NULL, mime TEXT NOT NULL, size INTEGER NOT NULL, data BLOB NOT NULL,
  statut TEXT NOT NULL DEFAULT 'pending', note TEXT NOT NULL DEFAULT '', created TEXT NOT NULL, reviewed TEXT);
CREATE INDEX IF NOT EXISTS idx_rdocs_user ON rights_docs(user_id);
CREATE TABLE IF NOT EXISTS bareme_tiers (
  id INTEGER PRIMARY KEY AUTOINCREMENT, cmin INTEGER NOT NULL, cmax INTEGER NOT NULL, base_c INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS news (id TEXT PRIMARY KEY, titre TEXT NOT NULL, date TEXT NOT NULL, texte TEXT NOT NULL, seq INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, titre TEXT NOT NULL, date TEXT NOT NULL, lieu TEXT NOT NULL, texte TEXT NOT NULL DEFAULT '', seq INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS docs (id TEXT PRIMARY KEY, titre TEXT NOT NULL, descr TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '', seq INTEGER NOT NULL);
"""

_write_lock = threading.Lock()


# ----------------------------------------------------------------------------
# Utilitaires
# ----------------------------------------------------------------------------
class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def new_id():
    return uuid.uuid4().hex[:12]


def cents(x):
    return int(round(float(x) * 100))


def euros(c):
    return round(c / 100, 2)


def hash_pw(pw, salt=None, iters=PBKDF2_ITERS):
    salt = salt or secrets.token_bytes(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, iters)
    return "pbkdf2_sha256$%d$%s$%s" % (iters, salt.hex(), h.hex())


def check_pw(pw, stored):
    try:
        _, it, salt, h = stored.split("$")
        calc = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), bytes.fromhex(salt), int(it))
        return hmac.compare_digest(calc.hex(), h)
    except Exception:
        return False


DUMMY_HASH = hash_pw("dummy-password-for-timing")


def sha(token):
    return hashlib.sha256(token.encode()).hexdigest()


def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=15, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def tx(conn):
    """Transaction d'écriture : verrou d'écriture unique, annulation automatique en cas d'erreur."""
    with _write_lock:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise


def seq_next(conn, table):
    return conn.execute("SELECT COALESCE(MAX(seq),0)+1 FROM %s" % table).fetchone()[0]


# ----------------------------------------------------------------------------
# Validation
# ----------------------------------------------------------------------------
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def v_str(body, key, label, maxlen=200, required=False):
    v = body.get(key, "")
    if v is None:
        v = ""
    if not isinstance(v, str):
        raise ApiError(400, "Champ « %s » invalide." % label)
    v = v.strip()
    if required and not v:
        raise ApiError(400, "Renseignez « %s »." % label)
    if len(v) > maxlen:
        raise ApiError(400, "« %s » est trop long (%d caractères maximum)." % (label, maxlen))
    return v


def v_num(body, key, label, minv=0.0, maxv=1_000_000.0, required=True):
    v = body.get(key)
    if v is None or v == "":
        if required:
            raise ApiError(400, "Renseignez « %s »." % label)
        return None
    if isinstance(v, bool):
        raise ApiError(400, "« %s » doit être un nombre." % label)
    try:
        x = float(str(v).replace(",", "."))
    except ValueError:
        raise ApiError(400, "« %s » doit être un nombre." % label)
    if not math.isfinite(x) or x < minv or x > maxv:
        raise ApiError(400, "« %s » doit être compris entre %s et %s." % (label, minv, maxv))
    return x


def v_bool(body, key, default=True):
    v = body.get(key, default)
    return bool(v)


def v_date(body, key, label, required=True):
    v = v_str(body, key, label, 10, required)
    if not v:
        return ""
    try:
        datetime.strptime(v, "%Y-%m-%d")
    except ValueError:
        raise ApiError(400, "« %s » doit être une date (AAAA-MM-JJ)." % label)
    return v


def v_email(body):
    e = v_str(body, "email", "Adresse e-mail", 120, True).lower()
    if not EMAIL_RE.match(e):
        raise ApiError(400, "Adresse e-mail invalide.")
    return e


def v_link(v, label):
    if v and not v.startswith("https://"):
        raise ApiError(400, "« %s » doit commencer par https://" % label)
    return v


# ----------------------------------------------------------------------------
# Base de données : initialisation
# ----------------------------------------------------------------------------
def init_db():
    conn = connect()
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    ocols = [r["name"] for r in conn.execute("PRAGMA table_info(orders)")]
    if "paid_at" not in ocols:
        conn.execute("ALTER TABLE orders ADD COLUMN paid_at TEXT")
    rcols = [r["name"] for r in conn.execute("PRAGMA table_info(refunds)")]
    if "personnes" not in rcols:
        conn.execute("ALTER TABLE refunds ADD COLUMN personnes INTEGER NOT NULL DEFAULT 1")
    rrcols = [r["name"] for r in conn.execute("PRAGMA table_info(refund_rules)")]
    if "par_personne" not in rrcols:
        conn.execute("ALTER TABLE refund_rules ADD COLUMN par_personne INTEGER NOT NULL DEFAULT 0")
        conn.execute("ALTER TABLE refund_rules ADD COLUMN max_pers INTEGER NOT NULL DEFAULT 1")
    if not conn.execute("SELECT 1 FROM meta WHERE key='chat_v1'").fetchone():
        for m in conn.execute("SELECT * FROM messages ORDER BY created").fetchall():
            if conn.execute("SELECT 1 FROM chat_msgs WHERE thread_id=?", (m["id"],)).fetchone():
                continue
            conn.execute("INSERT INTO chat_msgs(id,thread_id,author_id,role,texte,created,lu) VALUES (?,?,?,'salarie',?,?,1)",
                         (new_id(), m["id"], m["user_id"], m["texte"], m["created"]))
            if m["reponse"]:
                conn.execute("INSERT INTO chat_msgs(id,thread_id,author_id,role,texte,created,lu) VALUES (?,?,'','admin',?,?,1)",
                             (new_id(), m["id"], m["reponse"], m["answered"] or m["created"]))
        conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES ('chat_v1','1')")
    cols = [r["name"] for r in conn.execute("PRAGMA table_info(users)")]
    if "must_change" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN must_change INTEGER NOT NULL DEFAULT 0")
    for col, ddl in (("situation", "TEXT"), ("enfants", "INTEGER NOT NULL DEFAULT 0"), ("classif", "TEXT"), ("enfants_nes", "TEXT")):
        if col not in cols:
            conn.execute("ALTER TABLE users ADD COLUMN %s %s" % (col, ddl))
    with tx(conn):
        if conn.execute("SELECT COUNT(*) FROM refund_rules").fetchone()[0] == 0:
            rules = [("sortie", "Sorties", 50, 4000, 15000, 1, 0, 1), ("sport", "Activités sportives et culturelles (ASC)", 50, 0, 20000, 1, 1, 4)]
            conn.executemany("INSERT INTO refund_rules VALUES (?,?,?,?,?,?,?,?)", rules)
        if not conn.execute("SELECT 1 FROM meta WHERE key='asc_foyer_v1'").fetchone():
            # ASC : 50 % par personne du foyer (4 maximum), plafonné à 200 € par personne et par an
            conn.execute("UPDATE refund_rules SET taux=50, plafond_c=0, annuel_c=20000, par_personne=1, max_pers=4 WHERE type='sport'")
            conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES ('asc_foyer_v1','1')")
        conn.execute("UPDATE refund_rules SET label='Sorties' WHERE type='sortie' AND label='Sortie'")
        conn.execute("UPDATE refund_rules SET label=? WHERE type='sport' AND label='Activité sportive'", ("Activités sportives et culturelles (ASC)",))
        if conn.execute("SELECT COUNT(*) FROM bareme_tiers").fetchone()[0] == 0 and not conn.execute("SELECT 1 FROM meta WHERE key='b_couple_c'").fetchone():
            # valeurs d'exemple à adapter dans l'administration (page « Droits »)
            conn.executemany("INSERT INTO bareme_tiers(cmin,cmax,base_c) VALUES (?,?,?)", [(1, 6, 30000), (7, 10, 25000), (11, 18, 20000)])
            for k, v in (("b_couple_c", "10000"), ("b_enfant_c", "7500"), ("b_enfant_max", "5"), ("require_dossier", "0")):
                conn.execute("INSERT OR IGNORE INTO meta(key,value) VALUES (?,?)", (k, v))
        if not any(r[1] == "base_c" for r in conn.execute("PRAGMA table_info(cv_tiers)")):  # ancienne version : on recrée la table
            conn.execute("DROP TABLE cv_tiers")
            conn.execute("CREATE TABLE cv_tiers (id INTEGER PRIMARY KEY AUTOINCREMENT, cmin INTEGER NOT NULL, cmax INTEGER NOT NULL, base_c INTEGER NOT NULL DEFAULT 0, pct INTEGER NOT NULL)")
            conn.execute("DELETE FROM meta WHERE key LIKE 'cv\\_%' ESCAPE '\\'")
        if conn.execute("SELECT COUNT(*) FROM cv_tiers").fetchone()[0] == 0 and not conn.execute("SELECT 1 FROM meta WHERE key='cv_couple'").fetchone():
            # barème par défaut (C6, marié, 2 enfants de moins de 16 ans : 500 € de chèques-vacances dont 90 % pris en charge -> 50 € à payer)
            conn.executemany("INSERT INTO cv_tiers(cmin,cmax,base_c,pct) VALUES (?,?,?,?)", [(1, 6, 30000, 90), (7, 10, 27000, 85), (11, 18, 6000, 60)])
            for k, v in (("cv_couple", "10"), ("cv_enfant", "5"), ("cv_max_pct", "90"), ("cv_couple_c", "10000"), ("cv_enfant_c", "5000"),
                         ("cv_enfant_max", "5"), ("cv_actif", "1")):
                conn.execute("INSERT OR IGNORE INTO meta(key,value) VALUES (?,?)", (k, v))
        if not conn.execute("SELECT 1 FROM meta WHERE key='cv_bareme_v3'").fetchone():  # barème 2026 demandé : appliqué une seule fois
            conn.execute("DELETE FROM cv_tiers")
            conn.executemany("INSERT INTO cv_tiers(cmin,cmax,base_c,pct) VALUES (?,?,?,?)", [(1, 6, 30000, 90), (7, 10, 27000, 85), (11, 18, 6000, 60)])
            conn.execute("INSERT INTO meta(key,value) VALUES ('cv_bareme_v3','1')")
        for k, v in SITE_DEFAULT.items():
            conn.execute("INSERT OR IGNORE INTO meta(key,value) VALUES (?,?)", ("site_" + k, v))
        email = os.environ.get("CSE_ADMIN_EMAIL", "").strip().lower()
        pw = os.environ.get("CSE_ADMIN_PASSWORD", "")
        if email and len(pw) >= 8 and conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
            conn.execute("INSERT INTO users(id,email,nom,mat,role,plafond_c,actif,pw_hash,created) VALUES (?,?,?,?,?,?,?,?,?)",
                         (new_id(), email, "Administrateur CSE", None, "admin", 0, 1, hash_pw(pw), now_iso()))
            print("\n  Compte administrateur créé : %s" % email)
    conn.close()


# ----------------------------------------------------------------------------
# Droits au CSE : situation familiale, classification, justificatifs, barème
# ----------------------------------------------------------------------------
def parse_classif(raw):
    """'C6', 'c 6', 'C-6' -> ('C', 6). Vérifie la cohérence groupe / classe (convention collective de la métallurgie)."""
    m = re.fullmatch(r"([A-I])[\s\-]*(\d{1,2})", (raw or "").strip().upper())
    if not m:
        return None
    g, n = m.group(1), int(m.group(2))
    lo, hi = GROUP_CLASSES[g]
    return (g, n) if lo <= n <= hi else None


def required_kinds(situation, enfants):
    kinds = []
    if situation in ("seul", "concubin"):
        kinds.append("domicile")
    if situation in ("marie", "pacse") or (situation and (enfants or 0) > 0):
        kinds.append("famille")
    if situation:
        kinds.append("paie")
    return kinds


def load_bareme(conn):
    meta = {r["key"]: r["value"] for r in conn.execute("SELECT key,value FROM meta WHERE key LIKE 'b\\_%' ESCAPE '\\' OR key='require_dossier'")}
    tiers = [dict(r) for r in conn.execute("SELECT id,cmin,cmax,base_c FROM bareme_tiers ORDER BY cmin")]
    return {"tiers": tiers, "couple_c": int(meta.get("b_couple_c", 0)), "enfant_c": int(meta.get("b_enfant_c", 0)),
            "enfantMax": int(meta.get("b_enfant_max", 0)), "requireDossier": meta.get("require_dossier") == "1"}


def bareme_out(bar):
    return {"tiers": [{"cmin": t["cmin"], "cmax": t["cmax"], "base": euros(t["base_c"])} for t in bar["tiers"]],
            "couple": euros(bar["couple_c"]), "enfant": euros(bar["enfant_c"]), "enfantMax": bar["enfantMax"],
            "requireDossier": bar["requireDossier"]}


def estimate(bar, situation, enfants, classif):
    if not situation or not classif:
        return None
    p = parse_classif(classif)
    if not p:
        return None
    tier = next((t for t in bar["tiers"] if t["cmin"] <= p[1] <= t["cmax"]), None)
    if not tier:
        return None
    couple = bar["couple_c"] if situation in COUPLE else 0
    kids = min(enfants or 0, bar["enfantMax"]) * bar["enfant_c"]
    return {"groupe": p[0], "classe": p[1], "base": euros(tier["base_c"]), "couple": euros(couple),
            "enfants": euros(kids), "total": euros(tier["base_c"] + couple + kids)}


def load_cv(conn):
    meta = {r["key"]: r["value"] for r in conn.execute("SELECT key,value FROM meta WHERE key LIKE 'cv\\_%' ESCAPE '\\'")}
    tiers = [dict(r) for r in conn.execute("SELECT cmin,cmax,base_c,pct FROM cv_tiers ORDER BY cmin")]
    g = lambda k: int(meta.get(k, 0))
    return {"tiers": tiers, "couple_c": g("cv_couple_c"), "enfant_c": g("cv_enfant_c"), "couple": g("cv_couple"), "enfant": g("cv_enfant"),
            "enfantMax": g("cv_enfant_max"), "maxPct": g("cv_max_pct"), "actif": meta.get("cv_actif", "1") == "1"}


def cv_out(cv):
    return {"tiers": [{"cmin": t["cmin"], "cmax": t["cmax"], "base": euros(t["base_c"]), "pct": t["pct"]} for t in cv["tiers"]],
            "coupleEur": euros(cv["couple_c"]), "enfantEur": euros(cv["enfant_c"]), "couple": cv["couple"], "enfant": cv["enfant"],
            "enfantMax": cv["enfantMax"], "maxPct": cv["maxPct"], "actif": cv["actif"], "year": date.today().year}


AGE_LIMITE_ENFANT = 16


def parse_nes(raw):
    """Années de naissance des enfants (texte « 2012,2018 ») -> liste d'entiers."""
    out = []
    for x in str(raw or "").split(","):
        x = x.strip()
        if x.isdigit():
            out.append(int(x))
    return out


def enfants_pris_en_compte(enfants, nes, year):
    """Enfants comptés dans le supplément : on exclut tout enfant ayant atteint (ou dépassé) 16 ans au cours de l'année de référence.
    Un enfant dont l'année de naissance n'est pas renseignée reste compté."""
    nes = nes or []
    eligibles = sum(1 for y in nes if year - y < AGE_LIMITE_ENFANT)
    inconnus = max(0, (enfants or 0) - len(nes))
    return eligibles + inconnus


def cv_calc(cv, sit, enfants, classif, nes=None):
    """Droit annuel en chèques-vacances, part prise en charge par le CSE et reste à payer, selon classification et situation."""
    p = parse_classif(classif) if classif else None
    if not p or not sit:
        return None
    t = next((t for t in cv["tiers"] if t["cmin"] <= p[1] <= t["cmax"]), None)
    if not t:
        return None
    year = date.today().year
    k_ok = enfants_pris_en_compte(enfants, nes, year)
    k = min(k_ok, cv["enfantMax"])
    total = t["base_c"] + (cv["couple_c"] if sit in COUPLE else 0) + k * cv["enfant_c"]
    pct = max(0, min(t["pct"] + (cv["couple"] if sit in COUPLE else 0) + k * cv["enfant"], cv["maxPct"], 95))
    payer = (total * (100 - pct) + 50) // 100
    return {"pct": pct, "total_c": total, "payer_c": payer, "charge_c": total - payer, "kids": k, "enfants": enfants or 0}


def cv_offer_out(c, row, u, dossier):
    return {"userId": u["id"], "year": date.today().year, "total": euros(c["total_c"]) if c else None, "payer": euros(c["payer_c"]) if c else None,
            "charge": euros(c["charge_c"]) if c else None, "pct": c["pct"] if c else None, "kids": c.get("kids") if c else None, "enfants": c.get("enfants") if c else None, "dossier": dossier,
            "choix": ("delivered" if row["statut"] == "delivered" else "wanted" if row["statut"] == "pending" else "declined") if row else "proposed",
            "id": row["id"] if row else None, "ref": row["ref"] if row else None, "created": row["created"] if row else None}


def cv_offers(conn, users, bar, cv, docs_by_user):
    year = date.today().year
    rows = {r["user_id"]: r for r in conn.execute("SELECT * FROM cv_requests WHERE year=? AND statut!='cancelled'", (year,))}
    out = []
    for u in users:
        if u["role"] != "salarie":
            continue
        row = rows.get(u["id"])
        info = droits_info(u, docs_by_user.get(u["id"], []), bar)
        c = cv_calc(cv, u["situation"], u["enfants"], u["classif"], parse_nes(u["enfants_nes"]))
        if row and row["statut"] == "delivered":
            c = {"pct": row["pct"], "total_c": row["total_c"], "payer_c": row["epargne_c"], "charge_c": row["abond_c"]}
        out.append(cv_offer_out(c, row, u, info["etat"]))
    return out


def set_cv_choice(ctx):
    u = ctx.user
    if u["role"] != "salarie":
        raise ApiError(403, "Réservé aux salariés.")
    choix = ctx.body.get("choix")
    if choix not in ("accept", "decline", "reset"):
        raise ApiError(400, "Choix inconnu.")
    year = date.today().year
    with tx(ctx.conn) as conn:
        cv = load_cv(conn)
        row = conn.execute("SELECT * FROM cv_requests WHERE user_id=? AND year=? AND statut!='cancelled'", (u["id"], year)).fetchone()
        if row and row["statut"] == "delivered":
            raise ApiError(409, "Vos chèques-vacances de cette année ont déjà été remis.")
        if choix == "reset":
            if row:
                conn.execute("DELETE FROM cv_requests WHERE id=?", (row["id"],))
            return {"ok": True}
        if not cv["actif"] and choix == "accept":
            raise ApiError(409, "L’opération chèques-vacances est fermée.")
        me = conn.execute("SELECT * FROM users WHERE id=?", (u["id"],)).fetchone()
        c = cv_calc(cv, me["situation"], me["enfants"], me["classif"], parse_nes(me["enfants_nes"]))
        if choix == "accept" and not c:
            raise ApiError(409, "Renseignez votre situation et votre classification (page « Mes droits ») pour connaître votre droit.")
        c = c or {"pct": 0, "total_c": 0, "payer_c": 0, "charge_c": 0}
        st = "pending" if choix == "accept" else "declined"
        if row:
            conn.execute("UPDATE cv_requests SET statut=?, epargne_c=?, abond_c=?, total_c=?, pct=? WHERE id=?", (st, c["payer_c"], c["charge_c"], c["total_c"], c["pct"], row["id"]))
        else:
            conn.execute("INSERT INTO cv_requests(id,ref,user_id,epargne_c,abond_c,total_c,pct,statut,reponse,created,year) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                         (new_id(), next_ref(conn, "cv_requests", "CHV"), u["id"], c["payer_c"], c["charge_c"], c["total_c"], c["pct"], st, "", now_iso(), year))
    return {"ok": True}


def deliver_cv(ctx, rid):
    with tx(ctx.conn) as conn:
        r = conn.execute("SELECT * FROM cv_requests WHERE id=?", (rid,)).fetchone()
        if not r:
            raise ApiError(404, "Demande introuvable.")
        if r["statut"] != "pending":
            raise ApiError(409, "Seul un souhait en attente peut être marqué comme remis.")
        u = conn.execute("SELECT * FROM users WHERE id=?", (r["user_id"],)).fetchone()
        if droits_info(u, docs_of(conn, u["id"]), load_bareme(conn))["etat"] != "validated":
            raise ApiError(409, "Le dossier de droits du salarié n’est pas validé : vérifiez ses justificatifs avant la remise.")
        c = cv_calc(load_cv(conn), u["situation"], u["enfants"], u["classif"], parse_nes(u["enfants_nes"]))
        if not c:
            raise ApiError(409, "Classification non couverte par le barème.")
        conn.execute("UPDATE cv_requests SET statut='delivered', epargne_c=?, abond_c=?, total_c=?, pct=?, reponse=? WHERE id=?",
                     (c["payer_c"], c["charge_c"], c["total_c"], c["pct"], v_str(ctx.body, "reponse", "Note", 300), rid))
    return {"ok": True}


def put_cv(ctx):
    b = ctx.body
    tiers = b.get("tiers")
    if not isinstance(tiers, list) or not 1 <= len(tiers) <= 12:
        raise ApiError(400, "Définissez entre 1 et 12 tranches de classification.")
    clean = []
    for t in tiers:
        if not isinstance(t, dict):
            raise ApiError(400, "Tranche invalide.")
        lo, hi, pc = t.get("cmin"), t.get("cmax"), t.get("pct")
        if any(isinstance(x, bool) or not isinstance(x, int) for x in (lo, hi, pc)) or not (1 <= lo <= hi <= 18) or not 0 <= pc <= 95:
            raise ApiError(400, "Chaque tranche : classes de 1 à 18 et taux de prise en charge de 0 à 95 %.")
        clean.append((lo, hi, cents(v_num(t, "base", "Droit de base", 0, 100000)), pc))
    clean.sort()
    for x, y in zip(clean, clean[1:]):
        if y[0] <= x[1]:
            raise ApiError(400, "Les tranches de classes ne doivent pas se chevaucher.")
    ints = {}
    for k, lab, mx in (("couple", "Points couple", 95), ("enfant", "Points par enfant", 95), ("maxPct", "Taux maximum", 95), ("enfantMax", "Enfants pris en compte", 15)):
        v = b.get(k)
        if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= mx:
            raise ApiError(400, "%s : entier entre 0 et %d." % (lab, mx))
        ints[k] = v
    ce = cents(v_num(b, "coupleEur", "Supplément couple", 0, 100000))
    ee = cents(v_num(b, "enfantEur", "Supplément par enfant", 0, 100000))
    with tx(ctx.conn) as conn:
        conn.execute("DELETE FROM cv_tiers")
        conn.executemany("INSERT INTO cv_tiers(cmin,cmax,base_c,pct) VALUES (?,?,?,?)", clean)
        for k, v in (("cv_couple", ints["couple"]), ("cv_enfant", ints["enfant"]), ("cv_max_pct", ints["maxPct"]), ("cv_enfant_max", ints["enfantMax"]),
                     ("cv_couple_c", ce), ("cv_enfant_c", ee), ("cv_actif", 1 if v_bool(b, "actif", True) else 0)):
            conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES (?,?)", (k, str(v)))
    return {"ok": True}


def docs_of(conn, user_id):
    return [dict(r) for r in conn.execute(
        "SELECT id,user_id,kind,name,mime,size,statut,note,created FROM rights_docs WHERE user_id=? ORDER BY created,id", (user_id,))]


def droits_info(r, docs, bar):
    sit, enf, cl = r["situation"], r["enfants"] or 0, r["classif"]
    complete = bool(sit and cl)
    by = {}
    for d in docs:
        by.setdefault(d["kind"], []).append(d)
    detail = []
    for k in (required_kinds(sit, enf) if complete else []):
        ds = by.get(k, [])
        if any(d["statut"] == "validated" for d in ds):
            st = "validated"
        elif any(d["statut"] == "pending" for d in ds):
            st = "pending"
        else:
            st = "refused" if ds else "missing"
        detail.append({"kind": k, "label": KINDS[k], "statut": st})
    if not complete:
        state = "incomplete"
    elif all(x["statut"] == "validated" for x in detail):
        state = "validated"
    elif any(x["statut"] in ("missing", "refused") for x in detail):
        state = "incomplete"
    else:
        state = "pending"
    return {"situation": sit, "enfants": enf, "enfantsNes": parse_nes(r["enfants_nes"]), "classif": cl, "etat": state, "requis": detail,
            "estimation": estimate(bar, sit, enf, cl),
            "docs": [{"id": d["id"], "kind": d["kind"], "name": d["name"], "mime": d["mime"], "size": d["size"],
                      "statut": d["statut"], "note": d["note"], "created": d["created"]} for d in docs]}


def budget_c(conn, u, docs=None, bar=None):
    """Budget annuel effectif (centimes) et état du dossier : barème si le dossier est validé, sinon budget provisoire."""
    bar = bar or load_bareme(conn)
    info = droits_info(u, docs if docs is not None else docs_of(conn, u["id"]), bar)
    if info["etat"] == "validated" and info["estimation"]:
        return cents(info["estimation"]["total"]), info
    return u["plafond_c"], info


def check_dossier(conn, u):
    bar = load_bareme(conn)
    if bar["requireDossier"] and droits_info(u, docs_of(conn, u["id"]), bar)["etat"] != "validated":
        raise ApiError(409, "Votre dossier de droits n’est pas validé (requis pour les remboursements) : complétez-le dans la page « Mes droits ».")


def v_droits(b):
    sit = v_str(b, "situation", "Situation", 12, True)
    if sit not in SITUATIONS:
        raise ApiError(400, "Situation inconnue.")
    enf = b.get("enfants", 0)
    if isinstance(enf, bool) or not isinstance(enf, int) or enf < 0 or enf > 15:
        raise ApiError(400, "Le nombre d’enfants à charge doit être un entier entre 0 et 15.")
    nes = b.get("enfantsNes", [])
    year = date.today().year
    if not isinstance(nes, list) or any(isinstance(y, bool) or not isinstance(y, int) or y < year - 40 or y > year for y in nes):
        raise ApiError(400, "Les années de naissance des enfants doivent être des années valides (ex. 2012).")
    if len(nes) != enf:
        raise ApiError(400, "Indiquez l’année de naissance de chacun des %d enfant%s à charge." % (enf, "s" if enf > 1 else "") if enf else "Aucune année de naissance n’est attendue sans enfant à charge.")
    raw = v_str(b, "classif", "Classification", 10, True)
    p = parse_classif(raw)
    if not p:
        raise ApiError(400, "Classification invalide : indiquez la lettre du groupe d’emplois et la classe (ex. C6 pour un technicien), comme sur votre fiche de paie.")
    return sit, enf, "%s%d" % p, ",".join(str(y) for y in sorted(nes))


def set_droits(ctx):
    sit, enf, cl, nes = v_droits(ctx.body)
    with tx(ctx.conn) as conn:
        u = conn.execute("SELECT * FROM users WHERE id=?", (ctx.user["id"],)).fetchone()
        changed = (u["situation"], u["enfants"], u["classif"], u["enfants_nes"] or "") != (sit, enf, cl, nes)
        conn.execute("UPDATE users SET situation=?, enfants=?, classif=?, enfants_nes=? WHERE id=?", (sit, enf, cl, nes, u["id"]))
        if changed:  # déclaration modifiée : les justificatifs validés doivent être revérifiés
            conn.execute("UPDATE rights_docs SET statut='pending', note='Déclaration modifiée : à revérifier', reviewed=NULL WHERE user_id=? AND statut='validated'", (u["id"],))
    return {"ok": True}


def admin_set_droits(ctx, uid):
    sit, enf, cl, nes = v_droits(ctx.body)
    with tx(ctx.conn) as conn:
        if conn.execute("UPDATE users SET situation=?, enfants=?, classif=?, enfants_nes=? WHERE id=? AND role='salarie'", (sit, enf, cl, nes, uid)).rowcount == 0:
            raise ApiError(404, "Salarié introuvable.")
    return {"ok": True}


def upload_droits_file(ctx, kind):
    if kind not in KINDS:
        raise ApiError(404, "Type de justificatif inconnu.")
    if ctx.user["role"] != "salarie":
        raise ApiError(403, "Réservé aux salariés.")
    data = ctx.raw
    if not data:
        raise ApiError(400, "Fichier vide.")
    mime = detect_mime(data)
    if not mime:
        raise ApiError(400, "Format non accepté : envoyez un PDF, une photo JPEG ou une image PNG.")
    name, fid = clean_name(ctx.filename), new_id()
    with tx(ctx.conn) as conn:
        u = conn.execute("SELECT * FROM users WHERE id=?", (ctx.user["id"],)).fetchone()
        if not (u["situation"] and u["classif"]):
            raise ApiError(409, "Renseignez d’abord votre situation et votre classification.")
        if kind not in required_kinds(u["situation"], u["enfants"]):
            raise ApiError(409, "Ce justificatif n’est pas demandé pour votre situation.")
        if conn.execute("SELECT COUNT(*) FROM rights_docs WHERE user_id=? AND kind=?", (u["id"], kind)).fetchone()[0] >= MAX_DOCS_PER_KIND:
            raise ApiError(409, "Maximum %d fichiers par type de justificatif : supprimez-en un." % MAX_DOCS_PER_KIND)
        conn.execute("INSERT INTO rights_docs(id,user_id,kind,name,mime,size,data,statut,note,created) VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (fid, u["id"], kind, name, mime, len(data), data, "pending", "", now_iso()))
    return {"id": fid, "name": name}


def inline_headers(name):
    from urllib.parse import quote
    return {"Content-Disposition": "inline; filename*=UTF-8''" + quote(name),
            "X-Frame-Options": "SAMEORIGIN", "Content-Security-Policy": CSP.replace("frame-ancestors 'none'", "frame-ancestors 'self'")}


def get_droits_file(ctx, fid):
    f = ctx.conn.execute("SELECT * FROM rights_docs WHERE id=?", (fid,)).fetchone()
    if not f or (ctx.user["role"] != "admin" and f["user_id"] != ctx.user["id"]):
        raise ApiError(404, "Fichier introuvable.")
    return Raw(bytes(f["data"]), f["mime"], inline_headers(f["name"]))


def delete_droits_file(ctx, fid):
    with tx(ctx.conn) as conn:
        f = conn.execute("SELECT * FROM rights_docs WHERE id=?", (fid,)).fetchone()
        if not f or f["user_id"] != ctx.user["id"]:
            raise ApiError(404, "Fichier introuvable.")
        if f["statut"] == "validated":
            raise ApiError(409, "Ce justificatif est déjà validé.")
        conn.execute("DELETE FROM rights_docs WHERE id=?", (fid,))
    return {"ok": True}


def review_droits_file(ctx, fid):
    st = ctx.body.get("statut")
    if st not in ("validated", "refused", "pending"):
        raise ApiError(400, "Décision inconnue.")
    note = v_str(ctx.body, "note", "Motif", 200)
    if st == "refused" and not note:
        raise ApiError(400, "Indiquez le motif du refus : il sera affiché au salarié.")
    with tx(ctx.conn) as conn:
        if conn.execute("UPDATE rights_docs SET statut=?, note=?, reviewed=? WHERE id=?", (st, note if st != "validated" else "", now_iso(), fid)).rowcount == 0:
            raise ApiError(404, "Fichier introuvable.")
    return {"ok": True}


def put_bareme(ctx):
    b = ctx.body
    tiers = b.get("tiers")
    if not isinstance(tiers, list) or not 1 <= len(tiers) <= 12:
        raise ApiError(400, "Définissez entre 1 et 12 tranches de classification.")
    clean = []
    for t in tiers:
        if not isinstance(t, dict):
            raise ApiError(400, "Tranche invalide.")
        lo, hi = t.get("cmin"), t.get("cmax")
        if any(isinstance(x, bool) or not isinstance(x, int) or not 1 <= x <= 18 for x in (lo, hi)) or lo > hi:
            raise ApiError(400, "Chaque tranche doit aller d’une classe à une autre, entre 1 et 18.")
        clean.append((lo, hi, cents(v_num(t, "base", "Budget de base", 0, 100000))))
    clean.sort()
    for a, c in zip(clean, clean[1:]):
        if c[0] <= a[1]:
            raise ApiError(400, "Les tranches de classes ne doivent pas se chevaucher.")
    couple = cents(v_num(b, "couple", "Supplément couple", 0, 100000))
    enfant = cents(v_num(b, "enfant", "Supplément par enfant", 0, 100000))
    emax = b.get("enfantMax")
    if isinstance(emax, bool) or not isinstance(emax, int) or not 0 <= emax <= 15:
        raise ApiError(400, "Le nombre d’enfants pris en compte doit être compris entre 0 et 15.")
    with tx(ctx.conn) as conn:
        conn.execute("DELETE FROM bareme_tiers")
        conn.executemany("INSERT INTO bareme_tiers(cmin,cmax,base_c) VALUES (?,?,?)", clean)
        for k, v in (("b_couple_c", str(couple)), ("b_enfant_c", str(enfant)), ("b_enfant_max", str(emax)),
                     ("require_dossier", "1" if v_bool(b, "requireDossier", False) else "0")):
            conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES (?,?)", (k, v))
    return {"ok": True}


# ----------------------------------------------------------------------------
# Sérialisation
# ----------------------------------------------------------------------------
def user_out(r, last=None, docs=None, bar=None):
    droits = droits_info(r, docs or [], bar) if bar else None
    eff = r["plafond_c"]
    if droits and droits["etat"] == "validated" and droits["estimation"]:
        eff = cents(droits["estimation"]["total"])
    return {"droits": droits, "plafondManuel": euros(r["plafond_c"]), "budgetSource": "bareme" if eff != r["plafond_c"] or (droits and droits["etat"] == "validated" and droits["estimation"]) else "manuel", "id": r["id"], "email": r["email"], "nom": r["nom"], "mat": r["mat"], "role": r["role"],
            "plafond": euros(eff), "actif": bool(r["actif"]), "lastLogin": last,
            "mustChange": bool(r["must_change"])}


def attach_images(conn, partners, items):
    m = {(r["kind"], r["owner_id"]): r["id"] for r in conn.execute("SELECT kind,owner_id,id FROM images")}
    cats = {r["partner_id"]: {"id": r["id"], "name": r["name"], "mime": r["mime"], "size": r["size"]}
            for r in conn.execute("SELECT id,partner_id,name,mime,size FROM catalogs")}
    for p in partners:
        p["img"] = m.get(("partners", p["id"]))
        p["catalogue"] = cats.get(p["id"])
    for i in items:
        i["img"] = m.get(("items", i["id"]))


def partner_out(r):
    return {"id": r["id"], "nom": r["nom"], "cat": r["cat"], "desc": r["descr"], "avantage": r["avantage"],
            "conditions": r["conditions"], "contact": r["contact"], "actif": bool(r["actif"]), "img": None, "catalogue": None}


def item_out(r):
    return {"id": r["id"], "partnerId": r["partner_id"], "nom": r["nom"], "pup": euros(r["pup_c"]),
            "pu": euros(r["pu_c"]), "stock": r["stock"], "actif": bool(r["actif"]), "img": None}


def refund_out(r, files=None):
    return {"files": files or [], "id": r["id"], "ref": r["ref"], "userId": r["user_id"], "type": r["type"], "titre": r["titre"],
            "date": r["date"], "montant": euros(r["montant_c"]), "justif": r["justif"], "note": r["note"],
            "statut": r["statut"], "accorde": euros(r["accorde_c"]), "reponse": r["reponse"], "created": r["created"],
            "personnes": r["personnes"]}


def files_map(conn, refund_ids):
    out = {}
    if refund_ids:
        q = "SELECT id, refund_id, name, mime, size FROM attachments WHERE refund_id IN (%s) ORDER BY created, id" % ",".join("?" * len(refund_ids))
        for f in conn.execute(q, refund_ids):
            out.setdefault(f["refund_id"], []).append({"id": f["id"], "name": f["name"], "mime": f["mime"], "size": f["size"]})
    return out


def refunds_out(conn, rows):
    fm = files_map(conn, [r["id"] for r in rows])
    return [refund_out(r, fm.get(r["id"])) for r in rows]


def orders_out(conn, rows):
    ids = [r["id"] for r in rows]
    lines = {}
    if ids:
        q = "SELECT * FROM order_lines WHERE order_id IN (%s) ORDER BY id" % ",".join("?" * len(ids))
        for l in conn.execute(q, ids):
            lines.setdefault(l["order_id"], []).append({
                "itemId": l["item_id"], "partnerId": l["partner_id"], "partner": l["partner"], "nom": l["nom"],
                "qte": l["qte"], "pu": euros(l["pu_c"]), "pup": euros(l["pup_c"])})
    return [{"id": r["id"], "ref": r["ref"], "userId": r["user_id"], "statut": r["statut"], "date": r["created"],
             "year": r["year"], "paid": r["paid_at"], "lines": lines.get(r["id"], [])} for r in rows]


def site_out(conn):
    out = dict(SITE_DEFAULT)
    for r in conn.execute("SELECT key,value FROM meta WHERE key LIKE 'site_%'"):
        out[r["key"][5:]] = r["value"]
    logo = conn.execute("SELECT id FROM images WHERE kind='site' AND owner_id='logo'").fetchone()
    out["logo"] = logo["id"] if logo else None
    return out


def rules_out(conn):
    return {r["type"]: {"label": r["label"], "taux": r["taux"], "plafond": euros(r["plafond_c"]),
                        "annuel": euros(r["annuel_c"]), "actif": bool(r["actif"]),
                        "parPersonne": bool(r["par_personne"]), "maxPers": r["max_pers"]}
            for r in conn.execute("SELECT * FROM refund_rules")}


def bootstrap(ctx):
    conn, u = ctx.conn, ctx.user
    admin = u["role"] == "admin"
    d = {}
    bar = load_bareme(conn)
    d["bareme"] = bareme_out(bar)
    if admin:
        last = {r["email"]: r["m"] for r in conn.execute("SELECT email, MAX(at) m FROM login_log WHERE ok=1 GROUP BY email")}
        alldocs = {}
        for dd in conn.execute("SELECT id,user_id,kind,name,mime,size,statut,note,created FROM rights_docs ORDER BY created,id"):
            alldocs.setdefault(dd["user_id"], []).append(dict(dd))
        d["users"] = [user_out(r, last.get(r["email"]), alldocs.get(r["id"], []), bar) for r in conn.execute("SELECT * FROM users ORDER BY created, nom")]
        d["partners"] = [partner_out(r) for r in conn.execute("SELECT * FROM partners ORDER BY seq")]
        d["items"] = [item_out(r) for r in conn.execute("SELECT * FROM items ORDER BY seq")]
        d["orders"] = orders_out(conn, conn.execute("SELECT * FROM orders ORDER BY ref").fetchall())
        d["refunds"] = refunds_out(conn, conn.execute("SELECT * FROM refunds ORDER BY created").fetchall())
        d["logins"] = [{"id": r["id"], "at": r["at"], "email": r["email"], "ok": bool(r["ok"])}
                       for r in conn.execute("SELECT * FROM login_log ORDER BY id DESC LIMIT 20")]
    else:
        d["users"] = [user_out(u, None, docs_of(conn, u["id"]), bar)]
        d["partners"] = [partner_out(r) for r in conn.execute("SELECT * FROM partners WHERE actif=1 ORDER BY seq")]
        d["items"] = [item_out(r) for r in conn.execute(
            "SELECT i.* FROM items i JOIN partners p ON p.id=i.partner_id WHERE i.actif=1 AND p.actif=1 ORDER BY i.seq")]
        d["orders"] = orders_out(conn, conn.execute("SELECT * FROM orders WHERE user_id=? ORDER BY ref", (u["id"],)).fetchall())
        d["refunds"] = refunds_out(conn, conn.execute("SELECT * FROM refunds WHERE user_id=? ORDER BY created", (u["id"],)).fetchall())
        d["logins"] = []
    d["news"] = [{"id": r["id"], "titre": r["titre"], "date": r["date"], "texte": r["texte"]} for r in conn.execute("SELECT * FROM news ORDER BY seq")]
    d["events"] = [{"id": r["id"], "titre": r["titre"], "date": r["date"], "lieu": r["lieu"], "texte": r["texte"]} for r in conn.execute("SELECT * FROM events ORDER BY seq")]
    d["docs"] = [{"id": r["id"], "titre": r["titre"], "desc": r["descr"], "url": r["url"]} for r in conn.execute("SELECT * FROM docs ORDER BY seq")]
    d["site"] = site_out(conn)
    d["messages"] = messages_list(conn, u, admin)
    d["refundRules"] = rules_out(conn)
    cv = load_cv(conn)
    d["cv"] = cv_out(cv)
    bar_ = load_bareme(conn)
    urows = conn.execute("SELECT * FROM users" if admin else "SELECT * FROM users WHERE id=?", () if admin else (u["id"],)).fetchall()
    dbu = {}
    for dd in conn.execute("SELECT id,user_id,kind,name,mime,size,statut,note,created FROM rights_docs" + ("" if admin else " WHERE user_id='%s'" % u["id"].replace("'", ""))):
        dbu.setdefault(dd["user_id"], []).append(dict(dd))
    d["cvOffers"] = cv_offers(conn, urows, bar_, cv, dbu)
    attach_images(conn, d["partners"], d["items"])
    return {"me": u["id"], "db": d}


# ----------------------------------------------------------------------------
# Authentification
# ----------------------------------------------------------------------------
def login(ctx):
    email = v_str(ctx.body, "email", "Adresse e-mail", 120).lower()
    pw = ctx.body.get("password")
    if not email or not isinstance(pw, str) or not pw:
        raise ApiError(400, "Renseignez votre adresse e-mail et votre mot de passe.")
    conn = ctx.conn
    since = (datetime.now(timezone.utc) - timedelta(minutes=10)).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    fails_mail = conn.execute("SELECT COUNT(*) FROM login_log WHERE email=? AND ok=0 AND at>=?", (email, since)).fetchone()[0]
    fails_ip = conn.execute("SELECT COUNT(*) FROM login_log WHERE ip=? AND ok=0 AND at>=?", (ctx.ip, since)).fetchone()[0]
    if fails_mail >= 5 or fails_ip >= 30:
        raise ApiError(429, "Trop de tentatives. Réessayez dans quelques minutes.")
    row = conn.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    ok = check_pw(pw, row["pw_hash"] if row else DUMMY_HASH) and row is not None
    why = ""
    if ok and not row["actif"]:
        ok, why = False, "Ce compte est désactivé. Contactez le CSE."
    with tx(conn):
        conn.execute("INSERT INTO login_log(at,email,ok,ip) VALUES (?,?,?,?)", (now_iso(), email[:120], 1 if ok else 0, ctx.ip))
        conn.execute("DELETE FROM login_log WHERE id < (SELECT COALESCE(MAX(id),0)-5000 FROM login_log)")
        if ok:
            token = secrets.token_urlsafe(32)
            exp = (datetime.now(timezone.utc) + timedelta(hours=SESSION_HOURS)).replace(microsecond=0).isoformat().replace("+00:00", "Z")
            conn.execute("INSERT INTO sessions VALUES (?,?,?,?)", (sha(token), row["id"], now_iso(), exp))
            conn.execute("DELETE FROM sessions WHERE expires < ?", (now_iso(),))
    if not ok:
        raise ApiError(401, why or "Adresse e-mail ou mot de passe incorrect.")
    ctx.set_cookie = token
    return {"ok": True}


def logout(ctx):
    token = ctx.token
    if token:
        with tx(ctx.conn):
            ctx.conn.execute("DELETE FROM sessions WHERE token_hash=?", (sha(token),))
    ctx.clear_cookie = True
    return {"ok": True}


def change_password(ctx):
    cur, new = ctx.body.get("current"), ctx.body.get("new")
    if not isinstance(cur, str) or not isinstance(new, str):
        raise ApiError(400, "Renseignez l’ancien et le nouveau mot de passe.")
    if not check_pw(cur, ctx.user["pw_hash"]):
        raise ApiError(403, "L’ancien mot de passe est incorrect.")
    if len(new) < 8:
        raise ApiError(400, "Le nouveau mot de passe doit contenir au moins 8 caractères.")
    if new == cur:
        raise ApiError(400, "Choisissez un mot de passe différent de l’ancien.")
    with tx(ctx.conn):
        ctx.conn.execute("UPDATE users SET pw_hash=?, must_change=0 WHERE id=?", (hash_pw(new), ctx.user["id"]))
        ctx.conn.execute("DELETE FROM sessions WHERE user_id=? AND token_hash!=?", (ctx.user["id"], sha(ctx.token)))
    return {"ok": True}


# ----------------------------------------------------------------------------
# Commandes
# ----------------------------------------------------------------------------
def used_budget_c(conn, user_id, year):
    return conn.execute(
        "SELECT COALESCE(SUM((l.pup_c-l.pu_c)*l.qte),0) FROM order_lines l JOIN orders o ON o.id=l.order_id "
        "WHERE o.user_id=? AND o.statut!='cancelled' AND o.year=?", (user_id, year)).fetchone()[0]


def msg_out(r, fil=None):
    return {"id": r["id"], "ref": r["ref"], "userId": r["user_id"], "sujet": r["sujet"], "texte": r["texte"], "statut": r["statut"],
            "reponse": r["reponse"], "created": r["created"], "answered": r["answered"], "fil": fil or []}


def messages_list(conn, user, admin):
    rows = conn.execute("SELECT * FROM messages" + ("" if admin else " WHERE user_id=?") + " ORDER BY created DESC LIMIT 200",
                        () if admin else (user["id"],)).fetchall()
    ids = [r["id"] for r in rows]
    fils = {}
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        for c in conn.execute("SELECT * FROM chat_msgs WHERE thread_id IN (%s) ORDER BY created, rowid" % ",".join("?" * len(part)), part):
            fils.setdefault(c["thread_id"], []).append({"id": c["id"], "role": c["role"], "texte": c["texte"], "created": c["created"], "lu": bool(c["lu"])})
    return [msg_out(r, fils.get(r["id"], [])) for r in rows]


def list_messages(ctx):
    return messages_list(ctx.conn, ctx.user, ctx.user["role"] == "admin")


def reply_message(ctx, mid):
    """Nouveau message dans une conversation : le salarié (sa conversation) ou l'admin."""
    u = ctx.user
    admin = u["role"] == "admin"
    texte = v_str(ctx.body, "texte", "Message", 1000, True)
    with tx(ctx.conn) as conn:
        m = conn.execute("SELECT * FROM messages WHERE id=?", (mid,)).fetchone()
        if not m or (not admin and m["user_id"] != u["id"]):
            raise ApiError(404, "Conversation introuvable.")
        if conn.execute("SELECT COUNT(*) FROM chat_msgs WHERE thread_id=?", (mid,)).fetchone()[0] >= 300:
            raise ApiError(409, "Cette conversation est trop longue : ouvrez-en une nouvelle.")
        cid, ts = new_id(), now_iso()
        conn.execute("INSERT INTO chat_msgs(id,thread_id,author_id,role,texte,created,lu) VALUES (?,?,?,?,?,?,0)",
                     (cid, mid, u["id"], "admin" if admin else "salarie", texte, ts))
        if admin:
            conn.execute("UPDATE messages SET statut='done', reponse=?, answered=? WHERE id=?", (texte, ts, mid))
        else:
            conn.execute("UPDATE messages SET statut='new', answered=NULL WHERE id=?", (mid,))
    return {"id": cid, "created": ts}


def read_message(ctx, mid):
    """Marque comme lus les messages de l'autre partie."""
    u = ctx.user
    admin = u["role"] == "admin"
    with tx(ctx.conn) as conn:
        m = conn.execute("SELECT user_id FROM messages WHERE id=?", (mid,)).fetchone()
        if not m or (not admin and m["user_id"] != u["id"]):
            raise ApiError(404, "Conversation introuvable.")
        conn.execute("UPDATE chat_msgs SET lu=1 WHERE thread_id=? AND role=? AND lu=0", (mid, "salarie" if admin else "admin"))
    return {"ok": True}


def create_message(ctx):
    """Message d'un salarié à l'équipe du CSE (depuis l'assistant)."""
    u = ctx.user
    if u["role"] != "salarie":
        raise ApiError(403, "Réservé aux salariés.")
    sujet = v_str(ctx.body, "sujet", "Sujet", 120, True)
    texte = v_str(ctx.body, "texte", "Message", 1000, True)
    with tx(ctx.conn) as conn:
        if conn.execute("SELECT COUNT(*) FROM messages WHERE user_id=? AND statut='new'", (u["id"],)).fetchone()[0] >= 5:
            raise ApiError(409, "Vous avez déjà 5 messages en attente de réponse : patientez avant d’en envoyer un autre.")
        mid, ref = new_id(), next_ref(conn, "messages", "MSG")
        conn.execute("INSERT INTO messages(id,ref,user_id,sujet,texte,statut,reponse,created,answered) VALUES (?,?,?,?,?,'new','',?,NULL)",
                     (mid, ref, u["id"], sujet, texte, now_iso()))
        conn.execute("INSERT INTO chat_msgs(id,thread_id,author_id,role,texte,created,lu) VALUES (?,?,?,'salarie',?,?,0)",
                     (new_id(), mid, u["id"], texte, now_iso()))
    return {"id": mid, "ref": ref}


def answer_message(ctx, mid):
    b = ctx.body
    st = b.get("statut", "done")
    if st not in ("new", "done"):
        raise ApiError(400, "Statut inconnu.")
    reponse = v_str(b, "reponse", "Réponse", 1000)
    with tx(ctx.conn) as conn:
        if not conn.execute("SELECT 1 FROM messages WHERE id=?", (mid,)).fetchone():
            raise ApiError(404, "Message introuvable.")
        old = conn.execute("SELECT reponse FROM messages WHERE id=?", (mid,)).fetchone()["reponse"]
        conn.execute("UPDATE messages SET statut=?, reponse=?, answered=? WHERE id=?", (st, reponse, now_iso() if st == "done" else None, mid))
        if reponse and reponse != old:
            conn.execute("INSERT INTO chat_msgs(id,thread_id,author_id,role,texte,created,lu) VALUES (?,?,?,'admin',?,?,0)",
                         (new_id(), mid, ctx.user["id"], reponse, now_iso()))
    return {"ok": True}


def next_ref(conn, table, prefix):
    n = 0
    for r in conn.execute("SELECT ref FROM %s" % table):
        m = re.search(r"(\d+)$", r["ref"])
        if m:
            n = max(n, int(m.group(1)))
    return "%s-%d-%03d" % (prefix, date.today().year, n + 1)


def create_order(ctx):
    u = ctx.user
    if u["role"] != "salarie":
        raise ApiError(403, "Seuls les salariés passent commande.")
    lines = ctx.body.get("lines")
    if not isinstance(lines, list) or not lines or len(lines) > 50:
        raise ApiError(400, "Votre panier est vide.")
    merged = {}
    for l in lines:
        if not isinstance(l, dict) or not isinstance(l.get("itemId"), str):
            raise ApiError(400, "Panier invalide.")
        q = l.get("qte")
        if isinstance(q, bool) or not isinstance(q, int) or q < 1 or q > 20:
            raise ApiError(400, "La quantité doit être comprise entre 1 et 20.")
        merged[l["itemId"]] = merged.get(l["itemId"], 0) + q
    year = date.today().year
    with tx(ctx.conn) as conn:
        rows = []
        for iid, q in merged.items():
            it = conn.execute("SELECT i.*, p.nom pnom, p.actif pactif FROM items i JOIN partners p ON p.id=i.partner_id WHERE i.id=?", (iid,)).fetchone()
            if not it or not it["actif"] or not it["pactif"]:
                raise ApiError(409, "Un article de votre panier n’est plus proposé. Mettez à jour votre panier.")
            if it["stock"] != "ok":
                raise ApiError(409, "« %s » est %s." % (it["nom"], STOCK[it["stock"]].lower()))
            if q > 20:
                raise ApiError(400, "La quantité maximale par article est 20.")
            rows.append((it, q))
        sub = sum((it["pup_c"] - it["pu_c"]) * q for it, q in rows)
        oid, ref = new_id(), next_ref(conn, "orders", "CSE")
        conn.execute("INSERT INTO orders(id,ref,user_id,statut,created,year) VALUES (?,?,?,?,?,?)", (oid, ref, u["id"], "pending", now_iso(), year))
        for it, q in rows:
            conn.execute("INSERT INTO order_lines(order_id,item_id,partner_id,partner,nom,qte,pu_c,pup_c) VALUES (?,?,?,?,?,?,?,?)",
                         (oid, it["id"], it["partner_id"], it["pnom"], it["nom"], q, it["pu_c"], it["pup_c"]))
    return {"id": oid, "ref": ref}


def order_unavailable_lines(conn, oid):
    return conn.execute(
        "SELECT l.id FROM order_lines l JOIN items i ON i.id=l.item_id WHERE l.order_id=? AND (i.stock!='ok' OR i.actif=0)",
        (oid,)).fetchall()


def set_order_status(ctx, oid):
    b = ctx.body
    st = b.get("statut")
    if st is not None and st not in ORDER_STATUS:
        raise ApiError(400, "Statut inconnu.")
    if "paid" in b and not isinstance(b["paid"], bool):
        raise ApiError(400, "Valeur de paiement invalide.")
    drop = b.get("dropUnavailable") is True
    if st is None and "paid" not in b and not drop:
        raise ApiError(400, "Statut inconnu.")
    with tx(ctx.conn) as conn:
        o = conn.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
        if not o or (ctx.user["role"] != "admin" and o["user_id"] != ctx.user["id"]):
            raise ApiError(404, "Commande introuvable.")
        if o["paid_at"]:
            # commande payée = remise au salarié : définitive, ni annulation ni changement de statut
            raise ApiError(409, "Cette commande est payée et remise au salarié : elle ne peut plus être modifiée ni annulée.")
        if ctx.user["role"] != "admin":
            if "paid" in b:
                raise ApiError(403, "Seul le CSE enregistre un paiement.")
            un = order_unavailable_lines(conn, oid) if o["statut"] in ("pending", "validated") else []
            if drop:
                if not un:
                    raise ApiError(409, "Aucun article de cette commande n’est indisponible.")
                conn.execute("DELETE FROM order_lines WHERE id IN (%s)" % ",".join("?" * len(un)), [r["id"] for r in un])
                left = conn.execute("SELECT COUNT(*) c FROM order_lines WHERE order_id=?", (oid,)).fetchone()["c"]
                if left == 0:
                    conn.execute("UPDATE orders SET statut='cancelled' WHERE id=?", (oid,))
                return {"ok": True, "cancelled": left == 0}
            if st != "cancelled" or not (o["statut"] == "pending" or un):
                raise ApiError(403, "Seule une commande en attente (ou contenant un article indisponible) peut être annulée.")
        elif drop:
            raise ApiError(403, "Action réservée au salarié.")
        new_st, paid = st or o["statut"], None
        if b.get("paid") is True:
            if new_st in ("pending", "cancelled"):
                raise ApiError(409, "Validez la commande avant d’enregistrer son paiement.")
            paid, new_st = now_iso(), "delivered"  # payée = remise au salarié
        conn.execute("UPDATE orders SET statut=?, paid_at=? WHERE id=?", (new_st, paid, oid))
    return {"ok": True}


# ----------------------------------------------------------------------------
# Prestataires, articles
# ----------------------------------------------------------------------------
def partner_fields(b, partial=False, cur=None):
    def pick(key, label, maxlen, required=False):
        if partial and key not in b:
            return None
        return v_str(b, key, label, maxlen, required)
    f = {}
    f["nom"] = pick("nom", "Nom du prestataire", 80, True)
    f["cat"] = pick("cat", "Catégorie", 40, True)
    if f["cat"] is not None and f["cat"] not in CATS:
        raise ApiError(400, "Catégorie inconnue.")
    f["descr"] = pick("desc", "Description", 600, True)
    f["avantage"] = pick("avantage", "Avantage CSE", 160)
    f["conditions"] = pick("conditions", "Conditions", 600)
    f["contact"] = pick("contact", "Contact", 160)
    if "actif" in b or not partial:
        f["actif"] = 1 if v_bool(b, "actif", True) else 0
    return {k: v for k, v in f.items() if v is not None}


def create_partner(ctx):
    f = partner_fields(ctx.body)
    pid = new_id()
    with tx(ctx.conn) as conn:
        conn.execute("INSERT INTO partners(id,nom,cat,descr,avantage,conditions,contact,actif,seq) VALUES (?,?,?,?,?,?,?,?,?)",
                     (pid, f["nom"], f["cat"], f["descr"], f.get("avantage", ""), f.get("conditions", ""), f.get("contact", ""), f["actif"], seq_next(conn, "partners")))
    return {"id": pid}


def update_row(conn, table, rid, fields):
    if not fields:
        return
    sets = ", ".join("%s=?" % k for k in fields)
    cur = conn.execute("UPDATE %s SET %s WHERE id=?" % (table, sets), list(fields.values()) + [rid])
    if cur.rowcount == 0:
        raise ApiError(404, "Élément introuvable.")


def update_partner(ctx, pid):
    f = partner_fields(ctx.body, partial=True)
    with tx(ctx.conn) as conn:
        update_row(conn, "partners", pid, f)
    return {"ok": True}


def delete_partner(ctx, pid):
    with tx(ctx.conn) as conn:
        conn.execute("DELETE FROM images WHERE (kind='items' AND owner_id IN (SELECT id FROM items WHERE partner_id=?)) OR (kind='partners' AND owner_id=?)", (pid, pid))
        if conn.execute("DELETE FROM partners WHERE id=?", (pid,)).rowcount == 0:
            raise ApiError(404, "Prestataire introuvable.")
    return {"ok": True}


def item_fields(b, partial=False):
    f = {}
    if not partial or "partnerId" in b:
        f["partner_id"] = v_str(b, "partnerId", "Prestataire", 40, True)
    if not partial or "nom" in b:
        f["nom"] = v_str(b, "nom", "Nom de l’article", 160, True)
    if not partial or "pup" in b:
        f["pup_c"] = cents(v_num(b, "pup", "Prix public", 0, 100000))
    if not partial or "pu" in b:
        f["pu_c"] = cents(v_num(b, "pu", "Prix CSE", 0, 100000))
    if not partial or "stock" in b:
        st = v_str(b, "stock", "Disponibilité", 10) or "ok"
        if st not in STOCK:
            raise ApiError(400, "Disponibilité inconnue.")
        f["stock"] = st
    if not partial or "actif" in b:
        f["actif"] = 1 if v_bool(b, "actif", True) else 0
    return f


def create_item(ctx):
    f = item_fields(ctx.body)
    if f["pu_c"] > f["pup_c"]:
        raise ApiError(400, "Le prix CSE doit être inférieur ou égal au prix public.")
    iid = new_id()
    with tx(ctx.conn) as conn:
        if not conn.execute("SELECT 1 FROM partners WHERE id=?", (f["partner_id"],)).fetchone():
            raise ApiError(400, "Prestataire inconnu.")
        conn.execute("INSERT INTO items(id,partner_id,nom,pup_c,pu_c,stock,actif,seq) VALUES (?,?,?,?,?,?,?,?)",
                     (iid, f["partner_id"], f["nom"], f["pup_c"], f["pu_c"], f["stock"], f["actif"], seq_next(conn, "items")))
    return {"id": iid}


def update_item(ctx, iid):
    f = item_fields(ctx.body, partial=True)
    with tx(ctx.conn) as conn:
        cur = conn.execute("SELECT * FROM items WHERE id=?", (iid,)).fetchone()
        if not cur:
            raise ApiError(404, "Article introuvable.")
        pup, pu = f.get("pup_c", cur["pup_c"]), f.get("pu_c", cur["pu_c"])
        if pu > pup:
            raise ApiError(400, "Le prix CSE doit être inférieur ou égal au prix public.")
        if "partner_id" in f and not conn.execute("SELECT 1 FROM partners WHERE id=?", (f["partner_id"],)).fetchone():
            raise ApiError(400, "Prestataire inconnu.")
        update_row(conn, "items", iid, f)
    return {"ok": True}


def delete_item(ctx, iid):
    with tx(ctx.conn) as conn:
        conn.execute("DELETE FROM images WHERE kind='items' AND owner_id=?", (iid,))
        if conn.execute("DELETE FROM items WHERE id=?", (iid,)).rowcount == 0:
            raise ApiError(404, "Article introuvable.")
    return {"ok": True}


def import_rows(ctx):
    rows = ctx.body.get("rows")
    if not isinstance(rows, list) or not rows or len(rows) > 2000:
        raise ApiError(400, "Le fichier doit contenir entre 1 et 2000 lignes.")
    res = {"newPartners": 0, "updPartners": 0, "newItems": 0, "updItems": 0, "unchanged": 0, "skipped": 0}
    with tx(ctx.conn) as conn:
        for r in rows:
            if not isinstance(r, dict):
                res["skipped"] += 1
                continue
            try:
                pname = v_str(r, "partner", "Prestataire", 80, True)
                p = conn.execute("SELECT * FROM partners WHERE lower(nom)=lower(?)", (pname,)).fetchone()
                cat = r.get("cat") if r.get("cat") in CATS else None
                fields = {}
                for src, dst, mx in (("desc", "descr", 600), ("avantage", "avantage", 160), ("conditions", "conditions", 600), ("contact", "contact", 160)):
                    if r.get(src):
                        fields[dst] = v_str(r, src, src, mx)
                if cat:
                    fields["cat"] = cat
                if p:
                    if fields:
                        update_row(conn, "partners", p["id"], fields)
                        res["updPartners"] += 1
                    pid = p["id"]
                else:
                    pid = new_id()
                    conn.execute("INSERT INTO partners(id,nom,cat,descr,avantage,conditions,contact,actif,seq) VALUES (?,?,?,?,?,?,?,?,?)",
                                 (pid, pname, fields.get("cat", "Services"), fields.get("descr", "Prestataire ajouté par import CSV."),
                                  fields.get("avantage", ""), fields.get("conditions", ""), fields.get("contact", ""), 1, seq_next(conn, "partners")))
                    res["newPartners"] += 1
                nom = v_str(r, "nom", "Article", 160)
                if nom:
                    pup = cents(v_num(r, "pup", "Prix public", 0, 100000))
                    pu = cents(v_num(r, "pu", "Prix CSE", 0, 100000))
                    if pu > pup:
                        raise ApiError(400, "prix")
                    stk = r.get("stock") if r.get("stock") in STOCK else None
                    it = conn.execute("SELECT * FROM items WHERE partner_id=? AND lower(nom)=lower(?)", (pid, nom)).fetchone()
                    if it:
                        if it["pup_c"] == pup and it["pu_c"] == pu and (not stk or stk == it["stock"]):
                            res["unchanged"] += 1
                        else:
                            upd = {"pup_c": pup, "pu_c": pu}
                            if stk:
                                upd["stock"] = stk
                            update_row(conn, "items", it["id"], upd)
                            res["updItems"] += 1
                    else:
                        conn.execute("INSERT INTO items(id,partner_id,nom,pup_c,pu_c,stock,actif,seq) VALUES (?,?,?,?,?,?,?,?)",
                                     (new_id(), pid, nom, pup, pu, stk or "ok", 1, seq_next(conn, "items")))
                        res["newItems"] += 1
            except ApiError:
                res["skipped"] += 1
    return res


# ----------------------------------------------------------------------------
# Salariés (comptes)
# ----------------------------------------------------------------------------
def admins_left(conn, excluding=None):
    q = "SELECT COUNT(*) FROM users WHERE role='admin' AND actif=1"
    args = ()
    if excluding:
        q += " AND id!=?"
        args = (excluding,)
    return conn.execute(q, args).fetchone()[0]


def create_user(ctx):
    b = ctx.body
    email = v_email(b)
    nom = v_str(b, "nom", "Nom et prénom", 100, True)
    role = v_str(b, "role", "Rôle", 10, True)
    if role not in ("admin", "salarie"):
        raise ApiError(400, "Rôle inconnu.")
    mat = v_str(b, "mat", "Matricule", 30) or None
    if role == "salarie" and not mat:
        raise ApiError(400, "Renseignez le matricule d’un salarié.")
    plafond = cents(v_num(b, "plafond", "Budget de subvention", 0, 100000))
    pw = b.get("pw")
    if not isinstance(pw, str) or len(pw) < 8:
        raise ApiError(400, "Le mot de passe doit contenir au moins 8 caractères.")
    uid = new_id()
    with tx(ctx.conn) as conn:
        if conn.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
            raise ApiError(409, "Cette adresse e-mail est déjà utilisée.")
        conn.execute("INSERT INTO users(id,email,nom,mat,role,plafond_c,actif,pw_hash,created,must_change) VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (uid, email, nom, mat, role, plafond, 1 if v_bool(b, "actif", True) else 0, hash_pw(pw), now_iso(), 1 if v_bool(b, "mustChange", True) else 0))
    return {"id": uid}


def update_user(ctx, uid):
    b = ctx.body
    email = v_email(b)
    nom = v_str(b, "nom", "Nom et prénom", 100, True)
    role = v_str(b, "role", "Rôle", 10, True)
    if role not in ("admin", "salarie"):
        raise ApiError(400, "Rôle inconnu.")
    mat = v_str(b, "mat", "Matricule", 30) or None
    if role == "salarie" and not mat:
        raise ApiError(400, "Renseignez le matricule d’un salarié.")
    plafond = cents(v_num(b, "plafond", "Budget de subvention", 0, 100000))
    actif = 1 if v_bool(b, "actif", True) else 0
    pw = b.get("pw")
    if pw not in (None, "") and (not isinstance(pw, str) or len(pw) < 8):
        raise ApiError(400, "Le mot de passe doit contenir au moins 8 caractères.")
    with tx(ctx.conn) as conn:
        cur = conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        if not cur:
            raise ApiError(404, "Compte introuvable.")
        if conn.execute("SELECT 1 FROM users WHERE email=? AND id!=?", (email, uid)).fetchone():
            raise ApiError(409, "Cette adresse e-mail est déjà utilisée.")
        loses_admin = cur["role"] == "admin" and cur["actif"] and (role != "admin" or not actif)
        if loses_admin and admins_left(conn, uid) == 0:
            raise ApiError(409, "Il doit rester au moins un administrateur actif.")
        if uid == ctx.user["id"] and (role != "admin" or not actif):
            raise ApiError(409, "Vous ne pouvez pas retirer vos propres droits ni désactiver votre compte.")
        conn.execute("UPDATE users SET email=?, nom=?, mat=?, role=?, plafond_c=?, actif=? WHERE id=?",
                     (email, nom, mat, role, plafond, actif, uid))
        if pw:
            conn.execute("UPDATE users SET pw_hash=?, must_change=? WHERE id=?", (hash_pw(pw), 1 if v_bool(b, "mustChange", True) and uid != ctx.user["id"] else 0, uid))
            conn.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
        if not actif:
            conn.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
    return {"ok": True}


def reset_password(ctx, uid):
    """Génère un mot de passe provisoire (affiché une seule fois à l'administrateur)."""
    temp = "".join(secrets.choice(TEMP_ALPHABET) for _ in range(10))
    with tx(ctx.conn) as conn:
        u = conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        if not u:
            raise ApiError(404, "Compte introuvable.")
        if uid == ctx.user["id"]:
            raise ApiError(409, "Pour votre propre compte, utilisez « Mot de passe » en haut de page.")
        conn.execute("UPDATE users SET pw_hash=?, must_change=1 WHERE id=?", (hash_pw(temp), uid))
        conn.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
        conn.execute("DELETE FROM login_log WHERE email=? AND ok=0", (u["email"],))
    return {"email": u["email"], "nom": u["nom"], "temp": temp}


def delete_user(ctx, uid):
    with tx(ctx.conn) as conn:
        cur = conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        if not cur:
            raise ApiError(404, "Compte introuvable.")
        if uid == ctx.user["id"]:
            raise ApiError(409, "Vous ne pouvez pas supprimer votre propre compte.")
        if cur["role"] == "admin" and cur["actif"] and admins_left(conn, uid) == 0:
            raise ApiError(409, "Il doit rester au moins un administrateur actif.")
        if conn.execute("SELECT 1 FROM orders WHERE user_id=? UNION SELECT 1 FROM refunds WHERE user_id=? UNION SELECT 1 FROM cv_requests WHERE user_id=?", (uid, uid, uid)).fetchone():
            raise ApiError(409, "Ce salarié a des commandes ou des demandes : désactivez son compte à la place.")
        conn.execute("DELETE FROM users WHERE id=?", (uid,))
    return {"ok": True}


# ----------------------------------------------------------------------------
# Contenu du site
# ----------------------------------------------------------------------------
CONTENT = {
    "news": {"table": "news", "fields": [("titre", "Titre", 160, True, "str"), ("date", "Date", 10, True, "date"), ("texte", "Texte", 2000, True, "str")]},
    "events": {"table": "events", "fields": [("titre", "Titre", 160, True, "str"), ("date", "Date", 10, True, "date"), ("lieu", "Lieu", 160, True, "str"), ("texte", "Détails", 1000, False, "str")]},
    "docs": {"table": "docs", "fields": [("titre", "Titre", 160, True, "str"), ("desc", "Description", 600, False, "str"), ("url", "Lien", 300, False, "link")]},
}


def content_fields(kind, b):
    spec = CONTENT.get(kind)
    if not spec:
        raise ApiError(404, "Rubrique inconnue.")
    out = {}
    for key, label, mx, req, typ in spec["fields"]:
        v = v_date(b, key, label, req) if typ == "date" else v_str(b, key, label, mx, req)
        if typ == "link":
            v = v_link(v, label)
        out["descr" if key == "desc" else key] = v
    return spec["table"], out


def create_content(ctx, kind):
    table, f = content_fields(kind, ctx.body)
    cid = new_id()
    with tx(ctx.conn) as conn:
        cols = ["id"] + list(f) + ["seq"]
        conn.execute("INSERT INTO %s(%s) VALUES (%s)" % (table, ",".join(cols), ",".join("?" * len(cols))),
                     [cid] + list(f.values()) + [seq_next(conn, table)])
    return {"id": cid}


def update_content(ctx, kind, cid):
    table, f = content_fields(kind, ctx.body)
    with tx(ctx.conn) as conn:
        update_row(conn, table, cid, f)
    return {"ok": True}


def delete_content(ctx, kind, cid):
    spec = CONTENT.get(kind)
    if not spec:
        raise ApiError(404, "Rubrique inconnue.")
    with tx(ctx.conn) as conn:
        conn.execute("DELETE FROM %s WHERE id=?" % spec["table"], (cid,))
    return {"ok": True}


def update_site(ctx):
    b = ctx.body
    vals = {"nom": v_str(b, "nom", "Nom", 80, True), "email": v_str(b, "email", "E-mail", 120, True),
            "tel": v_str(b, "tel", "Téléphone", 40), "adresse": v_str(b, "adresse", "Adresse", 200),
            "permanence": v_str(b, "permanence", "Permanence", 200)}
    with tx(ctx.conn) as conn:
        for k, v in vals.items():
            conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES (?,?)", ("site_" + k, v))
    return {"ok": True}


# ----------------------------------------------------------------------------
# Remboursements
# ----------------------------------------------------------------------------
def refund_cap_c(conn, user_id, rtype, montant_c, year, except_id="", personnes=1):
    """Plafond applicable à une demande. Règle « par personne » (ASC) : le plafond s'applique à chacune
    des personnes du foyer concernées (4 au plus) ; le plafond annuel est celui du foyer."""
    rule = conn.execute("SELECT * FROM refund_rules WHERE type=?", (rtype,)).fetchone()
    pp = bool(rule["par_personne"])
    n = max(1, min(personnes, rule["max_pers"])) if pp else 1
    foyer = rule["max_pers"] if pp else 1
    cap = montant_c
    if rule["plafond_c"] > 0:
        cap = min(cap, rule["plafond_c"] * n)
    if rule["annuel_c"] > 0:
        used = conn.execute(
            "SELECT COALESCE(SUM(accorde_c),0) FROM refunds WHERE user_id=? AND type=? AND statut IN ('approved','paid') "
            "AND substr(created,1,4)=? AND id!=?", (user_id, rtype, str(year), except_id)).fetchone()[0]
        cap = min(cap, rule["annuel_c"] * n, max(0, rule["annuel_c"] * foyer - used))
    return cap


def create_refund(ctx):
    u, b = ctx.user, ctx.body
    if u["role"] != "salarie":
        raise ApiError(403, "Seuls les salariés demandent un remboursement.")
    rtype = v_str(b, "type", "Type de dépense", 10, True)
    titre = v_str(b, "titre", "Intitulé", 120, True)
    d = v_date(b, "date", "Date de l’activité")
    mp = v_num(b, "montant", "Montant payé", 0.01, 100000, required=False)
    montant = cents(mp) if mp is not None else 0  # le montant est établi par le CSE d’après le justificatif
    justif = v_str(b, "justif", "Référence du justificatif", 80)
    note = v_str(b, "note", "Précisions", 500)
    pers = b.get("personnes", 1)
    if isinstance(pers, bool) or not isinstance(pers, int):
        raise ApiError(400, "Le nombre de personnes doit être un entier.")
    if d > date.today().isoformat():
        raise ApiError(400, "La date de l’activité ne peut pas être dans le futur.")
    with tx(ctx.conn) as conn:
        check_dossier(conn, u)
        rule = conn.execute("SELECT * FROM refund_rules WHERE type=?", (rtype,)).fetchone()
        if not rule:
            raise ApiError(400, "Type de dépense inconnu.")
        if not rule["actif"]:
            raise ApiError(409, "Les demandes sont fermées pour ce type de dépense.")
        if rule["par_personne"]:
            if pers < 1 or pers > rule["max_pers"]:
                raise ApiError(400, "Le nombre de personnes du foyer doit être compris entre 1 et %d." % rule["max_pers"])
        else:
            pers = 1
        rid, ref = new_id(), next_ref(conn, "refunds", "RMB")
        conn.execute("INSERT INTO refunds(id,ref,user_id,type,titre,date,montant_c,justif,note,statut,accorde_c,reponse,created,processed,personnes) "
                     "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (rid, ref, u["id"], rtype, titre, d, montant, justif, note, "pending", 0, "", now_iso(), None, pers))
        cap = refund_cap_c(conn, u["id"], rtype, montant, date.today().year, rid, pers)
        est = min(int(montant * rule["taux"] / 100), cap)
    return {"id": rid, "ref": ref, "estimation": euros(est) if montant > 0 else None}


def upload_image(ctx, kind, oid):
    table = {"partners": "partners", "items": "items", "site": None}.get(kind, False)
    if table is False or (kind == "site" and oid != "logo"):
        raise ApiError(404, "Type inconnu.")
    data = ctx.raw
    if not data or len(data) > MAX_IMAGE:
        raise ApiError(400 if not data else 413, "Image vide." if not data else "Image trop lourde : 2 Mo maximum.")
    mime = detect_mime(data)
    if mime not in ("image/jpeg", "image/png"):
        raise ApiError(400, "Format non accepté : envoyez une image JPEG ou PNG.")
    iid = new_id()
    with tx(ctx.conn) as conn:
        if table and not conn.execute("SELECT 1 FROM %s WHERE id=?" % table, (oid,)).fetchone():
            raise ApiError(404, "Élément introuvable.")
        conn.execute("DELETE FROM images WHERE kind=? AND owner_id=?", (kind, oid))
        conn.execute("INSERT INTO images(id,kind,owner_id,mime,data,created) VALUES (?,?,?,?,?,?)", (iid, kind, oid, mime, data, now_iso()))
    return {"id": iid}


def delete_image(ctx, kind, oid):
    if kind not in ("partners", "items", "site"):
        raise ApiError(404, "Type inconnu.")
    with tx(ctx.conn) as conn:
        conn.execute("DELETE FROM images WHERE kind=? AND owner_id=?", (kind, oid))
    return {"ok": True}


def upload_catalog(ctx, pid):
    data = ctx.raw
    if not data:
        raise ApiError(400, "Fichier vide.")
    if detect_mime(data) != "application/pdf":
        raise ApiError(400, "Le catalogue doit être un fichier PDF. Pour un fichier CSV ou Excel, utilisez l’import d’articles.")
    name, cid = clean_name(ctx.filename), new_id()
    with tx(ctx.conn) as conn:
        if not conn.execute("SELECT 1 FROM partners WHERE id=?", (pid,)).fetchone():
            raise ApiError(404, "Prestataire introuvable.")
        conn.execute("DELETE FROM catalogs WHERE partner_id=?", (pid,))
        conn.execute("INSERT INTO catalogs(id,partner_id,name,mime,size,data,created) VALUES (?,?,?,?,?,?,?)",
                     (cid, pid, name, "application/pdf", len(data), data, now_iso()))
    return {"id": cid, "name": name}


def get_catalog(ctx, cid):
    r = ctx.conn.execute("SELECT c.*, p.actif FROM catalogs c JOIN partners p ON p.id=c.partner_id WHERE c.id=?", (cid,)).fetchone()
    if not r or (ctx.user["role"] != "admin" and not r["actif"]):
        raise ApiError(404, "Catalogue introuvable.")
    return Raw(bytes(r["data"]), r["mime"], inline_headers(r["name"]))


def delete_catalog(ctx, pid):
    with tx(ctx.conn) as conn:
        conn.execute("DELETE FROM catalogs WHERE partner_id=?", (pid,))
    return {"ok": True}


def get_logo(ctx, iid):
    r = ctx.conn.execute("SELECT mime,data FROM images WHERE id=? AND kind='site'", (iid,)).fetchone()
    if not r:
        raise ApiError(404, "Logo introuvable.")
    return Raw(bytes(r["data"]), r["mime"], {"Cache-Control": "public, max-age=86400", "Content-Disposition": "inline"})


def get_image(ctx, iid):
    r = ctx.conn.execute("SELECT mime,data FROM images WHERE id=?", (iid,)).fetchone()
    if not r:
        raise ApiError(404, "Image introuvable.")
    return Raw(bytes(r["data"]), r["mime"], {"Cache-Control": "private, max-age=86400", "Content-Disposition": "inline"})


def detect_mime(data):
    if data[:5] == b"%PDF-":
        return "application/pdf"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    return None


def clean_name(raw):
    from urllib.parse import unquote
    n = unquote(raw or "justificatif")
    n = "".join(ch for ch in n if ch.isprintable() and ch not in '/\\:*?"<>|')
    return (n.strip() or "justificatif")[-100:]


def upload_file(ctx, rid):
    data = ctx.raw
    if not data:
        raise ApiError(400, "Fichier vide.")
    mime = detect_mime(data)
    if not mime:
        raise ApiError(400, "Format non accepté : envoyez un PDF, une photo JPEG ou une image PNG.")
    name = clean_name(ctx.filename)
    fid = new_id()
    with tx(ctx.conn) as conn:
        r = conn.execute("SELECT * FROM refunds WHERE id=?", (rid,)).fetchone()
        if not r or r["user_id"] != ctx.user["id"]:
            raise ApiError(404, "Demande introuvable.")
        if r["statut"] != "pending":
            raise ApiError(409, "On ne peut plus ajouter de pièce à une demande déjà traitée.")
        if conn.execute("SELECT COUNT(*) FROM attachments WHERE refund_id=?", (rid,)).fetchone()[0] >= MAX_FILES_PER_REFUND:
            raise ApiError(409, "Maximum %d pièces jointes par demande." % MAX_FILES_PER_REFUND)
        conn.execute("INSERT INTO attachments(id,refund_id,user_id,name,mime,size,data,created) VALUES (?,?,?,?,?,?,?,?)",
                     (fid, rid, ctx.user["id"], name, mime, len(data), data, now_iso()))
    return {"id": fid, "name": name}


def get_file(ctx, fid):
    f = ctx.conn.execute("SELECT * FROM attachments WHERE id=?", (fid,)).fetchone()
    if not f or (ctx.user["role"] != "admin" and f["user_id"] != ctx.user["id"]):
        raise ApiError(404, "Fichier introuvable.")
    return Raw(bytes(f["data"]), f["mime"], inline_headers(f["name"]))


def delete_file(ctx, fid):
    with tx(ctx.conn) as conn:
        f = conn.execute("SELECT a.*, r.statut FROM attachments a JOIN refunds r ON r.id=a.refund_id WHERE a.id=?", (fid,)).fetchone()
        if not f or f["user_id"] != ctx.user["id"]:
            raise ApiError(404, "Fichier introuvable.")
        if f["statut"] != "pending":
            raise ApiError(409, "La demande est déjà traitée.")
        conn.execute("DELETE FROM attachments WHERE id=?", (fid,))
    return {"ok": True}


def cancel_refund(ctx, rid):
    with tx(ctx.conn) as conn:
        r = conn.execute("SELECT * FROM refunds WHERE id=?", (rid,)).fetchone()
        if not r or r["user_id"] != ctx.user["id"]:
            raise ApiError(404, "Demande introuvable.")
        if r["statut"] not in ("pending", "approved"):
            raise ApiError(409, "Seule une demande en attente ou acceptée (pas encore remboursée) peut être annulée. Contactez le CSE pour un remboursement déjà versé.")
        # l'annulation retire le montant accordé : le plafond annuel du salarié est rétabli
        conn.execute("UPDATE refunds SET statut='cancelled', accorde_c=0, processed=? WHERE id=?", (now_iso(), rid))
    return {"ok": True}


def process_refund(ctx, rid):
    b = ctx.body
    st = b.get("statut")
    if st not in ("pending", "approved", "paid", "refused", "cancelled"):
        raise ApiError(400, "Décision inconnue.")
    reponse = v_str(b, "reponse", "Message", 500)
    ok = st in ("approved", "paid")
    mont = v_num(b, "montant", "Montant payé", 0.01, 100000, required=False)
    acc_in = v_num(b, "accorde", "Montant accordé", 0, 100000, required=False) if ok else None
    with tx(ctx.conn) as conn:
        r = conn.execute("SELECT * FROM refunds WHERE id=?", (rid,)).fetchone()
        if not r:
            raise ApiError(404, "Demande introuvable.")
        montant_c = cents(mont) if mont is not None else r["montant_c"]
        accorde = 0
        if ok:
            if montant_c <= 0:
                raise ApiError(400, "Indiquez le montant payé d’après le justificatif.")
            rule = conn.execute("SELECT * FROM refund_rules WHERE type=?", (r["type"],)).fetchone()
            cap = refund_cap_c(conn, r["user_id"], r["type"], montant_c, r["created"][:4], rid, r["personnes"])
            if acc_in is None:  # calcul automatique : taux de la règle, dans la limite du plafond
                accorde = min(int(montant_c * rule["taux"] / 100), cap)
            else:
                accorde = cents(acc_in)
                if accorde > cap:
                    raise ApiError(409, "Le montant accordé dépasse le plafond applicable (%.2f €)." % (cap / 100))
        conn.execute("UPDATE refunds SET montant_c=?, statut=?, accorde_c=?, reponse=?, processed=? WHERE id=?", (montant_c, st, accorde, reponse, now_iso(), rid))
    return {"ok": True}


def update_rule(ctx, rtype):
    b = ctx.body
    taux = v_num(b, "taux", "Taux", 0, 100)
    plafond = cents(v_num(b, "plafond", "Plafond par demande", 0, 100000))
    annuel = cents(v_num(b, "annuel", "Plafond annuel", 0, 1000000))
    actif = 1 if v_bool(b, "actif", True) else 0
    with tx(ctx.conn) as conn:
        if conn.execute("UPDATE refund_rules SET taux=?, plafond_c=?, annuel_c=?, actif=? WHERE type=?", (taux, plafond, annuel, actif, rtype)).rowcount == 0:
            raise ApiError(404, "Règle introuvable.")
        if "maxPers" in b:
            mp = b["maxPers"]
            if isinstance(mp, bool) or not isinstance(mp, int) or mp < 1 or mp > 10:
                raise ApiError(400, "Le nombre de personnes maximum doit être compris entre 1 et 10.")
            conn.execute("UPDATE refund_rules SET max_pers=? WHERE type=? AND par_personne=1", (mp, rtype))
    return {"ok": True}


class Raw:
    def __init__(self, body, ctype, headers=None):
        self.body, self.ctype, self.headers = body, ctype, headers or {}


def public_config(ctx):
    empty = ctx.conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
    site = site_out(ctx.conn)
    return {"setup": empty, "siteName": site["nom"], "contactEmail": site["email"], "contactTel": site["tel"], "logo": site["logo"]}


def setup_admin(ctx):
    """Création du premier compte administrateur, possible uniquement tant qu'aucun compte n'existe."""
    b = ctx.body
    email = v_email(b)
    nom = v_str(b, "nom", "Nom et prénom", 100, True)
    pw = b.get("pw")
    if not isinstance(pw, str) or len(pw) < 8:
        raise ApiError(400, "Le mot de passe doit contenir au moins 8 caractères.")
    with tx(ctx.conn) as conn:
        if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] > 0:
            raise ApiError(409, "L’installation est déjà terminée.")
        conn.execute("INSERT INTO users(id,email,nom,mat,role,plafond_c,actif,pw_hash,created) VALUES (?,?,?,?,?,?,?,?,?)", (new_id(), email, nom, None, "admin", 0, 1, hash_pw(pw), now_iso()))
    return {"ok": True}


# ----------------------------------------------------------------------------
# Routage HTTP
# ----------------------------------------------------------------------------
ROUTES = []


def route(method, pattern, fn, auth="user"):
    ROUTES.append((method, re.compile("^" + pattern + "$"), fn, auth))


route("GET", r"/api/config", public_config, None)
route("POST", r"/api/login", login, None)
route("POST", r"/api/setup", setup_admin, None)
route("POST", r"/api/logout", logout, "user")
route("GET", r"/api/bootstrap", bootstrap, "user")
route("POST", r"/api/me/password", change_password, "user")
route("POST", r"/api/orders", create_order, "user")
route("PATCH", r"/api/orders/([0-9a-f]+)", set_order_status, "user")
route("POST", r"/api/images/(partners|items|site)/([\w-]+)", upload_image, "admin")
route("POST", r"/api/catalogs/partner/([\w-]+)", upload_catalog, "admin")
route("DELETE", r"/api/catalogs/partner/([\w-]+)", delete_catalog, "admin")
route("GET", r"/api/catalogs/([\w-]+)", get_catalog, "user")
route("GET", r"/api/logo/([0-9a-f]+)", get_logo, None)
route("DELETE", r"/api/images/(partners|items|site)/([\w-]+)", delete_image, "admin")
route("GET", r"/api/images/([0-9a-f]+)", get_image, "user")
route("PUT", r"/api/cv", put_cv, "admin")
route("POST", r"/api/cv/choice", set_cv_choice, "user")
route("PUT", r"/api/cv/requests/([0-9a-f]+)/deliver", deliver_cv, "admin")
route("PUT", r"/api/me/droits", set_droits, "user")
route("POST", r"/api/droits/files/([a-z]+)", upload_droits_file, "user")
route("GET", r"/api/dfiles/([0-9a-f]+)", get_droits_file, "user")
route("DELETE", r"/api/dfiles/([0-9a-f]+)", delete_droits_file, "user")
route("PUT", r"/api/dfiles/([0-9a-f]+)/review", review_droits_file, "admin")
route("PUT", r"/api/users/([0-9a-f]+)/droits", admin_set_droits, "admin")
route("PUT", r"/api/bareme", put_bareme, "admin")
route("POST", r"/api/refunds", create_refund, "user")
route("POST", r"/api/messages", create_message, "user")
route("PUT", r"/api/messages/([0-9a-f]+)", answer_message, "admin")
route("GET", r"/api/messages", list_messages, "user")
route("POST", r"/api/messages/([0-9a-f]+)/reply", reply_message, "user")
route("POST", r"/api/messages/([0-9a-f]+)/read", read_message, "user")
route("POST", r"/api/refunds/([0-9a-f]+)/cancel", cancel_refund, "user")
route("POST", r"/api/refunds/([0-9a-f]+)/files", upload_file, "user")
route("GET", r"/api/files/([0-9a-f]+)", get_file, "user")
route("DELETE", r"/api/files/([0-9a-f]+)", delete_file, "user")
route("POST", r"/api/users/([0-9a-f]+)/reset", reset_password, "admin")
route("PUT", r"/api/refunds/([0-9a-f]+)", process_refund, "admin")
route("PUT", r"/api/rules/([a-z]+)", update_rule, "admin")
route("POST", r"/api/partners", create_partner, "admin")
route("PUT", r"/api/partners/([\w-]+)", update_partner, "admin")
route("DELETE", r"/api/partners/([\w-]+)", delete_partner, "admin")
route("POST", r"/api/items", create_item, "admin")
route("PUT", r"/api/items/([\w-]+)", update_item, "admin")
route("DELETE", r"/api/items/([\w-]+)", delete_item, "admin")
route("POST", r"/api/import", import_rows, "admin")
route("POST", r"/api/users", create_user, "admin")
route("PUT", r"/api/users/([0-9a-f]+)", update_user, "admin")
route("DELETE", r"/api/users/([0-9a-f]+)", delete_user, "admin")
route("POST", r"/api/content/([a-z]+)", create_content, "admin")
route("PUT", r"/api/content/([a-z]+)/([0-9a-f]+)", update_content, "admin")
route("DELETE", r"/api/content/([a-z]+)/([0-9a-f]+)", delete_content, "admin")
route("PUT", r"/api/site", update_site, "admin")

STATIC_FILES = {"/": "index.html", "/index.html": "index.html", "/app.js": "app.js", "/style.css": "style.css"}
MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8"}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


class Ctx:
    pass


class Handler(BaseHTTPRequestHandler):
    server_version = "CSE"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def security_headers(self):
        h = {"Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
             "Referrer-Policy": "same-origin", "Permissions-Policy": "camera=(), microphone=(), geolocation=()"}
        if SECURE_COOKIES:
            h["Strict-Transport-Security"] = "max-age=31536000"
        return h

    def send_bytes(self, status, body, ctype, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        merged = {"Cache-Control": "no-store"}
        merged.update(self.security_headers())
        merged.update(extra or {})  # un en-tête fourni remplace celui par défaut (jamais de doublon)
        for k, v in merged.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_json(self, status, data, extra=None):
        self.send_bytes(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", extra)

    def client_ip(self):
        return self.client_address[0]

    def do_GET(self):
        self.handle_any()

    def do_HEAD(self):
        self.handle_any()

    def do_POST(self):
        self.handle_any()

    def do_PUT(self):
        self.handle_any()

    def do_PATCH(self):
        self.handle_any()

    def do_DELETE(self):
        self.handle_any()

    def handle_any(self):
        path = urlparse(self.path).path
        try:
            if path.startswith("/api/"):
                self.handle_api(path)
            elif self.command in ("GET", "HEAD"):
                self.handle_static(path)
            else:
                raise ApiError(405, "Méthode non autorisée.")
        except ApiError as e:
            if self.command != "GET":
                self.close_connection = True  # corps éventuellement non lu
            self.send_json(e.status, {"error": e.message})
        except Exception:
            traceback.print_exc()
            self.send_json(500, {"error": "Erreur interne du serveur."})

    def handle_static(self, path):
        name = STATIC_FILES.get(path)
        if not name:
            return self.send_bytes(404, b"Not found", "text/plain; charset=utf-8")
        f = STATIC / name
        self.send_bytes(200, f.read_bytes(), MIME[f.suffix])

    def read_body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            self.close_connection = True
            raise ApiError(413, "Requête trop volumineuse.")
        if n == 0:
            return {}
        raw = self.rfile.read(n)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise ApiError(400, "Requête illisible.")
        if not isinstance(data, dict):
            raise ApiError(400, "Requête invalide.")
        return data

    def read_raw(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_FILE:
            left = min(n, 4 * MAX_FILE)  # on vide le corps pour que le navigateur reçoive bien la réponse
            while left > 0:
                chunk = self.rfile.read(min(65536, left))
                if not chunk:
                    break
                left -= len(chunk)
            self.close_connection = True
            raise ApiError(413, "Fichier trop volumineux (5 Mo maximum).")
        return self.rfile.read(n) if n else b""

    def cookie_token(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "cse_session":
                return v
        return None

    def handle_api(self, path):
        match = None
        allowed = set()
        for method, rx, fn, auth in ROUTES:
            m = rx.match(path)
            if m:
                allowed.add(method)
                if method == self.command:
                    match = (m, fn, auth)
        if not match:
            raise ApiError(405 if allowed else 404, "Route inconnue.")
        m, fn, auth = match
        ctx = Ctx()
        ctx.ip = self.client_ip()
        ctx.token = self.cookie_token()
        ctx.set_cookie = None
        ctx.clear_cookie = False
        ctx.user = None
        ctx.body = {}
        ctx.raw = b""
        ctx.filename = None
        if self.command != "GET":
            if self.headers.get("X-CSE") != "1":
                raise ApiError(403, "Requête refusée.")
            origin = self.headers.get("Origin")
            if origin and urlparse(origin).netloc != self.headers.get("Host"):
                raise ApiError(403, "Origine refusée.")
            if fn in (upload_file, upload_droits_file, upload_image, upload_catalog):
                ctx.raw = self.read_raw()
                ctx.filename = self.headers.get("X-Filename")
            else:
                ctx.body = self.read_body()
        conn = connect()
        ctx.conn = conn
        try:
            if auth:
                ctx.user = self.authenticate(conn, ctx.token)
                if not ctx.user:
                    raise ApiError(401, "Session expirée. Reconnectez-vous.")
                if ctx.user["must_change"] and fn not in (bootstrap, logout, change_password):
                    raise ApiError(403, "Vous devez d’abord choisir un nouveau mot de passe.")
                if auth == "admin" and ctx.user["role"] != "admin":
                    raise ApiError(403, "Action réservée aux administrateurs.")
            result = fn(ctx, *m.groups())
        finally:
            conn.close()
        extra = {}
        if ctx.set_cookie:
            extra["Set-Cookie"] = "cse_session=%s; HttpOnly; SameSite=Strict; Path=/; Max-Age=%d%s" % (
                ctx.set_cookie, SESSION_HOURS * 3600, "; Secure" if SECURE_COOKIES else "")
        if ctx.clear_cookie:
            extra["Set-Cookie"] = "cse_session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0%s" % ("; Secure" if SECURE_COOKIES else "")
        if isinstance(result, Raw):
            extra.update(result.headers)
            body = result.body if isinstance(result.body, bytes) else result.body.encode("utf-8")
            return self.send_bytes(200, body, result.ctype, extra)
        self.send_json(200, result, extra)

    @staticmethod
    def authenticate(conn, token):
        if not token:
            return None
        return conn.execute(
            "SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=? AND s.expires>? AND u.actif=1",
            (sha(token), now_iso())).fetchone()


class CseServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 256  # file d'attente de connexions : absorbe les pics (valeur par défaut : 5)


def make_server(host, port):
    return CseServer((host, port), Handler)


def main():
    ap = argparse.ArgumentParser(description="Serveur du site CSE")
    ap.add_argument("--host", default=os.environ.get("CSE_HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("CSE_PORT", "8080")))
    args = ap.parse_args()
    init_db()
    srv = make_server(args.host, args.port)
    print("Site CSE disponible sur http://%s:%d (base : %s)" % (args.host, args.port, DB_PATH))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nArrêt.")


if __name__ == "__main__":
    main()
