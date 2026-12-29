"""Ligne de commande : télécharge les données, calcule chaque parking et écrit les données du site."""

from __future__ import annotations

import argparse
import datetime
import json
import multiprocessing
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

import shapely
from cadastre_solaire import calcul as toits
from cadastre_solaire.__main__ import Projet
from cadastre_solaire.config import lire_territoire
from shapely.geometry import mapping

from . import calcul, donnees
from .ombrieres import PLACE

_ctx = None


def _calculer(parking: dict) -> dict | None:
    return calcul.traiter(_ctx, parking, *donnees.altitudes(_ctx.cache, parking, _ctx.p.marge_m))


def _suivre(titre: str, taches, total: int) -> list:
    debut, sortie = time.time(), []
    for n, r in enumerate(taches, 1):
        sortie.append(r)
        if n == total or n % max(total // 10, 1) == 0:
            print(f"  {titre} : {n}/{total} ({time.time() - debut:.0f} s)", flush=True)
    return sortie


def _wgs84(geo, precision: float):
    return shapely.set_precision(shapely.transform(geo, toits.VERS_WGS84.transform, interleaved=False), precision)


def executer(territoire: Path, cache: Path, sortie: Path, processus: int) -> None:
    global _ctx
    projet = Projet(lire_territoire(territoire), cache, sortie, processus)
    shapely.prepare(projet.union)
    retenus = [p for p in donnees.parkings(cache, projet.union.bounds)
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
            resultats = [enchainer(retenus[0]), *_suivre("parkings", fils.map(enchainer, retenus[1:]), len(retenus) - 1)]
    ecrire(projet, [r for r in resultats if r], sortie)


def ecrire(projet: Projet, resultats: list[dict], sortie: Path) -> None:
    noms = {o["properties"]["code"]: o["properties"]["nom"] for o in projet.objets}
    objets = []
    for r in sorted(resultats, key=lambda r: -r["surface"]):
        geo = r.pop("geo")
        point = _wgs84(geo.representative_point(), 1e-5)
        objets.append({
            "type": "Feature", "id": int(r["id"]), "geometry": mapping(_wgs84(geo, 1e-6)),
            "properties": {k: v for k, v in r.items() if k != "id"} | {"point": [round(point.x, 5), round(point.y, 5)]},
        })
    contour = _wgs84(projet.union.simplify(15), 1e-5)
    p = projet.t.parametres
    donnees_site = {
        "nom": projet.t.nom,
        "date": datetime.date.today().isoformat(),
        "bornes": [round(v, 4) for v in contour.bounds],
        "contour": mapping(contour),
        "communes": {c: noms[c] for c in sorted({r["commune"] for r in resultats})},
        "hypotheses": {"place": PLACE, "wc_m2": calcul.WC_PAR_M2, "inclinaison": calcul.INCLINAISON,
                       "ratio_performance": p.ratio_performance, "annees": [p.annee_debut, p.annee_fin]},
        "parkings": {"type": "FeatureCollection", "features": objets},
    }
    sortie.mkdir(parents=True, exist_ok=True)
    fichier = sortie / "parkings.json"
    fichier.write_text(json.dumps(donnees_site, ensure_ascii=False, separators=(",", ":")), encoding="utf8")
    print(f"  {fichier} : {len(objets)} parkings, {fichier.stat().st_size / 1e6:.1f} Mo")


def main(arguments: list[str] | None = None) -> None:
    a = argparse.ArgumentParser(prog="atlas-parking", description=__doc__)
    a.add_argument("territoire", type=Path, help="fichier .toml du territoire")
    a.add_argument("--cache", type=Path, default=Path("cache"))
    a.add_argument("--sortie", type=Path, default=Path("../site/data"), help="dossier de données du site")
    a.add_argument("--processus", type=int, default=multiprocessing.cpu_count())
    o = a.parse_args(arguments)
    executer(o.territoire, o.cache, o.sortie, o.processus)


if __name__ == "__main__":
    main()
