# Investigación acotada: reinicio, regresión y recursos

Fecha: 3 de diciembre de 2026. Código: checkout con HEAD `4f98dad8792fb3d9049aa3617e62cdd5d85ba5e8` **y cambios locales preexistentes**; el SHA no identifica por sí solo el código ejecutado. Se consultaron el plan de ejecución, su contraste y revisión, las secciones pertinentes del seguimiento y el modelo. El árbol ya tenía numerosos archivos modificados, eliminados y sin seguimiento; se conservaron. No se consultaron productos reales, instalaron hooks, alteraron configuración ni código del harness, hicieron commits en él o ejecutó una batería general.

## Procedimiento y límites comunes

Se creó `/tmp/dsdd_risks_probe.py` y se ejecutó:

```sh
PYTHONPATH=src .venv/bin/python /tmp/dsdd_risks_probe.py > /tmp/dsdd_risks_results.txt
```

El script y la salida están en temporales y pueden desaparecer; los SHA concretos siguientes corresponden a una ejecución y cambiarán al repetirla. El script crea con `TemporaryDirectory` dos repos Git, configura solo su identidad local, crea commits y worktrees de fixture y elimina el directorio al terminar. Las funciones DSDD, Git, ejecutor de suites y `Store.lock` son reales. Para acotar las precondiciones se construyeron objetos de producto/proposal/catálogo directamente: el primer experimento sustituye únicamente `task_context`; el segundo sustituye lectura de catálogo y puntos, carga/rebase de proposal, comprobación de planes candidatos y configuración de suites. Por tanto no acredita el flujo CLI completo, aprobación de proposal ni cierre de delivery. Las decisiones en memoria representan una decisión ya registrada, sin ejecutar el comando de review.

La primera invocación con `python` no arrancó porque no existe ese comando y `python3` carecía de PyYAML; se utilizó el entorno `.venv` existente, sin instalar dependencias. Se corrigió también el staging del renombrado en el script antes de la ejecución registrada.

## 1. Findings y reinicio

Procedimiento: crear T01/server con plan `planned` en su worktree; llamar `tasks.finding` para un finding bloqueante; añadir una decisión `deferred` referida a su ID; llamar `_restart_task` con review que afecta a T01; consultar `proposals.findings`, registrar un segundo finding bloqueante y consultar de nuevo y `tasks.blockers`. Luego crear otro `Store` y recuperar el worktree y ejecutar de nuevo `_restart_task` con ese estado. La revisión de propuesta, task y producto se suministró como fixture en memoria, no como revisión congelada de extremo a extremo.

Resultados observados:

- El primer finding, `server-T01-F01`, estaba en el commit `a22cef4411b4859db2a88446b399abde3a9de268`. Tras reiniciar, la consulta todavía lo devolvía gracias a `refs/dsdd/archived/demo/T01/server`. El snapshot `refs/dsdd/snapshots/demo/T01/server/<revision>/a22cef...` también apuntaba al commit anterior.
- El segundo finding recibió **el mismo ID** `server-T01-F01`, aunque tenía otro resumen, evidencia y source. La ref `archived` avanzó al nuevo commit `1faf67fd026ea66e0c908f93006bd01f336591f4`; la consulta devolvió solo el segundo. La decisión histórica sobre el primer ID coincidió con el segundo y `tasks.blockers` devolvió `[]` pese a que este último era bloqueante.
- El primer commit permanecía accesible mediante el snapshot, pero la consulta de findings lee integración, rama activa y refs `archived`, no snapshots. La ref `archived` es un único puntero mutable por task/repo, no un archivo acumulativo. El snapshot conserva el historial descartado para inspección, no lo incorpora a la consulta. La deduplicación por ID sobrescribe entradas. Estas funciones se comprobaron en código y en el fixture; no se ha probado recuperación automática del primer finding.
- Con otro directorio de estado, `_worktree` encontró el worktree existente y `_restart_task` devolvió el HEAD con el segundo finding, sin reiniciarlo de nuevo. Fue otra instancia de `Store` en el mismo proceso, no una sesión independiente ni una recuperación tras interrupción. En este caso el nuevo HEAD carecía del plan anterior; no se demuestra idempotencia general ni recuperación con checkpoints parciales.

**Valoración de diseño:** requiere resolver antes de implementar el flujo de reinicio/findings la identidad estable y global dentro de su ámbito, el acceso acumulativo al historial y la vinculación inequívoca de decisiones a findings. No basta con conservar snapshots para consulta ni con reutilizar el ID secuencial del archivo activo. No se ejecutaron variantes con varios findings previos, reviews encadenadas, decisiones reales persistidas en specs, worktree desaparecido ni procesos independientes.

## 2. Impacto, baseline y renombrados

Procedimiento: commit base `2d5bcd2d7419c50efa259fa9b8766475b981df27` con `old.py`; renombrar sin modificar contenido a `new.py` y crear candidato `377ea19f40b463d4708359689e6231d877187a2e`. `specs/_map.yaml` se confirmó en el repo temporal para cada baseline. Se ejecutaron `_impact` y `prepare` reales con catálogo y puntos controlados: un requisito `OTHER-R01` con Evidence opcional, un punto manual normal `OTHER-001/manual` en ese módulo y una proposal simulada que toca otro módulo `TOUCHED`. No había entradas de mapa, regresión en planes ni suites. La tabla recoge la selección resultante de ese fixture; no describe una delivery completa.

| Baseline server | Evidence | Rutas de diff | Impacto y selección manual | untraced |
| --- | --- | --- | --- | --- |
| Ausente | `server@2d5bcd... old.py:1` | No calculadas | Ninguno; punto no seleccionado | `[]` |
| Ausente | Sin Evidence ni SHA | No calculadas | Ninguno; punto no seleccionado | `[]` |
| `2d5bcd...` | `server@2d5bcd... old.py:1` | `old.py`, `new.py` | `OTHER-R01`; seleccionado por impacto del candidato | `new.py` |
| `2d5bcd...` | `server@2d5bcd... new.py:1` | `old.py`, `new.py` | `OTHER-R01`; seleccionado por impacto del candidato | `old.py` |
| Candidato `377ea1...` | `server@2d5bcd... old.py:1` | `[]` | Ninguno; punto no seleccionado | `[]` |

Sin baseline, el código no usa el SHA de Evidence para el diff: `untraced: []` representa **impacto desconocido**, no ausencia demostrada de cambios. El último caso sí compara el candidato consigo mismo y demuestra diff vacío para esos dos árboles. Con baseline anterior, `git.changed` usa `--no-renames`: expone ambas rutas y la coincidencia literal con cualquiera produce impacto, dejando la otra como untraced. La variante con Evidence de `new.py` y SHA anterior es una entrada sintética para comprobar la comparación literal; no demuestra que esa ruta existiera en ese SHA. No se probó seguimiento de una cadena de renombrados anteriores al baseline, baseline inválido, múltiples repos, ni inferencia semántica. Tampoco se verificaron aquí puntos High o del módulo tocado.

**Valoración de diseño:** el plan ya exige distinguir impacto desconocido de diff vacío y considerar Evidence y renombrados; esta reproducción confirma que esa definición debe concretarse antes de implementar la selección. Hay que decidir cómo obtener bases verificables, informar incertidumbre y tratar rutas históricas sin convertir `untraced` en bloqueo automático ni prometer detección semántica universal.

## 3. Exclusión de recursos de suites

Procedimiento: dos procesos Python independientes llaman `suites.execute` con nombres de suite distintos, mismo repo/candidato, `exclusive: shared` y JUnit real. El runner crea `<nombre>.entered`, espera `<nombre>.release` y escribe un informe válido. Primero A entra y espera; se inicia B y se espera a que su índice de intento conste `running`. Tras observar durante 0,3 s si B ha entrado, se libera A; se espera a B y se libera. Ambos procesos finalizaron con código 0 e intento `finished`, `complete: true`.

| Estado | Observación antes de liberar A | Orden observado |
| --- | --- | --- |
| Mismo directorio para A y B | B tenía intento `running`, pero no había entrado en su runner | A entra, se libera A, B entra, se libera B |
| Directorios independientes | B ya había entrado mientras A esperaba | A entra, B entra, se libera A y después B |

Se conservaron el ejecutor, los locks `flock`, checkouts aislados e informes reales. Los nombres de suite distintos evitan que el lease específico de una misma suite explique la exclusión observada. En el caso compartido, la ventana observada es acotada y no demuestra equidad ni ausencia de otras carreras; en estados distintos demuestra concurrencia en esta ejecución. `Store.lock` coloca el archivo bajo el directorio de estado, lo que explica el alcance observado. No se probaron máquinas distintas, sistemas de archivos de red, fallos de proceso ni recursos externos reales.

**Valoración de diseño:** si se pretende exclusión entre estados independientes, hace falta definir una autoridad o mecanismo compartido y sus límites antes de prometerla. El resultado no exige rediseñar por sí solo la coordinación de publicación de delivery: es una cuestión separada de acceso a recursos de suite.
