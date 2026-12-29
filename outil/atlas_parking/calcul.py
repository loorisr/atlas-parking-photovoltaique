"""Production possible d'un parking couvert d'ombrières."""

from __future__ import annotations

import numpy as np
import shapely
from cadastre_solaire import calcul as toits
from cadastre_solaire import noyaux, soleil

from . import donnees, ombrieres
from .ombrieres import PAS, PLACE

HAUTEUR_OMBRIERE = 4.0  # hauteur moyenne des panneaux au-dessus du sol
INCLINAISON = 10.0  # degrés
WC_PAR_M2 = 210  # panneaux de 450 Wc et 2 m², sur 93 % de l'ombrière
SURFACE_MIN = 500.0  # seuil de la loi pour un parking neuf ou refait


def meilleure_pente(climat, azimut_files: float, albedo: float) -> float:
    """Azimut géographique vers lequel pencher les ombrières : l'une des deux perpendiculaires aux files."""
    return max(((azimut_files + q) % 360 for q in (90, 270)),
               key=lambda a: soleil.plan_degage(climat, INCLINAISON, a, albedo).sum())


def traiter(ctx, parking: dict, surface: np.ndarray, terrain: np.ndarray) -> dict | None:
    """Résultat d'un parking, ou None s'il est hors du territoire ou couvert par un toit."""
    p, geo = ctx.p, parking["geo"]
    centre = geo.representative_point()
    communes = [ctx.communes[k] for k in ctx.arbre.query(geo, predicate="intersects")]
    if not communes:
        return None
    lieu = max(communes, key=lambda c: c.contour.intersection(geo).area)  # il peut être à cheval sur deux communes
    x0, y0, lignes, colonnes = donnees.fenetre(geo, p.marge_m)
    gx, gy = np.meshgrid(x0 + np.arange(colonnes) * PAS, y0 - np.arange(lignes) * PAS)
    shapely.prepare(geo)
    dedans = shapely.contains_xy(geo, gx, gy)
    occ = ombrieres.occupation(surface, terrain, dedans)
    n = max(int(dedans.sum()), 1)
    couvert, arbres = float(occ.couvert.sum() / n), float(occ.arbres.sum() / n)
    if couvert > 0.6:  # le contour est celui d'un bâtiment, pas d'un parking extérieur
        return None
    sortie = {
        "id": parking["id"], "commune": lieu.code, "nom": parking["nom"], "genre": parking["genre"], "geo": geo,
        "osm": parking.get("osm", False), "surface": round(geo.area), "couvert": round(100 * couvert), "arbres": round(100 * arbres),
        "releve": round(100 * float((surface[dedans] > -500).mean())) if dedans.any() else 0,
        "places": 0, "files": [], "mois": [0] * 12, "irr": 0,
    }
    pose = ombrieres.disposer(occ, geo, x0, y0)
    if not pose:
        return sortie
    x, y, file = ombrieres.centres(pose)
    i, j = np.round((y0 - y) / PAS).astype(int), np.round((x - x0) / PAS).astype(int)
    sol = terrain[i, j].astype(np.float64)
    if (sol < -500).any():  # relevé absent, par exemple autour d'un site sensible
        z, xg, yh, pas = ctx.relief
        sol[sol < -500] = (np.median(terrain[terrain > -500]) if (terrain > -500).any()
                           else z[int((yh - centre.y) / pas), int((centre.x - xg) / pas)])
    alt = sol + HAUTEUR_OMBRIERE
    vers = meilleure_pente(lieu.climat, pose["azimut"] + lieu.convergence, p.albedo)
    pente, a = np.tan(np.radians(INCLINAISON)), np.radians(vers - lieu.convergence)
    est, nord = np.full(len(x), -pente * np.sin(a)), np.full(len(x), -pente * np.cos(a))
    loin = noyaux.horizon_lointain(*ctx.relief, centre.x, centre.y, float(np.median(alt)), p.azimuts,
                                   float(p.marge_m), float(p.portee_relief_m))
    mensuel = noyaux.irradiation(surface.astype(np.float32), i, j, alt, est, nord, loin, *ctx.rayons, *lieu.soleil,
                                 lieu.climat.diffus, lieu.climat.global_h, p.albedo)
    annuel = mensuel.sum(1)
    par_file = np.bincount(file, annuel) / np.bincount(file)
    files = []
    for k in np.argsort(-par_file):  # les mieux exposées d'abord : le site équipe dans cet ordre
        xa, ya, nombre = pose["files"][k]
        lon, lat = toits.VERS_WGS84.transform(xa, ya)
        files.append([round(lon, 6), round(lat, 6), nombre, round(float(par_file[k]))])
    return sortie | {
        "places": len(x), "files": files, "mois": [round(float(v)) for v in mensuel.mean(0)],
        "irr": round(float(annuel.mean())), "axe": round((pose["azimut"] + lieu.convergence) % 360, 1),
        "vers": round(vers) % 360,
    }


def puissance(places: float) -> float:
    """kWc d'un nombre de places couvertes."""
    return places * PLACE[0] * PLACE[1] * WC_PAR_M2 / 1000
