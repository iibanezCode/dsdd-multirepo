# Matriz de cobertura y evidencia del harness

## Alcance y método

Inventario inicial de los criterios de `remaining-work-plan.md` §5–7 y de
`../.history/origen-migration.md`, contrastados con tests y el resumen del
piloto. Una referencia a un test identifica cobertura **candidata**: su nombre
o existencia no acredita todas las variantes del criterio. El resumen del
piloto informa de 68 tests aprobados, pero el árbol probado tenía cambios sin
commit y no permite identificar por completo el código ejecutado. No se ha
ejecutado ninguna prueba para elaborar esta matriz.

Actualización posterior: consultar los informes de
`history/delivery-concurrency-results.md`, `history/approval-provenance-results.md`,
`history/finding-dependencies-results.md`, `history/suites-evidence-results.md` y
`history/data-stacks-results.md` para los escenarios ejecutados después de la matriz
inicial. Los estados de las filas siguen siendo conservadores y deben leerse
junto a los límites específicos de esos informes.

Estados: **parcial** = hay evidencia o tests relevantes, sin demostrar todas
las variantes; **pendiente** = no consta evidencia suficiente identificada;
**decisión posterior** = el criterio antiguo ha sido sustituido o delimitado;
**por implementar** = capacidad acordada que no debe darse por existente.
No se declara acreditado un criterio completo sin revisar las aserciones y el
resultado concreto aplicable al árbol que se evalúe.

| Criterio o grupo de criterios del plan anterior | Estado y evidencia identificada | Pendiente de contrastar |
| --- | --- | --- |
| §5: modelo consultable, secciones citadas y rutas | Pendiente; `test_show.py` cubre consultas selectivas. | Todas las secciones citadas por skills, campos y rutas de los artefactos. |
| Alta repetida, vacío, suites, preservación de repos e índice | Parcial; `test_central_config.py` incluye preservación, errores y recuperación; piloto desde vacío en `history/pilot-verification.md`. | Idempotencia y variantes completas de repos existentes, instrucciones, runners y árboles sucios. |
| Vista previa, configuración fijada, suite ausente y selección de regresión | Parcial; `test_workflow.py` y `test_suites.py`. | Aserciones de lectura de commit, vista sin ejecución, suites ausentes y regresión desactivada. |
| Reutilización por suite, puntos, procedencia y enlaces explícitos | Parcial; `test_suites.py`, `test_verification.py`, `test_task_model.py`. | Dos suites con cambio de una sola, cambio de puntos y pruebas sin enlace explícito. |
| Reanudar implementación con configuración fijada y nueva verificación | Parcial; `test_implementation_pins_configuration_and_new_verification_adopts_changes`. | Comparar todas las entradas y evidencia retenida con el criterio de §5. |
| Delivery: avance de specs, alcance y confirmación inicial | Parcial; `test_delivery_resumes_after_interruption_and_concurrent_specs_advance` y piloto. | Comparar cada cambio de candidato, revisión, puntos, actor y cambio ajeno; verificar vista previa A/B y reanudación. |
| Delivery: añadir o retirar suite o cambiar definición efectiva | Pendiente de demostrar las variantes completas; hay pruebas de huellas en `test_suites.py`. | Nueva confirmación, diferencias visibles e invalidación selectiva de intentos, incluida suite sin puntos. |
| Tasks independientes por repo y case compartido | Parcial; `test_identity_dependencies_and_shared_case` y piloto de contrato. | Rechazos de asignación inválida y desarrollo independiente con todas las precondiciones. |
| Dependencias desde `implemented`, ciclos y orden de integración | Parcial; `test_dependency_can_develop_before_ordered_integration` y `test_task_model.py`. | Verificar variantes de ciclos, dependencias entre repos y aprobación propia en ambos sentidos. |
| Finding en dependencia y review con cambio de alcance o task nueva | Parcial; `test_review_incorporates_new_dependency_and_preserves_task_work`. | Contrastar ambas ramas del criterio antiguo con la decisión nueva de reiniciar trabajo afectado aún no implementado; no asumir que ya existe. |
| Finding no modifica proposal congelada | Parcial; `test_existing_partial_catalog_and_finding_review`. | Aserciones específicas de bloqueo y ausencia de modificaciones antes de review. |
| Aprobaciones y procedencia por task | Parcial; `test_delivery_rejects_a_task_without_its_own_integration_approval` y piloto de token obsoleto. | Ambas direcciones de integración, commits distintos, cambios de origen/destino y procedencia insuficiente. |
| Cancelación de dependencia incorporada | Parcial; tests de cancelación en `test_task_model.py`. | Flujo completo hasta integración y delivery, base válida y diagnóstico. |
| Case repartido entre tasks, enlaces parciales y checkpoints | Parcial; `test_automated_part_requires_own_explicit_link` y tests de agentes. | Todas las variantes de resultado y reanudación desde otra sesión con entradas obsoletas. |
| Coste de lectura selectiva y referencias | Parcial; el piloto registra bytes y una muestra sintética, no tokens reales. | No extrapolar a consumo real; decidir si es necesaria una medición adicional. |
| Contrato compartido y cambio incompatible | Parcial; `test_verification.py`, `test_new_product_shared_contract_and_finding_review` y piloto OpenCode. | Mantener el límite del fixture: un contrato y una suite Python. |
| Cambio de contrato tras `implemented` | Parcial; `test_contract_review_keeps_implemented_tasks_and_requires_adaptation`. | Aserciones completas de evidencia aplicable a todos los participantes. |
| D04: cambios de configuración, precondiciones y actor | Parcial; `test_central_config.py` y piloto. | Los cuatro cambios, propuestas/operaciones abiertas y aprobaciones del actor previo. |
| `validate` y suite renombrada o retirada | Pendiente de contrastar variantes completas. | Diagnóstico en catálogo y proposal, commit fijado y ausencia de ejecución. |
| Excepciones por prueba e intento y vínculos omitidos | Parcial; `test_delivery_evidence.py`. | Escenario conjunto productor fallido/consumidor omitido y excepción de intento anterior. |
| D06: trabajo excluido, revertido o plan retirado | Parcial; `test_delivery_history.py`; piloto informa de batería aprobada. | Historial revertido y eliminado, candidato válido alternativo y trabajo previamente entregado en combinación. |
| JUnit ausente, inválido, vacío, omitido o duplicado | Parcial; `test_junit.py`, `test_suites.py`, `test_delivery_evidence.py`. | Todas las variantes de duplicados normalizados e informes múltiples hasta cierre. |
| Interrupciones y publicación una sola vez | Parcial; `test_git.py`, `test_workflow.py`, `test_central_config.py`. | Ventanas adicionales y avance concurrente durante recuperación con confirmación/evidencia aplicables. |
| Regresión sin puntos, sin pruebas ejecutadas | Parcial; `test_empty_and_skipped_regression_suite_blocks`. | Reintento satisfactorio e informes múltiples con uno vacío y otro con resultados. |
| §6–7: piloto desde cero, contrato, finding y entrega | Parcial; `history/pilot-verification.md` documenta fixture y sesiones OpenCode. | No demuestra productos reales ni otros agentes; no atribuir a este piloto más alcance del registrado. |
| Sesiones independientes, skills, status y validate | Parcial; piloto OpenCode y `test_agents.py`; Codex y Claude pendientes. | Compatibilidad de los tres agentes al final, sin repetir toda la batería. |
| Catálogo grande y revalidación selectiva | Parcial; `test_large_catalog_revalidates_only_changed_case_and_requirement` y resumen del piloto. | Revisar aserciones y no confundir selección sintética con medida de coste real. |

## Contraste adicional con el inventario de Origen

| Área | Estado y decisión |
| --- | --- |
| Hooks y aviso temprano | Por implementar; decisiones en `follow-up-plan.md` §4. La política de atribución de Origen no se traslada. |
| Finding y task plan | Por implementar las decisiones nuevas de `follow-up-plan.md` §2; el piloto identifica la falta de incorporación explícita de la decisión al plan. |
| Concurrencia real de dos deliveries | Parcial; `history/delivery-concurrency-results.md` registra procesos reales, contención, recálculo y reintento, con límites explícitos. Se acordó conservar la coordinación actual. |
| Instrucciones de repo | Decisión posterior: preservar las existentes en setup; no reinstalar ni sustituir automáticamente por la disposición antigua. Ver `remaining-work-plan.md` §2 y §6. |
| Stacks y extractores | Parcial: `src/dsdd/inventory.py` identifica FastAPI, Next.js y Compose; hay fallback para otros stacks. No consta cobertura equivalente a cada guía de Origen. Determinar necesidades antes de añadir adaptadores. |
| Datos persistidos | Parcial: `skills/dsdd-plan/SKILL.md` y `tasks.py` exigen información cuando la fase declara cambios de datos. Queda por comprobar cómo se detecta la necesidad y la calidad de la verificación. |
| Catálogo, movimientos e IDs | Parcial; `test_catalog.py` cubre movimientos, reservas y duplicados. No se han contrastado todas las variantes históricas. |
| Findings archivados | Parcial; `proposals.findings` lee referencias activas y archivadas. Falta vincular pruebas concretas al recorrido completo. |
| HTML, cuestionarios, sprints y migración de formato anterior | Decisión posterior/documentada de retirada o sustitución; no recuperar automáticamente por comparación con Origen. |

## Ejecución futura y registro

Toda ejecución de pruebas se realizará en una **sesión nueva**, con un modelo
económico y razonamiento reducido según disponibilidad. Usar únicamente fixtures
aislados; no consultar productos reales ni ejecutar `dsdd-status` contra ellos.
Conservar los cambios existentes y no modificar producción durante la
investigación salvo encargo posterior explícito. La sesión debe registrar para
cada escenario: árbol o revisión probada y cambios locales relevantes,
procedimiento, comandos, resultado, evidencia, limitaciones y cualquier
comportamiento no reproducido. Mantener el resumen de resultados en el repo;
los fixtures temporales no tienen que conservarse.

Prioridad: (1) concurrencia y recuperación de delivery; (2) confirmaciones,
aprobaciones y procedencia; (3) findings y revisión, distinguiendo lo existente
de las nuevas decisiones; (4) demás huecos según riesgo. No repetir pruebas ya
acreditadas sin necesidad. Evaluar los resultados antes de elegir cambios de
diseño. Los hooks ya tienen pruebas de fixture; la activación real por agente
y la compatibilidad acotada se comprueban al final, sin presentarlas como
acreditadas antes de ejecutarlas.
