"""Tests des comptes utilisateurs (serveur/comptes.py) et de l'envoi de la synthèse. Sans réseau."""
import re
import sys
from datetime import datetime, timezone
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
from serveur import comptes  # noqa: E402
from conftest import connecter  # noqa: E402

MDP = "un-mot-de-passe-solide"


@pytest.fixture
def boite(monkeypatch):
    """Remplace l'envoi d'e-mails : les messages sont gardés dans une liste."""
    envoyes = []

    def envoyer(destinataires, sujet, texte, html_=None, **_):
        envoyes.extend({"a": d, "sujet": sujet, "texte": texte, "html": html_} for d in destinataires)
        return len(list(destinataires))
    monkeypatch.setattr(courriel, "envoyer", envoyer)
    return envoyes


@pytest.fixture
def chemin(tmp_path, monkeypatch):
    c = tmp_path / "map.sqlite"
    base.ouvrir(c).close()
    monkeypatch.setattr(serveur, "BASE", c)
    monkeypatch.setenv("MAP_DOMAINES_AUTORISES", "ecole.test")
    monkeypatch.setenv("MAP_ADMIN_EMAIL", "chef@ailleurs.test")
    monkeypatch.setenv("MAP_URL", "https://map.exemple")
    comptes._echecs.clear()
    return c


def lien(message):
    return re.search(r"https://map\.exemple(\S+)", message["texte"]).group(1)


def test_mot_de_passe_hache():
    h = comptes.hacher_mdp(MDP)
    assert MDP not in h and comptes.verifier_mdp(MDP, h) and not comptes.verifier_mdp("autre-chose", h)


def test_inscription_confirmation_connexion(chemin, boite):
    c = TestClient(serveur.app)
    assert c.post("/api/compte/inscription", json={"email": "Eleve@Ecole.test", "mot_de_passe": MDP}).status_code == 200
    # pas encore confirmé : connexion refusée, un nouveau lien est envoyé
    assert c.post("/api/compte/connexion", json={"email": "eleve@ecole.test", "mot_de_passe": MDP}).status_code == 403
    assert len(boite) == 2 and boite[0]["a"] == "eleve@ecole.test"
    # le premier lien reste valable malgré le second envoi, et peut être ouvert plusieurs fois
    # (les messageries l'ouvrent souvent avant la personne) ; il n'ouvre pas de session
    for _ in range(2):
        r = c.get(lien(boite[0]), follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/connexion?confirme=1" and comptes.COOKIE not in r.cookies
    assert c.get("/api/compte").status_code == 401
    assert c.get("/api/compte/confirmer?jeton=faux", follow_redirects=False).headers["location"] == "/connexion?erreur=lien"
    actives = [m for m in boite if "activé" in m["sujet"]]
    assert len(actives) == 1 and actives[0]["a"] == "eleve@ecole.test"   # prévenu une fois, lien ouvert deux fois
    assert c.post("/api/compte/connexion", json={"email": "eleve@ecole.test", "mot_de_passe": MDP}).status_code == 200
    assert c.get("/api/compte").json() == {"email": "eleve@ecole.test", "admin": False, "recoit_synthese": False,
                                          "recoit_hebdo": False, "zones": [], "themes": [], "tuto_vu": False,
                                          "langue": None}


def test_adresses_refusees_et_autorisees_par_un_admin(chemin, boite):
    c = TestClient(serveur.app)
    assert c.post("/api/compte/inscription", json={"email": "x@gmail.com", "mot_de_passe": MDP}).status_code == 403
    assert c.post("/api/compte/inscription", json={"email": "eleve@ecole.test", "mot_de_passe": "court"}).status_code == 422
    admin = connecter(TestClient(serveur.app), chemin, "chef@ailleurs.test")   # admin par défaut, hors domaine
    assert admin.get("/api/compte").json()["admin"] is True
    assert admin.post("/api/admin/adresses", json={"email": "Prof@Gmail.com"}).status_code == 201
    assert c.post("/api/compte/inscription", json={"email": "prof@gmail.com", "mot_de_passe": MDP}).status_code == 200
    # retirer l'adresse coupe l'accès, même avec une session ouverte
    prof = connecter(TestClient(serveur.app), chemin, "prof@gmail.com")
    assert prof.get("/api/compte").status_code == 200
    assert admin.delete("/api/admin/adresses/prof@gmail.com").status_code == 204
    assert prof.get("/api/compte").status_code == 401


def test_nommer_un_administrateur(chemin, boite):
    admin = connecter(TestClient(serveur.app), chemin, "chef@ailleurs.test")
    eleve = connecter(TestClient(serveur.app), chemin, "eleve@ecole.test")
    assert eleve.get("/api/admin/utilisateurs").status_code == 403
    liste = admin.get("/api/admin/utilisateurs").json()
    ids = {u["email"]: u["id"] for u in liste["utilisateurs"]}
    assert all("mdp_hash" not in u for u in liste["utilisateurs"])
    assert admin.patch(f"/api/admin/utilisateurs/{ids['eleve@ecole.test']}", json={"admin": True}).status_code == 200
    assert eleve.get("/api/admin/utilisateurs").status_code == 200
    # l'admin par défaut ne peut être ni rétrogradé ni supprimé
    assert eleve.patch(f"/api/admin/utilisateurs/{ids['chef@ailleurs.test']}", json={"admin": False}).status_code == 422
    assert eleve.delete(f"/api/admin/utilisateurs/{ids['chef@ailleurs.test']}").status_code == 422


def test_mot_de_passe_oublie(chemin, boite):
    connecter(TestClient(serveur.app), chemin, "eleve@ecole.test")
    c = TestClient(serveur.app)
    assert c.post("/api/compte/oubli", json={"email": "inconnu@ecole.test"}).status_code == 200 and not boite
    c.post("/api/compte/oubli", json={"email": "eleve@ecole.test"})
    jeton = lien(boite[-1]).split("jeton=")[1]
    assert c.post("/api/compte/reinitialiser", json={"jeton": jeton, "mot_de_passe": "nouveau-mot-de-passe"}).status_code == 200
    assert c.post("/api/compte/reinitialiser", json={"jeton": jeton, "mot_de_passe": "encore-un-autre"}).status_code == 400
    assert c.post("/api/compte/connexion", json={"email": "eleve@ecole.test", "mot_de_passe": "nouveau-mot-de-passe"}).status_code == 200


def test_trop_d_essais(chemin, boite):
    connecter(TestClient(serveur.app), chemin, "eleve@ecole.test")
    c = TestClient(serveur.app)
    codes = [c.post("/api/compte/connexion", json={"email": "eleve@ecole.test", "mot_de_passe": "faux-faux-faux"}).status_code
             for _ in range(9)]
    assert codes[:8] == [401] * 8 and codes[8] == 429


def test_visites_et_preferences(chemin, boite):
    admin = connecter(TestClient(serveur.app), chemin, "chef@ailleurs.test")
    assert admin.patch("/api/compte", json={"recoit_synthese": True}).json()["recoit_synthese"] is True
    admin.get("/api/compte")   # moins de 30 min après la connexion : pas de nouvelle visite
    visites = admin.get("/api/admin/visites", params={"jours": 7}).json()["visites"]
    assert len(visites) == 1


def test_synthese_envoyee_aux_abonnes(chemin, boite):
    cx = base.ouvrir(chemin)
    for email, abonne in (("a@ecole.test", 1), ("b@ecole.test", 0), ("c@ecole.test", 1)):
        cx.execute("INSERT INTO utilisateurs (email, mdp_hash, confirme, recoit_synthese, cree) VALUES (?, 'x', 1, ?, '')",
                   (email, abonne))
    cx.execute("INSERT INTO syntheses (jour, texte, modele, nb_articles, cree) VALUES ('2026-12-04', 'À retenir.', 'm', 12, '')")
    cx.commit()
    assert synthese.diffuser(cx, "2026-12-04") == 2
    assert {m["a"] for m in boite} == {"a@ecole.test", "c@ecole.test"}
    assert "04/12/2026" in boite[0]["sujet"] and "https://map.exemple" in boite[0]["texte"]
    cx.close()


def test_envoi_smtp_comme_petit_bout(monkeypatch):
    """STARTTLS sur le port 587, sans authentification, avec Message-ID ; une erreur SMTP ne remonte pas."""
    journal = []

    class FauxSMTP:
        def __init__(self, hote, port, timeout):
            journal.append(("connexion", hote, port))

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, context):
            journal.append(("starttls",))

        def login(self, *a):
            journal.append(("login",))

        def send_message(self, m, **k):
            journal.append(("envoi", m["To"], m["From"], m["Message-ID"]))

    monkeypatch.setattr(courriel.smtplib, "SMTP", FauxSMTP)
    for nom, valeur in {"SMTP_HOST": "smtp-map.alwaysdata.net", "SMTP_FROM": "MAP <ne-pas-repondre@map.alwaysdata.net>",
                        "SMTP_PORT": "", "SMTP_SECURITY": "", "SMTP_USER": ""}.items():
        monkeypatch.setenv(nom, valeur)
    assert courriel.envoyer(["a@ecole.test", "b@ecole.test"], "Sujet", "Texte") == 2
    assert journal[0] == ("connexion", "smtp-map.alwaysdata.net", 587) and journal[1] == ("starttls",)
    assert ("login",) not in journal
    envoi = journal[2]
    assert envoi[1] == "a@ecole.test" and envoi[2] == "MAP <ne-pas-repondre@map.alwaysdata.net>"
    assert envoi[3].endswith("@map.alwaysdata.net>")

    def panne(*a, **k):
        raise OSError("connexion refusée")
    monkeypatch.setattr(courriel.smtplib, "SMTP", panne)
    assert courriel.envoyer(["a@ecole.test"], "Sujet", "Texte") == 0   # noté dans les journaux, pas d'exception


def test_supprimer_mon_compte(chemin, boite):
    eleve = connecter(TestClient(serveur.app), chemin, "eleve@ecole.test")
    assert eleve.delete("/api/compte").json() == {"supprime": True}
    eleve.cookies.clear()
    assert eleve.post("/api/compte/connexion", json={"email": "eleve@ecole.test", "mot_de_passe": "mot-de-passe-de-test"}).status_code == 401
    chef = connecter(TestClient(serveur.app), chemin, "chef@ailleurs.test")
    assert chef.delete("/api/compte").status_code == 422   # l'administrateur par défaut reste


def test_page_mentions_publique(chemin, monkeypatch):
    client = TestClient(serveur.app)
    for nom in ("MAP_RESPONSABLE", "MAP_CONTACT", "MAP_ACCESSIBILITE", "MAP_ACCESSIBILITE_TAUX", "MAP_ACCESSIBILITE_AUDIT"):
        monkeypatch.delenv(nom, raising=False)
    vide = client.get("/mentions").text   # rien de renseigné : ni section, ni phrase vide
    assert "Responsable et contact" not in vide and "Responsable du traitement" not in vide
    assert "mailto:" not in vide and "administrateurs de MAP" in vide and "éditeur" not in vide.lower()
    assert "{{" not in vide and "<!--si" not in vide and "<!--sinon" not in vide
    monkeypatch.setenv("MAP_CONTACT", "map@ecole.test")
    contact = client.get("/mentions").text
    assert "Responsable et contact" in contact and "mailto:map@ecole.test" in contact
    assert "Responsable de la publication" not in contact and "<br>" not in contact.split("Responsable et contact")[1][:200]
    monkeypatch.setenv("MAP_RESPONSABLE", "Jean <Dupont>")
    complet = client.get("/mentions")
    assert complet.status_code == 200 and "Jean &lt;Dupont&gt;" in complet.text
    assert "alwaysdata" in complet.text and "<strong>non conforme</strong>" in complet.text   # sans audit
    assert "Accessibilité : non conforme" in client.get("/connexion").text


def test_declaration_accessibilite_apres_audit(chemin, monkeypatch):
    monkeypatch.setenv("MAP_ACCESSIBILITE", "Partiellement")
    monkeypatch.setenv("MAP_ACCESSIBILITE_TAUX", "87 %")
    monkeypatch.setenv("MAP_ACCESSIBILITE_AUDIT", "mars 2027, par la DSI")
    client = TestClient(serveur.app)
    page = client.get("/mentions").text
    assert "<strong>partiellement conforme</strong>" in page and "87 % des critères" in page
    assert "mars 2027, par la DSI" in page and "pas encore fait l'objet" not in page and "{{" not in page
    assert "Accessibilité : partiellement conforme" in page
    assert "Accessibilité : partiellement conforme" in connecter(client, chemin, "chef@ecole.test").get("/").text


def test_email_html_avec_logo_joint(monkeypatch):
    messages = []

    class FauxSMTP:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def starttls(self, context): pass
        def send_message(self, m, **k): messages.append(m)

    monkeypatch.setattr(courriel.smtplib, "SMTP", FauxSMTP)
    for nom, valeur in {"SMTP_HOST": "smtp.test", "SMTP_FROM": "MAP <map@test.fr>", "SMTP_USER": ""}.items():
        monkeypatch.setenv(nom, valeur)
    corps = courriel.synthese_html("Intro <b>.\n## Asie\n- [Conflits et défense] Manœuvres <script>.")
    assert "<script>" not in corps and "&lt;script&gt;" in corps and "CONFLITS" not in corps   # tout est échappé
    courriel.envoyer(["a@ecole.test"], "Sujet", "Texte brut", courriel.gabarit("Titre", corps, ("Voir", "https://map.test")))
    m = messages[0]
    assert m.is_multipart() and m.get_body(("plain",)).get_content().strip() == "Texte brut"
    html_ = m.get_body(("html",)).get_content()
    assert "cid:logo-eae" in html_ and "Manœuvres" in html_ and 'href="https://map.test"' in html_
    images = [p for p in m.walk() if p.get_content_type() == "image/png"]
    assert len(images) == 1 and images[0]["Content-ID"] == "<logo-eae>"


def test_tutoriel_premiere_connexion(chemin):
    client = connecter(TestClient(serveur.app), chemin, "eleve@ecole.test")
    assert client.get("/api/compte").json()["tuto_vu"] is False
    assert client.patch("/api/compte", json={"tuto_vu": True}).json()["tuto_vu"] is True
    assert client.get("/api/compte").json()["tuto_vu"] is True


def test_tutoriel_base_v8_migree(chemin):
    cx = base.ouvrir(chemin)
    cx.execute("ALTER TABLE utilisateurs DROP COLUMN tuto_vu")
    cx.execute("PRAGMA user_version = 8")
    cx.commit()
    cx.close()
    client = connecter(TestClient(serveur.app), chemin, "eleve@ecole.test")
    assert client.get("/api/compte").json()["tuto_vu"] is False


def test_admin_renvoie_les_liens(chemin, boite, monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "smtp.test")
    admin = connecter(TestClient(serveur.app), chemin, "chef@ecole.test", admin=True)
    TestClient(serveur.app).post("/api/compte/inscription", json={"email": "eleve@ecole.test", "mot_de_passe": "un-long-mot-de-passe"})
    uid = next(u["id"] for u in admin.get("/api/admin/utilisateurs").json()["utilisateurs"] if u["email"] == "eleve@ecole.test")
    boite.clear()
    r = admin.post(f"/api/admin/utilisateurs/{uid}/lien")
    assert r.status_code == 200 and boite[-1]["a"] == "eleve@ecole.test" and "Confirmez" in boite[-1]["sujet"]
    assert "/api/compte/confirmer?jeton=" in boite[-1]["texte"]
    cx = base.ouvrir(chemin)
    cx.execute("UPDATE utilisateurs SET confirme = 1 WHERE id = ?", (uid,))
    cx.commit()
    cx.close()
    assert admin.post(f"/api/admin/utilisateurs/{uid}/lien").status_code == 200
    assert "mot de passe" in boite[-1]["sujet"] and "/connexion?jeton=" in boite[-1]["texte"]
    assert connecter(TestClient(serveur.app), chemin, "autre@ecole.test").post(f"/api/admin/utilisateurs/{uid}/lien").status_code == 403
    monkeypatch.setattr(courriel, "envoyer", lambda *a, **k: 0)
    assert admin.post(f"/api/admin/utilisateurs/{uid}/lien").status_code == 502



def test_admin_active_un_compte(chemin, boite):
    admin = connecter(TestClient(serveur.app), chemin, "chef@ecole.test", admin=True)
    eleve = TestClient(serveur.app)
    eleve.post("/api/compte/inscription", json={"email": "eleve@ecole.test", "mot_de_passe": "un-long-mot-de-passe"})
    assert eleve.post("/api/compte/connexion", json={"email": "eleve@ecole.test", "mot_de_passe": "un-long-mot-de-passe"}).status_code != 200
    uid = next(u["id"] for u in admin.get("/api/admin/utilisateurs").json()["utilisateurs"] if u["email"] == "eleve@ecole.test")
    assert eleve.post(f"/api/admin/utilisateurs/{uid}/confirmer").status_code in (401, 403)
    assert admin.post(f"/api/admin/utilisateurs/{uid}/confirmer").status_code == 200
    assert boite[-1]["sujet"] == "MAP – Votre compte est activé" and boite[-1]["a"] == "eleve@ecole.test"
    assert eleve.post("/api/compte/connexion", json={"email": "eleve@ecole.test", "mot_de_passe": "un-long-mot-de-passe"}).status_code == 200
    jeton = lien(boite[0]).split("jeton=")[1]   # l'ancien lien d'activation ne sert plus
    r = TestClient(serveur.app).get(f"/api/compte/confirmer?jeton={jeton}", follow_redirects=False)
    assert "erreur=lien" in r.headers["location"]


def test_journal_des_envois(chemin, monkeypatch):
    class FauxSMTP:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def starttls(self, **k): pass
        def send_message(self, m, **k):
            if m["To"] == "refus@ecole.test":   # antispam ou adresse refusée : les suivants partent quand même
                raise courriel.smtplib.SMTPDataError(550, b"Message refuse : spam")

    monkeypatch.setattr(courriel.smtplib, "SMTP", FauxSMTP)
    monkeypatch.setenv("SMTP_HOST", "smtp.test")
    monkeypatch.setenv("SMTP_FROM", "map@map.test")
    dest = ["a@ecole.test", "refus@ecole.test", "b@ecole.test"]
    assert courriel.envoyer(dest, "Sujet", "Texte", journal=chemin, type_="synthese") == 2

    def panne(*a, **k):
        raise OSError("connexion refusée")
    monkeypatch.setattr(courriel.smtplib, "SMTP", panne)
    assert courriel.envoyer(["c@ecole.test"], "Sujet", "Texte", journal=chemin, type_="activation") == 0
    cx = base.ouvrir(chemin)
    lignes = {r["email"]: (r["type"], r["statut"], r["erreur"]) for r in cx.execute("SELECT * FROM envois")}
    cx.close()
    assert lignes["a@ecole.test"] == ("synthese", "envoye", None) and lignes["b@ecole.test"][1] == "envoye"
    assert lignes["refus@ecole.test"] == ("synthese", "echec", "550 Message refuse : spam")
    assert lignes["c@ecole.test"][:2] == ("activation", "echec") and "connexion refusée" in lignes["c@ecole.test"][2]



def test_admin_journal_des_envois(chemin, boite):
    cx = base.ouvrir(chemin)
    base.noter_envoi(cx, "a@ecole.test", "synthese", "MAP – Synthèse", "envoye")
    base.noter_envoi(cx, "b@ecole.test", "synthese", "MAP – Synthèse", "filtre", "Rien sur ses zones et thèmes")
    base.noter_envoi(cx, "c@ecole.test", "activation", "MAP – Confirmez", "echec", "550 refusé")
    cx.close()
    admin = connecter(TestClient(serveur.app), chemin, "chef@ecole.test", admin=True)
    d = admin.get("/api/admin/envois").json()
    assert d["compteurs"] == {"envoye": 1, "filtre": 1, "echec": 1} and len(d["envois"]) == 3
    assert [e["email"] for e in admin.get("/api/admin/envois", params={"statut": "echec"}).json()["envois"]] == ["c@ecole.test"]
    assert [e["email"] for e in admin.get("/api/admin/envois", params={"email": "B@"}).json()["envois"]] == ["b@ecole.test"]
    assert connecter(TestClient(serveur.app), chemin, "eleve@ecole.test").get("/api/admin/envois").status_code == 403



def test_copie_cachee_un_seul_message(monkeypatch):
    envois = []

    class FauxSMTP:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def starttls(self, **k): pass
        def send_message(self, m, to_addrs=None):
            envois.append((m, to_addrs))
            return {"refus@ecole.test": (550, b"Unknown user")}   # une adresse refusée, les autres partent

    monkeypatch.setattr(courriel.smtplib, "SMTP", FauxSMTP)
    monkeypatch.setenv("SMTP_HOST", "smtp.test")
    monkeypatch.setenv("SMTP_FROM", "MAP <map@map.test>")
    dest = ["a@ecole.test", "b@ecole.test", "refus@ecole.test"]
    assert courriel.envoyer(dest, "Synthèse", "Texte", copie_cachee=True) == 2
    m, a = envois[0]
    assert len(envois) == 1 and a == dest
    assert m["To"] == "MAP <map@map.test>" and m["Bcc"] is None and "a@ecole.test" not in m.as_string()
    envois.clear()
    assert courriel.envoyer(dest[:2], "Lien", "Texte") == 2 and [e[1] for e in envois] == [["a@ecole.test"], ["b@ecole.test"]]


def test_adresse_tiret_typographique_et_non_ascii():
    import pytest
    from fastapi import HTTPException
    from serveur.comptes import normaliser_email
    assert normaliser_email(" Enzo.Dridi—Gourichon@ecole-air.fr ") == "enzo.dridi--gourichon@ecole-air.fr"
    assert normaliser_email("jean–marc@ecole-air.fr") == "jean-marc@ecole-air.fr"
    with pytest.raises(HTTPException):
        normaliser_email("élodie@ecole-air.fr")


def test_quota_envois_sur_24_heures(chemin, monkeypatch):
    class FauxSMTP:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def starttls(self, **k): pass
        def send_message(self, m, to_addrs=None, **k):
            return {"refus@ecole.test": (550, b"Unknown user")}

    monkeypatch.setattr(courriel.smtplib, "SMTP", FauxSMTP)
    monkeypatch.setenv("SMTP_HOST", "smtp.test")
    monkeypatch.setenv("SMTP_FROM", "map@map.test")
    monkeypatch.setenv("SMTP_LIMITE", "300")
    cx = base.ouvrir(chemin)
    cx.execute("INSERT INTO quota_envois VALUES (?)", ((base.maintenant_utc() - base.timedelta(hours=25)).isoformat(),))
    cx.commit()
    cx.close()
    # copie cachée : un seul message, mais chaque destinataire accepté compte ; l'adresse refusée non
    courriel.envoyer(["a@ecole.test", "b@ecole.test", "refus@ecole.test"], "S", "T", journal=chemin, copie_cachee=True)
    admin = connecter(TestClient(serveur.app), chemin, "chef@ecole.test", admin=True)
    d = admin.get("/api/admin/quota").json()
    assert d["limite"] == 300 and d["total"] == 2 and len(d["envois"]) == 1   # l'envoi d'il y a 25 h est effacé
    assert connecter(TestClient(serveur.app), chemin, "eleve@ecole.test").get("/api/admin/quota").status_code == 403
