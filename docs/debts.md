# Deudas y financiaciones
El módulo mantiene un saldo de deuda separado del presupuesto. No se migra automáticamente ningún gasto fijo a una deuda: un gasto fijo puede incluir capital, intereses o seguros, y no demuestra el principal vivo.

- Tipos: préstamo, tarjeta de crédito, tarjeta revolving, compra a plazos. Capital inicial, saldo a una fecha (confirmado o estimado), cuota, día, TIN, TAE, apertura y vencimiento son distintos.
- Se pueden vincular varias cuotas de Gastos fijos (por ejemplo, una cuota normal y una última cuota reducida). La vinculación es informativa; no crea ni modifica cuotas ni gastos históricos. Una cuota solo puede pertenecer a una deuda. La API de presupuesto añade `debt_id` al detalle de la cuota sin alterar sus importes.
- Los administradores pueden crear/editar metadatos y vincular cuotas. Los miembros pueden consultar y anotar movimientos. El saldo se actualiza mediante movimientos de conciliación, disposición, cargos capitalizados o pagos con desglose exacto de principal, intereses y comisiones. Un pago reduce únicamente el principal. Los movimientos se registran en orden cronológico desde la fecha de saldo de referencia. No se puede editar ni borrar un movimiento: si el banco comunica otro saldo, se registra una conciliación.
- Los movimientos de deuda **no registran gasto ni modifican saldo bancario**. Si se realiza un pago, se registra también el gasto real en el presupuesto si no existía ya. Revisar el extracto y conciliar el saldo evita asumir cuánto capital se amortizó. El estado de la cuota del presupuesto tampoco cambia automáticamente.
- Las proyecciones usan el saldo, TIN anual/12 y cuota fija, redondeo por mes a céntimos, última cuota ajustada y un límite de 600 meses; excluyen seguros, nuevas disposiciones, comisiones y variaciones del tipo. TAE es informativa. La simulación no cambia la deuda ni el presupuesto.
- El módulo anterior de compras financiadas conserva su propio saldo y calendario. No sumar el mismo compromiso en ambos módulos; los pagos del anterior sí crean gastos, según su flujo previo.

## API
- GET/POST /api/debts/
- GET/PATCH /api/debts/{id}/ (PATCH no modifica saldo)
- GET/POST /api/debts/{id}/movements/
- GET /api/debts/{id}/projection/?monthly_payment=150.00

POST de deuda y movimiento requieren UUID `idempotency_key`; reintentos idénticos no duplican registros, y los usos incompatibles devuelven 409. Los importes se expresan como decimales. Cada recurso está limitado a la familia autenticada.

## Despliegue en JuanOS
1. Copia de seguridad de PostgreSQL antes de desplegar.
2. Actualizar backend; ejecutar `python manage.py migrate --noinput` (migración aditiva `core.0025_debt_ledger`), reiniciar servicio y comprobar el endpoint autenticado.
3. Actualizar frontend y comprobar Financiaciones → Deudas y presupuesto. No se necesitan nuevas variables de entorno.
4. Vincular las cuotas y cargar los saldos reales **dentro de la cuenta privada**, no mediante semillas ni código. Mantener intactos el histórico y los pagos reales.

Pruebas: `python manage.py test core.test_debts core.test_financing core.test_expense_conversion`.
