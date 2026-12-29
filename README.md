# Atlas parking photovoltaïque

Prototype : quels parkings de Savoie sont probablement concernés par l'obligation d'ombrières solaires, et que pourraient-ils produire ?

La carte montre les parkings de surface de 500 m² et plus, colorés selon leur échéance. Chaque fiche donne la puissance, la production et les places ombragées, avec un curseur pour choisir la part du parking à couvrir.

## Voir le site

Le site est fait de fichiers statiques, sans étape de construction. Depuis une copie du dépôt :

```bash
python3 -m http.server --directory site 8000
```

puis ouvrez <http://localhost:8000>. Les photos aériennes et la recherche d'adresse viennent des services de l'IGN : il faut une connexion.

## Refaire le calcul

```bash
cd outil
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
atlas-parking territoires/savoie.toml
```

Le résultat est écrit dans `site/data/parkings.json`. Les téléchargements restent dans `outil/cache`, donc un calcul interrompu reprend où il en était. Pour un autre territoire, copiez `territoires/savoie.toml` et changez le département.

Le climat, le relief, les relevés laser et le calcul des ombres viennent de l'outil de [l'atlas des toits](https://github.com/loorisr/atlas-toit-photovoltaique), installé à une version précise (voir `outil/pyproject.toml`).

## Méthode

1. **Contours** : parkings de la BD TOPO de l'IGN, sans les parkings souterrains ou couverts.
2. **Occupation** : le relevé laser LiDAR HD au pas de 50 cm sépare ce qui dépasse 3 m en deux groupes. Une surface lisse de 30 m² ou plus est un toit (ombrière, auvent, bâtiment) ; le reste est compté comme arbre.
3. **Implantation** : des files de places de 2,5 × 5 m, dos à dos, séparées par des allées de 6 m. L'outil essaie les directions des grands côtés du parking et tous les décalages. Une place où une voiture était garée pendant le relevé compte double, ce qui aide à retrouver les vraies rangées.
4. **Production** : ombrières à 4 m du sol, penchées de 10°, 210 Wc par m², 20 % de pertes. L'ombre des arbres, des bâtiments et des montagnes est calculée place par place.
5. **Échéance** : d'après la seule surface du contour, selon l'article 40 de la loi APER. 1er juillet 2026 à partir de 10 000 m², 1er juillet 2028 au-dessus de 1 500 m².

## Limites

- **« Probablement concerné » n'est pas un avis juridique.** La surface de la loi exclut les espaces verts et les zones de livraison, et peut réunir des contours voisins. Les parkings en concession suivent la date de leur contrat. Des délais et des dispenses existent.
- Le tracé réel des places n'est pas connu : l'implantation est indicative.
- Un auvent sans panneaux ressemble à une ombrière solaire, un poids lourd garé peut passer pour un arbre, et un parking en étage pour un toit. Un contour couvert à plus de 60 % est écarté.
- Certains contours de la BD TOPO sont anciens : un bâtiment a pu remplacer une partie du parking.
- Le budget, le raccordement, la neige et le sol ne sont pas étudiés.
- La BD TOPO convient bien en Savoie. En Haute-Savoie, plus de la moitié de ses parkings ont un contour « fictif » : il faudra une autre source, par exemple OpenStreetMap.

## Tests

```bash
(cd outil && pytest -q)
(cd site && node --test)
```

## Licence

[CC BY-NC-SA 4.0](LICENSE), comme l'atlas des toits. Les bibliothèques de `site/vendor` gardent leur propre licence.
