"""Données propres aux parkings, en plus de celles de `cadastre_solaire` : contours et relevé laser autour de chacun."""

from __future__ import annotations

import json
import re
import zlib
from pathlib import Path

import numpy as np
import shapely
from cadastre_solaire import sources
from shapely.geometry import shape

COUCHE_TERRAIN = "IGNF_LIDAR-HD_MNT_ELEVATION.ELEVATIONGRIDCOVERAGE.LAMB93"
PAS = 0.5
BLOC = 25_000
EXCLUS = {"Parking souterrain", "Parking couvert"}


def parkings(cache: Path, emprise: tuple[float, float, float, float]) -> list[dict]:
    """Parkings de surface de la BD TOPO dans un rectangle Lambert 93, sans doublon."""
    trouves = {}
    for x in range(int(emprise[0] // BLOC), int(emprise[2] // BLOC) + 1):
        for y in range(int(emprise[1] // BLOC), int(emprise[3] // BLOC) + 1):
            for o in _bloc(cache, x, y):
                trouves[o["properties"]["cleabs"]] = o
    return _retenir(trouves)


def _retenir(trouves: dict[str, dict]) -> list[dict]:
    """Garde les parkings de surface en service, dans l'ordre de leur identifiant."""
    sortie = []
    for cle in sorted(trouves):
        a = trouves[cle]["properties"]
        if a["nature"] != "Parking" or a["nature_detaillee"] in EXCLUS or a["etat_de_l_objet"] != "En service":
            continue
        geo = shapely.make_valid(shapely.force_2d(shape(trouves[cle]["geometry"])))
        sortie.append({"id": str(int(re.sub(r"\D", "", cle))), "geo": geo, "nom": a["toponyme"] or "",
                       "genre": a["nature_detaillee"] or "", "fictif": bool(a["fictif"])})
    return sortie


def parkings_france(cache: Path) -> list[dict]:
    """Tous les parkings de surface de la métropole. Le filtre par nature évite les autres équipements."""
    fichier = cache / "parkings" / "france.json.z"
    if not fichier.exists():
        filtre = "nature='Parking' AND BBOX(geometrie,41,-5.5,51.5,10)"
        sources._ecrire(fichier, zlib.compress(json.dumps(_objets({"CQL_FILTER": filtre})).encode(), 6))
    return _retenir({o["properties"]["cleabs"]: o for o in json.loads(zlib.decompress(fichier.read_bytes()))})


def _bloc(cache: Path, x: int, y: int) -> list[dict]:
    fichier = cache / "parkings" / f"{x}_{y}.json.z"
    if not fichier.exists():
        cadre = f"{x * BLOC},{y * BLOC},{(x + 1) * BLOC},{(y + 1) * BLOC},EPSG:2154"
        leger = _objets({"BBOX": cadre})
        sources._ecrire(fichier, zlib.compress(json.dumps(leger).encode(), 6))
    return json.loads(zlib.decompress(fichier.read_bytes()))


def _objets(filtre: dict) -> list[dict]:
    """Équipements de transport de la BD TOPO, page par page, réduits aux attributs utiles."""
    gardes = ("cleabs", "nature", "nature_detaillee", "toponyme", "etat_de_l_objet", "fictif")
    objets = []
    while True:
        page = sources._get(sources.WFS, {
            "SERVICE": "WFS", "VERSION": "2.0.0", "REQUEST": "GetFeature",
            "TYPENAMES": "BDTOPO_V3:equipement_de_transport", "OUTPUTFORMAT": "application/json",
            "SRSNAME": "EPSG:2154", "SORTBY": "cleabs", "COUNT": 5000, "STARTINDEX": len(objets), **filtre,
        }).json()["features"]
        objets += [{"geometry": o["geometry"], "properties": {k: o["properties"].get(k) for k in gardes}} for o in page]
        if len(page) < 5000:
            return objets


def fenetre(geo, marge: int) -> tuple[float, float, int, int]:
    """(x, y) du centre du pixel en haut à gauche, puis (lignes, colonnes), sur la grille de l'IGN."""
    xa, ya, xb, yb = geo.bounds
    x0, y0 = np.floor(xa) - marge, np.ceil(yb) + marge
    return float(x0), float(y0), int((y0 - np.floor(ya) + marge) / PAS), int((np.ceil(xb) + marge - x0) / PAS)


def altitudes(cache: Path, p: dict, marge: int) -> tuple[np.ndarray, np.ndarray]:
    """Surface (arbres, bâtiments, véhicules) et terrain nu à 50 cm autour d'un parking ; -9999 si le relevé manque."""
    x0, y0, lignes, colonnes = fenetre(p["geo"], marge)
    cadre = (x0 - PAS / 2, y0 + PAS / 2 - lignes * PAS, x0 - PAS / 2 + colonnes * PAS, y0 + PAS / 2)
    sortie = []
    for nom, couche in (("surface", sources.COUCHE_MNS), ("terrain", COUCHE_TERRAIN)):
        fichier = cache / "parkings" / f"{p['id']}_{marge}_{nom}.z"
        if not fichier.exists():
            sources._stocker_altitudes(fichier, sources._altitudes(couche, *cadre, PAS))
        sortie.append(sources._lire_altitudes(fichier))
    return tuple(sortie)
