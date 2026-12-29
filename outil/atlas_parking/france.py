"""Première estimation pour toute la France, sans relevé laser.

On garde le contour des parkings, l'implantation type, l'ensoleillement ERA5 et l'ombre des montagnes. Les arbres, les
bâtiments voisins et les ombrières déjà posées sont ignorés : c'est une estimation haute. Un département calculé
avec le relevé laser remplace la sienne.
"""

from __future__ import annotations

import multiprocessing
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

import numpy as np
import shapely
from cadastre_solaire import calcul as toits
from cadastre_solaire import noyaux, soleil, sources
from cadastre_solaire.config import Parametres
from shapely.geometry import shape

from . import calcul, donnees, ensoleillement, ombrieres, osm, publication, relief
from .ombrieres import PAS

ANNEES = (2012, 2021)  # dix ans ; les fichiers annuels d'ERA5 s'arrêtent là
DEBUT_RELIEF = 300.0  # plus près, GLO-30 confond les arbres et les bâtiments avec le sol
DEPARTEMENTS = [f"{k:02d}" for k in range(1, 96) if k != 20] + ["2A", "2B"]

_e = None  # état partagé avec les processus fils par `fork`
_series: dict[int, dict[str, np.ndarray]] = {}


class Etat:
    def __init__(self, cache: Path, processus: int):
        self.p = Parametres()
        self.relief = relief.france(cache, processus)
        self.tables = tables(cache, processus)
        self.rayons = noyaux.rayons_proches(self.p.azimuts, self.p.marge_m)
        self.plat = np.zeros((3, 3), "f4")


# --- Climat ------------------------------------------------------------------


def _tables_point(k: tuple[int, int]) -> dict[str, np.ndarray]:
    i, j = k
    g, b = (np.concatenate([s[c][i, j] for s in _series.values()]).astype("f8") for c in ("g", "b"))
    t = np.concatenate([np.datetime64(f"{an}-01-01T00:00", "m") + np.arange(s["g"].shape[2]) * np.timedelta64(60, "m")
                        for an, s in _series.items()])
    # `tables_horaires` range chaque heure au mois de son début : la toute première appartient à l'année d'avant
    t, g, b = t[1:], g[1:], b[1:]
    d = {"t": t, "g": g, "b": b, "d": np.maximum(g - b, 0)}
    r = soleil.tables_horaires(d, float(ensoleillement.LATITUDES[i]), float(ensoleillement.LONGITUDES[j]))
    return {c: r[c].astype("f4") for c in ("direct_h", "diffus", "global_h")}


def tables(cache: Path, processus: int) -> dict[str, np.ndarray]:
    """Moyennes par mois et par heure UTC de chaque maille d'ERA5 : [latitude, longitude, mois, heure]."""
    global _series
    fichier = cache / f"era5-tables-{ANNEES[0]}-{ANNEES[1]}.npz"
    if not fichier.exists():
        _series = {an: ensoleillement.annee(cache, an) for an in range(ANNEES[0], ANNEES[1] + 1)}
        forme = (len(ensoleillement.LATITUDES), len(ensoleillement.LONGITUDES))
        with ProcessPoolExecutor(processus, mp_context=multiprocessing.get_context("fork")) as pool:
            points = list(pool.map(_tables_point, np.ndindex(forme), chunksize=20))
        _series = {}
        temporaire = fichier.with_suffix(".tmp.npz")
        np.savez(temporaire, **{c: np.stack([p[c] for p in points]).reshape(*forme, 12, 24) for c in points[0]})
        temporaire.replace(fichier)
    with np.load(fichier) as f:
        return {c: f[c] for c in f.files}


def climat(t: dict[str, np.ndarray], lat: float, lon: float) -> soleil.Climat:
    """Climat type d'un lieu, entre les quatre mailles voisines."""
    fi = (lat - ensoleillement.LATITUDES[0]) / ensoleillement.MAILLE
    fj = (lon - ensoleillement.LONGITUDES[0]) / ensoleillement.MAILLE
    i, j = int(fi), int(fj)
    u, v = fi - i, fj - j
    vide = np.zeros((12, 3, 24))  # les profils par type de jour ne servent qu'aux toits
    voisins = [{c: t[c][i + a, j + b] for c in t} | {"profil_direct": vide, "profil_diffus": vide}
               for a in (0, 1) for b in (0, 1)]
    return soleil.climat_type(voisins, np.array([(1 - u) * (1 - v), (1 - u) * v, u * (1 - v), u * v]), lat, lon)


# --- Un parking --------------------------------------------------------------


def estimer(etat: Etat, parking: dict) -> dict:
    """Places qui tiennent et ensoleillement, sans obstacle proche."""
    geo = parking["geo"]
    centre = geo.representative_point()
    lon, lat = toits.VERS_WGS84.transform(centre.x, centre.y)
    lieu = toits.Commune("", geo, lat, lon, climat(etat.tables, lat, lon))
    x0, y0, lignes, colonnes = donnees.fenetre(geo, 1)
    gx, gy = np.meshgrid(x0 + np.arange(colonnes) * PAS, y0 - np.arange(lignes) * PAS)
    shapely.prepare(geo)
    dedans, vide = shapely.contains_xy(geo, gx, gy), np.zeros((lignes, colonnes), bool)
    pose = ombrieres.disposer(ombrieres.Occupation(dedans, vide, vide, vide), geo, x0, y0)
    sortie = {"id": parking["id"], "nom": parking["nom"], "genre": parking["genre"], "geo": geo,
              "osm": parking.get("osm", False), "surface": round(geo.area), "places": 0, "irr": 0}
    if not pose:
        return sortie
    p = etat.p
    vers = calcul.meilleure_pente(lieu.climat, pose["azimut"] + lieu.convergence, p.albedo)
    z, xg, yh, pas = etat.relief
    alt = float(z[int((yh - centre.y) / pas), int((centre.x - xg) / pas)]) + calcul.HAUTEUR_OMBRIERE
    loin = noyaux.horizon_lointain(z, xg, yh, pas, centre.x, centre.y, alt, p.azimuts, DEBUT_RELIEF,
                                   float(p.portee_relief_m))
    pente, a = np.tan(np.radians(calcul.INCLINAISON)), np.radians(vers - lieu.convergence)
    un = np.ones(1, int)
    mensuel = noyaux.irradiation(etat.plat, un, un, np.full(1, calcul.HAUTEUR_OMBRIERE),
                                 np.full(1, -pente * np.sin(a)), np.full(1, -pente * np.cos(a)), loin, *etat.rayons,
                                 *lieu.soleil, lieu.climat.diffus, lieu.climat.global_h, p.albedo)
    return sortie | {"places": sum(f[2] for f in pose["files"]), "irr": round(float(mensuel.sum())),
                     "vers": round(vers) % 360}


def _estimer(parking: dict) -> dict:
    return estimer(_e, parking)


# --- Toute la France ---------------------------------------------------------


def rattacher(parkings: list[dict], communes: list[tuple[str, object]]) -> list[str | None]:
    """Code de la commune qui contient la plus grande part de chaque parking, ou None hors du territoire."""
    contours = np.array([g for _, g in communes], object)
    geos = np.array([p["geo"] for p in parkings], object)
    n, k = shapely.STRtree(contours).query(geos, predicate="intersects")
    plusieurs = np.bincount(n, minlength=len(geos))[n] > 1
    part = np.ones(len(n))
    part[plusieurs] = shapely.area(shapely.intersection(geos[n[plusieurs]], contours[k[plusieurs]]))
    sortie: list[str | None] = [None] * len(geos)
    for q in np.argsort(part):  # la plus grande part passe en dernier
        sortie[n[q]] = communes[k[q]][0]
    return sortie


def executer(cache: Path, sortie: Path, processus: int, departements: list[str] | None = None) -> None:
    global _e
    voulus = departements or DEPARTEMENTS
    with ThreadPoolExecutor(4) as fils:  # toute la France, pour bien rattacher les parkings à cheval sur deux départements
        objets = [o for d in fils.map(lambda d: sources.communes(cache, [d], None, []), DEPARTEMENTS) for o in d]
    noms = {o["properties"]["code"]: o["properties"]["nom"] for o in objets}
    communes = [(o["properties"]["code"], shapely.make_valid(
        shapely.transform(shape(o["geometry"]), toits.VERS_L93.transform, interleaved=False))) for o in objets]
    tous = [p for p in osm.enrichir(donnees.parkings_france(cache), cache)
            if p["geo"].area >= calcul.SURFACE_MIN]
    codes = rattacher(tous, communes)
    retenus = [p | {"commune": c} for p, c in zip(tous, codes) if c and publication.departement(c) in voulus]
    print(f"{len(retenus)} parkings de {calcul.SURFACE_MIN:.0f} m² ou plus dans {len(voulus)} départements", flush=True)
    _e = Etat(cache, processus)
    print("  climat et relief prêts", flush=True)
    _estimer(retenus[0])  # compile les boucles avant que les autres processus ne les lisent
    with ProcessPoolExecutor(processus, mp_context=multiprocessing.get_context("fork")) as pool:
        resultats = publication.suivre("parkings", pool.map(_estimer, retenus, chunksize=50), len(retenus))
    resultats = [r | {"commune": p["commune"]} for r, p in zip(resultats, retenus)]
    publication.departements(resultats, communes, noms, sortie, "simple", ANNEES)
    publication.index(sortie, publication.noms_departements(cache))
