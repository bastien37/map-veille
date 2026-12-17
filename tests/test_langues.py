"""Site en français ou en anglais : API, recherche, synthèse et e-mails dans la langue choisie. Sans réseau."""
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "collecteur"))
sys.path.insert(0, str(RACINE))
import base  # noqa: E402
import courriel  # noqa: E402
import synthese  # noqa: E402
from serveur import app as serveur  # noqa: E402
from conftest import connecter  # noqa: E402


@pytest.fixture
def chemin(tmp_path, monkeypatch):
    c = tmp_path / "map.sqlite"
    cx = base.ouvrir(c)
    m = base.maintenant_utc().isoformat()
    for i, (titre, langue, trad) in enumerate([("War in Sudan", "en", "Guerre au Soudan"),
                                               ("Sommet à Bruxelles", "fr", "Summit in Brussels"),
                                               ("Pas encore traduit", "fr", None)]):
        cx.execute("INSERT INTO articles (lien, titre, titre_norm, source, date_pub, zone, theme, ajout, maj, langue, "
                   "titre_trad) VALUES (?, ?, ?, 'S', ?, 'afr', 'def', ?, ?, ?, ?)",
                   (f"https://x.test/{i}", titre, titre.lower(), m, m, m, langue, trad))
    cx.execute("INSERT INTO syntheses (jour, texte, texte_en, modele, nb_articles, cree) VALUES "
               "('2026-12-17', 'Résumé.\n## Afrique subsaharienne\n- [Conflits et défense] Soudan.', "
               "'Summary.\n## Sub-Saharan Africa\n- [Conflicts and defence] Sudan.', 'm', 3, '')")
    cx.commit()
    cx.close()
    monkeypatch.setattr(serveur, "BASE", c)
    monkeypatch.setenv("MAP_DOMAINES_AUTORISES", "ecole.test")
    return c


def test_api_dans_les_deux_langues(chemin):
    client = connecter(TestClient(serveur.app), chemin, "lecteur@ecole.test")
    fr = {a["lien"][-1]: a for a in client.get("/api/articles").json()["articles"]}
    en = {a["lien"][-1]: a for a in client.get("/api/articles", params={"langue": "en"}).json()["articles"]}
    assert fr["0"]["titre"] == "Guerre au Soudan" and fr["0"]["langue"] == "en" and fr["0"]["langue_titre"] == "fr"
    assert en["0"]["titre"] == "War in Sudan" and en["0"]["langue_titre"] == "en"
    assert en["1"]["titre"] == "Summit in Brussels" and en["1"]["langue"] == "fr"
    assert en["2"]["titre"] == "Pas encore traduit" and en["2"]["langue_titre"] == "fr"   # en attente de traduction
    assert en["2"]["traduction_a_venir"] and not en["1"]["traduction_a_venir"] and not fr["1"]["traduction_a_venir"]
    # la recherche trouve un article par son titre d'origine comme par sa traduction
    assert client.get("/api/articles", params={"q": "soudan"}).json()["total"] == 1
    assert client.get("/api/articles", params={"q": "brussels"}).json()["total"] == 1
    assert client.get("/api/referentiel", params={"langue": "en"}).json()["zones"][0]["nom"] == "Europe"
    assert client.get("/api/referentiel", params={"langue": "en"}).json()["themes"][0]["nom"] == "Conflicts and defence"
    s = client.get("/api/resume", params={"langue": "en"}).json()["synthese"]
    assert s["texte"].startswith("Summary") and s["langue"] == "en" and "texte_en" not in s
    assert client.get("/api/resume").json()["synthese"]["texte"].startswith("Résumé")
    assert client.get("/api/articles", params={"langue": "de"}).status_code == 422
    assert client.patch("/api/compte", json={"langue": "en"}).json()["langue"] == "en"


def test_emails_dans_la_langue_de_chacun(chemin, monkeypatch):
    envoyes = []
    monkeypatch.setattr(courriel, "envoyer", lambda d, s, t, h=None, **_: envoyes.append((d[0], s, t, h)) or 1)
    cx = base.ouvrir(chemin)
    for email, langue in (("fr@ecole.test", None), ("en@ecole.test", "en")):
        cx.execute("INSERT INTO utilisateurs (email, mdp_hash, confirme, recoit_synthese, cree, langue) "
                   "VALUES (?, 'x', 1, 1, '', ?)", (email, langue))
    cx.execute("INSERT INTO utilisateurs (email, mdp_hash, confirme, recoit_synthese, zones, cree, langue) "
               "VALUES ('en-asie@ecole.test', 'x', 1, 1, 'asi', '', 'en')")
    cx.commit()
    assert synthese.diffuser(cx, "2026-12-17") == 2
    par_qui = {d: (s, t, h) for d, s, t, h in envoyes}
    assert par_qui["fr@ecole.test"][0].startswith("MAP – Synthèse") and "Soudan" in par_qui["fr@ecole.test"][1]
    s, t, h = par_qui["en@ecole.test"]
    assert s.startswith("MAP – News summary") and "Sudan" in t and "My account" in t and 'lang="en"' in h
    assert "en-asie@ecole.test" not in par_qui   # filtre en anglais : rien sur l'Asie
    cx.close()
    # e-mail d'activation dans la langue de la page d'inscription
    envoyes.clear()
    TestClient(serveur.app).post("/api/compte/inscription",
                                 json={"email": "new@ecole.test", "mot_de_passe": "un-long-mot-de-passe", "langue": "en"})
    assert envoyes[-1][1] == "MAP – Confirm your email address" and "valid for 24 hours" in envoyes[-1][2]
