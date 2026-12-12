# Auditoría: findings, planes y dependencias

Fecha: 2026-12-02. Alcance: `follow-up-plan.md` §2. Se han leído también `AGENTS.md`, `remaining-work-plan.md`, `coverage-matrix.md`, `reference/data-model.md`, las aserciones y el código relevantes. No se han consultado productos reales ni modificado código de producción o planes. El resultado depende del checkout local, no solo del commit.

## Árbol y procedimiento

`git rev-parse HEAD`: `4f98dad8792fb3d9049aa3617e62cdd5d85ba5e8`. Al inicio había cambios sin confirmar en README, documentación, modelo, skills, gran parte de `src/dsdd` y tests; `docs/origen-migration.md` estaba eliminado. Había además archivos no rastreados, incluidos los planes de auditoría, fixtures, tests y `uv.lock`. En particular, `tasks.py`, `proposals.py`, `test_workflow.py` y el modelo ya estaban modificados; `test_task_model.py` y los documentos de seguimiento no estaban rastreados. Se preservaron esos cambios. Las pruebas de flujo crean repositorios Git y estado mediante `TemporaryDirectory`; no usan productos reales. Los resultados siguientes no son evidencia del commit limpio.

Intentos de ejecución: `PYTHONPATH=src python -m unittest ...` falló porque no existe `python` en PATH; `PYTHONPATH=src:tests python3 -m unittest ...` no importó PyYAML y no ejecutó escenarios. `uv run --offline` inicialmente no pudo escribir su caché habitual; con `UV_CACHE_DIR=/private/tmp/dsdd-audit-uv` pudo cargar PyYAML 6.0.3 sin red.

## Contraste de decisiones y comportamiento

La decisión posterior de §2 prevalece para la auditoría frente a las formulaciones anteriores de conservar avances en `remaining-work-plan.md` §3: si cambia la proposal y afecta a una task aún no implementada, se vuelve a planificar y reinicia desde base válida, descartando sus avances de código; una task implementada se conserva. Una dependencia necesaria pendiente obliga a esperar; si ya está implementada debe formar parte de la base válida. Las no afectadas continúan. Finding y decisión deben entrar explícitamente en la solicitud de planificación con sus referencias y revisión; review debe identificar las tasks afectadas y el motivo, incluidas dependientes cuando corresponda. Aún queda por concretar cómo validar la base y detectar omisiones de alcance.

Por inspección, `tasks.plan` construye la solicitud del planificador con proposal, revisión, base, definición, cases, contratos y ruta, sin finding ni decisión explícitos; el verificador recibe el mismo snapshot y el plan. La skill indica leer decisiones locales, pero eso no demuestra que una sesión nueva reciba las referencias exigidas. `proposals` pasa findings al agente de review y valida decisiones, pero no se observa una identificación obligatoria de tasks afectadas y motivos en la revisión. Son límites de la interfaz inspeccionada, no una prueba exhaustiva de todos los caminos.

El código de planificación incluye dependencias implementadas y aplicables por merge y conserva el checkout anterior; no se observa el reinicio desde base limpia exigido por §2. La prueba `test_review_incorporates_new_dependency_and_preserves_task_work` ejercita expresamente la regla anterior: T02 tiene una fase de código terminada, registra un finding, review añade T03 como dependencia, y tras implementar T03 y replanificar T02 exige que `progress.py` permanezca junto a `fix.py`, mientras T01 conserva su commit. Esa aserción contrasta directamente con el reinicio ahora acordado para T02 afectada; no demuestra que se haya probado una base limpia ni que el planificador recibiera la decisión. No se infiere que todo cambio de proposal afecte a todas las tasks.

La implementación inspeccionada registra las dependencias con commit implementado y commit probado, exige procedencia y bloquea si falta una dependencia implementada aplicable. La aprobación de integración se trata por task y commits; la prueba de flujo seleccionada comprueba orden y rechazo de historial de otra task sin aprobar. Esto no sustituye los casos pendientes de procedencia, commits distintos y cambios de origen/destino documentados en la matriz.

## Reproducciones y aserciones

Comando ejecutado (abreviado aquí solo mediante saltos de línea):

```sh
UV_CACHE_DIR=/private/tmp/dsdd-audit-uv PYTHONPATH=src:tests uv run --offline python -m unittest -v \
  test_workflow.WorkflowTests.test_existing_partial_catalog_and_finding_review \
  test_workflow.WorkflowTests.test_dependency_can_develop_before_ordered_integration \
  test_workflow.WorkflowTests.test_review_incorporates_new_dependency_and_preserves_task_work \
  test_workflow.WorkflowTests.test_contract_review_keeps_implemented_tasks_and_requires_adaptation \
  test_workflow.WorkflowTests.test_delivery_rejects_a_task_without_its_own_integration_approval \
  test_task_model
```

- `test_existing_partial_catalog_and_finding_review`: pasó. Un finding bloqueante en T01/server produce blockers en esa task y no en T01/client; review registra una decisión y cambia la revisión; el bloqueo desaparece y el finding sigue visible. No compara los bytes de la proposal congelada inmediatamente antes y después de registrar el finding ni prueba la actualización del plan.
- `test_dependency_can_develop_before_ordered_integration`: pasó. Bloquea planificar T02 antes de T01, permite implementarla después de implementar T01 sin integrarla, rechaza incluir historia no aprobada de T02 en T01, exige integrar T01 con aprobación propia antes de T02 y luego entrega. La prueba no acredita todas las variantes de procedencia.
- `test_review_incorporates_new_dependency_and_preserves_task_work`: pasó y reprodujo la conservación de `progress.py` descrita arriba. La misma prueba comprueba que T01 conserva su commit y T02 incorpora `fix.py`. No compara una base limpia ni verifica descarte de avances, ni ensaya la rama sin cambio de proposal.
- `test_contract_review_keeps_implemented_tasks_and_requires_adaptation`: pasó. Para server y client se conserva el commit de T01 implementada; review añade T03 que la aborda, se bloquea delivery anticipada y se exigen integraciones ordenadas antes de la vista previa. Es un contrato y una suite sintéticos; no cubre toda la evidencia de participantes en todas las variantes.
- `test_delivery_rejects_a_task_without_its_own_integration_approval`: pasó. Una integración Git directa de T02 no sustituye su aprobación; delivery bloquea hasta aprobarla. No prueba todas las combinaciones de origen y destino.
- `test_task_model`: siete pruebas pasaron. Cubren identidad y dependencias locales, cancelación y bloqueo por historial incorporado (incluida una base alternativa en un repo temporal), enlaces explícitos, conservación de trabajo local y adaptación de contrato. Parte de estas comprobaciones usa mocks o helpers internos; no constituye un recorrido completo hasta delivery.

Resultado agregado: **12 pruebas, 218.951 s, OK**. Los agentes de estos tests son respuestas simuladas, no sesiones de agentes independientes.

## Límites y comprobaciones pendientes

No se ha demostrado el reinicio limpio, la espera por una dependencia nueva aún no implementada dentro de ese reinicio, ni la elección y validación de la base de integración aplicable. Tampoco se ha probado la rama de decisión sin cambio de proposal con revisión selectiva del plan, una task no afectada que continúe, o la detección de dependientes omitidas por review. La conservación observada de T02 es una reproducción concreta, no una afirmación de que todos los caminos con cambios de proposal se comporten igual.

Faltan pruebas que capturen las solicitudes reales de planificación y verificación tras una review y comprueben referencias al finding, decisión y revisión; y pruebas de review que comprueben identidad y motivo de todas las tasks afectadas. También faltan las variantes de aprobación/procedencia y cancelación hasta delivery indicadas en `coverage-matrix.md`. Las referencias archivadas se leen por inspección, sin reproducir aquí su recorrido completo. Estas lagunas no deciden cómo diseñar los cambios ni implican que toda review deba reiniciar toda task.

Estado final comprobado con `git status --short`: se mantienen las modificaciones y archivos no rastreados iniciales y se añade únicamente este informe. Las pruebas usan directorios temporales; no se conservan sus repos ni SHAs efímeros.
