"""Ligne de commande : télécharge les données, calcule chaque parking et écrit les données du site."""

from __future__ import annotations

import argparse
import multiprocessing
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

import shapely
from cadastre_solaire.__main__ import Projet
from cadastre_solaire.config import lire_territoire

from . import calcul, donnees, osm, publication

_ctx = None


def _calculer(parking: dict) -> dict | None:
    return calcul.traiter(_ctx, parking, *donnees.altitudes(_ctx.cache, parking, _ctx.p.marge_m))


def executer(territoire: Path, cache: Path, sortie: Path, processus: int) -> None:
    """Calcul complet d'un ou plusieurs départements, avec le relevé laser."""
    global _ctx
    projet = Projet(lire_territoire(territoire), cache, sortie, processus)
    shapely.prepare(projet.union)
    retenus = [p for p in osm.completer(donnees.parkings(cache, projet.union.bounds), *osm.contours(cache))
               if p["geo"].area >= calcul.SURFACE_MIN and projet.union.contains(p["geo"].representative_point())]
    print(f"{projet.t.nom} : {len(retenus)} parkings de {calcul.SURFACE_MIN:.0f} m² ou plus", flush=True)
    _ctx = projet.contexte
    print("  climat et relief prêts", flush=True)
    with ProcessPoolExecutor(processus, mp_context=multiprocessing.get_context("fork")) as pool:
        with ThreadPoolExecutor(3) as fils:
            # Les relevés arrivent en parallèle ; un parking est calculé dès que les siens sont là
            def enchainer(p):
                donnees.altitudes(cache, p, _ctx.p.marge_m)
                return pool.submit(_calculer, p).result()

            # Le premier compile les boucles avant que les autres processus ne les lisent
            resultats = [enchainer(retenus[0]),
                         *publication.suivre("parkings", fils.map(enchainer, retenus[1:]), len(retenus) - 1)]
    noms = {o["properties"]["code"]: o["properties"]["nom"] for o in projet.objets}
    p = projet.t.parametres
    publication.departements([r for r in resultats if r], projet.contours, noms, sortie, "lidar",
                             (p.annee_debut, p.annee_fin))
    publication.index(sortie, publication.noms_departements(cache))


def main(arguments: list[str] | None = None) -> None:
    a = argparse.ArgumentParser(prog="atlas-parking", description=__doc__)
    a.add_argument("territoire", help="fichier .toml d'un département à calculer avec le relevé laser, "
                                      "ou « france » pour l'estimation simplifiée de toute la métropole")
    a.add_argument("--cache", type=Path, default=Path("cache"))
    a.add_argument("--sortie", type=Path, default=Path("../site/data"), help="dossier de données du site")
    a.add_argument("--processus", type=int, default=multiprocessing.cpu_count())
    a.add_argument("--departements", nargs="*", help="avec « france » : ces départements seulement, par exemple 74 2A")
    o = a.parse_args(arguments)
    if o.territoire == "france":
        from . import france

        france.executer(o.cache, o.sortie, o.processus, o.departements)
    else:
        executer(Path(o.territoire), o.cache, o.sortie, o.processus)


if __name__ == "__main__":
    main()
