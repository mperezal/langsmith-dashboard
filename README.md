# Dashboard de LangSmith para las automatizaciones

Script que crea el dashboard **«Automatizaciones»** en LangSmith vía API
(`/api/v1/charts/section` + `/api/v1/charts/create`), sin tocar la UI.

## Dónde se ve

1. Entra en <https://smith.langchain.com> (o <https://eu.smith.langchain.com> si tu
   cuenta es EU).
2. Barra lateral → **Monitoring** (en workspaces nuevos puede aparecer como
   *Monitor*).
3. Elige el dashboard **«Automatizaciones»** en el selector.

Además, cada proyecto conserva su **dashboard prebuilt** (botón *Dashboard* en la
esquina superior derecha del proyecto de tracing). Ese es el que hoy tiene datos
reales; ver «Estado actual».

## Estado actual

Hecho y verificado contra la cuenta (`api.smith.langchain.com`, plan
`free_10_2026`, workspace `Workspace 1`):

- [x] `LANGSMITH_API_KEY` guardada solo en `nas/.env` (nunca en docs ni scripts).
- [x] Trazas activadas en una ejecución real: `python -m modelos_opencode
      --dry-run --sin-email` → proyecto `modelos-opencode`
      (`504d1ed6-8a00-4ad5-b4db-2786201c9ecd`), 13 runs.
- [x] Dashboard **«Automatizaciones»** creado
      (`fda33dee-c904-478e-a7f2-c85f5bcc5346`) con las 10 gráficas de abajo.
- [ ] **Datos en las gráficas custom**: el endpoint de lectura de gráficas
      custom (`POST /api/v1/charts/{id}`) devuelve `data: []` en este workspace,
      con cualquier rango, cualquier stride y también sin filtro de proyecto.
      El dashboard **prebuilt** del mismo proyecto, con el mismo rango, sí
      devuelve cifras (`Trace Count = 1`, `Total Cost = 0.000688` USD).

Diagnóstico: la cuenta es nueva (workspace creado el 2026-11-10 04:39) y está en
el plan free. Las series se guardan en formato V2 (`metric_definition` +
`filter_definition`), que es lo único que acepta `POST /api/v1/charts/create`
(las V1, `metric` + `filters`, se rechazan con «V1 chart series cannot be saved»).
El cálculo de esas series no está sirviendo datos en esta cuenta, aunque el
dashboard esté listado (`dashboards_count: 1`).

Consecuencia práctica: hoy la visualización fiable es el **dashboard prebuilt**
por proyecto. El custom queda creado y listo; si LangSmith devuelve datos ahí,
aparecerá solo. Si sigue vacío, se borra con
`DELETE /api/v1/charts/section/fda33dee-c904-478e-a7f2-c85f5bcc5346`.

## 1. Activar trazas (una vez)

La clave **ya está** en `/workspace/nas/.env` (`LANGSMITH_API_KEY`, solo ahí).
Cada automatización necesita **su propio** `LANGSMITH_PROJECT`; si no, todas caen
en `default` y no se pueden separar:

```bash
# en /workspace/nas/.env o en el .env de cada proyecto
LANGSMITH_TRACING=true;
LANGSMITH_PROJECT=modelos-opencode;   # modelos-opencode-langgraph
# LANGSMITH_PROJECT=ofertas-ia;       # ofertas-ia-langgraph
# LANGSMITH_PROJECT=gcr-pipeline;     # GCR/training-pipeline-langchain
```

Para una ejecución suelta sin tocar ficheros:

```bash
LANGSMITH_TRACING=true LANGSMITH_PROJECT=ofertas-ia python -m ofertas_ia;
```

No hay que tocar código: LangChain y LangGraph se auto-instrumentan cuando
`LANGSMITH_TRACING=true`. Cada nodo del grafo sale como span. Ojo: eso significa
que si `LANGSMITH_TRACING=true` está en `nas/.env`, **todo** lo que cargue ese
fichero (tutamcp, otros scripts) manda trazas a `default`. Por eso la clave está
en `nas/.env` pero el `TRACING` se activa por proyecto.

## 2. Crear el dashboard

```bash
cd /workspace/langsmith-dashboard;

# a) ¿qué proyectos existen ya en LangSmith?
/workspace/.python/versions/cpython-3.11.17-linux-x86_64-gnu/bin/python3.11 crear_dashboard.py --check;

# b) ensayo: enseña las gráficas sin escribir nada
/workspace/.python/versions/cpython-3.11.17-linux-x86_64-gnu/bin/python3.11 crear_dashboard.py --dry-run;

# c) crear de verdad
/workspace/.python/versions/cpython-3.11.17-linux-x86_64-gnu/bin/python3.11 crear_dashboard.py;
```

Opciones:

| Flag | Para qué |
|---|---|
| `--proyectos a,b` | Limita el dashboard a esos proyectos de trazado |
| `--seccion "Nombre"` | Otro título de dashboard |
| `--check` | Solo lista proyectos (útil para depurar trazas que no llegan) |
| `--dry-run` | No escribe nada |
| `--recrear` | Borra y recrea las gráficas existentes (para añadir automatizaciones nuevas a las comparativas) |

Es idempotente: reutiliza la sección si ya existe y se salta las gráficas cuyo
título ya está puesto. Cuando entre una automatización nueva, `--recrear` refresca
las cuatro gráficas comparativas con una serie por proyecto.

## 3. Qué contiene

Las series se envían en formato **V2** (`metric_definition` +
`filter_definition`). La API rechaza el V1 (`metric` + `filters`) con «V1 chart
series cannot be saved. Use V2 chart definitions instead».

| Gráfica | Tipo | Métrica (V2) |
|---|---|---|
| Ejecuciones (rango) | KPI | `count` |
| Ejecuciones por día | línea | `count` |
| Tasa de error | línea | `ratio(count error = true / count)` |
| Latencia (p50 / p99) | línea | `percentile(latency_seconds, 0.5 / 0.99)` |
| Coste | línea | `sum(total_cost)` |
| Tokens | línea | `sum(total_tokens)` |
| Ejecuciones por automatización | barras | `count`, una serie por proyecto |
| Errores por automatización | barras | `ratio` de error, una serie por proyecto |
| Coste por automatización | barras | `sum(total_cost)`, una serie por proyecto |
| Latencia p99 por automatización | barras | `percentile(latency_seconds, 0.99)`, una serie por proyecto |

Cada gráfica filtra por las sesiones (proyectos) elegidas, así que el dashboard
agrega todas las automatizaciones y luego las compara entre sí.

## Limitaciones que conviene saber

- **Gráficas ≠ negocio.** LangSmith solo puede partir por lo que le mandes: si
  quieres agrupar por cliente, entorno o tipo de tarea, añade `metadata` al run
  raíz *y* a las llamadas LLM (no se hereda de padre a hijo):

  ```python
  grafo.invoke({"fecha": ...}, config={"metadata": {"env": "prod", "cliente": "acme"}})
  ```

- **Sin ejecuciones no hay línea.** Un dashboard creado antes de la primera traza
  sale vacío hasta que la automatización corra.
- **Alertas** (webhook/Slack/PagerDuty) se configuran aparte, en Monitoring →
  Alerts, con umbral sobre `error_rate` o `total_cost`.
- **Insights** (clustering automático de fallos) requiere plan Plus/Enterprise.

## Referencias

- Dashboards: <https://docs.langchain.com/langsmith/dashboards>
- Insights: <https://docs.langchain.com/langsmith/insights>
- OpenAPI de la cuenta: <https://api.smith.langchain.com/openapi.json>
