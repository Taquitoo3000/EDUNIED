"""Geografía: centroides de los 46 municipios de Guanajuato + geocodificación de comunidades.

- Nivel municipio: coordenadas aproximadas de la cabecera municipal (suficiente para mapa de burbujas).
- Nivel comunidad: se geocodifica con Nominatim (OpenStreetMap) y se guarda en data/coordenadas_comunidades.csv.
  Ese CSV se puede corregir a mano (nivel = "manual") y el app lo respeta.
"""
import math
import re
import time
import unicodedata
from pathlib import Path

import pandas as pd

# (lat, lon) aproximadas de la cabecera municipal
MUNI = {
    "Abasolo": (20.4486, -101.5322), "Acámbaro": (20.0300, -100.7230),
    "Apaseo el Alto": (20.4531, -100.6197), "Apaseo el Grande": (20.5450, -100.6870),
    "Atarjea": (21.2700, -99.7500), "Celaya": (20.5230, -100.8157),
    "Comonfort": (20.7220, -100.7640), "Coroneo": (20.2060, -100.3320),
    "Cortazar": (20.4830, -100.9650), "Cuerámaro": (20.6230, -101.6760),
    "Doctor Mora": (21.1450, -100.3170), "Dolores Hidalgo": (21.1560, -100.9310),
    "Guanajuato": (21.0190, -101.2570), "Huanímaro": (20.3600, -101.5000),
    "Irapuato": (20.6770, -101.3540), "Jaral del Progreso": (20.3680, -101.0610),
    "Jerécuaro": (20.1530, -100.5100), "León": (21.1220, -101.6820),
    "Manuel Doblado": (20.7300, -101.9500), "Moroleón": (20.1280, -101.1890),
    "Ocampo": (21.6470, -101.4780), "Pénjamo": (20.4290, -101.7240),
    "Pueblo Nuevo": (20.5380, -101.3000), "Purísima del Rincón": (21.0350, -101.8720),
    "Romita": (20.8700, -101.5190), "Salamanca": (20.5700, -101.1950),
    "Salvatierra": (20.2130, -100.8780), "San Diego de la Unión": (21.4600, -100.8750),
    "San Felipe": (21.4800, -101.2170), "San Francisco del Rincón": (21.0190, -101.8570),
    "San José Iturbide": (21.0000, -100.3800), "San Luis de la Paz": (21.3000, -100.5200),
    "San Miguel de Allende": (20.9140, -100.7440), "Santa Catarina": (21.1300, -100.0670),
    "Santa Cruz de Juventino Rosas": (20.6420, -100.9930), "Santiago Maravatío": (20.1500, -100.9500),
    "Silao de la Victoria": (20.9430, -101.4280), "Tarandacuao": (20.0100, -100.5170),
    "Tarimoro": (20.2900, -100.7580), "Tierra Blanca": (21.1030, -100.1730),
    "Uriangato": (20.1400, -101.1750), "Valle de Santiago": (20.3930, -101.1930),
    "Victoria": (21.2150, -100.2200), "Villagrán": (20.5200, -100.9970),
    "Xichú": (21.3000, -100.0670), "Yuriria": (20.2100, -101.1300),
}

CENTRO_GTO = {"lat": 20.85, "lon": -101.0}
RADIO_MAX_KM = 45  # un resultado más lejos que esto de su cabecera municipal se descarta
CACHE_COLS = ["municipio", "clave_comunidad", "comunidad", "lat", "lon", "nivel", "detalle"]


def norm(s) -> str:
    """minúsculas, sin acentos ni signos: 'Bodó SUR' -> 'bodo sur'."""
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", s)).strip()


def clave_comunidad(s) -> str:
    """Clave para unificar variantes: sin acentos/mayúsculas y sin artículo inicial."""
    return re.sub(r"^(la|el|los|las) ", "", norm(s))


def haversine_km(lat1, lon1, lat2, lon2) -> float:
    p = math.pi / 180
    a = (math.sin((lat2 - lat1) * p / 2) ** 2
         + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lon2 - lon1) * p / 2) ** 2)
    return 12742 * math.asin(math.sqrt(a))


# ---------------------------------------------------------------- caché / geocodificación
def cargar_cache(path) -> pd.DataFrame:
    path = Path(path)
    if path.exists():
        return pd.read_csv(path, dtype={"clave_comunidad": str})
    return pd.DataFrame(columns=CACHE_COLS)


def _buscar(sesion, comunidad, municipio):
    """Devuelve (lat, lon, detalle) o None. Lanza excepción solo por errores de red."""
    centro = MUNI.get(municipio)
    consultas = [f"{comunidad}, {municipio}, Guanajuato, México", f"{comunidad}, Guanajuato, México"]
    for q in consultas:
        r = sesion.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": q, "format": "jsonv2", "limit": 5, "countrycodes": "mx"},
            timeout=20,
        )
        r.raise_for_status()
        for hit in r.json():
            lat, lon = float(hit["lat"]), float(hit["lon"])
            if centro is None or haversine_km(lat, lon, *centro) <= RADIO_MAX_KM:
                return lat, lon, hit.get("display_name", "")
        time.sleep(1.1)
    return None


def geocodificar(df, cache_path, progreso=None, reintentar=False, sesion=None, pausa=1.1):
    """Geocodifica comunidades únicas (municipio + comunidad) que aún no estén en el caché.

    Respeta el límite de Nominatim (1 petición/seg). Guarda el avance en cada paso.
    Devuelve (nuevas_encontradas, no_encontradas, errores_de_red).
    """
    import requests

    cache = cargar_cache(cache_path)
    if reintentar:
        cache = cache[cache["nivel"] != "no_encontrada"]
    hechos = set(zip(cache["municipio"], cache["clave_comunidad"]))
    pares = (df.loc[df["comunidad_valida"], ["municipio", "comunidad", "clave_comunidad"]]
             .drop_duplicates(["municipio", "clave_comunidad"]).reset_index(drop=True))
    pendientes = pares[[(m, c) not in hechos for m, c in zip(pares["municipio"], pares["clave_comunidad"])]]

    s = sesion or requests.Session()
    s.headers["User-Agent"] = "analisis-comunidades-rurales/1.0 (proyecto de analisis de encuestas)"
    ok = nf = err = 0
    filas = cache.to_dict("records")
    for i, r in enumerate(pendientes.itertuples(index=False), 1):
        try:
            hit = _buscar(s, r.comunidad, r.municipio)
        except Exception:
            err += 1
            hit = "error"
        if hit == "error":
            pass  # no se guarda: se reintentará en la próxima corrida
        elif hit:
            ok += 1
            filas.append(dict(municipio=r.municipio, clave_comunidad=r.clave_comunidad, comunidad=r.comunidad,
                              lat=hit[0], lon=hit[1], nivel="comunidad", detalle=hit[2]))
        else:
            nf += 1
            filas.append(dict(municipio=r.municipio, clave_comunidad=r.clave_comunidad, comunidad=r.comunidad,
                              lat=None, lon=None, nivel="no_encontrada", detalle=""))
        pd.DataFrame(filas, columns=CACHE_COLS).to_csv(cache_path, index=False)
        if progreso:
            progreso(i, len(pendientes), r.comunidad)
        time.sleep(pausa)
    return ok, nf, err


def asignar(df, cache) -> pd.DataFrame:
    """Agrega lat/lon/nivel_geo a cada encuesta: coordenada de comunidad si existe; si no, la del municipio."""
    out = df.copy()
    c = cache[cache["nivel"].isin(["comunidad", "manual"])][["municipio", "clave_comunidad", "lat", "lon"]]
    c = c.rename(columns={"lat": "lat_com", "lon": "lon_com"}).drop_duplicates(["municipio", "clave_comunidad"])
    out = out.merge(c, on=["municipio", "clave_comunidad"], how="left")
    out["lat_muni"] = out["municipio"].map(lambda m: MUNI.get(m, (None, None))[0])
    out["lon_muni"] = out["municipio"].map(lambda m: MUNI.get(m, (None, None))[1])
    tiene = out["lat_com"].notna()
    out["lat"] = out["lat_com"].where(tiene, out["lat_muni"])
    out["lon"] = out["lon_com"].where(tiene, out["lon_muni"])
    out["nivel_geo"] = tiene.map({True: "comunidad", False: "municipio (aprox.)"})
    return out.drop(columns=["lat_com", "lon_com"])