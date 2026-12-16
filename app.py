"""Selección del método de explotación minera - Método UBC (Miller-Tait, Pakalnis y Poulin).

Ejecutar:  streamlit run app.py
Requiere Streamlit >= 1.50 (st.fragment, width="stretch"). El tema vive en .streamlit/config.toml.

Puntaje total = Geometría y leyes + RMR (mineral, techo, piso) + RSS (mineral, techo, piso).
Un valor de -49 en cualquier tabla descarta el método.

Misma estructura que la app de Nicholas: pantalla limpia (resultado, gráfico, ranking y botón de
PDF); el análisis técnico por método va en el informe PDF y las tablas en secciones plegables.
"""
from __future__ import annotations

import logging
import shutil
import subprocess
import tempfile
import threading
from dataclasses import astuple, dataclass, field
from datetime import datetime
from functools import lru_cache
from io import BytesIO
from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st
from matplotlib import rc_context
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.figure import Figure
from matplotlib.patches import Patch
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import (Image, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)

# Cambia este valor cada vez que modifiques gráficos o informe: Streamlit solo invalida la caché
# si cambia el código de la función cacheada, no el de las funciones que ella llama.
VERSION_CACHE = "2026-12-16.1"

# ===================== DATOS: tablas UBC =====================
EXCLUYENTE = -49  # descarta el método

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

# Valores representativos cuando solo se elige la categoría (alimentan el dibujo del PDF)
ESPESOR_TIPICO = {"MA": 2.0, "A": 6.0, "In": 20.0, "G": 60.0, "MG": 120.0}
BUZAMIENTO_TIPICO = {"Hz": 10.0, "In": 40.0, "E": 70.0}
PROFUNDIDAD_TIPICA = {"PP": 50.0, "In": 350.0, "P": 770.0}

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

# Tabla 3: forma(3) | espesor(5) | inclinación(3) | leyes(3) | profundidad(3)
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
# Tabla 4 (RMR): mineral(5) | caja techo(5) | caja piso(5)
_RMR = {
    "Cielo abierto":              (3, 3, 3, 3, 3,      2, 3, 4, 4, 4,     2, 3, 4, 4, 4),
    "Hundimiento por bloques":    (4, 3, 2, 0, -49,    3, 3, 3, 2, 2,     3, 3, 3, 2, 2),
    "Cámaras por subnivel":       (1, 3, 4, 4, 4,      -49, 0, 3, 4, 4,   0, 0, 2, 3, 3),
    "Hundimiento por subniveles": (3, 4, 3, 1, 0,      4, 4, 3, 2, 2,     1, 2, 3, 3, 3),
    "Tajeo largo":                (6, 6, 4, 2, 2,      6, 5, 4, 3, 3,     0, 0, 0, 0, 0),
    "Cámaras y pilares":          (-49, 0, 3, 5, 6,    -49, 0, 3, 5, 6,   0, 0, 0, 0, 0),
    "Cámaras almacén":            (0, 1, 3, 3, 3,      0, 0, 2, 4, 4,     0, 0, 2, 3, 3),
    "Corte y relleno":            (0, 1, 2, 3, 3,      3, 5, 4, 3, 3,     3, 3, 2, 2, 2),
    "Hundimiento por rebanadas":  (3, 2, 1, 1, 0,      0, 0, 2, 3, 3,     0, 0, 1, 2, 2),
    "Entibación con marcos":      (4, 4, 1, 0, 0,      4, 4, 1, 0, 0,     3, 1, 0, 0, 0),
}
# Tabla 5 (RSS): mineral(4) | caja techo(4) | caja piso(4)
_RSS = {
    "Cielo abierto":              (4, 3, 3, 3,   3, 3, 4, 4,   3, 3, 4, 4),
    "Hundimiento por bloques":    (4, 2, 1, 0,   4, 3, 2, 0,   4, 3, 2, 1),
    "Cámaras por subnivel":       (0, 2, 4, 4,   0, 1, 4, 5,   0, 1, 3, 3),
    "Hundimiento por subniveles": (2, 3, 3, 2,   4, 3, 2, 1,   1, 2, 2, 2),
    "Tajeo largo":                (6, 5, 2, 1,   6, 5, 2, 2,   0, 0, 0, 0),
    "Cámaras y pilares":          (0, 0, 3, 6,   0, 0, 2, 6,   0, 0, 0, 0),
    "Cámaras almacén":            (0, 1, 3, 4,   0, 1, 3, 4,   0, 2, 3, 3),
    "Corte y relleno":            (0, 1, 3, 3,   3, 5, 4, 2,   1, 3, 2, 2),
    "Hundimiento por rebanadas":  (3, 2, 1, 0,   3, 2, 2, 2,   2, 2, 1, 1),
    "Entibación con marcos":      (4, 3, 1, 0,   4, 2, 1, 0,   3, 2, 0, 0),
}


def _split_geometria(row):
    out, i = {}, 0
    for variable, (_, codigos) in GEOMETRIA_COLUMNAS.items():
        out[variable] = dict(zip(codigos, row[i:i + len(codigos)]))
        i += len(codigos)
    assert i == len(row), "Fila de geometría con número de columnas incorrecto"
    return out


def _split_zonas(row, codigos):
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


# ===================== MODELOS Y CÁLCULO =====================
@dataclass(frozen=True)
class Zona:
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
    profundidad_m: float   # valor ingresado o representativo (alimenta el dibujo del PDF)
    espesor_m: float
    buzamiento: float      # grados
    resumen: tuple = ()    # ((parámetro, valor), ...) para el informe


@dataclass(frozen=True)
class Puntaje:
    metodo: str
    geometria: int
    rmr: int
    rss: int
    descartado: bool
    detalle: dict = field(default_factory=dict, compare=False)  # variable -> puntos

    @property
    def total(self):
        return self.geometria + self.rmr + self.rss


def clave(y):
    """Tupla de tipos primitivos: sirve como clave de caché y de comparación."""
    return astuple(y)


def desde_clave(c):
    return Yacimiento(*c[:5], Zona(*c[5]), Zona(*c[6]), Zona(*c[7]), *c[8:])


@lru_cache(maxsize=256)
def _calcular(c):
    y = desde_clave(c)
    resultados = []
    for metodo in METODOS:
        detalle, celdas = {}, []
        for variable, (etiqueta, _) in GEOMETRIA_COLUMNAS.items():
            valor = GEOMETRIA[metodo][variable][getattr(y, variable)]
            detalle[etiqueta] = valor
            celdas.append(valor)
        geo, rmr, rss = sum(celdas), 0, 0
        for zona in ZONAS:
            z = getattr(y, zona)
            vr, vs = RMR[metodo][zona][z.rmr], RSS[metodo][zona][z.rss]
            detalle[f"RMR {ZONAS_ETIQ[zona].lower()}"] = vr
            detalle[f"RSS {ZONAS_ETIQ[zona].lower()}"] = vs
            rmr, rss = rmr + vr, rss + vs
            celdas += [vr, vs]
        resultados.append(Puntaje(metodo, geo, rmr, rss, EXCLUYENTE in celdas, detalle))
    return tuple(sorted(resultados, key=lambda p: (p.descartado, -p.total)))


def calcular(y):
    return _calcular(clave(y))


def relativo_al_mejor(resultados):
    mejor = max((p.total for p in resultados if not p.descartado), default=0)
    return {p.metodo: round(100 * p.total / mejor, 1) if not p.descartado and mejor > 0 else None
            for p in resultados}


def clasificar_espesor(m):
    return "MA" if m < 3 else "A" if m <= 10 else "In" if m <= 30 else "G" if m <= 100 else "MG"


def clasificar_inclinacion(g):
    return "Hz" if g < 20 else "In" if g <= 55 else "E"


def clasificar_profundidad(m):
    return "PP" if m <= 100 else "In" if m <= 600 else "P"


def clasificar_rmr(v):
    return "MD" if v < 20 else "D" if v < 40 else "M" if v < 60 else "R" if v < 80 else "MR"


def clasificar_rss(v):
    return "MD" if v < 5 else "D" if v < 10 else "M" if v <= 15 else "R"


def esfuerzo_principal(profundidad_m, k=1.8):
    """σ1 (MPa): mayor entre σv = 0,027·H y σh = k·σv."""
    sv = 0.027 * profundidad_m
    return max(sv, k * sv)


def valor_rss(rcu_mpa, profundidad_m, k=1.8):
    """RSS = RCU / σ1 (infinito si la profundidad es cero)."""
    s1 = esfuerzo_principal(profundidad_m, k)
    return rcu_mpa / s1 if s1 > 0 else float("inf")


# ===================== ANÁLISIS TÉCNICO POR MÉTODO (va al informe PDF) =====================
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


# Cifras del libro "Explotación subterránea: métodos y casos prácticos" (escaneo leído con OCR):
# contrastar con el original antes de usarlas en un estudio. "Criterio" es juicio del planificador.
COMENTARIOS = {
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
        criterio="Si resulta primero, revisa también el valor del terreno superficial, el manejo "
                 "de botaderos y las restricciones socioambientales antes de descartar la opción "
                 "subterránea.",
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
    "Hundimiento por rebanadas": Comentario(
        resumen="Rebanadas descendentes con hundimiento (top slicing): variante de hundimiento que "
                "el método UBC incluye, pero que el libro de explotación subterránea no desarrolla.",
        capex="Sin datos: el libro de referencia no trae cifras de inversión para este método.",
        opex="Sin datos: el libro no trae costos operativos para este método.",
        productividad="Sin datos: el libro no trae productividad (t/hombre-guardia) para este método.",
        seguridad="Sin datos del libro. En las tablas UBC el método puntúa mejor en roca muy débil o "
                  "débil (RMR y RSS) y recibe puntaje máximo en yacimientos horizontales, lo que "
                  "indica que se asocia a terreno de mala calidad.",
        recuperacion="Sin datos del libro.",
        riesgos="Las tablas UBC lo penalizan en yacimientos empinados (0 puntos) y lo favorecen en "
                "horizontales (4 puntos); su puntaje en forma y espesor es bajo en general.",
        criterio="Antes de recomendarlo, busca una fuente específica (casos de rebanadas "
                 "descendentes con colchón de madera o malla) para cuantificar CAPEX, OPEX y "
                 "productividad.",
        fuente="Tablas UBC 3 a 5 (sin comentarios del libro de explotación subterránea).",
    ),
}

ETIQUETAS = (("capex", "Inversión (CAPEX)"), ("opex", "Costo operativo (OPEX)"),
             ("productividad", "Productividad"), ("seguridad", "Seguridad"),
             ("recuperacion", "Recuperación y dilución"), ("riesgos", "Aplicabilidad y riesgos"),
             ("criterio", "Criterio del planificador"))

# Consideraciones breves para la decisión (sección "Comentario para la decisión" del informe)
CONSIDERACIONES = {
    "Cielo abierto":
        "Verificar que la profundidad sea menor a 600 m (UBC lo descarta en yacimientos "
        "profundos) y que el desbroce real sea menor que el de equilibrio [(costo subterráneo - "
        "costo a cielo abierto) / costo del estéril]. Confirmar estabilidad de taludes, "
        "botaderos, terreno superficial y permisos.",
    "Hundimiento por bloques":
        "Considerar este método solo si el cuerpo es masivo, grande, de baja ley y se hunde de "
        "forma controlada. Realizar estudio de hundibilidad y fragmentación; la preparación larga "
        "y el CAPEX alto afectan el VAN. Referencia: recuperación 80-85 %, dilución 10-15 %.",
    "Cámaras por subnivel":
        "Verificar que el mineral y las cajas sean competentes, la estabilidad del vacío y de los "
        "pilares, y si habrá relleno (define secuencia y CAPEX). Permite alto ritmo sin personal "
        "bajo techo abierto; recuperación 95-97 %, dilución 5-10 %.",
    "Hundimiento por subniveles":
        "Considerar este método si el cuerpo es grande y la caja se hunde, aceptando subsidencia "
        "en superficie y preparación extensa. Evaluar la ley de corte con dilución de hasta 25 %. "
        "Referencia: recuperación 85-88 %, 20-50 t/hombre-guardia.",
    "Tajeo largo":
        "Verificar que exista un manto continuo, casi horizontal (0-15°), con varios paneles "
        "adyacentes, y revisar la cubierta del techo y la subsidencia. Considerar la inversión "
        "alta en soporte móvil.",
    "Cámaras y pilares":
        "Verificar el diseño de pilares y la estabilidad del techo (riesgo de caída). Considerar "
        "que la recuperación es baja (50-75 %) porque queda mineral en los pilares; apropiado "
        "para mantos de potencia moderada.",
    "Cámaras almacén":
        "Considerar este método sabiendo que la productividad es baja (5-15 t/hombre-guardia) y "
        "que requiere mucha mano de obra. Solo se extrae 30-40 % al inicio (capital inmovilizado) "
        "y hay riesgo de atoros y oxidación. Apto para veta inclinada, regular y de buenas cajas.",
    "Corte y relleno":
        "Considerar este método sabiendo que el costo del relleno y el drenaje elevan el OPEX y "
        "exigen mano de obra intensiva: la ley debe pagarlo. Dilución 15-30 %. Apto para cuerpos "
        "irregulares y roca regular a mala.",
    "Hundimiento por rebanadas":
        "Considerar este método solo en terreno de calidad muy baja (RMR y RSS bajos) y "
        "yacimientos casi horizontales. El libro de referencia no entrega costos ni "
        "productividad: cuantificarlos con otra fuente antes de recomendarlo.",
    "Entibación con marcos":
        "Considerar este método sabiendo que se tiene productividad muy baja (10-20 "
        "t/hombre-guardia), alto uso de mano de obra y alto costo de madera. Rara vez sirve como "
        "método principal; solo para pilares o bolsones de ley muy alta en terreno muy malo.",
}


# ===================== GRÁFICOS (Figure, sin pyplot) =====================
C_MEJOR, C_VIABLE, C_DESCARTADO = "#FFD72E", "#6E6E76", "#E0554A"

ESTILO_PANTALLA = {"figure.facecolor": "#1C1C1F", "axes.facecolor": "#1C1C1F",
                   "savefig.facecolor": "#1C1C1F", "text.color": "#F4F4F5",
                   "axes.labelcolor": "#A1A1AA", "axes.edgecolor": "#3A3A40",
                   "xtick.color": "#C4C4CA", "ytick.color": "#C4C4CA"}


def _png(fig, dpi=130, transparent=False, formato="png"):
    buf = BytesIO()
    fig.savefig(buf, format=formato, dpi=dpi, transparent=transparent)
    return buf.getvalue()


# rc_context modifica rcParams GLOBALES: si dos sesiones/hilos de Streamlit lo usan a la vez,
# uno puede dejar el estilo del otro. El candado serializa los renderizados.
_RC_LOCK = threading.RLock()


def _renderizar(constructor, estilo, *args, dpi=130, transparent=False, formato="png"):
    """Construye y guarda la figura dentro del mismo contexto de estilo (los ticks se
    crean de forma diferida, así que el estilo debe seguir activo al guardar)."""
    with _RC_LOCK, rc_context(estilo):
        fig = constructor(*args)
        return None if fig is None else _png(fig, dpi, transparent, formato)


def grafico_totales(resultados, paleta=None):
    c_mejor, c_viable, c_desc = paleta or (C_MEJOR, C_VIABLE, C_DESCARTADO)
    datos = list(reversed(resultados))
    mejor = next((p.metodo for p in resultados if not p.descartado), None)
    colores = [c_desc if p.descartado else c_mejor if p.metodo == mejor else c_viable
               for p in datos]
    fig = Figure(figsize=(9, 5.4))
    ax = fig.subplots()
    barras = ax.barh([p.metodo for p in datos], [p.total for p in datos], color=colores)
    for barra, p in zip(barras, datos):
        x = p.total
        ax.text(x + (1 if x >= 0 else -1), barra.get_y() + barra.get_height() / 2,
                str(x), va="center", ha="left" if x >= 0 else "right", fontsize=9)
    ax.axvline(0, color="#77777F", linewidth=0.8)
    ax.set_xlabel("Puntaje total")
    ax.set_title("Idoneidad de los métodos de explotación (UBC)", fontweight="bold")
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(handles=[Patch(color=c_mejor, label="Más recomendado"),
                       Patch(color=c_viable, label="Viable"),
                       Patch(color=c_desc, label="Descartado")],
              loc="lower right", frameon=False, fontsize=8)
    ax.margins(x=0.12)
    fig.tight_layout()
    return fig


@st.cache_data(show_spinner=False, max_entries=32)
def png_totales(c, version):
    return _renderizar(grafico_totales, ESTILO_PANTALLA, _calcular(c))


# ===================== DEPÓSITO 3D (esquema conceptual para el PDF) =====================
@lru_cache(maxsize=32)
def geometria_deposito(forma, distribucion, profundidad, potencia, buzamiento, n_puntos=3000):
    """Cuerpo centrado en E=0, N=0; superficie en cota 0. Rumbo N, buzamiento al E.
    Depende solo de 5 escalares: cambiar la geomecánica no la recalcula."""
    este = norte = 0.0
    masivo = forma == "M"
    largo = max(1.5 * potencia, 120.0) if masivo else 300.0
    ancho = largo if masivo else 250.0
    d = np.radians(buzamiento)

    def semiespesor(a, b):  # a: rumbo, b: buzamiento, ambos entre -1 y 1
        fuerza = 0.45 if forma == "I" else 0.28  # engrosamientos y adelgazamientos
        h = potencia / 2 * (1 + fuerza * np.sin(5 * a + 2 * b) * np.cos(3 * b - a)
                            + 0.12 * np.sin(11 * a - 7 * b))
        if masivo:
            return h * np.sqrt(np.clip(1 - a**2 - b**2, 0, None))
        return h * np.sqrt(np.clip(1 - a**8, 0, 1) * np.clip(1 - b**8, 0, 1))  # bordes en cuña

    def mundo(a, b, w):
        if masivo:  # contorno lobulado
            t = np.arctan2(b, a)
            ka = kb = 1 + 0.22 * np.sin(3 * t + 1) + 0.12 * np.sin(5 * t) + 0.06 * np.sin(9 * t)
        else:  # bordes dentados, distintos en rumbo y buzamiento
            ka = 1 + 0.12 * np.sin(3 * b + 0.5) + 0.06 * np.sin(9 * b)
            kb = 1 + 0.18 * np.sin(4 * a + 1) + 0.07 * np.sin(11 * a)
        amp = min(max(0.25 * potencia, 9.0), 22.0) * (1.5 if forma == "I" else 1.0)
        w = w + amp * (np.sin(2.3 * a + 0.5) * np.cos(1.7 * b) + 0.4 * np.sin(5 * a + 3 * b))
        v = b * ancho / 2 * kb
        return (este + v * np.cos(d) + w * np.sin(d), norte + a * largo / 2 * ka,
                -v * np.sin(d) + w * np.cos(d))

    if masivo:  # malla polar para cerrar bien el contorno
        r, t = np.meshgrid(np.linspace(0, 1, 25), np.linspace(0, 2 * np.pi, 49))
        a, b = r * np.cos(t), r * np.sin(t)
    else:
        a, b = np.meshgrid(np.linspace(-1, 1, 40), np.linspace(-1, 1, 40))
    cajas = [mundo(a, b, signo * semiespesor(a, b)) for signo in (1, -1)]

    rng = np.random.default_rng(7)
    pa, pb = rng.uniform(-1, 1, (2, n_puntos))
    if masivo:
        dentro = pa**2 + pb**2 < 1
        pa, pb = pa[dentro], pb[dentro]
    pw = rng.uniform(-1, 1, pa.size) * semiespesor(pa, pb)
    px, py, pz = mundo(pa, pb, pw)

    if distribucion == "U":
        ley = 0.6 + rng.normal(0, 0.03, pa.size)
    elif distribucion == "D":
        ley = 1 - np.sqrt(pa**2 + pb**2) / 1.42
    else:
        ley = np.full(pa.size, 0.15)
        for ca, cb in rng.uniform(-0.8, 0.8, (7, 2)):
            ley += 0.85 * np.exp(-((pa - ca)**2 + (pb - cb)**2) / 0.02)
    ley = np.clip(ley, 0, 1)

    desfase = -profundidad - max(c[2].max() for c in cajas)
    cajas = [(cx, cy, cz + desfase) for cx, cy, cz in cajas]

    bb = np.linspace(-1, 1, 200)  # sección vertical Este-Cota por N = 0
    cero = np.zeros_like(bb)
    corte = []
    for k in (1, -1):
        x, _, z = mundo(cero, bb, k * semiespesor(cero, bb))
        corte.append((x, z + desfase))

    return cajas, (px, py, pz + desfase), ley, corte, largo, ancho


_FORMA_DEP = {"M": "M", "T": "T", "Ir": "I"}
_DISTRIB_DEP = {"U": "U", "Gd": "D", "Er": "ER"}


def corte_deposito(y):
    """Figura para el PDF: corte vertical y vista en el espacio."""
    cajas, (px, py, pz), ley, (techo, piso), largo, ancho = geometria_deposito(
        _FORMA_DEP[y.forma], _DISTRIB_DEP[y.distribucion], y.profundidad_m, y.espesor_m,
        y.buzamiento, 6000)
    mapa = LinearSegmentedColormap.from_list("ley", ["#C9C9CF", "#E5B50B", "#7A4E00"])
    fig = Figure(figsize=(10, 4.6))

    ax = fig.add_subplot(1, 2, 1)
    franja = np.abs(py) < 0.08 * largo
    ax.scatter(px[franja], pz[franja], c=ley[franja], cmap=mapa, vmin=0, vmax=1, s=7)
    ax.plot(*techo, color="#2B2B30", lw=1.3, label="Caja techo")
    ax.plot(*piso, color="#2B2B30", lw=1.3, ls="--", label="Caja piso")
    ax.axhline(0, color="#8A6D1D", lw=2)
    xmin, xmax = min(px.min(), -100), max(px.max(), 100)
    ax.text(xmin, 4, "Superficie (cota 0)", va="bottom", fontsize=9)
    alto = np.argmax(techo[1])
    xt, zt = techo[0][alto], techo[1][alto]
    ax.annotate("", xy=(xt, zt), xytext=(xt, 0), arrowprops=dict(arrowstyle="<->", lw=0.9))
    ax.text(xt, zt / 2, f" {y.profundidad_m:g} m", fontsize=9, va="center")
    ax.set_xlim(xmin - 20, xmax + 20)
    ax.set_ylim(min(pz.min(), piso[1].min()) - 20, 30)
    ax.set_aspect("equal", adjustable="datalim")
    ax.set_title(f"Corte Este-Oeste (N = 0): buzamiento {y.buzamiento:g}° E, "
                 f"espesor {y.espesor_m:g} m", fontsize=10)
    ax.set_xlabel("Este (m)")
    ax.set_ylabel("Cota (m)")
    ax.legend(frameon=False, fontsize=8, loc="lower left")

    ax3 = fig.add_subplot(1, 2, 2, projection="3d")
    paso = max(1, px.size // 1500)
    pts = ax3.scatter(px[::paso], py[::paso], pz[::paso], c=ley[::paso], cmap=mapa,
                      vmin=0, vmax=1, s=4)
    lado = max(largo, ancho) * 0.6
    gx, gy = np.meshgrid([-lado, lado], [-lado, lado])
    ax3.plot_surface(gx, gy, np.zeros_like(gx), color="#E5B50B", alpha=0.18)
    ax3.set_box_aspect((2 * lado, 2 * lado, max(-pz.min(), 0.6 * lado)))
    ax3.view_init(elev=18, azim=-68)
    ax3.set_title("Vista en el espacio", fontsize=10)
    ax3.set_xlabel("Este (m)")
    ax3.set_ylabel("Norte (m)")
    ax3.set_zlabel("Cota (m)")
    ax3.tick_params(labelsize=7)
    fig.colorbar(pts, ax=ax3, shrink=0.55, pad=0.12, label="Ley relativa")
    fig.subplots_adjust(left=0.07, right=0.95, bottom=0.12, top=0.9, wspace=0.08)
    return fig


# ===================== INFORME PDF =====================
ORO = colors.HexColor("#FFD72E")
TEXTO = colors.HexColor("#141416")
PALETA_PDF = ("#E5B50B", "#A9A9B0", "#C0473C")
# STIXGeneral viene con matplotlib: evita buscar fuentes del sistema (lento) en cada figura
ESTILO_PDF = {"figure.facecolor": "white", "axes.facecolor": "white", "savefig.facecolor": "white",
              "font.family": "serif", "font.serif": ["STIXGeneral"],
              "text.color": "#141416", "axes.labelcolor": "#2B2B30",
              "axes.edgecolor": "#8A8A92", "xtick.color": "#141416", "ytick.color": "#141416"}

# Figuras del informe LaTeX: Latin Modern Roman (la fuente de LaTeX); si no está, STIXGeneral
ESTILO_LATEX = {**ESTILO_PDF, "font.serif": ["Latin Modern Roman", "STIXGeneral"],
                "axes.unicode_minus": False}


def _fondo(lienzo, doc):
    """Fondo blanco con cuadrícula gris amplia y filete dorado."""
    ancho, alto = A4
    lienzo.saveState()
    lienzo.setFillColor(colors.white)
    lienzo.rect(0, 0, ancho, alto, stroke=0, fill=1)
    lienzo.setStrokeColor(colors.HexColor("#E2E2E6"))
    lienzo.setLineWidth(0.5)
    paso = 1.2 * cm
    for i in range(int(ancho / paso) + 1):
        lienzo.line(i * paso, 0, i * paso, alto)
    for j in range(int(alto / paso) + 1):
        lienzo.line(0, j * paso, ancho, j * paso)
    lienzo.setFillColor(ORO)
    lienzo.rect(0, alto - 0.22 * cm, ancho, 0.22 * cm, stroke=0, fill=1)
    lienzo.restoreState()


def _tabla(filas, anchos):
    t = Table(filas, colWidths=[a * cm for a in anchos], repeatRows=1)
    t.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), "Times-Roman"),
        ("FONTSIZE", (0, 0), (-1, -1), 9.5),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#C9C9CF")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F7F7F8")]),
        ("TEXTCOLOR", (0, 1), (-1, -1), TEXTO),
        ("BACKGROUND", (0, 0), (-1, 0), ORO),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#141416")),
        ("FONTNAME", (0, 0), (-1, 0), "Times-Bold")]))
    return t


def _imagen_pdf(constructor, ancho_cm, alto_cm, *args):
    # Fondo blanco opaco: un PNG transparente se veía negro en el visor de PDF.
    png = _renderizar(constructor, ESTILO_PDF, *args, dpi=150, transparent=False)
    return Image(BytesIO(png), width=ancho_cm * cm, height=alto_cm * cm)


def _pdf_reportlab(y):
    """Respaldo si el servidor no tiene LaTeX instalado."""
    resultados = calcular(y)
    estilos = getSampleStyleSheet()
    titulo = ParagraphStyle("t", parent=estilos["Title"], textColor=TEXTO, fontName="Times-Bold",
                            fontSize=19)
    h2 = ParagraphStyle("h2", parent=estilos["Heading2"], textColor=TEXTO, fontName="Times-Bold")
    normal = ParagraphStyle("n", parent=estilos["Normal"], textColor=TEXTO,
                            fontName="Times-Roman", fontSize=11, leading=13.5)
    chico = ParagraphStyle("c", parent=normal, fontSize=9.5, leading=11.5)
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm,
                            topMargin=1.8 * cm, bottomMargin=1.8 * cm,
                            title="Selección del método de explotación (UBC)")
    viables = [p for p in resultados if not p.descartado]
    mejor = viables[0] if viables else None
    texto = (f"Método con mayor puntaje: <b>{mejor.metodo}</b> ({mejor.total} puntos)."
             if mejor else "Todos los métodos fueron descartados con las características ingresadas.")
    story = [Paragraph("Selección del método de explotación minera (UBC)", titulo),
             Paragraph(f"Generado el {datetime.now():%d/%m/%Y %H:%M}", normal), Spacer(1, 10),
             Paragraph("Resultado", h2), Paragraph(texto, normal), Spacer(1, 8),
             _imagen_pdf(lambda r: grafico_totales(r, PALETA_PDF), 16, 9.0, resultados),
             Paragraph("Corte del depósito", h2),
             _imagen_pdf(corte_deposito, 17, 7.8, y),
             Paragraph("Esquema conceptual: rumbo N-S, coordenadas locales desde cero, "
                       "extensión y leyes ilustrativas.", normal),
             Paragraph("Comentario para la decisión", h2)]
    if viables:
        for i, p in enumerate(viables[:4], 1):
            story += [Paragraph(f"<b>{i}. {p.metodo}:</b> {CONSIDERACIONES[p.metodo]}", normal),
                      Spacer(1, 4)]
    else:
        story.append(Paragraph("Ningún método es viable: revisar los datos de entrada.", normal))

    if viables:
        story += [Paragraph("Análisis técnico de los 3 métodos mejor puntuados", h2),
                  Paragraph("Cifras del libro de explotación subterránea (escaneo leído con OCR): "
                            "contrastar con el original antes de usarlas en un estudio.", chico)]
        for i, p in enumerate(viables[:3], 1):
            c = COMENTARIOS[p.metodo]
            filas = [[Paragraph(f"<b>{etq}</b>", chico), Paragraph(getattr(c, campo), chico)]
                     for campo, etq in ETIQUETAS]
            t = Table(filas, colWidths=[3.6 * cm, 13.4 * cm])
            t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#C9C9CF")),
                                   ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                   ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F7F7F8"))]))
            story += [Spacer(1, 6), Paragraph(f"<b>{i}. {p.metodo}</b> ({p.total} puntos)", normal),
                      Paragraph(c.resumen, chico), Spacer(1, 3), t,
                      Paragraph(f"<i>Fuente: {c.fuente}</i>", chico)]

    story.append(Paragraph("Datos ingresados", h2))
    story.append(_tabla([["Parámetro", "Valor"]] + [list(f) for f in y.resumen], (6.5, 10.5)))
    rel = relativo_al_mejor(resultados)
    filas = [["#", "Método", "Geom.", "RMR", "RSS", "Total", "% del mejor", "Estado"]]
    for i, p in enumerate(resultados, 1):
        pct = f"{rel[p.metodo]:.0f} %" if rel[p.metodo] is not None else "-"
        filas.append([i, p.metodo, p.geometria, p.rmr, p.rss, p.total, pct,
                      "Descartado" if p.descartado else "Viable"])
    story += [Spacer(1, 6), Paragraph("Ranking detallado", h2),
              _tabla(filas, (0.8, 5.4, 1.5, 1.4, 1.4, 1.5, 2.3, 2.4)),
              Spacer(1, 8), Paragraph(
                  "Nota: el método UBC asigna puntajes de idoneidad, no probabilidades. Un valor "
                  "de -49 en cualquier tabla descarta el método. El resultado es una guía "
                  "preliminar que debe complementarse con criterio técnico y económico.", normal)]
    doc.build(story, onFirstPage=_fondo, onLaterPages=_fondo)
    return buf.getvalue()


# ===================== INFORME EN LaTeX =====================
_ESC_TEX = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#",
            "_": r"\_", "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}",
            "^": r"\textasciicircum{}", "°": r"\textdegree{}", "·": r"\textperiodcentered{}"}


def tex(texto):
    """Escapa caracteres especiales de LaTeX."""
    return "".join(_ESC_TEX.get(ch, ch) for ch in str(texto))


PREAMBULO_TEX = r"""\documentclass[11pt,a4paper]{article}
\usepackage[utf8]{inputenc}
\usepackage[T1]{fontenc}
\usepackage{textcomp}
\usepackage{lmodern}
\usepackage[a4paper,left=2cm,right=2cm,top=1.8cm,bottom=1.8cm]{geometry}
\usepackage[table]{xcolor}
\usepackage{graphicx,booktabs,array,tabularx,eso-pic,tikz}
\definecolor{oro}{HTML}{FFD72E}
\definecolor{texto}{HTML}{141416}
\definecolor{rejilla}{HTML}{E2E2E6}
\definecolor{filagris}{HTML}{F7F7F8}
\definecolor{zmineral}{HTML}{FFF6D6}
\definecolor{ztecho}{HTML}{E8F0FA}
\definecolor{zpiso}{HTML}{E9F4E8}
\AtBeginDocument{\color{texto}}
\setlength{\parindent}{0pt}
\setlength{\parskip}{6pt}
\sloppy
\pagestyle{empty}
\AddToShipoutPictureBG{\AtPageLowerLeft{%
  \begin{tikzpicture}[overlay]
    \draw[step=1.2cm,color=rejilla,line width=0.25pt] (0,0) grid (\paperwidth,\paperheight);
    \fill[oro] (0,\paperheight-0.22cm) rectangle (\paperwidth,\paperheight);
  \end{tikzpicture}}}
\newcommand{\seccion}[1]{\par\vspace{4pt}{\large\bfseries #1}\par\nopagebreak\vspace{2pt}}
\begin{document}
"""


def _tabla_tex(cabecera, filas, spec, colores=None):
    """colores: nombre de color de fondo por fila; si es None, filas alternadas."""
    lineas = [r"{\small\setlength{\tabcolsep}{3.5pt}",
              "" if colores else r"\rowcolors{2}{white}{filagris}",
              r"\begin{tabularx}{\textwidth}{" + spec + "}", r"\toprule",
              r"\rowcolor{oro}" + " & ".join(r"\textbf{" + tex(h) + "}" for h in cabecera)
              + r" \\", r"\midrule"]
    for i, fila in enumerate(filas):
        fondo = r"\rowcolor{" + colores[i] + "}" if colores else ""
        lineas.append(fondo + " & ".join(tex(c) for c in fila) + r" \\")
    lineas += [r"\bottomrule", r"\end{tabularx}", "}"]
    return "\n".join(lineas)


def _analisis_tex(c):
    """Tabla etiqueta/texto con el análisis técnico de un método."""
    filas = [r"\textbf{" + tex(etq) + "} & " + tex(getattr(c, campo)) + r" \\"
             for campo, etq in ETIQUETAS]
    return "\n".join([r"{\small\setlength{\tabcolsep}{4pt}\rowcolors{1}{white}{filagris}",
                      r"\begin{tabularx}{\textwidth}{>{\raggedright\arraybackslash}p{3.3cm}X}",
                      r"\toprule", *filas, r"\bottomrule", r"\end{tabularx}}"])


def _color_zona(parametro):
    if parametro.startswith("Mineral"):
        return "zmineral"
    if parametro.startswith("Caja techo"):
        return "ztecho"
    return "zpiso" if parametro.startswith("Caja piso") else "white"


def construir_latex(y, resultados):
    """Devuelve (código .tex, {nombre de figura: bytes})."""
    viables = [p for p in resultados if not p.descartado]
    mejor = viables[0] if viables else None
    figuras = {
        "totales.pdf": _renderizar(lambda r: grafico_totales(r, PALETA_PDF), ESTILO_LATEX,
                                   resultados, formato="pdf"),
        "corte.png": _renderizar(corte_deposito, ESTILO_LATEX, y, dpi=200),
    }

    resumen = (r"Método con mayor puntaje: \textbf{" + tex(mejor.metodo) + "} ("
               + str(mejor.total) + " puntos)." if mejor else
               "Todos los métodos fueron descartados con las características ingresadas.")
    L = [PREAMBULO_TEX,
         r"\begin{center}{\LARGE\bfseries Selección del método de explotación minera (UBC)}\\[4pt]",
         f"Generado el {datetime.now():%d/%m/%Y %H:%M}" + r"\end{center}",
         r"\seccion{Resultado}", resumen,
         r"\begin{center}\includegraphics[width=\linewidth]{totales.pdf}\end{center}",
         r"\seccion{Corte del depósito}",
         r"\begin{center}\includegraphics[width=\linewidth]{corte.png}\end{center}",
         "Esquema conceptual: rumbo N-S, coordenadas locales desde cero, extensión y leyes "
         "ilustrativas.",
         r"\seccion{Comentario para la decisión}"]
    if viables:
        for i, p in enumerate(viables[:4], 1):
            L.append(r"\textbf{" + f"{i}. " + tex(p.metodo) + r":} "
                     + tex(CONSIDERACIONES[p.metodo]) + r"\par")
        L += [r"\seccion{Análisis técnico de los 3 métodos mejor puntuados}",
              tex("Cifras del libro de explotación subterránea (escaneo leído con OCR): "
                  "contrastar con el original antes de usarlas en un estudio.")]
        for i, p in enumerate(viables[:3], 1):
            c = COMENTARIOS[p.metodo]
            L += [r"\textbf{" + f"{i}. " + tex(p.metodo) + "} (" + str(p.total) + " puntos). "
                  + tex(c.resumen), _analisis_tex(c),
                  r"{\small\textit{" + tex("Fuente: " + c.fuente) + "}}"]
    else:
        L.append("Ningún método es viable: revisar los datos de entrada.")

    filas = [list(f) for f in y.resumen]
    colores = [_color_zona(f[0]) for f in filas]
    L += [r"\seccion{Datos ingresados}",
          _tabla_tex(["Parámetro", "Valor"], filas, r">{\raggedright\arraybackslash}p{6.5cm}X",
                     colores)]

    rel = relativo_al_mejor(resultados)
    filas = []
    for i, p in enumerate(resultados, 1):
        pct = f"{rel[p.metodo]:.0f} %" if rel[p.metodo] is not None else "-"
        filas.append([i, p.metodo, p.geometria, p.rmr, p.rss, p.total, pct,
                      "Descartado" if p.descartado else "Viable"])
    L += [r"\seccion{Ranking detallado}",
          _tabla_tex(["#", "Método", "Geom.", "RMR", "RSS", "Total", "% del mejor", "Estado"],
                     filas, r"c>{\raggedright\arraybackslash}Xcccccc")]
    L += [r"\par\vspace{6pt}",
          tex("Nota: el método UBC asigna puntajes de idoneidad, no probabilidades. Un valor de "
              "-49 en cualquier tabla descarta el método. El resultado es una guía preliminar "
              "que debe complementarse con criterio técnico y económico."),
          r"\end{document}"]
    return "\n".join(L), figuras


def compilar_latex(codigo, figuras):
    """Compila con pdflatex. Devuelve (bytes del PDF o None, motivo del fallo)."""
    exe = shutil.which("pdflatex")
    if exe is None:
        return None, "pdflatex no está instalado en el servidor"
    with tempfile.TemporaryDirectory() as carpeta:
        ruta = Path(carpeta)
        (ruta / "informe.tex").write_text(codigo, encoding="utf-8")
        for nombre, datos in figuras.items():
            (ruta / nombre).write_bytes(datos)
        try:
            r = subprocess.run([exe, "-interaction=nonstopmode", "-halt-on-error", "informe.tex"],
                               cwd=carpeta, capture_output=True, timeout=90)
        except (subprocess.TimeoutExpired, OSError) as exc:
            return None, str(exc)
        pdf = ruta / "informe.pdf"
        if r.returncode != 0 or not pdf.exists():
            return None, r.stdout.decode("utf-8", "replace")[-600:]
        return pdf.read_bytes(), ""


@st.cache_data(show_spinner=False, max_entries=8)
def generar_informe(c, version):
    """PDF compilado con LaTeX (o ReportLab como respaldo)."""
    y = desde_clave(c)
    codigo, figuras = construir_latex(y, calcular(y))
    pdf, error = compilar_latex(codigo, figuras)
    if pdf is not None:
        return {"pdf": pdf, "motor": "LaTeX", "error": ""}
    return {"pdf": _pdf_reportlab(y), "motor": "ReportLab", "error": error}


@st.fragment
def seccion_pdf(c):
    """Fragmento: pulsar el botón solo re-ejecuta esta función, no toda la página."""
    if st.button("📄 Preparar informe"):
        with st.spinner("Compilando informe..."):
            generar_informe(c, VERSION_CACHE)
        st.session_state["pdf_listo"] = c
    listo = st.session_state.get("pdf_listo")
    if listo == c:
        informe = generar_informe(c, VERSION_CACHE)
        if informe["motor"] != "LaTeX":
            st.warning("No se pudo compilar con LaTeX; se generó el PDF con el motor de respaldo.")
        st.download_button("⬇️ Descargar informe PDF", data=informe["pdf"],
                           file_name="seleccion_metodo_explotacion_ubc.pdf",
                           mime="application/pdf")
    elif listo is not None:
        st.caption("Los datos cambiaron: vuelve a preparar el informe.")


# ===================== FORMULARIO =====================
def _init(key, valor):
    if key not in st.session_state:
        st.session_state[key] = valor


def _select(label, opciones, key, index=0):
    codigos = list(opciones)
    _init(key, codigos[index])
    return st.selectbox(label, codigos, format_func=opciones.get, key=key)


def _num(label, key, valor, **kw):
    _init(key, valor)
    return st.number_input(label, key=key, **kw)


def _zona(nombre, clave_zona, numerico, prof_zona, k, defecto):
    """Widgets de una zona. Devuelve la zona y las líneas de resumen para el informe."""
    st.markdown(f"**{nombre}**")
    if not numerico:
        rmr = _select("RMR", RMR_CLASES, f"{clave_zona}_rmr_cat", defecto[0])
        rss = _select("RSS (RCU / σ1)", RSS_CLASES, f"{clave_zona}_rss_cat", defecto[1])
        return Zona(rmr, rss), [(f"{nombre}: RMR", RMR_CLASES[rmr]),
                                (f"{nombre}: RSS", RSS_CLASES[rss])]
    c1, c2 = st.columns(2)
    with c1:
        rmr_v = _num("RMR (0 - 100)", f"{clave_zona}_rmr_num", 60.0, min_value=0.0, max_value=100.0)
    with c2:
        rcu = _num("RCU (MPa)", f"{clave_zona}_ucs", 100.0, min_value=0.0)
    rmr = clasificar_rmr(rmr_v)
    s1 = esfuerzo_principal(prof_zona, k)
    rss_v = valor_rss(rcu, prof_zona, k)
    rss = clasificar_rss(rss_v)
    rss_txt = f"{rss_v:.2f}" if rss_v != float("inf") else "sin esfuerzo"
    st.caption(f"RMR: **{RMR_CLASES[rmr]}** · σ1 = {s1:.1f} MPa · RSS = {rss_txt} "
               f"→ **{RSS_CLASES[rss]}**")
    return Zona(rmr, rss), [(f"{nombre}: RMR", f"{rmr_v:g} - {RMR_CLASES[rmr]}"),
                            (f"{nombre}: RCU y profundidad", f"{rcu:g} MPa a {prof_zona:g} m"),
                            (f"{nombre}: RSS", f"{rss_txt} - {RSS_CLASES[rss]}")]


def formulario():
    """Renderiza el formulario en la barra lateral. Devuelve el yacimiento (con resumen)."""
    resumen = []
    with st.sidebar:
        st.header("Datos del yacimiento")
        numerico = st.toggle("Ingresar valores numéricos", key="modo_num",
                             help="Clasifica automáticamente y calcula el RSS desde RCU y "
                                  "profundidad.")
        st.subheader("Geometría y distribución de leyes")
        forma = _select("Forma", FORMA, "forma", 1)
        if numerico:
            esp_m = _num("Espesor del mineral (m)", "espesor_num", 15.0, min_value=0.0, step=1.0)
            espesor = clasificar_espesor(esp_m)
            st.caption(f"Clasificación: **{ESPESOR[espesor]}**")
            inc_g = _num("Inclinación (°)", "incl_num", 72.0, min_value=0.0, max_value=90.0,
                         step=1.0)
            inclinacion = clasificar_inclinacion(inc_g)
            st.caption(f"Clasificación: **{INCLINACION[inclinacion]}**")
            prof_m = _num("Profundidad bajo la superficie (m)", "prof_num", 770.0,
                          min_value=0.0, step=10.0)
            profundidad = clasificar_profundidad(prof_m)
            st.caption(f"Clasificación: **{PROFUNDIDAD[profundidad]}**")
            esp_m, buzamiento = max(esp_m, 1.0), inc_g
            resumen += [("Espesor", f"{esp_m:g} m - {ESPESOR[espesor]}"),
                        ("Inclinación", f"{inc_g:g}° - {INCLINACION[inclinacion]}"),
                        ("Profundidad", f"{prof_m:g} m - {PROFUNDIDAD[profundidad]}")]
        else:
            espesor = _select("Espesor del mineral", ESPESOR, "espesor_cat", 2)
            inclinacion = _select("Inclinación", INCLINACION, "incl_cat", 2)
            profundidad = _select("Profundidad bajo la superficie", PROFUNDIDAD, "prof_cat", 2)
            esp_m, buzamiento = ESPESOR_TIPICO[espesor], BUZAMIENTO_TIPICO[inclinacion]
            prof_m = PROFUNDIDAD_TIPICA[profundidad]
            resumen += [("Espesor", ESPESOR[espesor]), ("Inclinación", INCLINACION[inclinacion]),
                        ("Profundidad", PROFUNDIDAD[profundidad])]
        distribucion = _select("Distribución de leyes", DISTRIBUCION, "dist")
        resumen = [("Forma", FORMA[forma])] + resumen + [
            ("Distribución de leyes", DISTRIBUCION[distribucion])]

        k, profs = 1.8, {z: prof_m for z in ZONAS}
        if numerico:
            with st.expander("Parámetros de esfuerzo (avanzado)"):
                k = _num("k = σh / σv", "k", 1.8, min_value=0.1, step=0.1,
                         help="El ejemplo del libro usa 1,8. σ1 = mayor entre σv y k·σv.")
                if st.checkbox("Profundidad distinta por zona", key="prof_zonas"):
                    profs = {z: _num(f"Profundidad - {ZONAS_ETIQ[z].lower()} (m)", f"prof_{z}",
                                     770.0, min_value=0.0, step=10.0) for z in ZONAS}
            resumen.append(("Relación de esfuerzos k", f"{k:g}"))

        st.subheader("Geomecánica")
        zonas = {}
        for z, defecto in zip(ZONAS, ((3, 1), (3, 1), (2, 0))):
            zonas[z], lineas = _zona(ZONAS_ETIQ[z], z, numerico, profs[z], k, defecto)
            resumen += lineas
    return Yacimiento(forma, espesor, inclinacion, distribucion, profundidad, zonas["mineral"],
                      zonas["techo"], zonas["piso"], float(prof_m), float(esp_m),
                      float(buzamiento), tuple(resumen))


def cargar_ejemplo():
    """Carga en el formulario el ejemplo resuelto del documento UBC."""
    st.session_state.update({
        "modo_num": True, "forma": "T", "espesor_num": 15.0, "incl_num": 72.0,
        "prof_num": 770.0, "dist": "U", "k": 1.8, "prof_zonas": True,
        "prof_mineral": 770.0, "prof_techo": 550.0, "prof_piso": 770.0,
        "mineral_rmr_num": 70.0, "techo_rmr_num": 70.0, "piso_rmr_num": 55.0,
        "mineral_ucs": 210.0, "techo_ucs": 210.0, "piso_ucs": 150.0})


# ===================== TABLAS DE REFERENCIA (selección resaltada) =====================
def _estilo(df, seleccion):
    def resaltar(col):
        return ["background-color:#4A3F10;color:#FFD72E" if col.name in seleccion else ""
                for _ in col]

    def rojo(v):
        return "color:#FF7A6E;font-weight:bold" if v == EXCLUYENTE else ""

    sty = df.style.apply(resaltar, axis=0)
    return sty.map(rojo) if hasattr(sty, "map") else sty.applymap(rojo)


def tabla_geometria(y):
    cols = [(et, c) for _, (et, codigos) in GEOMETRIA_COLUMNAS.items() for c in codigos]
    filas = {m: [GEOMETRIA[m][v][c] for v, (_, cs) in GEOMETRIA_COLUMNAS.items() for c in cs]
             for m in METODOS}
    df = pd.DataFrame.from_dict(filas, orient="index", columns=pd.MultiIndex.from_tuples(cols))
    return _estilo(df, {(GEOMETRIA_COLUMNAS[v][0], getattr(y, v)) for v in GEOMETRIA_COLUMNAS})


def tabla_zonas(y, tabla, codigos, atributo):
    cols = [(ZONAS_ETIQ[z], c) for z in ZONAS for c in codigos]
    filas = {m: [tabla[m][z][c] for z in ZONAS for c in codigos] for m in METODOS}
    df = pd.DataFrame.from_dict(filas, orient="index", columns=pd.MultiIndex.from_tuples(cols))
    return _estilo(df, {(ZONAS_ETIQ[z], getattr(getattr(y, z), atributo)) for z in ZONAS})


# ===================== DISEÑO =====================
CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Figtree:wght@400;600;700&display=swap');
html, body, .stApp, button, input { font-family: 'Figtree', Arial, sans-serif; }
h1, h2, h3 { font-family: 'Figtree', Arial, sans-serif !important; font-weight: 700 !important;
             color: #FFFFFF; letter-spacing: -0.01em; }
h1 { font-size: 2.2rem !important; margin-bottom: .4rem !important; }
.stApp { background: #141416; }
.stApp [data-testid="stMarkdownContainer"], .stApp [data-testid="stWidgetLabel"] p,
.stApp [data-testid="stCaptionContainer"] { color: #F4F4F5; }
header[data-testid="stHeader"] { background: transparent; }
#MainMenu, [data-testid="stAppDeployButton"], footer { display: none; }
.block-container { max-width: 1080px; padding-top: 3.5rem; }
[data-testid="stSidebar"] { background: #1A1A1D; border-right: 1px solid #2E2E32; }
[data-testid="stSidebar"] h3 { font-size: 1.05rem !important; border-bottom: 2px solid #FFD72E;
                              padding-bottom: .35rem !important; }
[data-testid="stSelectbox"] div[data-baseweb="select"] > div,
[data-testid="stSelectbox"] [role="group"],
[data-testid="stNumberInputContainer"] {
    background: #232327 !important; border: 1px solid #48484F !important;
    border-radius: 12px !important; }
[data-testid="stSelectbox"] div[data-baseweb="select"] > div:hover,
[data-testid="stSelectbox"] [role="group"]:hover,
[data-testid="stNumberInputContainer"]:focus-within { border-color: #FFD72E !important; }
[data-testid="stSelectbox"] svg { color: #FFD72E; fill: #FFD72E; }
[data-testid="stNumberInput"] button { background: #2E2A18; color: #FFD72E; border-radius: 0; }
[data-testid="stNumberInput"] button:hover { background: #FFD72E; color: #141416; }
[data-testid="stRadio"] [role="radiogroup"] label {
    background: #232327; border: 1px solid #48484F; border-radius: 12px; padding: .3rem .7rem; }
[data-testid="stRadio"] [role="radiogroup"] label:has(input:checked) {
    background: #2E2A18; border-color: #FFD72E; }
[data-testid="stButton"] button {
    background: transparent; border: 1px solid #FFD72E; border-radius: 14px;
    padding: .6rem 1.6rem; }
[data-testid="stButton"] button, [data-testid="stButton"] button p {
    color: #FFD72E; font-weight: 600; }
[data-testid="stButton"] button:hover { background: #FFD72E; }
[data-testid="stButton"] button:hover p { color: #141416; }
[data-testid="stDownloadButton"] button {
    background: linear-gradient(90deg, #FFF08A, #FFD72E 55%, #E5B50B);
    border: 0; border-radius: 14px; padding: .75rem 2rem; }
[data-testid="stDownloadButton"] button, [data-testid="stDownloadButton"] button p {
    color: #141416; font-weight: 600; }
[data-testid="stDownloadButton"] button:hover { filter: brightness(1.08); }
button:focus-visible { outline: 3px solid #FFF08A !important; outline-offset: 2px; }
[data-testid="stAlertContainer"] {
    background: #232115; border: 1px solid #FFD72E; border-radius: 14px; }
[data-testid="stAlertContainer"] p { color: #FFD72E; font-size: 1.1rem; }
[data-testid="stExpander"] details { background: #1C1C1F; border-color: #2E2E32; border-radius: 14px; }
[data-testid="stExpander"] summary:hover { color: #FFD72E; }
[role="listbox"] [role="option"]:hover { background: #2E2A18 !important; }
[role="listbox"] [role="option"][aria-selected="true"] {
    background: #FFD72E !important; font-weight: 600; }
[role="listbox"] [role="option"][aria-selected="true"] * {
    color: #141416 !important; background: transparent !important; }
[role="listbox"] [role="option"][aria-selected="true"] { color: #141416 !important; }
</style>
"""


# ===================== APLICACIÓN =====================
def main():
    st.set_page_config(page_title="Selección de método de explotación (UBC)", page_icon="⛏️",
                       layout="wide")
    st.markdown(CSS, unsafe_allow_html=True)
    st.title("Selección del método de explotación")
    st.caption("Método UBC: Geometría + RMR + RSS. Un -49 descarta el método.")

    y = formulario()
    c = clave(y)
    resultados = calcular(y)
    mejor = next((p for p in resultados if not p.descartado), None)

    if mejor:
        st.success(f"Método más recomendado: **{mejor.metodo}** ({mejor.total} puntos)")
    else:
        st.error("Todos los métodos fueron descartados con las características ingresadas.")

    st.image(png_totales(c, VERSION_CACHE), width="stretch")

    rel = relativo_al_mejor(resultados)
    tabla = pd.DataFrame([{
        "Método": p.metodo, "Geometría": p.geometria, "RMR": p.rmr, "RSS": p.rss,
        "Total": p.total, "% del mejor": rel[p.metodo],
        "Estado": "Descartado" if p.descartado else "Viable",
    } for p in resultados])
    tabla.index = range(1, len(tabla) + 1)
    st.subheader("Ranking")
    st.dataframe(tabla, width="stretch")

    seccion_pdf(c)

    with st.expander("Desglose por variable"):
        desglose = pd.DataFrame({p.metodo: p.detalle for p in resultados}).T
        desglose["Total"] = [p.total for p in resultados]
        desglose.index.name = "Método"
        sty = desglose.style
        sty = sty.map(lambda v: "color:#FF7A6E;font-weight:bold" if v == EXCLUYENTE else "") \
            if hasattr(sty, "map") else sty
        st.dataframe(sty, width="stretch")

    with st.expander("Tablas UBC"):
        st.caption("La columna resaltada en dorado corresponde a tus datos; un -49 (rojo) "
                   "descarta el método.")
        st.warning("Dos celdas difieren entre los PDF de origen y se usó el valor del primero: "
                   "Tajeo largo, RMR del mineral, clase Moderado (4 en uno, 1 en el otro) e "
                   "Hundimiento por rebanadas, RSS de la caja techo, clase Resistente (2 en uno, "
                   "3 en el otro). Verifícalas con el artículo original (Miller-Tait et al., "
                   "1995). En tajeo largo y cámaras y pilares la caja piso se califica con 0.")
        st.markdown("**Tabla 3. Geometría y distribución de leyes**")
        st.dataframe(tabla_geometria(y), width="stretch")
        st.markdown("**Tabla 4. RMR (clasificación del macizo rocoso)**")
        st.dataframe(tabla_zonas(y, RMR, RMR_CODIGOS, "rmr"), width="stretch")
        st.markdown("**Tabla 5. RSS (resistencia de la sustancia rocosa)**")
        st.dataframe(tabla_zonas(y, RSS, RSS_CODIGOS, "rss"), width="stretch")
        st.caption("Esfuerzos: σv = 0,027·H (MPa, H en m); σh = k·σv con k = 1,8; σ1 = mayor de "
                   "los dos; RSS = RCU / σ1.")

    with st.expander("Ejemplo del libro"):
        st.caption("Cuerpo tabular de 15 m, 72°, ley uniforme, a 770 m; RMR 70/70/55 y RCU "
                   "210/210/150 MPa (techo evaluado a 550 m).")
        st.button("Cargar el ejemplo en el formulario", on_click=cargar_ejemplo)
        comp = pd.DataFrame({
            "Método": list(EJEMPLO_LIBRO), "Total del libro": list(EJEMPLO_LIBRO.values()),
            "Total calculado": [next(p.total for p in resultados if p.metodo == m)
                                for m in EJEMPLO_LIBRO]})
        comp["Coincide"] = comp["Total del libro"] == comp["Total calculado"]
        st.dataframe(comp, hide_index=True, width="stretch")

    st.caption("El método entrega puntajes de idoneidad, no probabilidades.")


if __name__ == "__main__":
    main()
