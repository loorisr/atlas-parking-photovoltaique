"""Relief de toute la France et de ses abords, pour l'ombre des montagnes : Copernicus DEM GLO-30, dépôt public sur AWS.

GLO-30 décrit le dessus des arbres et des bâtiments, lissé à 30 m : il ne vaut que pour les obstacles éloignés.
"""

from __future__ import annotations

import io
import itertools
import multiprocessing
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

import numpy as np
from cadastre_solaire import sources
from PIL import Image
from pyproj import Transformer

Image.MAX_IMAGE_PIXELS = None
PAS = 50.0
EMPRISE = (60_000, 6_000_000, 1_290_000, 7_160_000)  # Lambert 93 : métropole et 40 km autour
BLOC = 50_000


def _tuile(cache: Path, la: int, lo: int) -> Path:
    """Tuile d'un degré, gardée en entiers (mètres). Fichier vide en mer."""
    fichier = cache / "glo30" / f"{la}_{lo}.npy"
    if not fichier.exists():
        nom = f"Copernicus_DSM_COG_10_N{la:02d}_00_{'EW'[lo < 0]}{abs(lo):03d}_00_DEM"
        r = sources._get(f"{sources.COPERNICUS}/{nom}/{nom}.tif", {}, facultatif=True)
        z = np.zeros((0, 0), "i2") if r is None else np.round(np.asarray(Image.open(io.BytesIO(r.content)))).astype("i2")
        fichier.parent.mkdir(parents=True, exist_ok=True)
        temporaire = fichier.with_suffix(".tmp.npy")
        np.save(temporaire, z)
        temporaire.replace(fichier)
    return fichier


def _bloc(a: tuple[Path, float, float]) -> tuple[float, float, np.ndarray]:
    """Un carré de BLOC mètres, coin haut gauche (x, y), au plus proche voisin."""
    cache, x, y = a
    n = int(BLOC / PAS)
    gx, gy = np.meshgrid(x + (np.arange(n) + 0.5) * PAS, y - (np.arange(n) + 0.5) * PAS)
    lon, lat = Transformer.from_crs(2154, 4326, always_xy=True).transform(gx, gy)
    z = np.zeros((n, n), "i2")
    la0, lo0 = np.floor(lat).astype(int), np.floor(lon).astype(int)
    for la, lo in itertools.product(range(la0.min(), la0.max() + 1), range(lo0.min(), lo0.max() + 1)):
        ici = (la0 == la) & (lo0 == lo)
        if not ici.any():
            continue
        t = np.load(_tuile(cache, la, lo), mmap_mode="r")
        if t.size:
            i = np.minimum(((la + 1 - lat[ici]) * t.shape[0]).astype(int), t.shape[0] - 1)
            j = np.minimum(((lon[ici] - lo) * t.shape[1]).astype(int), t.shape[1] - 1)
            z[ici] = t[i, j]
    return x, y, z


def france(cache: Path, processus: int = 2) -> tuple[np.ndarray, float, float, float]:
    """(z, x_gauche, y_haut, pas), dans la forme attendue par `noyaux.horizon_lointain`."""
    xa, ya, xb, yb = EMPRISE
    fichier = cache / f"glo30-france-{PAS:.0f}m.npy"
    if not fichier.exists():
        with ThreadPoolExecutor(6) as fils:
            list(fils.map(lambda c: _tuile(cache, *c), itertools.product(range(40, 52), range(-7, 11))))
        temporaire = fichier.with_suffix(".tmp.npy")
        z = np.lib.format.open_memmap(temporaire, "w+", "i2", (int((yb - ya) / PAS), int((xb - xa) / PAS)))
        blocs = [(cache, float(x), float(y)) for x in range(xa, xb, BLOC) for y in range(yb, ya, -BLOC)]
        with ProcessPoolExecutor(processus, mp_context=multiprocessing.get_context("fork")) as pool:
            for x, y, b in pool.map(_bloc, blocs):
                i, j = int((yb - y) / PAS), int((x - xa) / PAS)
                ici = z[i:i + b.shape[0], j:j + b.shape[1]]
                ici[:] = b[:ici.shape[0], :ici.shape[1]]
        z.flush()
        temporaire.replace(fichier)
    return np.load(fichier, mmap_mode="r"), float(xa), float(yb), PAS
