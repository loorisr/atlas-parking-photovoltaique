# Atlas parking photovoltaïque

Prototype : quels parkings de France métropolitaine sont probablement concernés par l'obligation d'ombrières solaires, et que pourraient-ils produire ?

La carte montre les parkings de surface de 500 m² et plus, colorés selon leur échéance. Chaque fiche donne la puissance, la production et les places ombragées, avec un curseur pour choisir la part du parking à couvrir.

**[Ouvrir l'atlas](https://loorisr.github.io/atlas-parking-photovoltaique/)**

![Carte de France des parkings probablement concernés, colorés selon leur échéance](site/apercu.jpg)

![Fiche du parking de la Grande Motte, à Tignes, avec une implantation type d'ombrières](captures/fiche.jpg)

Deux précisions cohabitent :

| | Estimation haute | Calcul complet |
|---|---|---|
| Où | toute la métropole | Ain, Alpes-Maritimes, Bouches-du-Rhône, Isère, Paris, Rhône, Savoie et Haute-Savoie, pour l'instant |
| Arbres, bâtiments voisins, ombrières déjà posées | ignorés | lus dans le relevé laser LiDAR HD |
| Ombre des montagnes | oui (Copernicus GLO-30) | oui (BD ALTI, puis GLO-30) |
| Ensoleillement | ERA5, 2012 à 2021 | SARAH-3, 2014 à 2023 |
| Files dessinées sur la carte | non | oui |

Dans ces huit départements, l'estimation haute dépasse le calcul complet de 12 % au total. L'écart est de 4 % pour un parking médian, et de plus de 20 % pour un parking sur quatre. Il va de 6 % dans l'Ain à 17 % dans les Alpes-Maritimes, et atteint 44 % à Paris, où immeubles et arbres sont proches (57 parkings seulement).

Le relevé laser manque autour de quelques sites, comme Cadarache : 16 parkings des Bouches-du-Rhône sont donc calculés avec un relevé absent ou incomplet, et leur fiche le signale.

## Voir le site

Le site est publié sur <https://loorisr.github.io/atlas-parking-photovoltaique/> à chaque envoi sur `main`, si GitHub Pages est activé (Settings → Pages → Source : GitHub Actions).

Il est fait de fichiers statiques, sans étape de construction. Pour l'ouvrir depuis une copie du dépôt :

```bash
python3 -m http.server --directory site 8000
```

puis ouvrez <http://localhost:8000>. Les photos aériennes et la recherche d'adresse viennent des services de l'IGN : il faut une connexion.

## Refaire le calcul

```bash
cd outil
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
atlas-parking france                       # estimation haute, toute la métropole
atlas-parking france --departements 74 2A  # ces départements seulement
atlas-parking territoires/savoie.toml      # calcul complet d'un département
```

Chaque commande écrit un fichier par département dans `site/data/dep/`, puis refait l'index `site/data/france.json`. Un calcul complet n'est jamais remplacé par une estimation haute. Pour passer un autre département au calcul complet, copiez `territoires/savoie.toml` et changez le département.

Les téléchargements restent dans `outil/cache` : un calcul interrompu reprend où il en était. Pour la France, comptez environ 6,5 Go de cache, surtout du relief.

Le climat, le relief, les relevés laser et le calcul des ombres viennent de l'outil de [l'atlas des toits](https://github.com/loorisr/atlas-toit-photovoltaique), installé à une version précise (voir `outil/pyproject.toml`).

## Méthode du calcul complet

1. **Contours** : parkings de la BD TOPO de l'IGN, sans les parkings souterrains ou couverts. Pour un parking sur trois, l'IGN ne donne qu'un point. L'outil prend alors le contour OpenStreetMap qui contient ce point, ou qui passe à moins de 10 m. Il ajoute aussi les parkings OpenStreetMap de plus de 1 500 m² que l'IGN ignore. Il écarte les parkings souterrains, en étage, couverts ou au bord d'une rue, et réunit les contours OpenStreetMap qui se touchent.
2. **Occupation** : le relevé laser LiDAR HD au pas de 50 cm sépare ce qui dépasse 3 m en deux groupes. Une surface lisse de 30 m² ou plus est un toit (ombrière, auvent, bâtiment) ; le reste est compté comme arbre.
3. **Implantation** : des files de places de 2,5 × 5 m, dos à dos, séparées par des allées de 6 m. L'outil essaie les directions des grands côtés du parking et tous les décalages. Une place où une voiture était garée pendant le relevé compte double, ce qui aide à retrouver les vraies rangées.
4. **Production** : ombrières à 4 m du sol, penchées de 10°, 210 Wc par m², 20 % de pertes. L'ombre des arbres, des bâtiments et des montagnes est calculée place par place.
5. **Échéance** : d'après la seule surface du contour, selon l'article 40 de la loi APER. 1er juillet 2026 à partir de 10 000 m², 1er juillet 2028 au-dessus de 1 500 m². Ce sont les échéances de base : le site signale le report possible, mais ne sait pas qui l'a obtenu (voir *Report des échéances*).

## Report des échéances

Depuis la loi n° 2025-1129 du 26 novembre 2025, dite loi Huwart, le propriétaire peut obtenir un report s'il signe un contrat d'engagement avec acompte, puis un bon de commande :

| Surface | Échéance de base | Échéance reportée | Contrat au plus tard le | Commande avant le |
|---|---|---|---|---|
| 10 000 m² et plus | 1er juillet 2026 | 1er janvier 2028 | 30 juin 2026 | 31 décembre 2026 |
| plus de 1 500 m², moins de 10 000 m² | 1er juillet 2028 | 1er janvier 2030 | 30 juin 2027 | 31 décembre 2027 |

Les panneaux doivent respecter les critères du décret n° 2026-842 du 7 septembre 2026. Sources : [Seban Avocats](https://www.seban-associes.avocat.fr/solarisation-des-parcs-de-stationnement-exterieurs-precisions-sur-les-conditions-permettant-le-report-des-echeances/) et [CMS](https://cms.law/en/fra/legal-updates/obligation-de-solarisation-des-parkings-exterieurs-les-conditions-du-report-des-echeances-precisees).

## Limites

- **« Probablement concerné » n'est pas un avis juridique.** La surface de la loi exclut les espaces verts et les zones de livraison, et peut réunir des contours voisins. Les parkings en concession suivent la date de leur contrat. Des reports et des dispenses existent.
- Le tracé réel des places n'est pas connu : l'implantation est indicative.
- Un auvent sans panneaux ressemble à une ombrière solaire, un poids lourd garé peut passer pour un arbre, et un parking en étage pour un toit. Un contour couvert à plus de 60 % est écarté.
- Les très grands contours sont souvent des aires de stockage (véhicules neufs, camions, terminal de port), que la loi ne vise pas forcément.
- Certains contours de la BD TOPO sont anciens : un bâtiment a pu remplacer une partie du parking.
- Le budget, le raccordement, la neige et le sol ne sont pas étudiés.
- 30 882 parkings n'ont pas de vrai contour dans la BD TOPO : un simple carré de 25 m². OpenStreetMap en donne un à environ 18 600 d'entre eux, dont 15 267 font 500 m² ou plus et sont sur le site. Les autres manquent.
- 47 736 parkings de plus de 1 500 m² viennent seulement d'OpenStreetMap. Les parkings en herbe ou fermés n'ont pas été ajoutés, quand OpenStreetMap le précise. En dessous de cette taille, un parking que l'IGN ignore manque sur le site.
- OpenStreetMap ne dit pas toujours à quoi sert un parking : résidence privée, dépôt de camions, pré ouvert lors d'événements. La loi peut ne pas s'appliquer.
- Deux contours OpenStreetMap qui se touchent sont comptés comme un seul parking, même s'ils ont deux propriétaires. Dès qu'un espace les sépare, ils restent distincts.
- Certains contours englobent un bâtiment. En Savoie, le relevé laser y trouve un toit sur 2 % de la surface, comme dans les contours de l'IGN.
- Quand l'IGN et OpenStreetMap dessinent le même parking, la surface est presque la même en général : le rapport médian est de 0,99, et la moitié des cas se situe entre 0,86 et 1,12.
- ERA5 a une maille de 25 km. Dans les Alpes, il s'écarte du satellite de moins de 5 % en sept points sur huit, et de 10 % au plus.

## Tests

```bash
(cd outil && pytest -q)
(cd site && node --test)
```

## Licence

[CC BY-NC-SA 4.0](LICENSE) pour le code, comme l'atlas des toits. Les données de `site/data` contiennent des contours © les contributeurs d'[OpenStreetMap](https://www.openstreetmap.org/copyright) : elles sont sous licence [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/), qui permet leur réutilisation, même commerciale. Les bibliothèques de `site/vendor` gardent leur propre licence.
