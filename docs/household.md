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

**Ejemplos de chat**: `Lista`, `Inventario`, `Mis tareas`, `Apunta 2 leche`, `Compré 4 leche`, `Tarea montar la cama`, `Asignar 12 a usuario`, `Ver serie Severance`, `Aviso 15/01/2027 21:00 Descongelar la cena`. La compra por chat muestra la operación y pide `Confirmar compra N`. El borrador dura quince minutos y actualiza inventario y lista. Para introducir el importe del ticket o vincular un gasto, utiliza **Registrar compra** en la web. Las fechas del formulario usan la zona local del navegador.

## Mantenimiento y pruebas

Las compras se aplican en `household/shopping.py`, los traslados en `household/tasks.py` y las órdenes en `household/commands.py`. El adaptador Telegram llama a las mismas operaciones. El contrato financiero del asistente sigue en `core/assistant`. Los datos personales de enlace y el token del bot pertenecen al backend.

Ejecuta `python manage.py test` con PostgreSQL y `python manage.py makemigrations --check --dry-run`. Los casos de Hogar cubren familias distintas, meses cerrados, concurrencia real, fallos parciales, reintentos, descongelación y Telegram con transporte simulado.
