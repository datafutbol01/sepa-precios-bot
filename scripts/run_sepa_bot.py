import csv
import io
import json
import os
import re
import statistics
import sys
import time
import unicodedata
import urllib.request
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timezone

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

CKAN_API = "https://datos.produccion.gob.ar/api/3/action/package_show?id=sepa-precios"

# 9 cadenas nacionales/multi-provincia (sin Comodin, Mariano Max, California ni Toledo)
ALL_CHAINS = [
    "Coto",
    "Carrefour",
    "Dia",
    "Jumbo",
    "Disco",
    "Vea",
    "ChangoMas",
    "La Anonima",
    "Coop. Obrera",
]

CHAIN_DISPLAY = {
    "Coto": "Coto",
    "Carrefour": "Carrefour",
    "Dia": "DIA %",
    "Jumbo": "Jumbo",
    "Disco": "Disco",
    "Vea": "Vea",
    "ChangoMas": "ChangoMás",
    "La Anonima": "La Anónima",
    "Coop. Obrera": "Coop. Obrera",
}

# Solo envasados para Vea, Disco, Jumbo y Coop. Obrera
PACKAGED_ONLY_CHAINS = {"Jumbo", "Disco", "Vea", "Coop. Obrera"}

# Mapeo de sub-zips -> funcion(id_bandera) -> nombre_cadena (o None si se excluye)
SUBZIP_CHAIN_RESOLVERS = [
    ("comercio-sepa-12", ["Coto"], lambda b: "Coto" if b == "1" else None),
    ("comercio-sepa-10", ["Carrefour"], lambda b: "Carrefour" if b in ("1", "2") else None),  # Hiper + Market (sin Express 3 ni Maxi 4)
    ("comercio-sepa-15", ["Dia"], lambda b: "Dia" if b == "1" else None),
    ("comercio-sepa-9",  ["Jumbo", "Disco", "Vea"], lambda b: {"3": "Jumbo", "2": "Disco", "1": "Vea"}.get(b)),
    ("comercio-sepa-11", ["ChangoMas"], lambda b: "ChangoMas" if b in ("3", "4", "5") else None),
    ("comercio-sepa-2_", ["La Anonima"], lambda b: "La Anonima" if b in ("1", "2", "3") else None),
    ("comercio-sepa-13", ["Coop. Obrera"], lambda b: "Coop. Obrera" if b else None),
]

ZONES_META = [
    ("caba", "CABA"),
    ("gba", "GBA (Gran Buenos Aires)"),
    ("interior-pba", "Interior de Buenos Aires"),
    ("cordoba", "Córdoba"),
    ("santa-fe", "Santa Fe"),
    ("mendoza", "Mendoza"),
    ("tucuman", "Tucumán"),
    ("salta", "Salta"),
    ("entre-rios", "Entre Ríos"),
    ("neuquen", "Neuquén"),
    ("rio-negro", "Río Negro"),
    ("chubut", "Chubut"),
    ("santa-cruz", "Santa Cruz"),
    ("tierra-del-fuego", "Tierra del Fuego"),
    ("la-pampa", "La Pampa"),
    ("san-juan", "San Juan"),
    ("san-luis", "San Luis"),
    ("corrientes", "Corrientes"),
    ("chaco", "Chaco"),
    ("misiones", "Misiones"),
    ("jujuy", "Jujuy"),
    ("santiago-del-estero", "Santiago del Estero"),
    ("catamarca", "Catamarca"),
    ("la-rioja", "La Rioja"),
    ("formosa", "Formosa"),
]

PROV_CODE_TO_ZONE = {
    "AR-C": "caba",
    "AR-A": "salta",
    "AR-D": "san-luis",
    "AR-E": "entre-rios",
    "AR-F": "la-rioja",
    "AR-G": "santiago-del-estero",
    "AR-H": "chaco",
    "AR-J": "san-juan",
    "AR-K": "catamarca",
    "AR-L": "la-pampa",
    "AR-M": "mendoza",
    "AR-N": "misiones",
    "AR-P": "formosa",
    "AR-Q": "neuquen",
    "AR-R": "rio-negro",
    "AR-S": "santa-fe",
    "AR-T": "tucuman",
    "AR-U": "chubut",
    "AR-V": "tierra-del-fuego",
    "AR-W": "corrientes",
    "AR-X": "cordoba",
    "AR-Y": "jujuy",
    "AR-Z": "santa-cruz",
}

GBA_KEYWORDS = (
    "avellaneda", "lanus", "lomas de zamora", "quilmes", "berazategui", "florencio varela",
    "almirante brown", "esteban echeverria", "ezeiza", "la matanza", "moron", "ituzaingo",
    "hurlingham", "tres de febrero", "san martin", "vicente lopez", "san isidro",
    "san fernando", "tigre", "malvinas argentinas", "jose c. paz", "jose c paz",
    "san miguel", "moreno", "merlo", "pilar", "escobar", "berisso", "ensenada", "la plata",
    "presidente peron", "san vicente", "marcos paz", "general rodriguez", "lujan",
    "martinez", "olivos", "munro", "florida", "boulogne", "beccar", "acassuso",
    "don torcuato", "pacheco", "benavidez", "nordelta", "caseros", "ciudadela",
    "santos lugares", "villa ballester", "ramos mejia", "haedo", "castelar",
    "el palomar", "san justo", "tapiales", "aldo bonzi", "gonzalez catan",
    "gregorio de laferrere", "rafael castillo", "isidro casanova", "ciudad evita",
    "temperley", "banfield", "adrogue", "burzaco", "claypole", "longchamps", "glew",
    "monte grande", "canning", "luis guillon", "bernal", "ezpeleta", "solano",
    "wilde", "sarandi", "dock sud", "gerli", "valentin alsina", "remedios de escalada",
    "monte chingolo", "ranelagh", "hudson", "del viso", "tortuguitas", "garin",
    "ingeniero maschwitz", "grand bourg", "bella vista", "muniz", "paso del rey",
    "libertad", "padua", "parque leloir", "el jaguel", "tristan suarez", "turdera",
    "llavallol", "carapachay", "villa adelina", "villa lynch", "jose leon suarez",
    "loma hermosa", "el talar", "troncos del talar", "general pacheco", "virreyes",
    "san fernando", "manuel alberti", "villa rosa", "matheu", "maquinista savio",
    "paso del rey", "francisco alvarez", "mariano acosta", "pontevedra", "gonnet",
    "city bell", "villa elisa", "ringuelet", "tolosa", "los hornos"
)

FRESH_INGREDIENTS = {
    "Manzana roja", "Tomate redondo", "Banana", "Frutillas frescas", "Palta Hass",
    "Nueces peladas", "Pera fresca", "Albahaca fresca", "Espinaca fresca",
    "Papa blanca", "Batata", "Limón", "Calabaza cabutia o anco",
    "Zucchini y zapallito verde", "Cebolla blanca", "Brócoli fresco", "Morrón rojo",
    "Zanahoria", "Suprema de pollo", "Bife de nalga para milanesa",
    "Carne picada especial magra", "Bife de cuadril magro", "Filet de merluza fresca",
    "Pan ciabatta o francés",
}

FIXED_FRESH_CODES = {
    # Carrefour
    ("Carrefour", "Manzana roja"): "2300397000002",
    ("Carrefour", "Pan ciabatta o francés"): "2301656000009",
    ("Carrefour", "Tomate redondo"): "2300377000008",
    ("Carrefour", "Banana"): "2508844000005",
    ("Carrefour", "Frutillas frescas"): "2320016000008",
    ("Carrefour", "Pera fresca"): "2320035000003",
    ("Carrefour", "Papa blanca"): "2308124000004",
    ("Carrefour", "Batata"): "2302037000007",
    ("Carrefour", "Limón"): "2320003000004",
    ("Carrefour", "Bife de nalga para milanesa"): "2509788000007",
    ("Carrefour", "Calabaza cabutia o anco"): "2508753000004",
    ("Carrefour", "Cebolla blanca"): "2320056000006",
    ("Carrefour", "Carne picada especial magra"): "2506117000004",
    ("Carrefour", "Brócoli fresco"): "2320076000000",
    ("Carrefour", "Filet de merluza fresca"): "2506525000009",
    ("Carrefour", "Morrón rojo"): "2320045000000",
    ("Carrefour", "Zanahoria"): "2304748000000",
    ("Carrefour", "Bife de cuadril magro"): "2506285000004",
    ("Carrefour", "Suprema de pollo"): "2507160000003",
    ("Carrefour", "Zucchini y zapallito verde"): "2320051000001",
    # ChangoMas
    ("ChangoMas", "Manzana roja"): "2740150000007",
    ("ChangoMas", "Tomate redondo"): "2740640000005",
    ("ChangoMas", "Banana"): "2740110000009",
    ("ChangoMas", "Frutillas frescas"): "2743230000003",
    ("ChangoMas", "Palta Hass"): "2742250000000",
    ("ChangoMas", "Pera fresca"): "2744090000004",
    ("ChangoMas", "Papa blanca"): "2739790000003",
    ("ChangoMas", "Batata"): "2740910000001",
    ("ChangoMas", "Limón"): "2010130000007",
    ("ChangoMas", "Bife de nalga para milanesa"): "2010200000005",
    ("ChangoMas", "Calabaza cabutia o anco"): "2709570000004",
    ("ChangoMas", "Zucchini y zapallito verde"): "2747550000002",
    ("ChangoMas", "Cebolla blanca"): "2740930000005",
    ("ChangoMas", "Carne picada especial magra"): "2010290000008",
    ("ChangoMas", "Brócoli fresco"): "2740600000007",
    ("ChangoMas", "Morrón rojo"): "2010270000004",
    ("ChangoMas", "Zanahoria"): "2745620000006",
    # Dia
    ("Dia", "Manzana roja"): "2490039000000",
    ("Dia", "Pera fresca"): "2490113000000",
    ("Dia", "Batata"): "2490062000000",
    ("Dia", "Limón"): "2490114000000",
    ("Dia", "Calabaza cabutia o anco"): "2490120000000",
    ("Dia", "Cebolla blanca"): "2490063000000",
    ("Dia", "Morrón rojo"): "2490123000000",
    ("Dia", "Zanahoria"): "2490122000000",
    # Coto
    ("Coto", "Manzana roja"): "2003511400008",
    ("Coto", "Tomate redondo"): "2000684000004",
    ("Coto", "Banana"): "2000446000006",
    ("Coto", "Papa blanca"): "2099937000007",
    ("Coto", "Zucchini y zapallito verde"): "2000691000004",
    ("Coto", "Carne picada especial magra"): "2069607000002",
    ("Coto", "Morrón rojo"): "2003507000007",
    ("Coto", "Cebolla blanca"): "2063135000008",
    ("Coto", "Zanahoria"): "2000686000002",
    ("Coto", "Batata"): "2072041000002",
    ("Coto", "Limón"): "2061007000002",
    ("Coto", "Calabaza cabutia o anco"): "2072040000003",
    ("Coto", "Bife de nalga para milanesa"): "2004139600009",
    ("Coto", "Bife de cuadril magro"): "2004231700003",
    # La Anonima (9 aprobados)
    ("La Anonima", "Manzana roja"): "2070021000004",
    ("La Anonima", "Papa blanca"): "2037212000007",
    ("La Anonima", "Batata"): "2037061000005",
    ("La Anonima", "Calabaza cabutia o anco"): "2070926000000",
    ("La Anonima", "Cebolla blanca"): "2037104000009",
    ("La Anonima", "Brócoli fresco"): "2037079000004",
    ("La Anonima", "Zanahoria"): "2070928000008",
    ("La Anonima", "Bife de nalga para milanesa"): "2078058000004",
    ("La Anonima", "Pan ciabatta o francés"): "2060040000000",
}

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
TARGETS_PATH = os.path.join(BASE_DIR, "config", "targets.json")
DATA_DIR = os.path.join(BASE_DIR, "data")
ZONAS_DIR = os.path.join(DATA_DIR, "zonas")
MENUDATA_PATH = os.path.join(DATA_DIR, "precios_menudata.json")
DATAPRECIOS_PATH = os.path.join(DATA_DIR, "precios_dataprecios.json")
DP_INDEX_PATH = os.path.join(DATA_DIR, "dp_index.json")
DP_SHARDS_DIR = os.path.join(DATA_DIR, "dp_shards")
MANIFEST_PATH = os.path.join(DATA_DIR, "manifest.json")
STATE_PATH = os.path.join(DATA_DIR, "chain_status.json")
REVISION_PATH = os.path.join(DATA_DIR, "precios_revision.json")


def set_github_output(name: str, value: str) -> None:
    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a", encoding="utf-8") as f:
            f.write(f"{name}={value}\n")


def norm_str(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", (s or "").lower()) if not unicodedata.combining(c))


def classify_zone(prov: str, loc: str, dir_txt: str = "", nombre_suc: str = "") -> str:
    p = (prov or "").strip().upper()
    if p == "AR-B":
        text = f"{norm_str(loc)} {norm_str(dir_txt)} {norm_str(nombre_suc)}"
        for kw in GBA_KEYWORDS:
            if kw in text:
                return "gba"
        return "interior-pba"
    return PROV_CODE_TO_ZONE.get(p, "")


def extract_date_from_resource(res: dict) -> str:
    text = f"{res.get('name', '')} {res.get('url', '')}"
    m = re.search(r"(20\d{2}[-_]\d{2}[-_]\d{2})", text)
    if m:
        return m.group(1).replace("_", "-")
    lm = res.get("last_modified") or res.get("created") or ""
    return lm[:10] if lm else ""


def fetch_latest_retail_zip(target_name: str = "") -> dict:
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept": "application/json, text/plain, */*",
    }
    payload = None
    last_exc = None
    for attempt in range(1, 4):
        try:
            req = urllib.request.Request(CKAN_API, headers=headers)
            with urllib.request.urlopen(req, timeout=60) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            break
        except Exception as exc:
            last_exc = exc
            print(f"Intento {attempt}/3 fallido en CKAN API: {exc}")
            time.sleep(3 * attempt)
    if payload is None:
        raise RuntimeError(f"CKAN API no respondio tras 3 intentos: {last_exc}")

    resources = payload.get("result", {}).get("resources", [])
    zips = []
    for r in resources:
        fmt = (r.get("format") or "").upper()
        url = r.get("url") or ""
        name = (r.get("name") or "").lower()
        if fmt != "ZIP" and not url.lower().endswith(".zip"):
            continue
        if "mayorista" in name or "mayorista" in url.lower():
            continue
        if target_name and norm_str(target_name) not in norm_str(name):
            continue
        date_str = extract_date_from_resource(r)
        sort_key = (date_str, r.get("last_modified") or r.get("created") or "")
        zips.append((sort_key, date_str, r))

    if not zips:
        raise RuntimeError("No se encontraron recursos ZIP minoristas en el dataset SEPA.")
    zips.sort(key=lambda x: x[0], reverse=True)
    _, best_date, best_res = zips[0]
    return {
        "name": best_res.get("name") or os.path.basename(best_res.get("url", "")),
        "url": best_res["url"],
        "date": best_date or (best_res.get("last_modified") or "")[:10],
    }


def statistical_mode(values: list[float]) -> float:
    if not values:
        return 0.0
    counts = Counter(values)
    max_freq = max(counts.values())
    modes = [val for val, cnt in counts.items() if cnt == max_freq]
    return min(modes)


def extract_size_label(desc: str, cant_ref: str, unit_ref: str) -> str:
    m = re.search(
        r"(\d+(?:[.,]\d+)?\s*(?:kgm?|kilos?|grs?|grm|gr|g|ltr?s?|litros?|ml|cmq|cc|uni|u)\b)",
        desc,
        re.IGNORECASE,
    )
    if m:
        return m.group(1).strip()
    if cant_ref and unit_ref:
        return f"{cant_ref} {unit_ref}".strip()
    return "1 u"


def load_existing_json(path: str) -> dict:
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def days_between(date_a: str, date_b: str) -> int:
    try:
        da = datetime.strptime(date_a[:10], "%Y-%m-%d").date()
        db = datetime.strptime(date_b[:10], "%Y-%m-%d").date()
        return abs((db - da).days)
    except Exception:
        return 999


def main() -> int:
    t_start = time.time()
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(ZONAS_DIR, exist_ok=True)

    target_name = ""
    if "--resource-name" in sys.argv:
        idx = sys.argv.index("--resource-name")
        if idx + 1 < len(sys.argv):
            target_name = sys.argv[idx + 1]

    local_zip_path = ""
    if "--zip-path" in sys.argv:
        idx = sys.argv.index("--zip-path")
        if idx + 1 < len(sys.argv):
            local_zip_path = sys.argv[idx + 1]

    override_date = ""
    if "--date" in sys.argv:
        idx = sys.argv.index("--date")
        if idx + 1 < len(sys.argv):
            override_date = sys.argv[idx + 1]

    fail_on_alert = "--fail-on-alert" in sys.argv

    with open(TARGETS_PATH, "r", encoding="utf-8") as f:
        targets = json.load(f)

    target_eans = set(str(e) for e in targets.get("datapreciosEans", []))
    menu_ingredients = targets.get("menuDataIngredients", [])
    menu_eans = set()
    for item in menu_ingredients:
        for e in item.get("eans", []):
            menu_eans.add(str(e))
    all_watch_eans = target_eans | menu_eans

    print("=== BOT DIARIO SEPA (25 ZONAS · 9 CADENAS · STREAMING BAJA MEMORIA) ===")

    tmp_zip = os.path.join(DATA_DIR, "_tmp_sepa.zip")
    remove_tmp_after = False
    if local_zip_path:
        if not os.path.exists(local_zip_path):
            print(f"ERROR: No existe --zip-path {local_zip_path}")
            return 1
        tmp_zip = local_zip_path
        current_date = override_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
        res_info = {"name": os.path.basename(local_zip_path), "date": current_date}
        prev_manifest = load_existing_json(MANIFEST_PATH)
        prev_pub_date = prev_manifest.get("fecha_dato_zip", "") if isinstance(prev_manifest, dict) else ""
        if prev_pub_date and current_date <= prev_pub_date:
            print(f"Sin datos nuevos: fecha_dato={current_date} <= publicada={prev_pub_date}. No se republica; seguira reintentando cada hora.")
            set_github_output("data_updated", "false")
            set_github_output("data_date", current_date)
            return 0
        zip_mb = round(os.path.getsize(tmp_zip) / (1024 * 1024), 2)
    else:
        try:
            res_info = fetch_latest_retail_zip(target_name)
        except Exception as exc:
            print(f"ERROR en descarga/consulta CKAN: {exc}. Se conservan archivos previos intactos.")
            set_github_output("error", str(exc))
            return 1

        current_date = res_info["date"]
        print(f"Archivo SEPA: {res_info['name']} | fecha_dato={current_date}")
        prev_manifest = load_existing_json(MANIFEST_PATH)
        prev_pub_date = prev_manifest.get("fecha_dato_zip", "") if isinstance(prev_manifest, dict) else ""
        if prev_pub_date and current_date <= prev_pub_date:
            print(f"Sin datos nuevos: fecha_dato={current_date} <= publicada={prev_pub_date}. No se descarga ni republica; seguira reintentando cada hora.")
            set_github_output("data_updated", "false")
            set_github_output("data_date", current_date)
            return 0
        try:
            req = urllib.request.Request(
                res_info["url"],
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
            )
            with urllib.request.urlopen(req, timeout=240) as resp, open(tmp_zip, "wb") as out_f:
                while True:
                    chunk = resp.read(1024 * 256)
                    if not chunk:
                        break
                    out_f.write(chunk)
            remove_tmp_after = True
        except Exception as exc:
            print(f"ERROR descargando ZIP: {exc}. Se conservan archivos previos intactos.")
            set_github_output("error", str(exc))
            return 1

        zip_bytes = os.path.getsize(tmp_zip)
        zip_mb = round(zip_bytes / (1024 * 1024), 2)
        if zip_bytes < 100_000:
            print("ERROR: ZIP vacio (<100 KB). Se conservan archivos previos intactos.")
            os.remove(tmp_zip)
            return 1

    # Estructuras en memoria (solo precios de las 25 zonas para 57 ingredientes + CABA DataPrecios)
    chain_present = {c: False for c in ALL_CHAINS}
    zone_chain_branches = defaultdict(Counter)  # zone -> chain -> int
    # zone -> chain -> ean -> {desc, size, prices: []}
    zone_ean_prices = defaultdict(lambda: defaultdict(lambda: defaultdict(lambda: {"desc": "", "size": "", "prices": []})))
    # zone -> chain -> ing_name -> {code, desc, prices: []}
    zone_fresh_prices = defaultdict(lambda: defaultdict(lambda: defaultdict(lambda: {"code": "", "desc": "", "prices": []})))

    # Pre-indexar codigos fijos de frescos por cadena -> {code: ing_name}
    fixed_by_chain = defaultdict(dict)
    for (ch, ing_name), code in FIXED_FRESH_CODES.items():
        fixed_by_chain[ch][code] = ing_name

    try:
        with zipfile.ZipFile(tmp_zip, "r") as main_z:
            names_in_zip = main_z.namelist()
            for pat, sub_chains, resolver in SUBZIP_CHAIN_RESOLVERS:
                sub_zip_name = next((n for n in names_in_zip if pat in n and n.lower().endswith(".zip")), None)
                if not sub_zip_name:
                    for ch in sub_chains:
                        print(f"  {ch}: NO VINO en el ZIP ({pat})")
                    continue

                for ch in sub_chains:
                    chain_present[ch] = True

                with main_z.open(sub_zip_name) as sf:
                    with zipfile.ZipFile(io.BytesIO(sf.read()), "r") as sub_z:
                        sub_names = sub_z.namelist()
                        suc_name = next((n for n in sub_names if n.lower().endswith("sucursales.csv")), None)
                        prod_name = next((n for n in sub_names if n.lower().endswith("productos.csv")), None)
                        if not suc_name or not prod_name:
                            continue

                        suc_map = {}  # id_sucursal -> (chain, zone)
                        with sub_z.open(suc_name) as bf:
                            b_reader = csv.DictReader(
                                io.TextIOWrapper(bf, encoding="utf-8-sig", errors="replace"),
                                delimiter="|",
                            )
                            for row in b_reader:
                                band_id = (row.get("id_bandera") or "").strip()
                                ch = resolver(band_id)
                                if not ch:
                                    continue
                                z_slug = classify_zone(
                                    row.get("sucursales_provincia", ""),
                                    row.get("sucursales_localidad", ""),
                                    row.get("sucursales_direccion", ""),
                                    row.get("sucursales_nombre", ""),
                                )
                                if not z_slug:
                                    continue
                                suc_id = (row.get("id_sucursal") or "").strip()
                                if suc_id:
                                    suc_map[suc_id] = (ch, z_slug)
                                    zone_chain_branches[z_slug][ch] += 1

                        if not suc_map:
                            continue

                        with sub_z.open(prod_name) as pf:
                            p_reader = csv.DictReader(
                                io.TextIOWrapper(pf, encoding="utf-8-sig", errors="replace"),
                                delimiter="|",
                            )
                            for row in p_reader:
                                suc_id = (row.get("id_sucursal") or "").strip()
                                info = suc_map.get(suc_id)
                                if not info:
                                    continue
                                ch, z_slug = info
                                ean = (row.get("id_producto") or "").strip()
                                if not ean:
                                    continue

                                is_dp_ean = (z_slug == "caba" and ean in target_eans)
                                is_md_ean = (ean in menu_eans)
                                fresh_ing = None if ch in PACKAGED_ONLY_CHAINS else fixed_by_chain[ch].get(ean)

                                if not (is_dp_ean or is_md_ean or fresh_ing):
                                    continue

                                try:
                                    price_val = float(row.get("productos_precio_lista") or 0)
                                except ValueError:
                                    continue
                                if price_val <= 0:
                                    continue

                                desc = (row.get("productos_descripcion") or "").strip()
                                cant_ref = (row.get("productos_cantidad_referencia") or "").strip()
                                unit_ref = (row.get("productos_unidad_medida_referencia") or "").strip()

                                if is_dp_ean or is_md_ean:
                                    b = zone_ean_prices[z_slug][ch][ean]
                                    if not b["desc"]:
                                        b["desc"] = desc
                                        b["size"] = extract_size_label(desc, cant_ref, unit_ref)
                                    b["prices"].append(round(price_val, 2))

                                if fresh_ing:
                                    u_up = unit_ref.upper()
                                    try:
                                        ref_p = float(row.get("productos_precio_referencia") or 0)
                                    except ValueError:
                                        ref_p = 0.0
                                    use_p = round(ref_p if ("KG" in u_up and ref_p > 0) else price_val, 2)
                                    fb = zone_fresh_prices[z_slug][ch][fresh_ing]
                                    if not fb["code"]:
                                        fb["code"] = ean
                                        fb["desc"] = desc
                                    fb["prices"].append(use_p)

                for ch in sub_chains:
                    caba_s = zone_chain_branches["caba"].get(ch, 0)
                    tot_s = sum(zone_chain_branches[z].get(ch, 0) for z, _ in ZONES_META)
                    print(f"  {ch}: total_suc_pais={tot_s} (CABA={caba_s})")
    finally:
        if remove_tmp_after and os.path.exists(tmp_zip):
            os.remove(tmp_zip)

    if not any(chain_present.values()):
        print("ERROR: Ninguna cadena disponible en el ZIP. NO se pisa nada.")
        return 1

    missing_chains = [c for c, ok in chain_present.items() if not ok]
    revision_alerts = []

    # 1) Generar archivos de las 25 zonas para Menu Data
    zones_index = []
    for z_slug, z_name in ZONES_META:
        z_path = os.path.join(ZONAS_DIR, f"{z_slug}.json")
        prev_z = load_existing_json(z_path)
        prev_map = {}
        for row in prev_z.get("productos", []):
            prev_map[(row.get("ingrediente", ""), row.get("cadena", ""))] = row
        prev_branches = (prev_z.get("metadata") or {}).get("sucursales_zona", {})

        # Cadenas activas en esta zona (presentes hoy o con dato previo < 7d)
        z_chains = []
        z_suc_counts = {}
        z_expired = []
        prev_expired = set((prev_z.get("metadata") or {}).get("cadenas_vencidas", []))
        for ch in ALL_CHAINS:
            cnt_today = zone_chain_branches[z_slug].get(ch, 0)
            if chain_present.get(ch) and cnt_today > 0:
                z_chains.append(ch)
                z_suc_counts[ch] = cnt_today
            elif not chain_present.get(ch) and (prev_branches.get(ch, 0) > 0 or ch in prev_expired):
                # Cadena ausente hoy en el ZIP (ej. Coto entre dom y mie): conservar sucursales previas si hay dato < 7d
                has_recent = any(
                    isinstance(prev_map.get((it["name"], ch), {}).get("precio"), (int, float))
                    and days_between(prev_map[(it["name"], ch)].get("fecha_dato", ""), current_date) < 7
                    for it in menu_ingredients
                )
                if has_recent:
                    z_chains.append(ch)
                    z_suc_counts[ch] = prev_branches[ch]
                else:
                    z_expired.append(ch)

        md_rows = []
        for item in menu_ingredients:
            ing_name = item["name"]
            eans = [str(e) for e in item.get("eans", [])]
            is_fresh = ing_name in FRESH_INGREDIENTS

            for ch in z_chains:
                if chain_present.get(ch):
                    matched_ean = next(
                        (e for e in eans if e in zone_ean_prices[z_slug][ch] and zone_ean_prices[z_slug][ch][e]["prices"]),
                        None,
                    )
                    if matched_ean:
                        b = zone_ean_prices[z_slug][ch][matched_ean]
                        md_rows.append({
                            "ingrediente": ing_name,
                            "producto": b["desc"],
                            "ean": matched_ean,
                            "tamanio": b["size"],
                            "cadena": ch,
                            "zona": z_name,
                            "sucursales_zona": z_suc_counts.get(ch, 0),
                            "precio": statistical_mode(b["prices"]),
                            "fecha_dato": current_date,
                        })
                        continue

                    if is_fresh and ch not in PACKAGED_ONLY_CHAINS and ing_name in zone_fresh_prices[z_slug][ch] and zone_fresh_prices[z_slug][ch][ing_name]["prices"]:
                        fb = zone_fresh_prices[z_slug][ch][ing_name]
                        md_rows.append({
                            "ingrediente": ing_name,
                            "producto": fb["desc"],
                            "ean": fb["code"],
                            "tamanio": "1 kg",
                            "cadena": ch,
                            "zona": z_name,
                            "sucursales_zona": z_suc_counts.get(ch, 0),
                            "precio": statistical_mode(fb["prices"]),
                            "fecha_dato": current_date,
                        })
                        continue

                    md_rows.append({
                        "ingrediente": ing_name,
                        "producto": "sin dato",
                        "ean": "sin dato",
                        "tamanio": "sin dato",
                        "cadena": ch,
                        "zona": z_name,
                        "sucursales_zona": z_suc_counts.get(ch, 0),
                        "precio": "sin dato",
                        "fecha_dato": current_date,
                    })
                else:
                    if is_fresh and (ch, ing_name) not in FIXED_FRESH_CODES:
                        md_rows.append({
                            "ingrediente": ing_name,
                            "producto": "sin dato",
                            "ean": "sin dato",
                            "tamanio": "sin dato",
                            "cadena": ch,
                            "zona": z_name,
                            "sucursales_zona": z_suc_counts.get(ch, 0),
                            "precio": "sin dato",
                            "fecha_dato": current_date,
                        })
                        continue
                    old_row = prev_map.get((ing_name, ch))
                    if old_row and isinstance(old_row.get("precio"), (int, float)) and days_between(old_row.get("fecha_dato", ""), current_date) < 7:
                        md_rows.append(old_row)
                    else:
                        md_rows.append({
                            "ingrediente": ing_name,
                            "producto": "sin dato",
                            "ean": "sin dato",
                            "tamanio": "sin dato",
                            "cadena": ch,
                            "zona": z_name,
                            "sucursales_zona": 0,
                            "precio": "sin dato",
                            "fecha_dato": current_date,
                        })

        # Control de precio absurdo en frescos por zona (< 1/3 o > 3x mediana otras cadenas)
        fresh_by_ing = defaultdict(list)
        for row in md_rows:
            if row.get("ingrediente") in FRESH_INGREDIENTS and isinstance(row.get("precio"), (int, float)) and row["precio"] > 0:
                fresh_by_ing[row["ingrediente"]].append(row)
        for ing_name, rows_ing in fresh_by_ing.items():
            if len(rows_ing) < 2:
                continue
            orig = {r["cadena"]: r["precio"] for r in rows_ing}
            for row in rows_ing:
                others = [p for c_o, p in orig.items() if c_o != row["cadena"] and isinstance(p, (int, float)) and p > 0]
                if not others:
                    continue
                med = statistics.median(others)
                if med > 0 and (row["precio"] < med / 3.0 or row["precio"] > med * 3.0):
                    bad_p = row["precio"]
                    row["precio"] = "sin dato"
                    revision_alerts.append({
                        "tipo": "precio_absurdo_fresco",
                        "zona": z_slug,
                        "ingrediente": ing_name,
                        "cadena": row["cadena"],
                        "precio_descartado": bad_p,
                        "mediana_otras_cadenas": round(med, 2),
                        "fecha_dato": row.get("fecha_dato", current_date),
                    })

        z_doc = {
            "metadata": {
                "fuente": "datos.produccion.gob.ar/dataset/sepa-precios",
                "zona_slug": z_slug,
                "zona": z_name,
                "metodo_precio": "moda estadistica por sucursales de la zona",
                "fecha_dato_zip": current_date,
                "cadenas_faltantes_hoy": missing_chains,
                "cadenas_vencidas": z_expired,
                "sucursales_zona": z_suc_counts,
                "ingredientes": len(menu_ingredients),
            },
            "productos": md_rows,
        }
        with open(z_path, "w", encoding="utf-8") as f:
            json.dump(z_doc, f, ensure_ascii=False, separators=(",", ":"))

        if z_slug == "caba":
            with open(MENUDATA_PATH, "w", encoding="utf-8") as f:
                json.dump(z_doc, f, ensure_ascii=False, indent=2)

        zones_index.append({
            "slug": z_slug,
            "nombre": z_name,
            "cadenas": [{"id": c, "nombre": CHAIN_DISPLAY.get(c, c), "sucursales": z_suc_counts[c]} for c in z_chains],
            "total_sucursales": sum(z_suc_counts.values()),
        })

    # 2) Mantener DataPrecios (CABA) actualizado con los mismos datos
    caba_dp_chains = ["Coto", "Carrefour", "Dia", "Jumbo", "ChangoMas"]
    prev_dp = load_existing_json(DATAPRECIOS_PATH)
    prev_dp_map = {(str(r.get("ean", "")), r.get("cadena", "")): r for r in prev_dp.get("productos", [])}
    all_dp_eans = set(k[0] for k in prev_dp_map.keys())
    for c in caba_dp_chains:
        all_dp_eans.update(zone_ean_prices["caba"][c].keys())

    dp_rows = []
    for ean in sorted(all_dp_eans):
        sample_desc = ""
        sample_size = "1 u"
        for c in caba_dp_chains:
            b = zone_ean_prices["caba"][c].get(ean)
            if b and b["desc"]:
                sample_desc = b["desc"]
                sample_size = b["size"]
                break
        if not sample_desc:
            for c in caba_dp_chains:
                old = prev_dp_map.get((ean, c))
                if old and old.get("producto"):
                    sample_desc = old["producto"]
                    sample_size = old.get("tamanio", "1 u")
                    break

        for c in caba_dp_chains:
            if chain_present.get(c):
                b = zone_ean_prices["caba"][c].get(ean)
                if not b or not b["prices"]:
                    dp_rows.append({
                        "producto": sample_desc, "ean": ean, "tamanio": sample_size,
                        "cadena": c, "zona": "CABA",
                        "sucursales_caba": zone_chain_branches["caba"].get(c, 0),
                        "precio": "sin dato", "fecha_dato": current_date,
                    })
                    continue
                mode_p = statistical_mode(b["prices"])
                dp_rows.append({
                    "producto": b["desc"], "ean": ean, "tamanio": b["size"],
                    "cadena": c, "zona": "CABA",
                    "sucursales_caba": zone_chain_branches["caba"].get(c, 0),
                    "precio": mode_p, "fecha_dato": current_date,
                })
            else:
                old_row = prev_dp_map.get((ean, c))
                if old_row and isinstance(old_row.get("precio"), (int, float)) and days_between(old_row.get("fecha_dato", ""), current_date) <= 7:
                    dp_rows.append(old_row)
                else:
                    dp_rows.append({
                        "producto": sample_desc, "ean": ean, "tamanio": sample_size,
                        "cadena": c, "zona": "CABA", "sucursales_caba": 0,
                        "precio": "sin dato", "fecha_dato": old_row.get("fecha_dato", current_date) if old_row else current_date,
                    })

    generated_ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(os.path.join(ZONAS_DIR, "index.json"), "w", encoding="utf-8") as f:
        json.dump({"fecha_dato_zip": current_date, "generated_at": generated_ts, "zonas": zones_index}, f, ensure_ascii=False, indent=2)

    with open(MANIFEST_PATH, "w", encoding="utf-8") as f:
        json.dump({
            "version": generated_ts,
            "fecha_dato_zip": current_date,
            "cadenas_faltantes_hoy": missing_chains,
            "zonas_count": len(zones_index),
        }, f, ensure_ascii=False, indent=2)

    # Guardar estado por cadena
    prev_state_doc = load_existing_json(STATE_PATH)
    prev_chains_state = prev_state_doc.get("chains", {}) if isinstance(prev_state_doc, dict) else {}
    new_chains_state = {}
    chain_events = []
    for ch in ALL_CHAINS:
        old_info = prev_chains_state.get(ch, {})
        old_status = old_info.get("status", "present")
        if chain_present.get(ch):
            new_status = "present"
            last_seen = current_date
            if old_status in ("missing", "expired"):
                chain_events.append(f"{ch}: VOLVIO ({current_date})")
        else:
            last_seen = old_info.get("last_seen") or current_date
            age = days_between(last_seen, current_date)
            if age >= 7:
                new_status = "expired"
                if old_status != "expired":
                    chain_events.append(f"{ch}: DATO VENCIDO ({age}d)")
            else:
                new_status = "missing"
                if old_status == "present":
                    chain_events.append(f"{ch}: DESAPARECIO (ultimo {last_seen})")
        new_chains_state[ch] = {"status": new_status, "last_seen": last_seen}

    data_age_days = days_between(current_date, datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    is_stale = data_age_days > 3
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump({"updated_at": current_date, "stale": is_stale, "chains": new_chains_state}, f, ensure_ascii=False, indent=2)

    set_github_output("stale", "true" if is_stale else "false")
    set_github_output("missing_chains", ",".join(missing_chains))
    set_github_output("chain_events", " | ".join(chain_events))
    set_github_output("absurd_count", str(len(revision_alerts)))
    set_github_output("data_updated", "true")
    set_github_output("data_date", current_date)
    set_github_output("age_days", str(data_age_days))

    # DataPrecios index + 100 shards
    os.makedirs(DP_SHARDS_DIR, exist_ok=True)
    dp_by_ean = defaultdict(list)
    dp_meta_by_ean = {}
    for row in dp_rows:
        e = str(row["ean"])
        if e not in dp_meta_by_ean:
            dp_meta_by_ean[e] = (row.get("producto", ""), row.get("tamanio", "1 u"))
        dp_by_ean[e].append(row)
    index_items = []
    shards = {f"{i:02d}": {} for i in range(100)}
    for e in sorted(dp_by_ean.keys()):
        rows_e = dp_by_ean[e]
        valid_p = [r["precio"] for r in rows_e if isinstance(r.get("precio"), (int, float)) and r["precio"] > 0]
        prod_name, prod_size = dp_meta_by_ean[e]
        index_items.append([e, prod_name, prod_size, min(valid_p) if valid_p else None, len(valid_p)])
        bucket_id = f"{int(e) % 100:02d}" if e.isdigit() else f"{sum(ord(ch) for ch in e) % 100:02d}"
        shards[bucket_id][e] = [{"c": r["cadena"], "p": r["precio"], "f": r["fecha_dato"], "s": r["sucursales_caba"]} for r in rows_e]
    with open(DP_INDEX_PATH, "w", encoding="utf-8") as f:
        json.dump({"fecha_dato_zip": current_date, "generated_at": generated_ts, "total_eans": len(index_items), "productos": index_items}, f, ensure_ascii=False, separators=(",", ":"))
    for bucket_id, bucket_data in shards.items():
        with open(os.path.join(DP_SHARDS_DIR, f"{bucket_id}.json"), "w", encoding="utf-8") as f:
            json.dump({"fecha_dato_zip": current_date, "generated_at": generated_ts, "productos": bucket_data}, f, ensure_ascii=False, separators=(",", ":"))

    if revision_alerts:
        with open(REVISION_PATH, "w", encoding="utf-8") as f:
            json.dump({"fecha_dato": current_date, "items": revision_alerts}, f, ensure_ascii=False, indent=2)

    # Guardado diario en buffer local y consolidacion semanal (domingos) en Supabase (no bloqueante)
    try:
        from supabase_history import record_and_maybe_publish_weekly_history
        record_and_maybe_publish_weekly_history(REPO_DIR, current_date, dp_zonas_dir)
    except Exception as exc:
        print(f"[Historico] Error no bloqueante en historico semanal: {exc}")

    duration_sec = round(time.time() - t_start, 2)
    print(f"OK! 25 zonas generadas en {duration_sec}s | missing={missing_chains} | absurdos={len(revision_alerts)}")
    if fail_on_alert and (chain_events or revision_alerts):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
