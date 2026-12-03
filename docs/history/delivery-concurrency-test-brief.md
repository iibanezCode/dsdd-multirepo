# Encargo de pruebas: concurrencia y recuperación de delivery

## Ejecución y límites

Ejecutar este encargo en una **sesión nueva con un modelo económico y
razonamiento reducido**, según disponibilidad. Leer `AGENTS.md`,
`docs/follow-up-plan.md` §1 y D01 en `docs/remaining-work-plan.md`. Trabajar
solo con repositorios Git sintéticos y directorios de estado aislados; no
consultar productos reales ni ejecutar `dsdd-status` contra ellos. Preservar
todos los cambios del checkout y no modificar el código del harness. Los
scripts auxiliares de prueba y sus datos viven en el fixture temporal; guardar
únicamente un resumen de resultados en el repositorio.

Objetivo: obtener evidencia que permita decidir si hace falta cambiar la
coordinación de publicación. No implementar un bloqueo nuevo ni elegir una
política de findings durante este encargo. Si un escenario no puede construirse
sin saltar precondiciones, documentarlo como no acreditado.

## Siguiente sesión: únicamente escenario A

Recrear el fixture con `fixtures/delivery-concurrency/build.py` según
`docs/history/delivery-concurrency-fixture.md`, una vez por variante. El constructor
prepara selecciones confirmadas y suites, pero las entradas manuales todavía no
son evidencia registrada: aportar explícitamente el resultado sintético aplicable
en cada delivery siguiendo el flujo del harness. No tratar una vista previa
como confirmación ni modificar archivos de estado para fingirla.

Ejecutar solo A: primero con `state` compartido y después con
`state-independent-alpha` y `state-independent-beta`. Usar procesos reales y
barreras conforme a este encargo. Los candidatos individuales fijados por el
constructor son históricos; las puntas conjuntas antes de la primera delivery
contienen trabajo excluido y el control D06 las rechaza. Tras publicar A,
comprobar qué candidato acepta B y si las selecciones, confirmaciones, suites o
evidencias cambian. Si es necesaria una nueva confirmación, presentar la nueva
selección y confirmarla explícitamente antes de continuar. No asumir que B
podrá publicarse ni eludir D06 para conseguirlo.

Actualizar `docs/history/delivery-concurrency-results.md`, conservando el resultado
anterior y registrando para cada variante órdenes observados, selecciones,
SHAs, intentos, evidencia, estado final y limitaciones. Si una precondición
impide continuar, registrar el bloqueo y detener esa variante. No ejecutar B ni
C en esta sesión; sus procedimientos se revisarán después de conocer A.

## Evidencia existente y lo que no demuestra

- `tests/test_workflow.py::test_delivery_resumes_after_interruption_and_concurrent_specs_advance`
  intercepta la publicación, interrumpe antes, añade después un commit de specs
  no relacionado y reanuda. Comprueba el commit usado, un archivo local no
  rastreado, la entrega y una segunda reanudación. Es un avance secuencial,
  no dos deliveries simultáneas.
- `tests/test_workflow.py::test_delivery_recognizes_publication_after_interruption`
  interrumpe después de publicar y comprueba que las reanudaciones no vuelven
  a avanzar la ref. La interrupción es simulada en el proceso de prueba.
- `tests/test_git.py::test_interruption_after_checkout_update_blocks_without_overwriting`
  y `test_interruption_after_ref_publication_is_recognized_once` usan procesos
  separados y salida forzada en puntos de publicación Git. Cubren el helper
  Git, no un ciclo completo de dos deliveries.
- `tests/test_workflow.py::test_delivery_rejects_a_task_without_its_own_integration_approval`
  comprueba un caso concreto de aprobación por task. El resumen del piloto en
  `docs/history/pilot-verification.md` describe además un token de integración obsoleto.

No repetir toda la batería solo para establecer estos antecedentes. Revisar
sus aserciones al reutilizarlos y señalar qué ventanas no cubren.

## Preparación común

1. Crear un fixture nuevo con specs, repos de producto y estado nuevos. Fijar
   configuración, catálogo inicial C0, dos proposals, tasks, evidencias y
   candidatos válidos. Cada integración y cada delivery debe contar con su
   propia aprobación/confirmación explícita. Si hay trabajo de una proposal
   excluida de una delivery, respetar D06 y elegir candidatos válidos; no
   desactivar controles para hacer pasar el fixture.
2. Lanzar A y B como **procesos reales distintos**, con releases distintas.
   Usar barreras o señales con tiempos límite para observar puntos concretos;
   la instrumentación puede pausar el proceso, pero no sustituir el cálculo,
   los locks, las validaciones ni la publicación reales. Registrar cuándo cada
   proceso llegó a cada punto y terminar limpiamente cualquier proceso bloqueado.
3. Cubrir un directorio de estado compartido y, por separado, directorios de
   estado independientes sobre los mismos repos. Preparar en cada uno la
   evidencia y confirmación aplicables; no suponer que un segundo estado tiene
   acceso a los intentos guardados en el primero. Identificar qué locks son
   realmente compartidos. Si la infraestructura impide una variante, registrar
   el motivo sin simular que quedó probada.

## Escenarios y criterios observables

### A. Proposals compatibles

Preparar A y B contra C0; hacer que A publique C1 antes de que B intente
publicar con su preparación anterior. Además, observar una contención real en
el cierre, sin depender solo de un orden secuencial impuesto por la prueba.

- Verificar que B detecta el avance y vuelve a preparar contra la revisión
  vigente antes de publicar, o bloquea con diagnóstico si no puede hacerlo.
- Si la selección de B cambia en términos de D01, comprobar que no publica
  hasta nueva confirmación explícita; una vista previa no confirma. Si el
  cambio es ajeno al alcance, comprobar si conserva la confirmación aplicable.
  Si se renueva, hacerlo explícitamente en el fixture y registrar ambas selecciones.
- Si las demás precondiciones se satisfacen, comprobar que el catálogo y mapa
  finales incluyen ambas aportaciones y que existe un registro por delivery,
  sin aplicar dos veces cada cambio. Registrar SHAs C0, C1 y final, candidatos,
  intentos y cuáles se reutilizan con sus entradas aplicables.

### B. Conflicto de B

Construir, respetando las precondiciones, una situación donde B se preparó sobre
C0 y la publicación de A hace incompatible su delta. Si dos propuestas
congeladas incompatibles no pueden coexistir, investigar una secuencia válida
o un avance externo de specs que produzca la deriva; indicar exactamente qué
secuencia se ha conseguido. No alterar artificialmente el veredicto del
harness ni afirmar que se probó concurrencia A/B si solo se probó avance externo.

Comprobar el diagnóstico y la conservación de A, la proposal congelada, el
trabajo, respuestas, checkpoints y evidencia de B; registrar qué se observó y
qué no pudo observarse. Verificar que B no publica sobre la base obsoleta ni
reabre o modifica automáticamente tasks implementadas. Observar si se crea un
finding, si se indica `propose review` y cómo puede continuar B. No decidir en
esta prueba dónde debe registrarse un finding ni crear código correctivo por
defecto.

### C. Avance externo y recuperación

Provocar un avance externo real de specs en la ventana entre preparación y
publicación, sin sustituir el update condicional. Repetir con interrupciones
controladas antes y después de publicar; si se explora una interrupción durante
la actualización Git, especificar el punto exacto y el estado de recuperación.
Comparar con las pruebas existentes para evitar duplicados.

Comprobar ref, índice, árbol y archivos locales del fixture antes y después;
ante cambios superpuestos, se acepta un bloqueo inspeccionable sin
sobrescritura. Una reanudación previa a la publicación exige confirmación y
evidencia aplicables; una reanudación posterior reconoce el resultado sin
aplicarlo otra vez. Distinguir interrupciones reales de excepciones simuladas.

## Resultado que debe entregar la sesión

Crear o actualizar un resumen de resultados específico en `docs/`, sin alterar
el plan ni el código. Para cada variante: fecha, modelo y nivel de razonamiento
si son visibles, SHA del checkout y descripción identificable de cambios sin
commit, fixture y procedimiento reproducible, comandos, orden observado,
SHAs, selección y confirmación, intentos, diagnósticos, resultado y límite.
No incluir secretos ni exigir conservar el fixture temporal.

Clasificar cada resultado como **observado**, **fallido**, **no reproducido** o
**no ejecutado**, con evidencia verificable. Una aserción fallida demuestra el
resultado observado de ese fixture, no necesariamente una pérdida de datos o un
fallo general de concurrencia. Cerrar con una comparación de mecanismos y
riesgos observados para que la persona decida si conviene un bloqueo adicional.
