# Checkpoint: riesgos de findings e impacto

Este checkpoint registra trabajo parcial en el checkout con cambios previos;
no sustituye el plan ni los informes históricos.

- Los IDs nuevos de findings usan UUID; cada escritura crea una ref propia.
  La consulta incluye archivos anteriores, nuevas refs y snapshots de reinicio,
  y bloquea cuando encuentra registros distintos con el mismo ID. No se ha
  probado aún creación simultánea ni recuperación completa entre procesos.
- Sin baseline, `untraced` es null. Evidence con commit verificable ancestro
  permite detectar cambios en la ruta citada; el alcance global sigue siendo
  desconocido. Las pruebas nuevas sustituyen lecturas Git por mocks y no prueban
  cadenas reales de renombrados ni selección completa.
- Pasaron `test_plan_risk_repairs.py` (2), `test_task_model.py` (9),
  `test_delivery_evidence.py` (6) y la prueba de workflow
  `test_existing_partial_catalog_and_finding_review`. Estas aserciones no
  demuestran exclusión concurrente, recuperación general ni cierre completo.
- En el checkpoint inicial seguía pendiente la exclusión de recursos entre
  directorios de estado y el resto de las fases, incluyendo Markdown/YAML,
  verificación automática de task, sprints, matriz editable y confirmación de
  cierre; los avances posteriores se registran abajo. No se ha acreditado el
  plan de extremo a extremo.

## Exclusión compartida de recursos

La autoridad de `exclusive` ahora es `/tmp/dsdd-suite-resources-<uid>`,
independiente del directorio de estado, para procesos cooperativos del mismo
usuario y host que compartan ese `/tmp`. Se ordenan los recursos para evitar
interbloqueos y se pasan los descriptores al proceso de suite. Una prueba con
dos procesos y dos estados verifica espera y liberación al terminar el
propietario; la batería de suites existente sigue pasando. Otra prueba ejecuta dos suites completas mediante `execute`, en procesos y
directorios de estado independientes, sobre un repositorio Git temporal.

No protege contra otros usuarios, hosts o contenedores con otro `/tmp`,
procesos que ignoren el protocolo ni eliminación de la autoridad mientras
se ejecuta una suite. La terminación abrupta de un runner puede dejar viva una
suite hija, que conserva el descriptor hasta terminar; un programa que lo
cierre o delegue trabajo en procesos que lo cierren queda fuera de la garantía.
No se ha acreditado la recuperación completa ni el resto del plan.

La ejecución general de `unittest discover -s tests` se interrumpió durante las
pruebas de workflow; no acredita el conjunto completo. Las pruebas focalizadas
`test_suite*.py`, `test_suite_resource_lock.py` y `test_plan_risk_repairs.py`
pasaron con el Python de `.venv`. Una primera ejecución con el Python global
falló porque no tiene PyYAML instalado; no se instalaron dependencias.

## Sprints: agrupación y estado

La proposal admite agrupaciones explícitas ordenadas por par task/repo, o una
agrupación implícita. La validación rechaza duplicados, omisiones y referencias
desconocidas; cambiar grupos requiere review sin reiniciar tasks por sí solo.
Status deriva preparación y commits de las integraciones y señala trabajo de
sprints posteriores integrado en el mismo repo. Las pruebas focalizadas cubren
identidad, cambios de agrupación y cancelación; un fixture Git con aprobación
real comprueba adelanto de S2 y que retirar la aprobación deja de acreditarlo.
Faltan pruebas más amplias de review y los avisos de push. Esto no completa la
fase de sprints.

## Findings en preparación y cierre

Los findings no bloqueantes pendientes ya no detienen la preparación y pruebas
de delivery; siguen bloqueando su publicación y se vuelven a consultar antes
de publicar. Los bloqueantes que afectan a tasks seleccionadas detienen la
preparación. Las decisiones `deferred` y `postponed` ya no resuelven el finding
en la comprobación de task ni en delivery. La detección de impacto de review
considera verificaciones eliminadas y contratos asociados a puntos anteriores.
Las pruebas focalizadas cubren las ramas con mocks y la lectura de findings
desde un repositorio Git temporal; la publicación frente a creación
concurrente de findings no está acreditada.

La prueba de workflow `test_empty_product_to_delivery_with_external_manual_verification`
pasó en un fixture aislado con la agrupación de sprints; no cubre los nuevos casos de
findings ni acredita el plan de extremo a extremo.

## Plan Markdown y revisión vinculada

`plan` exige Markdown junto al YAML y guarda ambos en el checkout de task. Los
encabezados `## Phase ID` deben corresponder a las fases YAML; el contexto
compartido, las fases y sus dependencias declaradas alimentan huellas de revisión.
Sin `review_depends_on`, se considera que la fase depende de todas las demás.
La revisión independiente recibe ambos artefactos y se conserva por fase;
implementación y verificación de evidencia comprueban el documento revisado.
Una transición nueva con plan histórico sin Markdown se bloquea sin alterar su
historial. El implementador recibe el Markdown como artefacto.

Un fixture Git y un intercambio de roles simulado comprueban cambio de una fase,
cambio compartido y composición de reviews. Pasaron además las pruebas de
huellas, hooks, verificación y el workflow de producto vacío a delivery con
fixtures adaptados. La ejecución de workflow comenzó antes del último ajuste
conservador de dependencias y de la comprobación adicional sobre el commit de
código; no acredita esos ajustes de extremo a extremo. El YAML aún conserva
narrativa estructurada y no se ha acreditado la transición general de
historiales o reviews encadenadas. Las fases restantes siguen abiertas.

## Contraste de implementación

Tras ejecutar las suites locales y resolver las verificaciones parciales, el
helper solicita al rol implementador un contraste de solo lectura contra el
Markdown y el commit probado. Exige review con fuentes, evidencia y conclusión,
y bloquea cambios detectados por Git, archivos devueltos o findings pendientes;
la comprobación de limpieza no detecta archivos ignorados.
La review queda vinculada al commit y al hash Markdown para las comprobaciones
de integración y delivery. Es una declaración del agente: no demuestra por
sí sola la completitud semántica, ni ejecuta pruebas indicadas solo en prosa.
El workflow de producto vacío a delivery pasó con este intercambio usando
repositorios temporales y respuestas de rol simuladas; no acredita la calidad
semántica de la revisión del agente ni todas las rutas de interrupción.

## Confirmación final y decisiones de resultados

Delivery presenta un token de cierre separado tras completar las comprobaciones;
`--confirm-close` debe ser otra acción y se vincula a la selección, puntos y
contratos aplicables, matriz y resultados de intentos vigentes. Antes de publicar
vuelve a comprobar la confirmación y la evidencia. La huella omite intentos
históricos ajenos y contratos no usados. Un fixture de workflow con repositorios
Git temporales comprobó que la confirmación de selección no publica y que un
token final incorrecto se rechaza. Otra ejecución pasó con una omisión
manual que cambió los resultados: el token anterior dejó de ser válido y el
nuevo permitió publicar. Las respuestas de rol del fixture son simuladas.

Se admiten resultados manuales bloqueados u omitidos con actor y motivo, sin
registrar nota de entorno, y aceptaciones de fallos concretos de proposal,
regresión o pruebas sin vínculo. No se convierte una omisión o fallo en aprobado;
la aceptación se aplica solo al intento e identidad correspondientes. Pruebas
focalizadas cubren esas reglas y los casos pendientes. `case_summary` agrupa los puntos por caso/plataforma y conserva el detalle;
la matriz editable y su protocolo de concurrencia siguen pendientes. La confirmación
entre estados independientes y las carreras con editores externos no están
acreditadas. No se acredita el cierre completo del plan.

La lectura de intentos completos también contrasta resultados contra informes
JUnit preservados y comprueba el log; un fixture altera resultados o log y
comprueba que el intento deja de considerarse completo.

## Continuación tras revisión independiente

Las partes de task requieren ahora vínculos a pruebas automáticas; una
validación manual de producto no se solicita para cerrar la task. Las fases
pueden añadir `test_links` y una task sin casos asignados necesita al menos uno.
Los planes históricos con partes solo manuales no acreditan una nueva
transición sin evidencia automática. El contraste `assess_plan` sigue siendo
una evaluación del agente, no una prueba semántica universal; la skill ya no
se contradice. El workflow de fixture con un caso de producto manual pasó
usando una suite automática para la contribución local del cliente.

Una review diferida cuenta como revisión de un finding no bloqueante para
cierre, pero no resuelve el finding; un finding bloqueante diferido sigue
bloqueando el trabajo afectado. Se añadieron tests para ambos casos.

La búsqueda de impacto recorre reviews encadenadas hasta la revisión fijada
por el plan; la incorporación de dependencias vuelve a comprobar su evidencia.
La activación de reinicio verifica base, refs de dependencia y snapshot en una
transacción Git y recupera un registro preparado sin repetir la operación.
Fixtures Git comprueban recuperación y una base que avanza antes de la
transacción; la validación de evidencia de dependencia tiene una prueba con
mock. No acreditan todas las interrupciones ni todas las carreras posibles.

La matriz editable se crea una sola vez en el checkout, con filas por
caso/plataforma y campos manuales; el helper no la reescribe. Los resultados
se guardan en snapshots inmutables separados y el output identifica el
snapshot vigente. Un marcador compartido bloquea otros directorios de estado
para esa delivery y conserva el diagnóstico tras interrupción. Los tests usan
procesos reales para dos estados y un editor externo; cambios detectados se
bloquean sin reemplazar el archivo. El helper vuelve a leer antes de publicar,
pero no puede impedir una edición externa no cooperativa después de esa última
lectura. Un cambio de selección que altere la estructura de la matriz queda
bloqueado para reconciliación; no existe todavía reconciliación automática ni
recuperación automática de la propiedad de otro estado. Los resultados
automáticos no se escriben directamente en el YAML editable, sino en el
snapshot indicado. Un workflow con repositorios Git temporales pasó editando
la matriz para omitir una comprobación, rechazando el token de cierre anterior
y confirmando el nuevo; las respuestas de rol son simuladas. Las pruebas no
acreditan todas las carreras de publicación.

Comprobación adicional: 47 pruebas dirigidas de matriz, resultados, confirmación,
findings, reinicio, trazabilidad, modelo de task, Markdown y exclusión pasaron
con bytecode deshabilitado. El fixture de trazabilidad usa Git real y dos
renombrados sin baseline: identifica el impacto mediante el SHA de Evidence,
pero conserva `untraced: null` para el alcance global desconocido. Una batería
general se inició aparte; sus resultados no se presuponen hasta que termine.

Los resultados de freeze, de sprint listo en status y de delivery completada
incluyen avisos agrupados por repo con remotos configurados; no conectan al
remoto ni hacen push. Un fixture Git comprueba la detección local del remoto.

Las operaciones CLI de plan, implementación y finding usan una exclusión por
ref de task compartida entre estados del mismo usuario/host. Dos procesos con
estados independientes crearon findings en Git temporal: ambos IDs y refs se
conservaron y una consulta posterior recuperó ambos. El fixture sustituye la
resolución de contexto y worktree, no los commits ni la consulta. Escritores
no cooperativos, hosts distintos o la retirada del directorio de locks quedan
fuera del alcance; no acredita toda variante de interrupción o recuperación.

Delivery conserva diagnósticos de referencias de código y mapa ausentes sin
bloquear solo por esas ausencias; la revisión estricta de specs no cambia.
Los diagnósticos se presentan y se incluyen en la confirmación final. Un fixture
Git verifica la ruta de evidencia ausente, una baseline inválida y una baseline
igual al candidato; las pruebas no demuestran inferencia semántica general.

## Recuperación al incorporar ediciones de matriz

La incorporación de decisiones usa un journal local con hashes y estados
anteriores y posteriores. Ante interrupción, reanuda si la matriz y el estado
son verificables; si la matriz cambió tras guardar decisiones, bloquea y
conserva el journal para inspección, sin asumir qué edición prevalece. Un
fixture termina un proceso inmediatamente después de escribir el estado y
comprueba la recuperación desde otro proceso; otra prueba altera el archivo
y comprueba el bloqueo y la preservación. No elimina la ventana de un editor
externo no cooperativo tras la comprobación final de publicación.

Un fixture Git adicional recrea un reinicio con un finding histórico en una
ref de snapshot y una decisión para ese ID; al crear otro finding, ambos se
recuperan y la decisión antigua no resuelve el nuevo. La resolución de
contexto y worktree de la creación está sustituida en el fixture; los commits,
refs y consulta son reales. Las entradas de mapa antiguas cuya ruta ya no
existe se conservan y producen diagnóstico, en lugar de eliminarse durante la
publicación; un fixture Git comprueba esa preservación.

Un workflow adicional con Git temporal y un proceso editor externo modificó la
matriz después de ejecutar las automáticas y antes de incorporarlas al resultado.
La operación se bloqueó, el archivo editado quedó intacto y no se publicó la
delivery. El punto de inserción del editor se controla con un hook de prueba;
no demuestra que todos los instantes de una carrera externa sean detectables.

Delivery intenta corregir una referencia de evidencia cuando Git identifica un
renombrado R100 único, el archivo añadido es idéntico byte a byte y no existe
otra alta con el mismo contenido. La corrección se presenta y se vincula a la
confirmación final; una coincidencia ambigua queda sin cambiar. Un fixture Git
comprueba el caso único, la ambigüedad y que no se modifique texto ajeno. Esto
no acredita resolución semántica general de trazas.

La batería general terminó con **130 pruebas, OK**. Se inició antes de los
últimos cambios de recuperación de matriz, referencias y pruebas de datos; no
acredita por sí sola el estado posterior. Para esos cambios se ejecutaron
pruebas dirigidas y el workflow de matriz, con las limitaciones señaladas arriba.

## Reconciliación de selección de matriz

La implementación crea una nueva generación cuando cambia la estructura de la
selección y conserva el archivo anterior y los resultados históricos. Solo
reconcilia automáticamente si las decisiones del archivo anterior ya se
habían incorporado; si hay ediciones pendientes, bloquea sin reemplazarlas.
Comprueba las generaciones anteriores para detectar ediciones tardías antes
de publicar. La nueva matriz deja vacíos sus campos manuales y el snapshot
muestra los resultados históricos que siguen siendo aplicables. La ejecución
de pruebas queda a cargo del otro agente, según la instrucción del usuario;
este cambio aún no se ha verificado. La ventana de edición externa posterior a
la última comprobación sigue existiendo.

Al refrescar la base de un plan, la implementación ahora comprueba que la
fusión conserve tanto YAML como Markdown antes de mover la rama, verifica
condicionalmente la base de integración y fija el commit resultante en la
solicitud al revisor. Este cambio de implementación queda pendiente de prueba
por el agente encargado de las comprobaciones.

La reconciliación también intenta recuperar primero un journal pendiente de la
generación anterior, antes de cambiar a la nueva. Si los datos no permiten
acreditar esa recuperación, conserva ambas versiones y bloquea. Este ajuste y
la generación de matrices siguen pendientes de verificación por el otro agente.

Al cambiar de generación, el helper conserva también una copia inmutable del
contenido anterior en el estado local. Si una edición tardía cambia el archivo
anterior, el diagnóstico identifica tanto el archivo editado como la copia de
referencia. La verificación de este comportamiento corresponde al otro agente.

La reconciliación de selección intenta incorporar primero las decisiones aún
no registradas con los candidatos, contratos y puntos fijados para la matriz
anterior. A continuación crea otra generación; un cambio de candidato relevante
también provoca esa transición. Si falta el contexto anterior, bloquea sin
adjudicar la decisión. Implementación no probada: el otro agente se encarga de
las comprobaciones solicitadas.

## Verificación de la reconciliación de matriz

Se añadieron 15 pruebas en `tests/test_delivery_matrix_reconciliation.py` y dos
escenarios en `tests/test_workflow.py`; pasaron también `test_delivery_matrix.py`
y `test_delivery_confirmation.py`. La batería general
`unittest discover -s tests` terminó con **157 pruebas, OK** (736 s) con
bytecode deshabilitado. Las pruebas cubren: nueva generación por cambio de forma,
candidato relevante, punto o contrato; resultados manuales aplicables solo por
su firma original; registro de ediciones y excepciones pendientes contra el
contexto anterior fijado; bloqueo si ese contexto falta o es ambiguo;
interrupción antes y después de registrar decisiones y antes y después de
cambiar la generación, con recuperación del journal e idempotencia; edición del
archivo activo en otro proceso durante la suite automática y cerca de publicar;
edición del archivo retirado en otro proceso y cerca de publicar; reutilización
del estado original tras rechazar otro estado; y separación de las
confirmaciones de selección y cierre, con caducidad de ambas ante un cambio de
candidato.

Una aserción antigua de `test_selection_change_blocks_without_destroying_manual_input`
esperaba el texto `changed`; el comportamiento ya bloqueaba y conservaba el
archivo, pero el diagnóstico nuevo dice `unrecorded decisions`. Se ajustó solo
la aserción.

Límite restante: un editor no cooperativo que escriba después de la última
comprobación de la matriz y antes o durante la publicación no es detectable. El
archivo editado se conserva, pero la entrega puede publicarse con la evidencia
anterior. Un marcador de propiedad truncado por una interrupción bloquea también
al estado original y requiere inspección manual; no existe recuperación
automática de la propiedad. Esto no acredita el cierre completo del plan.

