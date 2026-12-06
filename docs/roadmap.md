# Ideas guardadas para más adelante

## Si la app se abre a nuevas familias

Al registrarse, cada familia elegiría cómo lleva sus finanzas, en lugar de asumir el modelo de CruzPa:

- **Reparto de gastos:** a partes iguales, en proporción a los sueldos o pozo común (sin deudas entre miembros).
- **Inicio del mes:** día 1, día fijo configurable o primera nómina (ya existe `Family.period_mode`; ver `periods.md`).

Hoy solo está implementado el pozo común con inicio por nómina o por día 1. No se trabaja en el resto.

## Pendientes detectados (diciembre de 2026)

- **Fecha del gasto fijo en periodo por nómina.** `recurring_generation_api.py` genera el gasto fijo con la fecha del mes natural de la etiqueta, mientras Presupuesto calcula el vencimiento dentro del periodo. Pueden diferir: en el periodo «enero» que va del 24 de diciembre al 23 de enero, un pago del día 28 vence el 28 de diciembre pero se genera con fecha 28 de enero.
- **Zona horaria.** `TIME_ZONE` del backend está en UTC y el hogar usa `HOUSEHOLD_TIME_ZONE` (Europe/Madrid). Revisar qué fechas «de hoy» se calculan con cada una.
- **Órdenes de lista: restos leves.** Frases corrientes que aún apuntan un producto («Necesito un descanso», «Compra mar»). Cualquier ajuste va con batería de regresión contra el comportamiento actual.
- **Cantidades decimales en stock.** El inventario cuenta unidades enteras; lo comprado al peso guarda los kilos solo en el historial de precios.
- **Pruebas de Django.** No se ejecutan en el entorno de trabajo de los agentes (sin Django, PostgreSQL ni red): ejecutarlas en el VPS o en CI antes de desplegar.
