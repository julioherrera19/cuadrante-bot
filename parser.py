import re
import sys
import unicodedata
from pathlib import Path
import pdfplumber

NOMBRE_OBJETIVO = "JULIO JOSE HERRERA LAINEZ"

MARCADORES_SIGUIENTE_BLOQUE = [
    "TURNO",
    "CONDUCTOR",
    "SERVICIO",
    "OBSERVACIONES",
    "TOTAL",
    "RESUMEN",
]


def normalizar(texto: str) -> str:
    sin_tildes = "".join(
        c for c in unicodedata.normalize("NFD", texto)
        if unicodedata.category(c) != "Mn"
    )
    return re.sub(r"\s+", " ", sin_tildes).upper().strip()


def obtener_fecha(ruta_pdf: Path, texto_completo: str) -> str:
    nombre_limpio = normalizar(ruta_pdf.stem)
    m_archivo = re.search(
        r"\b(\d{1,2}\s+[A-Z]+(?:\s+\d{4})?|[A-Z]+(?:\s+\d{1,2})?)\b",
        nombre_limpio,
    )
    if m_archivo:
        return m_archivo.group(1).title()

    for linea in texto_completo.splitlines()[:15]:
        ln = normalizar(linea)
        if any(
            d in ln
            for d in [
                "LUNES", "MARTES", "MIERCOLES", "JUEVES",
                "VIERNES", "SABADO", "DOMINGO",
            ]
        ):
            return linea.strip()

    return "Fecha no detectada"


def _agrupar_lineas_visuales(words: list[dict], tolerancia_y: float = 4.0) -> list[dict]:
    """
    Agrupa palabras de pdfplumber en líneas visuales según cercanía vertical (top).
    Devuelve una lista de dicts con top, bottom y texto normalizado/bruto.
    """
    if not words:
        return []

    ordenadas = sorted(words, key=lambda w: (w["top"], w["x0"]))
    lineas = []

    for w in ordenadas:
        placed = False
        for linea in lineas:
            if abs(w["top"] - linea["top"]) <= tolerancia_y:
                linea["words"].append(w)
                linea["top"] = min(linea["top"], w["top"])
                linea["bottom"] = max(linea["bottom"], w["bottom"])
                placed = True
                break
        if not placed:
            lineas.append({
                "top": w["top"],
                "bottom": w["bottom"],
                "words": [w],
            })

    for linea in lineas:
        linea["words"].sort(key=lambda w: w["x0"])
        bruto = " ".join(w["text"] for w in linea["words"]).strip()
        linea["bruto"] = bruto
        linea["norm"] = normalizar(bruto)

    lineas.sort(key=lambda l: l["top"])
    return lineas


def _parece_cabecera_otro_conductor(linea_norm: str, nombre_norm: str) -> bool:
    """
    Detecta si una línea visual parece el inicio del turno/bloque de otro conductor
    (p. ej. 'ANGEL SERRANO CONDE ARROYO T6' o 'JOSE RAMON OCEJO').
    """
    if not linea_norm or nombre_norm in linea_norm:
        return False

    # Ignora líneas que empiezan por hora (ej. '08.10 ...' o '16:00 ...')
    if re.match(r"^\d{1,2}[:.]\d{2}\b", linea_norm):
        return False

    # Ignora líneas con palabras típicas de servicio o lugares
    palabras_servicio = {
        "REFUERZO", "DISCRECIONAL", "LINEA", "BILBAO", "MADRID", "BURGOS",
        "FIJO", "EST.", "AERPTO", "AEROPUERTO", "HOTEL", "COLEGIO", "TRANSFER",
        "RUTA", "PAX", "AVDA", "AV.", "C/", "CTRA", "MONCLOA", "ATOCHA",
        "CHAMARTIN", "ALUCHE", "POZUELO", "BOADILLA", "VALPORTILLO", "MANOTERAS",
        "TABLAS", "NEXCON", "BBVA", "BSCH", "ACCIONA", "LILLY",
    }
    tokens = linea_norm.split()
    if any(tok in palabras_servicio for tok in tokens):
        return False

    # Quita un posible código de turno final como T5, T6, T10
    tokens_sin_turno = [t for t in tokens if not re.fullmatch(r"T\d{1,2}", t)]

    # Un nombre de conductor suele tener entre 2 y 5 palabras alfabéticas sin dígitos
    if 2 <= len(tokens_sin_turno) <= 5 and all(
        re.fullmatch(r"[A-ZÁÉÍÓÚÜÑ.]+", t) for t in tokens_sin_turno
    ):
        return True

    return False


def _calcular_limites_y(
    pagina,
    y_nombre_top: float,
    y_nombre_bottom: float,
    nombre_norm: str,
) -> tuple[float, float]:
    """
    Calcula (top_corte, bottom_corte) usando coordenadas visuales:
    - Baja lo suficiente para abarcar de 1 a 6+ líneas propias.
    - Para justo antes del siguiente conductor/bloque si aparece debajo.
    - Evita invadir a un conductor anterior que esté por encima.
    """
    words = pagina.extract_words(keep_blank_chars=False)
    lineas_vis = _agrupar_lineas_visuales(words)

    top_corte = max(0.0, y_nombre_top - 4.0)
    bottom_corte = min(pagina.height, y_nombre_bottom + 320.0)

    # 1. Revisar si hay otro conductor justo por encima (más cerca que 45 pt)
    for l in reversed(lineas_vis):
        if l["bottom"] < y_nombre_top - 2.0:
            if _parece_cabecera_otro_conductor(l["norm"], nombre_norm):
                limite_superior_seguro = min(pagina.height, l["bottom"] + 3.0)
                if limite_superior_seguro > top_corte:
                    top_corte = limite_superior_seguro
            break

    # 2. Buscar el siguiente conductor o marcador por debajo de tu nombre
    candidatos_inferior = []
    for l in lineas_vis:
        if l["top"] <= y_nombre_bottom + 6.0:
            continue

        if any(l["norm"].startswith(m) for m in MARCADORES_SIGUIENTE_BLOQUE):
            candidatos_inferior.append(l["top"] - 2.0)
            continue

        if _parece_cabecera_otro_conductor(l["norm"], nombre_norm):
            candidatos_inferior.append(l["top"] - 2.0)

    if candidatos_inferior:
        siguiente_bloque_y = min(candidatos_inferior)
        # Asegura un mínimo razonable por si el bloque tiene varias líneas pegadas,
        # pero sin pasarse del siguiente conductor
        bottom_corte = min(bottom_corte, max(y_nombre_bottom + 24.0, siguiente_bloque_y))

    return top_corte, bottom_corte


def extraer_ficha(ruta_pdf: Path) -> str:
    nombre_norm = normalizar(NOMBRE_OBJETIVO)
    partes_nombre = nombre_norm.split()
    texto_total_paginas = []
    bloques_recortados = []

    with pdfplumber.open(ruta_pdf) as pdf:
        for pagina in pdf.pages:
            txt_pag = pagina.extract_text(layout=True) or ""
            texto_total_paginas.append(txt_pag)

            if nombre_norm not in normalizar(txt_pag):
                continue

            words = pagina.extract_words()
            apariciones = []

            for i in range(len(words) - len(partes_nombre) + 1):
                ventana = " ".join(
                    normalizar(words[i + j]["text"]) for j in range(len(partes_nombre))
                )
                if ventana == nombre_norm:
                    y_top = min(words[i + j]["top"] for j in range(len(partes_nombre)))
                    y_bottom = max(words[i + j]["bottom"] for j in range(len(partes_nombre)))
                    apariciones.append((y_top, y_bottom))

            for y_top_match, y_bottom_match in apariciones:
                top_corte, bottom_corte = _calcular_limites_y(
                    pagina, y_top_match, y_bottom_match, nombre_norm
                )

                recorte = pagina.crop((0, top_corte, pagina.width, bottom_corte))
                txt_recorte = recorte.extract_text(layout=True) or ""

                lineas_limpias = []
                for idx, l in enumerate(txt_recorte.splitlines()):
                    ln = normalizar(l)
                    if not ln:
                        continue

                    if idx > 0 and nombre_norm not in ln:
                        if any(ln.startswith(m) for m in MARCADORES_SIGUIENTE_BLOQUE):
                            break
                        if _parece_cabecera_otro_conductor(ln, nombre_norm):
                            break

                    lineas_limpias.append(l.strip())

                if lineas_limpias:
                    bloques_recortados.append("\n".join(lineas_limpias))

    texto_total = "\n".join(texto_total_paginas)
    fecha = obtener_fecha(ruta_pdf, texto_total)

    if not bloques_recortados:
        return f"FECHA: {fecha}\nESTADO: Libre"

    detalle = "\n".join(bloques_recortados)
    horas = list(dict.fromkeys(re.findall(r"\b\d{1,2}[:.]\d{2}\b", detalle)))

    buses = []
    posibles_vuelos_o_codigos = []
    for num in dict.fromkeys(re.findall(r"\b\d{4,5}\b", normalizar(detalle))):
        contexto_match = re.search(rf".{{0,25}}\b{re.escape(num)}\b.{{0,25}}", normalizar(detalle))
        ctx = contexto_match.group(0) if contexto_match else ""
        if any(k in ctx for k in ["VUELO", "FLT", "FLIGHT", "IBERIA", "RYANAIR", "VUELING", "AIR"]):
            posibles_vuelos_o_codigos.append(num)
        else:
            buses.append(num)

    salida = [
        f"FECHA: {fecha}",
        "ESTADO: Trabajas",
        f"HORAS DETECTADAS: {', '.join(horas) if horas else 'Revisar'}",
        f"DETALLE:\n{detalle}",
        f"BUS: {', '.join(buses) if buses else 'Revisar'}",
    ]
    if posibles_vuelos_o_codigos:
        salida.append(f"CODIGOS / POSIBLES VUELOS: {', '.join(posibles_vuelos_o_codigos)}")

    return "\n".join(salida)


def main() -> None:
    if len(sys.argv) < 2:
        print("Uso: python parser.py archivo1.pdf [archivo2.pdf ...]")
        sys.exit(1)

    for arg in sys.argv[1:]:
        ruta = Path(arg)
        if not ruta.exists():
            print(f"No existe: {ruta}\n---")
            continue
        print(extraer_ficha(ruta))
        print("-" * 40)


if __name__ == "__main__":
    main()