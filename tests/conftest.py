import os

# Les tests ignorent le fichier .env du poste (clé Albert, envoi d’e-mails…)
os.environ["MAP_SANS_ENV"] = "1"


def connecter(client, chemin_base, email="admin@ecole.test", admin=False, mdp="mot-de-passe-de-test"):
    """Crée un compte confirmé dans la base de test et connecte le client (cookie de session)."""
    import sys
    from pathlib import Path
    racine = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(racine / "collecteur"))
    sys.path.insert(0, str(racine))
    import base
    from serveur import comptes
    cx = base.ouvrir(chemin_base)
    cx.execute("INSERT OR REPLACE INTO utilisateurs (email, mdp_hash, confirme, admin, cree) VALUES (?, ?, 1, ?, ?)",
               (email, comptes.hacher_mdp(mdp), int(admin), base.maintenant_utc().isoformat()))
    cx.commit()
    cx.close()
    r = client.post("/api/compte/connexion", json={"email": email, "mot_de_passe": mdp})
    assert r.status_code == 200, r.text
    return client
