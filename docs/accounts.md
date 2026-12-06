# Cuentas (módulo opcional)

Lleva el saldo de las cuentas de la familia sin conectar el banco. Está apagado por defecto
(`Family.accounts_enabled`); apagado, no cambia nada en ninguna pantalla.

## Cómo funciona

- `MoneyAccount`: nombre, dueño opcional (`owner`; vacío = cuenta común), `balance_start` y `start_at`.
- **Saldo** = `balance_start` + ingresos − gastos de esa cuenta **apuntados** desde `start_at`
  (cuenta `created_at`, no la fecha del movimiento: lo anterior al cuadre ya está en el saldo real).
- **Asignación automática.** Al crear un gasto o ingreso con el módulo activo, va a la cuenta de quien
  paga o cobra y, si no tiene, a la común (`assign_default_account`, señal `pre_save`). Ningún formulario
  pide la cuenta.
- **Cuadrar.** `PATCH /api/accounts/<id>/ {balance}` fija el saldo real que se ve en el banco y reinicia
  `start_at`. Sin cuadres periódicos el saldo se desvía (comisiones, gastos sin apuntar).

## API

- `GET /api/accounts/` → `{enabled, accounts: [{id, name, owner, owner_name, balance, checked_at}]}`. `owner_name` es el nombre de persona (`display_name`: nombre y apellidos → nombre → usuario).
- `PATCH /api/accounts/` (admin) `{enabled}`.
- `POST /api/accounts/` (admin) `{name, owner?, balance?}`.
- `PATCH /api/accounts/<id>/` (admin) `{name?, owner?, balance?, active?}`.

## Límites

- No hay traspasos entre cuentas ni historial de cuadres.
- Los movimientos anteriores a activar el módulo no tienen cuenta.
- Borrar o editar un movimiento ya contado cambia el saldo; cambiarlo de cuenta no está en la interfaz.
