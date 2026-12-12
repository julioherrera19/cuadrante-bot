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
    if not linea_norm or nombre_norm in linea_norm:
        return False

    if re.match(r"^\d{1,2}[:.]\d{2}\b", linea_norm):
        return False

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

    tokens_sin_turno = [t for t in tokens if not re.fullmatch(r"T\d{1,2}", t)]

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
    words = pagina.extract_words(keep_blank_chars=False)
    lineas_vis = _agrupar_lineas_visuales(words)

    top_corte = max(0.0, y_nombre_top - 4.0)
    bottom_corte = min(pagina.height, y_nombre_bottom + 320.0)

    for l in reversed(lineas_vis):
        if l["bottom"] < y_nombre_top - 2.0:
            if _parece_cabecera_otro_conductor(l["norm"], nombre_norm):
                limite_superior_seguro = min(pagina.height, l["bottom"] + 3.0)
                if limite_superior_seguro > top_corte:
                    top_corte = limite_superior_seguro
            break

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
        bottom_corte = min(bottom_corte, max(y_nombre_bottom + 24.0, siguiente_bloque_y))

    return top_corte, bottom_corte


def _extraer_candidatos_bus(detalle: str) -> list[str]:
    """
    Extrae números candidatos a bus en cada línea de servicio:
    - Descarta números seguidos de ' - ' (suelen ser códigos de servicio/parada).
    - Toma el último número de 4-5 dígitos de cada línea de servicio (o antes de FIJO).
    """
    candidatos = []
    for linea in detalle.splitlines():
        ln = normalizar(linea)
        if not ln:
            continue

        # Ignora líneas que son solo el nombre del conductor
        if normalizar(NOMBRE_OBJETIVO) in ln and not re.search(r"\b\d{1,2}[:.]\d{2}\b", ln):
            continue

        # Elimina patrones tipo "12951 - " que suelen identificar servicio/parada
        ln_sin_codigos = re.sub(r"\b\d{4,5}\s*-\s*", "", ln)

        # Si hay algo antes de FIJO, recorta ahí para evitar palabras posteriores
        ln_sin_codigos = re.split(r"\bFIJO\b", ln_sin_codigos)[0].strip()

        nums_linea = re.findall(r"\b\d{4,5}\b", ln_sin_codigos)
        if nums_linea:
            ultimo_num = nums_linea[-1]
            if ultimo_num not in candidatos:
                candidatos.append(ultimo_num)

    return candidatos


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
    candidatos_bus = _extraer_candidatos_bus(detalle)

    return (
        f"FECHA: {fecha}\n"
        f"ESTADO: Trabajas\n"
        f"HORAS DETECTADAS: {', '.join(horas) if horas else 'Revisar'}\n"
        f"DETALLE:\n{detalle}\n"
        f"POSIBLE BUS (VERIFICAR): {', '.join(candidatos_bus) if candidatos_bus else 'Revisar'}"
    )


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