#!/usr/bin/env python3
"""
Bot diario de promociones bancarias y billeteras (5 supermercados, presencial CABA/GBA) - v2.
Regla central: copiar banco, días, porcentaje, medio de pago, tope y mínimo de la TARJETA
(en Día: banco del alt de imagen, resto del legal solo si está completo y claro).
El legal se usa SOLO para: vencimiento, zona (CABA/GBA), sucursal, validar % y tope, y detectar Maxi/MasGo.
"""

from __future__ import annotations

import calendar
import html as html_mod
import json
import re
import sys
import urllib.request
from datetime import datetime, date
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from playwright.sync_api import sync_playwright, BrowserContext

TZ_AR = ZoneInfo("America/Argentina/Buenos_Aires")
ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
PROMOS_PATH = DATA_DIR / "promos.json"
REGISTRO_PATH = DATA_DIR / "promos_registro.json"

UA_BOT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

DAY_NAMES = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
DAY_ASCII = {
    "lunes": "lunes",
    "martes": "martes",
    "miercoles": "miércoles",
    "miércoles": "miércoles",
    "jueves": "jueves",
    "viernes": "viernes",
    "sabado": "sábado",
    "sábado": "sábado",
    "domingo": "domingo",
}
JUMBO_DAY_MAP = {
    "1": "lunes", "2": "martes", "3": "miércoles", "4": "jueves",
    "5": "viernes", "6": "sábado", "7": "domingo", "0": "domingo",
}
MONTHS_ES = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4,
    "mayo": 5, "junio": 6, "julio": 7, "agosto": 8,
    "septiembre": 9, "setiembre": 9, "octubre": 10,
    "noviembre": 11, "diciembre": 12,
}


def now_ar() -> datetime:
    return datetime.now(TZ_AR)


def strip_html(raw: str) -> str:
    txt = re.sub(r"<br\s*/?>", " ", raw or "", flags=re.I)
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = html_mod.unescape(txt)
    return re.sub(r"\s+", " ", txt).strip()


def clean_text(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip()


def fetch_json(url: str) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": UA_BOT})
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read().decode("utf-8", errors="replace"))


def check_robots_allowed(url: str) -> tuple[bool, str]:
    parsed = urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    try:
        req = urllib.request.Request(robots_url, headers={"User-Agent": "DataPreciosBot/1.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            if resp.status >= 400:
                return False, f"robots.txt HTTP {resp.status}"
            body = resp.read().decode("utf-8", errors="replace")
    except Exception as e:
        return False, f"robots.txt error: {e}"

    in_star = False
    disallows: list[str] = []
    for raw in body.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        low = line.lower()
        if low.startswith("user-agent:"):
            in_star = line.split(":", 1)[1].strip().lower() == "*"
        elif in_star and low.startswith("disallow:"):
            path = line.split(":", 1)[1].strip()
            if path:
                disallows.append(path)

    req_path = parsed.path or "/"
    for d in disallows:
        if d == "/":
            return False, "robots.txt Disallow: /"
        clean_d = d.rstrip("*")
        if clean_d and req_path.startswith(clean_d):
            return False, f"robots.txt Disallow: {d}"
    return True, "ok"


def parse_dates_from_text(text: str, ref_year: int) -> tuple[date | None, date | None]:
    if not text:
        return None, None
    found: list[date] = []

    for m in re.finditer(r"\b(\d{1,2})/(\d{1,2})/(\d{2,4})\b", text):
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if y < 100:
            y += 2000
        if not (2024 <= y <= 2030):
            continue
        try:
            found.append(date(y, mo, d))
        except ValueError:
            pass

    for m in re.finditer(
        r"\b(\d{1,2})\s+de\s+(enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|noviembre|diciembre)(?:\s+(?:de|del)\s+(\d{4}))?\b",
        text,
        re.I,
    ):
        d = int(m.group(1))
        mo = MONTHS_ES[m.group(2).lower()]
        y = int(m.group(3)) if m.group(3) else ref_year
        if not (2024 <= y <= 2030):
            continue
        try:
            found.append(date(y, mo, d))
        except ValueError:
            pass

    for m in re.finditer(
        r"\b(\d{1,2})\s+al\s+(\d{1,2})\s+de\s+(enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|noviembre|diciembre)(?:\s+(?:de|del)\s+(\d{4}))?\b",
        text,
        re.I,
    ):
        d1, d2 = int(m.group(1)), int(m.group(2))
        mo = MONTHS_ES[m.group(3).lower()]
        y = int(m.group(4)) if m.group(4) else ref_year
        if not (2024 <= y <= 2030):
            continue
        try:
            found.append(date(y, mo, d1))
            found.append(date(y, mo, d2))
        except ValueError:
            pass

    for m in re.finditer(
        r"mes(?:es)?\s+de\s+(enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|noviembre|diciembre)(?:\s+y\s+(enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|noviembre|diciembre))?\s+(?:de|del)\s+(\d{4})",
        text,
        re.I,
    ):
        mo1 = MONTHS_ES[m.group(1).lower()]
        mo2 = MONTHS_ES[m.group(2).lower()] if m.group(2) else mo1
        y = int(m.group(3))
        if not (2024 <= y <= 2030):
            continue
        last_day = calendar.monthrange(y, mo2)[1]
        found.append(date(y, mo1, 1))
        found.append(date(y, mo2, last_day))

    if not found:
        return None, None
    mn, mx = min(found), max(found)
    if mn == mx:
        return None, mx
    return mn, mx


def extract_days_of_week(text: str) -> list[str]:
    low = (text or "").lower()
    if re.search(r"todos\s+los\s+d[ií]as|lunes\s+a\s+domingo", low):
        return list(DAY_NAMES)
    m_range = re.search(
        r"\b(lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bados?|domingos?)\s+a\s+(lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bados?|domingos?)\b",
        low,
    )
    if m_range:
        def canon_d(w: str) -> str:
            w = w.replace("á", "a").replace("é", "e")
            if w.startswith("sabado"):
                return "sábado"
            if w.startswith("domingo"):
                return "domingo"
            if w.startswith("miercoles"):
                return "miércoles"
            return w
        d1, d2 = canon_d(m_range.group(1)), canon_d(m_range.group(2))
        if d1 in DAY_NAMES and d2 in DAY_NAMES:
            i1, i2 = DAY_NAMES.index(d1), DAY_NAMES.index(d2)
            if i1 <= i2:
                return DAY_NAMES[i1 : i2 + 1]

    days: list[str] = []
    for key, canon in DAY_ASCII.items():
        if re.search(rf"\b{re.escape(key)}s?\b", low):
            if canon not in days:
                days.append(canon)
    return days


def extract_percentage(text: str) -> int | None:
    if not text:
        return None
    pcts: list[int] = []
    for m in re.finditer(r"(\d{1,2})(?:[.,]\d+)?\s*%", text):
        val = int(m.group(1))
        ctx = text[max(0, m.start() - 30) : min(len(text), m.end() + 30)].lower()
        if any(k in ctx for k in ("cftna", "cft", "tna", "tea", "0,00%", "0.00%", "iva")):
            continue
        if 5 <= val <= 80:
            pcts.append(val)
    return pcts[0] if pcts else None


def extract_tope(text: str) -> tuple[str | None, int | None, str | None]:
    if not text:
        return None, None, None
    low = text.lower()
    if re.search(r"sin\s+tope|sin\s+l[ií]mite\s+de\s+reintegro", low):
        return "Sin tope", 0, "sin_tope"

    m = re.search(
        r"(?:tope[^$\d]{0,55}\$\s*([\d\.]+))|"
        r"(?:tope\s+([\d\.]{4,}))|"
        r"(?:\$\s*([\d\.]+)\s*(?:de\s+tope|por\s+(?:mes|semana|d[ií]a|transacci[oó]n|evento|s[aá]bado|mi[eé]rcoles|fin\s+de\s+semana)))",
        low,
    )
    if not m:
        return None, None, None
    num_str = (m.group(1) or m.group(2) or m.group(3) or "").replace(".", "")
    monto = int(num_str) if num_str.isdigit() else None
    ctx = low[max(0, m.start() - 20) : min(len(low), m.end() + 55)]
    freq = None
    if re.search(r"por\s+mes|mensual", ctx):
        freq = "mensual"
    elif re.search(r"por\s+semana|semanal", ctx):
        freq = "semanal"
    elif re.search(r"por\s+d[ií]a|diario|por\s+evento|por\s+s[aá]bado|por\s+mi[eé]rcoles", ctx):
        freq = "diario"
    elif re.search(r"por\s+transacci[oó]n|por\s+compra|en\s+una\s+[uú]nica", ctx):
        freq = "por_transaccion"
    elif re.search(r"fin\s+de\s+semana", ctx):
        freq = "fin_de_semana"

    if monto is not None:
        freq_label = {
            "mensual": "por mes",
            "semanal": "por semana",
            "diario": "por día",
            "por_transaccion": "por transacción",
            "fin_de_semana": "por fin de semana",
        }.get(freq or "", "")
        label = f"${monto:,}".replace(",", ".") + (f" {freq_label}" if freq_label else "")
        return label, monto, freq
    return None, None, None


def extract_compra_minima(text: str) -> str | None:
    if not text:
        return None
    low = text.lower()
    if re.search(r"sin\s+m[ií]nimo\s+de\s+compra|sin\s+compra\s+m[ií]nima|\bsin\s+m[ií]nimo\b", low):
        return "Sin mínimo"
    m = re.search(
        r"(?:compra\s+m[ií]nima|m[ií]nimo\s+(?:de\s+)?compra|compras?\s+(?:iguales\s+o\s+)?(?:superiores|mayores)\s+a|a\s+partir\s+de)\s*(?:de|:)?\s*\$?\s*([\d\.]{4,})",
        low,
    )
    if m:
        num = int(m.group(1).replace(".", ""))
        return f"${num:,}".replace(",", ".")
    return None


def detect_bank_from_card(card_text: str, img_hint: str = "") -> str | None:
    """Detecta banco o billetera EXCLUSIVAMENTE a partir de la tarjeta (título/texto primero, luego logo). Nunca del legal."""
    bank_wallet_rules = [
        ("Club La Nación", r"club\s*la\s*naci[oó]n"),
        ("CencoPay", r"cencopay"),
        ("Carrefour Banco", r"carrefour[\s_-]*banco|tarjeta\s*carrefour|cuenta\s*digital\s*(?:de\s*)?carrefour"),
        ("Mi Carrefour", r"mi\s*carrefour"),
        ("Banco Provincia", r"banco\s*(?:de\s*la\s*)?provincia"),
        ("Cuenta DNI", r"cuenta[\s_-]*dni"),
        ("Banco Nación", r"banco\s*(?:de\s*la\s*)?naci[oó]n|\bbna\+?\b"),
        ("Banco Ciudad", r"banco\s*ciudad|\bbuepp\b"),
        ("Banco Credicoop", r"credicoop"),
        ("Banco Galicia", r"galicia"),
        ("Banco Santander", r"santander"),
        ("BBVA", r"\bbbva\b"),
        ("Banco Macro", r"\bmacro\b"),
        ("Banco ICBC", r"\bicbc\b"),
        ("Yoy (ICBC)", r"\byoy\b"),
        ("Banco Patagonia", r"patagonia"),
        ("Banco Hipotecario", r"hipotecario"),
        ("Banco Comafi", r"comafi"),
        ("Banco Columbia", r"columbia"),
        ("Banco Supervielle", r"supervielle"),
        ("Banco del Sol", r"banco\s*del\s*sol"),
        ("Banco Entre Ríos", r"entre\s*r[ií]os"),
        ("Mercado Pago", r"mercado[\s_-]*pago"),
        ("MODO", r"\bmodo\b"),
        ("Personal Pay", r"personal[\s_-]*pay"),
        ("Naranja X", r"naranja[\s_-]*x|\bnaranja\b"),
        ("Comunidad Coto", r"comunidad"),
        ("MâsClub", r"m[aâ]s\s*club|masclub"),
        ("Ciudadanía Porteña", r"ciudadan[ií]a\s*porte[nñ]a|tarjeta\s*ba"),
        ("Credicuotas", r"credicuotas"),
    ]
    segment_network_rules = [
        ("ANSES", r"\banses\b"),
        ("Jubilados", r"jubilados|pensionados"),
        ("Empleados Públicos", r"empleados\s*p[uú]blicos|municipales\s*y\s*provinciales"),
        ("American Express", r"american\s*express|\bamex\b"),
        ("Visa NFC", r"visa.*nfc|nfc.*visa"),
    ]
    # 1ra pasada: bancos/billeteras en texto o logo
    for source in (card_text, img_hint):
        low = (source or "").lower()
        if not low:
            continue
        for label, pat in bank_wallet_rules:
            if re.search(pat, low):
                return label
    # 2da pasada: nombres de archivos de logo en Coto/Carrefour
    low_img = (img_hint or "").lower()
    if "isologo" in low_img:
        return "Banco Provincia"
    if "ciudad" in low_img:
        return "Banco Ciudad"
    if "_mp" in low_img or "logo_mp" in low_img:
        return "Mercado Pago"
    # 3ra pasada: segmentos/redes (Jubilados, ANSES, Visa NFC, Amex) si no hubo banco específico
    for source in (card_text, img_hint):
        low = (source or "").lower()
        if not low:
            continue
        for label, pat in segment_network_rules:
            if re.search(pat, low):
                return label
    return None


def is_outside_caba_gba(legal_text: str) -> bool:
    """Regla 5: si el legal limita la promo a otras ciudades o provincias (ej. Jumbo Rosario, Empleados Públicos interior), excluir."""
    low = (legal_text or "").lower()
    if not low:
        return False
    # Casos explícitos de alcance acotado al interior sin CABA/GBA
    interior_only_patterns = [
        r"jumbo\s+rosario",
        r"jumbo\s+nuevocentro",
        r"venado\s+tuerto",
        r"exclusivo\s+(?:en\s+)?tiendas\s+de\s+entre\s+r[ií]os",
        r"solo\s+para\s+tiendas\s+de\s+corrientes",
        r"club\s+r[ií]o\s+negro",
        r"club\s+la\s+gaceta",
        r"andes\s+pass",
        r"club\s+la\s+voz",
        r"club\s+la\s+capital",
        r"v[aá]lid[oa]\s+[uú]nicamente\s+en\s+(?:las\s+)?(?:sucursales|tiendas)\s+de\s+(?!caba|buenos\s+aires|amba|gran\s+buenos\s+aires)",
        r"exclusivo\s+(?:para\s+)?(?:sucursales|tiendas)\s+de\s+(?:c[oó]rdoba|mendoza|tucum[aá]n|rosario|santa\s+fe|salta|jujuy|neuqu[eé]n|mar\s+del\s+plata)",
    ]
    if any(re.search(p, low) for p in interior_only_patterns):
        if not re.search(r"\bcaba\b|capital\s+federal|\bgba\b|gran\s+buenos\s+aires|rep[uú]blica\s+argentina|todo\s+el\s+pa[ií]s", low):
            return True
    # Empleados públicos Carrefour: lista ciudades/provincias del interior sin CABA ni PBA/GBA
    if "empleados" in low and ("provincias" in low or "municipales" in low or "públicos" in low):
        if not re.search(r"\bcaba\b|capital\s+federal|\bgba\b|gran\s+buenos\s+aires|provincia\s+de\s+buenos\s+aires|buenos\s+aires", low):
            return True
    return False


def evaluate_raw_promo(raw: dict[str, Any], today: date) -> tuple[dict[str, Any] | None, str | None]:
    super_name = raw["super"]
    card_text = clean_text(raw.get("card_text", ""))
    legal_text = clean_text(raw.get("legal_text", ""))
    low_card = card_text.lower()
    low_legal = legal_text.lower()
    is_dia_image_mode = bool(raw.get("is_dia_image_mode"))

    # 1. Banco o billetera SOLO de la tarjeta (logo / título / campo propio). Nunca del legal.
    banco = raw.get("card_bank") or detect_bank_from_card(
        raw.get("card_bank_text", "") or card_text,
        raw.get("card_bank_hint", ""),
    )
    if not banco:
        return None, "sin_banco_en_tarjeta"

    # Cuotas sin interés (sin % descuento) -> excluir
    if re.search(r"cuotas\s+sin\s+inter[eé]s", low_card) and not extract_percentage(card_text):
        return None, "solo_cuotas_sin_interes"

    # Legal: verificar si vale en sucursal (excluir solo online)
    if re.search(r"exclusivo\s+online|solo\s+online|no\s+aplica\s+para\s+venta\s+presencial|no\s+v[aá]lido\s+en\s+tiendas|no\s+v[aá]lido\s+en\s+sucursales", f"{low_card} {low_legal}"):
        if not re.search(r"presencial|sucursales|hipermercados|tiendas\s+f[ií]sicas|locales\s+habilitados", low_legal):
            return None, "solo_online"

    # Legal: verificar zona CABA/GBA (Regla 5)
    if is_outside_caba_gba(legal_text):
        return None, "fuera_de_caba_gba"

    # Legal: detectar si el legal pertenece a otra promo
    if legal_text:
        if (banco == "Ciudadanía Porteña" and "naranja x" in low_legal) or (
            banco == "Banco Credicoop" and "visa nfc" in low_legal and "credicoop" not in low_legal
        ):
            return None, "legal_otra_promo"
        if super_name == "Carrefour" and banco == "Mercado Pago" and "no válida" in low_legal and "aplicación de mercado pago" in low_legal:
            return None, "legal_contradictorio_mercado_pago"

    # 2. Días: solo del encabezado / campo días de la tarjeta (en Día: del legal)
    if is_dia_image_mode:
        dias = extract_days_of_week(legal_text)
    else:
        dias = raw.get("card_days") or extract_days_of_week(raw.get("card_days_text", "") or card_text)
    if not dias:
        return None, "sin_dias_en_tarjeta"

    # 3. Porcentaje: de la tarjeta (en Día: del legal), y comprobar que el legal no contradiga
    pct_card = None if is_dia_image_mode else extract_percentage(card_text)
    pct_legal = extract_percentage(legal_text)
    if is_dia_image_mode:
        if pct_legal is None:
            return None, "falta_porcentaje_en_legal"
        porcentaje = pct_legal
    else:
        if pct_card is None:
            return None, "falta_porcentaje_en_tarjeta"
        if pct_legal is not None and pct_card != pct_legal:
            return None, f"porcentaje_contradictorio ({pct_card}% vs {pct_legal}%)"
        porcentaje = pct_card

    # 4. Tope: copiar de la tarjeta (en Día: del legal), validar contra legal si ambos informan
    tope_card_lbl, tope_card_m, tope_card_f = (None, None, None) if is_dia_image_mode else extract_tope(card_text)
    tope_legal_lbl, tope_legal_m, tope_legal_f = extract_tope(legal_text)
    if not is_dia_image_mode:
        if tope_card_m is not None and tope_legal_m is not None and tope_card_m != tope_legal_m:
            return None, f"tope_monto_contradictorio ({tope_card_m} vs {tope_legal_m})"
        if tope_card_f is not None and tope_legal_f is not None and tope_card_f != tope_legal_f:
            return None, f"tope_frecuencia_contradictoria ({tope_card_f} vs {tope_legal_f})"
    tope_final = (tope_legal_lbl if is_dia_image_mode else (tope_card_lbl or tope_legal_lbl)) or "no informado"

    # 4b. Regla 2: Naranja X solo si la tarjeta dice el plan (Inicial, Turbo o Épico)
    if banco == "Naranja X" and not re.search(r"plan\s+(?:inicial|turbo|[eé]pico)", low_card):
        return None, "naranja_sin_plan_en_tarjeta"

    # 4c. Regla 4: Si el legal limita la promo a un banco/billetera específico que la tarjeta no nombra, ocultarla
    if legal_text and banco in ("Visa NFC", "American Express"):
        for bank_kw, bank_pat in [
            ("Cuenta DNI", r"cuenta\s*dni"),
            ("Banco Provincia", r"banco\s*(?:de\s*la\s*)?provincia"),
            ("Banco Ciudad", r"banco\s*ciudad"),
            ("Banco Nación", r"banco\s*(?:de\s*la\s*)?naci[oó]n"),
        ]:
            if re.search(bank_pat, low_legal) and not re.search(bank_pat, low_card):
                return None, f"legal_limita_otro_banco ({bank_kw})"
    if legal_text and re.search(r"(?:con\s+qr(?:\s+de)?|a\s+trav[eé]s\s+de|desde\s+(?:la\s+)?app)\s+modo\b|\bapp\s+modo\b", low_legal) and not re.search(r"excepto\s+modo", low_legal):
        if not re.search(r"\bmodo\b|buepp", low_card):
            return None, "legal_limita_otro_banco (MODO)"

    # 4d. Regla 5: Si el legal tiene varios tramos o carteras, % y tope deben coincidir con la cartera nombrada en tarjeta
    tier_match = re.search(r"(?:cartera\s+(?:patagonia\s+)?(plus|singular|cl[aá]sica)|plan\s+(sueldo|inicial|turbo|[eé]pico))", low_card)
    if tier_match and legal_text:
        tier_name = (tier_match.group(1) or tier_match.group(2) or "").lower()
        # Buscar tramo específico de esa cartera en el legal (dividiendo por "(1)", "(2)" o líneas/oraciones sin cortar en punto de miles)
        tramos = re.split(r"(?=\(\d+\))", low_legal)
        seg_txt = next((t for t in tramos if tier_name in t), "")
        if not seg_txt:
            seg_m = re.search(rf"([^\n;]{{0,240}}{re.escape(tier_name)}[^\n;]{{0,240}})", low_legal)
            seg_txt = seg_m.group(1) if seg_m else ""
        if seg_txt:
            seg_pct = extract_percentage(seg_txt)
            _, seg_tope_m, _ = extract_tope(seg_txt)
            if seg_pct is not None and seg_pct != porcentaje:
                return None, f"contradiccion_tramo_cartera ({tier_name}: card {porcentaje}% vs legal {seg_pct}%)"
            if seg_tope_m is not None and tope_card_m is not None and seg_tope_m != tope_card_m:
                return None, f"contradiccion_tope_cartera ({tier_name}: card {tope_card_m} vs legal {seg_tope_m})"

    # 5. Vencimiento: del legal (o campo propio de fin de vigencia)
    ini_card, fin_card = parse_dates_from_text(card_text, today.year)
    ini_legal, fin_legal = parse_dates_from_text(legal_text, today.year)
    if raw.get("forced_end_date"):
        fin_legal = fin_legal or raw["forced_end_date"]
    if raw.get("forced_start_date"):
        ini_legal = ini_legal or raw["forced_start_date"]

    vencimiento = fin_legal or fin_card
    if vencimiento is None:
        return None, "sin_vencimiento"
    if vencimiento < today:
        return None, f"vencida ({vencimiento.isoformat()})"
    if fin_card is not None and fin_legal is not None and fin_card != fin_legal:
        return None, f"fecha_fin_contradictoria ({fin_card.isoformat()} vs {fin_legal.isoformat()})"
    if ini_card is not None and today < ini_card:
        return None, f"no_iniciada_card ({ini_card.isoformat()})"
    if ini_legal is not None and today < ini_legal:
        return None, f"no_iniciada_legal ({ini_legal.isoformat()})"

    # 6. Medio de pago y compra mínima: copiar texto de la tarjeta tal cual sin cortar palabras ni frases
    if is_dia_image_mode:
        medio_pago = "no informado"
        m_mp = re.search(
            r"(?:abonando|pagando|compras\s+realizadas|v[aá]lido\s+para\s+pagos)\s+(?:exclusivamente\s+)?(?:con|a\s+trav[eé]s\s+de|mediante)\s+([^\n;]{8,400})",
            legal_text,
            re.I,
        )
        if m_mp:
            medio_pago = clean_text(m_mp.group(1))
        compra_min = extract_compra_minima(legal_text) or "no informado"
    else:
        raw_mp = clean_text(raw.get("card_medio_pago") or card_text)
        # Sacar repetición del porcentaje al principio (ej. "10% · de descuento · ", "25% DE DESCUENTO ")
        raw_mp = re.sub(
            r"^(?:\d{1,2}(?:[.,]\d+)?\s*%\s*(?:·\s*)?(?:de\s+(?:descuento|reintegro|ahorro)\s*(?:·\s*)?)?)+",
            "",
            raw_mp,
            flags=re.I,
        ).strip(" ·-")
        raw_mp = re.sub(r"\s*(?:Ver\s+exclusiones(?:\s+en\s+el\s+legal)?|Ver\s+legales?)\.?\s*$", "", raw_mp, flags=re.I).strip()
        medio_pago = raw_mp or "no informado"
        compra_min = extract_compra_minima(card_text) or extract_compra_minima(legal_text) or "no informado"

    # Regla 3: Si no se sabe cómo hay que pagar, ocultarla
    if medio_pago == "no informado" or not re.search(
        r"tarjeta|cr[eé]dito|d[eé]bito|prepaga|\bqr\b|\bmodo\b|mercado\s*pago|billetera|cuenta\s*(?:digital|dni)|efectivo|\bnfc\b|buepp|\bdni\b|mi\s*carrefour|m[aâ]s\s*club|masclub|club\s*la\s*naci[oó]n|personal\s*pay|naranja\s*x|cencopay|todos\s+los\s+medios|desde\s+(?:tu\s+)?app|desde\s+app",
        medio_pago.lower(),
    ):
        return None, "sin_medio_pago_explicito"

    # Tipo: si un lado dice "descuento" y el otro "reintegro", poner "reintegro"
    combined_low = f"{low_card} {low_legal}"
    tipo = "reintegro" if re.search(r"reintegro|cashback|bonificaci[oó]n\s+en\s+(?:el\s+)?resumen", combined_low) else "descuento"

    # Solo Maxi o MasGo (detectado en legal/tarjeta)
    solo_formato = None
    if super_name == "Carrefour" and re.search(r"exclusiv[oa][^.\n]{0,40}carrefour\s+maxi", combined_low):
        solo_formato = "Carrefour Maxi"
    elif super_name == "ChangoMas" and (
        re.search(r"exclusiv[oa]\s+(?:en\s+)?(?:todas\s+las\s+)?(?:tiendas|locales)?\s*(?:f[ií]sicas\s+)?masgo", combined_low)
        or (re.search(r"\bmasgo\b", combined_low) and not re.search(r"changom[aâ]s", combined_low))
    ):
        solo_formato = "MasGo"

    # Regla 6: No mostrar exclusiones extraídas del legal. En su lugar, en todas: "Tiene exclusiones. Ver condiciones"
    exclusiones = "Tiene exclusiones. Ver condiciones"

    # Regla 1: Condición especial solo si está en la tarjeta (nunca del legal). Si dice adicional para jubilados, la promo general es para todos.
    cond_parts: list[str] = []
    if not is_dia_image_mode:
        if re.search(r"jubilados|pensionados", low_card) and not re.search(r"adicional\s+(?:si\s+sos\s+|para\s+)?jubilado", low_card):
            cond_parts.append("Jubilados y pensionados")
        if re.search(r"plan\s+sueldo\s+plus", low_card):
            cond_parts.append("Plan Sueldo Plus")
        elif re.search(r"plan\s+sueldo|cobren\s+sus\s+haberes", low_card):
            cond_parts.append("Plan Sueldo")
        if re.search(r"anses.*mayor(?:es)?\s+de\s+60|mayor(?:es)?\s+de\s+60.*anses", low_card):
            cond_parts.append("Beneficiarios ANSES o mayores de 60 años")
        elif re.search(r"\banses\b", low_card):
            cond_parts.append("Beneficiarios ANSES")
        if re.search(r"empleados\s+p[uú]blicos|municipales\s+y\s+provinciales", low_card):
            cond_parts.append("Empleados Públicos")
        if re.search(r"plan\s+[eé]pico", low_card):
            cond_parts.append("Plan Épico")
        elif re.search(r"plan\s+turbo", low_card):
            cond_parts.append("Plan Turbo")
        elif re.search(r"plan\s+inicial", low_card):
            cond_parts.append("Plan Inicial")
    condicion_especial = "; ".join(cond_parts) if cond_parts else "no informado"

    return {
        "super": super_name,
        "banco_billetera": banco,
        "tipo": tipo,
        "porcentaje": porcentaje,
        "medio_pago": medio_pago,
        "dias": dias,
        "tope": tope_final,
        "compra_minima": compra_min,
        "exclusiones": exclusiones,
        "condicion_especial": condicion_especial,
        "solo_formato": solo_formato,
        "vencimiento": vencimiento.isoformat(),
        "vencimiento_formatted": vencimiento.strftime("%d/%m/%Y"),
        "link": raw["link"],
    }, None


def scrape_carrefour(ctx: BrowserContext) -> list[dict[str, Any]]:
    url = "https://www.carrefour.com.ar/descuentos-bancarios"
    page = ctx.new_page()
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
        for _ in range(25):
            body = page.locator("body").inner_text()
            if "Ver legal" in body and "No hay promociones vigentes" not in body:
                break
            page.wait_for_timeout(1000)
        page.wait_for_timeout(1500)

        return page.evaluate("""async () => {
            const btns = [...document.querySelectorAll('button, [role="button"], a')].filter(b => /^ver legal$/i.test((b.innerText || '').trim()));
            for (const b of btns) { try { b.click(); } catch {} }
            await new Promise(r => setTimeout(r, 900));
            const results = [];
            const seen = new Set();
            const legalBtns = [...document.querySelectorAll('button, [role="button"], a')].filter(b => /^(ver|ocultar) legal$/i.test((b.innerText || '').trim()));
            for (const b of legalBtns) {
                let card = b.parentElement;
                let chosen = null;
                let imgsTxt = '';
                for (let k = 0; k < 7 && card; k++) {
                    const t = (card.innerText || '').trim();
                    const parts = t.split(/(?:ver|ocultar) legal/i);
                    if (parts.length >= 2 && /%/.test(parts[0]) && parts[1].trim().length > 40 && t.length < 5000) {
                        chosen = t;
                        imgsTxt = [...card.querySelectorAll('img')].map(im => (im.alt || '') + ' ' + (im.src || '').split('/').pop()).join(' ');
                        break;
                    }
                    card = card.parentElement;
                }
                if (!chosen) continue;
                const key = chosen.slice(0, 120);
                if (seen.has(key)) continue;
                seen.add(key);
                const parts = chosen.split(/(?:ver|ocultar) legal/i);
                const cardPart = (parts[0] || chosen).trim();
                const lines = cardPart.split('\\n').map(s => s.trim()).filter(Boolean);
                results.push({
                    super: 'Carrefour',
                    card_text: cardPart,
                    card_days_text: lines[0] || '',
                    card_bank_text: cardPart,
                    card_bank_hint: imgsTxt,
                    card_medio_pago: lines.slice(2).join(' · '),
                    legal_text: (parts.slice(1).join(' ') || '').trim(),
                    link: location.href,
                });
            }
            return results;
        }""")
    finally:
        page.close()


def scrape_dia(ctx: BrowserContext) -> list[dict[str, Any]]:
    url = "https://diaonline.supermercadosdia.com.ar/medios-de-pago-y-promociones"
    page = ctx.new_page()
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(4500)
        try:
            todos = page.locator("button, div[role='button'], span").filter(has_text=re.compile(r"^Todos$", re.I)).first
            if todos.count() > 0:
                todos.click(timeout=3000)
                page.wait_for_timeout(1200)
        except Exception:
            pass

        results: list[dict[str, Any]] = []
        btns = page.locator("button, a").filter(has_text=re.compile(r"^Ver Legales$", re.I))
        seen = set()
        for i in range(btns.count()):
            try:
                btn = btns.nth(i)
                info = btn.evaluate("""el => {
                    const card = el.closest('div[class*="card"]') || el.parentElement?.parentElement || el.parentElement;
                    const imgs = [...(card?.querySelectorAll('img') || [])].map(i => i.alt || '').join(' ');
                    return { cardText: (card?.innerText || '').trim(), imgAlt: imgs };
                }""")
                btn.click(timeout=4000)
                page.wait_for_timeout(450)
                legal_text = page.evaluate("""() => {
                    const m = document.querySelector('[class*="card_detail__modal"], [role="dialog"]');
                    return m ? m.innerText : '';
                }""")
                closed = page.evaluate("""() => {
                    const m = document.querySelector('[class*="card_detail__modal"], [role="dialog"]');
                    if (!m) return false;
                    const closeBtn = m.querySelector('button, [role="button"], [class*="close"]');
                    if (closeBtn) { closeBtn.click(); return true; }
                    return false;
                }""")
                if not closed:
                    page.keyboard.press("Escape")
                page.wait_for_timeout(200)

                # Regla 6: banco del texto alternativo de la imagen ("Promoción bancaria: <banco>")
                alt_raw = re.sub(r"promoci[oó]n\s+bancaria\s*:\s*", "", info["imgAlt"], flags=re.I).strip()
                sig = clean_text(alt_raw) + "|" + clean_text(legal_text)[:100]
                if sig not in seen and legal_text:
                    seen.add(sig)
                    results.append({
                        "super": "Dia",
                        "is_dia_image_mode": True,
                        "card_text": info["cardText"],
                        "card_bank_hint": alt_raw,
                        "legal_text": legal_text,
                        "link": url,
                    })
            except Exception:
                try:
                    page.keyboard.press("Escape")
                except Exception:
                    pass
        return results
    finally:
        page.close()


def scrape_jumbo() -> list[dict[str, Any]]:
    data = fetch_json("https://www.jumbo.com.ar/api/dataentities/JN/documents/bankDiscount?_fields=value,id&an=jumboargentina")
    items = json.loads(data["value"]) if isinstance(data.get("value"), str) else data.get("value", [])
    results: list[dict[str, Any]] = []
    for it in items:
        websites = [str(w).lower() for w in (it.get("websites") or [])]
        if websites and not any("jumbo" in w for w in websites):
            continue
        disc_txt = str(it.get("discountText") or "")
        if "cuota" in disc_txt.lower():
            continue
        info = strip_html(str(it.get("info") or ""))
        legals = strip_html(str(it.get("legals") or ""))
        pct = str(it.get("discount") or "")
        card_text = f"{pct}% {disc_txt} {info}".strip()

        banks = it.get("banks") or []
        bank_hint = " ".join(str(b.get("name") or "") + " " + str(b.get("refId") or "") for b in banks if isinstance(b, dict))
        days = [JUMBO_DAY_MAP[str(d)] for d in (it.get("days") or []) if str(d) in JUMBO_DAY_MAP]

        end_ts = int(it.get("dateEnd") or 0)
        start_ts = int(it.get("dateStart") or 0)
        forced_end = datetime.fromtimestamp(end_ts, TZ_AR).date() if end_ts > 0 else None
        forced_start = datetime.fromtimestamp(start_ts, TZ_AR).date() if start_ts > 0 else None

        medio_jumbo = re.sub(r"^(?:[\d.,]+\s*%\s*|%\s*)+", "", clean_text(f"{disc_txt} {info}")).strip()
        results.append({
            "super": "Jumbo",
            "card_text": card_text,
            "card_bank_hint": bank_hint,
            "card_days": days,
            "card_medio_pago": medio_jumbo,
            "legal_text": legals,
            "forced_end_date": forced_end,
            "forced_start_date": forced_start,
            "link": "https://www.jumbo.com.ar/descuentos-del-dia",
        })
    return results


def scrape_changomas() -> list[dict[str, Any]]:
    items = fetch_json("https://www.masonline.com.ar/_v/private/gdn-services/content/banks-promotions?_from=0&_to=99")
    results: list[dict[str, Any]] = []
    for it in items:
        if it.get("active") is False:
            continue
        if it.get("ecommerce") and not (it.get("hyper") or it.get("market") or it.get("express") or it.get("maxi")):
            continue
        pct = it.get("discount_percentage")
        if not pct:
            continue
        title = strip_html(str(it.get("title") or ""))
        sub = strip_html(str(it.get("sub_title") or ""))
        valid_txt = strip_html(str(it.get("validText") or ""))
        legal = strip_html(str(it.get("legal") or ""))
        img_card = str(it.get("img_card") or it.get("img") or "")
        card_text = f"{pct}% {title} {sub} {valid_txt}".strip()

        days = [DAY_NAMES[idx] for idx, eng in enumerate(["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]) if it.get(eng)]
        def parse_ar_iso(val: Any) -> date | None:
            if not val:
                return None
            s = str(val).strip()
            try:
                if "T" in s:
                    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(TZ_AR).date()
                return date.fromisoformat(s[:10])
            except ValueError:
                return None

        forced_end = parse_ar_iso(it.get("active_to"))
        forced_start = parse_ar_iso(it.get("active_from"))

        results.append({
            "super": "ChangoMas",
            "card_text": card_text,
            "card_bank_text": f"{title} {sub}",
            "card_bank_hint": img_card,
            "card_days": days,
            "card_medio_pago": clean_text(f"{title} · {sub}"),
            "legal_text": legal,
            "forced_end_date": forced_end,
            "forced_start_date": forced_start,
            "link": "https://www.masonline.com.ar/promociones-bancarias",
        })
    return results


def scrape_coto(ctx: BrowserContext) -> list[dict[str, Any]]:
    term_json = fetch_json("https://www.coto.com.ar/sitios/cdigi/terminos-descuentos?format=json")
    term_html = "".join("\n" + str(m["content"]) for m in term_json.get("Main", []) if m.get("content"))
    legal_blocks: list[tuple[str, str]] = []
    parts = re.split(r'<div[^>]*id=["\'](legal-[^"\']+)["\'][^>]*>', term_html, flags=re.I)
    for idx in range(1, len(parts) - 1, 2):
        leg_body = strip_html(parts[idx + 1].split("<!--")[0])
        if leg_body:
            legal_blocks.append((parts[idx].replace("-", " "), leg_body))

    url = "https://www.coto.com.ar/descuentos"
    page = ctx.new_page()
    results: list[dict[str, Any]] = []
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(7000)
        try:
            suc = page.get_by_text("Sucursales", exact=True).first
            if suc.count() > 0:
                suc.click(timeout=4000)
                page.wait_for_timeout(1500)
        except Exception:
            pass

        seen_coto = set()
        day_locs = page.locator("button, a, div, li").filter(
            has_text=re.compile(r"^\s*(S[aá]bado|Domingo|Lunes|Martes|Mi[eé]rcoles|Jueves|Viernes)\s+\d{1,2}\s*$", re.I)
        )
        tab_texts = []
        for i in range(day_locs.count()):
            try:
                t = clean_text(day_locs.nth(i).inner_text())
                if len(t) <= 20 and t not in tab_texts:
                    tab_texts.append(t)
            except Exception:
                pass

        for t_lbl in tab_texts[:7]:
            try:
                page.get_by_text(t_lbl, exact=True).first.click(timeout=3000)
                page.wait_for_timeout(900)
                cards = page.evaluate("""() => {
                    const out = [];
                    const els = [...document.querySelectorAll('div, article, li')];
                    for (const c of els) {
                        if (c.offsetParent === null) continue;
                        const txt = (c.innerText || '').trim();
                        if (/%/.test(txt) && txt.length >= 45 && txt.length <= 700 && /descuento|reintegro/i.test(txt) && !/Sabado 26.*Domingo 27/i.test(txt)) {
                            const imgs = [...c.querySelectorAll('img')].map(im => (im.alt || '') + ' ' + (im.src || '').split('/').pop()).join(' ');
                            out.push({ txt, imgs });
                        }
                    }
                    return out;
                }""")
                day_word = DAY_ASCII.get(t_lbl.lower().split()[0], "")
                for item in cards:
                    txt = re.sub(r"^(?:L\s+M\s+M\s+J\s+V\s+S\s+D\s*)+", "", clean_text(item["txt"])).strip()
                    if re.search(r"\bOnline\b", txt) and not re.search(r"\bSucursal\b", txt):
                        continue
                    sig = f"{day_word}|{txt[:90]}"
                    if sig in seen_coto:
                        continue
                    seen_coto.add(sig)
                    banco_c = detect_bank_from_card(txt, item["imgs"])
                    matched_legal = ""
                    if banco_c:
                        b_tok = banco_c.lower().split()[0]
                        for lt, lb in legal_blocks:
                            if "online" in lt.lower() and "presencial" not in lt.lower():
                                continue
                            if b_tok in lt.lower():
                                matched_legal = lb
                                break
                    # Si el legal indica días específicos (ej. "LOS DÍAS JUEVES"), validar que coincida con la pestaña actual
                    legal_days = extract_days_of_week(matched_legal)
                    if day_word and legal_days and day_word not in legal_days:
                        continue
                    results.append({
                        "super": "Coto",
                        "card_text": txt,
                        "card_bank_text": txt,
                        "card_bank_hint": item["imgs"],
                        "card_days": [day_word] if day_word else [],
                        "card_medio_pago": txt,
                        "legal_text": matched_legal,
                        "link": url,
                    })
            except Exception:
                pass
    finally:
        page.close()
    return results


def main() -> int:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    today_dt = now_ar()
    today = today_dt.date()
    today_iso = today.isoformat()
    is_start_of_month = today.day in (1, 2, 3)

    prev_data: dict[str, Any] = {}
    if PROMOS_PATH.exists():
        try:
            prev_data = json.loads(PROMOS_PATH.read_text(encoding="utf-8"))
        except Exception:
            prev_data = {}

    prev_promos_by_super: dict[str, list[dict[str, Any]]] = {}
    for p in prev_data.get("promos", []):
        prev_promos_by_super.setdefault(p["super"], []).append(p)
    prev_dates = prev_data.get("fecha_lectura_por_super", {})

    final_promos: list[dict[str, Any]] = []
    fecha_lectura_por_super: dict[str, str] = {}
    estado_por_super: dict[str, Any] = {}
    registro_ocultas: list[dict[str, Any]] = []

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        context = browser.new_context(user_agent=UA_BOT, viewport={"width": 1366, "height": 900}, locale="es-AR")

        jobs = [
            ("Carrefour", "https://www.carrefour.com.ar/descuentos-bancarios", lambda: scrape_carrefour(context)),
            ("Dia", "https://diaonline.supermercadosdia.com.ar/medios-de-pago-y-promociones", lambda: scrape_dia(context)),
            ("Coto", "https://www.coto.com.ar/descuentos", lambda: scrape_coto(context)),
            ("Jumbo", "https://www.jumbo.com.ar/descuentos-del-dia", scrape_jumbo),
            ("ChangoMas", "https://www.masonline.com.ar/promociones-bancarias", scrape_changomas),
        ]

        for super_name, url, fn in jobs:
            allowed, r_msg = check_robots_allowed(url)
            prev_list = prev_promos_by_super.get(super_name, [])
            if not allowed:
                final_promos.extend(prev_list)
                fecha_lectura_por_super[super_name] = prev_dates.get(super_name, today_iso)
                estado_por_super[super_name] = {"status": "robots_blocked_preserved", "count": len(prev_list), "detail": r_msg}
                continue

            try:
                raw_list = fn()
                kept: list[dict[str, Any]] = []
                hidden: list[dict[str, Any]] = []
                by_dedup: dict[tuple, dict[str, Any]] = {}

                for raw in raw_list:
                    norm, motivo = evaluate_raw_promo(raw, today)
                    if norm is None:
                        hidden.append({
                            "super": super_name,
                            "card_preview": clean_text(raw.get("card_text", ""))[:140],
                            "motivo": motivo or "descartada",
                        })
                    else:
                        dedup_key = (
                            norm["super"],
                            norm["banco_billetera"],
                            norm["porcentaje"],
                            norm["tope"],
                            norm["solo_formato"] or "",
                            norm["medio_pago"],
                        )
                        if dedup_key in by_dedup:
                            for d in norm["dias"]:
                                if d not in by_dedup[dedup_key]["dias"]:
                                    by_dedup[dedup_key]["dias"].append(d)
                        else:
                            by_dedup[dedup_key] = norm

                kept = list(by_dedup.values())
                prev_cnt = len(prev_list)
                curr_cnt = len(kept)
                drop_too_much = (not is_start_of_month) and prev_cnt > 0 and curr_cnt < (prev_cnt / 2)

                if curr_cnt == 0 or drop_too_much:
                    reason = "cero_promos" if curr_cnt == 0 else f"caida_mayor_50pct ({curr_cnt} vs {prev_cnt})"
                    print(f"[{super_name}] {reason} (raw={len(raw_list)}, hidden={len(hidden)}) -> conservando anterior ({prev_cnt})", flush=True)
                    if prev_list:
                        final_promos.extend(prev_list)
                        fecha_lectura_por_super[super_name] = prev_dates.get(super_name, today_iso)
                        estado_por_super[super_name] = {"status": "preserved_previous", "reason": reason, "count": prev_cnt}
                    else:
                        estado_por_super[super_name] = {"status": "empty_no_previous", "reason": reason, "count": 0}
                else:
                    print(f"[{super_name}] OK: {curr_cnt} visibles, {len(hidden)} ocultas (raw={len(raw_list)})", flush=True)
                    final_promos.extend(kept)
                    fecha_lectura_por_super[super_name] = today_iso
                    estado_por_super[super_name] = {"status": "ok", "count": curr_cnt, "hidden_count": len(hidden)}
                registro_ocultas.extend(hidden)

            except Exception as exc:
                print(f"[{super_name}] ERROR: {exc} -> conservando anterior ({len(prev_list)})", flush=True)
                final_promos.extend(prev_list)
                fecha_lectura_por_super[super_name] = prev_dates.get(super_name, today_iso)
                estado_por_super[super_name] = {"status": "error_preserved", "error": str(exc)[:200], "count": len(prev_list)}

        browser.close()

    output = {
        "generated_at": today_dt.isoformat(),
        "fecha_lectura_general": today_iso,
        "fecha_lectura_por_super": fecha_lectura_por_super,
        "estado_por_super": estado_por_super,
        "promos": final_promos,
    }
    PROMOS_PATH.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    REGISTRO_PATH.write_text(
        json.dumps(
            {
                "generated_at": today_dt.isoformat(),
                "total_visibles": len(final_promos),
                "total_ocultas": len(registro_ocultas),
                "ocultas": registro_ocultas,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"\nGuardado {PROMOS_PATH} ({len(final_promos)} visibles, {len(registro_ocultas)} ocultas)", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
