# echantillons.py — Vrais documents RSS et Atom, réduits
#
# Ce ne sont pas des maquettes : ce sont les formes réellement rencontrées
# — RSS 2.0 avec `guid`, `category` et `content:encoded` ; Atom 1.0 avec
# `id`, `updated` et `content` typé HTML. Les tests les font passer par le
# vrai feedparser, pas par une doublure : c'est l'analyse qu'on éprouve,
# et elle est la moitié du travail du module.

RSS_2 = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
  <channel>
    <title>Le Quotidien — Une</title>
    <link>https://exemple.fr/</link>
    <description>L'actualité</description>
    <item>
      <title>Le budget 2027 en discussion</title>
      <link>https://exemple.fr/budget-2027</link>
      <guid isPermaLink="false">exemple-fr-4821</guid>
      <pubDate>Sat, 15 Aug 2026 09:30:00 +0200</pubDate>
      <author>redaction@exemple.fr (Camille Rey)</author>
      <category>Économie</category>
      <category>Budget</category>
      <description>&lt;p&gt;Le projet de loi de finances arrive &lt;b&gt;en commission&lt;/b&gt;.&lt;/p&gt;</description>
      <content:encoded>&lt;div&gt;&lt;p&gt;Le projet de loi de finances arrive en commission mardi.&lt;/p&gt;
      &lt;p&gt;Les débats porteront sur la dotation aux collectivités.&lt;/p&gt;&lt;/div&gt;</content:encoded>
    </item>
    <item>
      <title>Ouverture du salon du livre</title>
      <link>https://exemple.fr/salon-livre</link>
      <guid isPermaLink="false">exemple-fr-4822</guid>
      <pubDate>Fri, 14 Aug 2026 18:00:00 +0200</pubDate>
      <description>Trois cents éditeurs attendus.</description>
    </item>
  </channel>
</rss>
"""

# Entrée sans `guid` NI `link` : elle n'a aucune identité stable, et doit
# être écartée plutôt que dotée d'un identifiant de repli — qui la ferait
# réindexer à chaque passe, indéfiniment, en mode archive.
RSS_SANS_IDENTITE = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Flux bancal</title>
    <item>
      <title>Une brève sans identifiant</title>
      <description>Rien pour la retrouver d'une passe à l'autre.</description>
    </item>
    <item>
      <title>Celle-ci en a un</title>
      <link>https://exemple.fr/breve-2</link>
      <description>Correcte.</description>
    </item>
  </channel>
</rss>
"""

ATOM_1 = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Journal technique</title>
  <link href="https://tech.exemple.fr/"/>
  <updated>2026-08-16T10:00:00Z</updated>
  <entry>
    <title>Sortie de la version 5.7</title>
    <link href="https://tech.exemple.fr/podman-5-7"/>
    <id>urn:uuid:9f1c2e10-3a41-4f3b-8b0e-2c9d4a5e6f70</id>
    <updated>2026-08-16T09:15:00Z</updated>
    <author><name>Dominique Lantier</name></author>
    <category term="conteneurs"/>
    <content type="html">&lt;p&gt;Les unités Quadlet gagnent &lt;code&gt;Notify&lt;/code&gt;.&lt;/p&gt;</content>
  </entry>
</feed>
"""

# Atom portant `published` ET `updated` — le seul cas où les deux dates
# du document divergent. C'est la forme d'un article corrigé après
# parution, courante en veille technique, et celle qui distingue
# `date_created` de `date_modified` : partout ailleurs (RSS 2.0, qui n'a
# que `pubDate`), les deux sont égales.
ATOM_CORRIGE = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Journal technique</title>
  <link href="https://tech.exemple.fr/"/>
  <updated>2026-08-17T14:00:00Z</updated>
  <entry>
    <title>Quadlet : correction de l'exemple d'unité</title>
    <link href="https://tech.exemple.fr/quadlet-exemple"/>
    <id>urn:uuid:1b7d3f52-6c88-4a19-9d0a-77e1f4c0b3aa</id>
    <published>2026-08-12T08:00:00Z</published>
    <updated>2026-08-17T13:45:00Z</updated>
    <content type="html">&lt;p&gt;L'exemple omettait &lt;code&gt;WantedBy&lt;/code&gt;.&lt;/p&gt;</content>
  </entry>
</feed>
"""

# Les quatre formes sous lesquelles un flux porte l'image d'un article,
# une par entrée, plus les deux pièges qui vont avec : un `media:content`
# qui annonce une VIDÉO (le prendre pour une vignette donnerait un cadre
# vide), et un pixel de traçage 1×1 en tête de corps d'article, avant
# l'illustration.
#
# Les adresses sont internes : c'est le cas d'emploi réel du module, dont
# la production n'a pas d'accès à l'internet public.
RSS_IMAGES = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"
     xmlns:media="http://search.yahoo.com/mrss/"
     xmlns:content="http://purl.org/rss/1.0/modules/content/">
  <channel>
    <title>Intranet — Actualités</title>
    <link>https://intranet.exemple.fr/</link>
    <item>
      <title>Media RSS déclaré</title>
      <link>https://intranet.exemple.fr/actu/1</link>
      <guid isPermaLink="false">intra-1</guid>
      <media:content url="https://intranet.exemple.fr/img/une.jpg" medium="image" width="800" height="450"/>
    </item>
    <item>
      <title>Une vidéo, et une vignette à côté</title>
      <link>https://intranet.exemple.fr/actu/2</link>
      <guid isPermaLink="false">intra-2</guid>
      <media:content url="https://intranet.exemple.fr/video/reportage.mp4" medium="video"/>
      <media:thumbnail url="https://intranet.exemple.fr/img/reportage.png"/>
    </item>
    <item>
      <title>Pièce jointe typée</title>
      <link>https://intranet.exemple.fr/actu/3</link>
      <guid isPermaLink="false">intra-3</guid>
      <enclosure url="https://intranet.exemple.fr/son/entretien.mp3" type="audio/mpeg" length="9999"/>
      <enclosure url="https://intranet.exemple.fr/img/entretien.png" type="image/png" length="4242"/>
    </item>
    <item>
      <title>Rien que le corps de l'article</title>
      <link>https://intranet.exemple.fr/rubrique/actu/4</link>
      <guid isPermaLink="false">intra-4</guid>
      <content:encoded>&lt;p&gt;Texte.&lt;/p&gt;&lt;img src="/mesure/pixel.gif" width="1" height="1"/&gt;&lt;img src="illustration.jpg"/&gt;</content:encoded>
    </item>
    <item>
      <title>Aucune image</title>
      <link>https://intranet.exemple.fr/actu/5</link>
      <guid isPermaLink="false">intra-5</guid>
      <description>Une brève, sans illustration.</description>
    </item>
  </channel>
</rss>
"""
