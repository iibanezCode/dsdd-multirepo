# Continuación de la implementación de DSDD en OpenCode

## Instrucciones de trabajo

Lee primero `AGENTS.md`, `docs/remaining-work-plan.md`,
`reference/data-model.md`, este archivo y el estado Git. El plan sin seguimiento
es la fuente vigente del alcance futuro; no presupongas que sus criterios ya
están acreditados. Trabaja solo en el harness y en fixtures aislados. No
consultes productos reales ni ejecutes `dsdd-status` contra ellos. El usuario ha
pedido **omitir la verificación con Claude Code** por falta de cuota.

Conserva todos los cambios existentes. Antes de este trabajo ya estaban
modificados `README.md`, borrado `docs/batura-migration.md` y sin seguimiento
`AGENTS.md`, `.history/` y `docs/remaining-work-plan.md`. Se añadió una nota
puntual a `.history/batura-quality-comparison.md`; conserva su contenido previo.
Los demás cambios y tests sin seguimiento forman parte del trabajo en curso.
No hagas reset, limpieza ni commits que incluyan cambios ajenos.

## Estado actual

Hay implementación local, todavía sin considerar el plan completo, para:

- Suites en `product.yaml` fijado por commit; setup que conserva checkouts y
  actualización ligada al diff, SHA y confirmación.
- Tasks identificadas por ID y repo, dependencias locales, links parciales,
  contratos por interacción, revisión de findings y `addresses` para una task
  que adapta otra ya implementada.
- Aprobaciones de integración registradas en refs Git; una integración manual
  sin ese registro no acredita la aprobación. Confirmación inicial persistida
  de delivery y comparación separada de vistas presentadas y confirmadas.
- Evidencia JUnit y manual vinculada a inputs, excepciones por prueba e intento,
  bloqueo por duplicados o suites sin pruebas ejecutadas, y revalidación de
  evidencia local antes de integrar y publicar.
- D06 sobre procedencia registrada e historial de planes, y detección/bloqueo
  inspeccionable de la interrupción entre actualización del checkout y ref.

En la última tanda se añadió una segunda validación de la evidencia local y de
la delivery después de preparar el commit y antes de publicar. Un fixture
dirigido alteró primero un informe local y después un informe de delivery en ese
intervalo: ambos bloquearon sin avanzar specs. Al restaurar los informes y
cambiar el actor durante la recuperación, la reanudación volvió a pedir
confirmación; la aprobación nueva permitió publicar una sola vez. Ese test pasó.
También pasaron diez tests de configuración, incluidos interrupciones antes y
después de publicar specs durante setup, preservación de cambios locales y
repetición idempotente. Quedan por cerrar los casos señalados en el paso 1.

Además, una respuesta de agente se valida antes de escribir cualquiera de sus
archivos: si entra en conflicto con cambios locales, archivos ignorados o una
eliminación, se bloquea sin sobrescribirlos. Siete tests dirigidos del modelo de
tasks pasaron con esos casos. Tras ese cambio también pasó el fixture dirigido
de configuración fijada, aprobación de integración, alteración de evidencia
antes de publicar y recuperación con cambio de actor. Estos cambios deben
incluirse en la próxima batería completa.

`docs/history/pilot-verification.md` recoge un piloto sintético conservado temporalmente
y sus SHAs. Sus respuestas de roles son **simuladas**: no lo presentes como
revisión independiente real. El directorio `/private/tmp` puede desaparecer.

## Trabajo pendiente, en orden

1. **Seguridad y recuperación.** Revisa los cambios recientes de
   `verify_local_evidence`, las aprobaciones durables en
   `refs/dsdd/integrations/` y la comprobación inmediatamente anterior a
   `git.publish`. Ejecuta los tests dirigidos y completa los casos de
   interrupción/reanudación y avance concurrente al recuperar una delivery;
   comprueba que una selección presentada no sustituya la confirmada y que una
   task no introduzca otra sin aprobación propia. La cancelación ya bloquea la
   historia afectada; un fixture prepara una base alternativa en un checkout
   separado conservando el trabajo. El harness no reconstruye automáticamente
   historias Git arbitrarias. Revisa D06, incluidos trabajo previamente entregado,
   planes retirados y procedencia insuficiente. No afirmes fallos de concurrencia
   ni pérdida de datos sin reproducirlos. Como hipótesis no reproducida, examina
   si un cherry-pick o una reescritura sin registro de procedencia puede
   transportar trabajo excluido sin que D06 lo identifique; no lo des por fallo
   ni lo consideres cubierto por las pruebas de ancestros actuales. Cubre también
   interrupciones durante setup antes y después del commit de specs.
2. **Batería completa.** Ejecuta todos los tests sobre el árbol final y corrige
   las regresiones. Con PyYAML instalado:

   ```sh
   PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 -m unittest discover -s tests -v
   ```

   En este Mac también se usó PyYAML 6.0.3 ya disponible añadiendo a
   `PYTHONPATH` el directorio
   `/Users/igoribanez/.cache/uv/environments-v2/show-476e336a94b0345d/lib/python3.15/site-packages`.
   Es una ruta local contingente; no la incorpores como dependencia del producto.
3. **Piloto y evidencia.** Ejecuta un piloto independiente desde repos y estado
   vacíos, con proposal, revisión de finding, planes, integración aprobada y
   pruebas separadas de productor y consumidor. Comprueba el intercambio de
   redacción y revisión en sesiones realmente independientes de OpenCode si el
   entorno lo permite; registra qué herramienta se usó. No afirmes que Codex o
   Claude se verificaron si no se ejecutaron. Registra resultados, SHAs,
   limitaciones y cualquier criterio del plan que siga sin acreditar.

## Pruebas y decisiones importantes

La batería completa anterior pasó 59 tests antes de los últimos controles de
aprobación y revalidación de evidencia; no es prueba de todo el árbol actual.
Desde entonces hay pruebas dirigidas para merge manual sin aprobación, informe
local alterado o ausente, cambio de contrato después de `implemented`,
dependencia cancelada y actualización concurrente del manifiesto. Ejecuta las
pruebas de nuevo y registra el resultado real.

No vuelvas a preguntar decisiones ya acordadas en D01–D08. En particular, una
vista previa no aprueba una delivery; un cambio ajeno al alcance confirmado no
exige nueva confirmación; un candidato con trabajo excluido o cancelado sigue
bloqueado aunque se haya revertido. Un script interno con argumentos no es por
ello una CLI de usuario. El piloto parte sin código, catálogo ni estado previo;
no presupongas migraciones ni suites de producto en el repo de specs.
