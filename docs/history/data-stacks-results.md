# Datos persistidos, stacks y otros huecos

Fecha: 2026-12-02. Investigación del árbol local sobre `4f98dad8792fb3d9049aa3617e62cdd5d85ba5e8`, con numerosos cambios previos sin confirmar, incluidos `reference/data-model.md`, código y pruebas. Los resultados corresponden a ese árbol, no al commit limpio. Se consultaron `AGENTS.md`, la matriz, el plan pendiente, el contrato actual, el inventario histórico, código y aserciones; no se consultaron productos reales ni se modificaron producción o planes. El inventario histórico contiene decisiones superadas: el plan actual centraliza suites en `product.yaml`, parte de estado nuevo y preserva instrucciones existentes. No implica migrar datos del piloto ni recuperar todas las guías de stacks.

## Datos persistidos

El contrato `reference/data-model.md` §4.10 exige estados anteriores, transformación y pruebas para una fase que cambie datos persistidos; `skills/dsdd-plan/SKILL.md` además pide una prueba con datos existentes. `tasks._paths` solo activa su comprobación cuando `changes_data` es truthy y exige valores no vacíos en `previous_states`, `transformation` y `tests`. No detecta por sí mismo cambios de datos, no exige booleano para ese indicador y no verifica que las descripciones sean completas ni que una prueba use datos previos. La comprobación de forma de `tests` requiere una secuencia; no demuestra la semántica. La revisión independiente del plan es otra capa del proceso, no evidencia de que se haya realizado o detecte siempre esos problemas. No se encontraron aserciones específicas para estos campos en `tests/`.

En el fixture de abajo se aceptó una fase sin declaración, se rechazó una declaración verdadera sin los campos, se aceptaron descripciones mínimas `x` y un test llamado `test`, y la cadena `"false"` activó el control por ser truthy. Son llamadas directas al validador, no un cierre completo de plan. La omisión real es la ausencia de detección automática y de validación semántica demostrada; antes de exigir detección automática o una estructura más estricta hay que decidir si el contrato pretende enforcement determinista, qué señales y falsos positivos son aceptables y qué constituye evidencia suficiente de datos existentes. No se acredita compatibilidad real de migraciones ni ejecución con datos preexistentes.

`tasks._migrations` comprueba durante integración números duplicados por directorio en archivos `.sql` o `.py` con prefijo numérico bajo `migrations` o `versions`; no comprueba contenido, orden de aplicación ni compatibilidad. El fixture confirmó el rechazo de `001_a.sql` y `1_b.sql` en el mismo directorio y la aceptación del commit anterior. Es una comprobación acotada, no un sistema general de migraciones.

## Stacks e inventario

`onboarding._stack` ofrece pistas heurísticas para Next.js, Node, FastAPI, Python, Go, Rust, Java, Compose y `unspecified`, con precedencia y búsquedas concretas en archivos locales; no es una identificación exhaustiva. `inventory.inspect` solo selecciona extractores para `fastapi`, `nextjs` y `compose`, independientemente de los comandos de suite declarados. Los resultados son `inferred`; FastAPI busca decoradores sintácticos, Next.js ciertas rutas `app`, y Compose nombres de servicios. El fallback devuelve rutas y `entry_points_supported: false`; en el flujo de borrador, `specs.py` solicita análisis de repo para el stack no soportado cuando corresponde. No equivale a descubrir automáticamente todos sus puntos de entrada. La selección de suites y ejecución genérica configurada no demuestran soporte semántico de cada stack.

El fixture confirmó que FastAPI lee la ruta `/old` del commit fijado aunque el archivo local contenga `/new`, y que `python` devuelve rutas en fallback sin extractor. No se ejecutaron Next.js, Compose, runners, JUnit por stack ni el recorrido completo de drafting. La ausencia de adaptadores para otros stacks es cobertura parcial y una decisión de alcance pendiente, no evidencia de que deban implementarse todos los de Origen. Solo hace falta elegir stacks y fixtures concretos cuando exista una necesidad; comprobar sus resultados y conversión JUnit antes de afirmar soporte.

## Otros puntos de la matriz

- Catálogo: las aserciones de `tests/test_catalog.py` comprueban movimiento de un requisito con su caso y su padre, conservación de otro requisito, reserva de ambos IDs al retirar y rechazo de IDs duplicados. Son pruebas unitarias identificadas, no ejecutadas aquí ni cobertura de todas las variantes históricas o enlaces.
- Findings archivados: `proposals.findings` consulta HEAD, ref de task y refs archivadas, y deduplica por ID sobrescribiendo en el orden de lectura; `tasks` crea una ref archivada al registrar. No se encontró una prueba específica que demuestre el recorrido completo, conservación de origen y comportamiento con versiones divergentes del mismo ID. No se afirma que esté cubierto.
- Retiradas: cuestionarios, HTML, sprints y migración del formato anterior aparecen como sustituidos o retirados en el inventario y plan. La comparación histórica por sí sola no convierte su ausencia en defecto. Hooks y decisiones nuevas sobre findings permanecen pendientes según la matriz y `follow-up-plan.md`; no se probaron aquí.

## Ejecución aislada

Primero `PYTHONPATH=src python -` falló porque no hay `python` en PATH; `PYTHONPATH=src python3 -` falló por falta de PyYAML en el intérprete del sistema. Se usó el entorno existente `.venv`; no se instaló nada. La siguiente prueba directa creó y eliminó un Git temporal, sin tocar productos:

```sh
PYTHONPATH=src .venv/bin/python - <<'PY'
import subprocess, tempfile
from pathlib import Path
from types import SimpleNamespace
from dsdd.tasks import _paths, _migrations
from dsdd.inventory import inspect
from dsdd.errors import Invalid, Blocked
base = {'id':'P1', 'goal':'Change', 'paths':['a.py'], 'tests':['test']}
for label, extra in [('undeclared', {}), ('missing', {'changes_data':True}),
                     ('truthy', {'changes_data':True, 'previous_states':'x', 'transformation':'x'}),
                     ('false-string', {'changes_data':'false'})]:
    try:
        _paths({'phases':[{**base, **extra}]})
        print('plan', label, 'accepted')
    except Invalid as e:
        print('plan', label, 'rejected:', e)
with tempfile.TemporaryDirectory() as d:
    p = Path(d)
    def git(*args):
        return subprocess.check_output(['git', '-C', str(p), *args], stderr=subprocess.DEVNULL, text=True).strip()
    git('init'); git('config', 'user.email', 'fixture@example.invalid'); git('config', 'user.name', 'Fixture')
    (p/'api.py').write_text('@app.get("/old")\ndef handler(): pass\n')
    (p/'migrations').mkdir(); (p/'migrations/001_a.sql').write_text('select 1;')
    git('add', '.'); git('commit', '-m', 'fixture'); sha = git('rev-parse', 'HEAD')
    (p/'api.py').write_text('@app.get("/new")\ndef handler(): pass\n')
    repo = SimpleNamespace(path=p, stack='fastapi')
    product = SimpleNamespace(resolve_repo=lambda name: repo)
    print('pinned routes', [x['id'] for x in inspect(product, {'api':sha})['entries']])
    repo.stack = 'python'; result = inspect(product, {'api':sha})
    print('fallback', result['repositories']['api']['entry_points_supported'], result['repositories']['api']['paths'])
    (p/'migrations/1_b.sql').write_text('select 2;')
    git('add', '.'); git('commit', '-m', 'duplicate'); sha2 = git('rev-parse', 'HEAD')
    _migrations(p, sha); print('migrations old accepted')
    try: _migrations(p, sha2)
    except Blocked as e: print('migrations duplicate rejected:', e)
PY
```

Salida relevante: `undeclared accepted`; `missing rejected`; `truthy accepted`; `false-string rejected`; `pinned routes ['api:GET /old @api.py']`; `fallback False ['api.py', 'migrations/001_a.sql']`; `migrations old accepted`; `migrations duplicate rejected`. El comando terminó con código 0. No se ejecutó la batería general ni se repitieron evidencias registradas en otros informes; los resultados no acreditan integración, publicación, revisión semántica ni comportamiento de productos reales.
