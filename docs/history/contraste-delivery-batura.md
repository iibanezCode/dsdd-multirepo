# Contraste de delivery: Batura Quality 0.6.0 y DSDD

## Alcance y fuentes

Contraste del 3 de diciembre de 2026 del flujo `deliver`, incluidos los puntos
que habían quedado abiertos en `plan-ejecucion-plan-delivery.md` §7. Fuentes:
el plugin Batura Quality 0.6.0 instalado en
`~/.claude/plugins/cache/batura/batura-quality/0.6.0`, en particular
`skills/deliver/{SKILL,automated,manual,closing}.md`, `reference/data-model.md`
§4.14 y `scripts/matrix.py`; el código, skills, pruebas e informes actuales de
DSDD; y [las decisiones posteriores](../batura-plan-deliver-decisions.md).

Se revisaron archivos y aserciones; **no se ejecutaron pruebas nuevas ni se
usaron productos reales**. El árbol de DSDD tiene cambios locales: no atribuir
lo observado únicamente al commit base. Las diferencias de código que se
señalan como riesgos son conclusiones de inspección, no fallos aquí
reproducidos. El contraste cubre los temas abajo relacionados, no demuestra
equivalencia universal ni compatibilidad real de agentes.

## Resultado por comportamiento

| Tema | Batura 0.6.0 | DSDD actual y dirección acordada |
| --- | --- | --- |
| Ciclo | Preparación, pruebas automáticas, manuales y cierre; momentos en sesiones separadas y commits intermedios. Automáticas y manuales pueden hacerse en cualquier orden. | La ejecución actual combina pasos; la dirección acordada permite progreso automático/manual independiente y exige confirmación final después de pruebas, además de D01. No se decidió imponer sesiones ni commits intermedios como Batura. |
| Selección y alcance | Selecciona proposals completas y candidatos; controla solapamientos. | DSDD exige proposals completas, candidatos locales e integración aprobada; D01 conserva selección presentada y confirmada separadas, recálculo y re-confirmación cuando cambia el alcance. Una preview no aprueba. |
| Retirar proposal | Puede retirarse, se conservan resultados y se advierte si su código viaja. | Mantener D06: trabajo excluido o cancelado en historial bloquea incluso revertido; una advertencia no sustituye el bloqueo. Recalcular selección y confirmación; conservar intentos y resultados históricos, reutilizando solo entradas aplicables. No se ha demostrado el recorrido completo de cambio de selección en una delivery en curso. |
| Findings | Bloqueante impide trabajo afectado; todos deben revisarse antes del cierre. Los demás pueden quedar pendientes durante las pruebas. | El código actual bloquea cualquier finding sin decisión ya en `deliver.py:106–110`. Se acordó permitir preparación/pruebas ante no bloqueantes y exigir review de todos antes de cierre; conservar el bloqueo del trabajo afectado. Ver apartado de historial. |
| Matriz | `coverage.yaml` generado por caso/plataforma; `results.yaml` contiene resultados manuales. | La matriz actual se devuelve en preview y registro de cierre por punto. Se acordó matriz editable en checkout de specs por caso/plataforma, con detalle por punto, automáticas derivadas y resultados manuales editables. Conservación y concurrencia son trabajo futuro, no propiedades acreditadas. |
| Regresión | Automáticas y manuales High siempre; manuales normales por diff o plan, con módulos tocados como fallback cuando no hay inventario. | DSDD incluye High y casos normales del módulo tocado o con impacto; se acordó conservar ambos y enlazar regresión del plan. Hay diferencias en baseline y renombrados descritas abajo. |
| Manuales | Resultados registrados mediante herramienta; guiado a petición; motivo de bloqueo y ticket para KO. Tras cambio de candidato decide la persona qué repetir. | Se acordó editar la matriz o guía a petición, sin ticket ni nota de entorno obligatorios; bloqueada con motivo; el agente determina repeticiones. Historial y resultados anteriores se conservan. |
| Omisión manual | Permite excluir regresión manual de módulos por decisión del responsable. | Se acordó omitir cualquier manual seleccionada, incluyendo High y casos nuevos, con actor y motivo, sin marcarla aprobada. No se ha decidido omitir automáticas pendientes. |
| Fallos | Permite aceptar KO conocido también de proposal, con decisión. | Actual DSDD acepta excepciones de regresión ligadas a intento/test y defecto, no de proposal. Se acordó permitir aceptación explícita de fallos concretos de proposal o regresión, manuales o automáticos, incluso sin caso vinculado; siguen fallidos. |
| Pendientes/force | Para trabajo nuevo no probado admite `--force` con decisión; parte de regresión pendiente puede quedar pendiente en cierre. | Se acordó bloqueo de automáticas pendientes, suites incompletas o vacías; manuales solo pueden omitirse mediante decisión explícita. No copiar un `force` genérico. |
| Ejecución | Un runner por repo en secuencia; exige commit correcto, árbol limpio, suite completa y JUnit. Puede recoger pipeline que corresponda al commit. | `suites.execute` usa checkout Git aislado, borra reportes anteriores declarados, ejecuta comando configurado y guarda intentos y JUnit. Por decisión, DSDD ejecuta sus suites y no importa informes externos; se conserva D05. Ver límites de recursos abajo. |
| Evidencia y resultado final | Requisito modificado necesita referencia al código; reporta HTML, actualiza mapa/catálogo y abre PRs con aprobación. | Se acordó intentar mantener trazas sin bloquear por su ausencia; evidencia de pruebas, integraciones y aprobaciones sigue siendo obligatoria. No se acordó HTML final, PR automático, despliegue ni soporte e2e especial; se acordaron avisos de push si hay remoto. |
| Recuperación e historia | Permite retomar resultados por archivos; mantiene resultados anteriores de pruebas manuales. | DSDD guarda operaciones e intentos en estado local y archiva resultados de delivery; hay controles de publicación Git y fixtures de interrupción, con límites. La nueva matriz editable necesita su propio diseño de recuperación y confirmación final. |

## Contrastes pendientes que ya pueden resolverse técnicamente

### Retirada de proposal e historial de delivery

`deliver.prepare` reconstruye la selección de proposals solicitadas y
`_candidate_plans` verifica cada task e inspecciona procedencia e historial
alcanzable (`src/dsdd/deliver.py:99–184`, `:220–245`). D01 vincula la
confirmación al conjunto presentado, y D06 impide entregar código de una
proposal excluida o task cancelada salvo que una delivery previa acredite su
inclusión aplicable. Seleccionar un candidato anterior válido puede permitir
continuar; no convertir la advertencia de Batura en un permiso para eludir D06.

La evidencia existente `tests/test_delivery_history.py` comprueba, entre otros,
plan revertido o retirado, candidato anterior y antecedentes entregados
mediante llamadas a `_candidate_plans`; `tests/test_workflow.py` comprueba la
separación presentada/confirmada. Estas aserciones no demuestran el recorrido
completo de retirar una proposal tras registrar manuales e intentos y
recalcular una matriz editable. **Añadir un fixture de flujo completo:** A+B,
evidencia y confirmación; retirar B; bloquear si el candidato incluye su
trabajo no entregado; usar candidato válido; presentar nueva selección y
confirmar; conservar historial de B y reutilizar solo evidencia aplicable.
Cubrir también B ya entregada y cambio concurrente antes del cierre. No se
decide que retirar una proposal permita incluir solo parte de ella.

### Hallazgos históricos tras reinicio: corrección de la auditoría previa

**Actualización posterior:** [la investigación dirigida](investigacion-riesgos-delivery-resultados.md)
reprodujo una colisión de IDs después de reiniciar y que una decisión anterior
desactiva el nuevo finding bloqueante. El snapshot conserva el primer commit,
pero la consulta devuelve solo el segundo. La descripción de abajo explica la
inspección anterior; el informe posterior es la evidencia de la reproducción y
sus límites.

`tasks.finding` crea una ref `refs/dsdd/archived/<proposal>/<task>/<repo>` al
registrar un finding (`src/dsdd/tasks.py:825–833`), y `proposals.findings`
consulta esa ref además de la rama activa y la integración
(`src/dsdd/proposals.py:315–325`). **Corrijo la afirmación anterior de que el
finding necesariamente desaparece de la siguiente solicitud tras un reinicio:**
esa conclusión omitía la ref archivada. En aquel contraste no se había
reproducido una pérdida.

Sigue siendo necesario comprobar el recorrido completo: la búsqueda no lee las
refs `snapshots`, la ref archivada se actualiza al registrar findings posteriores
y las entradas se deduplican por ID. La investigación posterior ya reprodujo
una colisión y la resolución indebida descritas arriba; otras variantes con
versiones divergentes siguen sin comprobar. Diseñar fixtures para finding antes y
después de reinicio, review y replanificación desde otra sesión/estado; comparar
registros, decisiones, procedencia e identidades. El finding no bloqueante no
debe impedir pruebas, pero sí requiere review antes de cierre.

### Reanudación, intentos y recursos de suite

`_records` recorre las suites secuencialmente en una invocación; `execute`
registra un intento y usa locks de suite y de recursos `exclusive`
(`src/dsdd/deliver.py:330–350`, `src/dsdd/testing/suites.py:149–227`). El
`Store.lock` vive en el directorio de estado (`src/dsdd/storage.py:111–139`):
esos locks solo son compartidos por procesos que usen ese estado, no entre
directorios independientes. Git protege refs de publicación, no demuestra por
sí mismo exclusión de un emulador u otro recurso externo.

Hay aserciones de intento parcial y retry que conservan ambos intentos y
detectan reportes alterados (`tests/test_suites.py:53–69`); las pruebas de
workflow en `:701–749` simulan interrupciones inmediatamente antes y después
de `git.publish`. `tests/test_git.py:55–95` cubre puntos adicionales de
publicación Git. El informe de concurrencia describe dos procesos y distingue
estado compartido e independiente, pero no acredita publicación final de B ni
ausencia de todas las carreras. Ninguna de estas aserciones demuestra la
exclusión de un recurso entre estados distintos.

**Acción técnica:** verificar en fixtures acotados retry e interrupción de
suite, recuperación de intentos y configuración fijada; comprobar recursos
compartidos en uno y dos directorios de estado y documentar el alcance real.
Si se necesita protección adicional de un recurso, basarla en evidencia sin
cambiar por defecto la coordinación de publicación de delivery ya acordada.

### Selección por impacto sin baseline y cambios de ruta

Batura busca impacto a partir de evidencia, mapa, diff y plan; su cálculo puede
usar SHAs de `Evidence` cuando falta baseline, y sigue renombrados
(`reference/data-model.md` §4.14; `scripts/matrix.py:217–295`). En DSDD,
`_impact` usa el candidato de la última delivery o el baseline del mapa y, si
no hay ninguno, asigna un conjunto vacío de rutas cambiadas
(`src/dsdd/deliver.py:187–217`). `git.changed` usa `--no-renames`
(`src/dsdd/git.py:95–97`); esto muestra adiciones y borrados, pero no realiza
seguimiento histórico de renombrados desde la evidencia.

Por inspección, sin baseline DSDD no puede inferir cambios por diff y puede
mostrar `untraced` vacío aunque desconozca los cambios; no es prueba de que no
existan. Las reglas acordadas de High y módulo tocado siguen incluyendo esos
casos, pero un impacto normal en otro módulo podría no detectarse por esa vía.
El [fixture posterior](investigacion-riesgos-delivery-resultados.md) reprodujo
que el punto normal de otro módulo no se selecciona y `untraced` queda vacío
sin baseline, incluso con SHA en Evidence; no probó un cierre completo.
Tratar «sin base» como **impacto
desconocido**, no como conjunto de cambios demostrado vacío; no bloquear la
delivery por `untraced` conforme a la decisión del usuario. Añadir fixtures con
sin baseline pero `Evidence` con SHA disponible, base inexistente, renombrado
antes/después de baseline e impacto entre módulos. Conservar lectura fijada,
diagnóstico y el análisis del agente sin afirmar detección semántica universal.

### Matriz editable y confirmaciones

Batura considera `coverage.yaml` generado y prohíbe editar a mano
`results.yaml`; la decisión del usuario cambia ese flujo: una matriz editable
en el checkout habitual y resultados automáticos derivados. `Store.atomic` usa
un reemplazo atómico (`src/dsdd/storage.py:99–108`), pero no es un
compare-and-swap sobre la matriz frente a un editor externo. El mecanismo de
entrada y coordinación no existe todavía y está pendiente de diseño y
fixtures. Una confirmación final de cierre es adicional a D01; no transformar
un resultado omitido o fallido aceptado en `passed`.

## Estado y límites

El contraste de los puntos funcionales y técnicos enumerados en el plan queda
completado **como análisis documental y estático**. La comparación no verifica
ejecución real, todas las tecnologías, ni garantiza ausencia de carreras;
quedan tareas concretas de implementación y pruebas en el plan, no una lista
indefinida de decisiones de producto sin responder. No se ha identificado una
pregunta nueva imprescindible para completar este contraste.
