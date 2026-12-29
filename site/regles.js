// Règles de la loi et simulation d'un parking. Aucune dépendance au navigateur : testé avec `node --test`.

/** Article 40 de la loi APER, parkings extérieurs existants, surfaces en m². */
export const LOI = { seuil: 1500, grand: 10000, part: 0.5, partMixte: 0.175 };
const INCERTITUDE = 0.1; // écart possible entre le contour de la carte et la surface au sens de la loi

/** Catégorie d'échéance d'après la seule surface : « 2026 », « 2028 » ou « aucune ». */
export function echeance(surface) {
  if (surface >= LOI.grand) return "2026";
  return surface > LOI.seuil ? "2028" : "aucune";
}

const proche = (surface, seuil) => Math.abs(surface - seuil) <= INCERTITUDE * seuil;

/** Points qui peuvent changer la conclusion pour ce parking. Renvoie des clés, traduites en phrases par la page. */
export function reserves(p, hypotheses) {
  const cles = [];
  if (p.precision === "simple") cles.push("simple");
  if (proche(p.surface, LOI.seuil)) cles.push("seuil");
  if (proche(p.surface, LOI.grand)) cles.push("grand");
  if (p.arbres >= 50) cles.push("arbres");
  if (p.couvert >= 3) cles.push("couvert");
  // Un toit déjà en place compte s'il porte des panneaux : la place ne manque que si lui non plus ne suffit pas
  if (echeance(p.surface) !== "aucune" && partMax(p, hypotheses) + p.couvert / 100 < LOI.part) cles.push("place");
  if (p.releve < 90) cles.push("releve");
  return cles;
}

/** Une estimation sans relevé laser ne connaît ni arbres, ni toits, ni détail des files : le parking compte pour une seule. */
export function completer(p) {
  return { arbres: 0, couvert: 0, releve: 100, files: [[...p.point, p.places, p.irr]], ...p };
}

const surfacePlace = (hypotheses) => hypotheses.place[0] * hypotheses.place[1];

/** Part du parking que l'implantation proposée peut couvrir au plus. */
export function partMax(p, hypotheses) {
  return (p.places * surfacePlace(hypotheses)) / p.surface;
}

/** Nombre de places à couvrir pour atteindre une part du parking, dans la limite de ce qui tient. */
export function placesPour(p, part, hypotheses) {
  return Math.min(p.places, Math.ceil((part * p.surface) / surfacePlace(hypotheses) - 1e-9));
}

/** Files équipées pour un nombre de places : les mieux exposées d'abord, la dernière peut être partielle. */
export function filesEquipees(p, places) {
  const files = [];
  let reste = places;
  for (const [lon, lat, n, irr] of p.files) {
    if (reste <= 0) break;
    const pris = Math.min(n, reste);
    files.push([lon, lat, pris, irr]);
    reste -= pris;
  }
  return files;
}

/** Puissance (kWc), production (kWh par an) et part du parking pour un nombre de places couvertes. */
export function simuler(p, places, hypotheses) {
  const m2 = surfacePlace(hypotheses);
  const kwcPlace = (m2 * hypotheses.wc_m2) / 1000;
  const files = filesEquipees(p, places);
  const total = files.reduce((s, f) => s + f[2], 0);
  return {
    places: total,
    part: (total * m2) / p.surface,
    kwc: total * kwcPlace,
    kwh: files.reduce((s, f) => s + f[2] * f[3], 0) * kwcPlace * hypotheses.ratio_performance,
  };
}

/** Contour [lon, lat] d'une file d'ombrières. `axe` est l'azimut de la file, qui s'étend vers sa droite. */
export function contourFile([lon, lat, n], axe, hypotheses) {
  const phi = (lat * Math.PI) / 180;
  const mLat = 111132.95 - 559.85 * Math.cos(2 * phi);
  const mLon = 111412.88 * Math.cos(phi) - 93.5 * Math.cos(3 * phi);
  const a = (axe * Math.PI) / 180;
  const [large, long] = hypotheses.place;
  const point = (u, v) => [
    lon + (u * Math.sin(a) + v * Math.cos(a)) / mLon,
    lat + (u * Math.cos(a) - v * Math.sin(a)) / mLat,
  ];
  return [point(0, 0), point(n * large, 0), point(n * large, long), point(0, long), point(0, 0)];
}
