# Hogar en ControlAnts

El módulo `household` comparte la familia y la sesión de ControlAnts. Cada petición web obtiene la familia del perfil autenticado. Cada orden privada de Telegram comprueba la vinculación vigente, el usuario activo y su familia actual. La web y Nilo funcionan con Telegram desactivado.

## Arranque local

Desde la rama `feature/household-management` de ambos repositorios, usa el entorno habitual del proyecto y ejecuta en el backend:

```sh
python manage.py migrate
python manage.py runserver
```

La migración `household.0001_initial` depende de `core.0022_expense_financing_conversion`. Añade tablas para el hogar. En el frontend ejecuta `npm ci`, `npm run dev` y abre **Hogar** desde el menú.

## Telegram opcional

1. Crea un bot con BotFather. Configura `TELEGRAM_BOT_TOKEN` como secreto y `TELEGRAM_BOT_USERNAME` como nombre del bot en el entorno de Django y del trabajador. Para las fechas escritas en el chat, `HOUSEHOLD_TIME_ZONE` tiene el valor inicial `Europe/Madrid`.
2. Arranca un proceso independiente con `python manage.py household_telegram`, con acceso a la misma base de datos. Usa una instancia por bot. El trabajador consulta la API por HTTPS saliente. Un bot dedicado puede usar long polling sin registrar un webhook. Si reutilizas un bot con webhook, decide primero si quieres cambiar su integración existente.
3. En **Hogar → Nilo y Telegram**, cada miembro genera su propio enlace personal y pulsa **Iniciar** en el chat privado del bot. El enlace caduca en diez minutos y se consume una vez. Desde ese mismo panel se puede desvincular.
4. Crea un aviso cercano y comprueba su recepción. **Hecha** completa la tarea y **Posponer** la aplaza una hora. Un aviso asignado llega a la cuenta vinculada de su responsable. Un aviso sin asignar llega a los miembros vinculados del hogar. El trabajador debe seguir en ejecución para entregar avisos. Reintenta envíos fallidos con espera progresiva y guarda su estado. Si Telegram entrega un mensaje y se pierde la confirmación de red, el aviso puede repetirse. Confirmar una descongelación repetida conserva las cantidades correctas.

## Operaciones

| Ruta relativa a /api/household/ | Métodos | Función |
| --- | --- | --- |
| products/ y products/{id}/ | GET lista, POST alta, PATCH detalle | Existencias, unidades, ubicación y cantidad pendiente. PATCH exige la versión leída. |
| checkout/ | POST | Confirma varias líneas de compra y devuelve el justificante y el identificador de gasto. |
| tasks/ y tasks/{id}/ | GET lista, POST alta, PATCH detalle | Responsable opcional, estado y hora del aviso. Una tarea puede trasladar raciones concretas del congelador a la nevera al completarse. |
| watchlist/ y watchlist/{id}/ | GET lista, POST alta, PATCH detalle | Tipo, título, recomendación y estado de visionado. |
| command/ | POST | Recibe un mensaje y devuelve una respuesta determinista de Nilo. |
| telegram/ | GET, POST, DELETE | Estado de vinculación, emisión de enlace y desvinculación personal. |

Para una compra, cada línea lleva `product`, `quantity` y `version`. Una clave UUID `key` identifica la confirmación. El cuerpo puede incluir `existing_expense` o `new_expense` con `amount`, `date`, `category` y `description`. Omitir ambos actualiza solo el inventario. La operación es atómica. Un reintento idéntico devuelve el mismo justificante. Un cambio concurrente de existencias o reutilizar una clave con otro cuerpo devuelve HTTP 409. Al registrar un gasto nuevo, se usa el mismo servicio de creación de Gastos, con el usuario actual como pagador. Un gasto existente solo se vincula una vez.

**Ejemplos de chat**: `Lista`, `Inventario`, `Mis tareas`, `Apunta leche, 2 pan y huevos`, `Quita leche de la lista`, `Compré leche y 2 pan`, `Tarea montar la cama`, `Recuérdame mañana a las 9 sacar la basura`, `Recuérdame cada martes tirar el vidrio`, `Asignar 12 a usuario`, `Posponer 12 mañana a las 9`, `Ver serie Severance`. La compra por chat muestra la operación y pide `Confirmar compra N`. El borrador dura quince minutos y actualiza inventario y lista. Para introducir el importe del ticket o vincular un gasto, utiliza **Terminar compra** en la web.

**Fechas en lenguaje natural** (`household/natural.py`, sin dependencias de Django): `hoy`, `mañana`, `pasado mañana`, días de la semana, `el 15`, `15/01/2027`, `el 15 de enero`, `a las 9`, `a las 8 y media de la tarde`, `por la tarde`, `en 2 horas`, `dentro de 3 días`. Sin hora se usa las 9:00. Una hora suelta sin «de la mañana/tarde» toma el siguiente momento razonable (a las 15:00, «a las 6» son las 18:00). La respuesta siempre repite el día y la hora entendidos. `Recuérdame…`, `Avísame…` y `Aviso…` exigen fecha; `Tarea…` la acepta pero no la exige.

**Tareas que se repiten**: `repeat` admite `daily`, `weekly`, `monthly` y `yearly` (también «cada día», «cada martes», «cada mes», «cada año» por chat). Al marcar la tarea como hecha se crea la siguiente con la misma hora local (`schedule_next` en `household/tasks.py`); la hecha queda como historial. Los avisos de descongelación no se repiten. Las tareas tienen además `notes`.

**Borrado**: `DELETE /api/household/products/{id}/`, `tasks/{id}/` y `watchlist/{id}/`, siempre dentro de la familia.

**Inventario**: `min_stock` (al bajar de ese nivel el producto vuelve a la lista con lo que falta, salvo que la misma petición fije `wanted`), `expires_on` y `aisle` (pasillo o tienda, texto libre para agrupar la lista).

**Lista de la compra**: `Apunta` admite varios productos separados por comas, punto y coma, saltos de línea o «y», con o sin cantidad (`2 pan`, `dos de leche`). Sin cantidad, el producto queda en la lista con al menos una unidad y no suma más si ya estaba. `Compré` sigue la misma sintaxis: sin cantidad registra lo que pedía la lista (o una unidad) y guarda las líneas adicionales en `ShoppingDraft.extra`. Con cantidad, suma como antes. Un nombre que ya existe con «y» (`Sal y pimienta`) no se parte. Si un producto está en varias ubicaciones, se omite y la respuesta lo indica. Máximo 20 productos por mensaje. El análisis está en `household/shopping_list.py`.

**Notas de voz en Telegram**: el bot transcribe la nota y la trata igual que el mismo texto escrito, también como respuesta a **Añadir producto**. La respuesta empieza con lo que ha entendido. El audio se descarga de Telegram y se envía a `OPENAI_BASE_URL/audio/transcriptions` con `OPENAI_API_KEY` y el modelo `TELEGRAM_VOICE_MODEL` (por defecto `gpt-4o-mini-transcribe`; vacío desactiva la voz). No se guarda el audio. Límite: 90 segundos y 2 MB. El código está en `household/voice.py`.

Las compras se aplican en `household/shopping.py`, los traslados en `household/tasks.py` y las órdenes en `household/commands.py`. El adaptador Telegram llama a las mismas operaciones. El contrato financiero del asistente sigue en `core/assistant`. Los datos personales de enlace y el token del bot pertenecen al backend.

Ejecuta `python manage.py test` con PostgreSQL y `python manage.py makemigrations --check --dry-run`. Los casos de Hogar cubren familias distintas, meses cerrados, concurrencia real, fallos parciales, reintentos, descongelación y Telegram con transporte simulado.

## Tickets de compra

Una foto o un PDF del ticket pasa la compra al inventario, la quita de la lista y guarda el gasto. El archivo no se guarda: solo los datos leídos (`ReceiptScan`).

- **Entrada**: Telegram (foto o documento; mejor como archivo o PDF, porque Telegram comprime las fotos) o la web (`POST /api/household/receipts/`, campo `file`).
- **Lectura, de barato a caro** (`receipt_read.py`): PDF con texto → reglas de `receipt_parse.py`; foto o PDF escaneado → OCR local con `tesseract` y las mismas reglas; solo si las líneas **no suman el total impreso** se llama a la IA (texto si venía de un PDF, imagen reducida y en grises si era una foto). Esa suma de control es la que permite fiarse de una lectura sin IA.
- **Coste**: `RECEIPT_AI_MODEL` (por defecto `OPENAI_MODEL`; vacío = nunca IA) y `RECEIPT_AI_MONTHLY_LIMIT` (tickets con IA por familia y mes, 60 por defecto). El mismo archivo no se lee dos veces (huella SHA-256).
- **Aprendizaje** (`ReceiptAlias`): al confirmar se guarda «texto del ticket + tienda → producto» (o «no inventariar»). El siguiente ticket llega ya emparejado, y un texto casi idéntico (una letra mal leída) se reconoce igual. El emparejado nunca usa IA.
- **Confirmación** (`receipts.confirm`, una sola transacción): crea los productos nuevos, sube stock y baja la lista con `checkout`, crea un gasto por ticket (descripción = tienda), guarda último precio/tienda/fecha en cada producto y la huella tienda+fecha+total para avisar de tickets repetidos. Repetir la confirmación no duplica nada.
- **Categoría**: nunca se adivina por nombre; se propone la del último gasto con esa misma tienda y, si no hay, se pregunta.
- **API**: `GET receipts/` (pendientes de 3 días), `GET|DELETE receipts/<id>/`, `POST receipts/<id>/confirm/`. En Telegram el resumen lleva botones pegados al mensaje (`inline_keyboard`): una categoría por botón cuando no hay propuesta, o «Guardar» y «Solo el gasto» cuando la hay, y siempre «Descartar ticket». El trabajador recibe la pulsación como `callback_query` y la trata como la orden escrita: «Guardar ticket N [en Categoría | cat ID]», «Solo gasto ticket N», «Descartar ticket N». `callback_data` admite 64 bytes, por eso la categoría viaja por id.
- **Dependencias**: `pypdf`, `Pillow` y el binario `tesseract` con el idioma `spa` en el servidor.
- **Tiendas probadas**: Carrefour (PDF) y Lidl. Los ejemplos anonimizados están en `household/fixtures_receipts/` y se prueban sin base de datos con `python -m unittest household.test_receipt_parse`.

## Historial de precios

- Cada línea de ticket confirmada con producto e importe guarda un `PriceRecord` (producto, tienda, fecha, precio). En las líneas al peso («0,478 kg x 1,99 EUR/kg») el precio es por kilo (`per_kilo`) y se guardan los kilos; el stock sigue contando unidades enteras.
- `GET products/` añade `prices` a cada producto (`household/prices.py`): `stores`, el último precio por tienda de los últimos 12 meses, del más barato al más caro (máximo 4), y `change`, el % de cambio entre las dos últimas compras en la misma tienda, solo si es de al menos un 5 %.
- No hay pantalla propia: se ve en la fila del producto de Compra.

## Categoría propuesta

- `GET /api/expenses/suggest-category/?description=` devuelve `{category}`: la del último gasto de la familia con esa misma descripción (sin distinguir mayúsculas), o `null`. Nunca se adivina por el nombre.

## Tendencia de compras, sugerencias y avisos

- **Ritmo.** `household/rhythm_rules.py` calcula cada cuántos días se compra un producto con la mediana de los intervalos entre sus tickets (mínimo 3 compras en días distintos). `GET products/` añade `rhythm` (`{every, since}`) a los que ya toca reponer o comprobar.
- **En la app.** Compra muestra un bloque «Sugeridos» plegado: si no queda en casa, «Añadir»; si queda stock, pregunta «¿Queda?» (Queda → `PATCH products/<id>/ {checked_on}`, que aplaza la pregunta un tercio del ritmo; Se acabó → stock 0 y a la lista). Nunca cambia nada sin un toque.
- **Avisos por Telegram** (`household/digests.py`, desde el trabajador, cada 15 minutos): uno al llegar al 80 % del presupuesto del periodo y otro al 100 %; y un resumen los domingos desde las 10:00 con lo gastado y los productos que toca reponer, con botones «Apuntar X». `Notice` garantiza que cada aviso sale una vez por cuenta.
