"""Ensoleillement horaire de toute la France, lu dans les archives ERA5 d'Open-Meteo sur AWS.

Les fichiers `.om` sont mondiaux (5 Go par an) mais découpés en blocs : on ne lit que ceux de la France. Aucune
clé ni limite de requêtes. ERA5 est moins fin que le satellite SARAH-3 (mailles de 25 km), mais complet et homogène.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import numpy as np

SEAU = "openmeteo/data/copernicus_era5"
CHAMPS = {"g": "shortwave_radiation", "b": "direct_radiation"}
MAILLE = 0.25
LATITUDES = np.arange(41.25, 51.5, MAILLE)
LONGITUDES = np.arange(-5.25, 10.0, MAILLE)
SIMULTANES = 30  # lignes lues en parallèle


async def _lire(champ: str, annee: int) -> np.ndarray:
    import fsspec
    from omfiles import OmFileReaderAsync

    fs = fsspec.filesystem("s3", anon=True, asynchronous=True, skip_instance_cache=True, client_kwargs={"region_name": "us-west-2"})
    lecteur = await OmFileReaderAsync.from_fsspec(fs, f"{SEAU}/{champ}/year_{annee}.om")
    i, j = round((LATITUDES[0] + 90) / MAILLE), round((LONGITUDES[0] + 180) / MAILLE)
    verrou = asyncio.Semaphore(SIMULTANES)

    async def ligne(k: int) -> np.ndarray:
        async with verrou:
            for essai in range(5):
                try:
                    return await lecteur.read_array((slice(i + k, i + k + 1), slice(j, j + len(LONGITUDES)), slice(None)))
                except Exception:  # coupure réseau : on recommence
                    if essai == 4:
                        raise
                    await asyncio.sleep(2 * (essai + 1))

    lignes = await asyncio.gather(*(ligne(k) for k in range(len(LATITUDES))))
    await (await fs.set_session()).close()
    return np.concatenate(lignes)


def annee(cache: Path, an: int) -> dict[str, np.ndarray]:
    """{"g": global, "b": direct horizontal} en W/m² moyens, [latitude, longitude, heure] ; heure de fin, UTC."""
    sortie = {}
    for cle, champ in CHAMPS.items():
        fichier = cache / "era5" / f"{champ}-{an}.npy"
        if not fichier.exists():
            fichier.parent.mkdir(parents=True, exist_ok=True)
            temporaire = fichier.with_suffix(".tmp.npy")
            np.save(temporaire, asyncio.run(_lire(champ, an)).astype("f2"))
            temporaire.replace(fichier)
        sortie[cle] = np.load(fichier)
    return sortie
