"""Limpieza del Excel 'comunidades_rurales_2026.xlsx'.

El Excel original NO se modifica: pandas ignora colores y celdas combinadas; aquí se resuelven los
problemas de fondo (encabezado de 3 filas, Sí/SÍ, municipios mal escritos, blancos ambiguos, etc.).
"""
import re
import warnings
from difflib import get_close_matches

import numpy as np
import pandas as pd
from openpyxl import load_workbook

from functions.geo import MUNI, clave_comunidad, norm

# ------------------------------------------------------------------ columnas (por posición)
COLUMNAS = [
    "folio", "fecha", "municipio", "comunidad", "zona", "capacitador", "edad", "sexo", "escolaridad", "ocupacion",
    "p1_escucho_ddhh", "p2_conoce_institucion",
    "p3_salud", "p3_educacion", "p3_vida_sin_violencia", "p3_no_discriminacion", "p3_ninez", "p3_mujeres",
    "p3_adultos_mayores", "p3_indigenas", "p3_agua_alimentacion", "p3_acceso_justicia",
    "p3_sexuales_reproductivos", "p3_ninguno",
    "p4_vulnerado", "p5_area_vulneracion", "p6_sabe_donde_acudir",
    "p7_violencia_mujeres", "p7_discriminacion", "p7_violencia_ninez", "p7_acceso_salud", "p7_acceso_educacion",
    "p7_adicciones", "p7_trata", "p7_maltrato_adultos_mayores", "p7_discapacidad", "p7_otro",
    "p7_otro_especificar",
    "p8_ddhh_importantes", "p8_respeto_dignidad", "p8_igualdad_mujeres", "p8_trato_adultos_mayores",
    "p8_hay_discriminacion", "p8_autoridades_respetan",
    "p9_interes_capacitacion", "p10_modalidad", "p11_comentario",
]

P3 = {  # derechos que cree tener
    "p3_salud": "Salud", "p3_educacion": "Educación", "p3_vida_sin_violencia": "Vida libre de violencia",
    "p3_no_discriminacion": "No discriminación / vivienda digna", "p3_ninez": "Niñas, niños y adolescentes",
    "p3_mujeres": "Mujeres", "p3_adultos_mayores": "Personas adultas mayores",
    "p3_indigenas": "Comunidades indígenas", "p3_agua_alimentacion": "Agua y alimentación",
    "p3_acceso_justicia": "Acceso a la justicia", "p3_sexuales_reproductivos": "Sexuales y reproductivos",
}
P7 = {  # temas de preocupación
    "p7_violencia_mujeres": "Violencia contra las mujeres", "p7_discriminacion": "Discriminación",
    "p7_violencia_ninez": "Violencia hacia niñas, niños y adolescentes", "p7_acceso_salud": "Acceso a la salud",
    "p7_acceso_educacion": "Acceso a la educación", "p7_adicciones": "Consumo de sustancias y adicciones",
    "p7_trata": "Trata de personas", "p7_maltrato_adultos_mayores": "Maltrato a personas adultas mayores",
    "p7_discapacidad": "Derechos de personas con discapacidad",
}
P8 = {  # actitudes (Likert)
    "p8_ddhh_importantes": "Los DDHH son importantes para la vida diaria",
    "p8_respeto_dignidad": "Todas las personas son tratadas con respeto y dignidad",
    "p8_igualdad_mujeres": "Las mujeres tienen las mismas oportunidades que los hombres",
    "p8_trato_adultos_mayores": "Las personas mayores reciben trato digno",
    "p8_hay_discriminacion": "Hay discriminación por origen, apariencia o condición (afirmación negativa)",
    "p8_autoridades_respetan": "Las autoridades respetan los derechos de la comunidad",
}

ORD = {
    "edad": ["Menos de 18", "18-29", "30-49", "50-64", "65 o más"],
    "escolaridad": ["Sin escolaridad", "Primaria", "Secundaria", "Preparatoria o más"],
    "p1_escucho_ddhh": ["Nunca he escuchado hablar de ello", "He escuchado algo", "Sí, conozco bien el tema"],
    "p2_conoce_institucion": ["No, no la conozco", "He escuchado de ella pero no sé bien qué hace",
                              "Sí, conozco la PRODHEG"],
    "p6_sabe_donde_acudir": ["No, no sé a dónde acudir", "Lo he escuchado pero no estoy segura/o",
                             "Sí, sé a dónde ir"],
    "likert": ["Muy en desacuerdo", "En desacuerdo", "Neutral", "De acuerdo", "Muy de acuerdo"],
}

_ALIAS_MUNI = {"dolores hidalgo c i n": "Dolores Hidalgo",
               "dolores hidalgo cuna de la independencia nacional": "Dolores Hidalgo"}
_MUNI_KEYS = {norm(m): m for m in MUNI}
_NO_COMUNIDAD = {"secundaria", "centro gerontologico", "leon gto"}  # sitios que no son localidades
_PLACEHOLDERS = {"", "...", "…", "no", "nada", "na", "n a", "-", "ninguno", "ninguna", "no gracias"}
_MENORES = {"de", "del", "la", "las", "los", "el", "y", "en", "a"}


# ------------------------------------------------------------------ utilidades
def _txt(v):
    if v is None or (isinstance(v, float) and np.isnan(v)) or pd.isna(v):
        return None
    t = re.sub(r"\s+", " ", str(v)).strip()
    return t or None


def _titulo(t):
    """'SANTIAGO CAPITIRO' / 'jose agua azul' -> 'Santiago Capitiro' / 'Jose Agua Azul'; mixto se respeta."""
    if pd.isna(t) or not (t.isupper() or t.islower()):
        return t
    palabras = t.split()
    return " ".join(w.lower() if i and w.lower() in _MENORES else w.capitalize() for i, w in enumerate(palabras))


def _canon_municipio(t):
    if pd.isna(t):
        return None
    k = norm(t)
    if k in _ALIAS_MUNI:
        return _ALIAS_MUNI[k]
    if k in _MUNI_KEYS:
        return _MUNI_KEYS[k]
    cerca = get_close_matches(k, list(_MUNI_KEYS), n=1, cutoff=0.85)
    return _MUNI_KEYS[cerca[0]] if cerca else t


def _sn(serie):
    """Sí/SÍ/sí/No -> True/False; vacío -> <NA> (dtype boolean)."""
    k = serie.map(lambda v: None if pd.isna(v) else norm(v))
    return k.map({"si": True, "no": False}).astype("boolean")


def _cat(serie, orden, ordered=True):
    """Texto -> Categorical ordenada, haciendo match sin acentos/mayúsculas/espacios."""
    mapa = {norm(o): o for o in orden}
    return pd.Categorical(serie.map(lambda v: None if pd.isna(v) else mapa.get(norm(v))),
                          categories=orden, ordered=ordered)


def _bloque_multiple(df, cols):
    """En preguntas de opción múltiple un blanco = 'no marcó'. Solo se rellena con False si la persona
    contestó al menos una opción del bloque; si el bloque entero está vacío se deja <NA> (no contestó)."""
    contesto = df[cols].notna().any(axis=1)
    for c in cols:
        df.loc[contesto, c] = df.loc[contesto, c].fillna(False)


def _filas_amarillas(fuente, n):
    """Filas (índice 0..n-1) donde alguna celda de datos está resaltada en amarillo (revisión pendiente)."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        ws = load_workbook(fuente).active
    marcadas = set()
    for fila in ws.iter_rows(min_row=4, max_row=3 + n):
        for c in fila:
            if c.fill.fill_type and str(c.fill.fgColor.rgb).upper() == "FFFFFF00":
                marcadas.add(c.row - 4)
    return marcadas


# ------------------------------------------------------------------ carga principal
def cargar(fuente):
    """Lee el Excel (ruta o archivo subido) y devuelve (df_limpio, df_calidad)."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        raw = pd.read_excel(fuente, header=2, dtype=object)
    raw = raw.dropna(how="all").reset_index(drop=True)
    if raw.shape[1] != len(COLUMNAS):
        raise ValueError(f"Se esperaban {len(COLUMNAS)} columnas y el archivo trae {raw.shape[1]}. "
                         "Si cambió el formulario hay que actualizar COLUMNAS en limpieza.py.")
    raw.columns = COLUMNAS
    n = len(raw)
    d = raw.copy()
    problemas = []

    # texto básico
    for c in ["municipio", "comunidad", "capacitador", "zona", "sexo", "ocupacion", "p5_area_vulneracion",
              "p10_modalidad", "p11_comentario"]:
        d[c] = d[c].map(_txt)
    if hasattr(fuente, "seek"):
        fuente.seek(0)

    # fecha / folio
    d["fecha"] = pd.to_datetime(d["fecha"], errors="coerce")
    d["mes"] = d["fecha"].dt.to_period("M").dt.to_timestamp()
    d["folio"] = pd.to_numeric(d["folio"], errors="coerce")
    d["captura"] = np.where(d["folio"].notna(), "Con folio", "Sin folio (captura posterior)")
    d.insert(0, "id", np.arange(1, n + 1))
    problemas.append(("Encuestas sin folio", int(d["folio"].isna().sum()),
                      "Se conservan; el campo 'captura' las distingue. Además no traen P4 ni capacitador."))

    # municipio
    orig = d["municipio"].copy()
    d["municipio"] = d["municipio"].map(_canon_municipio)
    cambiados = d.loc[orig.ne(d["municipio"]) & orig.notna(), ["municipio"]].assign(orig=orig)
    ej = ", ".join(sorted({f"'{o}'→'{m}'" for o, m in zip(cambiados["orig"], cambiados["municipio"])})[:5])
    problemas.append(("Municipio corregido (mayúsculas, espacios, alias)", len(cambiados), ej))
    fuera = sorted(set(d["municipio"].dropna()) - set(MUNI))
    problemas.append(("Municipios no reconocidos (sin coordenadas)", len(fuera), ", ".join(fuera) or "—"))

    # comunidad
    d["comunidad"] = d["comunidad"].map(_titulo)
    d["clave_comunidad"] = d["comunidad"].map(lambda v: "" if pd.isna(v) else clave_comunidad(v))
    d["comunidad_valida"] = d["comunidad"].notna() & ~d["clave_comunidad"].isin(_NO_COMUNIDAD)
    problemas.append(("Comunidad vacía o que no es una localidad", int((~d["comunidad_valida"]).sum()),
                      "Se ubican a nivel municipio. Ej.: " + ", ".join(
                          sorted({str(x) for x in d.loc[~d["comunidad_valida"], "comunidad"].dropna()})) or "—"))
    var = (d[d["comunidad_valida"]].groupby(["municipio", "clave_comunidad"])["comunidad"].nunique() > 1).sum()
    problemas.append(("Comunidades escritas de varias formas (unificadas)", int(var),
                      "Ej.: 'Bodó SUR' / 'Bodo Sur'; 'La presita de la Luz' / 'presita de la luz'"))
    d["comunidad_id"] = np.where(d["comunidad_valida"], d["municipio"] + " · " + d["comunidad"].fillna(""), None)
    # nombre canónico = la variante más frecuente de cada clave
    canon = (d[d["comunidad_valida"]].groupby(["municipio", "clave_comunidad"])["comunidad"]
             .agg(lambda s: s.mode().iloc[0]))
    d["comunidad"] = [canon.get((m, k), c) for m, k, c in zip(d["municipio"], d["clave_comunidad"], d["comunidad"])]
    d["comunidad_id"] = np.where(d["comunidad_valida"], d["municipio"] + " · " + d["comunidad"].fillna(""), None)

    # perfil
    d["edad"] = d["edad"].map(_txt).replace({"30-50": "30-49"}).astype(object)
    problemas.append(("Edad '30-50' recodificada a '30-49'", int((raw["edad"] == "30-50").sum()),
                      "Se asume el mismo rango (misma captura posterior)."))
    d["edad"] = _cat(d["edad"], ORD["edad"])
    d["escolaridad"] = _cat(d["escolaridad"], ORD["escolaridad"])
    d["sexo"] = d["sexo"].astype("category")
    d["zona"] = d["zona"].astype("category")

    # categóricas ordenadas
    for c in ["p1_escucho_ddhh", "p2_conoce_institucion", "p6_sabe_donde_acudir"]:
        d[c] = _cat(d[c], ORD[c])
    d["p9_interes_capacitacion"] = d["p9_interes_capacitacion"].map(_txt)

    # Sí / No
    sn_cols = ["p4_vulnerado"] + list(P3) + ["p3_ninguno"] + list(P7)
    for c in sn_cols:
        d[c] = _sn(d[c])
    _bloque_multiple(d, list(P3) + ["p3_ninguno"])
    _bloque_multiple(d, list(P7))
    incons = d["p3_ninguno"].fillna(False) & d[list(P3)].fillna(False).any(axis=1)
    problemas.append(("'Ninguno de los anteriores'=Sí junto con otros derechos=Sí", int(incons.sum()),
                      "Contradicción en P3; se conserva sin cambios para revisión."))

    # Likert
    for c in P8:
        d[c] = _cat(d[c], ORD["likert"])
        d[c + "_n"] = d[c].cat.codes.replace(-1, np.nan) + 1

    # comentarios: quita marcadores vacíos y comillas
    def _coment(v):
        if pd.isna(v):
            return None
        v = v.strip(" \"'“”")
        return None if norm(v) in _PLACEHOLDERS else v
    d["p11_comentario"] = d["p11_comentario"].map(_coment)

    # columnas totalmente vacías
    vacias = [c for c in ["p7_otro", "p7_otro_especificar"] if d[c].isna().all() or d[c].dropna().map(
        lambda x: str(x) in ("…", "NA")).all()]
    d = d.drop(columns=vacias)
    problemas.append(("Columnas casi vacías eliminadas", len(vacias), "'Otro' y '(especificar)' de P7."))

    # celdas amarillas
    amar = _filas_amarillas(fuente, n)
    d["revisar_amarillo"] = d.index.isin(amar)
    problemas.append(("Filas con celdas resaltadas en amarillo", len(amar),
                      "Marcadas por quien capturó (falta capacitador/comunidad); columna 'revisar_amarillo'."))

    # indicadores para mapa y KPIs (booleanos)
    d["m_conoce_bien"] = d["p1_escucho_ddhh"] == "Sí, conozco bien el tema"
    d["m_nunca_escucho"] = d["p1_escucho_ddhh"] == "Nunca he escuchado hablar de ello"
    d["m_conoce_prodheg"] = d["p2_conoce_institucion"] == "Sí, conozco la PRODHEG"
    d["m_sabe_acudir"] = d["p6_sabe_donde_acudir"] == "Sí, sé a dónde ir"
    d["m_vulnerado"] = d["p4_vulnerado"]
    d["m_interes"] = d["p9_interes_capacitacion"].map(
        lambda v: None if pd.isna(v) else norm(v).startswith("si")).astype("boolean")
    d["m_percibe_discriminacion"] = (d["p8_hay_discriminacion_n"] >= 4).where(d["p8_hay_discriminacion_n"].notna())
    d["m_autoridades_respetan"] = (d["p8_autoridades_respetan_n"] >= 4).where(d["p8_autoridades_respetan_n"].notna())
    for c in [c for c in d.columns if c.startswith("m_")]:
        d[c] = d[c].astype("boolean").where(d[c].notna())
    # las comparaciones con categorías dejan False donde falta el dato: se restauran como <NA>
    for c, base in [("m_conoce_bien", "p1_escucho_ddhh"), ("m_nunca_escucho", "p1_escucho_ddhh"),
                    ("m_conoce_prodheg", "p2_conoce_institucion"), ("m_sabe_acudir", "p6_sabe_donde_acudir")]:
        d[c] = d[c].mask(d[base].isna())

    calidad = pd.DataFrame(problemas, columns=["Problema detectado", "Casos", "Tratamiento / detalle"])
    return d, calidad


def a_largo(d, bloque: dict, nombre="opcion") -> pd.DataFrame:
    """Formato largo (id, opción, marcó) para una pregunta de opción múltiple: P3 o P7. Útil para BD/BI."""
    cols = list(bloque)
    l = d[["id", "municipio", "comunidad", "zona", "sexo", "edad"] + cols].melt(
        id_vars=["id", "municipio", "comunidad", "zona", "sexo", "edad"], var_name="col", value_name="marco")
    l[nombre] = l["col"].map(bloque)
    return l.drop(columns="col").dropna(subset=["marco"])


if __name__ == "__main__":
    import sys
    ruta = sys.argv[1] if len(sys.argv) > 1 else "data/comunidades_rurales_2026.xlsx"
    df, cal = cargar(ruta)
    print(df.shape)
    print(cal.to_string(index=False))
    df.to_excel("data/comunidades_2026.xlsx", index=False)
    #a_largo(df, P3, "derecho").to_csv("data/p3_derechos_largo.csv", index=False)
    #a_largo(df, P7, "tema").to_csv("data/p7_temas_largo.csv", index=False)
    print("CSV limpios guardados en data/")