"""Contours d'OpenStreetMap : à la place des points de la BD TOPO, et pour les parkings qu'elle ignore.

Ils sont lus dans Overture Maps, qui recopie OpenStreetMap chaque mois sur AWS : on ne télécharge que la France.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import NamedTuple

import numpy as np
import shapely
from cadastre_solaire import calcul as toits
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from .publication import SEUIL

SEAU = "overturemaps-us-west-2/release"
CADRE = (-5.3, 41.2, 9.7, 51.2)
DISTANCE = 10.0  # mètres entre le point de l'IGN et le contour ; au-delà, les rencontres dues au hasard augmentent
CONTACT = 0.5  # mètres ; plus loin, deux contours voisins sont presque toujours deux parkings différents
DOUBLON = 0.2  # part commune à partir de laquelle deux contours montrent le même parking
# En sous-sol, en étage, couvert ou au bord de la rue : pas un parc de stationnement extérieur
EXCLUS = {"underground", "multi-storey", "rooftop", "garage_boxes", "carports", "sheds",
          "street_side", "lane", "layby", "on_kerb", "half_on_kerb"}


class Contours(NamedTuple):
    geo: np.ndarray  # Lambert 93
    libre: np.ndarray  # à l'air libre
    ferme: np.ndarray  # pré ouvert lors d'événements, ou accès interdit
    id: np.ndarray
    nom: np.ndarray


def exterieur(attributs: dict[str, str]) -> bool:
    return (attributs.get("parking") not in EXCLUS and attributs.get("covered") != "yes"
            and attributs.get("building", "no") == "no" and attributs.get("location") != "underground")


def ferme(attributs: dict[str, str]) -> bool:
    return attributs.get("surface") == "grass" or attributs.get("access") == "no"


def numero(objet: str) -> int:
    """Identifiant d'un objet OpenStreetMap (« w123@4 »), hors de la plage de ceux de l'IGN."""
    return {"w": 1, "r": 2}[objet[0]] * 10**10 + int(objet[1:].split("@")[0])


def _telecharger():
    import pyarrow.compute as pc
    import pyarrow.dataset as ds
    from pyarrow import fs

    seau = fs.S3FileSystem(anonymous=True, region="us-west-2", proxy_options=os.environ.get("HTTPS_PROXY"))
    # Les anciennes éditions sont effacées au bout de deux mois : on prend la dernière
    edition = max(f.path for f in seau.get_file_info(fs.FileSelector(SEAU)) if f.type == fs.FileType.Directory)
    print(f"  contours OpenStreetMap : Overture Maps {edition.rsplit('/', 1)[1]}", flush=True)
    ouest, sud, est, nord = CADRE
    objets = ds.dataset(f"{edition}/theme=base/type=infrastructure/", filesystem=seau, format="parquet")
    return objets.to_table({
        "geometry": pc.field("geometry"), "source_tags": pc.field("source_tags"), "nom": pc.field("names", "primary"),
        "objet": pc.struct_field(pc.list_element(pc.field("sources"), 0), "record_id"),
    }, filter=((pc.field("class") == "parking") & (pc.field("bbox", "xmin") < est) & (pc.field("bbox", "xmax") > ouest)
               & (pc.field("bbox", "ymin") < nord) & (pc.field("bbox", "ymax") > sud)))


def regrouper(c: Contours) -> Contours:
    """Réunit les parkings à l'air libre qui se touchent. Le plus grand morceau donne son identifiant au groupe."""
    libres, autres = np.flatnonzero(c.libre), np.flatnonzero(~c.libre)
    libres = libres[np.argsort(-shapely.area(c.geo[libres]), kind="stable")]
    geos = c.geo[libres]
    a, b = shapely.STRtree(geos).query(geos, predicate="dwithin", distance=CONTACT)
    _, groupe = connected_components(coo_matrix((np.ones(len(a), bool), (a, b)), shape=(len(geos),) * 2), directed=False)
    ordre = np.argsort(groupe, kind="stable")  # dans chaque groupe, du plus grand au plus petit
    membres = np.split(ordre, np.flatnonzero(np.diff(groupe[ordre])) + 1) if len(ordre) else []
    noms = c.nom[libres]
    premiers = np.concatenate([libres[[m[0] for m in membres]], autres]).astype(int)
    reunis = [geos[m[0]] if len(m) == 1 else shapely.union_all(geos[m]) for m in membres]
    nommes = [next((noms[i] for i in m if noms[i]), "") for m in membres]
    return Contours(np.array([*reunis, *c.geo[autres]], object), c.libre[premiers], c.ferme[premiers], c.id[premiers],
                    np.array([*nommes, *c.nom[autres]], object))


def contours(cache: Path) -> Contours:
    """Tous les parkings dessinés dans OpenStreetMap."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    fichier = cache / "parkings" / "openstreetmap.parquet"
    if not fichier.exists():
        t = _telecharger()
        geos = shapely.from_wkb(t["geometry"].to_numpy())
        surface = shapely.get_dimensions(geos) == 2
        t, geos = t.filter(pa.array(surface)), geos[surface]
        attributs = [dict(a or []) for a in t["source_tags"].to_pylist()]
        c = regrouper(Contours(
            shapely.make_valid(shapely.transform(geos, toits.VERS_L93.transform, interleaved=False)),
            np.array([exterieur(a) for a in attributs], bool), np.array([ferme(a) for a in attributs], bool),
            np.array([numero(o) for o in t["objet"].to_pylist()], np.int64),
            np.array([n or "" for n in t["nom"].to_pylist()], object)))
        fichier.parent.mkdir(parents=True, exist_ok=True)
        temporaire = fichier.with_suffix(".tmp")
        pq.write_table(pa.table(c._asdict() | {"geo": shapely.to_wkb(c.geo)}), temporaire)
        temporaire.replace(fichier)
    t = pq.read_table(fichier)
    return Contours(shapely.from_wkb(t["geo"].to_numpy()), *(t[k].to_numpy() for k in Contours._fields[1:]))


def _connus(geos: np.ndarray, parkings: list[dict]) -> np.ndarray:
    """Contours qui montrent un parking déjà dans la liste. La part commune se mesure sur le plus petit des deux."""
    autres = np.array([p["geo"] for p in parkings], object)
    a, b = shapely.STRtree(autres).query(geos, predicate="intersects")
    commun = shapely.area(shapely.intersection(geos[a], autres[b]))
    sortie = np.zeros(len(geos), bool)
    sortie[a[commun > DOUBLON * np.minimum(shapely.area(geos[a]), shapely.area(autres[b]))]] = True
    return sortie


def completer(parkings: list[dict], c: Contours) -> list[dict]:
    """Remplace le carré des parkings « fictifs » par leur contour OpenStreetMap, et retire ceux qui n'en ont pas."""
    dessines = [p for p in parkings if not p["fictif"]]
    # Quand plusieurs points tombent dans le même contour, on garde celui qui porte un nom
    fictifs = sorted((p for p in parkings if p["fictif"]), key=lambda p: not p["nom"])
    if not fictifs or not len(c.geo):
        return dessines
    n, k = shapely.STRtree(c.geo).query_nearest(shapely.centroid([p["geo"] for p in fictifs]), max_distance=DISTANCE,
                                                all_matches=False)
    n, k = n[c.libre[k]], k[c.libre[k]]
    k, premier = np.unique(k, return_index=True)
    nouveaux = ~_connus(c.geo[k], dessines)
    return dessines + [fictifs[i] | {"geo": g, "osm": True} for i, g in zip(n[premier][nouveaux], c.geo[k][nouveaux])]


def ajouter(parkings: list[dict], c: Contours) -> list[dict]:
    """Ajoute les parkings de plus de 1 500 m² que l'IGN ne connaît pas du tout."""
    grands = np.flatnonzero(c.libre & ~c.ferme & (shapely.area(c.geo) > SEUIL))
    grands = grands[~_connus(c.geo[grands], parkings)]
    return parkings + [{"id": str(c.id[k]), "geo": c.geo[k], "nom": c.nom[k], "genre": "", "fictif": False, "osm": True}
                       for k in grands]


def enrichir(parkings: list[dict], cache: Path) -> list[dict]:
    c = contours(cache)
    return ajouter(completer(parkings, c), c)
