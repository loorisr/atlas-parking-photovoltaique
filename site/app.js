import * as maplibre from "./vendor/maplibre-gl.mjs";
import { LOI, completer, contourFile, echeance, filesEquipees, partMax, placesPour, reserves, simuler } from "./regles.js";

const $ = (s) => document.querySelector(s);
// L'espace fine insécable de Intl manque dans la police : on prend l'espace insécable
const nombre = (v, d = 0) => new Intl.NumberFormat("fr-FR", { maximumFractionDigits: d, minimumFractionDigits: d })
  .format(v).replaceAll("\u202f", "\u00a0");
const GEOCODAGE = "https://data.geopf.fr/geocodage";
const TEINTES = { 2026: "#f0562b", 2028: "#ffc42e", aucune: "#b9b6c6" };
const ZOOM_CONTOUR = 13.5;
const METROPOLE = [-5.3, 41.2, 9.8, 51.2]; // l’IGN n’a pas d’image au-delà
const ORIENTATIONS = ["le nord", "le nord-est", "l’est", "le sud-est", "le sud", "le sud-ouest", "l’ouest", "le nord-ouest"];

const petitEcran = matchMedia("(max-width: 800px)");
const sansMouvement = matchMedia("(prefers-reduced-motion: reduce)");

let france; // index : départements et un point par parking
let hypotheses;
let carte;
let choisi = null;
let ouvert = null; // rang du département affiché dans le volet, ou null pour toute la France
const parkings = new Map(); // numéro → propriétés, pour les départements déjà chargés
const contours = []; // leurs contours, pour la carte
const departements = new Map(); // rang → promesse du fichier du département
let rangs; // Map : numéro → rang du département

async function lire(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url} : ${r.status}`);
  return r.json();
}

let effacement;
/** Message bref au-dessus de la page ; `durable` pour une erreur qui doit rester affichée. */
function annoncer(texte, durable = false) {
  clearTimeout(effacement);
  $("#message").textContent = texte;
  if (texte && !durable) effacement = setTimeout(() => { $("#message").textContent = ""; }, 5000);
}

// ---------------------------------------------------------------- Démarrage

async function demarrer() {
  try {
    france = await lire("data/france.json");
  } catch (e) {
    annoncer("Le fichier data/france.json manque. Lancez l’outil de calcul pour le produire.", true);
    throw e;
  }
  hypotheses = france.hypotheses;
  rangs = new Map(france.points.id.map((id, i) => [id, france.points.dep[i]]));
  afficherMethode();
  afficherTerritoire();
  creerCarte();
  brancherTerritoire();
  brancherRecherche();
  brancherFiche();
}

/** Charge un département, une seule fois : ses parkings, ses communes et ses contours pour la carte. */
function charger(rang) {
  if (!departements.has(rang)) {
    const lecture = lire(`data/dep/${france.departements[rang].code}.json`).then((d) => {
      for (const f of d.parkings.features) {
        const p = f.properties;
        p.echeance = echeance(p.surface);
        parkings.set(f.id, completer({ id: f.id, ...p, precision: d.precision, annees: d.annees, rang, nomCommune: d.communes[p.commune], forme: f.geometry }));
        contours.push({ type: "Feature", id: f.id, properties: { echeance: p.echeance, surface: p.surface }, geometry: f.geometry });
      }
      carte.getSource("parkings").setData({ type: "FeatureCollection", features: contours });
      return d;
    });
    lecture.catch(() => departements.delete(rang)); // un échec de réseau ne doit pas rester en mémoire
    departements.set(rang, lecture);
  }
  return departements.get(rang);
}

const ECHEC = "Ce département ne se charge pas. Vérifiez votre connexion, puis réessayez.";

function chiffres(cible, liste) {
  $(cible).innerHTML = liste.map(([v, u, l]) => `<div><dt>${l}</dt><dd>${v}${u ? ` <small>${u}</small>` : ""}</dd></div>`).join("");
}

const somme = (liste) => liste.reduce((a, b) => a + b, 0);
/** Production si chaque parking concerné couvre la moitié de sa surface, ou tout ce qui tient. */
const obligation = (p) => simuler(p, placesPour(p, LOI.part, hypotheses), hypotheses);

let lignes = []; // départements ou communes du volet : { nom, n, gwh, aller }

function afficherTerritoire(communes = []) {
  const deps = ouvert === null ? france.departements : [france.departements[ouvert]];
  const laser = deps.filter((d) => d.precision === "lidar");
  $("#retour-france").hidden = ouvert === null;
  $("#territoire").textContent = ouvert === null ? "Prototype, France métropolitaine" : `Prototype, ${deps[0].nom}`;
  document.title = `Atlas parking photovoltaïque – ${ouvert === null ? "France" : deps[0].nom}`;
  chiffres("#bilan", [
    [nombre(somme(deps.map((d) => d.n[0] + d.n[1]))), "", "parkings concernés"],
    ...puissance(somme(deps.map((d) => d.mwc))),
    ...energie(somme(deps.map((d) => d.gwh))),
  ]);
  $("#precision").textContent = laser.length === deps.length
    ? "Calculé avec le relevé laser : arbres, bâtiments voisins et ombrières déjà posées sont pris en compte."
    : `Estimation haute : les arbres, les bâtiments voisins et les ombrières déjà posées ne sont pas pris en compte${laser.length ? `, sauf dans ces départements : ${new Intl.ListFormat("fr").format(laser.map((d) => d.nom))}` : ""}.`;
  document.querySelectorAll("#filtres label").forEach((l, k) => {
    l.querySelector("i").style.background = TEINTES[l.querySelector("input").value];
    l.querySelector("b").textContent = nombre(somme(deps.map((d) => d.n[k])));
  });
  $("#quoi").textContent = ouvert === null ? "par département" : "par commune";
  lignes = ouvert === null
    ? deps.map((d, k) => ({ nom: d.nom, n: d.n[0] + d.n[1], gwh: d.gwh, aller: () => ouvrir(k) }))
    : communes;
  lignes = lignes.filter((l) => l.n).sort((a, b) => b.gwh - a.gwh);
  lister(lignes.length > 12 ? 8 : lignes.length);
  $("#plus").textContent = `Voir les ${lignes.length} ${ouvert === null ? "départements" : "communes"}`;
}

const puissance = (mwc) => [mwc >= 10000 ? [nombre(mwc / 1000, 1), "GWc", "installables"] : [nombre(mwc), "MWc", "installables"]];
const energie = (gwh) => [gwh >= 10000 ? [nombre(gwh / 1000, 1), "TWh", "par an"] : [nombre(gwh), "GWh", "par an"]];

function lister(visibles) {
  $("#communes").innerHTML = lignes.slice(0, visibles).map((c, i) => `<li><button type="button" data-ligne="${i}" style="--part:${(100 * c.gwh) / lignes[0].gwh}%">
    <span>${c.nom} <small>${nombre(c.n)} parking${c.n > 1 ? "s" : ""}</small></span><span>${nombre(c.gwh, c.gwh < 100 ? 1 : 0)}</span><i></i></button></li>`).join("");
  $("#plus").hidden = visibles >= lignes.length;
}

function parCommune(rang) {
  const communes = new Map();
  for (const p of parkings.values()) {
    if (p.rang !== rang || p.echeance === "aucune") continue;
    const c = communes.get(p.commune) ?? { nom: p.nomCommune, n: 0, gwh: 0, points: [] };
    c.n += 1;
    c.gwh += obligation(p).kwh / 1e6;
    c.points.push(p.point);
    communes.set(p.commune, c);
  }
  for (const c of communes.values()) c.aller = () => cadrer(boite(c.points), 50, 16);
  return [...communes.values()];
}

/** Affiche un département dans le volet. `bouger` cadre aussi la carte dessus. */
async function ouvrir(rang, bouger = true) {
  const [o, s, e, n] = france.departements[rang].bornes;
  if (bouger) cadrer([[o, s], [e, n]], 24);
  try {
    await charger(rang);
  } catch {
    annoncer(ECHEC);
    return;
  }
  ouvert = rang;
  noter("dep", france.departements[rang].code);
  carte.getSource("hors").setData(dehors(france.departements[rang].contour));
  afficherTerritoire(parCommune(rang));
}

function brancherTerritoire() {
  $("#plus").addEventListener("click", () => { lister(lignes.length); $("#communes li:nth-child(9) button").focus(); });
  $("#communes").addEventListener("click", (ev) => {
    const bouton = ev.target.closest("button");
    if (!bouton) return;
    if (petitEcran.matches) scrollTo({ top: 0 });
    lignes[bouton.dataset.ligne].aller();
  });
  $("#retour-france").addEventListener("click", () => {
    ouvert = null;
    noter("dep", null);
    carte.getSource("hors").setData(dehors(france.contour));
    afficherTerritoire();
    cadrer(boiteFrance(), 24);
    $("#contenu").focus({ preventScroll: true });
  });
}

function afficherMethode() {
  const date = new Date(france.date).toLocaleDateString("fr-FR", { day: "numeric", month: "long", year: "numeric" });
  $("#mise-a-jour").textContent = `Calcul du ${date}.`;
  $("[data-inclinaison]").textContent = `${nombre(hypotheses.inclinaison)}°`;
  $("[data-wc]").textContent = `${nombre(hypotheses.wc_m2)} Wc`;
  $("[data-pertes]").textContent = `${nombre((1 - hypotheses.ratio_performance) * 100)} %`;
}

// ---------------------------------------------------------------- Carte

function wmts(couche, format) {
  return "https://data.geopf.fr/wmts?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0&STYLE=normal&TILEMATRIXSET=PM"
    + `&LAYER=${couche}&FORMAT=${format}&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}`;
}

function creerCarte() {
  const [[o, s], [e, n]] = boiteFrance();
  const source = "© <a href='https://geoservices.ign.fr/'>IGN</a>, <a href='https://www.cmsaf.eu/'>EUMETSAT</a>, <a href='https://www.copernicus.eu/'>Copernicus</a>, contributeurs d’<a href='https://www.openstreetmap.org/copyright'>OpenStreetMap</a>";
  const vide = { type: "FeatureCollection", features: [] };
  const { id, lon, lat, surface } = france.points;
  const points = id.map((num, i) => ({
    type: "Feature", id: num, properties: { echeance: echeance(surface[i]), surface: surface[i] },
    geometry: { type: "Point", coordinates: [lon[i], lat[i]] },
  }));
  const limites = france.departements.map((d) => ({ type: "Feature", properties: {}, geometry: d.contour }));
  const teinte = ["match", ["get", "echeance"], "2026", TEINTES[2026], "2028", TEINTES[2028], TEINTES.aucune];
  const rayon = (min, max) => ["interpolate", ["linear"], ["sqrt", ["get", "surface"]], 22, min, 180, max];

  const ancre = new URLSearchParams(location.hash.slice(1)); // à lire avant de créer la carte, qui la réécrit
  carte = new maplibre.Map({
    container: "carte",
    hash: "carte",
    maxBounds: [[o - 1.5, s - 1], [e + 1.5, n + 1]],
    maxZoom: 21,
    pitchWithRotate: false,
    attributionControl: { compact: true },
    locale: {
      "NavigationControl.ZoomIn": "Zoomer", "NavigationControl.ZoomOut": "Dézoomer",
      "GeolocateControl.FindMyLocation": "Me localiser",
      "GeolocateControl.LocationNotAvailable": "Position indisponible",
      "AttributionControl.ToggleAttribution": "Afficher les sources",
    },
    style: {
      version: 8,
      sources: {
        photo: { type: "raster", tiles: [wmts("HR.ORTHOIMAGERY.ORTHOPHOTOS", "image/jpeg")], tileSize: 256, minzoom: 6, maxzoom: 19, bounds: METROPOLE, attribution: source },
        plan: { type: "raster", tiles: [wmts("GEOGRAPHICALGRIDSYSTEMS.PLANIGNV2", "image/png")], tileSize: 256, maxzoom: 19, bounds: METROPOLE, attribution: source },
        parkings: { type: "geojson", data: vide },
        points: { type: "geojson", data: { type: "FeatureCollection", features: points } },
        ombrieres: { type: "geojson", data: vide },
        hors: { type: "geojson", data: dehors(france.contour) },
        limites: { type: "geojson", data: { type: "FeatureCollection", features: limites } },
      },
      layers: [
        { id: "fond", type: "background", paint: { "background-color": "#16141c" } },
        {
          id: "photo", type: "raster", source: "photo",
          paint: {
            "raster-brightness-max": ["interpolate", ["linear"], ["zoom"], 12, 0.62, 15, 1],
            "raster-saturation": ["interpolate", ["linear"], ["zoom"], 12, -0.5, 15, 0],
          },
        },
        { id: "plan", type: "raster", source: "plan", layout: { visibility: "none" }, paint: { "raster-saturation": -0.7 } },
        { id: "hors", type: "fill", source: "hors", paint: { "fill-color": "#0f0c18", "fill-opacity": ["interpolate", ["linear"], ["zoom"], 11, 0.82, 15, 0.5] } },
        { id: "limites", type: "line", source: "limites", paint: { "line-color": "#ffffff", "line-opacity": ["interpolate", ["linear"], ["zoom"], 5, 0.35, 9, 0.7], "line-width": ["interpolate", ["linear"], ["zoom"], 5, 0.6, 9, 1.5] } },
        {
          id: "points", type: "circle", source: "points", maxzoom: ZOOM_CONTOUR,
          layout: { "circle-sort-key": ["get", "surface"] },
          paint: {
            "circle-color": teinte, "circle-stroke-color": "#16141c", "circle-stroke-width": ["interpolate", ["linear"], ["zoom"], 5, 0, 8, 1],
            "circle-radius": ["interpolate", ["linear"], ["zoom"], 4, rayon(0.15, 1.3), 5.5, rayon(0.4, 3), 8, rayon(1.5, 7), 13, rayon(4, 16)],
          },
        },
        {
          id: "parkings", type: "fill", source: "parkings", minzoom: ZOOM_CONTOUR,
          paint: { "fill-color": teinte, "fill-opacity": ["case", ["boolean", ["feature-state", "choisi"], false], 0.12, 0.5] },
        },
        {
          id: "contours", type: "line", source: "parkings", minzoom: ZOOM_CONTOUR,
          paint: { "line-color": ["case", ["boolean", ["feature-state", "choisi"], false], "#ffffff", teinte], "line-width": ["case", ["boolean", ["feature-state", "choisi"], false], 3, 1.5] },
        },
        { id: "ombrieres", type: "fill", source: "ombrieres", paint: { "fill-color": "#14213d", "fill-opacity": 0.85 } },
        { id: "cadres", type: "line", source: "ombrieres", paint: { "line-color": "#c9d6ea", "line-width": ["interpolate", ["linear"], ["zoom"], 16, 0.4, 20, 2] } },
      ],
    },
  });
  if (petitEcran.matches) carte.once("idle", () => { // laisse la place à la carte ; le bouton « i » la rouvre
    const mention = $(".maplibregl-ctrl-attrib");
    mention?.classList.remove("maplibregl-compact-show");
    mention?.removeAttribute("open");
  });
  window.carteParkings = carte; // accès depuis la console et les tests
  carte.addControl(new maplibre.NavigationControl({ showCompass: false }), "top-right");
  carte.addControl(new maplibre.GeolocateControl({ positionOptions: { enableHighAccuracy: true } }), "top-right");
  carte.touchZoomRotate.disableRotation();

  // Le volet recouvre une partie de la carte : le centre utile est décalé d'autant
  const degager = () => carte.setPadding(petitEcran.matches ? { top: 72, bottom: 24, left: 0, right: 0 } : { top: 0, bottom: 0, left: 432, right: 0 });
  petitEcran.addEventListener("change", degager);
  degager();
  if (!ancre.has("carte")) carte.fitBounds(boiteFrance(), { padding: 24, animate: false });

  for (const couche of ["points", "parkings"]) {
    carte.on("mouseenter", couche, () => { carte.getCanvas().style.cursor = "pointer"; });
    carte.on("mouseleave", couche, () => { carte.getCanvas().style.cursor = ""; });
  }
  carte.on("click", (ev) => {
    const r = petitEcran.matches ? 12 : 4;
    const cadre = [[ev.point.x - r, ev.point.y - r], [ev.point.x + r, ev.point.y + r]];
    const f = carte.queryRenderedFeatures(ev.point, { layers: ["parkings"] })[0]
      ?? carte.queryRenderedFeatures(cadre, { layers: ["parkings", "points"] })[0];
    if (f) choisir(f.id);
  });

  document.querySelectorAll("[data-fond]").forEach((b) => b.addEventListener("click", () => {
    document.querySelectorAll("[data-fond]").forEach((a) => a.setAttribute("aria-pressed", a === b));
    for (const f of ["photo", "plan"]) carte.setLayoutProperty(f, "visibility", f === b.dataset.fond ? "visible" : "none");
  }));
  $("#filtres").addEventListener("change", () => {
    const visibles = [...document.querySelectorAll("#filtres input:checked")].map((c) => c.value);
    for (const c of ["points", "parkings", "contours"]) carte.setFilter(c, ["in", ["get", "echeance"], ["literal", visibles]]);
  });

  // Les contours des parkings arrivent quand on s'approche
  const approcher = () => {
    if (carte.getZoom() < ZOOM_CONTOUR - 1) return;
    const vue = carte.getBounds();
    france.departements.forEach(({ bornes: [xa, ya, xb, yb] }, rang) => {
      if (xa < vue.getEast() && xb > vue.getWest() && ya < vue.getNorth() && yb > vue.getSouth()) charger(rang).catch(() => annoncer(ECHEC));
    });
  };
  carte.on("moveend", approcher);

  carte.once("load", () => {
    approcher();
    const dep = france.departements.findIndex((d) => d.code === ancre.get("dep"));
    if (dep >= 0) ouvrir(dep, !ancre.has("carte"));
    const partage = Number(ancre.get("parking"));
    if (rangs.has(partage)) choisir(partage);
  });
}

/** Tout ce qui est hors d'un contour, à assombrir. */
function dehors(contour) {
  const monde = [[-180, -85], [180, -85], [180, 85], [-180, 85], [-180, -85]];
  const polygones = contour.type === "Polygon" ? [contour.coordinates] : contour.coordinates;
  return { type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [monde, ...polygones.map((p) => p[0])] } };
}

function boite(points) {
  const [lons, lats] = [0, 1].map((k) => points.map((p) => p[k]));
  return [[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]];
}

const boiteFrance = () => boite(france.departements.flatMap(({ bornes: [o, s, e, n] }) => [[o, s], [e, n]]));

function cadrer(bornes, padding, maxZoom = 19) {
  carte.fitBounds(bornes, { padding, maxZoom, duration: sansMouvement.matches ? 0 : 1200 });
}

/** Note le département ou le parking affiché dans l'adresse de la page, pour pouvoir la partager. */
function noter(cle, valeur) {
  const p = new URLSearchParams(location.hash.slice(1));
  if (valeur) p.set(cle, valeur); else p.delete(cle);
  history.replaceState(null, "", `#${decodeURIComponent(p)}`);
}

// ---------------------------------------------------------------- Fiche d'un parking

const VERDICTS = {
  2026: ["Probablement concerné depuis le 1er juillet 2026", "Il fait 10 000 m² ou plus. L’échéance passe au 1er janvier 2028 si le propriétaire a signé un contrat avec acompte au plus tard le 30 juin 2026, puis commandé les panneaux avant le 31 décembre 2026. Il a aussi pu obtenir une dispense."],
  2028: ["Probablement concerné au 1er juillet 2028", "Il fait entre 1 500 et 10 000 m². L’échéance passe au 1er janvier 2030 si le propriétaire signe un contrat avec acompte au plus tard le 30 juin 2027, puis commande les panneaux avant le 31 décembre 2027."],
  aucune: ["Sous le seuil de la loi", "L’obligation vise les parkings existants de plus de 1 500 m². Elle peut s’appliquer dès 500 m² si le parking est refait ou lié à un bâtiment neuf."],
};

const RESERVES = {
  simple: () => "Estimation haute, sans relevé laser : des arbres, un bâtiment voisin ou des ombrières déjà posées réduiraient ce résultat.",
  seuil: () => "Sa surface est proche de 1 500 m² : une mesure sur place peut changer la réponse.",
  grand: () => "Sa surface est proche de 10 000 m² : une mesure sur place peut changer l’échéance.",
  arbres: (p) => `Les arbres couvrent ${p.arbres} % du contour. À partir de la moitié, bien répartis, ils peuvent dispenser d’ombrières.`,
  couvert: (p) => `Le relevé montre un toit ou un étage sur ${p.couvert} % du contour. Des ombrières solaires comptent dans l’obligation ; un bâtiment ou un parking à étages change la surface à retenir.`,
  place: (p) => `L’implantation type ne couvre que ${nombre(100 * partMax(p, hypotheses))} % du parking, sous la moitié demandée. Il faudrait couvrir aussi des allées, ou ajouter des arbres.`,
  releve: (p) => `Le relevé laser ${p.releve ? "est incomplet" : "manque"} ici : des arbres, un bâtiment voisin ou des ombrières ont pu échapper au calcul.`,
};

async function choisir(id) {
  try {
    await charger(rangs.get(id));
  } catch {
    annoncer(ECHEC);
    return;
  }
  if (choisi) carte.setFeatureState({ source: "parkings", id: choisi.id }, { choisi: false });
  const p = choisi = parkings.get(id);
  carte.setFeatureState({ source: "parkings", id }, { choisi: true });
  noter("parking", id);

  $("#titre").textContent = p.nom || "Parking";
  $("#sous-titre").textContent = `${nombre(p.surface)} m², ${p.nomCommune}`;
  // Le nom de la rue, sans numéro : l'adresse la plus proche peut être celle du voisin
  if (!p.nom) lire(`${GEOCODAGE}/reverse?lon=${p.point[0]}&lat=${p.point[1]}&index=address&limit=1`).then((r) => {
    const a = r.features[0]?.properties;
    const rue = a?.street ?? a?.name;
    if (rue && a.distance < 200 && choisi?.id === id) $("#titre").textContent = `Parking, ${rue}`;
  }).catch(() => {}); // sans adresse, le titre par défaut suffit

  const [titre, texte] = VERDICTS[p.echeance];
  $("#verdict i").style.background = TEINTES[p.echeance];
  $("#verdict h3").innerHTML = titre.replace("1er", "1<sup>er</sup>");
  $("#verdict p").textContent = texte;

  const points = reserves(p, hypotheses);
  $("#a-verifier").hidden = !points.length;
  $("#a-verifier ul").replaceChildren(...points.map((cle) => {
    const li = document.createElement("li");
    li.textContent = RESERVES[cle](p);
    return li;
  }));

  $("#releves").innerHTML = [
    ["Places qui tiennent sous des ombrières", nombre(p.places)],
    ...(p.precision === "lidar" && p.releve ? [["Arbres", `${p.arbres} %`], ["Toit ou étage", `${p.couvert} %`]] : []),
    ...(p.places ? [["Ombrières penchées vers", ORIENTATIONS[Math.round(p.vers / 45) % 8]], ["Soleil reçu", `${nombre(p.irr)} kWh/m² par an`]] : []),
    ["Contour", p.osm ? "OpenStreetMap" : "IGN"],
  ].map(([l, v]) => `<div><dt>${l}</dt><dd>${v}</dd></div>`).join("");

  $("#installation").hidden = !p.places;
  $("#impossible").hidden = Boolean(p.places);
  $("#rectangles").hidden = p.precision !== "lidar" || !p.places;
  $("#part").max = p.places;
  $("#part").value = placesPour(p, LOI.part, hypotheses);
  afficherSimulation();

  $("#accueil").hidden = true;
  $("#fiche").hidden = false;
  document.body.classList.add("parking");
  $("#contenu").scrollTop = 0;
  if (petitEcran.matches) scrollTo({ top: 0 });
  carte.resize();
  cadrer(boite(p.forme.coordinates.flat(p.forme.type === "Polygon" ? 1 : 2)), petitEcran.matches ? 24 : 70);
}

function afficherSimulation() {
  const p = choisi;
  const places = p.places ? Number($("#part").value) : 0;
  const s = simuler(p, places, hypotheses);
  $("#part").style.setProperty("--part", `${p.places ? (100 * places) / p.places : 0}%`);
  $("#part-valeur").textContent = `${nombre(100 * s.part)} % du parking`;
  $("#part").setAttribute("aria-valuetext", `${nombre(100 * s.part)} % du parking, ${nombre(s.places)} places`);
  let conseil = "Réglez la part du parking à couvrir.";
  if (p.echeance !== "aucune") {
    if (s.part >= LOI.part - 1e-9) conseil = "C’est la moitié du parking ou plus, comme le demande la loi.";
    else if (s.part + p.couvert / 100 >= LOI.part) conseil = `Avec les ${p.couvert} % déjà sous un toit, s’il est solaire, la moitié du parking est couverte.`;
    else if (s.part >= LOI.partMixte) conseil = "Suffisant si des arbres ombragent le reste, jusqu’à la moitié du parking.";
    else conseil = "C’est moins que le minimum de la loi, 17,5 % même avec des arbres.";
  }
  $("#conseil").textContent = conseil;
  chiffres("#essentiel", [
    [nombre(s.kwh / 1000), "MWh", "produits par an"],
    [nombre(s.kwc), "kWc", "installés"],
    [nombre(s.places), "", "places à l’ombre"],
  ]);
  carte.getSource("ombrieres")?.setData({
    type: "FeatureCollection",
    // Sans relevé laser, on ne sait pas où sont les arbres : dessiner des files tromperait
    features: p.precision !== "lidar" ? [] : filesEquipees(p, places).map((f) => ({ type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [contourFile(f, p.axe, hypotheses)] } })),
  });
}

function quitter() {
  carte.setFeatureState({ source: "parkings", id: choisi.id }, { choisi: false });
  carte.getSource("ombrieres").setData({ type: "FeatureCollection", features: [] });
  choisi = null;
  noter("parking", null);
  $("#fiche").hidden = true;
  $("#accueil").hidden = false;
  document.body.classList.remove("parking");
  carte.resize();
  $("#contenu").focus({ preventScroll: true });
}

function brancherFiche() {
  $("#retour").addEventListener("click", quitter);
  $("#part").addEventListener("input", afficherSimulation);
  $("#ouvrir-methode").addEventListener("click", () => $("#methode").showModal());
  $("#partager").addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(location.href);
      annoncer("Lien copié");
    } catch {
      annoncer("Copiez l’adresse de la page pour partager ce parking.");
    }
  });
}

// ---------------------------------------------------------------- Recherche d'adresse

function brancherRecherche() {
  const champ = $("#adresse");
  const liste = $("#propositions");
  let resultats = [];
  let actif = -1;
  let attente;
  let numero = 0;

  const fermer = () => { liste.hidden = true; champ.setAttribute("aria-expanded", "false"); champ.removeAttribute("aria-activedescendant"); actif = -1; };
  const surligner = (k) => {
    actif = k;
    [...liste.children].forEach((li, i) => li.setAttribute("aria-selected", i === k));
    if (k >= 0) champ.setAttribute("aria-activedescendant", `proposition-${k}`);
  };

  async function chercher() {
    const texte = champ.value.trim();
    const moi = ++numero;
    if (texte.length < 3) { resultats = []; fermer(); return; }
    const { lat, lng } = carte.getCenter();
    const r = await lire(`${GEOCODAGE}/search?${new URLSearchParams({ q: texte, limit: 6, autocomplete: 1, index: "address", lat, lon: lng })}`);
    if (moi !== numero) return;
    resultats = r.features;
    liste.replaceChildren(...resultats.map((f, i) => {
      const li = document.createElement("li");
      li.id = `proposition-${i}`;
      li.setAttribute("role", "option");
      li.textContent = f.properties.label;
      li.addEventListener("mousedown", (ev) => { ev.preventDefault(); aller(f); });
      return li;
    }));
    liste.hidden = !resultats.length;
    champ.setAttribute("aria-expanded", String(resultats.length > 0));
    surligner(-1);
    annoncer(resultats.length ? "" : "Aucune adresse trouvée.");
  }
  const chercherSansEchec = () => chercher().catch(() => {
    annoncer("La recherche d’adresse ne répond pas. Vous pouvez naviguer directement sur la carte.");
  });

  function aller(f) {
    clearTimeout(attente);
    numero++;
    champ.value = f.properties.label;
    fermer();
    champ.blur();
    if (petitEcran.matches) scrollTo({ top: 0 });
    if (choisi) quitter();
    const zoom = { housenumber: 17, street: 16, locality: 16 }[f.properties.type] ?? 14;
    carte.flyTo({ center: f.geometry.coordinates, zoom, duration: sansMouvement.matches ? 0 : 1600 });
    annoncer("Choisissez un parking sur la carte.");
  }

  champ.addEventListener("input", () => { clearTimeout(attente); attente = setTimeout(chercherSansEchec, 250); });
  champ.addEventListener("blur", fermer);
  champ.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") fermer();
    if ((ev.key === "ArrowDown" || ev.key === "ArrowUp") && resultats.length) {
      ev.preventDefault();
      liste.hidden = false;
      surligner((actif + (ev.key === "ArrowDown" ? 1 : -1) + resultats.length) % resultats.length);
    }
  });
  $("#recherche").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    clearTimeout(attente);
    if (actif < 0) await chercherSansEchec();
    const f = resultats[Math.max(actif, 0)];
    if (f) aller(f);
  });
}

demarrer();
