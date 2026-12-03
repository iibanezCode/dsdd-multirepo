# Plan de seguimiento del harness DSDD

**Actualización de implementación.** Este documento conserva decisiones y
contexto histórico; las precisiones posteriores figuran en el
[plan de ejecución](plan-ejecucion-plan-delivery.md), el contrato operativo en
[modelo de datos](../reference/data-model.md), y los resultados y límites
verificados en [el checkpoint](implementation-risk-checkpoint.md). Entre esas
precisiones, la task se verifica con pruebas automáticas; delivery admite
omisiones manuales y aceptación explícita de fallos concretos, y requiere
confirmaciones separadas de selección y cierre. Ninguna referencia a trabajo
pendiente de este documento demuestra por sí sola que ya se haya completado.


## Alcance y estado

Este documento empieza a concretar el trabajo posterior al
[plan pendiente](remaining-work-plan.md) y al [piloto](history/pilot-verification.md).
Las decisiones ya acordadas en el plan anterior siguen vigentes, en particular
D01 sobre recálculo y confirmación de delivery. Las observaciones del piloto no
acreditan por sí solas todos sus criterios.

La coordinación de deliveries ya se ha estudiado y se ha decidido mantenerla.
Queda implementar las decisiones sobre findings y planes, revisión de datos
persistidos, versión informativa y hooks; la compatibilidad acotada entre
agentes se comprobará al final. Las comprobaciones usan fixtures aislados, no
productos reales. Preservar el trabajo sin confirmar del checkout.

## 1. Deliveries concurrentes y catálogo

### Contexto de la decisión

Por inspección inicial, el código actual ya tiene una exclusión de publicación
de specs compartida por operaciones del harness (`docs-publication`), un
bloqueo específico por delivery (`delivery-run/<release>`), comprobación del
SHA preparado y publicación condicional de la referencia Git. También recalcula
al detectar avances de specs y contrasta cambios de catálogo con los deltas de
la proposal. Estos mecanismos están en `src/dsdd/deliver.py`, `publish.py`,
`git.py`, `storage.py` y `proposals.py`. Sus resultados observados y límites se
recogen en `history/delivery-concurrency-results.md`.

### Invariante a conservar

Si A y B parten de C0 y A publica primero C1, B debe preparar su resultado
contra C1 antes de publicar. Si sus cambios son compatibles, puede aplicarlos
al catálogo actualizado sin modificar por ello la proposal congelada. Si hay
conflicto, debe bloquear con diagnóstico y dirigirlo a proposal review. El
catálogo, el mapa y el delivery record deben corresponder al mismo resultado.

Recalcular el catálogo no supone automáticamente cambiar la selección que la
persona confirmó. Aplicar D01: comparar actor, candidatos, revisiones
seleccionadas, verificaciones exigidas, suites seleccionadas y sus definiciones
efectivas; mostrar el cambio y pedir otra confirmación cuando corresponda. Una
vista previa no aprueba y una selección ya confirmada no debe sustituirse al
presentar otra. Reutilizar únicamente los intentos cuyas entradas sigan siendo
aplicables, según las reglas vigentes; una reanudación no sustituye aprobación
ni evidencia. Si solo cambia algo ajeno al alcance confirmado, no pedir otra
confirmación por ese motivo.

### Diseño anterior de investigación — referencia histórica

El trabajo y los escenarios siguientes describen la investigación que condujo
a la decisión cerrada al final de esta sección. No constituyen una orden de
repetir las pruebas ni una condición previa para implementar este plan. Los
resultados realmente observados y las variantes no ejecutadas figuran en
`history/delivery-concurrency-results.md`.

- Trazar desde la vista previa hasta la publicación qué datos fija cada
  delivery, qué bloqueos adquiere, en qué orden, cuándo los libera y qué
  ocurre si falla o se interrumpe. Distinguir coordinación dentro de un mismo
  directorio de estado, entre directorios distintos y frente a Git externo.
- Comprobar si la segunda delivery vuelve a leer el catálogo y el manifiesto
  del commit vigente, contrasta sus deltas, recalcula el alcance y las suites,
  y vuelve a comprobar confirmación y evidencia antes de actualizar la ref.
  La publicación condicional debe impedir escribir sobre un SHA ya obsoleto.
- En fixtures aislados, ejecutar dos deliveries con propuestas compatibles en
  paralelo y forzar el orden A/B. Comprobar que ambas pueden publicarse una sola
  vez, que el catálogo final contiene ambas aportaciones y que B se prepara
  sobre C1. Registrar SHAs, selecciones, intentos reutilizados y resultado.
- Repetir con cambios incompatibles: B debe conservar su trabajo y bloquearse
  con el conflicto identificable; no debe sobrescribir lo publicado por A ni
  alterar una proposal congelada sin review. Cubrir también un avance externo
  de specs entre la última preparación y el intento de publicación.
- Interrumpir o forzar el fallo antes, durante y después de publicar. Verificar
  que se libera el bloqueo o se detecta el estado pendiente, que una reanudación
  no publica sin confirmación y evidencia vigentes y que, si ya se publicó,
  reconoce el resultado sin aplicarlo de nuevo. Conservar índice, árbol y
  cambios locales, o bloquear de forma inspeccionable sin sobrescribirlos.
- Comparar las opciones con la evidencia: conservar el mecanismo actual;
  reforzar o delimitar la exclusión del cierre; o elegir otra coordinación si
  se demuestra necesaria. Describir esperas, recuperación, diagnósticos y coste.
  No afirmar pérdida de datos ni fallos de concurrencia sin reproducirlos.

### Diseño anterior de las pruebas

Preparar repositorios y estado nuevos en fixtures aislados, con dos deliveries
distintas, A y B, y sus propias propuestas, candidatos, evidencias y
confirmaciones explícitas. Fijar y registrar el catálogo inicial C0 y coordinar
dos procesos reales mediante puntos de sincronización de la prueba, para que
ambos preparen sobre C0 y A publique C1 antes de que B intente cerrar. Los
puntos de sincronización sirven para hacer reproducible el orden; no deben
sustituir las comprobaciones o la publicación reales del harness.

1. **Cambios compatibles.** Comprobar si B detecta C1, recalcula sobre él y
   conserva las aportaciones de A y B en el catálogo, el mapa y los registros de
   delivery. Observar si la selección de B cambia: si afecta a D01, debe parar
   hasta recibir una confirmación nueva; si no afecta, comprobar que puede
   continuar con la confirmación y evidencia aún aplicables. Comparar los
   intentos reutilizados con sus entradas, no solo el resultado final.
2. **Cambios incompatibles.** Preparar un conflicto de catálogo identificable
   que respete las precondiciones del harness y observar qué ocurre cuando B
   encuentra C1. Registrar el diagnóstico, dónde queda B, qué trabajo,
   respuestas, checkpoints y evidencia conserva, y si se crea algún finding o
   solo se indica la necesidad de `propose review`. Verificar que A permanece
   publicada, B no publica sobre información obsoleta y una task implementada
   no se reabre ni se modifica automáticamente.
3. **Revisión y continuación de B.** A partir del conflicto observado, examinar
   cómo se comunica a proposal review y qué información necesita quien decide
   la resolución. Evaluar la hipótesis de registrar un finding y asociarlo a
   las tasks afectadas, frente a usar el diagnóstico existente. Si la
   resolución exige adaptar código, estudiar la creación de nuevas tasks en
   review, conservando las implementadas y exigiendo aprobación y evidencia
   aplicables. No dar por hecho que todo conflicto exige código nuevo ni elegir
   aún dónde o cómo registrar el finding. Comprobar la continuación que permita
   el comportamiento vigente y anotar cualquier paso que no esté soportado.

Repetir la coordinación relevante con un mismo directorio de estado y con
directorios independientes sobre los mismos repositorios, indicando en cada
caso qué bloqueo comparten realmente. Además, provocar un avance externo de
specs entre preparación y publicación y ensayar interrupciones antes y después
de publicar. Registrar el punto exacto de cada interrupción y el resultado de
reanudar. Estas variantes permiten distinguir la protección del bloqueo local,
la actualización condicional de Git y la recuperación; ninguna prueba aislada
demuestra por sí sola la ausencia de todas las carreras posibles.

Para cada escenario guardar en el resumen los comandos o procedimiento, orden
observado, SHAs de specs y candidatos, selección presentada y confirmada,
diagnóstico, evidencia reutilizada o invalidada y estado final de ambas
deliveries. Una nueva vista previa por sí sola no autoriza a B, y la aprobación
de una task no autoriza publicar trabajo de otra sin su propia aprobación.

### Decisión acordada

**Decisión acordada:** conservar por ahora el mecanismo de coordinación actual,
sin añadir otro bloqueo. En los fixtures descritos en
`history/delivery-concurrency-results.md`, con estado compartido B esperó al cierre de
A y recalculó después; con estados independientes B bloqueó ante una ref Git
ocupada y, al reintentar tras A, recalculó y exigió una nueva confirmación.
El recálculo y la confirmación aplicable siguen siendo necesarios. La colisión
entre estados independientes puede requerir un reintento; estudiar si conviene
mejorar su diagnóstico cuando haya evidencia de que no resulta claro, sin
convertir esa mejora en un cambio de coordinación decidido ahora.

Las pruebas no demuestran la ausencia de todas las carreras. Entre sus límites
están la interrupción dentro de la actualización Git y el conflicto causado
directamente por dos deliveries incompatibles; consultar el informe para el
alcance y los detalles. Si aparece evidencia nueva de una carrera concreta,
revisar la decisión manteniendo el recálculo y la actualización condicional.

## 2. Finding y task plan

El piloto registró y resolvió un finding en proposal review, y comunicó la
decisión a la sesión de implementación; no se reescribió el texto del plan.
Se acuerda distinguir si la resolución cambia la proposal congelada y el estado
de la task afectada. Que un finding sea bloqueante determina si se puede
continuar con lo afectado mientras se resuelve, no si necesita review por sí
solo.

| Estado de T01 | La resolución no cambia la proposal | La resolución cambia la proposal |
| --- | --- | --- |
| Plan en preparación | Registrar la decisión e incorporarla al plan. | Hacer `propose review` y terminar el plan conforme a la nueva revisión. |
| `planned`, aún sin implementar | Ajustar el plan y los avances afectados, conservando lo que siga siendo aplicable. | Hacer `propose review`, volver a planificar T01 y reiniciar su implementación desde una base válida y limpia, descartando sus avances de código anteriores. |
| `implemented` | Si se necesita cambiar código, hacer `propose review` para añadir una task nueva. Conservar T01 y su evidencia histórica. | Hacer `propose review` para cambiar el acuerdo y añadir las tasks de adaptación necesarias. Conservar T01 y su evidencia histórica. |

El reinicio acordado para una T01 aún no implementada afectada por el cambio
parte de una base válida que incluya las dependencias necesarias ya
implementadas y aplicables. Si una dependencia necesaria todavía no está
implementada, T01 espera hasta disponer de una base válida. Si no tiene
dependencias, parte del commit de integración más reciente que sea válido para
la nueva revisión. Fijar esa base y replanificar y verificar T01 con la nueva
revisión y la decisión del finding antes de volver a implementarla. Un cambio
de proposal que no afecte a T01 no obliga por sí solo a reiniciarla.

El reinicio no implica borrar trabajo de otras tasks. Los avances descartados
no se recuperan como implementación de T01. No reabrir una task `implemented`.
Las aprobaciones y evidencias anteriores se mantienen como historial, pero no
acreditan automáticamente entradas nuevas; revalidar lo afectado antes de
continuar, integrar o entregar.

La petición de una nueva planificación incluye explícitamente el finding y su
decisión, con referencias a sus registros y a la revisión correspondiente de
la proposal, de modo que una sesión nueva no dependa de la conversación previa.
Cuando T01 se reinicia por un cambio de proposal, su plan se genera y verifica
de nuevo por completo. Si la proposal no cambia y T01 no se reinicia, se
revisan las partes del plan afectadas por la decisión.

La `propose review` identifica explícitamente las tasks afectadas y el motivo,
incluidas las dependientes cuando corresponda. Las tasks afectadas aún no
implementadas se reinician según el criterio anterior; las ya implementadas se
conservan y las no afectadas continúan.

Queda por concretar cómo se comprueba la validez de la base y se detectan
posibles omisiones en el alcance identificado. La auditoría posterior contrastará estas
decisiones con el comportamiento actual y propondrá pruebas en fixtures
aislados. No se presupone que el harness ya implemente este flujo.

### Cuestiones por concretar antes de implementar

- **Base y recuperación del reinicio:** si no puede acreditarse la procedencia
  o aprobación aplicable del trabajo que contiene la base, bloquear el reinicio,
  conservar el estado anterior y diagnosticar qué falta. Continuar cuando se
  disponga de una base válida y verificable. La transición de reinicio y
  recuperación se concreta más abajo.
- **Alcance de la review:** registrar la identidad de cada task/repo afectada,
  el motivo y la decisión. La review valora el impacto y el harness contrasta
  el alcance declarado con las diferencias estructurales disponibles, como
  tasks, dependencias, cases y contratos. Si detecta una discrepancia o no se
  puede determinar un impacto necesario, bloquear la continuación afectada y
  pedir que se complete la review. Las tasks identificadas como no afectadas
  pueden continuar. Estas comprobaciones no garantizan la detección de todos
  los impactos semánticos.
- **Revisión independiente:** el verificador recibe el plan, la revisión de la
  proposal y referencias fijadas al código relevante. Su respuesta identifica
  lo examinado y su conclusión. Si encuentra un cambio persistido no declarado
  o estados previos, transición o pruebas insuficientes, devuelve un finding;
  el plan afectado no se cierra hasta resolverlo y obtener una revisión
  aplicable. La validación estructural no garantiza detección semántica universal.

El formato concreto de versión, sus estados cuando no se disponga de metadatos
Git, las rutas protegidas por hooks y la integración con cada entorno se
concretarán al diseñar esas partes, sin reabrir las decisiones generales de
§3–5. Las opciones técnicas rutinarias no requieren una decisión previa de la
persona si respetan lo acordado.

### Transición de reinicio y recuperación

El reinicio se identifica por producto, proposal, task, repo y revisión de
proposal. Solo se aplica a una task no implementada marcada como afectada por
una review que cambia la proposal. No confundir la base de integración con los
commits de dependencias: una dependencia local aplicable puede estar
`implemented` sin estar integrada. Deben acreditarse su procedencia y evidencia;
su aprobación de integración se exige al integrar, no para desarrollar.

1. Fijar la revisión de proposal, la ref y el commit actuales de la task, el
   commit de integración y los commits implementados de sus dependencias. Si
   falta una dependencia, si no puede acreditarse la base o hay cambios locales
   que no puedan preservarse, bloquear con diagnóstico antes de mover ninguna
   ref. No limpiar automáticamente índice, árbol ni archivos sin seguimiento.
2. Preservar el commit anterior mediante una ref histórica identificada por la
   task, repo y revisión, sin sobrescribir snapshots anteriores. Esa ref es para
   inspección, no para reutilizar los avances descartados como implementación.
   Mantener accesibles findings, respuestas, checkpoints, intentos y aprobaciones
   históricos con sus entradas. Una ref Git solo conserva trabajo confirmado:
   ante cambios sin confirmar, bloquear hasta preservarlos de forma verificable
   o preparar un snapshot que conserve índice, árbol y archivos sin seguimiento
   sin modificarlos.
3. Preparar desde la base fijada un candidato limpio que incorpore los commits
   aplicables de las dependencias, sin incorporar los commits propios
   descartados de la task. Ante conflictos o base inválida, detenerse con
   diagnóstico y conservar el estado anterior y el trabajo de las demás tasks.
   Fijar finding, decisión y revisión como entradas de la nueva planificación y
   su verificación independiente.
4. Antes de activar el nuevo estado, comprobar de nuevo que proposal, ref de la
   task, integración y dependencias siguen siendo las fijadas; activar
   condicionalmente sobre el commit anterior sin sobrescribir avances
   concurrentes. Si cambia una entrada, conservar ambos estados y volver a
   preparar o bloquear. Generar y verificar el plan completo. Ninguna respuesta,
   checkpoint, intento o aprobación anterior sustituye la aprobación o
   evidencia aplicables al trabajo nuevo.

Registrar etapas y entradas fijadas de forma durable y consultable, incluidas
las identidades del snapshot anterior y del candidato nuevo. Al reanudar,
verificar refs y worktrees: reconocer una transición ya completada sin repetirla;
continuar solo con entradas vigentes; y bloquear para inspección ante estados
ambiguos o cambios no preservados. La coordinación debe cubrir otra sesión o
directorio de estado: un lock local no sustituye la actualización condicional
de Git.

**Criterios de aceptación puntuales:** con T02 con avances y T03 pendiente,
comprobar la espera; tras `implemented` de T03, comprobar base válida,
dependencia incorporada y ausencia del código descartado, manteniendo el estado
anterior consultable. Cubrir una task no afectada y otra ya implementada; cambios
locales sin confirmar; aprobación o procedencia insuficientes; avance de una
ref durante el reinicio; e interrupción y reanudación sin pérdida ni aplicación
duplicada. Confirmar que no se integra ni entrega con aprobación o evidencia
obsoletas. Usar fixtures aislados sin pretender demostrar todas las caídas.

### Datos persistidos en la revisión del plan

La revisión independiente del plan debe buscar expresamente cambios que afecten
a datos persistidos, incluidos los que no estén declarados en las fases. Cuando
identifique alguno, debe comprobar que el plan lo declara y describe los estados
previos admitidos, la transición y pruebas adecuadas con datos existentes;
informar de las omisiones y bloquear el cierre afectado hasta resolverlas.
Registrar la evidencia y el alcance revisado, sin presentar una declaración de
campos no vacíos como demostración de la calidad de las pruebas.

Se pueden estudiar avisos automáticos como ayuda adicional, sin presuponer que
puedan reconocer todos los cambios de datos en cualquier tecnología. El
comportamiento actual y los límites observados se describen en
`history/data-stacks-results.md`; esta responsabilidad de revisión queda pendiente de
implementar y comprobar con fixtures aislados.

## 3. Referencia informativa de versión del harness

Añadir a `product.yaml` un dato **informativo** que identifique la versión del
harness con la que se preparó o registró el producto. No bloquear operaciones
por diferencias de versión ni introducir un hook de enforcement ahora. Si más
adelante se necesita enforcement, se decidirá entonces.

Usar una versión legible del harness, por ejemplo `1.2.0`, distinguiendo la
versión declarada por el producto de la versión realmente ejecutada. Indicar
cuando el harness ejecutado contenga cambios locales sin publicar, de modo que
el número no se presente como identificación exacta. El SHA puede estudiarse
como dato adicional más adelante; por sí solo tampoco identifica esos cambios.
No
añadir una migración de registros anteriores por defecto: aplicar el punto de
partida acordado del plan previo y preservar manifiestos y checkouts existentes.

Actualizar el dato al preparar el producto o actualizar explícitamente su
configuración, no en cada ejecución del harness. Representa la versión usada
en esa preparación o actualización; la versión que se ejecuta posteriormente
puede ser distinta. Mostrar esa diferencia, cuando se consulte, como información
y no como motivo de bloqueo. Queda por concretar el formato del campo y cómo
identificar la versión y los cambios locales al implementarlo.

Cubrir el formato, la lectura desde el commit de specs correspondiente, la
visibilidad para la persona y la compatibilidad con manifiestos sin ese dato.
Una ausencia o diferencia debe seguir siendo informativa, sin impedir setup,
implementación ni delivery. Actualizar el modelo y las skills pertinentes junto
con los fixtures.

## 4. Hooks del harness

El inventario de migración de Batura preveía conservar avisos tempranos mediante
hooks adaptadores, compartiendo diagnósticos con el núcleo y manteniendo en
este las comprobaciones obligatorias. La comparación posterior documentó que
DSDD no tenía esos interceptores; las comprobaciones al ejecutar operaciones
no sustituyen el aviso en el momento de editar o iniciar una sesión. La ausencia
de hooks adaptados queda como trabajo pendiente, no como decisión de eliminarlos.

Estudiar los cuatro comportamientos de Batura para decidir su adaptación a un
harness genérico: protección antes de editar archivos, comprobación de comandos
de publicación, diagnóstico tras editar specs o deltas y aviso al iniciar o
reanudar una sesión. Decidir qué debe hacer cada uno, qué eventos y rutas cubre,
qué mensajes ofrece y si bloquea o solo informa. Las políticas propias de
Batura, como la atribución en commits, no se incorporan automáticamente a DSDD.

**Protección antes de editar — acordada.** Bloquear la edición directa por el
agente de archivos cuya protección esté claramente definida, incluidas las
copias de contratos y los archivos generados que deban escribirse mediante una
operación del harness. Indicar el motivo y la operación que corresponde usar.
No bloquear rutas dudosas sin haber definido antes la regla. Distinguir las
ediciones directas de las escrituras autorizadas del propio harness, y mantener
las comprobaciones obligatorias en el núcleo aunque el hook no se ejecute.
Concretar el inventario exacto de rutas y la identificación de escrituras
autorizadas al diseñar e implementar el adaptador.

**Validación tras editar — acordada.** Tras editar una spec o un delta, mostrar
diagnósticos relevantes y evitar repetir continuamente los ya comunicados.
Permitir que los borradores estén temporalmente incompletos; la validación del
núcleo sigue siendo obligatoria al cerrar la operación. Concretar qué ediciones
se observan y cómo se identifican y actualizan los diagnósticos al implementar.

**Inicio o reanudación de sesión — acordado.** Identificar el producto y mostrar
cómo consultar su estado. No ejecutar automáticamente `fetch` ni cargar el
estado completo en cada inicio o reanudación; el agente puede consultarlo cuando
lo necesite. Mantener el aviso ligero y aplicarlo donde el entorno soporte el
evento correspondiente.

**Comandos de publicación — acordado.** No trasladar el hook de Batura que
impide atribuciones a IA en commits, tags y PR: es una política específica de
Batura. Si más adelante se identifica otra protección que necesite interceptar
comandos, se definirá entonces su alcance y comportamiento.

Diseñar adaptadores para los entornos que soporten los eventos necesarios,
compartiendo la lógica y los diagnósticos del núcleo cuando corresponda. Los
hooks son apoyo temprano: saltarlos, desactivarlos o experimentar un fallo no
debe permitir eludir las comprobaciones obligatorias del harness. Estudiar la
instalación y actualización sin sobrescribir configuración existente y sin
suponer que todos los agentes tienen los mismos eventos. La versión declarada
en `product.yaml` sigue siendo informativa, sin hook de bloqueo por versión.

Definir pruebas aisladas para cada comportamiento acordado, incluidos activación,
diagnóstico, ausencia o fallo del hook y conservación de controles en el núcleo.
La compatibilidad real por agente se comprueba al final en §5. No se han
ejecutado esas pruebas ni se presupone que los hooks ya estén implementados.

## 5. Resumen del piloto y compatibilidad entre agentes

Conservar `docs/history/pilot-verification.md` como resumen de lo ejecutado, SHAs y
limitaciones. Por decisión del usuario no hace falta conservar los repositorios
temporales ni los informes detallados del piloto. Esta decisión no autoriza a
borrar otros datos ni a alterar el resumen existente; cualquier limpieza debe
identificar primero su alcance.

Dejar la compatibilidad **para el final**, una vez comprobado el funcionamiento
del harness. No repetir toda la batería funcional por cada agente. Preparar una
prueba pequeña por entorno que compruebe, según corresponda:

- Descubrimiento de skills e instrucciones y ejecución de los scripts auxiliares.
- Intercambio de una petición y su respuesta entre sesiones independientes,
  incluidas las entradas fijadas y el rechazo de respuestas no aplicables.
- Inventario de los hooks que realmente existen o se esperan en ese entorno,
  seguido de una comprobación de que se activan y producen el resultado previsto.
  No presuponer que todos los agentes soportan los mismos hooks.

Registrar agente y versión, entorno, resultado y limitaciones. El piloto de
OpenCode aporta evidencia para OpenCode, no para Codex o Claude Code. La
comprobación inicial abarcará OpenCode, Codex y Claude Code. La
verificación con Claude se había omitido por falta de cuota; antes de ejecutarla
comprobar si está disponible. Si un entorno no permite una comprobación,
registrarlo sin presentar la compatibilidad como acreditada.

## Orden de trabajo pendiente

1. Concretar las cuestiones de §2 que siguen abiertas e implementar los
   findings, el reinicio seguro de tasks afectadas y la revisión independiente
   de datos persistidos, con comprobaciones puntuales de sus garantías.
2. Concretar e implementar el dato informativo de versión de §3.
3. Concretar e implementar los hooks de §4 y comprobar sus comportamientos.
4. Verificar la compatibilidad acotada de §5 y actualizar el resumen de
   evidencia. No marcar completo ningún criterio que siga sin acreditarse.

La decisión de §1 está cerrada por ahora. No iniciar una nueva ronda general de
pruebas exploratorias; las comprobaciones necesarias para cada cambio se
ejecutarán en sesiones nuevas, con modelo económico y razonamiento bajo.
