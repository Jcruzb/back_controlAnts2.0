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

**Ejemplos de chat**: `Lista`, `Inventario`, `Mis tareas`, `Apunta leche, 2 pan y huevos`, `Añade a la lista de la compra papel de cocina`, `Falta leche`, `Quita leche de la lista`, `Compré leche y 2 pan`, `Tarea montar la cama`, `Recuérdame mañana a las 9 sacar la basura`, `Recuérdame cada martes tirar el vidrio`, `Asignar 12 a usuario`, `Posponer 12 mañana a las 9`, `Ver serie Severance`. La compra por chat muestra la operación y pide `Confirmar compra N`. El borrador dura quince minutos y actualiza inventario y lista. Para introducir el importe del ticket o vincular un gasto, utiliza **Terminar compra** en la web.

**Fechas en lenguaje natural** (`household/natural.py`, sin dependencias de Django): `hoy`, `mañana`, `pasado mañana`, días de la semana, `el 15`, `15/01/2027`, `el 15 de enero`, `a las 9`, `a las 8 y media de la tarde`, `por la tarde`, `en 2 horas`, `dentro de 3 días`. Sin hora se usa las 9:00. Una hora suelta sin «de la mañana/tarde» toma el siguiente momento razonable (a las 15:00, «a las 6» son las 18:00). La respuesta siempre repite el día y la hora entendidos. `Recuérdame…`, `Avísame…` y `Aviso…` exigen fecha; `Tarea…` la acepta pero no la exige.

**Tareas que se repiten**: `repeat` admite `daily`, `weekly`, `monthly` y `yearly` (también «cada día», «cada martes», «cada mes», «cada año» por chat). Al marcar la tarea como hecha se crea la siguiente con la misma hora local (`schedule_next` en `household/tasks.py`); la hecha queda como historial. Los avisos de descongelación no se repiten. Las tareas tienen además `notes`.

**Borrado**: `DELETE /api/household/products/{id}/`, `tasks/{id}/` y `watchlist/{id}/`, siempre dentro de la familia.

**Inventario**: `min_stock` (al bajar de ese nivel el producto vuelve a la lista con lo que falta, salvo que la misma petición fije `wanted`), `expires_on` y `aisle` (sección del súper, o el pasillo o tienda que escriba la persona; agrupa la lista).

**Secciones del súper** (`household/section_rules.py`, sin Django): `SECTIONS` es la lista fija y ordenada que usa el frontend para ordenar la lista de la compra (Fruta y verdura, Panadería, Carne y pescado, Charcutería y quesos, Lácteos y huevos, Despensa, Bebidas, Congelados, Limpieza, Higiene, Bebé, Mascotas, Otros); cambiarla es cambiar el contrato. `section_for(nombre)` elige una por palabras clave, sin tildes y sin distinguir singular de plural: primero las palabras que mandan estén donde estén («congeladas», «bebé», «gato»), luego parejas que cambian el sentido («tomate frito» → Despensa, «papel cocina» → Limpieza, «papel higiénico» → Higiene) y, si no, la primera palabra reconocida («Pan de leche» → Panadería); el pescado en conserva («Sardinas en lata») va a Despensa; «Otros» si no sabe. Al **crear** un producto por cualquier vía (ticket, chat, API, traslado del congelador) con `aisle` vacío, `Product.save` lo rellena. «Otros» no se guarda: si la regla no reconoce el producto, `aisle` queda vacío (el frontend lo muestra como «Otros») y una mejora futura del diccionario podrá clasificarlo. Nunca se recalcula después: lo que la persona escribe, cambia o vacía a mano se respeta. La migración `0009_fill_sections` rellena los productos reconocidos que lo tenían vacío, sin tocar nada más. Para enseñarle un producto nuevo, añade la palabra a `WORDS`, `PHRASES` o `ANYWHERE` y un caso a `test_section_rules.py`.

**Lista de la compra**: `Apunta` admite varios productos separados por comas, punto y coma, saltos de línea o «y», con o sin cantidad (`2 pan`, `dos de leche`). Solo la cantidad inicial es cantidad: un número al final forma parte del nombre («pañales talla 4», «champú 2 en 1»). Sin cantidad, el producto queda en la lista con al menos una unidad y no suma más si ya estaba. `Compré` sigue la misma sintaxis: sin cantidad registra lo que pedía la lista (o una unidad) y guarda las líneas adicionales en `ShoppingDraft.extra`. Con cantidad, suma como antes. Un nombre que ya existe con «y» (`Sal y pimienta`) no se parte. Si un producto está en varias ubicaciones, se omite y la respuesta lo indica. Máximo 20 productos por mensaje. El análisis está en `household/shopping_list.py`.

**Órdenes de lista en lenguaje corriente** (`shopping_list.list_command`, regla pura): `Apunta…`, `Añade/Agrega/Anota…`, `Añade a la lista [de la compra] …`, `Pon en la lista …`, `Pon … en la lista`, `A la lista: …`, `Necesitamos…`, `Falta(n)…`, `Hay que comprar…`, `Compra…` apuntan; `Quita/Borra/Elimina/Tacha … [de la lista de la compra]` quita. La frase de la orden nunca se guarda como producto. «Pon», «mete» o «echa» solo valen si nombran la lista. El campo **Añadir a la lista** de la web y la respuesta a **Añadir producto** de Telegram anteponen `Apunta` a lo escrito: si la persona escribe ahí la frase entera («Agrega a la lista de compra papel cocina»), la orden repetida se quita igualmente, salvo que lo que quede sea el nombre exacto de un producto que ya existe. `Compré…` sigue siendo una compra y `Tarea comprar…` una tarea. Ante la duda no se apunta (mejor la ayuda que un producto basura):
- Un texto que acaba en importe («Anota taxi 12,30», «Compra leche 2,50 €») **nunca** es una orden de lista: en Telegram abre el borrador de gasto como siempre y en la web devuelve la ayuda.
- Una orden sin producto («Agrega a la lista de compra», «Apunta 12») responde «Dime qué quieres apuntar…»; los restos de la frase («de compra», «a la lista», un verbo suelto) nunca se guardan.
- `Necesito/Necesitamos`, `Falta(n)`, `Hace falta`, `Hay que comprar` y `Compra(r)` solo apuntan si lo que sigue parece un producto: como mucho 4 palabras por producto, sin cifras salvo la cantidad inicial, sin interrogación y sin empezar por un infinitivo ni por «que», «pagar», «mucho», «poco», «ayuda», «hecha»… («Necesito ayuda», «Falta poco», «Compra hecha» no apuntan). El cuándo del final no es parte del nombre: «Hay que comprar pan mañana» apunta «pan».
- «Anota/Apunta que …» y «Añade (una) tarea/aviso/gasto …» no son lista.
- «Anota: cita médico el lunes» (dos puntos y una palabra de tiempo) es una nota con fecha, no un producto.
- Una palabra con tilde nunca se toma por infinitivo («Falta azúcar», «Necesitamos kéfir» apuntan), salvo las acabadas en «-ír».
- Las reglas puras (`naming_rules`, `section_rules`, `list_command`) nunca lanzan con entradas vacías, `None`, solo símbolos o tipos que no sean texto.

**Notas de voz en Telegram**: el bot transcribe la nota y la trata igual que el mismo texto escrito, también como respuesta a **Añadir producto**. La respuesta empieza con lo que ha entendido. El audio se descarga de Telegram y se envía a `OPENAI_BASE_URL/audio/transcriptions` con `OPENAI_API_KEY` y el modelo `TELEGRAM_VOICE_MODEL` (por defecto `gpt-4o-mini-transcribe`; vacío desactiva la voz). No se guarda el audio. Límite: 90 segundos y 2 MB. El código está en `household/voice.py`.

Las compras se aplican en `household/shopping.py`, los traslados en `household/tasks.py` y las órdenes en `household/commands.py`. El adaptador Telegram llama a las mismas operaciones. El contrato financiero del asistente sigue en `core/assistant`. Los datos personales de enlace y el token del bot pertenecen al backend.

Ejecuta `python manage.py test` con PostgreSQL y `python manage.py makemigrations --check --dry-run`. Los casos de Hogar cubren familias distintas, meses cerrados, concurrencia real, fallos parciales, reintentos, descongelación y Telegram con transporte simulado.

## Tickets de compra

Una foto o un PDF del ticket pasa la compra al inventario, la quita de la lista y guarda el gasto. El archivo no se guarda: solo los datos leídos (`ReceiptScan`).

- **Entrada**: Telegram (foto o documento; mejor como archivo o PDF, porque Telegram comprime las fotos) o la web (`POST /api/household/receipts/`, campo `file`).
- **Lectura, de barato a caro** (`receipt_read.py`): PDF con texto → reglas de `receipt_parse.py`; foto o PDF escaneado → OCR local con `tesseract` y las mismas reglas; solo si las líneas **no suman el total impreso** se llama a la IA (texto si venía de un PDF, imagen reducida y en grises si era una foto). Esa suma de control es la que permite fiarse de una lectura sin IA.
- **Coste**: `RECEIPT_AI_MODEL` (por defecto `OPENAI_MODEL`; vacío = nunca IA) y `RECEIPT_AI_MONTHLY_LIMIT` (tickets con IA por familia y mes, 60 por defecto). El mismo archivo no se lee dos veces (huella SHA-256).
- **Aprendizaje** (`ReceiptAlias`): al confirmar se guarda «texto del ticket + tienda → producto» (o «no inventariar»). El siguiente ticket llega ya emparejado, y un texto casi idéntico (una letra mal leída) se reconoce igual. El emparejado nunca usa IA.
- **Nombres limpios** (`household/naming_rules.py`, sin Django ni IA):
  - *Tienda* (`store_name`): «LIDL SUPERMERCADOS S.A.U» → «Lidl», «CENTROS COMERCIALES CARREFOUR S.A.» → «Carrefour». Quita la forma societaria y las palabras genéricas; una tienda desconocida sin forma societaria se deja igual. `ReceiptScan.data` conserva el texto leído; la propuesta devuelve `store` limpio y la confirmación guarda la tienda limpia en el gasto, `last_store`, `PriceRecord` y la clave de los alias nuevos.
  - *Compatibilidad*: lo aprendido antes (alias con clave `normalize(tienda cruda)[:40]`, huellas de compra y gastos con la descripción antigua) **no se migra ni se reescribe**. `receipts.store_keys` busca por la clave nueva, luego por la antigua del propio ticket y luego por cualquier otra clave de alias de la familia que `store_name` reduzca a la misma tienda; si un texto está en varias, gana la nueva. La huella de ticket repetido se busca con esas mismas claves. `guess_category` toma el gasto más reciente con la tienda limpia o la cruda y, si no hay, uno cuya descripción sea otra forma del mismo nombre. El historial de precios (`prices.summary`) agrupa por `store_name(tienda)`, así que los precios antiguos y los nuevos de la misma tienda se comparan juntos.
  - *Producto* (`product_name`, lo que devuelve `suggested_name`): expande abreviaturas con los diccionarios `ABBREVIATIONS` y `GENDERED` («SEMIDESN» → semidesnatada, «MOL.» → molida, «S/LACT» → sin lactosa), quita gramos y recuentos («820G», «4X125G», «12H», «200UDS»), códigos y restos de marca blanca («CRF», «HACDO») y deja mayúscula inicial. Los formatos que distinguen un producto de otro —litros, cl, ml y kilos— se conservan normalizados al final («Coca-cola zero 2 L», «Leche semidesnatada 6x1 L», «Arroz 1 kg»), para no fundir tamaños distintos. Nunca devuelve vacío. Solo afecta a productos nuevos: los ya creados conservan su nombre y siguen llegando emparejados por su alias.
  - *Posibles duplicados*: cada línea `new` de la propuesta lleva `candidates: [{id, name}]` (0–3), productos del hogar que podrían ser el mismo (`similar_products`): comparten dos palabras clave —una puede ser sinónimo, «bebida» ≈ «leche» si además coincide «avena»— o el nombre corto está entero en el largo y empiezan igual («Leche» y «Leche semidesnatada sin lactosa»). «Papel cocina» y «Papel higiénico» no lo son. En líneas `learned` y `guess` la lista va vacía. Solo informa: no cambia `product`, `match` ni `keep`. Excepción visible: si el nombre limpio coincide exactamente con un producto que ya existe (se fundiría al confirmar), la línea llega como `guess` con ese producto, no como `new`.
- **Confirmación** (`receipts.confirm`, una sola transacción): crea los productos nuevos (con su sección del súper), sube stock y baja la lista con `checkout`, crea un gasto por ticket (descripción = tienda limpia), guarda último precio/tienda/fecha en cada producto y la huella tienda+fecha+total para avisar de tickets repetidos. Repetir la confirmación no duplica nada.
- **Categoría**: nunca se adivina por nombre; se propone la del último gasto con esa misma tienda y, si no hay, se pregunta.
- **API**: `GET receipts/` (pendientes de 3 días), `GET|DELETE receipts/<id>/`, `POST receipts/<id>/confirm/`. En Telegram el resumen lleva botones pegados al mensaje (`inline_keyboard`): una categoría por botón cuando no hay propuesta, o «Guardar» y «Solo el gasto» cuando la hay, y siempre «Descartar ticket». El trabajador recibe la pulsación como `callback_query` y la trata como la orden escrita: «Guardar ticket N [en Categoría | cat ID]», «Solo gasto ticket N», «Descartar ticket N». `callback_data` admite 64 bytes, por eso la categoría viaja por id.
- **Dependencias**: `pypdf`, `Pillow` y el binario `tesseract` con el idioma `spa` en el servidor.
- **Tiendas probadas**: Carrefour (PDF) y Lidl. Los ejemplos anonimizados están en `household/fixtures_receipts/` y se prueban sin base de datos con `python -m unittest household.test_receipt_parse household.test_naming_rules household.test_section_rules household.test_shopping_list` (este último ejecuta sin Django solo las reglas puras).

## Historial de precios

- Cada línea de ticket confirmada con producto e importe guarda un `PriceRecord` (producto, tienda, fecha, precio). En las líneas al peso («0,478 kg x 1,99 EUR/kg») el precio es por kilo (`per_kilo`) y se guardan los kilos; el stock sigue contando unidades enteras.
- `GET products/` añade `prices` a cada producto (`household/prices.py`): `stores`, el último precio por tienda de los últimos 12 meses, del más barato al más caro (máximo 4), y `change`, el % de cambio entre las dos últimas compras en la misma tienda, solo si es de al menos un 5 %.
- No hay pantalla propia: se ve en la fila del producto de Compra.

## Categoría propuesta

- `GET /api/expenses/suggest-category/?description=` devuelve `{category}`: la del último gasto de la familia con esa misma descripción (sin distinguir mayúsculas), o `null`. Nunca se adivina por el nombre.

## Tendencia de compras, sugerencias y avisos

- **Ritmo.** `household/rhythm_rules.py` calcula cada cuántos días se compra un producto con la mediana de los intervalos entre sus tickets (mínimo 3 compras en días distintos). `GET products/` añade `rhythm` (`{every, since}`) a los que ya toca reponer o comprobar.
- **En la app.** Compra muestra un bloque «Sugeridos» plegado: si no queda en casa, «Añadir»; si queda stock, pregunta «¿Queda?» (Queda → `PATCH products/<id>/ {checked_on}`, que aplaza la pregunta un tercio del ritmo; Se acabó → stock 0 y a la lista). Nunca cambia nada sin un toque.
- **Avisos por Telegram** (`household/digests.py`, desde el trabajador, cada 15 minutos): uno al llegar al 80 % del presupuesto del periodo y otro al 100 %; el aviso de ritmo; y un resumen los domingos desde las 10:00 con lo gastado y los productos que toca reponer, con botones «Apuntar X». `Notice` garantiza que cada aviso sale una vez por cuenta.
- **Aviso de ritmo** (`household/pace_rules.py`, sin Django): «Vais un N % más rápido de lo habitual: X € en gastos del día a día en los primeros D días del periodo; lo normal a estas alturas son unos Y €.» Compara el gasto libre acumulado (sin pagos fijos, planificados, financiaciones ni amortizaciones extraordinarias identificables) con la media al mismo día de los 3 periodos anteriores; solo cuentan los que tenían gasto libre a ese día, y hacen falta al menos 2. Sale si se va al menos un 20 % y 50 € por encima, nunca antes del día 5, una vez por periodo y cuenta (`Notice` kind `pace`), y no sale si ya se envió el aviso del 80 % o el 100 %. Se calcula una vez por familia en cada pasada; si falla, los demás avisos salen igual. Pruebas: `python3 -m unittest household.test_pace_rules household.test_debt_repayment_rules` y `python manage.py test household.test_telegram_delivery`.
  - **Amortizaciones sin vínculo directo al gasto**: si la categoría del gasto libre tiene una cuota de deuda vinculada en la misma familia, se excluye del ritmo un concepto inequívoco como «Crédito Demo · Amortización extraordinaria» o «Pago de la deuda de Banco Demo», que incluya el nombre de la deuda o de su entidad. No basta la categoría ni «pago» a secas; las compras corrientes no se excluyen. La misma regla se aplica al periodo actual y a los anteriores. Los vínculos y nombres actuales son la referencia; si falta el vínculo o se cambia el nombre, las descripciones ambiguas siguen contando como gasto libre. No cambia ninguna fila histórica, cuota, saldo de deuda, gasto real, resumen semanal ni umbral del presupuesto.
