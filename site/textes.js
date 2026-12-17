// MAP – textes de l'interface en anglais (pages d'accueil et de connexion).
// Le français est écrit directement dans les pages HTML ; ce fichier donne la traduction anglaise de chaque
// texte, la clé étant le texte français exact. Pour corriger une traduction : modifier la valeur ci-dessous.
// Langue retenue : choix enregistré dans le compte (repris dans le navigateur), sinon langue du navigateur.
"use strict";
const LANGUES = {fr: "Français", en: "English"};
// choix fait à l'instant avec le sélecteur de langue (lien « ?langue=en ») : il prime sur celui du compte
const LANGUE_CHOISIE = new URLSearchParams(location.search).get("langue") in LANGUES;
const LANGUE = (() => {
  const demandee = new URLSearchParams(location.search).get("langue");
  try { if (demandee in LANGUES) localStorage.setItem("map_langue", demandee); } catch {}
  if (demandee in LANGUES) return demandee;
  try { const l = localStorage.getItem("map_langue"); if (l in LANGUES) return l; } catch {}
  return (navigator.language || "fr").toLowerCase().startsWith("fr") ? "fr" : "en";
})();
const LOCALE = LANGUE === "en" ? "en-GB" : "fr-FR";

// Textes simples : {nom} est remplacé par une valeur (voir T()).
const EN = {
  // en-tête, pied de page, réglages d'affichage (communs aux deux pages)
  "Contenu": "Content", "Fil d'actualité": "News feed", "Pied de page": "Footer", "Accès rapide": "Quick access",
  "Menu": "Menu", "Fermer": "Close", "Paramètres d'affichage": "Display settings", "Administration": "Administration",
  "Aide": "Help", "Mon compte": "My account", "École de l'air et de l'espace": "French Air and Space Academy",
  "Accueil – MAP": "Home – MAP", "Retour à l'accueil – MAP": "Back to home – MAP",
  "Sources :": "Sources:", "Documentation de l'API": "API documentation",
  "Mentions légales et données personnelles": "Legal notice and personal data (in French)",
  "Accessibilité : non conforme": "Accessibility: not compliant",
  "Accessibilité : partiellement conforme": "Accessibility: partially compliant",
  "Accessibilité : totalement conforme": "Accessibility: fully compliant",
  "Projet pluridisciplinaire – École de l'air et de l'espace. Synthèses rédigées avec Albert, l'IA de l'État.":
    "Multidisciplinary project – French Air and Space Academy. Summaries written with Albert, the French government's AI.",
  "Choisissez un thème pour personnaliser l'apparence du site.": "Choose a theme to customise the look of the site.",
  "Thème clair": "Light theme", "Thème sombre": "Dark theme", "Système": "System",
  "Utilise les paramètres système": "Uses your system settings",
  "Sélectionner une langue": "Select a language",
  // accueil
  "Veille de l'actualité internationale": "International news watch", "Dernière collecte :": "Last update:",
  "Filtrer les informations": "Filter the news", "Rechercher dans les titres": "Search the headlines",
  "Rechercher": "Search", "Ex. : Taïwan, OTAN…": "E.g. Taiwan, NATO…", "Période": "Period",
  "7 jours": "7 days", "30 jours": "30 days", "Zone géographique": "Region",
  "Ou cliquez une ou plusieurs zones sur la carte": "Or click one or more regions on the map",
  "Toutes les zones": "All regions", "Thème": "Topic", "Réinitialiser les filtres": "Reset filters",
  "Carte": "Map", "Afficher la carte par": "Show the map by", "Zones": "Regions", "Pays": "Countries",
  "Agrandir la carte": "Enlarge the map", "Pays les plus cités": "Most mentioned countries",
  "Tous les pays cités": "All mentioned countries", "Nombre d'informations :": "Number of articles:",
  "peu → beaucoup": "few → many", "Actualité": "News", "Synthèse": "Summary",
  "Texte rédigé automatiquement à partir des seuls titres : il peut contenir des erreurs, vérifiez dans les articles.":
    "Text written automatically from the headlines only: it may contain errors, check the articles.",
  "Carte du monde par zones : activez une ou plusieurs zones pour filtrer le fil":
    "World map by region: select one or more regions to filter the feed",
  "Carte du monde par pays : activez un ou plusieurs pays pour filtrer le fil":
    "World map by country: select one or more countries to filter the feed",
  "Connecté en tant que": "Signed in as", "Synthèses par e-mail": "Summaries by email",
  "Synthèse quotidienne": "Daily summary",
  "Après chaque collecte, quand de nouveaux articles ont été résumés par Albert.":
    "After each update, when new articles have been summarised by Albert.",
  "Synthèse de la semaine": "Weekly summary", "Le lundi, pour la semaine écoulée.": "On Mondays, for the past week.",
  "Zones qui vous intéressent": "Regions you are interested in",
  "Aucune case cochée : toutes les zones.": "Nothing ticked: all regions.",
  "Thèmes qui vous intéressent": "Topics you are interested in",
  "Aucune case cochée : tous les thèmes.": "Nothing ticked: all topics.",
  "Se déconnecter": "Sign out", "Supprimer mon compte": "Delete my account",
  "Découvrir MAP": "Discover MAP", "Bienvenue sur MAP": "Welcome to MAP", "La carte": "The map",
  "Les filtres": "Filters", "Le fil et la synthèse": "Feed and summary", "Suivant": "Next", "Précédent": "Previous",
  "Terminer": "Finish", "Étape {i} sur {n}": "Step {i} of {n}", "Étape suivante :": "Next step:",
  "Carte des zones": "Map of regions", "Dézoomer": "Zoom out", "Zoomer": "Zoom in",
  "Faites glisser pour vous déplacer, touchez une zone pour filtrer le fil.":
    "Drag to move around, tap a region to filter the feed.",
  // textes affichés par le script de l'accueil
  "Chargement des actualités…": "Loading the news…", "Chargement…": "Loading…", "Connexion requise": "Sign-in required",
  "● nouvelles (moins de {h} h)": "● new (less than {h} h old)",
  "{nom} : {n}, dont {nw}": "{nom}: {n}, including {nw}", "{nom} : {n}": "{nom}: {n}",
  "Tous les pays cités, par ordre alphabétique ({n})": "All mentioned countries, in alphabetical order ({n})",
  "Pays connu pour {part} % des informations (indiqué par GDACS, ReliefWeb ou Albert).":
    "Country known for {part}% of articles (given by GDACS, ReliefWeb or Albert).",
  "{n} zones sélectionnées": "{n} regions selected", "aucune collecte": "no update yet", "aucune": "none",
  "Nouveau": "New", "nouvelle fenêtre": "new window", "Afficher {k} de plus ({reste} restantes)": "Show {k} more ({reste} left)",
  "Traduit de l'anglais": "Translated from English", "Traduit du français": "Translated from French",
  "En anglais (traduction à venir)": "In English (translation coming)",
  "En français (traduction à venir)": "In French (translation coming)",
  "En anglais": "In English", "En français": "In French",
  "Aucune information pour ce filtre{q} sur {periode}.": "No article for this filter{q} over {periode}.",
  " contenant « {q} »": " containing “{q}”", "les dernières 24 h": "the last 24 hours",
  "les {j} derniers jours": "the last {j} days",
  "Le serveur MAP ne répond pas ({m}).": "The MAP server is not responding ({m}).",
  "Filtrée : {f}": "Filtered: {f}", "Rien sur {f} dans cette synthèse.": "Nothing on {f} in this summary.",
  "{n} nouveaux articles résumés par {modele}, le {date}.": "{n} new articles summarised by {modele} on {date}.",
  "{n} articles de la semaine résumés par {modele}, le {date}.": "{n} articles of the week summarised by {modele} on {date}.",
  "Cette synthèse n'est pas encore traduite : elle s'affiche en français.":
    "This summary is not translated yet: it is shown in French.",
  "Semaine du {a} au {b}": "Week of {a} to {b}", "Synthèses du jour": "Daily summaries",
  "Synthèses de la semaine": "Weekly summaries",
  "la synthèse quotidienne et la synthèse de la semaine": "the daily and the weekly summary",
  "la synthèse quotidienne": "the daily summary", "la synthèse de la semaine": "the weekly summary",
  "Enregistré : vous recevrez {quoi}{limite}.": "Saved: you will receive {quoi}{limite}.",
  ", limitée à vos zones et thèmes": ", limited to your regions and topics",
  "Enregistré : vous ne recevez aucune synthèse par e-mail.": "Saved: you receive no summary by email.",
  "Échec de l'enregistrement, réessayez.": "Saving failed, please try again.",
  "Supprimer votre compte ? Votre adresse, vos choix d'e-mails et vos statistiques de visite seront effacés. Cette action est définitive.":
    "Delete your account? Your address, email choices and visit statistics will be erased. This cannot be undone.",
  "Suppression impossible.": "The account could not be deleted.",
  // connexion
  "Connexion – MAP": "Sign in – MAP", "Connexion à MAP": "Sign in to MAP",
  "Outil de veille réservé aux adresses de l'École et aux adresses autorisées par un administrateur.":
    "News watch tool restricted to School addresses and addresses authorised by an administrator.",
  "Adresse e-mail": "Email address", "Mot de passe": "Password", "Se connecter": "Sign in",
  "Mot de passe oublié": "Forgotten password", "Pas encore de compte ?": "No account yet?",
  "Créer un compte": "Create an account",
  "Adresse de l'École ou adresse autorisée par un administrateur.": "School address or address authorised by an administrator.",
  "10 caractères minimum.": "At least 10 characters.", "Créer mon compte": "Create my account",
  "J'ai déjà un compte": "I already have an account", "Adresse e-mail du compte": "Account email address",
  "Recevoir un lien": "Send me a link", "Retour à la connexion": "Back to sign-in",
  "Choisir un nouveau mot de passe": "Choose a new password", "Nouveau mot de passe": "New password",
  "Enregistrer et me connecter": "Save and sign in", "Vérifiez les champs saisis.": "Please check the fields.",
  "Erreur {n}": "Error {n}",
  "Un e-mail de confirmation a été envoyé à {email}. Ouvrez le lien qu'il contient pour activer votre compte.":
    "A confirmation email has been sent to {email}. Open the link it contains to activate your account.",
  "Si un compte existe pour {email}, un e-mail avec un lien vient de lui être envoyé.":
    "If an account exists for {email}, an email with a link has just been sent to it.",
  "Ce lien a expiré. Connectez-vous : si votre compte n'est pas encore activé, un nouveau lien vous sera envoyé.":
    "This link has expired. Sign in: if your account is not activated yet, a new link will be sent to you.",
  "Votre adresse est confirmée : connectez-vous avec votre mot de passe.":
    "Your address is confirmed: sign in with your password.",
  // messages du serveur affichés tels quels
  "Adresse e-mail invalide.": "Invalid email address.",
  "Le mot de passe doit faire au moins 10 caractères.": "The password must be at least 10 characters long.",
  "Trop d'essais. Réessayez dans 15 minutes ou utilisez « Mot de passe oublié ».":
    "Too many attempts. Try again in 15 minutes or use “Forgotten password”.",
  "Adresse ou mot de passe incorrect.": "Incorrect email address or password.",
  "Cette adresse n'a plus accès à MAP. Contactez un administrateur.":
    "This address no longer has access to MAP. Contact an administrator.",
  "Adresse pas encore confirmée : un nouvel e-mail de confirmation vient d'être envoyé.":
    "Address not confirmed yet: a new confirmation email has just been sent.",
  "Lien expiré ou déjà utilisé : demandez-en un nouveau.": "Link expired or already used: ask for a new one.",
};
// Textes avec mise en forme (balises), remplacés en bloc : élément marqué data-t="clé"
const EN_HTML = {
  "tuto-1a": "MAP gathers international news every day from reliable sources (French and foreign press, UN agencies, disaster alerts) and sorts it by region and topic.",
  "tuto-1b": "This tutorial shows the essentials in a few steps. You can open it again at any time with the <strong>Help</strong> button at the top of the page.",
  "tuto-2a": "The map shows how many articles concern each region; the dot shows the <strong>new</strong> ones (less than 24 hours old).",
  "tuto-2b": "Click one or more regions to filter the feed; a second click removes a region.",
  "tuto-2c": "“Countries” shows the map country by country, with the list of the most mentioned countries below it.",
  "tuto-2d": "On a phone, “Enlarge the map” opens it full screen so you can zoom in.",
  "tuto-3a": "<strong>Topics</strong> (defence, diplomacy, economy…) add up: tick several.",
  "tuto-3b": "<strong>Search</strong> finds a word in the headlines.",
  "tuto-3c": "The <strong>period</strong> limits the feed to the last few days.",
  "tuto-3d": "“Reset” clears all filters at once.",
  "tuto-4a": "The <strong>News feed</strong> tab lists the articles, newest first; each headline opens the article on its source's website. Headlines are shown in your language; the original language is written under translated ones.",
  "tuto-4b": "The <strong>Summary</strong> tab shows the daily or weekly summary written by Albert, the French government's AI, filtered by the chosen regions and topics. It is an automatic summary: check the articles before quoting it.",
  "tuto-5a": "In <strong>My account</strong>, you can receive the summary by email after each update or every week, limited to the regions and topics you are interested in.",
  "tuto-5b": "<strong>Display settings</strong>, at the top of the page, lets you switch to the dark theme. The <strong>language</strong> selector switches between French and English.",
  "sans-resume": "No summary yet: Albert writes one after each update, if the <code>ALBERT_API_KEY</code> key is set on the server.",
  "pied-sources": "Sources: <span id=\"srcs\">…</span>. Only the headline, source, date and link of each article are used; the full article opens on the media's website.",
  "inscription-note": "A confirmation email will be sent to you: your account will be active once you have opened the link. Your address is only used to sign you in and send you the summaries you ask for: <a href=\"mentions#donnees\">personal data</a> (in French).",
};
// Messages du serveur qui contiennent une valeur (début du texte français → traduction)
const EN_DEBUTS = [
  ["Adresse non autorisée.", "Address not allowed: MAP is restricted to School addresses and addresses authorised by an administrator."],
];
// Pluriels : [français singulier, pluriel, anglais singulier, pluriel]
const MOTS = {information: ["information", "informations", "article", "articles"],
              nouvelle: ["nouvelle", "nouvelles", "new", "new"]};

/** Texte dans la langue de la page ; {nom} remplacé par v.nom. */
function T(fr, v = {}) {
  let s = fr;
  if (LANGUE === "en") s = EN[fr] ?? (EN_DEBUTS.find(([d]) => fr.startsWith(d)) || [])[1] ?? fr;
  return s.replace(/\{(\w+)\}/g, (m, k) => (k in v ? v[k] : m));
}
/** Mot accordé : mot(3, "information") → « informations » ou « articles ». */
function mot(n, cle) { const m = MOTS[cle]; return m[(LANGUE === "en" ? 2 : 0) + (n > 1 ? 1 : 0)]; }
function nb(n, cle) { return `${n} ${mot(n, cle)}`; }

/** Traduit la page (textes, attributs, blocs data-t) et prépare le sélecteur de langue. */
function traduirePage() {
  const sel = document.querySelector(".fr-translate");
  if (sel) {
    sel.querySelector(".fr-translate__btn").innerHTML = `${LANGUE.toUpperCase()}<span class="fr-hidden-lg">&nbsp;- ${LANGUES[LANGUE]}</span>`;
    sel.querySelectorAll("[hreflang]").forEach(a => {
      if (a.hreflang === LANGUE) a.setAttribute("aria-current", "true"); else a.removeAttribute("aria-current");
      const url = new URL(location.href);   // garde les autres paramètres (lien de mot de passe…)
      url.searchParams.set("langue", a.hreflang);
      a.href = url.pathname + url.search;
    });
  }
  if (LANGUE === "fr") return;
  document.documentElement.lang = "en";
  document.title = T(document.title);
  document.querySelectorAll("[data-t]").forEach(e => { if (EN_HTML[e.dataset.t]) e.innerHTML = EN_HTML[e.dataset.t]; });
  const marche = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, {acceptNode: n =>
    n.parentElement.closest("script,style,[lang]:not(html),[data-t]") ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT});
  for (let n; (n = marche.nextNode());) {
    const t = n.nodeValue.replace(/\s+/g, " ").trim();
    if (t && EN[t]) n.nodeValue = n.nodeValue.replace(/\S[\s\S]*\S|\S/, EN[t]);
  }
  for (const a of ["aria-label", "title", "placeholder", "alt", "data-titre"])
    document.querySelectorAll(`[${a}]`).forEach(e => { const v = e.getAttribute(a); if (EN[v]) e.setAttribute(a, EN[v]); });
}
traduirePage();
