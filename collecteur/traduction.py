"""MAP – Traduction des titres d'articles par MyMemory (gratuit, sans compte ni clé), comme dans pea-radar.

Quota : 5 000 caractères par jour sans adresse e-mail, 50 000 avec MAP_TRADUCTEUR_EMAIL (aucune inscription).
Chaque titre est traduit une fois, dans l'autre langue du site, et gardé en base (articles.titre_trad).
Si MyMemory est en panne ou que le quota est atteint, les titres restants gardent titre_trad à NULL :
ils seront traduits à la collecte suivante.
"""

import html
import json
import logging
import os
import time
import urllib.parse
import urllib.request

log = logging.getLogger("map.traduction")

URL = "https://api.mymemory.translated.net/get"
MAX_OCTETS = 450        # MyMemory refuse les requêtes de plus de 500 octets
DUREE_MAX = 240         # secondes : la collecte ne doit pas s'éterniser, le reste attend la suivante
AUTRE = {"fr": "en", "en": "fr"}


class QuotaAtteint(RuntimeError):
    """MyMemory refuse de traduire (quota du jour atteint ou service indisponible)."""


def traduire(texte: str, de: str, vers: str) -> str:
    """Traduit un texte court. Lève QuotaAtteint si MyMemory refuse ou ne répond pas."""
    params = {"q": texte, "langpair": f"{de}|{vers}"}
    if os.environ.get("MAP_TRADUCTEUR_EMAIL"):
        params["de"] = os.environ["MAP_TRADUCTEUR_EMAIL"]
    try:
        with urllib.request.urlopen(f"{URL}?{urllib.parse.urlencode(params)}", timeout=20) as r:
            corps = json.load(r)
        sortie = html.unescape(corps["responseData"]["translatedText"] or "").strip()
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise QuotaAtteint(f"MyMemory ne répond pas : {type(e).__name__}") from None
    if str(corps.get("responseStatus")) != "200" or sortie.upper().startswith("MYMEMORY WARNING") or not sortie:
        raise QuotaAtteint(f"MyMemory refuse : {sortie[:200] or corps.get('responseStatus')}")
    return sortie


def traduire_titres(cx, limite: int = 500) -> tuple:
    """Traduit les titres des articles du fil pas encore traduits (titre_trad NULL), les plus récents d'abord.
    Renvoie (nombre traduits, nombre restant à traduire)."""
    # titres anormalement longs (plus que MyMemory n'en accepte) : on ne les traduira pas
    cx.execute("UPDATE articles SET titre_trad = '' WHERE titre_trad IS NULL AND length(CAST(titre AS BLOB)) > ?",
               (MAX_OCTETS,))
    lignes = cx.execute("SELECT id, titre, langue FROM fil WHERE titre_trad IS NULL ORDER BY ajout DESC LIMIT ?",
                        (limite,)).fetchall()
    fin, faits = time.monotonic() + DUREE_MAX, 0
    for a in lignes:
        if time.monotonic() > fin:
            break
        try:
            trad = traduire(a["titre"], a["langue"], AUTRE[a["langue"]])
        except QuotaAtteint as e:
            log.warning("%s : traduction reportée à la collecte suivante", e)
            break
        cx.execute("UPDATE articles SET titre_trad = ? WHERE id = ?", (trad, a["id"]))
        faits += 1
        if faits % 20 == 0:
            cx.commit()   # le site voit les traductions au fil de l'eau
    cx.commit()
    reste = cx.execute("SELECT COUNT(*) FROM fil WHERE titre_trad IS NULL").fetchone()[0]
    return faits, reste
