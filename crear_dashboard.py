#!/usr/bin/env python3
"""Crea el dashboard de LangSmith para las automatizaciones LangChain/LangGraph.

Solo usa la librería estándar: no necesita el SDK ni `httpx`.

    python3 crear_dashboard.py --check      # ¿qué proyectos existen y hay trazas?
    python3 crear_dashboard.py --dry-run    # enseña los payloads sin crear nada
    python3 crear_dashboard.py              # crea sección + gráficas
    python3 crear_dashboard.py --proyectos modelos-opencode,ofertas-ia

La clave se lee de LANGSMITH_API_KEY o, si no está, de `/workspace/nas/.env`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

SECCION = "Automatizaciones"
DESCRIPCION = "Salud, coste y fiabilidad de las automatizaciones LangChain/LangGraph."
FICHEROS_ENV = (
    Path("/workspace/nas/.env"),
    Path("/workspace/.env"),
    Path(__file__).resolve().parent / ".env",
)


# --------------------------------------------------------------------------- #
# entorno
# --------------------------------------------------------------------------- #
def _leer_env(ruta: Path) -> dict[str, str]:
    datos: dict[str, str] = {}
    if not ruta.exists():
        return datos
    for linea in ruta.read_text(encoding="utf-8", errors="ignore").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, valor = linea.split("=", 1)
        datos[clave.strip()] = valor.strip().strip("'\"")
    return datos


def cargar_entorno() -> tuple[str, str]:
    clave = os.environ.get("LANGSMITH_API_KEY", "").strip()
    endpoint = os.environ.get("LANGSMITH_ENDPOINT", "").strip()
    for ruta in FICHEROS_ENV:
        datos = _leer_env(ruta)
        clave = clave or datos.get("LANGSMITH_API_KEY", "").strip()
        endpoint = endpoint or datos.get("LANGSMITH_ENDPOINT", "").strip()
    endpoint = endpoint or "https://api.smith.langchain.com"
    if endpoint.rstrip("/").endswith("eu.api.smith.langchain.com"):
        endpoint = "https://eu.api.smith.langchain.com"
    if not clave:
        sys.exit(
            "Falta LANGSMITH_API_KEY.\n"
            "Añádela a /workspace/nas/.env (una línea: LANGSMITH_API_KEY=lsv2_...)\n"
            "o pásala por entorno: LANGSMITH_API_KEY=lsv2_... python3 crear_dashboard.py"
        )
    return clave, endpoint.rstrip("/")


# --------------------------------------------------------------------------- #
# API
# --------------------------------------------------------------------------- #
class Api:
    def __init__(self, clave: str, endpoint: str) -> None:
        self.clave = clave
        self.endpoint = endpoint

    def llamar(self, metodo: str, ruta: str, cuerpo: dict | None = None,
               params: dict | None = None):
        url = f"{self.endpoint}{ruta}"
        if params:
            limpio = {k: v for k, v in params.items() if v is not None}
            url = f"{url}?{urllib.parse.urlencode(limpio, doseq=True)}"
        datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
        peticion = urllib.request.Request(url, data=datos, method=metodo)
        peticion.add_header("x-api-key", self.clave)
        peticion.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(peticion, timeout=60) as respuesta:
                texto = respuesta.read().decode() or "null"
                return json.loads(texto)
        except urllib.error.HTTPError as error:
            detalle = error.read().decode()[:600]
            sys.exit(f"[{metodo} {ruta}] HTTP {error.code}: {detalle}")
        except urllib.error.URLError as error:
            sys.exit(f"[{metodo} {ruta}] no se pudo conectar: {error.reason}")


def listar_proyectos(api: Api) -> list[dict]:
    proyectos = api.llamar("GET", "/api/v1/sessions", params={"limit": 100})
    if isinstance(proyectos, dict):
        proyectos = proyectos.get("sessions", [])
    return [p for p in proyectos if not p.get("reference_dataset_id")]


def resolver_proyectos(api: Api, nombres: list[str] | None) -> list[dict]:
    todos = listar_proyectos(api)
    if not nombres:
        return todos
    por_nombre = {p["name"]: p for p in todos}
    elegidos, faltan = [], []
    for nombre in nombres:
        if nombre in por_nombre:
            elegidos.append(por_nombre[nombre])
        else:
            faltan.append(nombre)
    if faltan:
        print(f"  ! sin trazas todavía (no existe el proyecto): {', '.join(faltan)}")
    return elegidos


# --------------------------------------------------------------------------- #
# definición del dashboard
# --------------------------------------------------------------------------- #
def serie(nombre: str, definicion: dict, sesiones: list[str]) -> dict:
    """Serie en formato V2 (metric_definition + filter_definition).

    La API rechaza las series V1 (`metric` + `filters`) con
    «V1 chart series cannot be saved. Use V2 chart definitions instead».
    """
    return {
        "name": nombre,
        "metric_definition": definicion,
        "filter_definition": {"source_type": "tracing_project", "project_ids": sesiones},
    }


CUENTA = {"type": "count"}
ERRORES = {"type": "ratio",
           "numerator": {"type": "count", "filter": "error = true"},
           "denominator": {"type": "count"}}
COSTE = {"type": "sum", "field": "total_cost"}
TOKENS = {"type": "sum", "field": "total_tokens"}


def percentil(p: float) -> dict:
    return {"type": "percentile", "field": "latency_seconds", "params": {"p": p}}


def construir_graficas(proyectos: list[dict]) -> list[dict]:
    ids = [p["id"] for p in proyectos]
    graficas = [
        {"chart_type": "kpi", "title": "Ejecuciones (rango)",
         "description": "Runs raíz en el rango de fechas del dashboard.",
         "series": [serie("ejecuciones", CUENTA, ids)]},
        {"chart_type": "line", "title": "Ejecuciones por día",
         "description": "Volumen de ejecuciones; los huecos son días sin actividad.",
         "series": [serie("ejecuciones", CUENTA, ids)]},
        {"chart_type": "line", "title": "Tasa de error",
         "description": "Runs con error sobre el total.",
         "series": [serie("errores", ERRORES, ids)]},
        {"chart_type": "line", "title": "Latencia (p50 / p99)",
         "description": "Mediana y cola de la duración de cada ejecución.",
         "series": [serie("p50", percentil(0.5), ids), serie("p99", percentil(0.99), ids)]},
        {"chart_type": "line", "title": "Coste",
         "description": "Coste acumulado según el price map de LangSmith.",
         "series": [serie("coste", COSTE, ids)]},
        {"chart_type": "line", "title": "Tokens",
         "description": "Tokens totales consumidos.",
         "series": [serie("tokens", TOKENS, ids)]},
    ]
    for definicion, titulo, desc in (
        (CUENTA, "Ejecuciones por automatización", "Comparativa de volumen."),
        (ERRORES, "Errores por automatización", "Qué automatización falla más."),
        (COSTE, "Coste por automatización", "Qué automatización cuesta más."),
        (percentil(0.99), "Latencia p99 por automatización", "Cola de latencia por automatización."),
    ):
        graficas.append({
            "chart_type": "bar",
            "title": titulo,
            "description": desc,
            "series": [serie(p["name"], definicion, [p["id"]]) for p in proyectos],
        })
    return graficas


# --------------------------------------------------------------------------- #
# creación
# --------------------------------------------------------------------------- #
def asegurar_seccion(api: Api, titulo: str, seco: bool) -> dict:
    existentes = api.llamar("GET", "/api/v1/charts/section",
                            params={"title_contains": titulo, "limit": 100})
    for seccion in existentes or []:
        if seccion.get("title") == titulo:
            print(f"  = sección existente reutilizada: {seccion['id']}")
            return seccion
    if seco:
        print(f"  + sección a crear: {titulo}")
        return {"id": "<nueva>", "title": titulo, "charts": []}
    cuerpo = {"title": titulo, "description": DESCRIPCION, "index": 0}
    seccion = api.llamar("POST", "/api/v1/charts/section", cuerpo)
    print(f"  + sección creada: {seccion['id']}")
    return seccion


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--proyectos", help="nombres de proyecto separados por coma")
    parser.add_argument("--seccion", default=SECCION, help="título del dashboard")
    parser.add_argument("--check", action="store_true", help="solo listar proyectos")
    parser.add_argument("--dry-run", action="store_true", help="no escribir nada")
    parser.add_argument("--recrear", action="store_true",
                        help="borra y recrea las gráficas ya existentes (para añadir "
                             "automatizaciones nuevas a las comparativas)")
    args = parser.parse_args()

    clave, endpoint = cargar_entorno()
    api = Api(clave, endpoint)

    nombres = [n.strip() for n in args.proyectos.split(",")] if args.proyectos else None
    print(f"Endpoint: {endpoint}")
    print("Proyectos de trazado:")
    proyectos = resolver_proyectos(api, nombres)
    for proyecto in proyectos:
        print(f"  - {proyecto['name']}  ({proyecto['id']})")
    if not proyectos:
        print("No hay proyectos de trazado todavía: activa LANGSMITH_TRACING y ejecuta "
              "alguna automatización antes de crear el dashboard.")
        return 1
    if args.check:
        return 0

    print(f"Dashboard «{args.seccion}»:")
    seccion = asegurar_seccion(api, args.seccion, args.dry_run)
    por_titulo = {c.get("title"): c.get("id") for c in (seccion.get("charts") or [])}

    creadas = 0
    for indice, grafica in enumerate(construir_graficas(proyectos)):
        existente = por_titulo.get(grafica["title"])
        if existente and not args.recrear:
            print(f"  = ya existe: {grafica['title']}")
            continue
        if existente and args.recrear:
            if not args.dry_run:
                api.llamar("DELETE", f"/api/v1/charts/{existente}")
            print(f"  ~ recreando: {grafica['title']}")
        cuerpo = dict(grafica, index=indice, section_id=seccion["id"])
        if args.dry_run:
            print(f"  + {grafica['chart_type']:5s} {grafica['title']}")
            continue
        api.llamar("POST", "/api/v1/charts/create", cuerpo)
        print(f"  + {grafica['chart_type']:5s} {grafica['title']}")
        creadas += 1

    ui = "https://smith.langchain.com"
    print(f"\nGráficas creadas: {creadas}")
    print(f"Sección: {seccion['id']}")
    print(f"Ver en: {ui} → barra lateral **Monitoring** → «{args.seccion}»")
    return 0


if __name__ == "__main__":
    sys.exit(main())
