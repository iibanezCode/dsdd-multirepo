# Revisión de herencia de Batura: decisiones sobre plan y delivery

## Alcance y estado

Registro de la conversación del 3 de diciembre de 2026 sobre la comparación
de DSDD con Batura Quality 0.6.0. El objetivo es revisar las diferencias una a
una y decidir qué comportamiento se conserva, adapta o descarta. La presencia
de una regla en un plan anterior o en la implementación no demuestra por sí
sola que la persona la haya decidido.

Este documento recoge decisiones de comportamiento y cuestiones pendientes;
**no afirma que estén implementadas ni verificadas**. Los detalles técnicos y
las pruebas se concretarán después. No modifica ni sustituye por sí solo el
contrato vigente en `reference/data-model.md`.

Estas decisiones son posteriores a `remaining-work-plan.md` y
`follow-up-plan.md`. Donde haya conflicto, deben conciliarse explícitamente con
esos documentos y el modelo durante el diseño y la implementación; no reabrir
reglas que no entren en conflicto. En particular, conservar D01: la selección de
delivery y su confirmación son distintas, una vista previa no confirma, y los
cambios pertinentes requieren una nueva confirmación. La persona todavía no ha
decidido cómo se actualizarán los documentos anteriores.

La comparación usa Batura Quality 0.6.0 instalado y el árbol local de DSDD,
con cambios sin confirmar. El piloto documenta sesiones independientes reales
de OpenCode para un recorrido concreto; no acredita equivalencia completa con
Batura ni compatibilidad de los demás agentes. Los riesgos de implementación
identificados en la auditoría anterior son hallazgos por inspección, pendientes
de reproducción, salvo que su informe indique otra cosa.

## Decisiones sobre la organización

- Mantener un plan por task y repositorio, y una rama y worktree propios por
  task y repo. Esto permite trabajo paralelo en el mismo repositorio y una
  integración independiente por task.
- Mantener `dsdd-implement` como skill separada. En Batura la implementación se
  realiza siguiendo el plan auditado y detallado; no debe describirse como una
  skill independiente de implementación. Queda por precisar qué contexto y
  comprobaciones recibe `dsdd-implement` para seguir fielmente el plan.
- La verificación para dar una task por terminada busca dar confianza en que
  **se ha implementado lo planificado**. Debe poder realizarse
  automáticamente, no mediante comprobaciones manuales. Las validaciones de
  delivery tienen otra finalidad: comprobar que el producto respeta y cumple
  los casos de uso o validación. Sus pruebas manuales y omisiones decididas
  pertenecen a delivery. Concretar qué evidencia automática acredita el
  trabajo planificado de una task y cómo se relaciona con casos que después se
  comprueban en delivery, sin reducir ambos objetivos a la misma verificación
  ni trasladar automáticamente la omisión de delivery a la verificación local.
  Para finalizar la task se ejecutan las pruebas automáticas relevantes y el
  agente que implementa contrasta los cambios realizados con las fases del plan
  para detectar trabajo sin implementar. No se exige otra sesión independiente
  para esa comprobación; se mantiene la revisión independiente del plan antes
  de implementarlo. Conservar evidencia suficiente de ambas comprobaciones.
- Mantener DSDD funcional en local, sin exigir un remoto. Cuando haya remoto,
  avisar para hacer push al congelar una proposal, cuando un sprint esté listo
  para probar, al completar una delivery y al hacer un merge al catálogo. Si
  el merge y la finalización de delivery coinciden, se pueden comunicar juntos.
  El push no es automático y requiere indicación de la persona.
- No generar una presentación de proposal para clientes; la proposal sigue
  siendo el acuerdo de trabajo del producto. Prescindir de los campos de
  cliente. Tampoco generar por defecto un informe HTML final de calidad; la
  matriz y un resumen solicitado al agente bastan.
- Mantener enlaces explícitos entre casos y tests para identificar suite,
  repositorio, clase y nombre JUnit. Estudiar que el helper descubra y proponga
  enlaces a partir de IDs en nombres JUnit, con revisión cuando haya
  ambigüedad. El diseño, actualización y alcance del descubrimiento quedan
  pendientes; no afirmar que hoy exista.

## Planificación y verificación

- Usar un **Markdown como detalle del plan**: auditoría, decisiones,
  referencias al código, fases y regresión, para las sesiones de planificación
  e implementación. Mantener un YAML pequeño con identidad de la task, estado,
  referencias que necesita el helper y vínculo a la versión revisada del
  Markdown. Evitar duplicar el detalle. El helper debe comprobar que el
  documento implementado es el revisado. Quedan pendientes nombres, campos
  exactos y mecanismo concreto de vinculación y validación.
- Antes de definir fases, `dsdd-plan` hará una auditoría explícita del código
  relevante, ajustada al alcance de la task. El plan recogerá conclusiones y
  referencias.
- El agente propondrá con su motivo las decisiones que requieran criterio de
  la persona y registrará la decisión y sus consecuencias. No preguntará lo
  que se pueda resolver con el código o las convenciones del repo.
- Las fases indicarán dónde actuar y qué debe cambiar, mediante archivos,
  símbolos y líneas cuando sean útiles. No copiar extractos de código ni
  duplicar descripciones: las fases que compartan componentes podrán usar
  referencias comunes y señalar su relación. Las referencias deben ayudar a
  evitar exploraciones repetidas; al implementar hay que comprobar que siguen
  siendo aplicables.
- La auditoría considerará, cuando sean relevantes, los usos y llamadas
  afectados, tests, seguridad y protección, y cruces o dependencias entre
  fases. El plan conservará las conclusiones útiles sin duplicidades.
- Identificar casos de regresión y pruebas existentes afectadas, con
  referencias sin copiar su contenido. Conectar esa información con la
  selección de regresión de delivery; queda por diseñar cómo llega al helper.
- El verificador independiente recibirá una guía breve de comprobaciones
  aplicables, incluyendo código, impacto, tests, regresión, seguridad, datos y
  contratos. Identificará errores y lo que no pudo comprobar, con evidencia,
  sin repetir todo el plan ni rellenar categorías irrelevantes. Conservar las
  peticiones y referencias fijadas de DSDD; no presentar la revisión como
  garantía de detección universal.
- Para cambios de datos persistidos, examinar estados y versiones anteriores
  aplicables, orden de transiciones, preservación de datos y convenciones del
  repo; recoger la transición y las pruebas necesarias con datos existentes.
- Identificar consumidores externos conocidos o relevantes y registrar las
  decisiones de compatibilidad y coordinación necesarias, sin exigir una
  investigación ilimitada de consumidores desconocidos.
- Antes de implementar, si ha cambiado el código relevante desde el cierre,
  revalidar y actualizar solo las fases afectadas. Incluir en las referencias
  las dependencias relevantes conocidas; una detección por rutas no demuestra
  que se descubran todos los efectos semánticos. Si no hay cambios relevantes,
  no repetir toda la auditoría.

## Sprints

- Incorporar una solución ligera de sprints. Un sprint agrupa tasks de una
  **única proposal** para indicar un punto en el que se puede probar una parte
  de la funcionalidad en un entorno real, sin hacer una delivery completa ni
  ejecutar automáticamente sus validaciones.
- Al definir las tasks en `propose`, decidir si se usan varios sprints. Si no
  se divide, la proposal completa se considera un único bloque.
- El progreso se deriva del estado de las tasks. Se puede adelantar una task de
  un sprint posterior cuando sus dependencias lo permitan. Las tasks se
  integran progresivamente, cada una cuando esté lista y aprobada; no hay que
  esperar a que todas las del sprint estén listas para integrar.
- El sprint es simbólico y orientativo: el agente puede indicar cuándo sus
  tasks necesarias están integradas y el bloque está listo para probar, sin
  despliegue, validaciones de delivery, aprobación ni operación de cierre
  propias. No crear un registro específico de pruebas de sprint por defecto.
- El coste aún no está estimado con precisión. Habrá que adaptar al menos el
  modelo y validación de proposal, `propose`, la consulta de estado y tests;
  concretar cómo afecta una proposal review a la agrupación, preservando las
  reglas existentes de review y aprobación de integración.

## Delivery: selección y resultados

### Regresión y trazabilidad

- Los findings no bloqueantes pendientes de review no deben impedir preparar
  ni probar la delivery, pero todos los findings de las proposals seleccionadas
  deben estar revisados antes del cierre. Un finding bloqueante sigue
  deteniendo el trabajo afectado. Mantener las demás precondiciones aplicables.
- Los puntos manuales de casos de prioridad High se seleccionan por defecto
  aunque el módulo no esté tocado. Los puntos manuales de prioridad normal se
  seleccionan cuando la delivery toca su módulo y también cuando se identifique
  impacto en otro módulo. Los casos de la proposal y las comprobaciones
  automáticas aplicables siguen formando parte de la selección.
- Una decisión explícita puede omitir cualquier validación manual seleccionada,
  incluyendo High y casos nuevos o modificados de la proposal. Registrar quién
  lo decidió y el motivo; mostrarla como **omitida por decisión**, no aprobada.
  Por tanto, High se selecciona siempre por defecto, pero puede omitirse
  excepcionalmente. El formato y la granularidad de esa decisión quedan por
  diseñar.
- Cada cambio sin trazabilidad (`untraced`) debe investigarse para plantear
  cómo reducirlo. El agente puede corregir directamente referencias claras;
  consultará a la persona cuando la solución cambie comportamiento o alcance.
  Registrar lo que quede pendiente para revisarlo después. Un `untraced` no
  resuelto **no bloquea** la delivery.
- El agente intentará mantener referencias desde requisitos al código que los
  implementa, útiles para impacto y trazabilidad. Su ausencia tampoco bloquea
  la delivery; registrar las referencias pendientes.

### Matriz y ejecución

- La delivery nunca se cierra ni publica automáticamente solo por tener la
  selección confirmada y la evidencia disponible: requiere siempre una
  confirmación explícita de la persona después de las pruebas, para revisar
  el resultado final. Esta confirmación de cierre es distinta de la
  confirmación previa de la selección exigida por D01. El mecanismo de
  confirmación y sus entradas exactas se concretarán en el diseño. Antes de
  pedirla, el agente muestra un resumen breve de los resultados y señala
  expresamente las pruebas omitidas y los fallos aceptados; la matriz conserva
  el detalle completo.
- Preparar una matriz conjunta de comprobaciones esperadas y resultados en
  `release/<delivery>/` del checkout habitual del repo de specs, disponible
  durante las pruebas. Una vista previa no la crea. Preservar cambios existentes
  y, si el archivo o una edición no puede preservarse, bloquear con diagnóstico
  antes de escribir. Mostrará una fila por caso y plataforma, con
  estado agregado y acceso al detalle de puntos y pruebas. Los resultados
  automáticos proceden de las suites ejecutadas por DSDD.
- Un caso pasa cuando todas sus comprobaciones necesarias pasan; si alguna
  falla, figura como fallido; si ninguna falla y alguna está pendiente, figura
  como pendiente. Las omisiones explícitas se distinguen de los aprobados. Si
  unas comprobaciones pasan y otras se omiten, mostrar «verificado parcialmente
  · con omisión»; si todas se omiten, mostrar «omitido». El efecto en el cierre
  debe respetar las decisiones explícitas de omisión registradas.
- La persona podrá completar directamente los campos de resultados manuales de
  esa matriz YAML y avisar al agente para que los valide e incorpore. Si lo pide,
  el agente la guiará caso a caso, mostrando pasos y resultado esperado y
  registrando cada respuesta. No generar por defecto un guion o archivo
  adicional. Diseñar la validación del YAML, el historial y la actualización
  de resultados automáticos sin perder ediciones, con especial atención a
  cambios de selección y concurrencia.
- Permitir realizar las pruebas automáticas y manuales en cualquier orden,
  incluso de forma independiente, y reflejar el progreso de ambas.
- Al cambiar un candidato, el agente determina qué pruebas manuales deben
  repetirse y las marca pendientes, sin mostrar un diff ni pedir una decisión
  por cada una. Conservar historial y distinguir los resultados anteriores.
  Esto no sustituye la confirmación de la selección exigida por D01.
- Añadir resultado manual **bloqueada**, con motivo, distinto de fallida y
  pendiente de resolución. No pedir ni registrar una nota de entorno; la
  persona que ejecuta la prueba se ocupa de las condiciones necesarias.
- Al repetir una prueba manual, conservar automáticamente resultados anteriores;
  el último resultado aplicable es el vigente. Una prueba manual fallida no
  requiere crear un ticket.
- Al preparar la delivery, mostrar un resumen breve de comprobaciones
  automáticas, manuales y pendientes. El desglose por módulo se ofrece si se
  solicita.

### Fallos y suites automáticas

- La persona puede aceptar explícitamente un fallo conocido, manual o
  automático, tanto de la proposal como de regresión. El resultado permanece
  fallido; registrar quién lo aceptó y el motivo. El diseño debe contemplar
  también fallos automáticos sin vínculo a un caso, identificando con precisión
  la prueba y su intento. Esto cambia la regla anterior que solo permitía
  excepciones en regresión; reconciliar `remaining-work-plan.md` y el modelo.
- Una suite automática incompleta, una prueba automática pendiente o una suite
  sin pruebas ejecutadas bloquean la delivery. Aceptar un fallo conocido no
  cubre pruebas que no se ejecutaron. Conservar los controles actuales de
  identidad y evidencia aplicables.
- DSDD ejecuta las suites él mismo; no importar informes externos como evidencia
  de delivery. Se prescinde de soporte explícito e2e multirrepositorio; esto no
  equivale a decidir que se prohíba cualquier suite existente que use servicios
  externos.

## Seguimiento de la conversación

Se revisaron las dos tablas de la comparación de `plan` y, posteriormente, se
completó el contraste documental y estático de `deliver` recogido en
[history/contraste-delivery-batura.md](history/contraste-delivery-batura.md). El contraste
identifica tareas técnicas y fixtures pendientes; no demuestra equivalencia
universal ni ejecución real. No reabrir decisiones ya acordadas salvo conflicto
real o petición de la persona.

La persona aceptó los avisos de push al estar listo un sprint y al completarse
una delivery, y añadió la congelación de una proposal y el merge al catálogo.
