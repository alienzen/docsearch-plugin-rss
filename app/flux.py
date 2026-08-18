# flux.py — D'un document RSS ou Atom aux documents DocSearch
#
# Tout ce fichier est PUR : il reçoit le contenu d'un flux déjà téléchargé
# et rend des charges utiles prêtes à pousser. Aucun accès réseau, ce qui
# permet de l'éprouver sur de vrais documents RSS et Atom sans dépendre
# d'un serveur — c'est là que se joue l'essentiel de la correction du
# module, et c'est là que sont les tests.
#
# Le téléchargement, lui, vit dans main.py.

import hashlib
import logging
import re
from datetime import datetime, timezone

import feedparser

logger = logging.getLogger(__name__)

_BALISE = re.compile(r"<[^>]+>")
_ESPACES = re.compile(r"\s+")

# Un flux ne sert à rien au-delà : les articles y sont des résumés, et le
# corps entier d'un article de presse tient très largement dedans. La
# borne existe pour qu'un flux qui embarque une page complète en
# `content:encoded` ne fasse pas gonfler l'index sans bénéfice.
LONGUEUR_MAX_CONTENU = 20_000


def flux_declares(valeur: str) -> list[tuple[str, str]]:
    """« Libellé|https://a,https://b » → [(libellé, url), …].

    La virgule sépare les entrées — c'est le contrat qui l'impose pour un
    réglage de type `liste`, et il refuse déjà une virgule à l'intérieur
    d'une valeur. La barre verticale sépare le libellé de l'URL.

    Le libellé n'est pas cosmétique : c'est lui qui devient la valeur de
    la facette « Flux ». On le laisse à l'administrateur plutôt que de
    prendre le titre du flux, qui change quand l'éditeur renomme sa
    rubrique — en mode archive, où les documents restent, un titre changé
    dédoublerait la facette pour toujours.
    """
    resultat = []
    for entree in valeur.split(","):
        entree = entree.strip()
        if not entree:
            continue
        libelle, _, url = entree.rpartition("|")
        url = url.strip()
        if not url.startswith(("http://", "https://")):
            logger.warning(f"Flux ignoré, URL inattendue : {entree!r}")
            continue
        resultat.append((libelle.strip() or _hote(url), url))
    return resultat


def _hote(url: str) -> str:
    """Repli de libellé : l'hôte, sans le `www.`."""
    reste = url.split("://", 1)[-1]
    return reste.split("/", 1)[0].removeprefix("www.")


def identifiant(url_flux: str, entree) -> str | None:
    """Identité stable d'une entrée, ou None si elle n'en a pas.

    Deux décisions, et les deux comptent :

    - l'identité est empreinte de l'URL DU FLUX **et** du `guid` de
      l'entrée. Sans le flux, deux sources reprenant le même article
      syndiqué produiraient le même identifiant : le document serait
      écrasé à chaque passe par celui des deux traité en dernier, et son
      attribution changerait toute seule. C'est l'URL du flux qui entre
      dans l'empreinte, jamais le libellé — le renommer ne doit pas
      recréer tous ses documents ;
    - une entrée SANS identité stable est écartée, pas dotée d'un
      identifiant de repli. En mode archive, un identifiant instable
      réindexerait le même article à chaque passe, indéfiniment.
    """
    brut = getattr(entree, "id", "") or getattr(entree, "link", "")
    if not brut:
        return None
    # sha256 et non md5 : rien d'existant à préserver ici, autant ne pas
    # traîner l'exception `usedforsecurity=False` que md5 impose au
    # linter. Le cœur en refera de toute façon une empreinte, avec le nom
    # de la source (documents.doc_id_pour).
    return hashlib.sha256(f"{url_flux}\n{brut}".encode()).hexdigest()


def texte_brut(html: str) -> str:
    """Contenu débarrassé de son balisage.

    feedparser assainit déjà ce qui est dangereux (scripts, gestionnaires
    d'événements) ; ce qui reste est du balisage de mise en forme, inutile
    à la recherche plein texte et bruyant dans un extrait de résultat.
    """
    return _ESPACES.sub(" ", _BALISE.sub(" ", html or "")).strip()


def _contenu(entree) -> str:
    """Corps de l'article : `content:encoded` s'il existe, sinon le résumé."""
    morceaux = getattr(entree, "content", None) or []
    for morceau in morceaux:
        valeur = texte_brut(morceau.get("value", ""))
        if valeur:
            return valeur[:LONGUEUR_MAX_CONTENU]
    return texte_brut(getattr(entree, "summary", ""))[:LONGUEUR_MAX_CONTENU]


def _horodatage(entree, clef: str) -> str | None:
    """Une date analysée par feedparser, en ISO 8601 UTC, ou None.

    Lecture STRICTE du dictionnaire, et pas `getattr` : sur une entrée
    sans `updated`, `entree.updated_parsed` rend tout seul le
    `published_parsed`, avec un `DeprecationWarning` et l'annonce que ce
    repli disparaîtra (feedparser 6, `FeedParserDict.__getitem__`). Le
    repli croisé de `_dates()` doit rester le nôtre, visible et stable.
    """
    struct = dict.get(entree, clef)
    if not struct:
        return None
    return datetime(*struct[:6], tzinfo=timezone.utc).isoformat()


def _dates(entree) -> tuple[str | None, str | None]:
    """`(date_created, date_modified)`, deux champs de premier rang du
    contrat, typés `date` dans le mapping.

    `date_modified` n'est pas décoratif, et l'omettre ne se voit pas :
    c'est LUI que filtre la facette « Période de modification » de
    l'interface, et lui que trie « Date de modification ». Un document
    qui ne le porte pas est exclu de toute période cochée, en silence, et
    relégué en fin de tri. Renseigner `date_created` seul ne suffit donc
    pas — c'était le cas jusqu'ici.

    D'où le repli croisé : un flux RSS 2.0 n'a que `pubDate`, et les deux
    dates y sont alors égales. Elles ne divergent que sur une entrée
    portant `published` ET `updated`, ce qui est exactement le sens des
    deux champs.
    """
    publie  = _horodatage(entree, "published_parsed")
    modifie = _horodatage(entree, "updated_parsed")
    return publie or modifie, modifie or publie


def documents(url_flux: str, libelle: str, contenu) -> list[dict]:
    """Charges utiles DocSearch tirées du CONTENU d'un flux RSS ou Atom.

    feedparser reconnaît seul le format et la version. Un document
    illisible ne lève pas : feedparser rend ce qu'il a pu analyser, et une
    liste vide se journalise chez l'appelant.

    C'est la porte d'entrée des tests, qui partent de vrais documents RSS
    et Atom. En fonctionnement, main.py télécharge et analyse d'un seul
    geste (feedparser gère la requête conditionnelle) puis appelle
    `documents_de()` — inutile d'analyser deux fois.
    """
    return documents_de(url_flux, libelle, feedparser.parse(contenu))


def documents_de(url_flux: str, libelle: str, analyse) -> list[dict]:
    """Même chose, à partir d'un flux DÉJÀ analysé par feedparser."""
    resultat = []
    sans_identite = 0

    for entree in analyse.entries:
        ident = identifiant(url_flux, entree)
        if ident is None:
            sans_identite += 1
            continue
        titre = (getattr(entree, "title", "") or getattr(entree, "link", "")).strip()
        publie, modifie = _dates(entree)
        resultat.append({
            "id":      ident,
            "title":   titre,
            "content": _contenu(entree),
            "author":  (getattr(entree, "author", "") or "").strip(),
            # Devient `filepath` côté cœur, donc le lien de la carte de
            # résultat : c'est ce qui permet d'ouvrir l'article d'origine.
            "url":     getattr(entree, "link", "") or "",
            "date_created":  publie,
            "date_modified": modifie,
            "keywords": [t.get("term", "").strip() for t in getattr(entree, "tags", []) or [] if t.get("term")],
            # Seul champ supplémentaire, et le seul déclaré au manifeste :
            # c'est lui qui porte la facette « Flux », donc ce qui rend
            # utilisable une source alimentée par plusieurs flux.
            "extra":   {"flux": libelle},
        })

    if sans_identite:
        logger.warning(
            f"{sans_identite} entrée(s) sans guid ni lien écartée(s) dans {url_flux} — "
            "sans identité stable, elles seraient réindexées à chaque passe."
        )
    return resultat
