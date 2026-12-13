"""
Licitaciones: Tesoro Nacional y emisiones privadas (ONs).

- Tesoro: cronograma oficial, llamados y resultados publicados por la Secretaría de Finanzas
  en argentina.gob.ar (se guarda el historial de cada licitación del año).
- ONs: licitaciones de A3 Mercados (próximas, en curso y resultados con tasa/margen de corte),
  colocaciones informadas a la CNV (régimen general y PyME) y avisos de suscripción publicados en BYMA. Los PDF de los avisos se copian a data/pdf/ porque BYMA no deja enlazarlos.

Genera data/tesoro.json, data/a3.json, data/ons.json y data/suscripciones.json. Uso:
    python scripts/licitaciones.py
"""
import html
import json
import os
import re
import time
from datetime import date, datetime, timedelta, timezone

import requests

ART = timezone(timedelta(hours=-3))
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(RAIZ, "data")
UA = {"User-Agent": "Mozilla/5.0 (compatible; Licitaciones/1.0; +https://brandoniagustin.github.io/)"}
GOB = "https://www.argentina.gob.ar"
CNV = "https://www.cnv.gov.ar/SitioWeb/"
BYMA = "https://open.bymadata.com.ar/vanoms-be-core/rest/api/bymadata/free/"

MESES = {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7, "agosto": 8,
         "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12}
MES_CORTO = {"ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6, "jul": 7, "ago": 8,
             "sep": 9, "set": 9, "oct": 10, "nov": 11, "dic": 12}


INICIO = time.time()
PRESUPUESTO = 11 * 60          # segundos por corrida: lo que falte sigue en la próxima


def ahora():
    return datetime.now(ART)


def queda_tiempo(margen=0):
    return time.time() - INICIO < PRESUPUESTO - margen


def _get(url, **kw):
    kw.setdefault("timeout", (10, 30))
    kw.setdefault("headers", UA)
    try:
        r = requests.get(url, **kw)
    except requests.exceptions.SSLError:
        requests.packages.urllib3.disable_warnings()
        r = requests.get(url, verify=False, **kw)
    r.raise_for_status()
    return r


def leer(nombre, defecto):
    try:
        with open(os.path.join(DATA, nombre), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return defecto


def guardar(nombre, doc):
    os.makedirs(DATA, exist_ok=True)
    with open(os.path.join(DATA, nombre), "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))


def texto(h):
    """HTML -> texto plano, una línea por párrafo/ítem."""
    h = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", h)
    h = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</h\d>|</tr>|</div>", "\n", h)
    h = html.unescape(re.sub(r"<[^>]+>", " ", h)).replace("\xa0", " ")
    return "\n".join(re.sub(r"[ \t]+", " ", l).strip() for l in h.splitlines() if l.strip())


def num(s):
    """'$ 3.870.022' / 'USD 984,57' / '2,36%' -> float"""
    s = (s or "").replace("$", "").replace("USD", "").replace("%", "").replace("\xa0", " ").strip()
    s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def fecha_larga(s):
    """'11 de diciembre de 2026' -> date"""
    m = re.search(r"(\d{1,2}) de (\w+) de (\d{4})", s or "", re.I)
    if m and m.group(2).lower() in MESES:
        return date(int(m.group(3)), MESES[m.group(2).lower()], int(m.group(1)))
    return None


def fecha_corta(s):
    """'10 dic. 2026' -> date"""
    m = re.search(r"(\d{1,2})\s+(\w{3})\w*\.?\s+(\d{4})", s or "")
    if m and m.group(2).lower() in MES_CORTO:
        return date(int(m.group(3)), MES_CORTO[m.group(2).lower()], int(m.group(1)))
    return None


# ------------------------------------------------------------------ TESORO
def tipo_instrumento(nombre, seccion=""):
    n = (nombre + " " + seccion).upper()
    if "DUAL" in n:
        return "Dual CER/TAMAR"
    if "VINCULAD" in n or "LINKED" in n:
        return "Dólar linked"
    if "TAMAR" in n:
        return "TAMAR"
    if re.search(r"\bCER\b", n):
        return "CER"
    if "CAPITALIZABLE" in n or "TASA FIJA" in n:
        return "Tasa fija"
    if "DÓLARES" in n or "DOLARES" in n or "BONAR" in n:
        return "Dólares"
    return "Otro"


CLASE = {"Tasa fija": ("LECAP", "BONCAP"), "CER": ("LECER", "BONCER"), "Dólar linked": ("LELINK", "BONO D-L"),
         "TAMAR": ("LETAMAR", "BONTAM"), "Dual CER/TAMAR": ("DUAL", "DUAL"), "Dólares": ("LETRA USD", "BONAR"),
         "Otro": ("LETRA", "BONO")}


def instrumento(nombre, seccion=""):
    nombre = re.sub(r"\s+", " ", nombre).strip()
    entre = re.search(r"\(([^)]*)\)\s*;?\s*(y)?\s*\.?$", nombre)
    ticker, estado = None, None
    if entre:
        for p in (p.strip() for p in re.split(r"[-–—]", entre.group(1))):
            if re.fullmatch(r"[A-Z0-9]{3,8}", p):
                ticker = p
            elif p.lower() in ("nueva", "nuevo", "reapertura"):
                estado = "nuevo" if p.lower().startswith("nuev") else "reapertura"
    vto = fecha_larga(nombre)
    corto = re.sub(r"\s*\(.*$", "", nombre)
    tipo = tipo_instrumento(corto, seccion)
    clase = CLASE[tipo][0 if corto.upper().startswith("LETRA") else 1]
    return {"nombre": corto, "ticker": ticker, "estado": estado, "clase": clase, "tipo": tipo,
            "vencimiento": vto.isoformat() if vto else None}


def tablas(h):
    out = []
    for t in re.findall(r"(?is)<table.*?</table>", h):
        filas = []
        for tr in re.findall(r"(?is)<tr.*?</tr>", t):
            celdas = [texto(c).replace("\n", " ") for c in re.findall(r"(?is)<t[hd][^>]*>(.*?)</t[hd]>", tr)]
            if any(celdas):
                filas.append(celdas)
        if filas:
            out.append(filas)
    return out


def parse_resultado(h, url, fecha):
    """Página 'Resultado de la licitación ...' -> totales e instrumentos."""
    tx = texto(h)
    res = {"fecha": fecha.isoformat(), "url": url, "totales": {}, "instrumentos": []}
    m = re.search(r"valor efectivo de \$\s*([\d.,]+)\s*(billones|millones)[^$]*?adjudic\w+ un total de valor efectivo \$\s*([\d.,]+)\s*(billones|millones)", tx, re.I)
    escala = {"billones": 1e6, "millones": 1}  # todo en millones de pesos
    if m:
        res["totales"]["ve_ofertado"] = num(m.group(1)) * escala[m.group(2).lower()]
        res["totales"]["ve_adjudicado"] = num(m.group(3)) * escala[m.group(4).lower()]
    for t in tablas(h):
        cab = [c.upper() for c in t[0]]
        if not cab[0].strip() and len(cab) >= 2:          # cuadro de totales
            # el primero es el de la licitación general; si hay otro (p. ej. BONAR en dólares) va aparte
            dest = res["totales"] if "ofertas" not in res["totales"] else res.setdefault("totales_usd", {})
            for fila in t[1:]:
                k, v = fila[0].upper(), fila[-1]
                if "OFERTAS" in k:
                    dest["ofertas"] = num(v)
                elif "VE OFERTADO" in k:
                    dest["ve_ofertado"] = num(v)
                    if "USD" in v:
                        dest["moneda"] = "USD"
                elif "EFECTIVO ADJUDICADO" in k or "VE ADJUDICADO" in k:
                    dest["ve_adjudicado"] = num(v)
            continue
        if "VNO OFERTADO" not in " ".join(cab) and "OFERTADO" not in " ".join(cab):
            continue
        idx = {c: i for i, c in enumerate(cab)}
        col = lambda *claves: next((i for c, i in idx.items() if all(k in c for k in claves)), None)
        i_of, i_adj, i_ve = col("OFERTADO"), col("VNO ADJUDICADO"), col("EFECTIVO ADJUDICADO")
        i_tem, i_px, i_tir = col("TEM"), col("PRECIO"), col("TIREA")
        if i_tem is None or i_tem == i_px:     # columna única "TEM / precio de corte"
            i_corte, i_tem, i_px = (i_px if i_px is not None else i_tem), None, None
        else:
            i_corte = None
        if i_tir is None:
            i_tir = col("TNA") or col("MARGEN")
        for fila in t[1:]:
            if len(fila) < 3 or not fila[0]:
                continue
            ins = instrumento(fila[0], t[0][0])
            if not ins["vencimiento"]:          # filas como "VNO rescatado total"
                continue
            g = lambda i: fila[i] if i is not None and i < len(fila) else None
            corte = g(i_corte) if i_corte is not None else None
            ins.update({
                "usd": "USD" in (g(i_of) or ""),
                "vno_ofertado": num(g(i_of)), "vno_adjudicado": num(g(i_adj)), "ve_adjudicado": num(g(i_ve)),
                "ve_usd": "USD" in (g(i_ve) or ""),
                "tem": num(g(i_tem)) if i_tem is not None else (num(corte) if corte and "%" in corte else None),
                "precio": num(g(i_px)) if i_px is not None else (num(corte) if corte and "%" not in corte else None),
                "tirea": num(g(i_tir)) if i_tir is not None else None,
            })
            res["instrumentos"].append(ins)
    if "ve_ofertado" in res["totales"] and res["totales"].get("ve_adjudicado"):
        res["totales"]["cobertura"] = round(res["totales"]["ve_ofertado"] / res["totales"]["ve_adjudicado"], 3)
    u = res.get("totales_usd")
    if u and u.get("ve_ofertado") and u.get("ve_adjudicado"):
        u["cobertura"] = round(u["ve_ofertado"] / u["ve_adjudicado"], 3)
    return res


def parse_llamado(h, url, fecha):
    tx = texto(h)
    ins, seccion = [], ""
    for linea in tx.splitlines():
        if re.match(r"(?i)instrumentos a licitar", linea):
            seccion = linea
            continue
        m = re.match(r"^[a-z]{1,2}[.)]\s+(.+)$", linea)
        if m and re.search(r"(LETRA|BONO|BONAR|LELINK|LECAP|BONTE)", m.group(1).upper()):
            ins.append(instrumento(re.sub(r"[;.]\s*(y)?\s*$", "", m.group(1)) + (")" if m.group(1).count("(") > m.group(1).count(")") else ""), seccion))
    lic = None
    m = re.search(r"finalizar\w*\s+a las\s+([\d:]+)\s*horas del d[ií]a\s+\w+\s+(\d{1,2} de \w+ de \d{4})", tx, re.I)
    if m:
        lic = fecha_larga(m.group(2))
    liq = None
    m = re.search(r"liquidaci[oó]n[^.]{0,120}?(\d{1,2} de \w+ de \d{4})", tx, re.I)
    if m:
        liq = fecha_larga(m.group(1))
    return {"fecha": fecha.isoformat(), "url": url, "licitacion": lic.isoformat() if lic else None,
            "liquidacion": liq.isoformat() if liq else None, "instrumentos": ins}


def cronograma(anio):
    url = f"{GOB}/economia/finanzas/licitaciones-de-letras-y-bonos-del-tesoro/cronograma-{anio}"
    h = _get(url).text
    eventos = []
    for d, tipo in re.findall(r'"date":\s*"(\d\d/\d\d/\d{4})",\s*"label":\s*"[^"]*",\s*"type":\s*"(\w+)"', h):
        dd, mm, aa = d.split("/")
        if tipo != "feriado":
            eventos.append({"fecha": f"{aa}-{mm}-{dd}", "tipo": tipo})
    return eventos


def noticias_finanzas(hasta, paginas=14):
    """Links de llamados y resultados publicados desde 'hasta' (date)."""
    out = []
    for p in range(paginas):
        h = _get(f"{GOB}/economia/finanzas/noticias" + (f"?page={p}" if p else "")).text
        print(f"  noticias de Finanzas, página {p}", flush=True)
        items = re.findall(r'<a[^>]+href="(/noticias/[^"]+)"[^>]*>(.*?)</a>', h, re.S)
        if not items:
            break
        viejo = False
        for href, cuerpo in items:
            t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", cuerpo))).strip()
            f = fecha_larga(t)
            if not f:
                continue
            if f < hasta:
                viejo = True
                continue
            tl = t.lower()
            if "licitaci" in tl and ("resultado" in tl or "llamado" in tl):
                if any(o["url"] == GOB + href for o in out):
                    continue
                out.append({"url": GOB + href, "fecha": f, "tipo": "resultado" if "resultado" in tl else "llamado",
                            "titulo": re.sub(r"^\d{1,2} de \w+ de \d{4}\s*", "", t)})
        if viejo:
            break
        time.sleep(1)
    return out


VERSION_TESORO = 2


def actualizar_tesoro():
    doc = leer("tesoro.json", {"llamados": [], "resultados": [], "calendario": []})
    if doc.get("version") != VERSION_TESORO:       # cambió el lector: se vuelven a leer los comunicados
        doc = {"llamados": [], "resultados": [], "calendario": doc.get("calendario", []), "version": VERSION_TESORO}
    hoy = ahora().date()
    cal = []
    for anio in (hoy.year, hoy.year + 1):
        try:
            cal += cronograma(anio)
        except Exception as e:
            print(f"Cronograma {anio}: {e}")
    if cal:
        doc["calendario"] = cal
    vistos = {x["url"] for x in doc["llamados"] + doc["resultados"]}
    desde = date(hoy.year - 1, 7, 1) if not doc.get("completo") else hoy - timedelta(days=60)
    try:
        nuevos = [n for n in noticias_finanzas(desde) if n["url"] not in vistos]
        print(f"Tesoro: {len(nuevos)} comunicados nuevos para leer", flush=True)
        for k, n in enumerate(sorted(nuevos, key=lambda n: n["fecha"], reverse=True)):
            if not queda_tiempo(margen=4 * 60):     # deja tiempo para ONs y suscripciones
                print(f"Tesoro: quedan {len(nuevos) - k} para la próxima corrida", flush=True)
                break
            try:
                h = _get(n["url"]).text
                if n["tipo"] == "resultado":
                    r = parse_resultado(h, n["url"], n["fecha"])
                    r["titulo"] = n["titulo"]
                    r["conversion"] = "conversi" in n["titulo"].lower() or "canje" in n["titulo"].lower()
                    r["segunda_vuelta"] = "segunda vuelta" in n["titulo"].lower()
                    doc["resultados"].append(r)
                else:
                    doc["llamados"].append(parse_llamado(h, n["url"], n["fecha"]))
                vistos.add(n["url"])
                time.sleep(1)
            except Exception as e:
                print(f"Tesoro {n['url']}: {e}", flush=True)
        else:
            doc["completo"] = True
    except Exception as e:
        print(f"Noticias de Finanzas: {e}")
    doc["llamados"].sort(key=lambda x: x["fecha"], reverse=True)
    doc["resultados"].sort(key=lambda x: x["fecha"], reverse=True)
    doc["actualizado"] = ahora().isoformat(timespec="seconds")
    guardar("tesoro.json", doc)
    print(f"Tesoro: {len(doc['llamados'])} llamados, {len(doc['resultados'])} resultados, {len(doc['calendario'])} fechas")


# ------------------------------------------------------------------ ONs (CNV)
def colocaciones_cnv(tipo, paginas=4):
    out = []
    for p in range(1, paginas + 1):
        h = _get(f"{CNV}Empresas/UltimasColocaciones/{tipo}?page={p}").text
        filas = re.findall(r"(?is)<tr>(.*?)</tr>", h)
        if not filas:
            break
        for fila in filas:
            c = [texto(x).replace("\n", " ") for x in re.findall(r"(?is)<td[^>]*>(.*?)</td>", fila)]
            ids = re.search(r"ObtenerSerieID_Para_DetallesFormularios\((\d+),\s*'([^']*)',\s*'([^']*)',\s*'(\d+)'\)", fila)
            if len(c) < 6:
                continue
            f, vto = fecha_corta(c[0]), fecha_corta(c[5])
            moneda = "USD" if re.search(r"d[oó]lar", c[3], re.I) else "ARS" if re.search(r"peso", c[3], re.I) else c[3]
            monto = num(c[4])
            det = None
            if ids:
                det = (f"{CNV}Empresas/DetallesDeFormularios?serieID={ids.group(1)}&nombreserie={requests.utils.quote(ids.group(3))}"
                       f"&idfiscal={ids.group(4)}&nombresociedad={requests.utils.quote(ids.group(2))}")
            out.append({"id": ids.group(1) if ids else f"{c[0]}|{c[1]}|{c[2]}", "fecha": f.isoformat() if f else None,
                        "emisora": c[1], "clase": c[2], "moneda": moneda, "monto": monto if monto and monto > 1 else None,
                        "vencimiento": vto.isoformat() if vto else None, "regimen": "PyME" if tipo == "PYMES" else "General",
                        "cuit": ids.group(4) if ids else None, "url": det})
        time.sleep(1)
    return out


def actualizar_ons():
    doc = leer("ons.json", {"colocaciones": []})
    por_id = {x["id"]: x for x in doc["colocaciones"]}
    for tipo in ("ON", "PYMES"):
        try:
            for x in colocaciones_cnv(tipo):
                por_id[x["id"]] = x
        except Exception as e:
            print(f"CNV {tipo}: {e}")
    corte = (ahora().date() - timedelta(days=400)).isoformat()
    doc["colocaciones"] = sorted([x for x in por_id.values() if (x.get("fecha") or "") >= corte],
                                 key=lambda x: (x.get("fecha") or "", x["emisora"]), reverse=True)
    doc["actualizado"] = ahora().isoformat(timespec="seconds")
    guardar("ons.json", doc)
    print(f"ONs: {len(doc['colocaciones'])} colocaciones")


# ------------------------------------------------------------------ ONs en A3 Mercados (licitaciones)
A3API = "https://api.marketdata.mae.com.ar/api/mercado/licitacionesporestado/Todos?oTitulo="
A3H = {**UA, "Origin": "https://marketdata.mae.com.ar", "Referer": "https://marketdata.mae.com.ar/licitaciones",
       "Accept": "application/json"}
ESTADO_A3 = {"P": "proxima", "A": "en_curso", "F": "finalizada"}


def _iso_art(z):
    """'2026-12-10T13:00:00Z' -> '2026-12-10T10:00' (hora de Argentina)"""
    if not z:
        return None
    try:
        d = datetime.strptime(z[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).astimezone(ART)
        return d.strftime("%Y-%m-%dT%H:%M")
    except ValueError:
        return None


def _corte(txt):
    """'MARGEN DE CORTE: 5.00%' -> ('Margen', 5.0, '%') · 'PRECIO DE CORTE: 0.9866' -> ('Precio', 0.9866, '')"""
    t = re.sub(r"\s+", " ", txt or "").strip()
    m = re.match(r"(MARGEN|TASA|PRECIO)\w*\s*DE CORTE:\s*([\d.,]+)?\s*(%)?", t, re.I)
    if not m or not m.group(2):
        return None
    v = m.group(2)
    v = float(v.replace(",", ".")) if v.count(".") <= 1 else float(v.replace(".", "").replace(",", "."))
    return {"tipo": m.group(1).capitalize(), "valor": v, "pct": bool(m.group(3))}


def _duration(txt):
    m = re.search(r"([\d.,]+)\s*(A[ÑN]OS?|MESES|MES|D[IÍ]AS)", (txt or "").upper())
    if not m:
        return None
    v = float(m.group(1).replace(",", "."))
    u = m.group(2)
    return round(v / 12 if u.startswith("MES") else v / 365 if u.startswith("D") else v, 2)


def _clase(titulo):
    m = re.findall(r"\b((?:CLASE|SERIE)\s+[0-9IVXLC]+[A-Z]?)\b", titulo.upper())
    return " ".join(x.split()[0].capitalize() + " " + x.split()[1] for x in m) if m else ""


def normalizar_a3(x, est):
    tipo = x.get("tipo") or ""
    tit = re.sub(r"\s+", " ", x.get("titulo") or "").strip()
    moneda = (x.get("moneda") or "").upper()
    moneda = "USD linked" if "LINK" in moneda else "USD" if "USD" in moneda else "ARS" if "ARS" in moneda or "PESO" in moneda else moneda
    amp = re.sub(r"\s+", " ", (x.get("ampliableHasta") or "")).strip()
    return {
        "id": x["id"], "estado": ESTADO_A3[est], "titulo": tit,
        "emisor": re.sub(r"\s+", " ", x.get("emisor") or "").strip(), "clase": _clase(tit),
        "regimen": "PyME" if re.search(r"IMPACTO|PYME", tipo + " " + tit, re.I) else "General",
        "vcp": "VCP" in tit.upper(),
        "moneda": moneda, "inicio": _iso_art(x.get("fechaInicio")), "fin": _iso_art(x.get("fechaFin")),
        "liquidacion": (_iso_art(x.get("fechaLiquidacion")) or "")[:10] or None,
        "vencimiento": (_iso_art(x.get("fechaVencimiento")) or "")[:10] or None,
        "a_licitar": x.get("montoaLicitar") or None,
        "ampliable": None if not amp or amp.upper() == "NO AMPLIABLE" else amp,
        "licita": (x.get("variableLicitar") or "").strip().capitalize() or None,
        "adjudicado": x.get("monto_Adjudicado") or None,
        "corte": _corte(x.get("valor_Corte")), "duration": _duration(x.get("duration")),
        "sistema": x.get("sistema_Adjudicacion") or None,
        "colocadores": re.sub(r"\s+", " ", x.get("colocador") or "").strip() or None,
        "observaciones": re.sub(r"\s+", " ", x.get("observaciones") or "").strip() or None,
    }


def actualizar_a3():
    doc = leer("a3.json", {"licitaciones": []})
    por_id = {x["id"]: x for x in doc["licitaciones"]}
    hoy = ahora().date()
    filtro = {"fechaDesde": (hoy - timedelta(days=30)).isoformat(), "fechaHasta": (hoy + timedelta(days=60)).isoformat()}
    vistos = set()
    for est in ("F", "A", "P"):      # el último estado que se lee manda
        try:
            r = requests.get(A3API + requests.utils.quote(json.dumps({"estado": est, **filtro}, separators=(",", ":"))),
                             headers=A3H, timeout=(10, 30))
            r.raise_for_status()
            datos = r.json()
        except Exception as e:
            print(f"A3 {est}: {e}", flush=True)
            continue
        for x in datos:
            if not re.search(r"\bON\b|VCP", (x.get("tipo") or "") + " " + (x.get("titulo") or "")):
                continue
            por_id[x["id"]] = normalizar_a3(x, est)
            vistos.add(x["id"])
        time.sleep(1)
    # lo que estaba como próximo/en curso y ya no figura se da por finalizado (o suspendido)
    for i, x in por_id.items():
        if i not in vistos and x["estado"] != "finalizada" and (x.get("fin") or "") < ahora().strftime("%Y-%m-%dT%H:%M"):
            x["estado"] = "finalizada"
    corte = (hoy - timedelta(days=400)).isoformat()
    doc["licitaciones"] = sorted([x for x in por_id.values() if (x.get("inicio") or "9") >= corte],
                                 key=lambda x: x.get("inicio") or "", reverse=True)
    doc["actualizado"] = ahora().isoformat(timespec="seconds")
    guardar("a3.json", doc)
    n = {e: sum(1 for x in doc["licitaciones"] if x["estado"] == e) for e in ESTADO_A3.values()}
    print(f"A3: {n}", flush=True)


# ------------------------------------------------------------------ suscripciones (BYMA)
SUSC = re.compile(r"aviso (complementario )?de suscripci[oó]n", re.I)
RESULT = re.compile(r"resultado de colocaci[oó]n", re.I)
ES_ON = re.compile(r"obligaci[oó]n(es)? negociable|\bONs?\b|valores de corto plazo|\bVCP\b", re.I)
PDF_POR_VUELTA, PAUSA_PDF, DIAS = 2, 70, 21


def series(ref):
    """'Obligaciones Negociables Serie XXV y Serie XXVI' -> {'XXV','XXVI'}"""
    return {m.upper() for m in re.findall(r"(?:clase|serie)s?\s+([0-9IVXLC]+[A-Z]?)\b", ref, re.I)} or {"?"}


def emisor_norm(e):
    return re.sub(r"[^A-Z0-9]", "", (e or "").upper().replace("SOCIEDAD ANONIMA", "SA"))


def tipo_aviso(ref):
    r = ref.lower()
    for k, v in (("suspensi", "Suspensión"), ("reanudaci", "Reanudación"), ("prórroga", "Prórroga"), ("prorroga", "Prórroga"),
                 ("modificaci", "Modificación"), ("complementario", "Complementario")):
        if k in r:
            return v
    return "Aviso de suscripción"


def actualizar_suscripciones():
    doc = leer("suscripciones.json", {"emisiones": []})
    try:
        r = requests.post(BYMA + "bnown/relevant-facts", json={"filter": True, "page": 1, "pageSize": 500},
                          headers={**UA, "Content-Type": "application/json", "Options": "noticias",
                                   "Origin": "https://open.bymadata.com.ar"}, timeout=40)
        datos = r.json().get("data", [])
    except Exception as e:
        print(f"BYMA hechos: {e}")
        datos = []
    hoy = ahora()
    # emisiones conocidas, por emisor + series
    em = {e["clave"]: e for e in doc.get("emisiones", [])}
    resultados = []
    for x in sorted(datos, key=lambda x: x.get("fecha", "")):
        ref = re.sub(r"\s+", " ", (x.get("referencia") or "")).strip()
        if not ES_ON.search(ref) or re.search(r"fideicomiso|fondo com[uú]n", ref, re.I) or not x.get("descarga"):
            continue
        f = datetime.strptime(x["fecha"][:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=ART).isoformat()
        ser = series(ref)
        if RESULT.search(ref):
            resultados.append((emisor_norm(x.get("emisor")), ser, f, x["descarga"], (x.get("tipoArchivo") or "pdf").lower()))
            continue
        if not SUSC.search(ref):
            continue
        clave = emisor_norm(x.get("emisor")) + "|" + ",".join(sorted(ser))
        e = em.setdefault(clave, {"clave": clave, "emisor": (x.get("emisor") or "").strip(), "series": sorted(ser),
                                  "titulo": re.sub(r"^aviso de suscripci[oó]n\s*-\s*", "", ref, flags=re.I),
                                  "fecha": f, "avisos": [], "resultado": None})
        if all(a["id"] != x["descarga"] for a in e["avisos"]):
            e["avisos"].append({"id": x["descarga"], "fecha": f, "tipo": tipo_aviso(ref), "ext": (x.get("tipoArchivo") or "pdf").lower()})
        e["suspendida"] = sorted(e["avisos"], key=lambda a: a["fecha"])[-1]["tipo"] == "Suspensión"
    for emi, ser, f, idd, ext in resultados:
        for e in em.values():
            if e["clave"].split("|")[0] == emi and set(e["series"]) & ser and f >= e["fecha"] and not e["resultado"]:
                e["resultado"] = {"id": idd, "fecha": f, "ext": ext}
    emisiones = [e for e in em.values()
                 if (e["resultado"] or {}).get("fecha", e["avisos"][-1]["fecha"]) >= (hoy - timedelta(days=DIAS)).isoformat()]
    # PDFs: se copian de BYMA (no permite enlazarlos); pocos por vuelta por su límite de 1 por minuto
    carpeta = os.path.join(DATA, "pdf")
    os.makedirs(carpeta, exist_ok=True)
    docs = []
    for e in sorted(emisiones, key=lambda e: (bool(e["resultado"]), e["fecha"]), reverse=False):
        docs += e["avisos"] + ([e["resultado"]] if e["resultado"] else [])
    abiertas_primero = [d for e in emisiones if not e["resultado"] for d in e["avisos"]] + \
                       [d for e in emisiones if e["resultado"] for d in e["avisos"] + [e["resultado"]]]
    pend = [d for d in abiertas_primero if not os.path.exists(os.path.join(carpeta, f"{d['id']}.{d['ext']}"))]
    for i, d in enumerate(pend[:PDF_POR_VUELTA]):
        if i and not queda_tiempo(margen=90):
            break
        if i:
            time.sleep(PAUSA_PDF)
        try:
            r = requests.get(BYMA + f"sba/download/{d['id']}", timeout=(10, 40),
                             headers={**UA, "Options": "notices-and-events", "Origin": "https://open.bymadata.com.ar"})
            if r.status_code == 200 and (d["ext"] != "pdf" or r.content[:5] == b"%PDF-"):
                with open(os.path.join(carpeta, f"{d['id']}.{d['ext']}"), "wb") as fh:
                    fh.write(r.content)
            else:
                print(f"PDF {d['id']}: BYMA respondió {r.status_code}")
                break
        except Exception as ex:
            print(f"PDF {d['id']}: {ex}")
            break
    vivos = {f"{d['id']}.{d['ext']}" for d in docs}
    for f in os.listdir(carpeta):
        if f not in vivos:
            os.remove(os.path.join(carpeta, f))
    hay = set(os.listdir(carpeta))
    for d in docs:
        d["pdf"] = f"data/pdf/{d['id']}.{d['ext']}" if f"{d['id']}.{d['ext']}" in hay else None
    doc["emisiones"] = sorted(emisiones, key=lambda e: e["avisos"][-1]["fecha"], reverse=True)
    doc["actualizado"] = hoy.isoformat(timespec="seconds")
    guardar("suscripciones.json", doc)
    print(f"Suscripciones: {len(emisiones)} emisiones ({sum(1 for e in emisiones if not e['resultado'])} abiertas)")


if __name__ == "__main__":
    for paso in (actualizar_a3, actualizar_ons, actualizar_suscripciones, actualizar_tesoro):
        try:
            paso()
        except Exception as e:
            print(f"{paso.__name__} falló: {e}")
