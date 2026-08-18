# tests/test_passe.py — Ce qu'une passe envoie sur le topic.
#
# Kafka n'intervient pas : le producteur est remplacé par une doublure qui
# retient ce qu'on lui donne. Le réseau non plus : `telecharger()` est
# remplacé par la lecture des échantillons. Ce qui est éprouvé, c'est le
# PROTOCOLE — le mode archive, l'aiguillage vers la bonne source, et le
# fait qu'un flux en panne n'emporte pas les autres.
#
# Les messages produits sont ensuite passés au VRAI validateur du contrat,
# comme dans le module d'exemple : un module qui produirait des messages
# refusés par le cœur ne s'en apercevrait qu'en production.

import json
import sys
from pathlib import Path

import feedparser
import pytest

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "app"))

import main  # noqa: E402
from docsearch_contract import documents as contract_documents, plugins  # noqa: E402
from echantillons import ATOM_1, RSS_2  # noqa: E402

PRESSE = "Presse|https://exemple.fr/rss.xml"
TECHNIQUE = "Tech|https://tech.exemple.fr/atom.xml"


class ProducteurFactice:
    def __init__(self):
        self.envoyes = []

    def send(self, topic, value):
        self.envoyes.append(value)

    def flush(self):
        pass


@pytest.fixture
def producteur():
    return ProducteurFactice()


@pytest.fixture
def reseau(monkeypatch):
    """Remplace le téléchargement par les échantillons, et retient les URL
    demandées. `None` en valeur simule un 304, `Exception` une panne."""
    reponses = {
        "https://exemple.fr/rss.xml": RSS_2,
        "https://tech.exemple.fr/atom.xml": ATOM_1,
    }
    demandees = []

    def faux_telecharger(url, etat):
        demandees.append(url)
        reponse = reponses.get(url)
        if isinstance(reponse, Exception):
            raise reponse
        return None if reponse is None else feedparser.parse(reponse)

    monkeypatch.setattr(main, "telecharger", faux_telecharger)
    return type("Reseau", (), {"reponses": reponses, "demandees": demandees})


# ── Le mode archive ──────────────────────────────────────────

def test_aucun_run_end_n_est_jamais_envoye(producteur, reseau):
    """LE test de ce module. `run_end` déclencherait la réconciliation, qui
    supprime tout ce qui ne porte pas le run_id de la passe — donc, un flux
    ne portant que ses derniers articles, tout ce qui a défilé depuis. La
    recherche oublierait la semaine dernière."""
    main.passe(producteur, {"rss_presse": PRESSE}, {})

    assert producteur.envoyes
    assert {m["type"] for m in producteur.envoyes} == {"document"}


def test_deux_passes_n_envoient_toujours_aucun_run_end(producteur, reseau):
    """Le mode archive n'est pas un oubli au premier tour : il tient dans
    la durée, y compris quand les mêmes articles sont repoussés."""
    etat = {}
    main.passe(producteur, {"rss_presse": PRESSE}, etat)
    main.passe(producteur, {"rss_presse": PRESSE}, etat)

    assert all(m["type"] == "document" for m in producteur.envoyes)


# ── Plusieurs sources, plusieurs flux ────────────────────────

def test_chaque_source_recoit_ses_propres_flux(producteur, reseau):
    """La raison d'être du module : un seul conteneur, plusieurs sources.
    Un document aiguillé vers la mauvaise source y entrerait avec l'ACL et
    l'index d'une autre."""
    main.passe(producteur, {"rss_presse": PRESSE, "rss_technique": TECHNIQUE}, {})

    par_source = {}
    for message in producteur.envoyes:
        par_source.setdefault(message["source"], []).append(message["document"]["title"])

    assert par_source == {
        "rss_presse": ["Le budget 2027 en discussion", "Ouverture du salon du livre"],
        "rss_technique": ["Sortie de la version 5.7"],
    }


def test_plusieurs_flux_dans_une_meme_source(producteur, reseau):
    """L'autre moitié : deux flux, une source, et la facette « Flux » pour
    les distinguer à l'écran."""
    deux = f"{PRESSE},{TECHNIQUE}"
    main.passe(producteur, {"rss_presse": deux}, {})

    assert {m["source"] for m in producteur.envoyes} == {"rss_presse"}
    assert {m["document"]["extra"]["flux"] for m in producteur.envoyes} == {"Presse", "Tech"}


# ── Robustesse ───────────────────────────────────────────────

def test_un_flux_en_panne_n_empeche_pas_les_autres(producteur, reseau):
    """Contrairement au module d'exemple, où une lecture ratée doit faire
    abandonner la passe : ici rien n'est jamais supprimé, donc un flux
    injoignable n'apporte simplement rien de neuf."""
    reseau.reponses["https://exemple.fr/rss.xml"] = RuntimeError("connexion refusée")

    total = main.passe(producteur, {"rss_presse": PRESSE, "rss_technique": TECHNIQUE}, {})

    assert total == 1
    assert {m["source"] for m in producteur.envoyes} == {"rss_technique"}


def test_un_flux_inchange_est_saute_sans_rien_envoyer(producteur, reseau):
    """Requête conditionnelle : un 304 ne rend aucun article. Sûr ICI, et
    seulement ici — en fenêtre glissante, ce silence ferait supprimer tout
    ce que le flux avait publié."""
    reseau.reponses["https://exemple.fr/rss.xml"] = None

    total = main.passe(producteur, {"rss_presse": PRESSE}, {})

    assert total == 0
    assert producteur.envoyes == []


# ── Conformité au contrat ────────────────────────────────────

def test_tous_les_messages_passent_le_validateur_du_contrat(producteur, reseau):
    main.passe(producteur, {"rss_presse": PRESSE, "rss_technique": TECHNIQUE}, {})

    for message in producteur.envoyes:
        contract_documents.valider_message(message)


def test_les_documents_sont_constructibles_par_le_coeur(producteur, reseau):
    """Au-delà de l'enveloppe : le cœur doit pouvoir bâtir un document
    indexable, avec le seul champ supplémentaire déclaré au manifeste."""
    manifeste = json.loads((RACINE / "manifeste.json").read_text(encoding="utf-8"))
    brute = next(s for s in manifeste["sources"] if s["nom"] == "rss_presse")
    declaration = plugins.valider_declaration({
        **{k: v for k, v in brute.items() if k != "nom"},
        "plugin": manifeste["nom"],
    })
    source = plugins.depuis_dict("rss_presse", declaration)

    main.passe(producteur, {"rss_presse": PRESSE}, {})

    for message in producteur.envoyes:
        doc_id, doc, _ = contract_documents.construire_document(source, message["document"], "passe-1")
        assert doc_id
        # Politique "public" du manifeste : des flux publics n'ont rien à
        # restreindre, et l'ACL est décidée par la SOURCE, pas par le module.
        assert doc["acl"] == {"public": True}
        assert doc["flux"] == "Presse"
        # L'URL de l'article devient le chemin, donc le lien de la carte.
        assert doc["filepath"].startswith("https://exemple.fr/")


def test_le_document_construit_garde_sa_date_de_modification(producteur, reseau):
    """Le contrat RETIRE les dates nulles du document final : une charge
    sans `date_modified` produit un document sans ce champ, donc exclu de
    toute période cochée dans l'interface — la facette « Période de
    modification » porte sur lui seul. Ce test garde le champ vivant de
    bout en bout, du flux au document indexable."""
    manifeste = json.loads((RACINE / "manifeste.json").read_text(encoding="utf-8"))
    brute = next(s for s in manifeste["sources"] if s["nom"] == "rss_presse")
    source = plugins.depuis_dict("rss_presse", plugins.valider_declaration({
        **{k: v for k, v in brute.items() if k != "nom"},
        "plugin": manifeste["nom"],
    }))

    main.passe(producteur, {"rss_presse": PRESSE}, {})

    for message in producteur.envoyes:
        _, doc, _ = contract_documents.construire_document(source, message["document"], "passe-1")
        assert doc["date_modified"] == doc["date_created"]


def test_une_passe_porte_un_seul_run_id_et_deux_passes_en_ont_deux(producteur, reseau):
    """Même sans réconciliation, le `run_id` reste obligatoire dans
    l'enveloppe et sert d'horodatage de passe."""
    main.passe(producteur, {"rss_presse": PRESSE}, {})
    premier = {m["run_id"] for m in producteur.envoyes}

    producteur.envoyes.clear()
    main.passe(producteur, {"rss_presse": PRESSE}, {})
    second = {m["run_id"] for m in producteur.envoyes}

    assert len(premier) == 1
    assert len(second) == 1
    assert premier != second


# ── Découverte des sources depuis l'environnement ────────────

def test_les_sources_se_decouvrent_dans_l_environnement():
    """Le module ne code aucune source en dur : il lit ses réglages. C'est
    ce qui permet d'ajouter une source au manifeste sans toucher au code."""
    sources = main.sources_declarees({
        "DOCSEARCH_OPT_FLUX_RSS_PRESSE": PRESSE,
        "DOCSEARCH_OPT_FLUX_RSS_TECHNIQUE": TECHNIQUE,
        "DOCSEARCH_OPT_INTERVALLE": "900",
        "KAFKA_BOOTSTRAP": "kafka:9092",
    })

    assert sources == {"rss_presse": PRESSE, "rss_technique": TECHNIQUE}


def test_un_reglage_vide_ne_declare_pas_de_source():
    """Une source déclarée au manifeste mais sans flux renseigné ne doit
    pas produire de passe à vide."""
    assert main.sources_declarees({"DOCSEARCH_OPT_FLUX_RSS_PRESSE": "   "}) == {}
