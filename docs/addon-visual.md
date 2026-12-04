# Addon visual para DSDD

**Estado:** propuesta inicial.  
**Fecha:** 2 de diciembre de 2026.

## Objetivo

Crear un addon visual independiente de DSDD que permita observar el ciclo de desarrollo de un producto: en qué etapa se encuentra cada task, qué trabajo está bloqueado y qué operaciones registradas requieren intervención de una persona.

El addon consultará los datos de manera mecánica, refrescará la vista automáticamente y no utilizará modelos de IA ni consumirá tokens para su funcionamiento habitual. DSDD seguirá siendo la fuente de verdad.

## Principios

- **Independencia:** el addon tiene su propia configuración y ciclo de desarrollo; no forma parte del harness ni requiere modificarlo para alimentar la primera versión.
- **Solo lectura:** la interfaz es un monitor visual. No cambia estados, no aprueba planes ni ejecuta operaciones sobre las tasks.
- **Información verificable:** mostrar lo que se pueda obtener de las fuentes disponibles. Indicar cuándo la información falta, es antigua o no puede determinarse.
- **Separación de conceptos:** la etapa de una task, el estado de una operación y el resultado de sus verificaciones son información distinta.
- **Sin acoplamiento a un producto:** el addon debe funcionar con productos configurados por el usuario, sin asumir repositorios o tecnologías concretos.

## Organización del tablero

El tablero presenta una vista general del producto con tres dimensiones:

1. Una **swimlane por repositorio**.
2. Una **sub-swimlane por proposal** dentro de cada repositorio.
3. **Columnas por etapa**; cada task se sitúa en la intersección de su repositorio, proposal y etapa.

Ejemplo ilustrativo:

| Repositorio | Proposal | Pendiente | Planificación | Implementación | Integrada |
|---|---|---|---|---|---|
| server | Autenticación | T03 | | T01 | |
| server | Perfil | | T02 | | |
| web | Autenticación | | | T01 | |
| web | Perfil | T02 | | | |

Un repositorio sin tasks en las proposals activas no aparece en el tablero. Cada repositorio muestra únicamente las sub-swimlanes de las proposals que tengan tasks asignadas a él; no se crean filas vacías para otras proposals. Las columnas y agrupaciones definitivas se configurarán en el addon. Una task se identifica por **proposal + repositorio + ID de task**: `T01/server` y `T01/web` son tasks distintas, y un ID también puede repetirse en otra proposal.

### Información de las tarjetas

En la vista principal, cada tarjeta muestra siempre el ID y el título de la task; su posición indica repositorio, proposal y etapa. Muestra indicadores solo cuando sean relevantes y estén respaldados por información fiable: bloqueada o esperando al usuario. Un indicador específico de verificación fallida es opcional y queda fuera de los requisitos de la primera versión; se comprobará qué fallos registran una espera de intervención. Según la información realmente disponible, se podrá mostrar también:

- Proposal y repositorio de pertenencia.
- Fase del plan y progreso de fases.
- Dependencias.
- Bloqueos y hallazgos relevantes.
- Estado de las operaciones relacionadas.
- Información resumida de verificaciones y evidencias.
- Indicación de que se necesita la intervención del usuario y, si consta, el motivo.

La disposición debe seguir siendo visual y legible. La disponibilidad de cada dato se comprobará antes de comprometer su presentación; no debe inferirse información que no esté registrada.

## Visibilidad de proposals y tasks

- Las tasks aparecen en el tablero cuando su proposal está congelada; antes de ese momento no se muestran como tasks definitivas.
- Mientras se abre una proposal, el panel muestra su nombre y estado en una zona «Proposals en apertura» situada encima del tablero. Al congelarse desaparece de esa zona y aparecen sus tasks en las sub-swimlanes correspondientes. La fuente fiable que permite detectar la apertura queda pendiente de comprobación.
- Las tasks integradas permanecen visibles en su repositorio hasta que termina el deliver de la proposal, aunque ese repositorio ya haya terminado su parte. Cuando termina el deliver, desaparecen las sub-swimlanes de la proposal en todos los repositorios del tablero principal.

## Columnas acordadas

| Columna | Estados de DSDD |
|---|---|
| Pendiente | pending |
| Planificación | planning, draft |
| Planificada | planned |
| Implementación | implementing |
| Implementada | implemented |
| Integrada | integrated |
| Cancelada | cancelled |

Integrada significa que el trabajo de la task se ha incorporado con aprobación al candidato o rama de integración de su repositorio. La incorporación del delta al catálogo se realiza en el deliver. Las tasks canceladas permanecen visibles de forma discreta en la columna Cancelada hasta que se entrega la proposal.

## Estados y señales

El modelo de DSDD distingue estados de task, de operación y de intento de suite. Una task en implementación puede tener, a la vez, una operación bloqueada. En ese caso permanece en la columna de implementación y muestra un indicador de bloqueo.

Las columnas representan etapas y pueden agrupar estados técnicos. Los bloqueos, esperas, hallazgos y resultados de verificación son indicadores adicionales, no columnas obligatorias. Una ejecución finalizada no equivale por sí sola a una verificación superada, y una excepción aceptada no convierte un fallo en una prueba superada.

### Intervención del usuario

En la primera versión se pretende destacar las operaciones que DSDD registre como pendientes de un rol o decisión del usuario. Hay que comprobar qué flujos registran actualmente esa espera y si identifican el rol, el motivo y la task asociada.

El posible contador general de tareas esperando al usuario queda pendiente de decidir; la primera referencia visual acordada es la etiqueta en la tarjeta.

Como posible evolución, estudiar la detección de una sesión del agente que espera una respuesta aunque esa espera no esté registrada en DSDD. Esto requeriría relacionar sesión y task y obtener información fiable del entorno concreto. No se considera implementado ni universal; una sesión inactiva no debe interpretarse como una sesión esperando al usuario.

## Configuración del addon

El addon dispondrá de un fichero propio que permita declarar, como mínimo:

- Dónde se encuentra el producto o su repositorio de specs.
- Las columnas visibles, su orden y los estados de task agrupados en cada una.
- El intervalo de actualización, que será de 10 segundos por defecto y podrá configurarse.
- Las fuentes y mecanismos de lectura que se determinen viables durante el análisis.

El addon incluye una configuración predeterminada para DSDD con las columnas acordadas: inicialmente el usuario solo necesita indicar dónde está el producto. Los nombres, el orden y las agrupaciones podrán personalizarse. El formato y la ubicación del fichero quedan por diseñar. La configuración debe permitir adaptar la presentación sin obligar a reproducir en ella toda la lógica de DSDD. Cuando sea posible, el addon utilizará las consultas de solo lectura existentes, evitando duplicar reglas de negocio y mostrar estados incoherentes con el harness.

## Arquitectura inicial propuesta

- **Lector local:** componente, posiblemente en Python, que consulte las fuentes disponibles de DSDD y normalice los datos necesarios para el visor.
- **Servicio local:** mantiene una instantánea del estado y la actualiza periódicamente. El intervalo será configurable; el refresco por eventos puede evaluarse posteriormente.
- **Interfaz web local:** representa el tablero en un navegador, sin controles para modificar el trabajo.
- **Adaptadores futuros:** permiten mostrar la información en otros entornos sin vincular el núcleo a una interfaz concreta.

DSDD dispone de una consulta de estado en JSON mediante `workflow.py --root DOCS --json status`. Se investigará como posible fuente principal, junto con los registros de operaciones y otras fuentes de lectura. La existencia de la consulta no garantiza que contenga todos los datos deseados: hay que comprobar su salida real y el comportamiento de cada versión.

El visor mostrará cuándo se completó la última actualización. Si falla una lectura, conservará la última vista obtenida y mostrará un aviso visible con la hora de la última lectura correcta, indicando que los datos pueden estar desactualizados. Ante información incompleta o contradictoria, señalará que el estado es desconocido o está pendiente de actualizar, en lugar de atribuir una etapa sin evidencia.

## Interfaces e integraciones

La primera opción es una **web local**, independiente del entorno de desarrollo. Después se evaluará una extensión de **VS Code** para mostrar el panel dentro del workspace. También se podrán estudiar adaptadores para OpenCode, Claude Desktop y ChatGPT Desktop.

Las posibilidades de cada aplicación, la persistencia del panel, el acceso a datos locales y la actualización automática deben validarse por separado. Una interfaz disponible dentro de una conversación no implica que exista un panel lateral permanente. La detección del estado de las sesiones es una capacidad adicional y específica de cada entorno.

## Alcance de la primera versión

- Configurar y observar un producto DSDD cada vez. La compatibilidad con varios productos queda como posible evolución.
- Leer el estado disponible sin modificar el harness ni los repositorios del producto.
- Mostrar un tablero con swimlanes por repositorio, sub-swimlanes por proposal y columnas configurables por etapa.
- Representar de forma diferenciada el estado de la task, los bloqueos y las esperas registradas disponibles.
- Refrescar automáticamente, sin IA, e informar de errores y antigüedad de la información.
- Presentar los datos disponibles de cada task y su procedencia cuando sea viable.
- Mantener la interfaz preparada para una futura adaptación a VS Code.

## Fuera del alcance inicial

- Interactuar con tasks u operaciones desde el panel: cambios de estado, aprobaciones, ejecución de comandos o gestión del trabajo.
- Modificar DSDD o los productos para alimentar el addon.
- Usar IA para refrescar o interpretar el tablero.
- Implementar desde el principio integraciones para todos los entornos de agentes.
- Detectar todas las preguntas de las sesiones de agente sin una fuente fiable que las registre.
- Dar por disponibles detalles que no proporcionen las fuentes de datos actuales.

## Pasos preliminares

El siguiente paso inmediato es examinar las fuentes reales con fixtures aislados, prestando especial atención a la apertura de proposals y a la asociación de esperas de intervención con tasks.

1. **Examinar las fuentes reales:** comprobar la salida JSON de `status`, los registros de operaciones y las fuentes de planes, hallazgos y evidencias; identificar qué datos y esperas pueden obtenerse y relacionarse con cada task.
2. **Definir el modelo de lectura:** concretar identidad, campos, procedencia, estados, bloqueos y esperas; establecer cómo representar datos incompletos o contradictorios.
3. **Diseñar la configuración:** decidir el formato, las rutas de producto, las columnas y los mecanismos de lectura, evitando duplicar reglas complejas de DSDD.
4. **Validar la independencia y compatibilidad:** verificar que la lectura no modifica el harness ni los productos, y documentar las dependencias con la versión y el contrato de DSDD. Tener en cuenta el trabajo pendiente del harness y distinguir capacidades actuales de las planificadas.
5. **Construir y probar una primera versión:** implementar el lector, el refresco y la vista web con fixtures aislados; contrastar que el tablero refleja los datos de origen y gestiona errores.
6. **Evaluar integraciones posteriores:** estudiar primero VS Code y, por separado, la viabilidad de detectar sesiones esperando respuesta en cada entorno.

## Cuestiones por resolver

- Cómo detectar de forma fiable que se está abriendo una proposal.
- Qué campos están disponibles de manera fiable y cuáles deben omitirse o marcarse como desconocidos.
- Cómo identificar de forma inequívoca una espera del usuario y vincularla a una task.
- Si la consulta de estado existente cubre la información necesaria o hacen falta lecturas adicionales de solo lectura.
- Cómo versionar la compatibilidad del addon con cambios del contrato de DSDD.
- Qué mecanismo de integración y distribución utilizar para VS Code y otros entornos.
