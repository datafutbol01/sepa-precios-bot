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

# Reglas por cadena en CABA (sin mezclar locales Express con Hipermercados/Supermercados)
CHAIN_CONFIG = {
    "Coto": {
        "pattern": "comercio-sepa-12",
        "formato": "Supermercado / Hipermercado Coto",
        "allow_banderas": {"1"},
        "exclude_banderas": set(),
    },
    "Carrefour": {
        "pattern": "comercio-sepa-10",
        "formato": "Carrefour Hiper / Market (sin Express ni Maxi)",
        "allow_banderas": {"1", "2"},
        "exclude_banderas": {"3", "4"},  # 3 = Express, 4 = Maxi (mayorista)
    },
    "Dia": {
        "pattern": "comercio-sepa-15",
        "formato": "Supermercados DIA",
        "allow_banderas": {"1"},
        "exclude_banderas": set(),
    },
    "Jumbo": {
        "pattern": "comercio-sepa-9",
        "formato": "Jumbo (excluye Disco y Vea de Cencosud)",
        "allow_banderas": {"3"},  # 3 = Jumbo, 2 = Disco, 1 = Vea
        "exclude_banderas": {"1", "2"},
    },
    "ChangoMas": {
        "pattern": "comercio-sepa-11",
        "formato": "SuperChangoMás / HiperChangoMás",
        "allow_banderas": {"4", "5"},
        "exclude_banderas": set(),
    },
}

# Los 24 ingredientes frescos (para tabla de revision manual)
FRESH_INGREDIENTS = {
    "Manzana roja",
    "Tomate redondo",
    "Banana",
    "Frutillas frescas",
    "Palta Hass",
    "Nueces peladas",
    "Pera fresca",
    "Albahaca fresca",
    "Espinaca fresca",
    "Papa blanca",
    "Batata",
    "Limón",
    "Calabaza cabutia o anco",
    "Zucchini y zapallito verde",
    "Cebolla blanca",
    "Brócoli fresco",
    "Morrón rojo",
    "Zanahoria",
    "Suprema de pollo",
    "Bife de nalga para milanesa",
    "Carne picada especial magra",
    "Bife de cuadril magro",
    "Filet de merluza fresca",
    "Pan ciabatta o francés",
}

# Codigos fijos aprobados manualmente para frescos por (cadena, ingrediente). Todo lo demas -> "sin dato".
FIXED_FRESH_CODES = {
    # Carrefour
    ("Carrefour", "Manzana roja"): "2300397000002",
    ("Carrefour", "Pan ciabatta o francés"): "2301656000009",
    ("Carrefour", "Tomate redondo"): "2300377000008",
    ("Carrefour", "Banana"): "2508844000005",
    ("Carrefour", "Frutillas frescas"): "2320016000008",
    ("Carrefour", "Pera fresca"): "2303810000009",
    ("Carrefour", "Papa blanca"): "2304645000004",
    ("Carrefour", "Batata"): "2302037000007",
    ("Carrefour", "Limón"): "2320003000004",
    ("Carrefour", "Bife de nalga para milanesa"): "2509788000007",
    ("Carrefour", "Calabaza cabutia o anco"): "2508753000004",
    ("Carrefour", "Cebolla blanca"): "2320056000006",
    ("Carrefour", "Carne picada especial magra"): "2506117000004",
    ("Carrefour", "Brócoli fresco"): "2320076000000",
    ("Carrefour", "Filet de merluza fresca"): "2506525000009",
    ("Carrefour", "Morrón rojo"): "2320045000000",
    ("Carrefour", "Zanahoria"): "2304291000007",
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
}

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
TARGETS_PATH = os.path.join(BASE_DIR, "config", "targets.json")
DATA_DIR = os.path.join(BASE_DIR, "data")
MENUDATA_PATH = os.path.join(DATA_DIR, "precios_menudata.json")
DATAPRECIOS_PATH = os.path.join(DATA_DIR, "precios_dataprecios.json")
DP_INDEX_PATH = os.path.join(DATA_DIR, "dp_index.json")
DP_SHARDS_DIR = os.path.join(DATA_DIR, "dp_shards")
MANIFEST_PATH = os.path.join(DATA_DIR, "manifest.json")
STATE_PATH = os.path.join(DATA_DIR, "chain_status.json")
FRESCOS_PATH = os.path.join(DATA_DIR, "frescos_revision_manual.json")
REVISION_PATH = os.path.join(DATA_DIR, "precios_revision.json")
REPORT_PATH = os.path.join(DATA_DIR, "last_run_report.json")


def set_github_output(name: str, value: str) -> None:
    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a", encoding="utf-8") as f:
            f.write(f"{name}={value}\n")


def extract_date_from_resource(res: dict) -> str:
    text = f"{res.get('name', '')} {res.get('url', '')}"
    m = re.search(r"(20\d{2}[-_]\d{2}[-_]\d{2})", text)
    if m:
        return m.group(1).replace("_", "-")
    lm = res.get("last_modified") or res.get("created") or ""
    return lm[:10] if lm else ""


def fetch_latest_retail_zip(target_name: str = "") -> dict:
    headers = {
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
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
        if target_name:
            norm_name = "".join(c for c in unicodedata.normalize("NFKD", name) if not unicodedata.combining(c))
            norm_target = "".join(c for c in unicodedata.normalize("NFKD", target_name.lower()) if not unicodedata.combining(c))
            if norm_target not in norm_name:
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


def is_caba_branch(prov: str, loc: str) -> bool:
    p = (prov or "").strip().lower()
    l = (loc or "").strip().lower()
    if p in ("ar-c", "caba"):
        return True
    if "autónoma de buenos aires" in p or "autonoma de buenos aires" in p or "capital federal" in p:
        return True
    if "autónoma de buenos aires" in l or "autonoma de buenos aires" in l or "capital federal" in l:
        return True
    return False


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

    target_name = ""
    if "--resource-name" in sys.argv:
        idx = sys.argv.index("--resource-name")
        if idx + 1 < len(sys.argv):
            target_name = sys.argv[idx + 1]

    simulate_missing = ""
    if "--simulate-missing-chain" in sys.argv:
        idx = sys.argv.index("--simulate-missing-chain")
        if idx + 1 < len(sys.argv):
            simulate_missing = sys.argv[idx + 1]

    simulate_failed_dl = "--simulate-failed-download" in sys.argv
    fail_on_alert = "--fail-on-alert" in sys.argv

    with open(TARGETS_PATH, "r", encoding="utf-8") as f:
        targets = json.load(f)

    target_eans = set(str(e) for e in targets.get("datapreciosEans", []))
    menu_ingredients = targets.get("menuDataIngredients", [])

    print("=== BOT DIARIO SEPA (ZONA CABA · MODA · CONTROL POR CADENA) ===")
    try:
        if simulate_failed_dl:
            raise RuntimeError("Simulacion de descarga fallida / timeout de red")
        res_info = fetch_latest_retail_zip(target_name)
    except Exception as exc:
        print(f"ERROR en descarga/consulta CKAN: {exc}. Se conservan archivos previos intactos.")
        set_github_output("error", str(exc))
        return 1

    print(f"Archivo SEPA: {res_info['name']} | fecha_dato={res_info['date']}")

    tmp_zip = os.path.join(DATA_DIR, "_tmp_sepa.zip")
    try:
        req = urllib.request.Request(res_info["url"], headers={"User-Agent": "SEPA-Daily-Bot/2.0"})
        with urllib.request.urlopen(req, timeout=180) as resp, open(tmp_zip, "wb") as out_f:
            while True:
                chunk = resp.read(1024 * 256)
                if not chunk:
                    break
                out_f.write(chunk)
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

    # Recopilar precios en CABA por cadena y por EAN (y frescos)
    chain_caba_branches = {}
    chain_present = {}
    chain_ean_prices = {}    # chain -> ean -> {desc, size, prices: []}
    chain_fresh_prices = {}  # chain -> ing_name -> {code, desc, prices_kg: []}

    try:
        with zipfile.ZipFile(tmp_zip, "r") as main_z:
            names_in_zip = main_z.namelist()
            for chain_key, cfg in CHAIN_CONFIG.items():
                if simulate_missing and chain_key.lower() == simulate_missing.lower():
                    print(f"  {chain_key}: SIMULADO AUSENTE (--simulate-missing-chain)")
                    chain_present[chain_key] = False
                    continue

                sub_zip_name = next((n for n in names_in_zip if cfg["pattern"] in n), None)
                if not sub_zip_name:
                    print(f"  {chain_key}: NO VINO en el ZIP ({cfg['pattern']})")
                    chain_present[chain_key] = False
                    continue

                chain_present[chain_key] = True
                sub_bytes = main_z.read(sub_zip_name)
                ean_buckets = defaultdict(lambda: {"desc": "", "size": "", "prices": []})
                fresh_buckets = defaultdict(lambda: {"code": "", "desc": "", "prices": []})
                fixed_for_chain = {
                    code: ing_name
                    for (ch, ing_name), code in FIXED_FRESH_CODES.items()
                    if ch == chain_key
                }

                with zipfile.ZipFile(io.BytesIO(sub_bytes), "r") as sub_z:
                    valid_caba_sucs = set()
                    if "sucursales.csv" in sub_z.namelist():
                        with sub_z.open("sucursales.csv") as bf:
                            b_reader = csv.reader(
                                bf.read().decode("utf-8-sig", errors="replace").splitlines(),
                                delimiter="|",
                            )
                            b_header = next(b_reader, None)
                            if b_header:
                                id_i = b_header.index("id_sucursal") if "id_sucursal" in b_header else 2
                                band_i = b_header.index("id_bandera") if "id_bandera" in b_header else 1
                                loc_i = b_header.index("sucursales_localidad") if "sucursales_localidad" in b_header else 12
                                prov_i = b_header.index("sucursales_provincia") if "sucursales_provincia" in b_header else 13
                                for row in b_reader:
                                    if len(row) <= max(id_i, prov_i):
                                        continue
                                    band_id = row[band_i].strip() if len(row) > band_i else ""
                                    if cfg["allow_banderas"] and band_id not in cfg["allow_banderas"]:
                                        continue
                                    if band_id in cfg["exclude_banderas"]:
                                        continue
                                    prov = row[prov_i].strip()
                                    loc = row[loc_i].strip() if len(row) > loc_i else ""
                                    if is_caba_branch(prov, loc):
                                        valid_caba_sucs.add(row[id_i].strip())

                    chain_caba_branches[chain_key] = len(valid_caba_sucs)

                    if valid_caba_sucs and "productos.csv" in sub_z.namelist():
                        with sub_z.open("productos.csv") as pf:
                            p_reader = csv.reader(
                                pf.read().decode("utf-8-sig", errors="replace").splitlines(),
                                delimiter="|",
                            )
                            p_header = next(p_reader, None)
                            if p_header:
                                ean_i = p_header.index("id_producto") if "id_producto" in p_header else 3
                                desc_i = p_header.index("productos_descripcion") if "productos_descripcion" in p_header else 5
                                price_i = p_header.index("productos_precio_lista") if "productos_precio_lista" in p_header else 9
                                ref_p_i = p_header.index("productos_precio_referencia") if "productos_precio_referencia" in p_header else 10
                                cant_i = p_header.index("productos_cantidad_referencia") if "productos_cantidad_referencia" in p_header else 11
                                unit_i = p_header.index("productos_unidad_medida_referencia") if "productos_unidad_medida_referencia" in p_header else 12
                                suc_i = p_header.index("id_sucursal") if "id_sucursal" in p_header else 2

                                for row in p_reader:
                                    if len(row) <= max(ean_i, desc_i, price_i):
                                        continue
                                    suc_id = row[suc_i].strip() if len(row) > suc_i else ""
                                    if suc_id not in valid_caba_sucs:
                                        continue
                                    ean = row[ean_i].strip()
                                    if not ean:
                                        continue
                                    try:
                                        price_val = float(row[price_i]) if row[price_i] else 0.0
                                    except ValueError:
                                        continue
                                    if price_val <= 0:
                                        continue

                                    desc = row[desc_i].strip()
                                    cant_ref = row[cant_i].strip() if len(row) > cant_i else ""
                                    unit_ref = row[unit_i].strip() if len(row) > unit_i else ""

                                    if ean in target_eans:
                                        b = ean_buckets[ean]
                                        if not b["desc"]:
                                            b["desc"] = desc
                                            b["size"] = extract_size_label(desc, cant_ref, unit_ref)
                                        b["prices"].append(round(price_val, 2))

                                    # Buscar frescos exclusivamente por codigo fijo aprobado
                                    if ean in fixed_for_chain:
                                        f_name = fixed_for_chain[ean]
                                        u_up = unit_ref.upper()
                                        try:
                                            ref_p = float(row[ref_p_i]) if len(row) > ref_p_i and row[ref_p_i] else price_val
                                        except ValueError:
                                            ref_p = price_val
                                        use_p = round(ref_p if ("KG" in u_up and ref_p > 0) else price_val, 2)
                                        fb = fresh_buckets[f_name]
                                        if not fb["code"]:
                                            fb["code"] = ean
                                            fb["desc"] = desc
                                        fb["prices"].append(use_p)

                chain_ean_prices[chain_key] = ean_buckets
                chain_fresh_prices[chain_key] = fresh_buckets
                print(
                    f"  {chain_key}: sucursales_CABA={chain_caba_branches[chain_key]} | "
                    f"EANs={len(ean_buckets)} | frescos={len(fresh_buckets)}"
                )
    finally:
        if os.path.exists(tmp_zip):
            os.remove(tmp_zip)

    if not any(chain_present.values()):
        print("ERROR: Ninguna cadena disponible en el ZIP. NO se pisa nada.")
        return 1

    # Cargar archivos previos para control por cadena (hasta 7 dias) y variacion >50%
    prev_dp = load_existing_json(DATAPRECIOS_PATH)
    prev_md = load_existing_json(MENUDATA_PATH)
    prev_dp_map = {}
    for row in prev_dp.get("productos", []):
        prev_dp_map[(str(row.get("ean", "")), row.get("cadena", ""))] = row

    prev_md_map = {}
    for row in prev_md.get("productos", []):
        prev_md_map[(row.get("ingrediente", ""), row.get("cadena", ""))] = row

    revision_alerts = []
    current_date = res_info["date"]

    # 1) Construir precios_dataprecios.json (por EAN y cadena en CABA, moda estadística)
    all_eans = set(k[0] for k in prev_dp_map.keys())
    for c_dict in chain_ean_prices.values():
        all_eans.update(c_dict.keys())

    dp_rows = []
    for ean in sorted(all_eans):
        sample_desc = ""
        sample_size = "1 u"
        for c in CHAIN_CONFIG:
            if c in chain_ean_prices and ean in chain_ean_prices[c]:
                sample_desc = chain_ean_prices[c][ean]["desc"]
                sample_size = chain_ean_prices[c][ean]["size"]
                break
        if not sample_desc:
            for c in CHAIN_CONFIG:
                old = prev_dp_map.get((ean, c))
                if old and old.get("producto"):
                    sample_desc = old["producto"]
                    sample_size = old.get("tamanio", "1 u")
                    break

        for c in CHAIN_CONFIG:
            if chain_present.get(c):
                bucket = chain_ean_prices[c].get(ean)
                if not bucket or not bucket["prices"]:
                    dp_rows.append({
                        "producto": sample_desc,
                        "ean": ean,
                        "tamanio": sample_size,
                        "cadena": c,
                        "zona": "CABA",
                        "sucursales_caba": chain_caba_branches.get(c, 0),
                        "precio": "sin dato",
                        "fecha_dato": current_date,
                    })
                    continue

                mode_p = statistical_mode(bucket["prices"])
                old_row = prev_dp_map.get((ean, c))
                old_p = old_row.get("precio") if old_row else None
                if isinstance(old_p, (int, float)) and old_p > 0:
                    pct = abs(mode_p - old_p) / old_p
                    if pct > 0.50:
                        revision_alerts.append({
                            "producto": bucket["desc"],
                            "ean": ean,
                            "cadena": c,
                            "precio_anterior": old_p,
                            "precio_nuevo": mode_p,
                            "variacion_pct": round(pct * 100, 1),
                            "fecha_dato": current_date,
                        })
                        mode_p = old_p

                dp_rows.append({
                    "producto": bucket["desc"],
                    "ean": ean,
                    "tamanio": bucket["size"],
                    "cadena": c,
                    "zona": "CABA",
                    "sucursales_caba": chain_caba_branches.get(c, 0),
                    "precio": mode_p,
                    "fecha_dato": current_date,
                })
            else:
                # Cadena ausente hoy: conservar ultimo dato real hasta 7 dias
                old_row = prev_dp_map.get((ean, c))
                if old_row and isinstance(old_row.get("precio"), (int, float)) and days_between(old_row.get("fecha_dato", ""), current_date) <= 7:
                    dp_rows.append(old_row)
                else:
                    dp_rows.append({
                        "producto": sample_desc,
                        "ean": ean,
                        "tamanio": sample_size,
                        "cadena": c,
                        "zona": "CABA",
                        "sucursales_caba": 0,
                        "precio": "sin dato",
                        "fecha_dato": old_row.get("fecha_dato", current_date) if old_row else current_date,
                    })

    # 2) Construir precios_menudata.json (solo los 57 ingredientes) + tabla de frescos para revision manual
    md_rows = []
    frescos_rows = []
    for item in menu_ingredients:
        ing_name = item["name"]
        eans = [str(e) for e in item.get("eans", [])]
        is_fresh = ing_name in FRESH_INGREDIENTS

        for c in CHAIN_CONFIG:
            if chain_present.get(c):
                matched_ean = next((e for e in eans if e in chain_ean_prices[c] and chain_ean_prices[c][e]["prices"]), None)
                if matched_ean:
                    b = chain_ean_prices[c][matched_ean]
                    mode_p = statistical_mode(b["prices"])
                    row_obj = {
                        "ingrediente": ing_name,
                        "producto": b["desc"],
                        "ean": matched_ean,
                        "tamanio": b["size"],
                        "cadena": c,
                        "zona": "CABA",
                        "sucursales_caba": chain_caba_branches.get(c, 0),
                        "precio": mode_p,
                        "fecha_dato": current_date,
                    }
                    md_rows.append(row_obj)
                    continue

                if is_fresh and ing_name in chain_fresh_prices[c] and chain_fresh_prices[c][ing_name]["prices"]:
                    fb = chain_fresh_prices[c][ing_name]
                    mode_p = statistical_mode(fb["prices"])
                    row_obj = {
                        "ingrediente": ing_name,
                        "producto": fb["desc"],
                        "ean": fb["code"],
                        "tamanio": "1 kg",
                        "cadena": c,
                        "zona": "CABA",
                        "sucursales_caba": chain_caba_branches.get(c, 0),
                        "precio": mode_p,
                        "fecha_dato": current_date,
                    }
                    md_rows.append(row_obj)
                    frescos_rows.append({
                        "ingrediente": ing_name,
                        "cadena": c,
                        "codigo": fb["code"],
                        "nombre_exacto": fb["desc"],
                        "precio_por_kilo": mode_p,
                        "fecha_dato": current_date,
                    })
                    continue

                md_rows.append({
                    "ingrediente": ing_name,
                    "producto": "sin dato",
                    "ean": "sin dato",
                    "tamanio": "sin dato",
                    "cadena": c,
                    "zona": "CABA",
                    "sucursales_caba": chain_caba_branches.get(c, 0),
                    "precio": "sin dato",
                    "fecha_dato": current_date,
                })
                if is_fresh:
                    frescos_rows.append({
                        "ingrediente": ing_name,
                        "cadena": c,
                        "codigo": "sin dato",
                        "nombre_exacto": "sin dato",
                        "precio_por_kilo": "sin dato",
                        "fecha_dato": current_date,
                    })
            else:
                if is_fresh and (c, ing_name) not in FIXED_FRESH_CODES:
                    md_rows.append({
                        "ingrediente": ing_name,
                        "producto": "sin dato",
                        "ean": "sin dato",
                        "tamanio": "sin dato",
                        "cadena": c,
                        "zona": "CABA",
                        "sucursales_caba": 0,
                        "precio": "sin dato",
                        "fecha_dato": current_date,
                    })
                    frescos_rows.append({
                        "ingrediente": ing_name,
                        "cadena": c,
                        "codigo": "sin dato",
                        "nombre_exacto": "sin dato",
                        "precio_por_kilo": "sin dato",
                        "fecha_dato": current_date,
                    })
                    continue
                old_row = prev_md_map.get((ing_name, c))
                if old_row and isinstance(old_row.get("precio"), (int, float)) and days_between(old_row.get("fecha_dato", ""), current_date) <= 7:
                    md_rows.append(old_row)
                    if is_fresh:
                        frescos_rows.append({
                            "ingrediente": ing_name,
                            "cadena": c,
                            "codigo": old_row.get("ean", "sin dato"),
                            "nombre_exacto": old_row.get("producto", "sin dato"),
                            "precio_por_kilo": old_row.get("precio", "sin dato"),
                            "fecha_dato": old_row.get("fecha_dato", current_date),
                        })
                else:
                    md_rows.append({
                        "ingrediente": ing_name,
                        "producto": "sin dato",
                        "ean": "sin dato",
                        "tamanio": "sin dato",
                        "cadena": c,
                        "zona": "CABA",
                        "sucursales_caba": 0,
                        "precio": "sin dato",
                        "fecha_dato": current_date,
                    })
                    if is_fresh:
                        frescos_rows.append({
                            "ingrediente": ing_name,
                            "cadena": c,
                            "codigo": "sin dato",
                            "nombre_exacto": "sin dato",
                            "precio_por_kilo": "sin dato",
                            "fecha_dato": current_date,
                        })

    # Control de precio absurdo en frescos (< 1/3 o > 3x de la mediana de las otras cadenas)
    fresh_by_ing = defaultdict(list)
    for row in md_rows:
        if row.get("ingrediente") in FRESH_INGREDIENTS and isinstance(row.get("precio"), (int, float)) and row["precio"] > 0:
            fresh_by_ing[row["ingrediente"]].append(row)

    absurd_fresh_alerts = []
    for ing_name, rows_ing in fresh_by_ing.items():
        if len(rows_ing) < 2:
            continue
        orig_by_chain = {r["cadena"]: r["precio"] for r in rows_ing}
        for row in rows_ing:
            others = [p for c_other, p in orig_by_chain.items() if c_other != row["cadena"] and isinstance(p, (int, float)) and p > 0]
            if not others:
                continue
            med = statistics.median(others)
            if med > 0 and (row["precio"] < med / 3.0 or row["precio"] > med * 3.0):
                bad_p = row["precio"]
                row["precio"] = "sin dato"
                absurd_fresh_alerts.append({
                    "tipo": "precio_absurdo_fresco",
                    "ingrediente": ing_name,
                    "cadena": row["cadena"],
                    "codigo": row.get("ean"),
                    "precio_descartado": bad_p,
                    "mediana_otras_cadenas": round(med, 2),
                    "fecha_dato": row.get("fecha_dato", current_date),
                })
                for fr in frescos_rows:
                    if fr.get("ingrediente") == ing_name and fr.get("cadena") == row["cadena"]:
                        fr["precio_por_kilo"] = "sin dato"
                        fr["motivo_descarte"] = f"absurdo ({bad_p} vs mediana {round(med, 2)})"

    if absurd_fresh_alerts:
        revision_alerts.extend(absurd_fresh_alerts)

    # Control de estado por cadena (avisar solo al desaparecer, volver o vencer >7 dias)
    prev_state_doc = load_existing_json(STATE_PATH)
    prev_chains_state = prev_state_doc.get("chains", {}) if isinstance(prev_state_doc, dict) else {}
    new_chains_state = {}
    chain_events = []

    for c in CHAIN_CONFIG:
        old_info = prev_chains_state.get(c, {})
        old_status = old_info.get("status", "present")
        if chain_present.get(c):
            new_status = "present"
            last_seen = current_date
            if old_status in ("missing", "expired"):
                chain_events.append(f"{c}: VOLVIO ({current_date})")
        else:
            last_seen = old_info.get("last_seen")
            if not last_seen:
                for row in md_rows:
                    if row.get("cadena") == c and isinstance(row.get("precio"), (int, float)):
                        last_seen = row.get("fecha_dato", current_date)
                        break
            last_seen = last_seen or current_date
            age = days_between(last_seen, current_date)
            if age > 7:
                new_status = "expired"
                if old_status != "expired":
                    chain_events.append(f"{c}: DATO VENCIDO (>{age} dias, ultimo {last_seen})")
            else:
                new_status = "missing"
                if old_status == "present":
                    chain_events.append(f"{c}: DESAPARECIO (ultimo dato {last_seen})")

        new_chains_state[c] = {
            "status": new_status,
            "last_seen": last_seen,
            "sucursales_caba": chain_caba_branches.get(c, 0),
        }

    missing_chains = [c for c, ok in chain_present.items() if not ok]
    data_age_days = days_between(current_date, datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    is_stale = data_age_days > 3
    prev_stale = prev_state_doc.get("stale", False) if isinstance(prev_state_doc, dict) else False
    if is_stale and not prev_stale:
        chain_events.append(f"GLOBAL: DATO VIEJO ({data_age_days} dias, fecha {current_date})")

    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump({"updated_at": current_date, "stale": is_stale, "chains": new_chains_state}, f, ensure_ascii=False, indent=2)

    set_github_output("stale", "true" if is_stale else "false")
    set_github_output("missing_chains", ",".join(missing_chains))
    set_github_output("chain_events", " | ".join(chain_events))
    set_github_output("absurd_count", str(len(absurd_fresh_alerts)))
    set_github_output("data_date", current_date)
    set_github_output("age_days", str(data_age_days))

    duration_sec = round(time.time() - t_start, 2)

    dp_doc = {
        "metadata": {
            "fuente": "datos.produccion.gob.ar/dataset/sepa-precios",
            "zona": "CABA",
            "metodo_precio": "moda estadistica por sucursales CABA (sin Express ni Maxi)",
            "fecha_dato_zip": current_date,
            "peso_zip_mb": zip_mb,
            "duracion_segundos": duration_sec,
            "cadenas_faltantes_hoy": missing_chains,
            "sucursales_caba_hoy": chain_caba_branches,
            "total_filas": len(dp_rows),
        },
        "productos": dp_rows,
    }

    md_doc = {
        "metadata": {
            "fuente": "datos.produccion.gob.ar/dataset/sepa-precios",
            "zona": "CABA",
            "metodo_precio": "moda estadistica por sucursales CABA (sin Express ni Maxi)",
            "fecha_dato_zip": current_date,
            "cadenas_faltantes_hoy": missing_chains,
            "sucursales_caba_hoy": chain_caba_branches,
            "ingredientes": len(menu_ingredients),
        },
        "productos": md_rows,
    }

    with open(DATAPRECIOS_PATH, "w", encoding="utf-8") as f:
        json.dump(dp_doc, f, ensure_ascii=False, separators=(",", ":"))
    with open(MENUDATA_PATH, "w", encoding="utf-8") as f:
        json.dump(md_doc, f, ensure_ascii=False, indent=2)
    with open(FRESCOS_PATH, "w", encoding="utf-8") as f:
        json.dump(frescos_rows, f, ensure_ascii=False, indent=2)

    # Generar indice liviano y 100 shards para DataPrecios (evita bajar 14 MB en celular)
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
        valid_prices = [r["precio"] for r in rows_e if isinstance(r.get("precio"), (int, float)) and r["precio"] > 0]
        min_p = min(valid_prices) if valid_prices else None
        prod_name, prod_size = dp_meta_by_ean[e]
        index_items.append([e, prod_name, prod_size, min_p, len(valid_prices)])

        bucket_id = f"{int(e) % 100:02d}" if e.isdigit() else f"{sum(ord(ch) for ch in e) % 100:02d}"
        shards[bucket_id][e] = [
            {
                "c": r["cadena"],
                "p": r["precio"],
                "f": r["fecha_dato"],
                "s": r["sucursales_caba"],
            }
            for r in rows_e
        ]

    generated_ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(DP_INDEX_PATH, "w", encoding="utf-8") as f:
        json.dump(
            {"fecha_dato_zip": current_date, "generated_at": generated_ts, "total_eans": len(index_items), "productos": index_items},
            f,
            ensure_ascii=False,
            separators=(",", ":"),
        )
    for bucket_id, bucket_data in shards.items():
        with open(os.path.join(DP_SHARDS_DIR, f"{bucket_id}.json"), "w", encoding="utf-8") as f:
            json.dump({"fecha_dato_zip": current_date, "generated_at": generated_ts, "productos": bucket_data}, f, ensure_ascii=False, separators=(",", ":"))

    with open(MANIFEST_PATH, "w", encoding="utf-8") as f:
        json.dump(
            {
                "version": generated_ts,
                "fecha_dato_zip": current_date,
                "cadenas_faltantes_hoy": missing_chains,
                "sucursales_caba_hoy": chain_caba_branches,
            },
            f,
            ensure_ascii=False,
            indent=2,
        )

    if revision_alerts:
        with open(REVISION_PATH, "w", encoding="utf-8") as f:
            json.dump({"fecha_dato": current_date, "items": revision_alerts}, f, ensure_ascii=False, indent=2)

    dp_kb = round(os.path.getsize(DATAPRECIOS_PATH) / 1024, 1)
    dp_idx_kb = round(os.path.getsize(DP_INDEX_PATH) / 1024, 1)
    md_kb = round(os.path.getsize(MENUDATA_PATH) / 1024, 1)
    print(f"OK! Generados en {duration_sec}s:")
    print(f"  precios_menudata.json: {md_kb} KB")
    print(f"  precios_dataprecios.json: {dp_kb} KB")
    print(f"  dp_index.json: {dp_idx_kb} KB + 100 shards en data/dp_shards/")
    print(f"  Cadenas faltantes hoy (conservando ultimo dato hasta 7d): {missing_chains}")
    if chain_events:
        print(f"  Eventos de cadena hoy: {chain_events}")
    if absurd_fresh_alerts:
        print(f"  Precios absurdos descartados hoy: {len(absurd_fresh_alerts)}")
    if fail_on_alert and (chain_events or absurd_fresh_alerts):
        print("ALERTA: job marcado como fallido para notificacion nativa de GitHub.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
