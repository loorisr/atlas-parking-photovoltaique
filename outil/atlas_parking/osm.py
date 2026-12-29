"""Contours d'OpenStreetMap, pour les parkings que la BD TOPO réduit à un point.

Ils sont lus dans Overture Maps, qui recopie OpenStreetMap chaque mois sur AWS : on ne télécharge que la France.
"""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import shapely
from cadastre_solaire import calcul as toits

SEAU = "overturemaps-us-west-2/release"
CADRE = (-5.3, 41.2, 9.7, 51.2)
DISTANCE = 10.0  # mètres entre le point de l'IGN et le contour ; au-delà, les rencontres dues au hasard augmentent
DOUBLON = 0.2  # part d'un contour déjà couverte par un parking dessiné par l'IGN
# En sous-sol, en étage, couvert ou au bord de la rue : pas un parc de stationnement extérieur
EXCLUS = {"underground", "multi-storey", "rooftop", "garage_boxes", "carports", "sheds",
          "street_side", "lane", "layby", "on_kerb", "half_on_kerb"}


def exterieur(attributs: dict[str, str]) -> bool:
    return (attributs.get("parking") not in EXCLUS and attributs.get("covered") != "yes"
            and attributs.get("location") != "underground")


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
    return objets.to_table(["geometry", "source_tags"], filter=(
        (pc.field("class") == "parking") & (pc.field("bbox", "xmin") < est) & (pc.field("bbox", "xmax") > ouest)
        & (pc.field("bbox", "ymin") < nord) & (pc.field("bbox", "ymax") > sud)))


def contours(cache: Path) -> tuple[np.ndarray, np.ndarray]:
    """Tous les parkings dessinés dans OpenStreetMap en Lambert 93, et lesquels sont à l'air libre."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    fichier = cache / "parkings" / "osm.parquet"
    if not fichier.exists():
        t = _telecharger()
        geos = shapely.from_wkb(t["geometry"].to_numpy())
        surface = shapely.get_dimensions(geos) == 2
        geos = shapely.transform(geos[surface], toits.VERS_L93.transform, interleaved=False)
        libre = [exterieur(dict(a or [])) for a, s in zip(t["source_tags"].to_pylist(), surface) if s]
        fichier.parent.mkdir(parents=True, exist_ok=True)
        temporaire = fichier.with_suffix(".tmp")
        pq.write_table(pa.table({"geo": shapely.to_wkb(geos), "libre": libre}), temporaire)
        temporaire.replace(fichier)
    t = pq.read_table(fichier)
    return shapely.from_wkb(t["geo"].to_numpy()), t["libre"].to_numpy()


def completer(parkings: list[dict], geos: np.ndarray, libre: np.ndarray) -> list[dict]:
    """Remplace le carré des parkings « fictifs » par leur contour OpenStreetMap, et retire ceux qui n'en ont pas."""
    dessines = [p for p in parkings if not p["fictif"]]
    # Quand plusieurs points tombent dans le même contour, on garde celui qui porte un nom
    fictifs = sorted((p for p in parkings if p["fictif"]), key=lambda p: not p["nom"])
    if not fictifs or not len(geos):
        return dessines
    n, k = shapely.STRtree(geos).query_nearest(shapely.centroid([p["geo"] for p in fictifs]), max_distance=DISTANCE,
                                               all_matches=False)
    n, k = n[libre[k]], k[libre[k]]
    k, premier = np.unique(k, return_index=True)
    trouves = shapely.make_valid(geos[k])
    connus = np.array([p["geo"] for p in dessines], object)
    a, b = shapely.STRtree(connus).query(trouves, predicate="intersects")
    commun = np.bincount(a, shapely.area(shapely.intersection(trouves[a], connus[b])), minlength=len(k))
    nouveaux = commun <= DOUBLON * shapely.area(trouves)
    return dessines + [fictifs[i] | {"geo": g, "osm": True} for i, g in zip(n[premier][nouveaux], trouves[nouveaux])]
