#!/usr/bin/env python3
"""
Bot diario de promociones bancarias y billeteras (5 supermercados, presencial CABA/GBA).
Totalmente aislado del bot de precios SEPA.
Lee los 5 sitios oficiales respetando robots.txt, aplica reglas estrictas de
consistencia tarjeta vs. legal y guarda data/promos.json + data/promos_registro.json.
"""

from __future__ import annotations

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
            agent = line.split(":", 1)[1].strip().lower()
            in_star = agent == "*"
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

    # "meses de noviembre y diciembre de 2026"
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
        import calendar
        last_day = calendar.monthrange(y, mo2)[1]
        found.append(date(y, mo1, 1))
        found.append(date(y, mo2, last_day))

    if not found:
        return None, None
    mn, mx = min(found), max(found)
    if mn == mx:
        # Si solo figura una fecha (ej. "hasta el 31/12/2026"), es vencimiento y no fecha de inicio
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
        r"(?:tope(?:\s+(?:m[aá]ximo|de\s+(?:reintegro|descuento|devoluci[oó]n)|mensual|semanal|diario|\u00fanico))*\s*(?:de|:|hasta)?\s*\$\s*([\d\.]+))|"
        r"(?:\$\s*([\d\.]+)\s*(?:de\s+tope|por\s+(?:mes|semana|d[ií]a|transacci[oó]n|evento|s[aá]bado|mi[eé]rcoles|fin\s+de\s+semana)))",
        low,
    )
    if not m:
        return None, None, None
    num_str = (m.group(1) or m.group(2) or "").replace(".", "")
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
    if re.search(r"sin\s+m[ií]nimo\s+de\s+compra|sin\s+compra\s+m[ií]nima", low):
        return "Sin mínimo"
    m = re.search(
        r"(?:compra\s+m[ií]nima|compras?\s+(?:iguales\s+o\s+)?(?:superiores|mayores)\s+a|a\s+partir\s+de)\s*(?:de\s*)?\$\s*([\d\.]+)",
        low,
    )
    if m:
        num = int(m.group(1).replace(".", ""))
        return f"${num:,}".replace(",", ".")
    return None


def detect_tipo_beneficio(card_text: str, legal_text: str) -> str:
    combined = f"{card_text} {legal_text}".lower()
    if re.search(r"reintegro|cashback|bonificaci[oó]n\s+en\s+(?:el\s+)?resumen|se\s+acreditar[aá]", combined):
        return "reintegro"
    return "descuento"


def detect_banco_billetera(text: str) -> str:
    low = text.lower()
    rules = [
        ("Cuenta DNI", r"cuenta\s*dni"),
        ("Banco Provincia", r"banco\s*(?:de\s*la\s*)?provincia"),
        ("Banco Nación", r"banco\s*naci[oó]n|\bbna\+?\b"),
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
        ("Mercado Pago", r"mercado\s*pago"),
        ("MODO", r"\bmodo\b"),
        ("Personal Pay", r"personal\s*pay"),
        ("Naranja X", r"naranja\s*x"),
        ("CencoPay", r"cencopay"),
        ("Carrefour Banco", r"carrefour\s*banco|tarjeta\s*carrefour|cuenta\s*digital\s*carrefour"),
        ("Mi Carrefour", r"mi\s*carrefour"),
        ("Club La Nación", r"club\s*la\s*naci[oó]n"),
        ("Comunidad Coto", r"comunidad\s*coto"),
        ("MâsClub", r"m[aâ]s\s*club|masclub"),
        ("ANSES", r"\banses\b"),
        ("Jubilados", r"jubilados|pensionados"),
        ("Ciudadanía Porteña", r"ciudadan[ií]a\s*porte[nñ]a"),
        ("Empleados Públicos", r"empleados\s*p[uú]blicos|municipales\s*y\s*provinciales"),
        ("American Express", r"american\s*express|\bamex\b"),
        ("Visa NFC", r"visa.*nfc|nfc.*visa"),
        ("Credicuotas", r"credicuotas"),
    ]
    for label, pat in rules:
        if re.search(pat, low):
            return label
    return "Otro"


def evaluate_raw_promo(raw: dict[str, Any], today: date) -> tuple[dict[str, Any] | None, str | None]:
    super_name = raw["super"]
    card_text = clean_text(raw.get("card_text", ""))
    legal_text = clean_text(raw.get("legal_text", ""))
    full_text = f"{card_text} {legal_text}"
    low_full = full_text.lower()
    low_card = card_text.lower()
    low_legal = legal_text.lower()

    if re.search(r"cuotas\s+sin\s+inter[eé]s", low_card) and not extract_percentage(card_text):
        return None, "solo_cuotas_sin_interes"
    if re.search(r"exclusivo\s+online|solo\s+online|no\s+aplica\s+para\s+venta\s+presencial|no\s+v[aá]lido\s+en\s+tiendas|no\s+v[aá]lido\s+en\s+sucursales", low_full) and not re.search(r"presencial|sucursales|hipermercados|tiendas\s+f[ií]sicas|locales\s+habilitados", low_legal):
        return None, "solo_online"
    if re.search(r"exclusivo\s+(?:en\s+)?tiendas\s+de\s+entre\s+r[ií]os|solo\s+para\s+tiendas\s+de\s+corrientes|c[oó]rdoba.*santiago\s+del\s+estero.*tucum[aá]n|club\s+r[ií]o\s+negro|club\s+la\s+gaceta|andes\s+pass|club\s+la\s+voz|club\s+la\s+capital|venado\s+tuerto|mardel\s+plata|mar\s+del\s+plata", low_full) and not re.search(r"\bcaba\b|\bgba\b|buenos\s+aires|rep[uú]blica\s+argentina|todo\s+el\s+pa[ií]s", low_full):
        return None, "fuera_de_caba_gba"

    banco_card = detect_banco_billetera(card_text)
    banco_legal = detect_banco_billetera(legal_text)
    if legal_text and banco_card != "Otro" and banco_legal != "Otro":
        if (banco_card == "Ciudadanía Porteña" and banco_legal == "Naranja X") or (
            banco_card == "Banco Credicoop" and "visa nfc" in low_legal and "credicoop" not in low_legal
        ):
            return None, "legal_otra_promo"

    # Carrefour MP jueves legal contradictorio
    if super_name == "Carrefour" and "mercado pago" in low_card and "no válida" in low_legal and "aplicación de mercado pago" in low_legal:
        return None, "legal_contradictorio_mercado_pago"

    pct_card = extract_percentage(card_text) if not raw.get("skip_card_pct") else None
    pct_legal = extract_percentage(legal_text)
    if super_name == "Dia" and pct_legal is None:
        return None, "falta_porcentaje_en_legal"
    if pct_card is None and pct_legal is None:
        return None, "falta_porcentaje"
    if pct_card is not None and pct_legal is not None and pct_card != pct_legal:
        return None, f"porcentaje_contradictorio ({pct_card}% vs {pct_legal}%)"
    porcentaje = pct_legal if pct_legal is not None else pct_card

    tope_card_lbl, tope_card_m, tope_card_f = extract_tope(card_text)
    tope_legal_lbl, tope_legal_m, tope_legal_f = extract_tope(legal_text)
    if tope_card_m is not None and tope_legal_m is not None and tope_card_m != tope_legal_m:
        return None, f"tope_monto_contradictorio ({tope_card_m} vs {tope_legal_m})"
    if tope_card_f is not None and tope_legal_f is not None and tope_card_f != tope_legal_f:
        return None, f"tope_frecuencia_contradictoria ({tope_card_f} vs {tope_legal_f})"
    tope_final = tope_legal_lbl or tope_card_lbl or "no informado"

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

    dias = raw.get("forced_days") or extract_days_of_week(legal_text) or extract_days_of_week(card_text)
    if not dias and raw.get("day_hint"):
        dias = [raw["day_hint"]]

    compra_min = extract_compra_minima(legal_text) or extract_compra_minima(card_text) or "no informado"

    medio_pago = "no informado"
    if legal_text:
        m_mp = re.search(
            r"(?:abonando|pagando|compras\s+realizadas|v[aá]lido\s+para\s+pagos)\s+(?:exclusivamente\s+)?(?:con|a\s+trav[eé]s\s+de|mediante)\s+([^.;]{8,140})",
            legal_text,
            re.I,
        )
        if m_mp:
            medio_pago = clean_text(m_mp.group(1))
    if medio_pago == "no informado" and card_text:
        medio_pago = clean_text(card_text[:120])

    exclusiones = "no informado"
    m_exc = re.search(r"(?:se\s+)?excluy(?:e|en)\s*:?\s*([^.]{10,220})", legal_text, re.I)
    if not m_exc:
        m_exc = re.search(r"no\s+(?:aplica|incluye|v[aá]lido)\s+(?:para\s+)?([^.]{10,220})", legal_text, re.I)
    if m_exc:
        exclusiones = clean_text(m_exc.group(1))

    cond_parts: list[str] = []
    if re.search(r"jubilados|pensionados", low_full):
        cond_parts.append("Jubilados y pensionados")
    if re.search(r"plan\s+sueldo|cobren\s+sus\s+haberes|sueldo", low_full):
        cond_parts.append("Plan Sueldo / haberes")
    if re.search(r"\banses\b", low_full):
        cond_parts.append("Beneficiarios ANSES")
    if re.search(r"plan\s+[eé]pico", low_full):
        cond_parts.append("Plan Épico")
    elif re.search(r"plan\s+turbo", low_full):
        cond_parts.append("Plan Turbo")
    elif re.search(r"plan\s+inicial", low_full):
        cond_parts.append("Plan Inicial")
    if re.search(r"android.*nfc|nfc.*android", low_full):
        cond_parts.append("Solo Android NFC")
    condicion_especial = "; ".join(cond_parts) if cond_parts else "no informado"

    solo_formato = None
    if super_name == "Carrefour" and re.search(r"exclusiv[oa]\s+(?:en\s+)?(?:tiendas|sucursales|locales)?\s*carrefour\s+maxi", low_full):
        solo_formato = "Carrefour Maxi"
    elif super_name == "ChangoMas" and re.search(r"exclusiv[oa]\s+(?:en\s+)?(?:tiendas|locales)?\s*(?:f[ií]sicas\s+)?masgo", low_full):
        solo_formato = "MasGo"

    tipo = detect_tipo_beneficio(card_text, legal_text)
    banco = raw.get("forced_bank") or (banco_legal if banco_legal != "Otro" else banco_card)

    return {
        "super": super_name,
        "banco_billetera": banco,
        "tipo": tipo,
        "porcentaje": porcentaje,
        "medio_pago": medio_pago,
        "dias": dias if dias else list(DAY_NAMES),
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

        raw_cards = page.evaluate("""async () => {
            const btns = [...document.querySelectorAll('button, [role="button"], a')].filter(b => /^ver legal$/i.test((b.innerText || '').trim()));
            for (const b of btns) { try { b.click(); } catch {} }
            await new Promise(r => setTimeout(r, 900));
            const results = [];
            const seen = new Set();
            const legalBtns = [...document.querySelectorAll('button, [role="button"], a')].filter(b => /^(ver|ocultar) legal$/i.test((b.innerText || '').trim()));
            for (const b of legalBtns) {
                let card = b.parentElement;
                let chosen = null;
                for (let k = 0; k < 7 && card; k++) {
                    const t = (card.innerText || '').trim();
                    const parts = t.split(/(?:ver|ocultar) legal/i);
                    if (parts.length >= 2 && /%/.test(parts[0]) && parts[1].trim().length > 40 && t.length < 5000) {
                        chosen = t;
                        break;
                    }
                    card = card.parentElement;
                }
                if (!chosen) continue;
                const key = chosen.slice(0, 120);
                if (seen.has(key)) continue;
                seen.add(key);
                const parts = chosen.split(/(?:ver|ocultar) legal/i);
                results.push({
                    super: 'Carrefour',
                    card_text: (parts[0] || chosen).trim(),
                    legal_text: (parts.slice(1).join(' ') || '').trim(),
                    link: location.href,
                });
            }
            return results;
        }""")
        return raw_cards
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
        total = btns.count()
        seen = set()
        for i in range(total):
            try:
                btn = btns.nth(i)
                card_text = btn.evaluate("el => (el.closest('div[class*=\"card\"]') || el.parentElement?.parentElement || el.parentElement)?.innerText || ''")
                btn.click(timeout=4000)
                page.wait_for_timeout(450)
                legal_text = page.evaluate("""() => {
                    const m = document.querySelector('[class*="card_detail__modal"], [role="dialog"]');
                    return m ? m.innerText : '';
                }""")
                # Cerrar modal haciendo clic en su botón de cierre (o Escape)
                closed = page.evaluate("""() => {
                    const m = document.querySelector('[class*="card_detail__modal"], [role="dialog"]');
                    if (!m) return false;
                    const btn = m.querySelector('button, [role="button"], [class*="close"]');
                    if (btn) { btn.click(); return true; }
                    return false;
                }""")
                if not closed:
                    page.keyboard.press("Escape")
                page.wait_for_timeout(200)
                sig = clean_text(card_text)[:80] + "|" + clean_text(legal_text)[:80]
                if sig not in seen and legal_text:
                    seen.add(sig)
                    results.append({
                        "super": "Dia",
                        "card_text": card_text,
                        "legal_text": legal_text,
                        "skip_card_pct": True,  # En Día el % está en imagen; debe venir de Ver Legales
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
        info = strip_html(str(it.get("info") or ""))
        legals = strip_html(str(it.get("legals") or ""))
        pct = str(it.get("discount") or "")
        if "cuota" in disc_txt.lower():
            continue
        card_text = f"{pct}% {disc_txt} {info}".strip()
        banks = it.get("banks") or []
        bank_name = banks[0].get("name") if banks and isinstance(banks[0], dict) else None
        days = [JUMBO_DAY_MAP[str(d)] for d in (it.get("days") or []) if str(d) in JUMBO_DAY_MAP]

        end_ts = int(it.get("dateEnd") or 0)
        start_ts = int(it.get("dateStart") or 0)
        forced_end = datetime.fromtimestamp(end_ts, TZ_AR).date() if end_ts > 0 else None
        forced_start = datetime.fromtimestamp(start_ts, TZ_AR).date() if start_ts > 0 else None

        results.append({
            "super": "Jumbo",
            "card_text": card_text,
            "legal_text": legals or info,
            "forced_days": days,
            "forced_end_date": forced_end,
            "forced_start_date": forced_start,
            "forced_bank": bank_name,
            "link": "https://www.jumbo.com.ar/descuentos-del-dia",
        })
    return results


def scrape_changomas() -> list[dict[str, Any]]:
    items = fetch_json("https://www.masonline.com.ar/_v/private/gdn-services/content/banks-promotions?_from=0&_to=99")
    results: list[dict[str, Any]] = []
    for it in items:
        if it.get("active") is False:
            continue
        # Excluir solo online
        if it.get("ecommerce") and not (it.get("hyper") or it.get("market") or it.get("express") or it.get("maxi")):
            continue
        pct = it.get("discount_percentage")
        if not pct:
            continue
        title = strip_html(str(it.get("title") or ""))
        sub = strip_html(str(it.get("sub_title") or ""))
        valid_txt = strip_html(str(it.get("validText") or ""))
        legal = strip_html(str(it.get("legal") or ""))
        card_text = f"{pct}% {title} {sub} {valid_txt}".strip()

        days = []
        for idx, eng in enumerate(["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]):
            if it.get(eng):
                days.append(DAY_NAMES[idx])

        forced_end = None
        forced_start = None
        if it.get("active_to"):
            try:
                forced_end = date.fromisoformat(str(it["active_to"])[:10])
            except ValueError:
                pass
        if it.get("active_from"):
            try:
                forced_start = date.fromisoformat(str(it["active_from"])[:10])
            except ValueError:
                pass

        results.append({
            "super": "ChangoMas",
            "card_text": card_text,
            "legal_text": legal,
            "forced_days": days,
            "forced_end_date": forced_end,
            "forced_start_date": forced_start,
            "link": "https://www.masonline.com.ar/promociones-bancarias",
        })
    return results


def scrape_coto(ctx: BrowserContext) -> list[dict[str, Any]]:
    term_json = fetch_json("https://www.coto.com.ar/sitios/cdigi/terminos-descuentos?format=json")
    term_html = ""
    for m in term_json.get("Main", []):
        if m.get("content"):
            term_html += "\n" + str(m["content"])

    legal_blocks: list[tuple[str, str]] = []
    parts = re.split(r'<div[^>]*id=["\'](legal-[^"\']+)["\'][^>]*>', term_html, flags=re.I)
    for idx in range(1, len(parts) - 1, 2):
        leg_id = parts[idx]
        leg_body = strip_html(parts[idx + 1].split("<!--")[0])
        if leg_body:
            legal_blocks.append((leg_id.replace("-", " "), leg_body))

    if not legal_blocks:
        plain_terms = re.sub(r"<br\s*/?>", "\n", term_html, flags=re.I)
        plain_terms = re.sub(r"</(?:p|div|h[1-6]|li|tr)>", "\n", plain_terms, flags=re.I)
        plain_terms = html_mod.unescape(re.sub(r"<[^>]+>", " ", plain_terms))
        lines = [clean_text(l) for l in plain_terms.splitlines() if clean_text(l)]
        curr_title = ""
        curr_body: list[str] = []
        for ln in lines:
            if len(ln) < 100 and ln.isupper() and any(k in ln for k in ("BANCO", "MODO", "MERCADO", "NARANJA", "ANSES", "JUBILADOS", "CIUDAD", "VISA", "COMUNIDAD", "SUPERAPP", "DESCUENTO", "PROGRAMA")):
                if curr_title and curr_body:
                    legal_blocks.append((curr_title, " ".join(curr_body)))
                curr_title = ln
                curr_body = []
            else:
                curr_body.append(ln)
        if curr_title and curr_body:
            legal_blocks.append((curr_title, " ".join(curr_body)))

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
        if not tab_texts:
            tab_texts = [""]

        for t_lbl in tab_texts[:7]:
            try:
                if t_lbl:
                    page.get_by_text(t_lbl, exact=True).first.click(timeout=3000)
                    page.wait_for_timeout(900)
                cards = page.evaluate("""() => {
                    const out = [];
                    const els = [...document.querySelectorAll('div, article, li')];
                    for (const c of els) {
                        const txt = (c.innerText || '').trim();
                        if (/%/.test(txt) && txt.length >= 45 && txt.length <= 700 && /descuento|reintegro/i.test(txt) && !/Sabado 26.*Domingo 27/i.test(txt)) {
                            const imgs = [...c.querySelectorAll('img')].map(im => (im.alt || '') + ' ' + (im.src || '').split('/').pop()).join(' ');
                            out.push({ txt, imgs });
                        }
                    }
                    return out;
                }""")
                tab_label = t_lbl.lower().split()[0] if t_lbl else ""
                for item in cards:
                    raw_txt = item["txt"]
                    imgs_txt = item["imgs"]
                    txt = re.sub(r"^(?:L\s+M\s+M\s+J\s+V\s+S\s+D\s*)+", "", clean_text(raw_txt)).strip()
                    if re.search(r"\bOnline\b", txt) and not re.search(r"\bSucursal\b", txt):
                        continue
                    sig = txt[:100]
                    if sig in seen_coto:
                        continue
                    seen_coto.add(sig)
                    banco_c = detect_banco_billetera(f"{txt} {imgs_txt}")
                    matched_legal = ""
                    for lt, lb in legal_blocks:
                        if "online" in lt.lower() and "presencial" not in lt.lower():
                            continue
                        if banco_c != "Otro" and banco_c.lower().split()[0] in lt.lower():
                            matched_legal = lb
                            break
                    if not matched_legal:
                        for lt, lb in legal_blocks:
                            if "online" in lt.lower() and "presencial" not in lt.lower():
                                continue
                            if banco_c != "Otro" and banco_c.lower().split()[0] in lb[:180].lower():
                                matched_legal = lb
                                break
                    results.append({
                        "super": "Coto",
                        "card_text": f"{banco_c} {txt}".strip() if banco_c != "Otro" else txt,
                        "legal_text": matched_legal or txt,
                        "day_hint": DAY_ASCII.get(tab_label, ""),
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
                print(f"[{super_name}] robots.txt bloqueó ({r_msg}) -> conservando anterior ({len(prev_list)})", flush=True)
                final_promos.extend(prev_list)
                fecha_lectura_por_super[super_name] = prev_dates.get(super_name, today_iso)
                estado_por_super[super_name] = {"status": "robots_blocked_preserved", "count": len(prev_list), "detail": r_msg}
                continue

            try:
                raw_list = fn()
                kept: list[dict[str, Any]] = []
                hidden: list[dict[str, Any]] = []
                seen_keys = set()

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
                            ",".join(sorted(norm["dias"])),
                            norm["tope"],
                            norm["solo_formato"] or "",
                        )
                        if dedup_key not in seen_keys:
                            seen_keys.add(dedup_key)
                            kept.append(norm)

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
