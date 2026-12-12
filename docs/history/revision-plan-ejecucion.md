# Revisión del plan de ejecución de planificación y delivery

## Alcance y conclusión

Revisión del 3 de diciembre de 2026 de `plan-ejecucion-plan-delivery.md`,
contrastada con `origen-plan-deliver-decisions.md`, los planes anteriores, el
modelo, código y tests actuales, y la documentación local del plugin de origen
0.6.0. Es una revisión de diseño y lectura de código: no se ejecutaron pruebas,
no se consultaron productos reales y no se modificó la implementación.

Nota posterior: el [contraste de delivery](contraste-delivery-origen.md)
completa los temas de Origen señalados abajo y corrige la afirmación de que un
finding necesariamente desaparece tras reiniciar. La
[investigación dirigida](investigacion-riesgos-delivery-resultados.md) posterior
reprodujo, con precondiciones simuladas acotadas, que un segundo finding recibe
el mismo ID tras reiniciar y una decisión anterior desactiva su bloqueo; el
primer commit sigue en el snapshot, pero la consulta devuelve solo el segundo.
Este documento conserva la
revisión realizada en su momento; las referencias a líneas del plan pueden
haber cambiado al reorganizarlo.

El plan recoge la mayor parte de las decisiones recientes y preserva D01, la
integración por task, el trabajo local, la confirmación final y la distinción
entre aprobado, fallido y omitido. **Aún no es suficientemente concreto para
implementarlo de extremo a extremo sin resolver los puntos de abajo.** Los
escenarios son riesgos deducidos del diseño y del código, no fallos aquí
reproducidos. Las propuestas técnicas no son decisiones del usuario.

## Hallazgos

### 1. La excepción de delivery no atraviesa necesariamente la implementación

El plan permite omitir cualquier comprobación manual de delivery y aceptar un
fallo manual o automático de una proposal (§ Delivery, «Estados» y «Fallos y
cierre»). Sin embargo, antes de llegar a delivery, `tasks.implement` exige que
la contribución manual local sea `passed` y que los enlaces automáticos locales
pasen (`src/dsdd/tasks.py:740–765`, `:791–793`). Integración y preparación de
delivery vuelven a verificar la evidencia local (`tasks.py:880–886`,
`deliver.py:125–135`).

Una comprobación local de task y una comprobación completa de delivery no son
necesariamente idénticas. Si una parte local obligatoria está pendiente o falla,
la task no llega a `implemented`, por lo que la excepción posterior de delivery
no desbloquea ese escenario. El plan señala que no cambia automáticamente el
contrato manual de implementación, pero no muestra este recorrido completo ni
sus límites. La aceptación de fallos de delivery sí puede funcionar cuando la
verificación local pasó y falla una comprobación posterior distinta.

**Decisión posterior de la persona:** la verificación para dar una task por
terminada busca dar confianza en que se ha implementado lo planificado y debe
poder realizarse automáticamente, no mediante comprobaciones manuales. Las
validaciones de delivery comprueban que el producto cumple los casos de uso o
validación; las omisiones manuales acordadas corresponden a esa etapa.
Concretar qué evidencia automática acredita el trabajo planificado y cómo se
relaciona con los casos de delivery; adaptar el contrato y el flujo local
actuales y probar ambas puertas de extremo a extremo. No reducir ambas
finalidades a la misma comprobación ni trasladar automáticamente una omisión
de delivery al resultado local de task. Además, se acordó ejecutar las pruebas
automáticas relevantes y que el agente que implementa contraste los cambios
con las fases del plan. No se exige una sesión independiente adicional para
esa comprobación; la revisión independiente del plan permanece.

### 2. La matriz editable todavía no tiene una autoridad y ubicación únicas

El plan sitúa `release/<delivery>/matrix.yaml` en un «espacio de trabajo de
delivery» del repo de specs (§ «Archivo y autoridad»), pero no determina la ruta
accesible a la persona, el ciclo de vida de ese worktree, la relación con el
checkout habitual ni cómo se descubre tras cambiar de sesión o directorio de
estado. Es significativo porque la persona pidió editar esa matriz directamente,
mientras D01 conserva una vista previa sin escrituras en repos de producto y el
checkout de specs puede contener cambios ajenos.

**Decisión posterior:** situar la matriz en `release/<delivery>/` del checkout
habitual de specs; la vista previa no la crea. Preservar los cambios existentes
y bloquear con diagnóstico antes de escribir si una colisión o edición no se
puede preservar. Sigue pendiente definir la transición de vista previa a
preparación, recuperación, lectura/escritura y publicación. Incluir pruebas con
checkout sucio, dos estados, reinicio de sesión y el mismo ID de delivery; no
crear una segunda matriz divergente silenciosamente.

### 3. Comparar hash y después reemplazar no es exclusión atómica

El plan propone comparar versión inmediatamente antes de reemplazar el YAML
y exige demostrar que se cubre la ventana de carrera (§ «Edición y
concurrencia»). Un editor externo puede escribir entre la comparación y el
reemplazo; `rename` atómico o una transacción de refs Git por sí solos no
constituyen un compare-and-swap sobre un archivo editable por procesos que no
cooperan. La propuesta reconoce la necesidad de demostrarlo, pero todavía no
concreta el mecanismo y no debe presentarse como garantía conseguida.

**Corrección propuesta:** elegir un protocolo implementable para preservar
ediciones externas e historial, definir su límite frente a editores que no
respeten locks y, si no se puede acreditar una actualización segura, detenerse
con ambas versiones accesibles. Probar con dos procesos y un editor simulado en
la ventana exacta de comprobación/escritura, además de recuperación.

### 4. Hash del Markdown y revisión selectiva necesitan reglas de composición

El plan indica que cualquier cambio de bytes invalida la revisión completa
(`plan-ejecucion-plan-delivery.md:15`) y también que solo se deben volver a
verificar las fases afectadas (`:18`). Esto puede hacerse, pero no está
definido cómo acreditar el nuevo hash del documento completo con revisiones
anteriores de fases no cambiadas. Los elementos compartidos —auditoría,
decisiones, referencias, dependencias y regresión— pueden afectar a varias
fases. Sin esa regla se corre el riesgo de bloquear toda edición o de aceptar
una revisión parcial que no cubre cambios compartidos.

**Corrección propuesta:** definir entradas y huellas por fase y contexto común,
qué cambios afectan a varias fases, cómo se conserva la evidencia anterior y
qué comprobación vincula el resultado compuesto al hash final. Ante alcance
incierto, revisar lo necesario. Cubrir edición de una fase, de una sección
compartida, cambio solo de formato y review de proposal con reinicio completo.

### 5. El plan deja los fallos previos de reinicio sin una salida verificable

La fase 2 dice «comprobar reinicio/findings» (`:42`), pero no enumera como
trabajo de resolución los hallazgos de la auditoría anterior: reviews
encadenadas que ocultan impactos pendientes; base/dependencias sin acreditación
suficiente; activación sin verificar todas las refs; recuperación parcial;
posibles problemas de findings históricos; y verificaciones eliminadas no
detectadas al derivar impacto. La ref archivada conserva inicialmente el
finding: no está demostrado que desaparezca después de reiniciar. Consultar el
contraste posterior para el alcance correcto. Son observaciones por inspección, no
reproducciones atribuidas a esta revisión.

**Corrección propuesta:** incorporar una fase de contraste dirigido con criterios
de aceptación específicos. Reproducir cada hipótesis cuando sea necesario,
corregir los fallos confirmados y documentar los límites; no dar por acabado el
reinicio por pasar solo el escenario feliz con T02/T03. Preservar el mecanismo
de coordinación de delivery acordado, salvo evidencia nueva de una carrera.

### 6. El checkpoint de sprint puede contener trabajo posterior

Se acordó permitir adelantar e integrar progresivamente tasks de sprints
posteriores. El plan declara un sprint listo cuando sus tasks necesarias están
integradas (`:23`), pero no describe qué versión se identifica para probar si
el HEAD de integración ya incluye código de otros sprints. Un aviso «listo»
podría interpretarse como una versión limitada al sprint cuando en realidad
incluye trabajo adicional.

**Corrección propuesta:** mantener el sprint simbólico y mostrar los commits
reales disponibles para probar, con una indicación clara del alcance adicional
cuando se conozca. No añadir una operación de cierre, rama especial ni
aprobación por sprint. Probar integración de S2 antes de finalizar S1 y
cancelación/revisión de tasks; no afirmar aislamiento que Git no proporciona.

### 7. Completar trazas durante preparación puede cambiar entradas fijadas

Se pide investigar los `untraced` y corregir referencias inequívocas, sin
bloquear por los pendientes (`:27`). Si una corrección cambia el catálogo o el
mapa del repo de specs, puede avanzar la base mientras se preparan matriz y
selección. También puede implicar un cambio de comportamiento acordado, que debe
pasar por review, no escribirse directamente en una proposal congelada.

**Corrección propuesta:** distinguir mejoras de trazabilidad permitidas de
cambios de comportamiento; fijar su publicación y orden respecto de la
preparación, releer specs y aplicar D01 si cambia una entrada de selección. La
ausencia de trazas no bloquea. Probar cambios de traza antes y después de
presentar o confirmar selección, sin editar una proposal congelada.

### 8. Falta precisar vínculos, resultados y excepciones al nivel correcto

El plan mantiene puntos internos y los agrupa por case/plataforma, pero no
detalla cómo editar una fila con varias verificaciones manuales, ni cómo
identificar una omisión o aceptación de fallo por punto/test sin extenderla a
otros. Tampoco especifica qué hacer con un fallo aceptado no vinculado a caso
en el resumen, ni cómo conservar y mostrar simultáneamente fallo aceptado,
pendientes y omisiones. La prioridad de fallo/pending del plan es útil, pero
por sí sola no acredita cada decisión.

**Corrección propuesta:** ejemplos de matriz con varias verificaciones del
mismo case/plataforma, IDs estables, edición de un solo punto, omisión con
actor/motivo y fallo automático sin enlace identificado por suite/test/intento.
El agregado no puede ocultar pendientes ni transformar un fallo aceptado en
aprobado. Los enlaces automáticos pendientes y suites incompletas siguen
bloqueando según decisión ya tomada.

### 9. El alcance temporal de la confirmación final no está completamente fijado

Se acordó confirmar el cierre después de las pruebas, mostrando resumen,
omisiones y fallos aceptados. El plan propone un hash de selección, matriz,
historial, decisiones y evidencia (`:37`), pero no concreta qué datos históricos
son materiales: añadir un intento antiguo o cambiar una fecha podría provocar
confirmaciones innecesarias; dejar fuera una aceptación u omisión sí sería
incorrecto. Tampoco detalla el orden entre lectura final de archivo editable,
confirmación, revalidación y publicación.

**Corrección propuesta:** definir una representación canónica de los resultados
y decisiones *aplicables* que se mostraron, sin incluir cambios históricos
ajenos. Probar que cambios materiales invalidan la confirmación final, que
cambios ajenos no la invalidan sin motivo, que la confirmación de selección D01
sigue separada y que una edición concurrente no se publique sin revalidación.

## Contraste adicional de delivery con Origen

- **Preparación, automáticas, manuales y cierre:** Origen las presenta como
  momentos separados y permite automáticas/manuales en cualquier orden. Las
  decisiones recientes piden independencia y confirmación explícita de cierre;
  no exigen copiar sesiones separadas ni commits intermedios. El plan refleja
  esa dirección, pero debe completar las reglas de concurrencia anteriores.
- **Retirar una proposal:** Origen permite retirarla, conservando resultados y
  advirtiendo si su código viaja. DSDD aplica D06 y bloquea historial excluido
  o cancelado incluso revertido. No asumir que una advertencia de Origen
  sustituye D06; el plan debe cubrir recálculo de selección, evidencia
  histórica y candidato válido cuando cambie el conjunto de proposals.
- **Findings:** Origen exige review de todos antes del cierre; DSDD comprueba
  findings sin decisión ya en preparación (`deliver.py:106–110`). El plan dice
  conservar el flujo, pero no cubre el caso de findings históricos tras
  reinicio. Decisión posterior: los findings no bloqueantes pendientes permiten
  preparar y probar, pero todos deben revisarse antes de cerrar; los bloqueantes
  detienen el trabajo afectado. Probar también el acceso a findings históricos.
- **Pendientes y forzado:** Origen permite ciertas entregas con verificaciones
  pendientes o `--force`. Aquí se acordó omisión explícita de cualquier manual,
  pero una automática pendiente/incompleta bloquea. El plan concilia esta
  diferencia; no importar el forzado general de Origen.
- **Referencias al código:** Origen las exige para requisitos cambiados; se
  acordó intentar mantenerlas sin bloquear su ausencia. La evidencia de
  ejecución de tests y las aprobaciones son cosas diferentes y no deben
  debilitarse por esa decisión.
- **Ramas, PR, informes y e2e:** Origen presupone remoto, PR, HTML y soporte
  e2e; las decisiones recientes mantienen local primero, avisos de push,
  prescinden de HTML e importación de informes, y no piden soporte e2e
  multirrepo. No inferir que se prohíban suites ordinarias con dependencias
  externas ni añadir automáticamente PR o despliegue.
- **Orden de suites:** Origen ejecuta repos en secuencia por recursos; DSDD
  tiene configuración de recursos exclusivos. El plan conserva suites y
  ejecución, pero no afirma ni prueba equivalencia general de coordinación de
  recursos. Antes de cambiarla, inspeccionar los locks existentes y probar
  solamente las variantes necesarias; no inventar una decisión de producto.
- **Versión de Origen:** la regla manual normal por módulo es un fallback para
  productos sin inventario, además del impacto por diff y plan; DSDD acordó
  incluir siempre módulo tocado y también impactos identificados. Es una
  decisión nueva deliberada, no una copia literal de Origen.

## Alcance de las pruebas y siguiente paso

El plan propone pruebas aisladas relevantes para selección, ediciones,
resultados, interrupción y D01, pero necesita incorporar explícitamente los
escenarios de esta revisión y contrastar las aserciones, no solo el total.
Concretar antes las garantías de archivo y los límites de la verificación local
frente a las decisiones de delivery. Revisar también el tratamiento del estado
histórico y la coordinación entre directorios de estado. Sin resolver esos
puntos, no presentar el plan como listo para ejecutar íntegramente.
