"""
MAP – Envoi d'e-mails (synthèse quotidienne, confirmation d'inscription, mot de passe oublié).

Sur Alwaysdata : SMTP_HOTE=smtp-NOM.alwaysdata.net, SMTP_PORT=465. Depuis un site ou une tâche
planifiée hébergés chez Alwaysdata, l'authentification n'est pas requise (SMTP_UTILISATEUR facultatif).
Sans SMTP_HOTE (développement sur un PC), les messages sont affichés dans la console au lieu d'être envoyés.

Variables : SMTP_HOTE, SMTP_PORT (465 : SSL ; 587 : STARTTLS), SMTP_UTILISATEUR, SMTP_MOT_DE_PASSE,
MAP_EXPEDITEUR (adresse d'envoi, par exemple une adresse créée dans Alwaysdata > E-mails > Adresses).
"""
import os
import smtplib
import ssl
from email.message import EmailMessage


def envoyer(destinataires, sujet: str, texte: str) -> int:
    """Envoie un message à chaque destinataire (un message par personne : personne ne voit les autres
    adresses). Renvoie le nombre de messages envoyés."""
    destinataires = list(destinataires)
    if not destinataires:
        return 0
    hote = os.environ.get("SMTP_HOTE")
    expediteur = os.environ.get("MAP_EXPEDITEUR") or os.environ.get("SMTP_UTILISATEUR") or "map@localhost"
    if not hote:   # développement : pas de serveur d'envoi, on montre le message
        for d in destinataires:
            print(f"--- e-mail (non envoyé : SMTP_HOTE absent) ---\nÀ : {d}\nObjet : {sujet}\n\n{texte}\n---")
        return 0
    port = int(os.environ.get("SMTP_PORT", "465"))
    contexte = ssl.create_default_context()
    smtp = smtplib.SMTP_SSL(hote, port, context=contexte, timeout=30) if port == 465 \
        else smtplib.SMTP(hote, port, timeout=30)
    with smtp:
        if port != 465:
            smtp.starttls(context=contexte)
        if os.environ.get("SMTP_UTILISATEUR"):
            smtp.login(os.environ["SMTP_UTILISATEUR"], os.environ.get("SMTP_MOT_DE_PASSE", ""))
        for d in destinataires:
            m = EmailMessage()
            m["From"], m["To"], m["Subject"] = f"MAP <{expediteur}>", d, sujet
            m.set_content(texte)
            smtp.send_message(m)
    return len(destinataires)
