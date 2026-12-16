"""Selección del método de explotación minera - Método UBC (Miller-Tait, Pakalnis y Poulin).

App Streamlit en un solo archivo. Ejecutar:  streamlit run app.py

Puntaje total = Geometría y leyes + RMR (mineral, techo, piso) + RSS (mineral, techo, piso).
Un valor de -49 en cualquier tabla descarta el método.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from io import BytesIO

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402
from reportlab.lib import colors  # noqa: E402
from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet  # noqa: E402
from reportlab.lib.units import cm  # noqa: E402
from reportlab.platypus import (Image, Paragraph, SimpleDocTemplate, Spacer, Table,  # noqa: E402
                                TableStyle)


# ======================================================================
# DATOS: tablas UBC (Tablas 1 a 4 del método)
# ======================================================================
EXCLUYENTE = -49

# --- Clases (código -> etiqueta visible) -----------------------------------
FORMA = {"M": "Masivo (equidimensional)", "T": "Tabular", "Ir": "Irregular"}
ESPESOR = {"MA": "Muy angosto (< 3 m)", "A": "Angosto (3 - 10 m)",
           "In": "Intermedio (10 - 30 m)", "G": "Grueso (30 - 100 m)",
           "MG": "Muy grueso (> 100 m)"}
INCLINACION = {"Hz": "Horizontal (< 20°)", "In": "Intermedia (20 - 55°)",
               "E": "Empinada (> 55°)"}
DISTRIBUCION = {"U": "Uniforme", "Gd": "Gradual", "Er": "Errática"}
PROFUNDIDAD = {"PP": "Poco profunda (0 - 100 m)", "In": "Intermedia (100 - 600 m)",
               "P": "Profunda (> 600 m)"}
RMR_CLASES = {"MD": "Muy débil (0 - 20)", "D": "Débil (20 - 40)", "M": "Moderado (40 - 60)",
              "R": "Resistente (60 - 80)", "MR": "Muy resistente (80 - 100)"}
RSS_CLASES = {"MD": "Muy débil (< 5)", "D": "Débil (5 - 10)", "M": "Moderada (10 - 15)",
              "R": "Resistente (> 15)"}

GEOMETRIA_COLUMNAS = {  # variable: (etiqueta, códigos en el orden de la Tabla 3)
    "forma": ("Forma", ("M", "T", "Ir")),
    "espesor": ("Espesor", ("MA", "A", "In", "G", "MG")),
    "inclinacion": ("Inclinación", ("Hz", "In", "E")),
    "distribucion": ("Distribución de leyes", ("U", "Gd", "Er")),
    "profundidad": ("Profundidad", ("PP", "In", "P")),
}
RMR_CODIGOS = ("MD", "D", "M", "R", "MR")
RSS_CODIGOS = ("MD", "D", "M", "R")
ZONAS = ("mineral", "techo", "piso")
ZONAS_ETIQ = {"mineral": "Mineral", "techo": "Caja techo", "piso": "Caja piso"}

# Nombre en español (clave interna) -> nombre UBC en inglés
METODOS_EN = {
    "Cielo abierto": "Open pit",
    "Hundimiento por bloques": "Block caving",
    "Cámaras por subnivel": "Sublevel stoping",
    "Hundimiento por subniveles": "Sublevel caving",
    "Tajeo largo": "Longwall",
    "Cámaras y pilares": "Room and pillar",
    "Cámaras almacén": "Shrinkage stoping",
    "Corte y relleno": "Cut and fill stoping",
    "Hundimiento por rebanadas": "Top slicing",
    "Entibación con marcos": "Square set stoping",
}
METODOS = tuple(METODOS_EN)

# --- Tabla 3: forma(3) | espesor(5) | inclinación(3) | leyes(3) | profundidad(3)
_GEOMETRIA = {
    "Cielo abierto":              (4, 2, 3,    1, 2, 3, 4, 4,      3, 3, 1,   3, 3, 2,   4, 0, -49),
    "Hundimiento por bloques":    (4, 2, 0,    -49, -49, 0, 3, 4,  3, 2, 4,   3, 2, 2,   2, 3, 3),
    "Cámaras por subnivel":       (3, 4, 1,    -10, 1, 3, 4, 3,    2, 1, 4,   4, 4, 3,   3, 4, 2),
    "Hundimiento por subniveles": (3, 4, 1,    -49, -49, 0, 4, 4,  1, 1, 4,   3, 2, 2,   3, 2, 2),
    "Tajeo largo":                (-49, 4, -49, 4, 3, 0, -49, -49, 4, 0, -49, 4, 1, 0,   2, 2, 3),
    "Cámaras y pilares":          (0, 4, 2,    4, 3, 1, -49, -49,  4, 0, -49, 4, 2, 0,   3, 3, 2),
    "Cámaras almacén":            (0, 4, 2,    4, 4, 0, -49, -49,  -49, 0, 4, 3, 2, 2,   3, 3, 2),
    "Corte y relleno":            (1, 4, 4,    3, 4, 4, 1, 0,      1, 3, 4,   2, 3, 4,   2, 3, 4),
    "Hundimiento por rebanadas":  (1, 2, 0,    1, 1, 0, 2, 1,      4, 2, 0,   2, 1, 1,   2, 1, 1),
    "Entibación con marcos":      (0, 1, 4,    4, 3, 2, 0, 0,      2, 3, 2,   0, 1, 3,   1, 1, 2),
}
# --- Tabla 4 (RMR): mineral(5) | caja techo(5) | caja piso(5)
_RMR = {
    "Cielo abierto":              (3, 3, 3, 3, 3,      2, 3, 4, 4, 4,     2, 3, 4, 4, 4),
    "Hundimiento por bloques":    (4, 3, 2, 0, -49,    3, 3, 3, 2, 2,     3, 3, 3, 2, 2),
    "Cámaras por subnivel":       (1, 3, 4, 4, 4,      -49, 0, 3, 4, 4,   0, 0, 2, 3, 3),
    "Hundimiento por subniveles": (3, 4, 3, 1, 0,      4, 4, 3, 2, 2,     1, 2, 3, 3, 3),
    "Tajeo largo":                (6, 6, 1, 2, 2,      6, 5, 4, 3, 3,     0, 0, 0, 0, 0),
    "Cámaras y pilares":          (-49, 0, 3, 5, 6,    -49, 0, 3, 5, 6,   0, 0, 0, 0, 0),
    "Cámaras almacén":            (0, 1, 3, 3, 3,      0, 0, 2, 4, 4,     0, 0, 2, 3, 3),
    "Corte y relleno":            (0, 1, 2, 3, 3,      3, 5, 4, 3, 3,     3, 3, 2, 2, 2),
    "Hundimiento por rebanadas":  (3, 2, 1, 1, 0,      0, 0, 2, 3, 3,     0, 0, 1, 2, 2),
    "Entibación con marcos":      (4, 4, 1, 0, 0,      4, 4, 1, 0, 0,     3, 1, 0, 0, 0),
}
# --- Tabla 5 (RSS): mineral(4) | caja techo(4) | caja piso(4)
_RSS = {
    "Cielo abierto":              (4, 3, 3, 3,   3, 3, 4, 4,   3, 3, 4, 4),
    "Hundimiento por bloques":    (4, 2, 1, 0,   4, 3, 2, 0,   4, 3, 2, 1),
    "Cámaras por subnivel":       (0, 2, 4, 4,   0, 1, 4, 5,   0, 1, 3, 3),
    "Hundimiento por subniveles": (2, 3, 3, 2,   4, 3, 2, 1,   1, 2, 2, 2),
    "Tajeo largo":                (6, 5, 2, 1,   6, 5, 2, 2,   0, 0, 0, 0),
    "Cámaras y pilares":          (0, 0, 3, 6,   0, 0, 2, 6,   0, 0, 0, 0),
    "Cámaras almacén":            (0, 1, 3, 4,   0, 1, 3, 4,   0, 2, 3, 3),
    "Corte y relleno":            (0, 1, 3, 3,   3, 5, 4, 2,   1, 3, 2, 2),
    "Hundimiento por rebanadas":  (3, 2, 1, 0,   3, 2, 2, 3,   2, 2, 1, 1),
    "Entibación con marcos":      (4, 3, 1, 0,   4, 2, 1, 0,   3, 2, 0, 0),
}


def _split_geometria(row: tuple) -> dict[str, dict[str, int]]:
    out, i = {}, 0
    for variable, (_, codigos) in GEOMETRIA_COLUMNAS.items():
        out[variable] = dict(zip(codigos, row[i:i + len(codigos)]))
        i += len(codigos)
    assert i == len(row), "Fila de geometría con número de columnas incorrecto"
    return out


def _split_zonas(row: tuple, codigos: tuple[str, ...]) -> dict[str, dict[str, int]]:
    n = len(codigos)
    assert len(row) == 3 * n, "Fila geomecánica con número de columnas incorrecto"
    return {z: dict(zip(codigos, row[i * n:(i + 1) * n])) for i, z in enumerate(ZONAS)}


GEOMETRIA = {m: _split_geometria(r) for m, r in _GEOMETRIA.items()}
RMR = {m: _split_zonas(r, RMR_CODIGOS) for m, r in _RMR.items()}
RSS = {m: _split_zonas(r, RSS_CODIGOS) for m, r in _RSS.items()}

# Resultado publicado del ejemplo del documento (770 m, cuerpo tabular de 15 m, 72°)
EJEMPLO_LIBRO = {
    "Cielo abierto": -20, "Hundimiento por bloques": 26, "Cámaras por subnivel": 30,
    "Hundimiento por subniveles": 26, "Tajeo largo": -23, "Cámaras y pilares": -28,
    "Cámaras almacén": 24, "Corte y relleno": 33, "Hundimiento por rebanadas": 16,
    "Entibación con marcos": 15,
}


# ======================================================================
# MODELOS
# ======================================================================
@dataclass(frozen=True)
class Zona:
    """Clases de una zona (mineral, caja techo o caja piso)."""
    rmr: str   # MD | D | M | R | MR
    rss: str   # MD | D | M | R


@dataclass(frozen=True)
class Yacimiento:
    forma: str          # M | T | Ir
    espesor: str        # MA | A | In | G | MG
    inclinacion: str    # Hz | In | E
    distribucion: str   # U | Gd | Er
    profundidad: str    # PP | In | P
    mineral: Zona
    techo: Zona
    piso: Zona


@dataclass(frozen=True)
class Puntaje:
    metodo: str
    geometria: int
    rmr: int
    rss: int
    descartado: bool
    detalle: dict = field(default_factory=dict, compare=False)  # variable -> puntos

    @property
    def total(self) -> int:
        return self.geometria + self.rmr + self.rss


# ======================================================================
# MOTOR DE CÁLCULO
# ======================================================================
def calcular(y: Yacimiento) -> list[Puntaje]:
    """Puntúa los 10 métodos y los ordena de mejor a peor (descartados al final)."""
    resultados = []
    for metodo in METODOS:
        detalle, celdas = {}, []
        for variable, (etiqueta, _) in GEOMETRIA_COLUMNAS.items():
            valor = GEOMETRIA[metodo][variable][getattr(y, variable)]
            detalle[etiqueta] = valor
            celdas.append(valor)
        geo = sum(celdas)
        rmr = rss = 0
        for zona in ZONAS:
            z = getattr(y, zona)
            vr, vs = RMR[metodo][zona][z.rmr], RSS[metodo][zona][z.rss]
            detalle[f"RMR {ZONAS_ETIQ[zona].lower()}"] = vr
            detalle[f"RSS {ZONAS_ETIQ[zona].lower()}"] = vs
            rmr, rss = rmr + vr, rss + vs
            celdas += [vr, vs]
        resultados.append(Puntaje(metodo, geo, rmr, rss, EXCLUYENTE in celdas, detalle))
    return sorted(resultados, key=lambda p: (p.descartado, -p.total))


def relativo_al_mejor(resultados: list[Puntaje]) -> dict[str, float | None]:
    """Puntaje como % del mejor método viable (None si está descartado)."""
    viables = [p.total for p in resultados if not p.descartado]
    mejor = max(viables, default=0)
    return {p.metodo: (round(100 * p.total / mejor, 1) if not p.descartado and mejor > 0 else None)
            for p in resultados}


# ======================================================================
# CLASIFICADORES (valores numéricos -> clases UBC) y ESFUERZOS
# ======================================================================
def clasificar_espesor(m: float) -> str:
    if m < 3:
        return "MA"
    if m <= 10:
        return "A"
    if m <= 30:
        return "In"
    return "G" if m <= 100 else "MG"


def clasificar_inclinacion(grados: float) -> str:
    if grados < 20:
        return "Hz"
    return "In" if grados <= 55 else "E"


def clasificar_profundidad(m: float) -> str:
    if m <= 100:
        return "PP"
    return "In" if m <= 600 else "P"


def clasificar_rmr(rmr: float) -> str:
    if rmr < 20:
        return "MD"
    if rmr < 40:
        return "D"
    if rmr < 60:
        return "M"
    return "R" if rmr < 80 else "MR"


def clasificar_rss(rss: float) -> str:
    if rss < 5:
        return "MD"
    if rss < 10:
        return "D"
    return "M" if rss <= 15 else "R"


def esfuerzo_principal(profundidad_m: float, k: float = 1.8) -> float:
    """σ1 (MPa): mayor entre σv = 0,027·H y σh = k·σv."""
    sv = 0.027 * profundidad_m
    return max(sv, k * sv)


def valor_rss(rcu_mpa: float, profundidad_m: float, k: float = 1.8) -> float:
    """RSS = RCU / σ1 (infinito si la profundidad es cero)."""
    s1 = esfuerzo_principal(profundidad_m, k)
    return rcu_mpa / s1 if s1 > 0 else float("inf")


# ======================================================================
# COMENTARIOS TÉCNICOS POR MÉTODO
# ======================================================================



@dataclass(frozen=True)
class Comentario:
    resumen: str
    capex: str
    opex: str
    productividad: str
    seguridad: str
    recuperacion: str
    riesgos: str
    criterio: str
    fuente: str


COMENTARIOS: dict[str, Comentario] = {
    "Cielo abierto": Comentario(
        resumen="Opción de referencia frente a la minería subterránea: gana cuando el costo del "
                "estéril removido es bajo respecto al sobrecosto de minar bajo tierra.",
        capex="Dominado por el desbroce inicial (pre-stripping) y la flota de carguío y acarreo. "
              "El libro no entrega un CAPEX por tonelada para este método.",
        opex="El libro decide con la relación de desbroce Sr = (costo/t subterráneo - costo/t cielo "
             "abierto) / costo/t de estéril: si Sr es mayor que 1 conviene cielo abierto; si es "
             "menor que 1, subterránea. Ejemplo: relación mineral/estéril 1:3,5 da Sr = 1,43 "
             "(cielo abierto); con 1:7,5 da Sr = 0,66 (subterránea).",
        productividad="Mina Raúl: 35,3 t/hombre-guardia en explotación en el tajo abierto, frente a "
                      "5,4 (subterráneo convencional) y 18,9 (subterráneo mecanizado).",
        seguridad="Sin exposición a caída de techo ni a ventilación deficiente de interior mina; "
                  "el riesgo se concentra en la estabilidad de taludes y en la operación de flota.",
        recuperacion="Alta recuperación y sin pilares remanentes (criterio del planificador).",
        riesgos="La relación de desbroce crece con la profundidad: el método pierde ventaja cuando "
                "el yacimiento se profundiza (el libro cita casos de cambio en ambos sentidos).",
        criterio="Si resulta primero, revisa también el "
                 "valor del terreno superficial, el manejo de botaderos y las restricciones "
                 "socioambientales antes de descartar la opción subterránea.",
        fuente="Sección 1.4.4; Cuadro 2.7 (mina Raúl).",
    ),
    "Hundimiento por bloques": Comentario(
        resumen="Método masivo de muy bajo costo unitario y alta producción para cuerpos grandes, "
                "de baja ley y roca que se hunda de forma controlada.",
        capex="El más exigente en tiempo y desarrollo: mayor tiempo de preparación y periodo de "
              "recuperación de la inversión que otros sistemas, más el costo de preparar bloques "
              "y accesos. La mecanización de la preparación redujo 17 % el costo de preparación "
              "de un bloque (Río Blanco).",
        opex="Es de bajo costo bajo condiciones favorables. En el caso mecanizado el costo "
             "unitario del equipo LHD bajó de 100 % a 19 % en siete años. La voladura secundaria "
             "frecuente encarece el costo de producción.",
        productividad="Normal 15-40 t/hombre-guardia y alta 40-50 (Cuadro 1.30). En Río Blanco la "
                      "productividad total de la mina subió de 25,6 a 44,5 t/hombre-guardia en "
                      "4 años; pasar de LHD de 5 yd3 a 8 yd3 aumentó la producción 40 % "
                      "(1 700 t por máquina-turno a 130 m de acarreo).",
        seguridad="Producción centralizada con buena supervisión y control de condiciones de "
                  "trabajo; la mecanización de la preparación aportó mayor seguridad y ahorró "
                  "42 % de mano de obra. Riesgo: el hundimiento y la fragmentación no se predicen "
                  "ni se controlan por completo, y las rocas colgadas pueden causar problemas serios.",
        recuperacion="Recuperación 80-85 % y dilución del orden de 10-15 % (Cuadro 1.27); la "
                     "recuperación puede ser baja si el terreno es adverso o el diseño es malo.",
        riesgos="Requiere hundibilidad comprobada, techo uniforme del bloque, extracción "
                "controlada según plan y control de colgaduras y de bloques sobredimensionados.",
        criterio="Antes de comprometer CAPEX, exige un estudio de hundibilidad y de fragmentación; "
                 "es el factor que más mueve el VAN y el que más se subestima.",
        fuente="Sección 4.2.8; Cuadros 1.27, 1.30, 4.2-4.5 (Río Blanco, Chile).",
    ),
    "Cámaras por subnivel": Comentario(
        resumen="Tajeo abierto por subniveles con taladros largos: alta producción y recuperación "
                "para cuerpos competentes, con VCR y minado por chimeneas como variantes.",
        capex="Preparación del orden de 15-20 % del volumen. El minado por chimeneas (raise "
              "mining) la reduce a 10 %, con una inversión de US$ 267 264 para 150 000 t de "
              "reservas y una preparación de US$ 0,87/t (Cuadros 2.20 y 2.21). Se acorta el "
              "tiempo de preparación y se obtiene producción más rápido.",
        opex="Costo de explotación de US$ 4,48/t en el caso de minado por chimeneas, de los "
             "cuales perforación y voladura US$ 1,89/t y carguío y transporte a ore pass "
             "US$ 1,91/t (Cuadro 2.19). El VCR reduce costos de perforación y voladura con "
             "taladros de gran diámetro y cargas esféricas.",
        productividad="Normal 15-30 t/hombre-guardia y alta 30-40 (Cuadro 1.30). En minas "
                      "peruanas 16 t/hombre-guardia (Cuadro 1.31); en Raúl la mecanización pasó "
                      "de 5,4 a 18,9 t/hombre-guardia en explotación.",
        seguridad="Tajeo abierto sin personal expuesto bajo el techo desprotegido: perforación, "
                  "voladura y carguío son operaciones independientes y el VCR ofrece mayor "
                  "seguridad ambiental y operativa. En chimeneas con plataforma Alimak el "
                  "ambiente de trabajo es de escasa calidad.",
        recuperacion="Recuperación 95-97 % y dilución 5-10 % (Cuadro 1.27); en minas peruanas "
                     "83 % y 14,2 % (Cuadro 1.31). Con chimeneas: dilución cercana a 5 %.",
        riesgos="Rugosidad de paredes y estado del macizo remanente peores que con otros métodos "
                "de excavación; el tajeo debe quedar vacío o rellenarse, y exige buenos "
                "contactos y pilares dimensionados.",
        criterio="Evalúa el relleno de los tajeos primarios desde el inicio: define la "
                 "secuencia y el CAPEX de relleno, no solo el de perforación.",
        fuente="Secciones 2.2-2.4; Cuadros 1.27, 1.30, 1.31, 2.7, 2.19-2.21.",
    ),
    "Hundimiento por subniveles": Comentario(
        resumen="Método masivo, selectivo y muy mecanizable, con muchos tajeos en el mismo "
                "nivel; típico de cuerpos grandes y roca de caja que se hunde.",
        capex="Inversiones relativamente altas y desarrollo extenso: volumen de preparación de "
              "25 % (Cuadro 2.21), el mayor entre los métodos comparados. Costo de "
              "oportunidad alto antes de empezar a producir.",
        opex="Costo moderado por la alta mecanización y la concentración de operaciones; el costo "
             "sube con la profundidad por los problemas de mecánica de rocas (Kiruna: el nivel "
             "principal a 1 000 m probablemente sea el último).",
        productividad="Normal 20-40 t/hombre-guardia y alta 40-50 (Cuadro 1.30); alta "
                      "mecanización con LHD y jumbos.",
        seguridad="Considerado seguro y confiable frente a métodos de rebaje abierto, y "
                  "relativamente simple de planificar. A gran profundidad aparecen problemas de "
                  "mecánica de rocas.",
        recuperacion="Recuperación 85-88 % y dilución 10-15 % (Cuadro 1.27); el Cuadro 2.21 "
                     "estima recuperación 85 % y dilución 25 %. Es el método con más dilución "
                     "de la familia.",
        riesgos="Pérdida y dilución sensibles al control de la extracción; no es adecuado cuando "
                "el mineral no tolera dilución.",
        criterio="Si resulta primero, valida la dilución con la ley de corte: una dilución de "
                 "20-25 % puede cambiar la ley de cabeza más de lo que sugiere la tabla.",
        fuente="Sección 4.1; Cuadros 1.27, 1.30, 2.21 (Kiruna, LKAB).",
    ),
    "Tajeo largo": Comentario(
        resumen="Método de frente largo (longwall) para yacimientos tabulares y continuos, "
                "casi horizontales, con hundimiento controlado del techo.",
        capex="Inversión elevada en soporte móvil hidráulico o neumático diseñado para el caso, y "
              "en paneles de 3 ha o más: funciona mejor cuando se explotan varios paneles "
              "adyacentes. El libro no entrega un CAPEX por tonelada.",
        opex="El libro no entrega costos unitarios. Caso Taquari-Vassouras (Brasil): producción "
             "proyectada de 2 085 000 t/año (6 950 t/día) para 500 000 t/año de KCl "
             "fertilizante, en un manto de 4,5 m de potencia y 26,85 % de KCl.",
        productividad="Alta productividad por frente continuo y secuencia de ciclo estable "
                      "(criterio del planificador; el libro no da t/hombre-guardia).",
        seguridad="Frentes de más de 2,44 m de alto son un problema de seguridad y de producción; "
                  "a gran profundidad aumentan las explosiones de roca. Se controla con soporte "
                  "mecanizado y techo artificial.",
        recuperacion="Factor de recuperación de 60 a 100 % con media de 80 % para taladros largos "
                     "(Cuadro 1.28; no es dato específico de longwall).",
        riesgos="Inclinación común de 0 a 15 grados; la cubierta (areniscas, lutitas) es el factor "
                "más importante para el diseño del frente; genera subsidencia en superficie.",
        criterio="El libro lo ubica en mantos; en vetas y cuerpos irregulares la geometría lo "
                 "descarta. Confirma la continuidad de la capa antes de modelar paneles.",
        fuente="Sección 3.4 (3.4.1-3.4.4, Taquari-Vassouras).",
    ),
    "Cámaras y pilares": Comentario(
        resumen="Método de sostenimiento natural, típico de mantos y cuerpos tabulares de "
                "potencia moderada, con mecanización completa y poco desarrollo vertical.",
        capex="No necesita relleno y consume poca madera; el CAPEX se concentra en la flota "
              "mecanizada (jumbos, LHD o camiones) y en un gran número de galerías preparatorias.",
        opex="Costo contenido: no hay relleno y el consumo de madera es pequeño. El consumo de "
             "explosivos es considerable y el de pernos o madera sube si el techo es inestable.",
        productividad="Alta (30-70 t/hombre-guardia en alta productividad, Cuadro 1.30; el rango "
                      "normal salió ilegible en el escaneo). El libro lo cita como ejemplo de "
                      "mecanización completa; en la práctica el rendimiento por "
                      "hombre-guardia a veces es solo moderado.",
        seguridad="Principal riesgo: desprendimientos del techo, que es alto y difícil de "
                  "controlar, y caídas de personal en echaderos o parrillas. Ventilación "
                  "defectuosa.",
        recuperacion="Recuperación 50-75 % (media 60 %, Cuadro 1.28); en minas peruanas 71,5 % y "
                     "7,5 % de dilución (Cuadro 1.31). Los pilares son difíciles de recuperar.",
        riesgos="El diseño de pilares condiciona la estabilidad y la recuperación; la clasificación "
                "del mineral en el tajeo es difícil.",
        criterio="Compara el valor del mineral dejado en pilares contra el costo de recuperarlos "
                 "al final de vida: puede justificar una segunda fase de minado.",
        fuente="Sección 2.1 (2.1.5); Cuadros 1.28, 1.30, 1.31.",
    ),
    "Cámaras almacén": Comentario(
        resumen="Almacenamiento provisional (shrinkage): el mineral roto sostiene el tajeo y se "
                "extrae solo un 30-40 % de forma inmediata; adecuado para vetas con buenas cajas.",
        capex="Desarrollo y preparación de 6 a 8 meses en el sistema convencional y cerca de "
              "4 meses en el mecanizado (tajeo de 100 m). En San Rafael la preparación pesó "
              "US$ 3,77/t de un total de US$ 7,95/t (alrededor de 47 %).",
        opex="US$ 7,95/t en el shrinkage mecanizado de San Rafael: desarrollo y preparación "
             "3,77; perforación 1,15; voladura 0,94; carguío y transporte 2,09 (Cuadro 3.2). "
             "Costos bajos de perforación, desarrollo y ventilación; el mantenimiento y el "
             "enmaderado de chutes lo encarecen en el sistema convencional.",
        productividad="Normal 5-10 t/hombre-guardia y alta 10-15 (Cuadro 1.30); 11,0 t por tarea "
                      "en San Rafael (mecanizado).",
        seguridad="Poca exposición por no necesitar sostenimiento al tajear; riesgo de "
                  "planchoneo cuando se extrae el mineral y atoros en chutes por pedrones.",
        recuperacion="Recuperación 93-95 % y dilución 10-15 % (Cuadro 1.27); factor de recuperación "
                     "de 75-100 % con media de 90 % (Cuadro 1.28).",
        riesgos="No aplica si las paredes diluyen mucho; la explotación selectiva es difícil en "
                "vetas irregulares; mineral almacenado inmoviliza capital y puede oxidarse.",
        criterio="Es poco flexible: no se cambia fácilmente de método. Dimensiona el inventario "
                 "de mineral almacenado como capital inmovilizado en el flujo de caja.",
        fuente="Sección 3.1 (3.1.5); Cuadros 1.27, 1.28, 1.30, 3.2 (San Rafael).",
    ),
    "Corte y relleno": Comentario(
        resumen="Método selectivo con relleno para vetas y cuerpos irregulares de roca regular "
                "a mala y mineral de alta ley, con la mayor flexibilidad geométrica.",
        capex="Depende del grado de mecanización (Cuadro 3.4). La alternativa 1 (rastrillaje y "
              "jackleg) exige menos inversión; la 3 (scooptram y jumbo) exige alta inversión con "
              "menor costo operativo. El relleno hidráulico tiene alta inversión inicial.",
        opex="Costo superior al de los métodos masivos, compensado por la ley: en el ejemplo del "
             "libro (2,2 % Cu), corte y relleno rinde US$ 21,21/t de valor frente a US$ 18,67/t "
             "de subniveles (US$ 2,48/t a favor). El relleno hidráulico es el más económico y "
             "veloz (relave gratuito).",
        productividad="Normal 10-20 t/hombre-guardia y alta 30-40 (Cuadro 1.30). Minas "
                      "peruanas: 5,9 (ascendente) y 4,0 (descendente) t/hombre-guardia.",
        seguridad="Techo controlado con relleno y sostenimiento y personal bajo techo reciente; "
                  "la mecanización busca los índices más altos de seguridad. Cuidado con la "
                  "pirita en el relave: eleva la temperatura y genera SO2 con riesgo de incendio.",
        recuperacion="Recuperación 93-95 % y dilución 15-30 % (Cuadro 1.27); en minas peruanas "
                     "ascendente 80,5 % y 13 %, descendente 93,5 % y 7 % (Cuadro 1.31).",
        riesgos="Problemas de drenaje y tuberías obstruidas, mayor volumen de agua a bombear y "
                "fenómeno del embudo si la percolación es deficiente.",
        criterio="Con ley alta y reservas limitadas, la alternativa menos mecanizada reduce el "
                 "riesgo crediticio; con reservas largas, mecaniza para bajar el OPEX por tonelada.",
        fuente="Sección 3.2; Cuadros 1.27, 1.30, 1.31, 3.4; ejemplo de la sección 1.7.",
    ),
    "Entibación con marcos": Comentario(
        resumen="Cuadros de madera (square set): método de último recurso para cuerpos pequeños, "
                "irregulares y de muy alta ley en terreno malo.",
        capex="Baja inversión en equipos, pero con gran suministro de madera y mano de obra; el "
              "relleno hidráulico es el sistema más barato para rellenar estos tajeos.",
        opex="El más caro: mano de obra intensiva y madera. El libro señala que el método declina "
             "por los altos costos de mano de obra y de materiales, y solo se justifica con una "
             "ley que los compense.",
        productividad="En Bunker Hill (Idaho): cuadros convencionales alrededor de 14 t/hombre-guardia "
                      "en mina (10,4 total); con cuadros grandes 19-20 t/hombre-guardia en mina "
                      "(18,5 total).",
        seguridad="Extracción totalmente manual y personal expuesto; en terreno muy fracturado, "
                  "los cuadros grandes pueden ser peligrosos.",
        recuperacion="Hasta 100 % de recuperación; adecuado donde la ley justifica el alto costo, "
                     "por ejemplo en pilares de alta ley entre tajeos de corte y relleno.",
        riesgos="Aplicable a cualquier forma de cuerpo, pero depende de madera y de mano de obra "
                "calificada; escasean los yacimientos de ley suficiente.",
        criterio="Úsalo solo como método de recuperación de pilares o bolsones de ley muy alta; "
                 "como método principal rara vez soporta un flujo de caja.",
        fuente="Sección 3.3 (3.3.1) y caso Bunker Hill Mine.",
    ),
}

ETIQUETAS = (("capex", "Inversión (CAPEX)"), ("opex", "Costo operativo (OPEX)"),
             ("productividad", "Productividad"), ("seguridad", "Seguridad"),
             ("recuperacion", "Recuperación y dilución"), ("riesgos", "Aplicabilidad y riesgos"),
             ("criterio", "Criterio del planificador"))


def comentario_de(metodo: str) -> Comentario | None:
    return COMENTARIOS.get(metodo)

COMENTARIOS["Hundimiento por rebanadas"] = Comentario(
    resumen="Rebanadas descendentes con hundimiento (top slicing): variante de hundimiento que el "
            "método UBC incluye, pero que el libro de explotación subterránea no desarrolla.",
    capex="Sin datos: el libro de referencia no trae cifras de inversión para este método.",
    opex="Sin datos: el libro no trae costos operativos para este método.",
    productividad="Sin datos: el libro no trae productividad (t/hombre-guardia) para este método.",
    seguridad="Sin datos del libro. En las tablas UBC el método puntúa mejor en roca muy débil o "
              "débil (RMR y RSS) y recibe puntaje máximo en yacimientos horizontales, lo que "
              "indica que se asocia a terreno de mala calidad.",
    recuperacion="Sin datos del libro.",
    riesgos="Las tablas UBC lo penalizan en yacimientos empinados (0 puntos) y lo favorecen en "
            "horizontales (4 puntos); su puntaje en forma y espesor es bajo en general.",
    criterio="Antes de recomendarlo, busca una fuente específica (casos de rebanadas descendentes "
             "con colchón de madera o malla) para cuantificar CAPEX, OPEX y productividad.",
    fuente="Tablas UBC 3 a 5 (sin comentarios del libro de explotación subterránea).",
)



# ======================================================================
# GRÁFICOS
# ======================================================================
C_MEJOR, C_VIABLE, C_DESCARTADO = "#1B7F4C", "#5B7C99", "#C0392B"
C_COMPONENTES = {"Geometría": "#34495E", "RMR": "#2E86C1", "RSS": "#F39C12"}


def grafico_totales(resultados: list[Puntaje]) -> Figure:
    """Barras horizontales con el puntaje total; mejor en verde, descartados en rojo."""
    datos = list(reversed(resultados))
    mejor = next((p.metodo for p in resultados if not p.descartado), None)
    colores = [C_DESCARTADO if p.descartado else C_MEJOR if p.metodo == mejor else C_VIABLE
               for p in datos]
    fig, ax = plt.subplots(figsize=(9, 5.2))
    barras = ax.barh([p.metodo for p in datos], [p.total for p in datos], color=colores)
    for barra, p in zip(barras, datos):
        x = p.total
        ax.text(x + (1 if x >= 0 else -1), barra.get_y() + barra.get_height() / 2, str(x),
                va="center", ha="left" if x >= 0 else "right", fontsize=9)
    ax.axvline(0, color="#444", linewidth=0.8)
    ax.set_xlabel("Puntaje total")
    ax.set_title("Idoneidad de los métodos de explotación (UBC)", fontweight="bold")
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(handles=[Patch(color=C_MEJOR, label="Más recomendado"),
                       Patch(color=C_VIABLE, label="Viable"),
                       Patch(color=C_DESCARTADO, label="Descartado (-49)")],
              loc="lower right", frameon=False, fontsize=8)
    ax.margins(x=0.12)
    fig.tight_layout()
    return fig


def grafico_apilado(resultados: list[Puntaje]) -> Figure | None:
    """Aporte de geometría, RMR y RSS en los métodos viables."""
    viables = [p for p in resultados if not p.descartado]
    if not viables:
        return None
    fig, ax = plt.subplots(figsize=(9, 4.5))
    nombres, base = [p.metodo for p in viables], [0] * len(viables)
    for etiqueta, attr in (("Geometría", "geometria"), ("RMR", "rmr"), ("RSS", "rss")):
        valores = [getattr(p, attr) for p in viables]
        ax.bar(nombres, valores, bottom=base, label=etiqueta, color=C_COMPONENTES[etiqueta])
        base = [b + v for b, v in zip(base, valores)]
    ax.set_ylabel("Puntaje")
    ax.set_title("Aporte por componente (métodos viables)", fontweight="bold")
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(frameon=False, ncol=3, fontsize=8, loc="upper right")
    plt.setp(ax.get_xticklabels(), rotation=30, ha="right")
    fig.tight_layout()
    return fig


# ======================================================================
# INFORME PDF
# ======================================================================
AZUL = colors.HexColor("#1F3A5F")


def _png(fig) -> BytesIO:
    buf = BytesIO()
    fig.savefig(buf, format="png", dpi=170)
    buf.seek(0)
    return buf


def _tabla(filas: list[list], anchos: list[float]) -> Table:
    t = Table(filas, colWidths=anchos, repeatRows=1)
    t.setStyle(TableStyle([
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#B0B7C0")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3F5F8")]),
        ("BACKGROUND", (0, 0), (-1, 0), AZUL), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold")]))
    return t


def generar_pdf(resumen: list[tuple[str, str]], resultados: list[Puntaje]) -> bytes:
    """Construye el informe y devuelve los bytes del PDF."""
    estilos = getSampleStyleSheet()
    titulo = ParagraphStyle("t", parent=estilos["Title"], textColor=AZUL, fontSize=18)
    h2 = ParagraphStyle("h2", parent=estilos["Heading2"], textColor=AZUL)
    normal = estilos["Normal"]
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm,
                            topMargin=1.8 * cm, bottomMargin=1.8 * cm,
                            title="Selección del método de explotación (UBC)")
    mejor = next((p for p in resultados if not p.descartado), None)
    texto = (f"Método con mayor puntaje: <b>{mejor.metodo}</b> ({mejor.total} puntos)."
             if mejor else "Todos los métodos fueron descartados con las características ingresadas.")
    story = [Paragraph("Selección del método de explotación minera (UBC)", titulo),
             Paragraph(f"Generado el {datetime.now():%d/%m/%Y %H:%M}", normal), Spacer(1, 10),
             Paragraph("Resultado", h2), Paragraph(texto, normal), Spacer(1, 8),
             Image(_png(grafico_totales(resultados)), width=16 * cm, height=9.2 * cm),
             Paragraph("Datos ingresados", h2),
             _tabla([["Parámetro", "Valor"]] + [list(f) for f in resumen], [6.5 * cm, 10.5 * cm])]

    rel = relativo_al_mejor(resultados)
    filas = [["#", "Método", "Geom.", "RMR", "RSS", "Total", "% del mejor", "Estado"]]
    for i, p in enumerate(resultados, 1):
        pct = f"{rel[p.metodo]:.0f} %" if rel[p.metodo] is not None else "-"
        filas.append([i, p.metodo, p.geometria, p.rmr, p.rss, p.total, pct,
                      "Descartado" if p.descartado else "Viable"])
    story += [Spacer(1, 6), Paragraph("Ranking detallado", h2),
              _tabla(filas, [w * cm for w in (0.8, 5.4, 1.5, 1.4, 1.4, 1.5, 2.3, 2.4)])]

    viables = [p for p in resultados if not p.descartado][:3]
    if viables:
        story += [Spacer(1, 8), Paragraph("Análisis del planificador (3 métodos mejor puntuados)", h2)]
        for i, p in enumerate(viables, 1):
            c = comentario_de(p.metodo)
            story += [Paragraph(f"<b>{i}. {p.metodo}</b> ({p.total} puntos)", normal),
                      Paragraph(c.resumen, normal), Spacer(1, 3)]
            filas = [[Paragraph(f"<b>{etq}</b>", normal), Paragraph(getattr(c, campo), normal)]
                     for campo, etq in ETIQUETAS]
            t = Table(filas, colWidths=[3.6 * cm, 13.4 * cm])
            t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#B0B7C0")),
                                   ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                   ("FONTSIZE", (0, 0), (-1, -1), 8)]))
            story += [t, Paragraph(f"<i>Fuente: {c.fuente}</i>", normal), Spacer(1, 8)]

    fig2 = grafico_apilado(resultados)
    if fig2 is not None:
        story += [Spacer(1, 8), Image(_png(fig2), width=16 * cm, height=8 * cm)]
    story += [Spacer(1, 8), Paragraph(
        "Nota: el método UBC asigna puntajes de idoneidad, no probabilidades. Un valor de -49 en "
        "cualquier tabla descarta el método. El resultado es una guía preliminar que debe "
        "complementarse con criterio técnico y económico.", normal)]
    doc.build(story)
    return buf.getvalue()


# ======================================================================
# FORMULARIO
# ======================================================================
def _select(label: str, opciones: dict[str, str], key: str, index: int = 0) -> str:
    codigos = list(opciones)
    return st.selectbox(label, codigos, index=index, format_func=opciones.get, key=key)


def _zona(nombre: str, clave: str, numerico: bool, prof_zona: float, k: float,
          defecto: tuple[int, int]) -> tuple[Zona, list[tuple[str, str]]]:
    """Widgets de una zona. Devuelve la zona y las líneas de resumen para el PDF."""
    st.markdown(f"**{nombre}**")
    if not numerico:
        rmr = _select("RMR", RMR_CLASES, f"{clave}_rmr_cat", defecto[0])
        rss = _select("RSS (RCU / σ1)", RSS_CLASES, f"{clave}_rss_cat", defecto[1])
        return Zona(rmr, rss), [(f"{nombre}: RMR", RMR_CLASES[rmr]),
                                (f"{nombre}: RSS", RSS_CLASES[rss])]
    c1, c2 = st.columns(2)
    rmr_v = c1.number_input("RMR (0 - 100)", min_value=0.0, max_value=100.0, value=60.0,
                            key=f"{clave}_rmr_num")
    rcu = c2.number_input("RCU (MPa)", min_value=0.0, value=100.0, key=f"{clave}_ucs")
    rmr = clasificar_rmr(rmr_v)
    s1 = esfuerzo_principal(prof_zona, k)
    rss_v = valor_rss(rcu, prof_zona, k)
    rss = clasificar_rss(rss_v)
    rss_txt = f"{rss_v:.2f}" if rss_v != float("inf") else "sin esfuerzo"
    st.caption(f"RMR: **{RMR_CLASES[rmr]}** · σ1 = {s1:.1f} MPa · RSS = {rss_txt} "
               f"→ **{RSS_CLASES[rss]}**")
    return Zona(rmr, rss), [(f"{nombre}: RMR", f"{rmr_v:g} - {RMR_CLASES[rmr]}"),
                            (f"{nombre}: RCU / profundidad", f"{rcu:g} MPa a {prof_zona:g} m"),
                            (f"{nombre}: RSS", f"{rss_txt} - {RSS_CLASES[rss]}")]


def formulario() -> tuple[Yacimiento, list[tuple[str, str]]]:
    """Renderiza el formulario en la barra lateral. Devuelve entradas y resumen."""
    resumen: list[tuple[str, str]] = []
    with st.sidebar:
        st.header("Datos del yacimiento")
        numerico = st.toggle("Ingresar valores numéricos", key="modo_num",
                             help="Clasifica automáticamente y calcula el RSS desde RCU y profundidad.")
        st.subheader("Geometría y distribución de leyes")
        forma = _select("Forma", FORMA, "forma", 1)
        if numerico:
            esp_m = st.number_input("Espesor del mineral (m)", min_value=0.0, value=15.0,
                                    step=1.0, key="espesor_num")
            espesor = clasificar_espesor(esp_m)
            st.caption(f"Clasificación: **{ESPESOR[espesor]}**")
            inc_g = st.number_input("Inclinación (°)", min_value=0.0, max_value=90.0,
                                    value=72.0, step=1.0, key="incl_num")
            inclinacion = clasificar_inclinacion(inc_g)
            st.caption(f"Clasificación: **{INCLINACION[inclinacion]}**")
            prof_m = st.number_input("Profundidad bajo la superficie (m)", min_value=0.0,
                                     value=770.0, step=10.0, key="prof_num")
            profundidad = clasificar_profundidad(prof_m)
            st.caption(f"Clasificación: **{PROFUNDIDAD[profundidad]}**")
            resumen += [("Espesor", f"{esp_m:g} m - {ESPESOR[espesor]}"),
                        ("Inclinación", f"{inc_g:g}° - {INCLINACION[inclinacion]}"),
                        ("Profundidad", f"{prof_m:g} m - {PROFUNDIDAD[profundidad]}")]
        else:
            espesor = _select("Espesor del mineral", ESPESOR, "espesor_cat", 2)
            inclinacion = _select("Inclinación", INCLINACION, "incl_cat", 2)
            profundidad = _select("Profundidad bajo la superficie", PROFUNDIDAD, "prof_cat", 2)
            prof_m = {"PP": 50.0, "In": 350.0, "P": 770.0}[profundidad]
            resumen += [("Espesor", ESPESOR[espesor]), ("Inclinación", INCLINACION[inclinacion]),
                        ("Profundidad", PROFUNDIDAD[profundidad])]
        distribucion = _select("Distribución de leyes", DISTRIBUCION, "dist")
        resumen = [("Forma", FORMA[forma])] + resumen + [
            ("Distribución de leyes", DISTRIBUCION[distribucion])]

        k, profs = 1.8, {z: prof_m for z in ZONAS}
        if numerico:
            with st.expander("Parámetros de esfuerzo (avanzado)"):
                k = st.number_input("k = σh / σv", min_value=0.1, value=1.8, step=0.1, key="k",
                                    help="El ejemplo del libro usa 1,8. σ1 = mayor entre σv y k·σv.")
                if st.checkbox("Profundidad distinta por zona", key="prof_zonas"):
                    profs = {z: st.number_input(f"Profundidad - {ZONAS_ETIQ[z].lower()} (m)",
                                                min_value=0.0, value=770.0, step=10.0,
                                                key=f"prof_{z}") for z in ZONAS}
            resumen.append(("Relación de esfuerzos k", f"{k:g}"))

        st.subheader("Geomecánica")
        zonas = {}
        for z, defecto in zip(ZONAS, ((3, 1), (3, 1), (2, 0))):
            zonas[z], lineas = _zona(ZONAS_ETIQ[z], z, numerico, profs[z], k, defecto)
            resumen += lineas
    y = Yacimiento(forma, espesor, inclinacion, distribucion, profundidad,
                   zonas["mineral"], zonas["techo"], zonas["piso"])
    return y, resumen


def cargar_ejemplo() -> None:
    """Carga en el formulario el ejemplo resuelto del documento UBC."""
    s = st.session_state
    s.update({"modo_num": True, "forma": "T", "espesor_num": 15.0, "incl_num": 72.0,
              "prof_num": 770.0, "dist": "U", "k": 1.8, "prof_zonas": True,
              "prof_mineral": 770.0, "prof_techo": 550.0, "prof_piso": 770.0,
              "mineral_rmr_num": 70.0, "techo_rmr_num": 70.0, "piso_rmr_num": 55.0,
              "mineral_ucs": 210.0, "techo_ucs": 210.0, "piso_ucs": 150.0})


# ======================================================================
# TABLAS DE REFERENCIA (con la selección actual resaltada)
# ======================================================================
def _estilo(df: pd.DataFrame, seleccion: set) -> "pd.io.formats.style.Styler":
    def resaltar(col):
        return ["background-color:#FFF3C4" if col.name in seleccion else "" for _ in col]

    def rojo(v):
        return "color:#C0392B;font-weight:bold" if v == EXCLUYENTE else ""

    sty = df.style.apply(resaltar, axis=0)
    return (sty.map(rojo) if hasattr(sty, "map") else sty.applymap(rojo))


def tabla_geometria(y: Yacimiento) -> "pd.io.formats.style.Styler":
    cols = [(et, c) for _, (et, codigos) in GEOMETRIA_COLUMNAS.items() for c in codigos]
    filas = {m: [GEOMETRIA[m][v][c] for v, (_, cs) in GEOMETRIA_COLUMNAS.items() for c in cs]
             for m in METODOS}
    df = pd.DataFrame.from_dict(filas, orient="index", columns=pd.MultiIndex.from_tuples(cols))
    sel = {(GEOMETRIA_COLUMNAS[v][0], getattr(y, v)) for v in GEOMETRIA_COLUMNAS}
    return _estilo(df, sel)


def tabla_zonas(y: Yacimiento, tabla: dict, codigos: tuple[str, ...], atributo: str):
    cols = [(ZONAS_ETIQ[z], c) for z in ZONAS for c in codigos]
    filas = {m: [tabla[m][z][c] for z in ZONAS for c in codigos] for m in METODOS}
    df = pd.DataFrame.from_dict(filas, orient="index", columns=pd.MultiIndex.from_tuples(cols))
    sel = {(ZONAS_ETIQ[z], getattr(getattr(y, z), atributo)) for z in ZONAS}
    return _estilo(df, sel)


# ======================================================================
# APLICACIÓN
# ======================================================================
st.set_page_config(page_title="Selección de método de explotación (UBC)", page_icon="⛏️",
                   layout="wide")
st.title("⛏️ Selección del método de explotación - UBC")
st.caption("Puntaje total = Geometría y leyes + RMR + RSS (mineral, caja techo y caja piso). "
           "Un valor de -49 en cualquier tabla descarta el método.")

yacimiento, resumen = formulario()
resultados = calcular(yacimiento)
mejor = next((p for p in resultados if not p.descartado), None)

tab_res, tab_desglose, tab_tablas, tab_ejemplo = st.tabs(
    ["Resultado", "Desglose por variable", "Tablas UBC", "Ejemplo del libro"])

with tab_res:
    if mejor:
        st.success(f"Método más recomendado: **{mejor.metodo}** ({mejor.total} puntos)")
    else:
        st.error("Todos los métodos fueron descartados con las características ingresadas.")
    st.pyplot(grafico_totales(resultados), width="stretch")

    viables = [p for p in resultados if not p.descartado][:3]
    if viables:
        st.subheader("Análisis del planificador: métodos mejor puntuados")
        st.caption("Cifras del libro de explotación subterránea (OCR de un escaneo): "
                   "verifícalas antes de usarlas en un estudio.")
        pestanas = st.tabs([f"{i}. {p.metodo} ({p.total})" for i, p in enumerate(viables, 1)])
        for pestana, p in zip(pestanas, viables):
            with pestana:
                c = comentario_de(p.metodo)
                st.markdown(f"**{c.resumen}**")
                for campo, etiqueta in ETIQUETAS:
                    st.markdown(f"**{etiqueta}.** {getattr(c, campo)}")
                st.caption(f"Fuente: {c.fuente}")

    fig_apilado = grafico_apilado(resultados)
    if fig_apilado is not None:
        with st.expander("Ver aporte por componente"):
            st.pyplot(fig_apilado, width="stretch")

    rel = relativo_al_mejor(resultados)
    tabla = pd.DataFrame([{
        "Método": p.metodo, "UBC (inglés)": METODOS_EN[p.metodo], "Geometría": p.geometria,
        "RMR": p.rmr, "RSS": p.rss, "Total": p.total, "% del mejor": rel[p.metodo],
        "Estado": "Descartado" if p.descartado else "Viable"} for p in resultados])
    tabla.index = range(1, len(tabla) + 1)
    st.subheader("Ranking")
    st.dataframe(tabla, width="stretch")
    st.download_button("📄 Exportar informe en PDF", data=generar_pdf(resumen, resultados),
                       file_name="seleccion_metodo_explotacion_ubc.pdf", mime="application/pdf")
    st.caption("El método entrega puntajes de idoneidad, no probabilidades.")

with tab_desglose:
    st.markdown("Puntos que recibe cada método en cada variable (en rojo, los que lo descartan).")
    desglose = pd.DataFrame({p.metodo: p.detalle for p in resultados}).T
    desglose["Total"] = [p.total for p in resultados]
    desglose.index.name = "Método"
    sty = desglose.style.map(lambda v: "color:#C0392B;font-weight:bold" if v == EXCLUYENTE else "") \
        if hasattr(desglose.style, "map") else desglose.style
    st.dataframe(sty, width="stretch")

with tab_tablas:
    st.markdown("La columna **resaltada en amarillo** es la que corresponde a tus datos. "
                "Un -49 (en rojo) descarta el método.")
    st.warning("Dos celdas difieren entre los PDF de origen y se usó el valor del primero: "
               "**Tajeo largo, RMR del mineral, clase Moderado** (4 en uno, 1 en el otro) y "
               "**Hundimiento por rebanadas, RSS de la caja techo, clase Resistente** "
               "(2 en uno, 3 en el otro). Verifícalas con el artículo original "
               "(Miller-Tait, Pakalnis y Poulin, 1995). En tajeo largo y cámaras y pilares, "
               "la caja piso no se califica en uno de los PDF; aquí se usa 0.")
    st.subheader("Tabla 3. Geometría y distribución de leyes")
    st.dataframe(tabla_geometria(yacimiento), width="stretch")
    st.subheader("Tabla 4. RMR (clasificación del macizo rocoso)")
    st.dataframe(tabla_zonas(yacimiento, RMR, RMR_CODIGOS, "rmr"), width="stretch")
    st.subheader("Tabla 5. RSS (resistencia de la sustancia rocosa)")
    st.dataframe(tabla_zonas(yacimiento, RSS, RSS_CODIGOS, "rss"), width="stretch")
    with st.expander("Definiciones de las clases (Tablas 1 y 2)"):
        st.markdown("**Forma:** masivo = todas las dimensiones del mismo orden; tabular = dos "
                    "dimensiones muy superiores al espesor (que no suele exceder 35 m); "
                    "irregular = las dimensiones varían en distancias cortas.")
        st.markdown("**Distribución de leyes:** uniforme = la ley no varía de la media; gradual = "
                    "zonas con cambio gradual; errática = cambia radicalmente en distancias cortas.")
        for titulo_, dic in (("Espesor", ESPESOR), ("Inclinación", INCLINACION),
                             ("Profundidad", PROFUNDIDAD), ("RMR", RMR_CLASES),
                             ("RSS = RCU / σ1", RSS_CLASES)):
            st.markdown(f"**{titulo_}:** " + " · ".join(dic.values()))
        st.markdown("**Esfuerzos:** σv = 0,027·H (MPa, H en m); σh = k·σv con k = 1,8; "
                    "σ1 = mayor de los dos; RSS = RCU / σ1.")

with tab_ejemplo:
    st.markdown("Ejemplo resuelto del documento: cuerpo **tabular** de **15 m** de espesor, "
                "inclinación **72°**, ley **uniforme**, a **770 m**. RMR 70 (mineral y techo) y "
                "55 (piso). RCU 210, 210 y 150 MPa. La caja techo se evalúa a 550 m y el resto "
                "a 770 m.")
    st.button("Cargar el ejemplo en el formulario", on_click=cargar_ejemplo)
    comp = pd.DataFrame({
        "Método": list(EJEMPLO_LIBRO), "Total del libro": list(EJEMPLO_LIBRO.values()),
        "Total calculado ahora": [next(p.total for p in resultados if p.metodo == m)
                                  for m in EJEMPLO_LIBRO]})
    comp["Coincide"] = comp["Total del libro"] == comp["Total calculado ahora"]
    st.dataframe(comp, hide_index=True, width="stretch")
    st.caption("Con el ejemplo cargado, la columna 'Coincide' debe quedar en verdadero en los 10 "
               "métodos. Si cambias algún dato del formulario, los totales dejarán de coincidir.")
