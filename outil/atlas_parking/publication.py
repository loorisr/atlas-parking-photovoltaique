"""Écriture des données du site : un fichier par département, et un index de toute la France."""

from __future__ import annotations

import datetime
import json
import time
from collections import defaultdict
from pathlib import Path

import numpy as np
import shapely
from cadastre_solaire import calcul as toits
from cadastre_solaire import sources
from cadastre_solaire.config import Parametres
from shapely.geometry import mapping, shape

from . import calcul
from .ombrieres import PLACE

SEUIL, GRAND, PART = 1500, 10000, 0.5  # article 40 de la loi APER, comme `LOI` dans site/regles.js


def suivre(titre: str, taches, total: int) -> list:
    debut, sortie = time.time(), []
    for n, r in enumerate(taches, 1):
        sortie.append(r)
        if n == total or n % max(total // 10, 1) == 0:
            print(f"  {titre} : {n}/{total} ({time.time() - debut:.0f} s)", flush=True)
    return sortie


def departement(commune: str) -> str:
    return commune[:3] if commune.startswith("97") else commune[:2]


def wgs84(geo, precision: float):
    return shapely.set_precision(shapely.transform(geo, toits.VERS_WGS84.transform, interleaved=False), precision)


def _json(fichier: Path, contenu: dict) -> None:
    fichier.parent.mkdir(parents=True, exist_ok=True)
    fichier.write_text(json.dumps(contenu, ensure_ascii=False, separators=(",", ":")), encoding="utf8")


def departements(resultats: list[dict], communes: list[tuple[str, object]], noms: dict[str, str], sortie: Path,
                 precision: str, annees: tuple[int, int]) -> None:
    """Écrit `dep/<code>.json`. Une estimation simple ne remplace jamais un calcul fait avec le relevé laser."""
    par_dep, contours = defaultdict(list), defaultdict(list)
    for r in resultats:
        par_dep[departement(r["commune"])].append(r)
    for code, geo in communes:
        contours[departement(code)].append(geo)
    for code, liste in sorted(par_dep.items()):
        fichier = sortie / "dep" / f"{code}.json"
        if precision == "simple" and fichier.exists() and json.loads(fichier.read_text("utf8"))["precision"] == "lidar":
            continue
        objets = []
        for r in sorted(liste, key=lambda r: -r["surface"]):
            point = wgs84(r["geo"].representative_point(), 1e-5)
            objets.append({
                "type": "Feature", "id": int(r["id"]), "geometry": mapping(wgs84(r["geo"], 1e-6)),
                "properties": {k: v for k, v in r.items() if k not in ("id", "geo")}
                | {"point": [round(point.x, 5), round(point.y, 5)]},
            })
        contour = wgs84(shapely.union_all(contours[code]).simplify(200), 1e-4)
        _json(fichier, {
            "code": code, "precision": precision, "date": datetime.date.today().isoformat(), "annees": list(annees),
            "bornes": [round(v, 4) for v in contour.bounds], "contour": mapping(contour),
            "communes": {c: noms[c] for c in sorted({r["commune"] for r in liste})},
            "parkings": {"type": "FeatureCollection", "features": objets},
        })


def moitie(p: dict, ratio: float) -> tuple[float, float]:
    """(kWc, kWh par an) en couvrant la moitié du parking, ou tout ce qui tient. Même règle que `simuler` sur le site."""
    m2 = PLACE[0] * PLACE[1]
    reste = min(p["places"], int(np.ceil(PART * p["surface"] / m2 - 1e-9)))
    kwc_place, kwc, kwh = m2 * calcul.WC_PAR_M2 / 1000, 0.0, 0.0
    for *_, n, irr in p.get("files") or [[p["places"], p["irr"]]]:
        n = min(n, reste)
        kwc, kwh, reste = kwc + n * kwc_place, kwh + n * kwc_place * irr * ratio, reste - n
    return kwc, kwh


def noms_departements(cache: Path) -> dict[str, str]:
    fichier = cache / "departements.json"
    if not fichier.exists():
        sources._ecrire(fichier, sources._get("https://geo.api.gouv.fr/departements", {"fields": "nom,code"}).content)
    return {d["code"]: d["nom"] for d in json.loads(fichier.read_bytes())}


def index(sortie: Path, noms: dict[str, str]) -> None:
    """Écrit `france.json` : un point par parking et le bilan de chaque département, d'après les fichiers présents."""
    ratio = Parametres().ratio_performance
    deps, points = [], []
    for fichier in sorted((sortie / "dep").glob("*.json")):
        d = json.loads(fichier.read_text("utf8"))
        n, kwc, kwh = [0, 0, 0], 0.0, 0.0
        for f in d["parkings"]["features"]:
            p = f["properties"]
            rang = 0 if p["surface"] >= GRAND else 1 if p["surface"] > SEUIL else 2
            n[rang] += 1
            if rang < 2:
                a, b = moitie(p, ratio)
                kwc, kwh = kwc + a, kwh + b
            points.append((p["surface"], f["id"], *p["point"], len(deps)))
        deps.append({"code": d["code"], "nom": noms[d["code"]], "precision": d["precision"], "date": d["date"],
                     "bornes": d["bornes"], "contour": d["contour"], "n": n, "mwc": round(kwc / 1000, 2),
                     "gwh": round(kwh / 1e6, 2)})
    # Contour d'ensemble, pour assombrir le reste de la carte ; la marge referme les jours entre départements simplifiés
    contour = shapely.union_all([shape(d["contour"]).buffer(0.004) for d in deps]).simplify(0.004)
    points.sort(key=lambda p: -p[0])
    s, i, lon, lat, k = map(list, zip(*points))
    _json(sortie / "france.json", {
        "date": max(d["date"] for d in deps), "departements": deps, "contour": mapping(shapely.set_precision(contour, 1e-3)),
        "hypotheses": {"place": PLACE, "wc_m2": calcul.WC_PAR_M2, "inclinaison": calcul.INCLINAISON,
                       "ratio_performance": ratio},
        "points": {"id": i, "lon": [round(v, 4) for v in lon], "lat": [round(v, 4) for v in lat], "surface": s, "dep": k},
    })
    print(f"  index : {len(points)} parkings, {len(deps)} départements, "
          f"{(sortie / 'france.json').stat().st_size / 1e6:.1f} Mo", flush=True)
