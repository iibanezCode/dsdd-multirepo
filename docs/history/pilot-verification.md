# Verificación de pilotos

## Piloto sintético (fixture)

El 1 de diciembre de 2026 se ejecutó el fixture
`WorkflowTests.test_new_product_shared_contract_and_finding_review` con tres
repositorios Git nuevos y estado independiente. El directorio conservado de
esa ejecución es `/private/tmp/dsdd-independent-pilot-71ldl1dr`; es temporal y
puede desaparecer al limpiarse el sistema.
El harness estaba en el checkout `4f98dad` con cambios locales de implementación
sin commit; ese SHA por sí solo no identifica el código ensayado.

- Commit de configuración de specs: `168f1f5b787c4e8aaebbf2df4ad0118e2a2c7b60`.
- Revisión congelada de la proposal: `2e65a419b59c6f604a97b68072db2503f8aa6e8a`.
- Candidato de server: `c4bd67f0cabcb155ca613d305300733dc5f6a1e7`.
- Candidato de client: `0dfa3c5fa182ce537dd7d1e6e9d163367af2400c`.
- Commit de delivery en specs: `2fa836976504f956c75edbab6220e1500ed1bca3`.
- Los intentos `1c814258ceaa4886` y `9f1bdbab2a4e4a6e` acreditaron por separado
  el contrato en server y client. En cada checkout aislado, cambiar el contrato
  a un valor incompatible hizo fallar su runner.
- La ejecución incluyó un finding y su revisión, cambio del actor, rechazo de
  la aprobación de integración anterior y una nueva aprobación. El registro
  `release/contract-release/release.yaml` contiene la selección confirmada,
  los resultados y el commit de configuración.
- Una consulta `validate` posterior sobre ese fixture devolvió `valid: true` y
  ninguna incidencia; no lanzó pruebas ni agentes.
- En un directorio de estado separado se volvió a enviar una respuesta simulada
  a la petición `plan-verifier` del piloto. El intercambio se guardó y el helper
  rechazó el mismo resultado tras alterar el artefacto fijado por hash.

En esta muestra, cada plan ocupa 1.842 bytes y el campo `verification_parts`
aporta 191 bytes al serializar el YAML con y sin ese campo. La consulta JSON
selectiva de `CORE-001` ocupa 346 bytes; el archivo completo del spec-module
ocupa 661 bytes. Son formatos y contenidos distintos, el catálogo sintético es
pequeño y la medición es en bytes, no en tokens ni en consumo real de modelo.
Una prueba separada con 50 requisitos y 750 casos sintéticos selecciona para
revisión únicamente un caso modificado y su requisito; no mide el coste de una
sesión de agente ni demuestra el rendimiento con catálogos de producto reales.

Esta ejecución usa respuestas de agentes y revisiones independientes simuladas
por el fixture. No acredita todavía el uso real de sesiones independientes ni
la verificación real de las skills en sesiones independientes de Codex. La
verificación en Claude Code se omite por indicación posterior del usuario. La disponibilidad del
directorio temporal tampoco sustituye a evidencia durable de un piloto real.

## Piloto real con sesiones OpenCode

El 1 de diciembre de 2026 se ejecutó un piloto nuevo desde repositorios y estado
vacíos en
`/private/var/folders/5r/jn4zj4ts61s7jhc5pz_jb1880000gn/T/opencode/dsdd-pilot-real-1`.
El directorio es temporal y puede desaparecer al limpiarse el sistema.

El harness estaba en el checkout `4f98dad8792fb3d9049aa3617e62cdd5d85ba5e8`
con los cambios locales de implementación todavía sin commit; ese SHA por sí
solo no identifica el código ensayado. Las rutas de PyYAML y del entorno de
pruebas son locales y contingentes, no dependencias del producto.

### Herramienta de las sesiones independientes

Los roles `plan-drafter`, `plan-verifier` e `implement` se ejecutaron en sesiones
OpenCode distintas y con contexto nuevo, no en la sesión que coordinaba el
piloto. No se usaron sesiones de Codex. La verificación en Claude Code se omite
por indicación del usuario. Por tanto, este piloto acredita el intercambio de
redacción y revisión en sesiones OpenCode realmente independientes; no acredita
Codex, Claude Code ni una revisión humana externa.

### Artefactos y SHAs

- Configuración inicial de specs: `06e93d9b60ef` (commit del repositorio docs).
- Base de integración de server y client: `a392735fa2c4a95c1de49ac124565fe20d8cbae4`.
- Contrato compartido congelado (`contracts/health.txt`):
  `f97d5911fef9a20e04143f100b6fb777118b8a1a`.
- Proposal congelada inicial: `ff3867c2f7e59f6eabc0d3bcb27114fcd6917a16`.
- Revisión tras el finding: `6e117b610cf4993c156d490d46b2cf30663e79cb`.
- Plan de server: borrador `d68eb0cf5f755b306d122cd7927beab2f2076507`,
  cierre verificado `d25b48e33c494e7ad2159f5ebba4fde3575e1ac3`.
- Plan de client: borrador `8c154441a7d9697e6a21556c4687155abc71247a`,
  cierre verificado `ffa788443ef160142260e51b9db45d592d301a8d`.
- Implementación de server: `912f96d` (código) y
  `7b2933121278403927070fc49db408ab587d1f63` (registro probado).
- Implementación de client: `2084e48` (código) y
  `1fd0b7d2ccd3be41d88c4c0e89ac21215dc2f8fc` (registro probado).
- Integración aprobada de server:
  `9bbb35f9d738f10e4c5f7953e3bb91c81735d044`.
- Integración aprobada de client:
  `31c1652d45637ce4eb22639933f76d5cec8f16e1`.
- Commit de publicación de la delivery en specs:
  `3c8a087d73749f2d3ff0a1eb988bfc8078ef445e`.
- Intentos de suite acreditados: server `c89ac69cfc824f9a`, client
  `ead628eac54f4fb1`.

### Recorrido ejecutado

- `setup` creó los repositorios docs, server y client y el estado independiente.
- Se congeló la proposal `pilot` con la task T01 duplicada por repositorio, el
  contrato `health` y los puntos automático `contract` y manual `journey` de
  `CORE-001`.
- Los planes de server y client se redactaron y verificaron en sesiones
  independientes. Ambos enlazan `default/Contract.test_shared` y la evidencia
  `CORE-R01` en la línea 1 de `server.py` y `client.py`.
- Se registró el finding bloqueante `server-T01-F01`: el plan no exigía que la
  prueba leyera el contrato fijado y un valor literal podía satisfacer el enlace.
  Se resolvió con `propose review` y la decisión de que la prueba lea
  `contracts/health.txt`; la propuesta se volvió a congelar y `status` dejó de
  mostrar el finding.
- Cada task se implementó en una sesión OpenCode independiente dentro de su
  worktree. El harness ejecutó después la suite y registró el commit probado.
  Los runners leen el contrato y producen `report.xml` con
  `classname="Contract" name="test_shared"`.
- La integración de server se preparó con un token, se invalidó el token con un
  commit de integración concurrente en `main`
  (`4b7f7fb626eaf5a0a79f15ad79a4556ddafca177`) y el intento con el token
  anterior fue rechazado con
  `The approval does not match the current source and destination commits`.
  Un token nuevo permitió integrar. La integración de client también exigió su
  propio token.
- La delivery `pilot-release` se presentó con `--preview` y se confirmó con el
  token de selección y el resultado manual `CORE-001/journey = passed`. El
  estado final fue `delivered`, sin blockers.

### Verificación posterior

- `release/pilot-release/release.yaml` contiene la selección confirmada, los
  candidatos, los dos intentos automáticos y la attestación manual del punto
  `journey`.
- `specs/CORE.md` publica `CORE-001` y `CORE-R01` con evidencia de ambos
  candidatos; `specs/_map.yaml` marca el módulo `CORE` como cerrado y
  `specs/_points.yaml` conserva los puntos y el contrato.
- `show.py CORE-001` y `show.py CORE-R01` devuelven el contenido publicado con
  la evidencia `client.py:1 · check` y `server.py:1 · check`.
- `validate` devolvió `valid: true`, sin diagnósticos ni acciones, y no lanzó
  pruebas ni agentes.
- En copias aisladas de cada candidato se cambió `contracts/health.txt` a
  `incompatible`; los dos runners fallaron con exit code 1 y un elemento
  `failure` en `report.xml`. El contrato es, por tanto, operante en ambos lados.
- La batería completa sobre el árbol final pasó 68 tests en 511,6 s con
  `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:... python3 -m unittest discover -s tests -v`.
  Incluye los casos nuevos de D06 (trabajo excluido transportado por
  cherry-pick/reescritura y procedencia insuficiente), interrupciones de
  delivery y setup, confirmación obsoleta y task sin aprobación propia.

### Limitaciones y criterios no acreditados

- El piloto usa un único módulo sintético (`CORE`), una task por repositorio y
  una suite estándar de Python; no demuestra comportamiento con productos
  reales, catálogos grandes ni suites costosas.
- El punto manual `journey` es una attestación registrada por el operador del
  piloto; no se automatizó una interfaz de dispositivo ni se capturó vídeo.
- El finding se resolvió en la propuesta y se comunicó a la sesión de
  implementación; el texto del plan no se volvió a redactar. El harness aceptó
  ejecutar el plan porque el `agreement` de la task no cambió al añadir la
  decisión. Es un comportamiento conocido, pero no equivale a demostrar que un
  agente que solo leyera el plan descubriera la decisión.
- No se probó la ejecución concurrente real de dos deliveries ni la pérdida de
  datos; solo se simuló un avance concurrente de `main` para invalidar un token.
- La evidencia vive en un directorio temporal y en el árbol local sin commit;
  no sustituye a un registro durable publicado.
- Siguen sin acreditarse los criterios del plan que dependan de productos
  reales, de Codex/Claude o de revisión humana independiente.
