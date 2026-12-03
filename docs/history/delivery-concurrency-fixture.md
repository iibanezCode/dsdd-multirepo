# Fixture sintético para concurrencia de delivery

Fecha de validación: 2026-12-02 (Europe/Madrid). Checkout del harness: `4f98dad8792fb3d9049aa3617e62cdd5d85ba5e8`, con cambios previos sin commit en código, tests, skills y documentación; el SHA-256 de `git diff --binary` era `2052405b8746d014559450c0c6956a97d8c2de1b38d6f6b3a2e9e51a95c259e8` (no incluye archivos sin seguimiento). SHA-256 de `src/dsdd/deliver.py`: `ebac668355458aa7d10e81ab092035f1a2c1431b48c91aaebadf429389cf87fa`; de `git.py`: `fb4e6fc17c19adfe8b32d4a43c18b920243525e1f7287314f660559adc976582`; de `storage.py`: `8f99629a69e55aaf0d95e76e1985bff7f9c0bd0af969c86bd465416678c02b08`; de `tests/test_workflow.py`: `aca2903ec9669059caf4d7771cd92de4e70882badbadf144120c4ce6d30ea3c5`. Constructor validado: SHA-256 `4e297ce57a09bfaf955b666b775fd50e572fc972cb233b8b04f0aa9723f12629`. Modelo y razonamiento efectivos no son visibles para esta sesión.

## Recreación

Desde la raíz del harness y con su `.venv` y dependencias instaladas:

```sh
fixture_dir=$(mktemp -d /tmp/dsdd-concurrency.XXXXXX)
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src .venv/bin/python fixtures/delivery-concurrency/build.py "$fixture_dir"
cat "$fixture_dir/fixture.json"
```

El directorio debe estar vacío y dentro de un directorio temporal admitido; el constructor rechaza el checkout y destinos externos a las raíces temporales. No reutilizar un fixture de otra variante: ejecutar el constructor una vez por experimento. Los SHA, IDs y tiempos varían entre ejecuciones. El constructor depende intencionadamente de los helpers y respuestas de rol sintéticas de `tests/test_workflow.py` y de la versión local del harness; no es una API estable. Usa Git local y Python de la `.venv`, sin productos reales, secretos ni red. Los repos y estados generados son desechables y no deben añadirse al checkout. Su eliminación, una vez terminado el experimento, puede hacerse con `rm -rf "$fixture_dir"` tras comprobar que la variable conserva la ruta temporal creada.

Contiene `docs`, `server` y `client`, manifiesto versionado, contrato `health.txt` con copias y locks, dos suites independientes que comprueban el contenido del contrato y producen JUnit, y proposals congeladas `alpha` y `beta`. Cada proposal tiene tareas en ambos repos; `alpha/T02/server` depende de `alpha/T01/server`. Cada task se implementa y se integra con su propia aprobación del harness. Las dos propuestas tienen un punto compartido automatizado y otro manual. Las respuestas de rol y los archivos de código son sintéticos: sus resultados no acreditan comportamiento de un producto real.

El constructor integra primero alpha, guarda sus candidatos, vuelve a las bases sintéticas y realiza las integraciones aprobadas de beta. Después fusiona ambas historias en las ramas `main`, conservando los candidatos históricos como ancestros. Al fusionar, los locks difieren en la revisión de origen del mismo contenido; se conserva el lock de beta en la punta conjunta. Los candidatos históricos retienen su propio lock. No usar la punta conjunta para una delivery individual inicial: contiene trabajo excluido según D06.

`fixture.json` registra C0 (`specs`), bases, candidatos individuales y puntas conjuntas. `state` prepara ambas releases sobre un estado compartido; `state-independent-alpha` y `state-independent-beta` son copias separadas del estado de implementación, creadas antes de preparar las releases, sobre los mismos repos. Cada estado ejecuta su propia vista previa, confirmación y suites; los JSON `*-preview.json` y `*-blocked.json` registran resultados. Cada ejecución confirmada queda bloqueada únicamente por su punto manual pendiente, evitando publicar. Los archivos `alpha-manual.yaml` y `beta-manual.yaml` son entradas sintéticas disponibles para sesiones posteriores; todavía no son evidencia manual registrada. Las confirmaciones se vinculan a las selecciones presentadas y a `Synthetic owner`; una vista previa por sí sola no confirma.

## Comprobaciones y resultado observado

Se ejecutó el comando de construcción anterior en `/tmp/dsdd-concurrency-fixture-06`, con salida 0. En esa ejecución C0 fue `e57481fbf8359ddb9d95879dc8262e5a27cbf36a`. Candidatos:

| Proposal | server | client |
| --- | --- | --- |
| alpha | `c252350140633d12c58d7e29c811de606cf16fe9` | `8ee0f530ef34449e3642fe61d1c629559a0da30c` |
| beta | `69ce6c552f33d6c5f7c1759fe8a7bb46194718ab` | `1b8cc261d6268d002efb80f8b9a2521ac2084227` |

Para cada una de las cuatro preparaciones —alpha y beta en `state`, y cada una en su estado independiente— el único bloqueo fue `<PROPOSAL>-001/manual: pending`, el punto compartido pasó y ambas suites tenían intentos propios. Inspeccionando cada `delivery/*/selection.json`, `confirmed` existía y coincidía con `presented`; no se creó ningún registro `release/`. El constructor comprueba los bloqueos y presencia de intentos; los JSON y estados permiten inspeccionar resultados, aprobaciones y procedencia con más detalle.

Como control negativo D06 se ejecutó:

```sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/workflow.py --root "$fixture_dir/docs" --state-dir "$fixture_dir/state" --json deliver d06-check --propose alpha --preview
```

Sin candidatos explícitos usa las puntas conjuntas y terminó con código 3: `server: candidate history contains excluded or cancelled work beta/T01`. Las preparaciones individuales anteriores sí aceptaron los candidatos históricos seleccionados. Este control crea un intento de operación adicional en el estado; no se necesita para reconstruir el estado base y debe ejecutarse en una copia desechable si se requiere mantenerlo intacto.

## Límites para sesiones posteriores

No se ejecutaron A, B ni C, no hubo procesos delivery concurrentes ni avance externo, interrupción o publicación. El fixture no demuestra contención, recuperación ni compatibilidad de un conflicto B. Las entradas manuales no se han aplicado y deben representar una decisión explícita de la sesión que las use. La existencia de confirmaciones iniciales no autoriza a reutilizarlas si cambia la selección.

Los candidatos individuales excluyen la otra proposal en C0. Tras publicar una, la sesión posterior debe comprobar qué candidato y qué selección acepta el harness para la otra; escoger las puntas conjuntas puede cambiar candidatos y requerir nueva confirmación y evidencia. No se ha acreditado que la secuencia completa A llegue al catálogo final con ambos cambios. El conflicto de B requiere diseñar y demostrar una secuencia válida adicional. Las copias de estado utilizan rutas absolutas y están destinadas a permanecer junto a sus repos durante cada experimento; no son archivos portables ni sustituyen la preparación y confirmación separadas por estado. Las barreras, señales, controles de timeout y registros de orden descritos en el brief deben implementarse en la sesión que ejecute cada variante, sin sustituir el cálculo ni la publicación reales.
