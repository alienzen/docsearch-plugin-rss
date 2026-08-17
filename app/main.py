# main.py — Indexation de flux RSS et Atom
#
# Ce module montre deux choses que l'annuaire ne montrait pas :
#
#   1. PLUSIEURS SOURCES pour un seul module. Le manifeste en déclare
#      autant qu'il veut, elles lui appartiennent toutes, et un seul
#      conteneur les alimente. C'est ce qui évite d'installer N fois la
#      même image pour N thèmes de veille.
#   2. PLUSIEURS FLUX par source. La facette « Flux » permet ensuite de
#      s'y retrouver dans la source agrégée.
#
# ── Mode ARCHIVE : aucun `run_end`, jamais ───────────────────
#
# C'est LE choix de conception de ce module, et il est délibéré. Un flux
# RSS ne porte que ses derniers articles : envoyer `run_end` ferait
# supprimer, à chaque passe, tout ce qui a défilé hors du flux, et la
# recherche oublierait la semaine dernière. Sans `run_end`, rien n'est
# jamais réconcilié, donc rien n'est jamais supprimé — les documents
# s'accumulent, ce qu'on attend d'un moteur de recherche documentaire.
#
# Ce n'est pas un oubli : `plugin_worker` vide son tampon SUR DÉLAI,
# indépendamment de `run_end`, donc les documents sont bien indexés. Le
# `run_id` reste obligatoire dans l'enveloppe (le contrat le vérifie) et
# devient ici un simple horodatage de passe.
#
# Conséquences à connaître :
#   - un flux retiré de la liste laisse ses articles indexés, il faut les
#     retirer à la main (l'index n'est pas supprimé avec la source) ;
#   - un flux en échec est SANS gravité, contrairement au module d'exemple
#     où une lecture ratée devait faire abandonner la passe entière : ici
#     rien ne supprime, donc les autres flux continuent.
#
# ── Ce que ce module ne fait pas ─────────────────────────────
#
# Il ne suit pas les liens des articles. Ce qui est indexé est ce que le
# flux contient — titre, résumé ou `content:encoded`. Aller chercher la
# page liée reviendrait à réécrire un explorateur web, alors qu'il existe
# déjà un type de source web dans le produit, avec le sien.

import os
KAFKA_BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP", "kafka:9092")
TOPIC = os.getenv("DOCSEARCH_TOPIC", "documents-ready")
NOM_MODULE = os.getenv("DOCSEARCH_PLUGIN", "rss")

import json
import logging
import socket
import time
import uuid
from datetime import datetime, timezone

import feedparser

import flux
from docsearch_contract import CONTRACT_VERSION

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s [rss] %(levelname)s %(message)s",
)
logger = logging.getLogger(__name__)

# ── Réglages du panneau d'administration ─────────────────────
# Livrés en variables d'environnement préfixées, donc figés à la création
# du conteneur : les relire au lancement suffit. Changer la liste des flux
# depuis le panneau exige « ./manage.sh plugin appliquer rss », que le
# panneau signale.
#
# Une variable DOCSEARCH_OPT_FLUX_<SOURCE> par source déclarée au
# manifeste : le module DÉCOUVRE ainsi ses sources, sans les coder en dur.
# Le nom de la source s'en déduit, d'où la contrainte de nommage — les
# clés de réglage n'admettent pas le tiret (^[a-z][a-z0-9_]*$) là où les
# noms de source l'admettent, donc les sources de ce module sont nommées
# en underscore.
PREFIXE_FLUX = "DOCSEARCH_OPT_FLUX_"
INTERVALLE = int(os.getenv("DOCSEARCH_OPT_INTERVALLE", "900"))

# Politesse envers des serveurs publics : se présenter, et ne pas laisser
# une connexion pendante bloquer la passe. feedparser passe par urllib,
# qui n'expose pas de délai par appel — d'où le délai par défaut du
# processus, posé une fois.
AGENT = f"DocSearch-plugin-rss/{CONTRACT_VERSION} (+indexation interne)"
DELAI_RESEAU = int(os.getenv("RSS_DELAI_RESEAU", "20"))


def sources_declarees(env=None) -> dict[str, str]:
    """{nom de source: valeur brute du réglage}, tirées de l'environnement."""
    env = os.environ if env is None else env
    return {
        cle[len(PREFIXE_FLUX):].lower(): valeur
        for cle, valeur in env.items()
        if cle.startswith(PREFIXE_FLUX) and valeur.strip()
    }


def enveloppe(source: str, run_id: str, **reste) -> dict:
    return {
        "contract_version": CONTRACT_VERSION,
        "plugin": NOM_MODULE,
        "source": source,
        "run_id": run_id,
        "type":   "document",
        **reste,
    }


def telecharger(url: str, etat: dict):
    """Télécharge et analyse un flux, en requête conditionnelle.

    `etat` retient l'`ETag` et le `Last-Modified` du dernier passage : un
    serveur qui répond 304 nous épargne le transfert ET l'analyse. C'est
    sûr ICI, et seulement ici, parce qu'on est en mode archive : en
    fenêtre glissante, un 304 rendrait zéro article pour ce flux et la
    réconciliation supprimerait tout ce qu'il avait publié.

    Rend l'analyse feedparser, ou None si rien de neuf.
    """
    precedent = etat.get(url, {})
    analyse = feedparser.parse(
        url, agent=AGENT,
        etag=precedent.get("etag"), modified=precedent.get("modified"),
    )

    if getattr(analyse, "status", None) == 304:
        logger.debug(f"{url} : inchangé (304)")
        return None

    # feedparser range les erreurs de transport dans `bozo_exception` sans
    # lever : un flux injoignable rendrait sinon zéro entrée en silence,
    # indistinguable d'un flux vide.
    if not analyse.entries and getattr(analyse, "bozo", 0):
        raise RuntimeError(str(getattr(analyse, "bozo_exception", "flux illisible")))

    etat[url] = {
        "etag": getattr(analyse, "etag", None),
        "modified": getattr(analyse, "modified", None),
    }
    return analyse


def passe(producteur, sources: dict[str, str], etat: dict) -> int:
    """Une passe sur toutes les sources et tous leurs flux.

    Rend le nombre de documents poussés. N'envoie AUCUN `run_end` — voir
    l'en-tête de ce fichier.
    """
    run_id = f"{datetime.now(timezone.utc).isoformat()}-{uuid.uuid4().hex[:4]}"
    total = 0

    for source, valeur in sorted(sources.items()):
        for libelle, url in flux.flux_declares(valeur):
            try:
                analyse = telecharger(url, etat)
            except Exception as e:
                # Journalisé et sauté : sans réconciliation, un flux
                # manquant ne fait rien disparaître, il n'apporte
                # simplement rien de neuf cette fois-ci.
                logger.error(f"[{source}] {url} : {e}")
                continue

            if analyse is None:
                continue

            documents = flux.documents_de(url, libelle, analyse)
            for document in documents:
                producteur.send(TOPIC, value=enveloppe(source, run_id, document=document))
            total += len(documents)
            logger.info(f"[{source}] {libelle} : {len(documents)} article(s)")

    producteur.flush()
    logger.info(f"passe {run_id} : {total} document(s) poussé(s) vers {len(sources)} source(s)")
    return total


def run():
    from kafka import KafkaProducer

    socket.setdefaulttimeout(DELAI_RESEAU)
    sources = sources_declarees()
    if not sources:
        # Ni panne ni boucle inutile : sans flux configuré, le module n'a
        # rien à faire. Le dire une fois et s'arrêter vaut mieux que de
        # réveiller un conteneur toutes les quinze minutes pour rien —
        # l'unité le redémarrera, ce qui laisse la trace dans le journal.
        raise SystemExit(
            "Aucun flux configuré. Renseigner les réglages du module dans le panneau "
            "d'administration, puis « ./manage.sh plugin appliquer rss »."
        )

    producteur = KafkaProducer(
        bootstrap_servers=KAFKA_BOOTSTRAP,
        value_serializer=lambda v: json.dumps(v, ensure_ascii=False).encode("utf-8"),
    )
    logger.info(
        f"module « {NOM_MODULE} » — sources {', '.join(sorted(sources))}, contrat "
        f"{CONTRACT_VERSION}, toutes les {INTERVALLE}s vers {TOPIC} ({KAFKA_BOOTSTRAP})"
    )
    logger.info("mode ARCHIVE : aucun run_end n'est envoyé, aucun document n'est jamais supprimé.")

    etat: dict = {}
    while True:
        try:
            passe(producteur, sources, etat)
        except Exception as e:
            logger.error(f"passe abandonnée : {e}")
        time.sleep(INTERVALLE)


if __name__ == "__main__":
    run()
