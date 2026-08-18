# tests/test_manifeste_livre.py — Le manifeste livré passe le validateur
# du contrat, et se raccorde à ce que le code lit.
#
# Aucun service requis : `valider_manifeste()` est la fonction que
# « manage.sh plugin install » appelle en premier, avant de charger la
# moindre image. La faire tourner ici revient à installer le module à
# blanc.
#
# Même garde-fou que dans les deux autres modules, posé après qu'un
# manifeste eut visé un contrat périmé sans que rien ne le signale.

import json
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "app"))

import flux  # noqa: E402
import main  # noqa: E402
from docsearch_contract import valider_manifeste  # noqa: E402
from echantillons import RSS_IMAGES  # noqa: E402

MANIFESTE = valider_manifeste(json.loads((RACINE / "manifeste.json").read_text(encoding="utf-8")))


def test_le_manifeste_livre_est_installable():
    assert MANIFESTE["nom"] == "rss"
    assert MANIFESTE["capacites"] == ["ingestion"]


def test_chaque_source_a_son_propre_index():
    """Deux sources sur le même index se supprimeraient mutuellement leurs
    documents à chaque réconciliation. Le contrat le refuse depuis 0.7.1 ;
    ce test le dit à hauteur de ce module, où il y a plusieurs sources."""
    index = [s["es_index"] for s in MANIFESTE["sources"]]

    assert len(set(index)) == len(index)


def test_chaque_source_declare_la_facette_flux():
    """C'est ce qui rend utilisable une source alimentée par plusieurs
    flux : sans elle, l'agrégat est indistinct. Une facette exige
    `keyword`, ce que le contrat vérifie de son côté."""
    for source in MANIFESTE["sources"]:
        facettes = [c for c in source["fields"] if c["facet"]]
        assert [c["nom"] for c in facettes] == ["flux"], source["nom"]


def test_tout_champ_supplementaire_ecrit_par_le_code_est_declare():
    """L'autre jointure code↔manifeste, symétrique de la suivante.

    Un champ écrit dans `extra` mais absent du manifeste fait REFUSER le
    document entier — par le contrat d'abord (« champ non déclaré dans le
    registre »), par le `dynamic: strict` d'Elasticsearch ensuite. Rien
    ne le signale avant l'exécution, et l'article disparaît sans que la
    passe échoue."""
    ecrits = set()
    for document in flux.documents("https://intranet.exemple.fr/rss.xml", "Intranet", RSS_IMAGES):
        ecrits |= set(document["extra"])

    assert ecrits == {"flux", "image"}
    for source in MANIFESTE["sources"]:
        assert ecrits <= {c["nom"] for c in source["fields"]}, source["nom"]


def test_les_reglages_et_les_sources_se_correspondent_exactement():
    """LA jointure que rien d'autre ne vérifie, et dans les deux sens.

    Le module découvre ses sources en lisant ses variables
    `DOCSEARCH_OPT_FLUX_<SOURCE>` : un réglage sans source produirait des
    messages refusés par le worker (« source absente du registre »), et
    une source sans réglage resterait vide à jamais. Ni l'un ni l'autre ne
    se voit avant l'exécution."""
    sources = {s["nom"] for s in MANIFESTE["sources"]}
    variables = {
        r["variable"]: r for r in MANIFESTE["interface"]["admin_panel"]
        if r["variable"].startswith(main.PREFIXE_FLUX)
    }
    depuis_reglages = set(main.sources_declarees(dict.fromkeys(variables, "x")))

    assert depuis_reglages == sources


def test_les_flux_se_declarent_en_liste():
    """Le type `liste` est plafonné à 500 caractères par le contrat, soit
    six à huit flux : c'est la borne à connaître avant d'en promettre
    davantage. Un `texte` passerait la même valeur sans que le panneau
    d'administration sache la découper."""
    flux = [
        r for r in MANIFESTE["interface"]["admin_panel"]
        if r["variable"].startswith(main.PREFIXE_FLUX)
    ]

    assert flux
    assert all(r["type"] == "liste" for r in flux)


def test_chaque_source_demande_le_tri_par_date():
    """Un flux se lit du plus récent au plus ancien : c'est l'ordre
    attendu d'une veille, et la pertinence n'a guère de sens sur une
    recherche à un mot dans des dépêches.

    `date_modified` et non `date_created` : c'est le champ que trie
    l'interface (SORT_OPTIONS) et celui que filtre la facette « Période
    de modification ». flux.py renseigne les deux, avec repli croisé,
    précisément pour que ce choix soit tenable."""
    for source in MANIFESTE["sources"]:
        assert source["tri_defaut"] == "date_modified", source["nom"]
