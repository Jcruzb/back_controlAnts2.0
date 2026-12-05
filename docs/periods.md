# Periodo de presupuesto

Un `Month` es un periodo con etiqueta `(año, mes)`. Cada movimiento guarda su `month` y casi
todas las consultas filtran por esa etiqueta, así que el periodo puede empezar un día distinto
del 1 sin cambiar los contratos `?year=&month=`.

## Modos (`Family.period_mode`)

- `calendar` (por defecto): el periodo empieza el día 1. Comportamiento histórico.
- `payday`: el periodo lo abre la **primera nómina cobrada**. La nómina del 24 de diciembre abre
  «enero». Rige desde `payday_since_year/month`; los periodos anteriores no se tocan.

## Reglas

- **Qué abre el periodo.** Solo los cobros de un `IncomePlan` con `opens_period=True`. `Month.starts_on`
  es la fecha del primero de esos cobros (`periods.sync_start`), y se recalcula si la nómina cambia de
  fecha o se borra. Una paga extra o un Bizum no abren nada.
- **Periodo aún sin nómina.** Se estima con `Family.payday_hint` (día habitual) del mes natural anterior.
  `describe()` lo marca con `estimated: true`.
- **A qué periodo va una fecha.** `periods.month_for(family, day)`: el último periodo que ya ha empezado
  ese día. Es el único sitio que traduce fecha → `Month`; no usar `date.year/date.month` para eso.
- **A qué periodo va una nómina.** Al que abre (`period_rules.opening_label`): el de inicio previsto más
  cercano a su fecha, aunque llegue adelantada o con retraso.
- **Recolocación.** Al fijarse o moverse un inicio, los gastos e ingresos *libres* de los periodos
  vecinos se recolocan por fecha (`periods.realign`). No se mueven los pagos ligados a un pago fijo o
  planificado, los cobros de un plan ni nada de un mes cerrado: cuentan para el periodo en que se apuntaron.

## API

- `GET /api/period/` → `{mode, payday_hint, since, current: {year, month, starts_on, ends_on, by_payday, estimated}, payroll_plans}`. Con `?year=&month=` añade `window`, las fechas de ese periodo.
- `PATCH /api/period/` (admin) `{mode, payday_hint?}`. Al pasar a `payday` rige desde el periodo siguiente al mes natural en curso.
- `GET /api/budget/` añade `period_window` con la misma forma que `current`.
- `POST /api/income-plans/<id>/confirm/` acepta `date` opcional (fecha real del cobro).
- Cada gasto de `/api/expenses/` lleva `period` (`AAAA-MM`), la etiqueta del periodo al que cuenta.
- `IncomePlan.opens_period` se lee y escribe en `/api/income-plans/`.

## Límites conocidos

- Un pago fijo que cae justo en el corte puede quedar dos veces en un periodo y ninguna en el siguiente;
  todavía no existe «cuenta para el mes siguiente».
- No hay «empezar mes hoy» manual: sin nómina, el periodo empieza en la fecha estimada.
- Volver a `calendar` no recoloca los movimientos ya asignados.
- Las comparaciones entre periodos no normalizan su distinta duración.

## Pruebas

- `python -m unittest core.test_period_rules` (sin base de datos).
- `python manage.py test core.test_periods`.
