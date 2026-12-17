"""
MAP – API et serveur web.

Le front (site/) ne contient aucune donnée : il interroge cette API, qui lit la base SQLite
alimentée par le collecteur. Les filtres et les comptages sont faits côté serveur.

Lancer :
    uv run uvicorn serveur.app:app --reload             # développement : http://localhost:8000
    uv run uvicorn serveur.app:app --host 0.0.0.0       # serveur accessible depuis le réseau

Documentation interactive de l'API : http://localhost:8000/docs
"""
import json
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "collecteur"))
import base # noqa: E402  (schéma et référentiels partagés avec le collecteur)
import collect  # noqa: E402  (normaliser() : même normalisation des titres que le collecteur)

base.charger_env()   # réglages du fichier .env (adresse admin, domaines autorisés, envoi d'e-mails…)

BASE = Path(os.environ.get("MAP_BASE", base.BASE))

from serveur import comptes  # noqa: E402  (après BASE : comptes lit app.BASE)
from serveur.comptes import utilisateur  # noqa: E402
CARTE = RACINE / "donnees" / "carte.json"
CARTE_PAYS = RACINE / "donnees" / "pays_carte.json"   # généré par outils/generer_pays_carte.mjs
SITE = RACINE / "site"

app = FastAPI(
    title="MAP – Monitoring de l'Actualité Planétaire",
    description="API de lecture des actualités collectées et triées par zone et par thème.",
    version="0.3.0",
)


# ---------------------------------------------------------------------------
# Accès à la base (lecture seule)
# ---------------------------------------------------------------------------
def connexion():
    if not BASE.exists():
        raise HTTPException(503, "Base de données absente : lancez d'abord le collecteur "
                                 "(uv run collecteur/collect.py).")
    # as_uri() donne file:///C:/... : la seule forme d'URI correcte sous Windows (pas de « \\ »)
    cx = sqlite3.connect(Path(BASE).resolve().as_uri() + "?mode=ro", uri=True, check_same_thread=False)
    cx.row_factory = sqlite3.Row
    cx.create_function("normaliser", 1, lambda s: collect.normaliser(s or ""), deterministic=True)   # recherche
    try:
        yield cx
    finally:
        cx.close()


def maintenant() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


PAYS_LISTE = r"^[A-Z]{3}(,[A-Z]{3}){0,49}$"   # un ou plusieurs pays (ISO 3), séparés par des virgules
LANGUE = Query("fr", pattern="^(fr|en)$", description="langue d'affichage : fr ou en")
COURTS_EN = {"eur": "Europe", "rus": "Russia / East", "mena": "MENA", "afr": "Sub-Sah. Africa",
             "asi": "Asia / Indo-Pac.", "ame": "Americas"}


def verifier(zone: Optional[str], theme: Optional[str]):
    """zone et theme : un code ou plusieurs séparés par des virgules (sélection multiple)."""
    for z in (zone.split(",") if zone else []):
        if z not in base.ZONES:
            raise HTTPException(422, f"Zone inconnue : {z}. Codes valides : {', '.join(base.ZONES)}")
    for th in (theme.split(",") if theme else []):
        if th not in base.THEMES:
            raise HTTPException(422, f"Thème inconnu : {th}. Codes valides : {', '.join(base.THEMES)}")


def filtre_sql(zone, theme, jours, q=None, pays=None):
    """Clause WHERE commune : période (D05), zone, thème, pays et recherche dans les titres."""
    depuis = (maintenant() - timedelta(days=jours)).isoformat()
    clauses, params = ["date_pub >= ?"], [depuis]
    if pays:
        liste = pays.split(",")
        clauses.append(f"pays IN ({','.join('?' * len(liste))})")
        params += liste
    for mot in (collect.normaliser(q).split() if q else []):   # sans accents ni majuscules ; tous les mots
        clauses.append("(titre_norm LIKE ? OR normaliser(titre_trad) LIKE ?)")   # titre d'origine ou traduit
        params += [f"%{mot}%"] * 2
    if zone:
        liste = zone.split(",")
        clauses.append(f"zone IN ({','.join('?' * len(liste))})")
        params += liste
    if theme:
        liste = theme.split(",")
        clauses.append(f"theme IN ({','.join('?' * len(liste))})")
        params += liste
    return " AND ".join(clauses), params


# ---------------------------------------------------------------------------
# Routes de l'API
# ---------------------------------------------------------------------------
@app.get("/api/referentiel", summary="Zones (avec leur tracé sur la carte) et thèmes")
def referentiel(langue: str = LANGUE, cx: sqlite3.Connection = Depends(connexion), _=Depends(utilisateur)):
    carte = json.loads(CARTE.read_text(encoding="utf-8"))["zones"]
    zones = [{"code": r["code"], "nom": r["nom"], **carte.get(r["code"], {})}
             for r in cx.execute("SELECT code, nom FROM zones")]
    themes = [dict(r) for r in cx.execute("SELECT code, nom FROM themes")]
    # noms dans les deux langues : la synthèse pas encore traduite se filtre avec les noms français
    for liste, en in ((zones, base.ZONES_EN), (themes, base.THEMES_EN)):
        for x in liste:
            x["noms"] = {"fr": x["nom"], "en": en.get(x["code"], x["nom"])}
            x["nom"] = x["noms"][langue]
    if langue == "en":   # noms courts écrits sur la carte (carte.json est en français)
        for z in zones:
            z["court"] = COURTS_EN.get(z["code"], z.get("court"))
    ordre = list(base.ZONES)
    zones.sort(key=lambda z: ordre.index(z["code"]) if z["code"] in ordre else 99)
    themes.sort(key=lambda t: list(base.THEMES).index(t["code"]) if t["code"] in base.THEMES else 99)
    return {"zones": zones, "themes": themes,
            "duree_nouveau_heures": int(base.DUREE_NOUVEAU.total_seconds() // 3600)}


@app.get("/api/synthese", summary="Nombre d'articles et de nouveautés par zone (coloration de la carte)")
def synthese(theme: Optional[str] = None, jours: int = Query(30, ge=1, le=365),
             q: Optional[str] = Query(None, max_length=100),
             pays: Optional[str] = Query(None, pattern=PAYS_LISTE),
             cx: sqlite3.Connection = Depends(connexion), _=Depends(utilisateur)):
    verifier(None, theme)
    where, params = filtre_sql(None, theme, jours, q, pays)
    seuil_nouveau = (maintenant() - base.DUREE_NOUVEAU).isoformat()
    lignes = cx.execute(
        f"""SELECT zone, COUNT(*) AS total, SUM(ajout >= ?) AS nouveaux
            FROM fil WHERE {where} GROUP BY zone""", [seuil_nouveau, *params]).fetchall()
    par_zone = {code: {"total": 0, "nouveaux": 0} for code in base.ZONES}
    for r in lignes:
        par_zone[r["zone"]] = {"total": r["total"], "nouveaux": r["nouveaux"] or 0}
    derniere = cx.execute("SELECT fin FROM collectes WHERE fin IS NOT NULL AND hors_ligne = 0 "
                          "ORDER BY id DESC LIMIT 1").fetchone()
    sources = [r[0] for r in cx.execute(
        f"SELECT source, COUNT(*) n FROM fil WHERE {where} GROUP BY source ORDER BY n DESC", params)]
    if not derniere:   # pas encore de collecte en ligne : date du dernier ajout en base
        derniere = cx.execute("SELECT MAX(ajout) AS fin FROM articles").fetchone()
    return {"mise_a_jour": derniere["fin"] if derniere else None,
            "zones": par_zone,
            "total": sum(z["total"] for z in par_zone.values()),
            "sources": sources}


@app.get("/api/articles", summary="Fil d'actualité filtré, du plus récent au plus ancien")
def articles(zone: Optional[str] = None, theme: Optional[str] = None,
             jours: int = Query(30, ge=1, le=365),
             limite: int = Query(150, ge=1, le=500), decalage: int = Query(0, ge=0),
             q: Optional[str] = Query(None, max_length=100),
             pays: Optional[str] = Query(None, pattern=PAYS_LISTE), langue: str = LANGUE,
             cx: sqlite3.Connection = Depends(connexion), _=Depends(utilisateur)):
    verifier(zone, theme)
    where, params = filtre_sql(zone, theme, jours, q, pays)
    seuil_nouveau = (maintenant() - base.DUREE_NOUVEAU).isoformat()
    total, nouveaux = cx.execute(f"SELECT COUNT(*), COALESCE(SUM(ajout >= ?), 0) FROM fil WHERE {where}",
                                 [seuil_nouveau, *params]).fetchone()
    lignes = cx.execute(
        f"""SELECT id, titre, titre_trad, langue, source, date_pub AS date, zone, theme, lien, ajout >= ? AS nouveau
            FROM fil WHERE {where} ORDER BY date_pub DESC LIMIT ? OFFSET ?""",
        [seuil_nouveau, *params, limite, decalage]).fetchall()

    def article(r):
        # titre dans la langue demandée s'il est traduit ; sinon titre d'origine (traduction pas encore faite)
        traduit = r["langue"] != langue and bool(r["titre_trad"])
        a = {k: r[k] for k in ("id", "source", "date", "zone", "theme", "lien")}
        return {**a, "titre": r["titre_trad"] if traduit else r["titre"], "nouveau": bool(r["nouveau"]),
                "langue": r["langue"], "langue_titre": langue if traduit else r["langue"],
                "traduction_a_venir": r["langue"] != langue and r["titre_trad"] is None}
    return {"total": total, "nouveaux": nouveaux, "decalage": decalage, "articles": [article(r) for r in lignes]}


@app.get("/api/carte-pays", summary="Tracé SVG des pays (même repère que les zones)")
def carte_pays(_=Depends(utilisateur)):
    return FileResponse(CARTE_PAYS, media_type="application/json",
                        headers={"Cache-Control": "private, max-age=86400"})   # fichier fixe : gardé un jour


@app.get("/api/pays", summary="Nombre d'articles et de nouveautés par pays (carte par pays)")
def par_pays(zone: Optional[str] = None, theme: Optional[str] = None, jours: int = Query(30, ge=1, le=365),
             q: Optional[str] = Query(None, max_length=100),
             cx: sqlite3.Connection = Depends(connexion), _=Depends(utilisateur)):
    verifier(zone, theme)
    where, params = filtre_sql(zone, theme, jours, q)
    seuil_nouveau = (maintenant() - base.DUREE_NOUVEAU).isoformat()
    lignes = cx.execute(f"""SELECT pays, COUNT(*) AS total, SUM(ajout >= ?) AS nouveaux FROM fil
                            WHERE {where} AND pays IS NOT NULL GROUP BY pays""", [seuil_nouveau, *params]).fetchall()
    total, sans = cx.execute(f"SELECT COUNT(*), SUM(pays IS NULL) FROM fil WHERE {where}", params).fetchone()
    return {"pays": {r["pays"]: {"total": r["total"], "nouveaux": r["nouveaux"] or 0} for r in lignes},
            "total": total, "sans_pays": sans or 0}


@app.get("/api/resume", summary="Synthèse IA d'un jour ou d'une semaine (rédigée par l'API Albert)")
def resume(jour: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
           semaine: Optional[str] = Query(None, pattern=r"^\d{4}-W\d{2}$"), langue: str = LANGUE,
           cx: sqlite3.Connection = Depends(connexion), _=Depends(utilisateur)):
    def dans_la_langue(ligne, type_):   # synthèse anglaise si demandée et déjà traduite, sinon française
        d = dict(ligne)
        anglais = langue == "en" and bool(d.get("texte_en"))
        d["texte"], d["langue"] = (d["texte_en"], "en") if anglais else (d["texte"], "fr")
        d.pop("texte_en", None)
        return {**d, "type": type_}
    try:
        jours = [r[0] for r in cx.execute("SELECT jour FROM syntheses ORDER BY jour DESC")]
        semaines = [dict(r) for r in cx.execute("SELECT semaine, debut FROM syntheses_hebdo ORDER BY semaine DESC")]
    except sqlite3.OperationalError:   # base pas encore migrée (aucune collecte depuis la mise à jour)
        jours, semaines = [], []
    listes = {"jours": jours, "semaines": semaines}
    if semaine:
        ligne = cx.execute("SELECT * FROM syntheses_hebdo WHERE semaine = ?", (semaine,)).fetchone()
        if not ligne:
            raise HTTPException(404, f"Pas de synthèse pour la semaine {semaine}.")
        return {**listes, "synthese": dans_la_langue(ligne, "semaine")}
    if jour and jour not in jours:
        raise HTTPException(404, f"Pas de synthèse pour le {jour}.")
    if not jours:
        return {**listes, "synthese": None}
    ligne = cx.execute("SELECT * FROM syntheses WHERE jour = ?", (jour or jours[0],)).fetchone()
    return {**listes, "synthese": dans_la_langue(ligne, "jour")}


@app.get("/api/collectes", summary="Journal des dernières collectes et état des sources")
def collectes(limite: int = Query(5, ge=1, le=50), cx: sqlite3.Connection = Depends(connexion), _=Depends(utilisateur)):
    sortie = []
    for c in cx.execute("SELECT * FROM collectes ORDER BY id DESC LIMIT ?", (limite,)).fetchall():
        sources = [dict(s) for s in cx.execute(
            "SELECT source, statut, nb, message FROM collectes_sources WHERE collecte_id = ?", (c["id"],))]
        sortie.append({**dict(c), "hors_ligne": bool(c["hors_ligne"]), "sources": sources})
    return sortie


# ---------------------------------------------------------------------------
# Administration (page /admin et routes /api/admin/*, protégées par mot de passe)
# ---------------------------------------------------------------------------
from serveur.admin import routeur as routeur_admin  # noqa: E402
from serveur.comptes import routeur as routeur_comptes  # noqa: E402

app.include_router(routeur_comptes)
app.include_router(routeur_admin)


# ---------------------------------------------------------------------------
# Front (fichiers statiques, sans données)
# ---------------------------------------------------------------------------
@app.get("/", include_in_schema=False)
def accueil(request: Request, cx=Depends(comptes.connexion_ecriture)):
    if not comptes.utilisateur_courant(request, cx):
        return RedirectResponse("/connexion", 303)
    return comptes.page_html(SITE / "index.html")


app.mount("/", StaticFiles(directory=SITE), name="site")
