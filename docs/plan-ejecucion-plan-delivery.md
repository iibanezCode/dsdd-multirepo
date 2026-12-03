# Plan de trabajo: planificación y delivery de DSDD

## 1. Propósito y estado

Este plan organiza el trabajo del harness para recuperar el comportamiento útil
de Batura Quality, adaptarlo a las decisiones de DSDD y corregir las lagunas
identificadas. Es un **plan de trabajo futuro**: que una capacidad figure aquí
no significa que esté implementada o comprobada. La reorganización del 3 de
diciembre de 2026 no ejecuta el plan ni acredita su implementación.

Fuentes: [decisiones de la conversación](batura-plan-deliver-decisions.md),
[investigación de riesgos reproducidos](history/investigacion-riesgos-delivery-resultados.md),
[revisión independiente del plan](history/revision-plan-ejecucion.md),
[plan de seguimiento](follow-up-plan.md),
[plan de trabajo anterior](remaining-work-plan.md) y
[modelo de datos operativo actual](../reference/data-model.md). Consultar
también los informes de fixtures enlazados en §8. El contrato operativo actual
es el modelo, junto con la implementación; actualizarlo con cada cambio real,
sin documentar capacidades futuras como disponibles.

Al ejecutar este plan, trabajar en el harness, preservar cambios y archivos sin
seguimiento existentes, usar repositorios y estado de fixture aislados y no
consultar productos reales. No instalar hooks ni modificar configuración real
para probar. Registrar código probado, procedimiento, resultado y límites.

## 2. Conciliación de decisiones

Las decisiones posteriores precisan o sustituyen **solo los puntos concretos**
de los documentos anteriores indicados aquí. El resto de los planes sigue
vigente en su propio alcance y no debe darse por terminado.

| Tema | Regla acordada y efecto en documentos anteriores |
| --- | --- |
| Task y delivery | Terminar una task verifica automáticamente, con pruebas y contraste con el plan, que se implementó lo planificado. Delivery verifica que el producto cumple casos de uso o validación. Sustituye la verificación manual de task del modelo §4.7; una omisión en delivery no acredita una task. |
| Excepciones | Un fallo concreto, incluso de proposal, puede aceptarse expresamente con actor y motivo, sin convertirlo en aprobado. Sustituye la limitación a regresión y el requisito de aprobar todo punto de proposal en `remaining-work-plan` §4.2 y el modelo §4.18. El fallo aceptado no cubre una comprobación automática pendiente. |
| Manuales | Se puede omitir explícitamente cualquier validación manual seleccionada, con actor y motivo, incluso High o nueva. No se registra nota de entorno en resultados manuales de delivery. Al cambiar candidatos, el agente determina las pruebas a repetir sin pedir decisión individual ni mostrar un diff de cada prueba. |
| Confirmación | Se mantiene D01: selección presentada y confirmada separadas; vista previa no confirma; cambios materiales de selección exigen mostrar diferencias y confirmar otra vez. Se añade una confirmación explícita de cierre después de las pruebas, distinta de D01. |
| Review y reinicio | `follow-up-plan` §2 precisa la antigua regla de conservar avances: si una review cambia la proposal, una task afectada no implementada se reinicia desde base válida, conservando historial y trabajo ajeno; una implementada no se reabre y, si hay adaptación, se crea una task. Sin cambio de proposal se revisa solo lo afectado. Una task no afectada no se reinicia solo por la revisión. |
| Sprints | Se recuperan como agrupaciones orientativas dentro de una proposal. Permiten adelantar tareas y no cambian la integración progresiva ni sus aprobaciones. No son delivery, despliegue ni operación de cierre independiente. |
| Trazabilidad | Intentar resolver referencias ausentes y cambios `untraced`, pero no bloquear la delivery solo por esas ausencias. Esto no elimina los requisitos de evidencia de ejecución, aprobación o procedencia. |
| Findings | Los no bloqueantes pendientes no impiden preparar ni probar; todos los findings de las proposals seleccionadas deben revisarse antes del cierre. Los bloqueantes detienen el trabajo afectado. |

Permanecen D02 (configuración fijada al reanudar implementación), D05
(repetición de suite completa al cambiar su conjunto de puntos y enlaces
explícitos), D06 (bloqueo de historial excluido o cancelado), D07 (configuración
desde specs fijado) y D08 (identidades JUnit duplicadas bloquean). Se conserva
la coordinación de delivery acordada en `follow-up-plan` §1; una carrera nueva
requiere evidencia antes de rediseñarla. Las reglas anteriores de findings,
contratos, dependencias, integración y su aprobación siguen aplicándose salvo
las precisiones expresas de esta tabla.

Actualizar los fragmentos afectados de `remaining-work-plan`,
`follow-up-plan`, el modelo, skills y workflow **junto con cada cambio de
comportamiento**, identificando el contexto histórico cuando corresponda. No
borrar ni reescribir los informes de evidencia para hacerlos parecer actuales.

## 3. Decisiones de producto ya respondidas

No volver a preguntarlas como condición para trabajar en este plan:

- Una task pertenece a un repo y tiene plan, rama y worktree propios;
  `dsdd-implement` es una skill separada. Mantener el trabajo local sin exigir
  remoto y las aprobaciones de integración vinculadas a origen y destino.
- El detalle del plan va en Markdown; un YAML pequeño contiene identidad,
  estado, referencias que necesita el helper y vínculo al Markdown revisado.
  No duplicar narrativas ni copiar extractos de código en el plan.
- Auditar código antes de diseñar fases; registrar decisiones relevantes,
  ubicación de cambios, impacto, regresión y referencias. El plan recibe
  revisión independiente. El agente implementador contrasta el resultado con
  sus fases y ejecuta las pruebas automáticas pertinentes; no se exige otra
  sesión independiente para ese contraste de implementación.
- La matriz conjunta de delivery está en `release/<delivery>/` del checkout
  habitual de specs, disponible durante las pruebas. La persona puede editar
  resultados manuales o pedir guía caso a caso; las automáticas proceden de
  suites ejecutadas por DSDD. La vista previa no crea la matriz.
- La matriz muestra una fila por caso y plataforma con detalle consultable.
  Si todas sus comprobaciones pasan, se aprueba; si alguna falla, queda
  fallida; sin fallo y con pendientes o bloqueadas, queda pendiente. Si unas
  pasan y otras se omiten, «verificado parcialmente · con omisión»; si todas se
  omiten, «omitido». No ocultar otros estados o decisiones bajo el agregado.
- Las pruebas automáticas y manuales progresan en cualquier orden. Hay estado
  manual bloqueado con motivo; un fallo no exige ticket ni nota de entorno.
  Conservar resultados anteriores y usar el último aplicable.
- Una suite incompleta, sin pruebas ejecutadas o con un enlace automático
  pendiente bloquea el cierre. Los fallos conocidos concretos pueden
  aceptarse; nunca se presenta un fallo u omisión como aprobado.
- No generar presentación para cliente ni HTML final por defecto; no incorporar
  campos de cliente, importación de informes externos ni soporte e2e
  multirrepositorio específico. Esto no prohíbe suites ordinarias con
  dependencias externas.
- Si hay remoto, avisar para push al congelar proposal, cuando un sprint esté
  listo para probar, al completar delivery y al fusionar catálogo; agrupar
  avisos coincidentes. El push requiere indicación de la persona.

El registro detallado conserva el contexto y las respuestas textuales. El
[contraste adicional de delivery](history/contraste-delivery-batura.md) está completo
como análisis documental y estático; sus límites y pruebas pendientes se
recogen en §7–8. Una diferencia histórica no convierte una opción en una
decisión de producto ya tomada.

## 4. Comportamiento objetivo de planificación

### 4.1 Elaboración y cierre del plan

1. Partir de la proposal congelada, identidad task/repo, casos y contratos
   aplicables, decisiones, findings, base y dependencias fijadas. Auditar el
   código relevante antes de definir fases; registrar lo que existe, el
   impacto, la regresión y las decisiones necesarias, con referencias a
   archivos, símbolos y líneas útiles. Consultar a la persona solo las
   decisiones que le correspondan, con recomendación y motivo.
2. Detallar fases que indiquen dónde y qué cambiar; investigar cuando proceda
   llamadas, tests existentes, seguridad, cruces entre fases, datos persistidos
   y consumidores externos conocidos. Compartir referencias para evitar
   duplicaciones. En datos persistidos considerar estados anteriores, orden,
   transformación, preservación y pruebas con datos existentes.
3. Como propuesta técnica inicial, usar `docs/plans/<proposal>/<task>/plan.md`
   y `plan.yaml`: el Markdown es fuente del detalle; el YAML conserva identidad,
   estado, entradas fijadas, referencias estructuradas mínimas y el vínculo al
   Markdown revisado. Nombres y campos exactos pueden ajustarse sin alterar la
   decisión de fondo. Mantener IDs de fase coherentes entre ambos.
4. El verificador independiente recibe el plan y sus entradas fijadas, con una
   guía breve de código, impacto, pruebas, regresión, seguridad, datos y
   contratos. Registra evidencia, errores y lo que no pudo comprobar; los
   findings y una transición o pruebas de datos insuficientes bloquean el
   cierre afectado. Campos no vacíos no demuestran calidad ni detección
   semántica universal.

### 4.2 Implementación y revisiones posteriores

El helper debe acreditar que el Markdown implementado es el revisado. Una
huella del documento completo detecta modificaciones, pero no basta para decidir
qué volver a revisar: definir entradas y huellas de fases y contexto común,
propagación de cambios compartidos y composición de revisión aplicable para la
versión final. Si no puede determinarse el impacto, revisar lo necesario. Si
ninguna entrada relevante cambió, no repetir la auditoría completa.

El agente implementador contrasta los cambios con el plan y ejecuta las pruebas
automáticas relevantes, conservando evidencia de ambos pasos. No se impone una
segunda sesión independiente de implementación. La evidencia local sirve para
acreditar el trabajo planificado; las verificaciones completas de producto se
evalúan en delivery. Definir los vínculos entre ambas sin exigir que un caso
completo ya funcione cuando su trabajo se reparta entre tasks.

Una review que cambia la proposal reinicia desde base válida las tasks
afectadas aún no implementadas y exige plan y verificación independientes
completos de nuevo. La base incluye dependencias implementadas aplicables,
aunque aún no estén integradas; si falta procedencia o evidencia se bloquea.
Preservar refs históricas, findings, respuestas y trabajo ajeno; comprobar las
entradas fijadas y activar condicionalmente. Reanudar una interrupción sin
reaplicar o perder cambios, y bloquear estados ambiguos. Las tasks implementadas
no se reabren; una adaptación necesaria se acuerda en otra task.

La investigación en fixture ha reproducido que un finding creado tras
reinicio puede recibir el mismo ID que uno anterior y quedar resuelto
incorrectamente por su decisión histórica. Corregir la identidad y consulta
antes de confiar en este flujo: cada finding de una proposal/task/repo debe
tener identidad estable y no reutilizable a través de reinicios, sesiones y
estados; sus decisiones solo resuelven ese finding concreto. Mantener el
historial acumulativo consultable, incluidas las refs históricas relevantes,
sin depender de un único puntero mutable ni deduplicar registros distintos de
forma silenciosa. Si ya hay identidades ambiguas, conservar registros y bloquear
la aplicación de una decisión dudosa con diagnóstico; no adjudicarla por
suposición. Definir técnicamente asignación y concurrencia sin cambiar trabajo
existente ni prometer migración automática.

Para planes existentes, preservar su historial y estado; no fabricar una
revisión de Markdown que no ocurrió. Diseñar la transición sobre fixtures y
bloquear con diagnóstico cuando no se pueda acreditar una nueva transición,
sin presuponer que hay que migrar automáticamente todos los registros ni
reabrir tasks implementadas.

## 5. Comportamiento objetivo de sprints y delivery

### 5.1 Sprints

En `propose`, agrupar opcionalmente las tasks de una sola proposal en bloques
ordenados; sin división, la proposal es un único bloque implícito. Una
representación con IDs de sprint y pares task/repo es una opción técnica, no
un requisito de formato ya acordado. Validar identidades, duplicados y cambios
mediante proposal review cuando proceda.

El progreso se deriva de las tasks. Se puede adelantar un sprint posterior y
cada task se integra progresivamente con su propia aprobación. Un bloque está
listo para probar cuando sus tasks necesarias estén integradas y aplicables;
cancelaciones y cambios no se presentan como integrados silenciosamente.
Mostrar los commits disponibles y, cuando se conozca, si incluyen trabajo de
sprints posteriores. El sprint no garantiza aislamiento ni crea un cierre,
despliegue o registro de pruebas propio.

### 5.2 Preparación, regresión y trazabilidad

La vista previa calcula y muestra la selección y SHA de configuración sin
ejecutar suites ni modificar repositorios; registra separadamente la selección
presentada en el estado local. Tras la preparación correspondiente se crea la
matriz en el checkout habitual, preservando cambios existentes y bloqueando con
diagnóstico antes de sobrescribir una colisión que no pueda preservarse.

Seleccionar puntos de proposal, regresión automática y suites aplicables;
seleccionar manuales High por defecto y manuales normales de módulos tocados o
con impacto identificado en otro módulo, incluyendo la regresión del plan.
Registrar razones de inclusión. Los findings no bloqueantes permiten preparar y
probar pero deben revisarse antes del cierre; los bloqueantes afectan al trabajo
correspondiente. Mantener las demás precondiciones de candidatos y contratos.

Investigar los cambios sin traza y corregir directamente referencias inequívocas;
consultar cambios de comportamiento o alcance y registrar pendientes, sin
bloquear por ellos. Si una corrección avanza specs, releer y recalcular la
selección conforme a D01; no cambiar directamente una proposal congelada.

La investigación reprodujo que, sin baseline, el cálculo actual presenta una
lista `untraced` vacía aunque haya un SHA de `Evidence` disponible: en ese
escenario el impacto es desconocido, no un diff demostrado vacío. Utilizar
bases y SHAs de evidencia verificables cuando proceda y distinguir el impacto
desconocido de ausencia comprobada de cambios; conservar diagnósticos y permitir
al agente investigar las trazas. No bloquear la delivery solo por `untraced`
o una referencia ausente. Con baseline anterior a un renombrado, el fixture
observó ambas rutas y seleccionó el caso afectado; no extrapolar ese resultado
a todas las cadenas de renombrados ni a impactos semánticos.

### 5.3 Matriz, historia y comprobaciones

Propuesta técnica inicial: `release/<delivery>/matrix.yaml`, con filas por
caso/plataforma, puntos y pruebas identificables, motivo de inclusión, estado
agregado y detalle. La persona edita los campos manuales documentados; el
helper valida identidades, valores y entradas y conserva la historia. Los
resultados automáticos se derivan de intentos DSDD, no de campos editados a
mano. Una decisión explícita de omisión se vincula a la comprobación, actor y
motivo; una aceptación de fallo se vincula al fallo concreto y su intento.

El agente guía caso a caso solo a petición; en otro caso la persona puede
editar la matriz y avisar al agente para incorporarla. Sin guion adicional por
defecto. La preparación muestra un resumen breve de automáticas, manuales y
pendientes; el desglose por módulo se ofrece si se pide. Conservar resultados
anteriores al repetir o cambiar la selección; solo el último aplicable cuenta.

Si cambia un candidato, el agente identifica los manuales afectados y los
marca pendientes sin mostrar diff ni pedir decisión individual. Si no puede
acreditar la aplicabilidad de un resultado anterior, debe repetirse. Esto no
suprime el diff y confirmación de selección exigidos por D01. Para automáticas,
mantener definición efectiva, candidato, contratos, conjunto de puntos,
entorno de ejecución y procedencia aplicables; D05 exige repetir la suite
completa cuando cambia su conjunto de puntos.

### 5.4 Cierre y publicación

Antes de cerrar, presentar el resumen de resultados, omisiones y fallos
aceptados y obtener confirmación explícita de la persona, separada de la
confirmación de selección. Vincularla a las entradas y decisiones materiales
aplicables que se presentaron; cambios históricos ajenos no deben invalidarla
sin motivo. Recalcular y verificar selección, ambas confirmaciones y evidencia
inmediatamente antes de publicar. Una vista previa o reanudación no aprueba.

Un fallo aceptado se identifica por resultado manual o test/suite/intento
automático, incluso si no está vinculado a un caso; no se extiende a otro
intento ni cubre pruebas pendientes. Una suite incompleta, sin pruebas
ejecutadas, con identidad duplicada o con vínculo automático pendiente bloquea.
Una manual bloqueada sigue pendiente hasta resolverse u omitirse expresamente.
La excepción no convierte un resultado en aprobado.

Publicar catálogo, mapa y registro de delivery juntos y archivar evidencia y
decisiones. Conservar la publicación condicional y reconocer una delivery ya
publicada sin aplicarla dos veces. Si se retira una proposal, recalcular
selección y evidencia y mantener D06 para el trabajo excluido o cancelado.

## 6. Diseño técnico pendiente: resolver durante el trabajo

Son problemas de implementación y verificación, **no preguntas de producto ya
respondidas**. Resolver con criterio y evidencia, sin pedir confirmación por
elecciones técnicas rutinarias:

1. Esquemas, nombres y campos exactos de Markdown/YAML, huellas por fase y
   contexto común, composición de revisión parcial y detección de dependencias
   relevantes; representar regresión de forma que delivery pueda consumirla.
2. Evidencia automática de conformidad de la task con su plan, relación con
   casos repartidos y transición de planes y evidencias existentes sin pérdida.
3. Identidad, ciclo de vida e incorporación segura de la matriz editable en el
   checkout habitual, incluidos varios procesos y estados, recuperación y
   archivos sucios. Comparar hash y después renombrar no es por sí solo un
   compare-and-swap frente a editores externos. Definir un protocolo viable,
   su límite frente a editores que no cooperen y la conservación o bloqueo
   inspeccionable ante estados ambiguos; no prometer garantía sin demostrarla.
4. Esquema de ediciones manuales, omisiones y aceptaciones por punto/test,
   agregación y representación de resultados simultáneos. Conservar el
   historial y evitar duplicar o atribuir silenciosamente una decisión.
5. Entradas canónicas materiales de la confirmación final y orden de lectura de
   matriz, confirmación, revalidación y publicación. Conservar D01 como
   confirmación separada y evitar invalidaciones por cambios ajenos.
6. Representación de sprints y su actualización en review; propuesta de enlaces
   a tests por IDs JUnit para revisión, sin crear vínculos silenciosos ni dar
   por implementado su descubrimiento. El coste aún no está estimado.
7. Exclusión de recursos `exclusive`: dos estados independientes ejecutaron a
   la vez suites que declaraban el mismo recurso en un fixture con procesos
   reales. Definir una autoridad de exclusión local compartida entre estados
   del mismo entorno y un mecanismo liberable ante interrupción, con límites
   explícitos (p. ej., distintos usuarios, hosts o sistemas de archivos). Si
   no se puede acreditar la exclusión exigida en ese entorno, diagnosticarlo o
   bloquear la ejecución que depende de ella, sin fingir protección. Esto
   afecta a recursos de suites y no supone añadir otro lock de publicación ni
   rediseñar la coordinación de delivery acordada.

Si la comparación restante o los fixtures revelan una decisión de producto
genuina que no se pueda inferir, formular solo la primera pregunta, con
recomendación, mientras se completa lo que no dependa de la respuesta. No
presentar como pendiente una decisión ya registrada en §3–5.

## 7. Contraste de delivery con Batura

El [contraste de delivery](history/contraste-delivery-batura.md) completa la revisión
documental y estática de los puntos que estaban abiertos: retirada de proposal
bajo D01/D06, recuperación y coordinación de suites/estados, findings
históricos, impacto sin baseline y cambios de ruta. Sus límites son explícitos:
no demuestra todos los comportamientos ni sustituye fixtures o compatibilidad
real de agentes. Las acciones identificadas se incorporan a §8; no son nuevas
decisiones de producto pendientes.

La dirección de manuales, regresión, HTML, informes externos, confirmación de
cierre, sprints y push ya está en [decisiones](batura-plan-deliver-decisions.md).
No reabrirla por similitud con Batura. No importar automáticamente `force`,
PRs, sesiones, commits intermedios ni relajar D06 o bloqueos automáticos.

El piloto OpenCode documenta un recorrido real de sesiones independientes,
no equivalencia completa ni compatibilidad de Claude o Codex. Los resultados
de compatibilidad y límites posteriores están en
[compatibility-results](history/compatibility-results.md).

## 8. Fases de trabajo y aceptación

Desarrollar en el orden que preserve invariantes y permita revisar cada
entrega. Actualizar modelo, roles, skills y workflow con su comportamiento
real; no marcar como implementada una fase antes de sus comprobaciones.

1. **Contratos y reconciliación:** inventariar lectores/escritores, formatos,
   hooks y estado existente; concretar los esquemas y ejemplos válidos e
   inválidos, y actualizar referencias afectadas junto a cada cambio.
2. **Plan, task y reinicio:** adaptar `tasks.py`, `agents.py`, `scope.py`,
   `dsdd-plan`, `dsdd-implement` y verificación de evidencia. Incorporar el
   Markdown vinculado, auditoría, verificador, comprobación automática de la
   task, revalidación y regresión. Contrastar la lista de riesgos de
   [revisión independiente](history/revision-plan-ejecucion.md): reviews encadenadas,
   base y dependencias, refs concurrentes, recuperación, findings históricos y
   verificaciones eliminadas. Reproducir cuando sea necesario y corregir los
   fallos confirmados; una hipótesis de inspección no es una reproducción.
3. **Sprints:** adaptar proposal/review, consultas, estado y skills; verificar
   pares task/repo, adelantamiento e integración progresiva, sin cierre extra.
4. **Selección y matriz:** adaptar `deliver.py`, puntos, almacenamiento y
   suites; construir selección, trazabilidad, matriz accesible, historia,
   entrada manual y agregación. Conservar ediciones de la persona y flujos
   manuales/automáticos independientes.
5. **Aceptaciones y cierre:** admitir omisiones y fallos conocidos conforme a
   §5, exigir ambas confirmaciones y verificarlas con entradas vigentes; no
   debilitar suites incompletas, D01/D05/D06/D08 ni publicación condicional.
6. **Recuperación y compatibilidad:** contrastar interrupciones, estados
   compartidos e independientes y conservación de checkouts. Verificar los
   agentes solo en el alcance realmente disponible y registrar limitaciones.
   No repetir baterías por agente ni cambiar la coordinación sin evidencia.

### Pruebas focalizadas que debe acreditar la implementación

- **Plan:** auditoría útil, decisión y regresión accesibles; vínculo
  Markdown/YAML; cambio de fase frente a cambio compartido; revisión
  selectiva y completa cuando corresponda; datos persistidos insuficientes;
  validación automática de la task separada de delivery; historial legado.
- **Review/reinicio:** espera por dependencia aún no implementada; base y
  evidencia verificables, incluyendo dependencia implementada no integrada;
  task no afectada y ya implementada; cambios locales; revisión encadenada;
  ref que avanza, interrupción y reanudación; findings históricos y verificación
  eliminada; sin pérdida ni aplicación duplicada ni evidencia obsoleta aceptada.
  Reproducir la colisión observada de IDs tras reinicio y comprobar que el
  segundo finding tiene identidad distinta, sigue bloqueando y no queda resuelto
  por la decisión del primero; recuperar ambos con origen y evidencia desde
  otra sesión/estado, con refs históricas y decisiones aplicables. Probar
  creación concurrente y el bloqueo diagnóstico de historial ambiguo.
- **Sprints:** una y varias agrupaciones, mismos IDs en repos diferentes,
  dependencia, adelantamiento e integración progresiva; S2 integrado antes de
  finalizar S1; cancelación y review; commits realmente disponibles, sin
  despliegue ni cierre de sprint.
- **Selección y matriz:** High en otro módulo, normal por módulo e impacto,
  casos nuevos, findings no bloqueantes frente a bloqueantes; omisiones con
  actor y motivo, untraced sin bloqueo y traza corregida que avanza specs;
  múltiple punto/caso/plataforma y combinaciones de estados; edición válida o
  inválida del YAML, intentos de editar automáticas, repetición e historial.
  Cubrir ausencia de baseline con y sin SHA en Evidence, impacto desconocido
  sin presentarlo como diff vacío, y renombrados a través de distintos commits.
  Con baseline anterior al renombrado, comprobar selección del caso normal de
  otro módulo y ambas rutas; diferenciar una base igual al candidato de una
  base ausente y mantener `untraced` no bloqueante.
- **Concurrencia:** checkout de specs sucio, dos estados y mismo ID de delivery;
  edición externa entre comprobar y escribir; actualizaciones manual y
  automática concurrentes; interrupción y recuperación; preservar cambios o
  bloquear de forma inspeccionable. No asumir que un rename atómico demuestra
  seguridad frente a un editor externo.
- **Evidencia y cierre:** fallo manual y automático aceptado de proposal y
  regresión, incluido fallo sin vínculo; aceptación antigua o de otro test no
  cubre el nuevo; pruebas automáticas omitidas por el runner o pendientes y
  suites incompletas/vacías bloquean; identidades duplicadas bloquean. Las
  omisiones manuales autorizadas se muestran sin tratarlas como aprobadas.
  Confirmación de selección sola no publica; cambios materiales invalidan la final y cambios ajenos no la
  invalidan indebidamente. Probar retirada de proposal con D06.
- **Coordinación:** interrupciones antes y después de publicación; A/B sobre
  estado compartido y estados independientes; avance externo, recálculo,
  confirmación vigente, conservación de índice/árbol y publicación única o
  bloqueo inspeccionable. Probar también el alcance de recursos `exclusive`
  compartidos entre suites con el mismo estado y con estados independientes:
  tras implementar la autoridad compartida, verificar serialización, liberación
  tras interrupción y diagnóstico cuando no se garantice el ámbito; registrar
  límites de host, usuario y sistema de archivos. Cubrir solo escenarios
  reproducibles sin afirmar que demuestran la ausencia de todas las carreras.

Inspeccionar las aserciones y resultados concretos, no solo el total de tests.
[investigacion-riesgos-delivery-resultados](history/investigacion-riesgos-delivery-resultados.md)
reprodujo la colisión de findings, el impacto desconocido sin baseline y la
concurrencia de suites con estados independientes; delimita fixtures, mocks y
variantes no ensayadas. No se afirma que haya probado un cierre completo ni una
recuperación general. [delivery-concurrency-results](history/delivery-concurrency-results.md) observó
serialización en estado compartido y colisión de refs con estados independientes,
pero no acreditó publicación final de B ni ausencia de otras carreras.
[data-stacks-results](history/data-stacks-results.md),
[finding-dependencies-results](history/finding-dependencies-results.md),
[approval-provenance-results](history/approval-provenance-results.md) y
[coverage-matrix](coverage-matrix.md) describen otras observaciones y límites.

**Aceptación global:** decisiones acordadas reflejadas en modelo, skills y
comportamiento con evidencia reproducible para los escenarios pertinentes;
historial y aprobaciones trazables; ningún pendiente presentado como aprobado;
ninguna publicación sin las confirmaciones y evidencia aplicables; cambios
preexistentes preservados. Las pruebas y la implementación son trabajo futuro.
