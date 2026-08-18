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
from urllib.parse import urljoin

import feedparser

logger = logging.getLogger(__name__)

_BALISE = re.compile(r"<[^>]+>")
_ESPACES = re.compile(r"\s+")

# Un flux ne sert à rien au-delà : les articles y sont des résumés, et le
# corps entier d'un article de presse tient très largement dedans. La
# borne existe pour qu'un flux qui embarque une page complète en
# `content:encoded` ne fasse pas gonfler l'index sans bénéfice.
LONGUEUR_MAX_CONTENU = 20_000

# ── Vignette d'article ───────────────────────────────────────
#
# Le champ `image` est mappé `keyword` côté cœur, sans `ignore_above` :
# un terme de plus de 32 766 octets fait échouer l'indexation du DOCUMENT
# entier, pas seulement du champ. Une URL raisonnable tient très largement
# en dessous — au-delà, mieux vaut un article sans vignette qu'un article
# absent de l'index.
LONGUEUR_MAX_URL_IMAGE = 2_000

# Extensions reconnues quand un `media:content` ne déclare ni son `medium`
# ni son `type`, ce qui est fréquent : sans elles, une vidéo annoncée là
# deviendrait la vignette de l'article.
_EXT_IMAGE = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".avif", ".svg")

_IMG = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
_SRC = re.compile(r'''\bsrc\s*=\s*["']([^"']+)["']''', re.IGNORECASE)
_DIMENSION = re.compile(r'''\b(?:width|height)\s*=\s*["']?(\d+)''', re.IGNORECASE)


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


def _url_image(base: str, brute: str) -> str | None:
    """URL d'image absolue et indexable, ou None.

    `base` est le lien de l'article, à défaut celui du flux : un flux
    interne écrit souvent ses images en chemin relatif (« /img/a.jpg »),
    et feedparser ne les résout que s'il connaît lui-même une base — ce
    qui n'est pas le cas quand on lui passe un contenu déjà téléchargé,
    comme le font les tests. Résolu ici, le comportement est le même dans
    les deux chemins.

    Un `data:` est écarté sans être résolu : c'est une image EMBARQUÉE,
    qui pèse le poids du fichier dans un champ prévu pour une adresse.
    """
    brute = (brute or "").strip()
    if not brute or brute.startswith("data:"):
        return None
    absolue = brute if brute.startswith(("http://", "https://")) else urljoin(base, brute)
    if not absolue.startswith(("http://", "https://")):
        # Base inconnue et adresse relative : rien d'ouvrable.
        return None
    return absolue if len(absolue) <= LONGUEUR_MAX_URL_IMAGE else None


def _est_image(url: str, type_mime: str | None, medium: str | None) -> bool:
    """Ce média annoncé par le flux est-il une image ?

    Media RSS et les `enclosure` servent aussi bien une vidéo ou un son ;
    ce qui les distingue, quand c'est renseigné, est `medium` ou le type
    MIME. Quand ni l'un ni l'autre ne l'est, l'extension tranche —
    faute de quoi la vignette d'un article pourrait être un MP4.
    """
    if medium:
        return medium == "image"
    if type_mime:
        return type_mime.startswith("image/")
    chemin = url.split("?", 1)[0].split("#", 1)[0].lower()
    return chemin.endswith(_EXT_IMAGE)


def _image_du_balisage(base: str, html: str) -> str | None:
    """Première `<img>` exploitable d'un corps d'article, ou None.

    Dernier recours, et le moins sûr des quatre : le balisage contient
    l'illustration, mais aussi les logos, les boutons de partage et les
    pixels de traçage. Ceux qui déclarent leur taille et tiennent en 2
    pixels sont écartés — un pixel espion ne se voit pas à l'écran, mais
    il occuperait la place de la vraie vignette.
    """
    for balise in _IMG.findall(html or ""):
        if any(int(d) <= 2 for d in _DIMENSION.findall(balise)):
            continue
        trouve = _SRC.search(balise)
        candidat = _url_image(base, trouve.group(1)) if trouve else None
        if candidat:
            return candidat
    return None


def image(url_flux: str, entree) -> str | None:
    """URL de la vignette d'un article, ou None s'il n'en porte pas.

    Quatre emplacements, par fiabilité décroissante — les deux premiers
    DÉCLARENT une image, le troisième l'annonce par son type MIME, le
    dernier ne fait que la contenir. Le premier candidat exploitable
    gagne : les flux qui en portent plusieurs mettent l'illustration
    principale en tête, et comparer les tailles supposerait de les
    télécharger, ce que ce module ne fait jamais.

    Aucune vérification que l'adresse RÉPOND : le module n'a pas de
    réseau vers l'internet public en production, et une image cassée est
    masquée à l'affichage (`@error` côté interface). Vérifier ici
    coûterait une requête par article, à chaque passe.
    """
    base = getattr(entree, "link", "") or url_flux

    for media in getattr(entree, "media_content", None) or []:
        candidat = _url_image(base, media.get("url"))
        if candidat and _est_image(candidat, media.get("type"), media.get("medium")):
            return candidat

    # Une `media:thumbnail` est une vignette par définition : elle n'a ni
    # `medium` ni type à vérifier.
    for vignette in getattr(entree, "media_thumbnail", None) or []:
        candidat = _url_image(base, vignette.get("url"))
        if candidat:
            return candidat

    # feedparser nomme `href` ce que RSS appelle `url` dans une enclosure.
    for jointe in getattr(entree, "enclosures", None) or []:
        candidat = _url_image(base, jointe.get("href"))
        if candidat and _est_image(candidat, jointe.get("type"), None):
            return candidat

    morceaux = getattr(entree, "content", None) or []
    for morceau in morceaux:
        candidat = _image_du_balisage(base, morceau.get("value", ""))
        if candidat:
            return candidat
    return _image_du_balisage(base, getattr(entree, "summary", ""))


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
        vignette = image(url_flux, entree)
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
            # Champs supplémentaires, tous deux déclarés au manifeste :
            # `flux` porte la facette du même nom, donc ce qui rend
            # utilisable une source alimentée par plusieurs flux, et
            # `image` la vignette de la carte de résultat.
            #
            # `image` est ABSENT quand l'article n'en porte pas, plutôt
            # que présent à vide : un `keyword` vide est un terme comme un
            # autre pour Elasticsearch, et l'interface teste la présence
            # du champ.
            "extra":   {"flux": libelle, **({"image": vignette} if vignette else {})},
        })

    if sans_identite:
        logger.warning(
            f"{sans_identite} entrée(s) sans guid ni lien écartée(s) dans {url_flux} — "
            "sans identité stable, elles seraient réindexées à chaque passe."
        )
    return resultat
