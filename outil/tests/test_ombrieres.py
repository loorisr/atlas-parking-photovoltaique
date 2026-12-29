import numpy as np
import pytest
import shapely
from atlas_parking import calcul, ombrieres
from atlas_parking.ombrieres import PAS, PLACE
from shapely import affinity


def scene(geo, marge=10):
    """Terrain plat à 300 m, avec le masque du parking."""
    xa, ya, xb, yb = geo.bounds
    x0, y0 = np.floor(xa) - marge, np.ceil(yb) + marge
    lignes, colonnes = int((y0 - np.floor(ya) + marge) / PAS), int((np.ceil(xb) + marge - x0) / PAS)
    x, y = np.meshgrid(x0 + np.arange(colonnes) * PAS, y0 - np.arange(lignes) * PAS)
    terrain = np.full(x.shape, 300.0, np.float32)
    return x0, y0, x, y, terrain, shapely.contains_xy(geo, x, y)


def places(pose):
    """Emprise de chaque file d'ombrières."""
    ux, uy, vx, vy = pose["axes"]
    for x, y, n in pose["files"]:
        a, b = n * PLACE[0], PLACE[1]
        yield n, shapely.Polygon([(x, y), (x + a * ux, y + a * uy), (x + a * ux + b * vx, y + a * uy + b * vy), (x + b * vx, y + b * vy)])


@pytest.mark.parametrize("angle", [0, 27, 90])
def test_un_rectangle_se_remplit_au_mieux_quelle_que_soit_son_orientation(angle):
    # 5 + 6 + 10 + 6 + 10 + 5 = 42 m en travers, soit six files de 24 places, avec un peu de jeu
    geo = affinity.rotate(shapely.box(1000, 2000, 1061, 2043), angle)
    x0, y0, _, _, terrain, dedans = scene(geo)
    pose = ombrieres.disposer(ombrieres.occupation(terrain, terrain, dedans), geo, x0, y0)
    total = sum(n for n, _ in places(pose))
    assert 0.9 * 6 * 24 <= total <= 6 * 24
    emprises = [e for _, e in places(pose)]
    for e in emprises:
        assert geo.buffer(0.8).contains(e)
    assert shapely.union_all(emprises).area == pytest.approx(sum(e.area for e in emprises), rel=1e-3)  # sans recouvrement


def test_les_arbres_et_les_ombrieres_existantes_sont_evites_et_distingues():
    geo = shapely.box(0, 0, 80, 60)
    x0, y0, x, y, terrain, dedans = scene(geo)
    surface = terrain.copy()
    toit = (x > 5) & (x < 35) & (y > 5) & (y < 15)
    surface[toit] += 4 + 0.1 * (y[toit] - 5)
    arbre = np.hypot(x - 60, y - 40) < 6
    surface[arbre] += 6 + np.random.default_rng(0).normal(0, 0.8, arbre.sum())
    occ = ombrieres.occupation(surface, terrain, dedans)
    assert occ.couvert.sum() * PAS**2 == pytest.approx(300, rel=0.1)
    assert occ.arbres.sum() * PAS**2 == pytest.approx(np.pi * 36, rel=0.1)
    assert not (occ.couvert & occ.arbres).any()
    pose = ombrieres.disposer(occ, geo, x0, y0)
    interdits = shapely.union_all([shapely.box(6, 6, 34, 14), shapely.Point(60, 40).buffer(4.5)])
    assert pose["files"]
    assert not any(e.intersection(interdits).area > 1 for _, e in places(pose))


def test_les_voitures_garees_fixent_le_sens_des_files():
    # Un carré n'a pas de sens préféré : seules les voitures le donnent
    geo = shapely.box(0, 0, 58, 58)
    x0, y0, x, y, terrain, dedans = scene(geo)
    for le_long, travers, attendu in ((x, y, 90), (y, x, 0)):
        surface = terrain.copy()
        voiture = (np.mod(le_long, 2.5) > 0.4) & (np.mod(le_long, 2.5) < 2.2) & (np.mod(travers - 8, 16) < 10) & dedans
        surface[voiture] += 1.5
        pose = ombrieres.disposer(ombrieres.occupation(surface, terrain, dedans), geo, x0, y0)
        assert pose["azimut"] % 180 == pytest.approx(attendu, abs=1)


def test_un_parking_trop_etroit_ne_recoit_rien():
    geo = shapely.box(0, 0, 200, 4)
    x0, y0, _, _, terrain, dedans = scene(geo)
    assert ombrieres.disposer(ombrieres.occupation(terrain, terrain, dedans), geo, x0, y0) is None


def test_un_terrain_inconnu_n_est_pas_un_obstacle():
    geo = shapely.box(0, 0, 60, 42)
    x0, y0, _, _, terrain, dedans = scene(geo)
    absent = np.full_like(terrain, -9999)
    occ = ombrieres.occupation(absent, terrain, dedans)
    assert not occ.couvert.any() and not occ.arbres.any()
    assert ombrieres.disposer(occ, geo, x0, y0)["files"]


def test_puissance_par_place():
    assert calcul.puissance(1) == pytest.approx(2.625)
