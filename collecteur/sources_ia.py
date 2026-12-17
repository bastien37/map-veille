"""MAP – Nouvelles sources proposées par Albert, une fois par semaine.

MAP repère les zones les moins couvertes par le fil, demande à Albert des flux RSS de médias de ces régions,
puis teste chaque adresse (Albert n'a pas accès à internet : il propose de mémoire, et se trompe souvent).
Les flux qui fonctionnent sont ajoutés DÉSACTIVÉS, avec le résultat du test dans leurs notes : un administrateur
vérifie le sérieux du média et ses conditions d'utilisation, puis l'active dans l'onglet Sources.
Une adresse déjà proposée (gardée ou non) n'est jamais reproposée.
"""

import json
import os
import re
import time
from datetime import timedelta

import base
import collect
import synthese

PERIODE = timedelta(days=7)
MAX_AJOUTS = 5          # sources ajoutées par semaine au plus : l'onglet Sources doit rester lisible
MIN_ARTICLES = 5        # un flux plus maigre n'apporterait presque rien
DUREE_MAX = 180         # secondes pour tester les propositions

CONSIGNES = """Tu aides à compléter les sources d'un outil de veille sur l'actualité internationale.
Propose jusqu'à {n} flux RSS d'actualité internationale de médias reconnus et sérieux (presse de référence,
agences, radios et télévisions publiques, organisations internationales) qui couvrent surtout ces zones :
{zones}. Privilégie des médias de ces régions. Uniquement des flux en français ou en anglais.
N'en propose aucun de cette liste, déjà connue : {exclus}.
Donne l'adresse exacte du flux RSS (pas celle du site). Réponds uniquement par un tableau JSON, sans autre texte :
[{{"nom": "Nom du média", "url": "https://...", "langue": "fr" ou "en", "zone": "code de zone"}}]
Codes de zone : {codes}."""


def zones_faibles(cx, maintenant, n: int = 3) -> list:
    """Codes des n zones qui ont le moins d'articles dans le fil des 30 derniers jours."""
    comptes = dict.fromkeys(base.ZONES, 0)
    comptes.update(dict(cx.execute("SELECT zone, COUNT(*) FROM fil WHERE date_pub >= ? GROUP BY zone",
                                   ((maintenant - base.DUREE_FIL).isoformat(),)).fetchall()))
    return sorted(comptes, key=comptes.get)[:n]


def lire_propositions(texte: str) -> list:
    """Tableau JSON de la réponse d'Albert (il l'entoure parfois de texte ou de ```)."""
    m = re.search(r"\[.*\]", texte, re.S)
    try:
        liste = json.loads(m.group(0)) if m else []
    except ValueError:
        return []
    return [p for p in liste if isinstance(p, dict) and str(p.get("url", "")).startswith(("http://", "https://"))
            and p.get("nom")]


def tester(p: dict, ref: dict, maintenant) -> tuple:
    """(True, note) si le flux répond, contient assez d'articles récents ; sinon (False, raison)."""
    try:
        lot = collect.collecter_source(base.config_collecte({"type": "rss", "nom": p["nom"], "url": p["url"]}), False, ref)
    except Exception as e:   # adresse inventée, site injoignable, page qui n'est pas un flux…
        return False, f"Flux illisible : {str(e)[:200]}"
    articles = [collect.trier(a, ref) for a in lot if a["titre"] and a["lien"].startswith("http")]
    recents = [a for a in articles if a["date"] and a["date"] >= maintenant - timedelta(days=7)]
    if len(articles) < MIN_ARTICLES or not recents:
        return False, f"{len(articles)} articles, dont {len(recents)} de moins de 7 jours : trop peu"
    classes = [a for a in articles if a["zone"] and a["theme"]]
    dans_zone = sum(1 for a in classes if a["zone"] == p.get("zone"))
    zone = base.ZONES.get(p.get("zone"), "zone non précisée")
    return True, (f"Proposée par Albert le {maintenant:%d/%m/%Y} pour « {zone} ». Test : {len(articles)} articles, "
                  f"{len(classes)} classés automatiquement ({round(100 * len(classes) / len(articles))} %), "
                  f"dont {dans_zone} sur cette zone. Avant d'activer : vérifier le sérieux du média, "
                  f"sa langue et ses conditions d'utilisation.")


def proposer(cx, maintenant, cle: str = None, forcer: bool = False):
    """Au plus une fois par semaine : demande des sources à Albert, teste, ajoute les bonnes désactivées.
    Renvoie la liste des noms ajoutés, ou None si ce n'est pas encore le moment."""
    derniere = cx.execute("SELECT MAX(date) FROM propositions_sources").fetchone()[0]
    if derniere and derniere >= (maintenant - PERIODE).isoformat() and not forcer:
        return None
    cle = cle or os.environ.get("ALBERT_API_KEY")
    if not cle:
        raise RuntimeError("Variable d'environnement ALBERT_API_KEY absente.")
    faibles = zones_faibles(cx, maintenant)
    connues = [*(f"{s['nom']} ({s['url'] or s['type']})" for s in base.lister_sources(cx)),
               *(r[0] for r in cx.execute("SELECT url FROM propositions_sources"))]
    texte = synthese.discuter(cle, {"model": synthese.choisir_modele(cle), "temperature": 0.3, "messages": [
        {"role": "system", "content": CONSIGNES.format(
            n=8, zones=", ".join(f"{base.ZONES[z]} ({z})" for z in faibles), exclus="; ".join(connues) or "aucune",
            codes=", ".join(f"{c} = {n}" for c, n in base.ZONES.items()))},
        {"role": "user", "content": "Propose les flux."}]}, duree_max=180)
    deja = {s["url"] for s in base.lister_sources(cx)} | {r[0] for r in cx.execute("SELECT url FROM propositions_sources")}
    ref, ajoutees, fin = collect.referentiels(), [], time.monotonic() + DUREE_MAX
    for p in lire_propositions(texte):
        if len(ajoutees) >= MAX_AJOUTS or time.monotonic() > fin:
            break
        url = p["url"].strip()
        if url in deja:
            continue
        deja.add(url)
        ok, note = tester({**p, "url": url}, ref, maintenant)
        statut = "rejetee"
        if ok:
            try:
                base.ajouter_source(cx, {"nom": str(p["nom"])[:80], "type": "rss", "url": url, "actif": False,
                                         "langue": p.get("langue") if p.get("langue") in base.LANGUES else "en",
                                         "notes": note})
                statut = "ajoutee"
                ajoutees.append(str(p["nom"])[:80])
            except ValueError as e:   # nom déjà pris par une autre source
                note = str(e)
        cx.execute("INSERT OR REPLACE INTO propositions_sources VALUES (?, ?, ?, ?, ?)",
                   (url, str(p["nom"])[:80], maintenant.isoformat(), statut, note))
        cx.commit()
    if not ajoutees and not cx.execute("SELECT 1 FROM propositions_sources WHERE date = ?",
                                       (maintenant.isoformat(),)).fetchone():
        # réponse inexploitable : on note quand même le passage, pour ne réessayer que la semaine prochaine
        cx.execute("INSERT OR REPLACE INTO propositions_sources VALUES (?, ?, ?, 'rejetee', ?)",
                   (f"aucune:{maintenant.isoformat()}", "—", maintenant.isoformat(), "Réponse d'Albert inexploitable"))
        cx.commit()
    return ajoutees
