# tests/test_flux.py — Du document RSS ou Atom à la charge DocSearch.
#
# Aucun service, aucun réseau : les échantillons sont de vrais documents,
# passés au vrai feedparser. C'est ici que se joue la correction du
# module, le reste n'étant que du transport.

import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "app"))

import flux  # noqa: E402
from echantillons import ATOM_1, ATOM_CORRIGE, RSS_2, RSS_IMAGES, RSS_SANS_IDENTITE  # noqa: E402

URL = "https://exemple.fr/rss.xml"


def test_un_flux_rss_donne_une_charge_par_article():
    docs = flux.documents(URL, "Le Quotidien", RSS_2)

    assert [d["title"] for d in docs] == [
        "Le budget 2027 en discussion", "Ouverture du salon du livre",
    ]


def test_le_lien_de_l_article_devient_l_url():
    """Le cœur en fait `filepath`, donc le lien de la carte de résultat :
    sans lui, on trouverait l'article sans pouvoir l'ouvrir."""
    premier = flux.documents(URL, "Le Quotidien", RSS_2)[0]

    assert premier["url"] == "https://exemple.fr/budget-2027"


def test_le_contenu_encode_prime_sur_le_resume_et_perd_son_balisage():
    """`content:encoded` porte l'article, `description` un extrait : c'est
    le premier qu'on veut indexer. Et le balisage est retiré — feedparser
    assainit ce qui est dangereux, mais laisse la mise en forme, inutile à
    la recherche et bruyante dans un extrait de résultat."""
    premier = flux.documents(URL, "Le Quotidien", RSS_2)[0]

    assert "commission mardi" in premier["content"]
    assert "dotation aux collectivités" in premier["content"]
    assert "<" not in premier["content"]


def test_la_date_de_publication_est_iso_et_en_utc():
    """`date_created` est typé `date` dans le mapping : une date mal
    formée casserait le tri sur toute la source."""
    premier = flux.documents(URL, "Le Quotidien", RSS_2)[0]

    # 09:30 +0200 == 07:30 UTC
    assert premier["date_created"] == "2026-08-15T07:30:00+00:00"


def test_un_article_sans_date_n_en_invente_pas():
    atom = flux.documents(URL, "Journal", ATOM_1)[0]
    sans = flux.documents(URL, "Flux bancal", RSS_SANS_IDENTITE)[0]

    assert atom["date_created"] == "2026-08-16T09:15:00+00:00"
    assert sans["date_created"] is None
    # Pas davantage de date de modification inventée : le contrat retire
    # les dates nulles, et un champ absent vaut mieux qu'un `indexed_at`
    # déguisé en date d'article.
    assert sans["date_modified"] is None


def test_un_article_rss_porte_aussi_une_date_de_modification():
    """C'est `date_modified` que filtre la facette « Période de
    modification » et que trie « Date de modification », côté cœur —
    jamais `date_created`. Un flux RSS 2.0 n'ayant que `pubDate`, le
    renseigner exige un repli : sans lui, aucun article de presse ne
    ressortirait d'une période cochée, et sans le moindre message."""
    premier = flux.documents(URL, "Le Quotidien", RSS_2)[0]

    assert premier["date_modified"] == premier["date_created"] == "2026-08-15T07:30:00+00:00"


def test_un_article_atom_sans_publication_replie_sur_sa_mise_a_jour():
    """Symétrique du précédent : Atom peut n'avoir qu'`updated`.

    Le repli est écrit ICI plutôt que laissé à feedparser, dont
    l'`updated_parsed` retombe tout seul sur `published_parsed` avec un
    `DeprecationWarning` et l'annonce de sa disparition."""
    atom = flux.documents(URL, "Journal", ATOM_1)[0]

    assert atom["date_modified"] == atom["date_created"] == "2026-08-16T09:15:00+00:00"


def test_un_article_corrige_apres_parution_distingue_ses_deux_dates():
    """Le seul cas où les deux dates divergent, et la raison d'être du
    champ : l'article paraît le 12, sa correction est du 17."""
    corrige = flux.documents(URL, "Journal technique", ATOM_CORRIGE)[0]

    assert corrige["date_created"]  == "2026-08-12T08:00:00+00:00"
    assert corrige["date_modified"] == "2026-08-17T13:45:00+00:00"


def test_les_categories_deviennent_des_mots_cles():
    premier = flux.documents(URL, "Le Quotidien", RSS_2)[0]

    assert premier["keywords"] == ["Économie", "Budget"]


def test_le_libelle_du_flux_est_le_seul_champ_supplementaire():
    """C'est la facette « Flux », et le manifeste ne déclare qu'elle : un
    champ non déclaré ferait refuser le document par le cœur."""
    docs = flux.documents(URL, "Le Quotidien", RSS_2)

    assert all(d["extra"] == {"flux": "Le Quotidien"} for d in docs)


def test_atom_est_lu_comme_rss():
    """Même code, deux formats — c'est la raison d'être de feedparser."""
    docs = flux.documents("https://tech.exemple.fr/atom.xml", "Journal technique", ATOM_1)

    assert len(docs) == 1
    assert docs[0]["title"] == "Sortie de la version 5.7"
    assert docs[0]["author"] == "Dominique Lantier"
    assert docs[0]["keywords"] == ["conteneurs"]
    assert "Quadlet" in docs[0]["content"]


# ── Identité ─────────────────────────────────────────────────

def test_l_identifiant_ne_bouge_pas_d_une_passe_a_l_autre():
    """LE test de ce fichier. En mode archive, un identifiant instable
    réindexerait le même article indéfiniment."""
    premiers = flux.documents(URL, "Le Quotidien", RSS_2)
    seconds = flux.documents(URL, "Le Quotidien", RSS_2)

    assert [d["id"] for d in premiers] == [d["id"] for d in seconds]


def test_renommer_le_flux_ne_recree_pas_les_documents():
    """Le libellé est un réglage d'administration : le changer ne doit pas
    dupliquer tout l'historique. D'où l'URL du flux dans l'empreinte, et
    pas son libellé."""
    avant = flux.documents(URL, "Le Quotidien", RSS_2)
    apres = flux.documents(URL, "Le Quotidien — Une", RSS_2)

    assert [d["id"] for d in avant] == [d["id"] for d in apres]


def test_le_meme_article_dans_deux_flux_donne_deux_documents():
    """Un article syndiqué porte le même `guid` dans les deux flux. Sans
    l'URL du flux dans l'empreinte, les deux s'écraseraient — un seul
    document, dont la facette « Flux » changerait de valeur selon l'ordre
    de traitement."""
    ici = flux.documents(URL, "Le Quotidien", RSS_2)
    ailleurs = flux.documents("https://autre.fr/rss.xml", "L'Autre", RSS_2)

    assert {d["id"] for d in ici}.isdisjoint({d["id"] for d in ailleurs})


def test_une_entree_sans_guid_ni_lien_est_ecartee():
    docs = flux.documents(URL, "Flux bancal", RSS_SANS_IDENTITE)

    assert [d["title"] for d in docs] == ["Celle-ci en a un"]


def test_un_document_illisible_ne_leve_pas():
    """feedparser rend ce qu'il a pu analyser ; c'est à l'appelant de voir
    une liste vide. Lever ici ferait tomber la passe entière pour un flux
    mal formé."""
    assert flux.documents(URL, "Cassé", "ceci n'est pas du XML") == []


# ── Vignette d'article ───────────────────────────────────────

INTRA = "https://intranet.exemple.fr/rss.xml"


def _images(echantillon, url=INTRA):
    """{titre: URL de vignette} — l'article sans image n'a pas la clé."""
    return {
        d["title"]: d["extra"].get("image")
        for d in flux.documents(url, "Intranet", echantillon)
    }


def test_les_quatre_formes_d_image_d_un_flux_sont_reconnues():
    """Media RSS, vignette média, pièce jointe typée, balisage de
    l'article : aucune ne domine dans la nature, et un flux n'en porte
    généralement qu'une. N'en lire qu'une seule laisserait la moitié des
    sources sans vignette."""
    images = _images(RSS_IMAGES)

    assert images["Media RSS déclaré"] == "https://intranet.exemple.fr/img/une.jpg"
    assert images["Une vidéo, et une vignette à côté"] == "https://intranet.exemple.fr/img/reportage.png"
    assert images["Pièce jointe typée"] == "https://intranet.exemple.fr/img/entretien.png"


def test_un_media_qui_n_est_pas_une_image_n_en_devient_pas_une():
    """Le piège de Media RSS et des `enclosure` : ils servent aussi la
    vidéo et le son. Un MP4 pris pour une vignette donne un cadre vide sur
    la carte de résultat, sans rien pour comprendre pourquoi."""
    images = _images(RSS_IMAGES)

    assert "reportage.mp4" not in images["Une vidéo, et une vignette à côté"]
    assert "entretien.mp3" not in images["Pièce jointe typée"]


def test_l_image_du_corps_de_l_article_est_absolue_et_saute_le_pixel_de_tracage():
    """Deux choses en une, parce qu'elles se produisent ensemble : un
    corps d'article écrit ses images en relatif, et commence souvent par
    un mouchard 1×1 — qui serait sinon « la première image de l'article ».

    L'adresse est résolue contre le lien de l'ARTICLE, pas celui du flux :
    c'est la base dont se sert le CMS qui a écrit le corps."""
    images = _images(RSS_IMAGES)

    assert images["Rien que le corps de l'article"] == (
        "https://intranet.exemple.fr/rubrique/actu/illustration.jpg"
    )


def test_un_article_sans_image_ne_porte_pas_le_champ():
    """Absent plutôt que vide : un `keyword` vide est un terme comme un
    autre pour Elasticsearch, et l'interface teste la présence du champ
    pour décider d'afficher une vignette."""
    docs = {d["title"]: d for d in flux.documents(INTRA, "Intranet", RSS_IMAGES)}

    assert "image" not in docs["Aucune image"]["extra"]
    # Le flux de presse ordinaire n'en porte pas non plus : le champ ne
    # doit pas apparaître à vide sur toute une source.
    assert all("image" not in d["extra"] for d in flux.documents(URL, "Le Quotidien", RSS_2))


def test_une_image_embarquee_ou_demesuree_est_ecartee():
    """`data:` pèse le poids du fichier dans un champ prévu pour une
    adresse, et une URL de plus de LONGUEUR_MAX_URL_IMAGE ferait échouer
    l'indexation du DOCUMENT entier — le champ est mappé `keyword` sans
    `ignore_above`, et Elasticsearch refuse un terme trop long."""
    trop_longue = "https://intranet.exemple.fr/img/" + "a" * flux.LONGUEUR_MAX_URL_IMAGE + ".jpg"

    assert flux._url_image("https://intranet.exemple.fr/actu/1", "data:image/png;base64,iVBORw0K") is None
    assert flux._url_image("https://intranet.exemple.fr/actu/1", trop_longue) is None


# ── Déclaration des flux ─────────────────────────────────────

def test_les_flux_se_declarent_avec_ou_sans_libelle():
    declares = flux.flux_declares(
        "Le Quotidien|https://exemple.fr/rss.xml, https://www.autre.fr/atom.xml"
    )

    assert declares == [
        ("Le Quotidien", "https://exemple.fr/rss.xml"),
        # Sans libellé : l'hôte, sans le `www.`
        ("autre.fr", "https://www.autre.fr/atom.xml"),
    ]


def test_une_entree_qui_n_est_pas_une_url_est_ignoree():
    """Le réglage est saisi à la main : une ligne de trop ou un reste de
    copier-coller ne doit pas empêcher les autres flux de tourner."""
    declares = flux.flux_declares("n'importe quoi, https://exemple.fr/rss.xml")

    assert declares == [("exemple.fr", "https://exemple.fr/rss.xml")]


def test_une_liste_vide_ne_declare_rien():
    assert flux.flux_declares("") == []
    assert flux.flux_declares("  ,  ") == []
