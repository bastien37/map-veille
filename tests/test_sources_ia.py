"""Sources proposées chaque semaine par Albert (collecteur/sources_ia.py). Sans réseau."""
import sys
from datetime import timedelta
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "collecteur"))
import base  # noqa: E402
import collect  # noqa: E402
import sources_ia  # noqa: E402
import synthese  # noqa: E402

REPONSE = """Voici mes propositions :
```json
[{"nom": "Inventé", "url": "https://faux.test/rss", "langue": "en", "zone": "afr"},
 {"nom": "Maigre", "url": "https://maigre.test/rss", "langue": "en", "zone": "asi"},
 {"nom": "Africa News", "url": "https://bon.test/rss", "langue": "en", "zone": "afr"},
 {"nom": "Le Monde", "url": "https://www.lemonde.fr/international/rss_full.xml", "langue": "fr", "zone": "eur"}]
```"""


def test_propositions_testees_ajoutees_desactivees_une_fois_par_semaine(tmp_path, monkeypatch):
    cx = base.ouvrir(tmp_path / "map.sqlite")
    maintenant = base.maintenant_utc()
    m = maintenant.isoformat()
    for i, zone in enumerate(["eur"] * 5 + ["rus"] * 4 + ["mena"] * 4 + ["ame"] * 3 + ["asi"]):   # afr : rien
        cx.execute("INSERT INTO articles (lien, titre, titre_norm, source, date_pub, zone, theme, ajout, maj) "
                   "VALUES (?, ?, ?, 'S', ?, ?, 'def', ?, ?)", (f"https://x.test/{i}", f"t{i}", f"t{i}", m, zone, m, m))
    cx.commit()
    demandes = []

    def discuter(cle, donnees, duree_max=480):
        demandes.append(donnees["messages"][0]["content"])
        return REPONSE

    def collecter(s, hors_ligne, ref):
        if "faux" in s["url"]:
            raise OSError("Name or service not known")
        n = 2 if "maigre" in s["url"] else 8
        return [{"titre": f"Sudan army news {i}", "lien": f"{s['url']}/{i}", "date": maintenant - timedelta(hours=i),
                 "resume": "", "zone": "afr", "theme": "def", "indice_theme": None, "source": s["nom"]} for i in range(n)]
    monkeypatch.setattr(synthese, "discuter", discuter)
    monkeypatch.setattr(synthese, "choisir_modele", lambda cle: "m")
    monkeypatch.setattr(collect, "collecter_source", collecter)

    assert sources_ia.proposer(cx, maintenant, cle="x") == ["Africa News"]
    s = next(s for s in base.lister_sources(cx) if s["nom"] == "Africa News")
    assert not s["actif"] and s["langue"] == "en" and "8 articles" in s["notes"] and "Afrique subsaharienne" in s["notes"]
    statuts = dict(cx.execute("SELECT nom, statut FROM propositions_sources").fetchall())
    assert statuts == {"Inventé": "rejetee", "Maigre": "rejetee", "Africa News": "ajoutee"}   # Le Monde : déjà connue
    assert "Le Monde" in demandes[0]
    assert "Afrique subsaharienne (afr), Asie et Indo-Pacifique (asi), Amériques (ame)" in demandes[0]   # les moins couvertes

    assert sources_ia.proposer(cx, maintenant + timedelta(days=3), cle="x") is None   # une fois par semaine
    base.supprimer_source(cx, s["id"])   # refusée par l'admin : jamais reproposée
    assert sources_ia.proposer(cx, maintenant + timedelta(days=8), cle="x") == []
    assert "https://bon.test/rss" in demandes[-1] and len(demandes) == 2
    cx.close()


def test_reponse_inexploitable():
    assert sources_ia.lire_propositions("Je ne sais pas.") == []
    assert sources_ia.lire_propositions('[{"nom": "X", "url": "ftp://x"}]') == []
