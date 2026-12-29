"""Ce qui occupe déjà un parking, et où des ombrières pourraient tenir.

Aucune base publique ne donne le tracé des places. On suppose la disposition la plus courante, deux files de places
dos à dos puis une allée, et on cherche l'orientation et le décalage qui en placent le plus. Les voitures visibles
dans le relevé laser départagent les solutions : une place où une voiture était garée compte double.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import shapely
from cadastre_solaire import noyaux
from scipy import ndimage

PAS = 0.5
PLACE = (2.5, 5.0)  # largeur et longueur d'une place, en mètres
ALLEE = 6.0
FILE_MIN = 4  # places qui se suivent, au moins : une ombrière plus courte n'a pas d'intérêt
HAUTEUR_OBSTACLE = 3.0  # au-dessus des voitures et de la plupart des fourgons
HAUTEUR_VOITURE = (0.9, 2.2)
TOIT_MIN_M2 = 30.0
ARBRE_MIN_M2 = 2.0
RUGOSITE_TOIT = 0.08  # écart au plan, en mètres : un toit est lisse, un arbre ne l'est pas
PENTE_TOIT = 0.36  # tangente de 20°


@dataclass
class Occupation:
    """Masques de pixels du parking."""

    dedans: np.ndarray
    couvert: np.ndarray  # ombrière, auvent ou bâtiment
    arbres: np.ndarray  # arbres, et quelques poids lourds garés pendant le relevé
    voitures: np.ndarray


def _grands(masque: np.ndarray, surface: float) -> np.ndarray:
    numero, n = ndimage.label(masque)
    if not n:
        return masque
    return (np.bincount(numero.ravel()) >= surface / PAS**2)[numero] & masque


def occupation(surface: np.ndarray, terrain: np.ndarray, dedans: np.ndarray) -> Occupation:
    connu = dedans & (surface > -500) & (terrain > -500)
    hauteur = np.where(connu, surface - terrain, 0)
    haut = hauteur > HAUTEUR_OBSTACLE
    pente, ecart = noyaux.plans_locaux(surface.astype(np.float64), haut)
    lisse = haut & (ecart < RUGOSITE_TOIT) & (np.hypot(pente[..., 0], pente[..., 1]) < PENTE_TOIT)
    # Les bords d'un toit ne sont pas lisses : on les lui rend
    couvert = ndimage.binary_dilation(_grands(lisse, TOIT_MIN_M2), iterations=2) & haut
    arbres = _grands(haut & ~couvert, ARBRE_MIN_M2)
    voitures = (hauteur > HAUTEUR_VOITURE[0]) & (hauteur < HAUTEUR_VOITURE[1])
    return Occupation(dedans, couvert, arbres, voitures)


def directions(geo) -> list[float]:
    """Directions (azimut de la carte, 0 à 180°) des grands côtés du parking, et leurs perpendiculaires."""
    bords = []
    for poly in shapely.get_parts(geo):
        d = np.diff(np.array(poly.exterior.simplify(1.0).coords)[:, :2], axis=0)
        bords += zip(np.degrees(np.arctan2(d[:, 0], d[:, 1])) % 90, np.hypot(*d.T))
    rect = np.array(shapely.minimum_rotated_rectangle(geo).exterior.coords)
    d = rect[1] - rect[0]
    choix = [float(np.degrees(np.arctan2(*d)) % 90)]
    for az, _ in sorted(bords, key=lambda b: -b[1]):
        if len(choix) < 4 and all(abs((az - c + 45) % 90 - 45) > 4 for c in choix):
            choix.append(float(az))
    return [c + q for c in choix for q in (0.0, 90.0)]


def _meilleures_files(libre: np.ndarray, voitures: np.ndarray):
    """Pour chaque ligne de départ, la meilleure suite de places d'une file. Renvoie (note, décalage, places retenues).

    Les tableaux sont dans le repère de la file : colonnes le long de la file, lignes en travers.
    """
    lu, lv = round(PLACE[0] / PAS), round(PLACE[1] / PAS)
    aire = lu * lv

    def fenetres(t):
        s = np.pad(t.astype(np.int32), ((1, 0), (1, 0))).cumsum(0).cumsum(1)
        return s[lv:, lu:] - s[:-lv, lu:] - s[lv:, :-lu] + s[:-lv, :-lu]

    bon = fenetres(libre) >= 0.95 * aire
    occupe = np.minimum(fenetres(voitures) / (0.6 * aire), 1)  # une voiture couvre environ 60 % de sa place
    lignes = bon.shape[0]
    note, decalage = np.zeros(lignes), np.zeros(lignes, int)
    retenues = [None] * lu
    for u in range(lu):
        b = bon[:, u::lu]
        # On ne garde que les suites d'au moins FILE_MIN places
        if b.shape[1] >= FILE_MIN:
            noyau = np.ones((1, FILE_MIN), bool)
            b = ndimage.binary_opening(np.pad(b, ((0, 0), (FILE_MIN, FILE_MIN))), noyau)[:, FILE_MIN:-FILE_MIN]
        else:
            b = np.zeros_like(b)
        n = (b * (1 + occupe[:, u::lu])).sum(1)
        mieux = n > note
        note[mieux], decalage[mieux] = n[mieux], u
        retenues[u] = b
    return note, decalage, retenues


def disposer(occ: Occupation, geo, x0: float, y0: float) -> dict | None:
    """Files d'ombrières possibles sur un parking.

    Renvoie l'azimut des files (repère de la carte) et, pour chaque suite de places, le coin de départ (x, y) et le
    nombre de places. Une place s'étend de 2,5 m le long de la file et de 5 m vers la droite de celle-ci.
    """
    libre = occ.dedans & ~occ.couvert & ~occ.arbres
    if libre.sum() * PAS**2 < FILE_MIN * PLACE[0] * PLACE[1]:
        return None
    ii, jj = np.nonzero(occ.dedans)
    xs, ys = x0 + jj * PAS, y0 - ii * PAS
    lv = round(PLACE[1] / PAS)
    periode = 2 * lv + round(ALLEE / PAS)
    meilleur = None
    for az in directions(geo):
        ux, uy = np.sin(np.radians(az)), np.cos(np.radians(az))  # le long de la file
        vx, vy = uy, -ux  # à sa droite
        u, v = xs * ux + ys * uy, xs * vx + ys * vy
        # Une demi-période de marge : une file peut commencer avant le bord
        u0, v0 = u.min() - 1, v.min() - 1
        nu, nv = int((u.max() - u0) / PAS) + 3, int((v.max() - v0) / PAS) + periode + 3
        gu, gv = u0 + np.arange(nu) * PAS, v0 + np.arange(nv)[:, None] * PAS
        gx, gy = gu * ux + gv * vx, gu * uy + gv * vy
        i, j = np.round((y0 - gy) / PAS).astype(int), np.round((gx - x0) / PAS).astype(int)
        ici = (i >= 0) & (j >= 0) & (i < libre.shape[0]) & (j < libre.shape[1])
        l_, v_ = np.zeros((nv, nu), bool), np.zeros((nv, nu), bool)
        l_[ici], v_[ici] = libre[i[ici], j[ici]], occ.voitures[i[ici], j[ici]]
        note, decalage, retenues = _meilleures_files(l_, v_)
        for depart in range(periode):
            lignes = np.concatenate([np.arange(depart, len(note), periode), np.arange(depart + lv, len(note), periode)])
            # La file qui précède la première paire peut aussi tenir contre le bord
            if depart + lv - periode >= 0:
                lignes = np.append(lignes, depart + lv - periode)
            total = note[lignes].sum()
            if total > 0 and (meilleur is None or total > meilleur[0] * 1.001):
                meilleur = (total, az, (ux, uy, vx, vy), u0, v0, lignes, decalage[lignes],
                            [retenues[decalage[k]][k] for k in lignes])
    if meilleur is None:
        return None
    _, az, (ux, uy, vx, vy), u0, v0, lignes, decalages, choix = meilleur
    files = []
    for k, u, b in zip(lignes, decalages, choix):
        bords = np.flatnonzero(np.diff(np.pad(b.astype(np.int8), 1)))
        for debut, fin in zip(bords[::2], bords[1::2]):
            a, c = u0 + (u - 0.5) * PAS + debut * PLACE[0], v0 + (k - 0.5) * PAS
            files.append((float(a * ux + c * vx), float(a * uy + c * vy), int(fin - debut)))
    return {"azimut": az, "axes": (ux, uy, vx, vy), "files": files}


def centres(pose: dict) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Centre (x, y) de chaque place couverte, et numéro de sa file."""
    ux, uy, vx, vy = pose["axes"]
    x, y, f = [], [], []
    for k, (xa, ya, n) in enumerate(pose["files"]):
        u, v = (np.arange(n) + 0.5) * PLACE[0], PLACE[1] / 2
        x.append(xa + u * ux + v * vx)
        y.append(ya + u * uy + v * vy)
        f.append(np.full(n, k))
    return np.concatenate(x), np.concatenate(y), np.concatenate(f)
