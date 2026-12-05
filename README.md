# Agente de validación de facturas (UiPath)

Agente de IA para **cuentas por pagar**. Lee una factura de proveedor, la valida contra el ERP y decide qué hacer:

- **aprobar**: cumple todas las reglas;
- **escalar**: la revisa una persona;
- **rechazar**: no se puede pagar.

Está hecho con el **UiPath Python SDK** (`uipath-langchain`). Se publica en **Orchestrator** y puede ser un paso de un proceso de **Maestro**. Todos los datos son ficticios.

```
documento ──► extraer (IA) ──► validar (reglas + ERP) ──► decidir ──► aprobar / escalar / rechazar
               Claude vía         RUC, duplicados, IGV,      reglas        + traza auditable
               LLM Gateway        orden de compra (SQL)      deterministas
```

## Decisiones de diseño (IA responsable)

- **La IA solo lee el documento: no decide.** Clasifica el documento (factura, boleta, nota de crédito u otro) y extrae los campos. La decisión la toman reglas deterministas que se pueden auditar (`agente/validaciones.py`).
- **No inventa datos.** Si un campo no aparece, la IA devuelve `null` y la factura se escala; no se rellena con supuestos.
- **Revisión humana.** Lo dudoso se escala, no se aprueba:
  - no tiene orden de compra;
  - el monto difiere de la orden en más de 1 %;
  - el proveedor no está en el maestro;
  - el IGV no es el 18 %.
- **Protección de datos personales.** El RUC 10 de una persona natural contiene su DNI, así que en la traza sale enmascarado (`10******019`).
- **Trazabilidad.** Cada paso queda registrado con su hora, el modelo usado, las reglas que fallaron y el tiempo. Se imprime en los logs del job de Orchestrator.

## Reglas

| Regla | Si falla |
|---|---|
| El documento es una factura (no boleta, nota de crédito ni cotización) | rechazar |
| RUC válido (dígito verificador módulo 11 de SUNAT) | rechazar |
| Proveedor activo en el maestro | rechazar si está bloqueado; escalar si no existe |
| No está registrada antes (normaliza `F001-4521` = `F001-00004521`) | rechazar |
| Fecha no futura | rechazar |
| Subtotal + IGV = total | rechazar |
| IGV = 18 % del subtotal | escalar |
| Orden de compra: existe, es del mismo proveedor, está abierta, misma moneda y monto (±1 %) | rechazar si es de otro proveedor; escalar en los demás casos |

El maestro de proveedores, las órdenes de compra y las facturas registradas están en SQLite (`agente/datos.py`). En producción esas consultas irían contra SAP S/4HANA o SQL Server, por Integration Service o una API.

## Calidad

- **26 pruebas unitarias** de las reglas, el registro y la bitácora: `.venv\Scripts\python -m pytest -q`
- **Evals de UiPath:** 15 casos con 2 evaluadores, la decisión correcta y la clasificación correcta. **Resultado: 15/15 en los dos.** Los casos incluyen texto de OCR desordenado, duplicados escritos distinto, boleta, nota de crédito y cotización. Para correrlos:
  ```
  uipath eval agente-facturas evaluations/eval-sets/facturas.json --no-report --workers 4
  ```
- Los casos se regeneran con `python herramientas/generar_casos.py`, que crea `ejemplos/` y `evaluations/`.

## Correr en local (sin cuenta de UiPath)

Sin sesión de UiPath, la extracción usa Claude Code (`claude -p`) con tu suscripción.

```powershell
uv venv .venv; uv pip install --python .venv\Scripts\python.exe "uipath-langchain[bedrock]" pytest
.venv\Scripts\uipath run agente-facturas --file entrada.json
```

`entrada.json` tiene esta forma: `{"documento": "<texto de la factura>", "nombre_archivo": "x.txt"}`.

## Publicar en UiPath (Automation Cloud, plan Community gratis)

1. Crea la cuenta en https://cloud.uipath.com. La creas tú: es una cuenta personal.
2. `.venv\Scripts\uipath auth`: inicia sesión en el navegador y guarda `UIPATH_URL` y `UIPATH_ACCESS_TOKEN` en `.env`. Desde ahí la IA usa **Claude a través del LLM Gateway de UiPath**.
3. `.venv\Scripts\uipath list-models`: confirma que el modelo de `DEMO_MODELO` está disponible.
4. Vuelve a correr los evals, ahora con el modelo de UiPath, y pasa `--no-report` solo si no quieres subir los resultados.
5. `.venv\Scripts\uipath deploy --my-workspace`: empaqueta y publica en Orchestrator (My Workspace). El proceso se crea solo.
6. `.venv\Scripts\uipath invoke agente-facturas --file entrada.json`: corre el agente en un robot serverless de la nube.
   - También se puede ejecutar desde Orchestrator → Processes → agente-facturas → Start.
   - La salida y la traza quedan en el job.

**Probado el 2026-12-04:** el job en Orchestrator terminó *Successful* (versión 0.1.1). Con Claude vía el LLM Gateway, los evals dan **15/15** en decisión y en clasificación.

**Ojo con las dependencias:** la nube instala Python 3.14 y las versiones más nuevas de cada paquete. Con `opentelemetry-sdk` 1.46 o superior el SDK de UiPath falla al importar `LoggingHandler`. Por eso `pyproject.toml` fija las versiones probadas y se publica `uv.lock`.

## Bandeja de facturas: correo → agente → SQL Server → Action Center

El proceso `bandeja-facturas` (`bandeja.py`) lleva el agente a un flujo de punta a punta:

```
Gmail (PDF adjunto) ──► texto del PDF ──► agente ──┬─ aprobar  ──► se registra en SQL Server
                                                   ├─ rechazar ──► queda en la bitácora con el motivo
                                                   └─ escalar  ──► tarea en Action Center ──► analista
                                                                     Aprobar / Rechazar + comentario
siguiente pasada: lee las tareas completadas ──► si el analista aprobó, registra la factura
```

- **Correo:** lee por IMAP los correos de Gmail no leídos, con PDF adjunto y "factura" en el asunto. Al terminar, los marca como leídos y les pone la etiqueta *Facturas procesadas*. Las credenciales salen de un asset de Orchestrator de tipo **Credential** llamado `gmail-facturas`, con una contraseña de aplicación de Google. Nunca están en el código.
- **PDF:** las facturas electrónicas de SUNAT traen texto y se leen con `pypdf`. Un PDF escaneado, sin texto, se escala.
- **Base de datos:** SQL Server, base `facturas_demo` (`sql/crear_facturas_demo.sql`), con los proveedores, las órdenes de compra, las facturas registradas y una **bitácora** de cada decisión. Esa bitácora guarda también lo que decidió el analista y su comentario.
- **Action Center:** tarea de formulario con los datos que leyó la IA, los motivos y el texto del documento. Tiene los botones *Aprobar y registrar* y *Rechazar*, y el comentario es obligatorio.
- **Sin duplicados:** cada adjunto se procesa una sola vez (por Message-ID y nombre de archivo). Una factura aprobada queda registrada, así que si el proveedor la reenvía, el agente la rechaza por duplicada.

Para probar sin correo, puedes leer los PDF de una carpeta:

```powershell
sqlcmd -S .\SQLEXPRESS -E -C -i sql\crear_facturas_demo.sql
.venv\Scripts\python herramientas\generar_pdfs.py          # 6 facturas ficticias en ejemplos\pdf
.venv\Scripts\uipath run bandeja-facturas '{\"origen\": \"carpeta\", \"carpeta\": \"ejemplos/pdf\"}'
```

Variables en `.env`, solo para la laptop:
- `DEMO_BD_CONEXION`: cadena ODBC de SQL Server. Si está vacía, se usa SQLite en memoria.
- `UIPATH_FOLDER_KEY`: carpeta de Orchestrator donde se crean las tareas.
- `DEMO_ANALISTA`: a quién se le asigna la tarea.
- `GMAIL_USUARIO` y `GMAIL_CLAVE_APP`: alternativa al asset de credencial.

**Dónde corre:** el robot serverless de la nube no puede entrar a un SQL Server local. Por eso `bandeja-facturas` corre en un **robot unattended propio** (runtime *Local*, Robot 2026.10 o superior), instalado en la máquina que ve la base. El agente `agente-facturas` sigue corriendo en la nube con SQLite.

## Siguiente paso: Maestro y Document Understanding

- **Document Understanding:** para leer con OCR los PDF escaneados en vez de escalarlos.
- **Maestro:** para modelar el proceso en BPMN, con su tablero de tiempos y cuellos de botella. Así se ve el recorrido de cada factura, de la bandeja al pago.
