# Agent.md

## Overview

This repository is a Django 4.2 + Django REST Framework backend for a family budgeting application.
The API is mounted under `/api/` and uses session authentication.

Core business concepts:

- `Family`: tenant boundary.
- `Profile`: links `User` to a `Family` and stores a `role`.
- `Month`: monthly ledger per family, with `is_closed` to block edits.
- `Category`: family-owned classification for income and expenses.
- `Expense`: actual outgoing movement. `user` is the creator/registrar; `payer` is the family user who paid or is paying.
- `RecurringPayment`: fixed recurring expense definition. It can also define a `payer` used by generated expenses.
- `PlannedExpense`: legacy monthly planned expense.
- `PlannedExpensePlan` + `PlannedExpenseVersion`: newer planned-expense system with history.
- `Income`: actual incoming movement.
- `IncomePlan` + `IncomePlanVersion`: planned/recurrent income system with history.

## Stack

- Python
- Django 4.2
- Django REST Framework
- PostgreSQL
- `python-dotenv` for local env vars

Main settings live in [config/settings.py](/Users/juancruzballadares/Desktop/Proyectos/back_ControlAnts2.0/config/settings.py).

## Routing

Base URL config:

- [config/urls.py](/Users/juancruzballadares/Desktop/Proyectos/back_ControlAnts2.0/config/urls.py)
- [core/urls.py](/Users/juancruzballadares/Desktop/Proyectos/back_ControlAnts2.0/core/urls.py)

Main endpoints:

- `GET /api/budget/?year=YYYY&month=MM`
- `POST /api/recurring/generate/`
- `GET/POST /api/incomes/`
- `GET/PUT/PATCH/DELETE /api/incomes/{id}/`
- `GET/POST/PUT/PATCH/DELETE /api/expenses/`
- `GET/POST/PUT/PATCH/DELETE /api/categories/`
- `GET/POST/PUT/PATCH/DELETE /api/recurring-payments/`
- `GET /api/recurring-payments/{id}/payments/`
- `GET/PATCH /api/recurring-payments/{id}/month-status/?year=YYYY&month=MM`
- `GET/PATCH /api/planned-expenses/{id}/month-status/?year=YYYY&month=MM`
- `GET/PATCH /api/planned-expense-plans/{id}/month-status/?year=YYYY&month=MM`
- `GET /api/family/members/`
- `GET/POST/PUT/PATCH/DELETE /api/planned-expenses/`
- `GET/POST/PUT/PATCH/DELETE /api/planned-expense-plans/`
- `GET/POST/PUT/PATCH/DELETE /api/income-plans/`
- `GET/POST/PUT/PATCH/DELETE /api/income-plan-versions/`
- `POST /api/auth/register/`
- `POST /api/auth/login/`
- `POST /api/auth/logout/`
- `GET /api/auth/me/`
- `PATCH /api/auth/me/`
- `POST /api/auth/change-password/`
- `GET /api/csrf/`

Custom actions:

- `POST /api/planned-expense-plans/{id}/deactivate/`
- `POST /api/planned-expense-plans/{id}/reactivate/`
- `GET /api/income-plans/month/?year=YYYY&month=MM`
- `POST /api/income-plans/{id}/confirm/`
- `POST /api/income-plans/{id}/adjust/`
- `POST /api/income-plans/{id}/deactivate/`
- `POST /api/income-plans/{id}/reactivate/`
- `POST /api/recurring-payments/{id}/reactivate/`
- `GET /api/recurring-payments/{id}/payments/`

## Current API Notes

### Tenant model

The effective tenant boundary is `request.user.profile.family`.
Most current views correctly scope reads and writes through `Profile`.

### Auth model

- Session auth is the default DRF authentication class.
- Registration creates a new user, a dedicated family, and promotes the creator to `profile.role = "admin"`.
- `Profile.role` is enforced for configuration mutations. Members retain read
  access and operational actions such as recording movements, confirming an
  income, and completing/reopening a recurring month.

### Closed months

`Month.is_closed` is a central business rule:

- closed months should not accept create/update/delete operations
- recurring generation and income plan resolution should respect closed months
- budget endpoints lazily create the `Month` row if it does not exist

### Planning systems

There are two expense-planning systems in parallel:

1. Legacy: `PlannedExpense`
2. Newer: `PlannedExpensePlan` + `PlannedExpenseVersion`

Budget aggregation currently combines both systems in the same response.

### Income plan adjustment contract

`IncomePlan` uses `IncomePlanVersion` ranges to decide the planned amount for a month.
For recurrent incomes such as salaries, `POST /api/income-plans/{id}/adjust/?year=YYYY&month=MM` means:

> change this recurrent income from the selected month forward.

Current behavior:

- `adjust` accepts `amount` and also tolerates `planned_amount` as an alias.
- `adjust` creates or updates an `IncomePlanVersion` starting in the selected month.
- The previously active version is closed on the month before the adjustment.
- Later pre-existing versions are preserved, so the new version ends the month before the next future version if one exists.
- `adjust` still creates the real `Income` for the selected month, preserving the existing frontend contract.
- `confirm` creates the real `Income` from the currently effective version and does not change version ranges.
- `GET /api/income-plans/month/?year=YYYY&month=MM` resolves the latest version whose `valid_from` is before or equal to the month and whose `valid_to` is empty or after/equal to the month.

### Budget contract

`GET /api/budget/` returns:

- month metadata (`month_id`, `year`, `month`)
- top-level totals (`total_planned`, `total_spent`, `actual_spent`, `unplanned_total`, `remaining_amount`, `percentage_used`, `status`)
- `recurring`
- `planned`
- `income_plan_month`

Top-level budget semantics:

- `total_planned`: all recurring and planned obligations for the selected month.
- `total_spent`: all real expense movements registered in the month, whether
  planned, recurring or unplanned.
- `actual_spent`: explicit, backwards-compatible alias of `total_spent` for UI
  labels such as "Gasto real".
- `unplanned_total`: subset of real spending that has no planned or recurring
  linkage; it must not be added to `total_spent` again.
- `remaining_amount` / `difference_amount`: signed budget variance,
  `total_planned - total_spent`.
- `budget_variance`: explicit compatible alias of that variance.
- `planned_paid_amount`: real movements linked to recurring or planned obligations.
- `planned_pending_amount`: canonical remaining obligation across recurring and planned rows.
- `actual_income`: real `Income` movements registered for the family month.
- `cash_balance`: real monthly cash balance, `actual_income - total_spent`.
- `status`: `over` only when real spending is strictly greater than the budget;
  exact coverage is `ok`, and spending without any configured budget is `over`.

`remaining_amount` is not cash available. Assistant-facing contracts must call it
budget variance and use `cash_balance` when answering how much real money remains.

Versioned `ONE_MONTH` planned-expense plans apply only to their configured month.
Migration-created mirrors of legacy planned expenses are deduplicated so the
legacy row remains the historical source of truth.

### Experimental assistant contract

`POST /api/assistant/messages/` is disabled by default, session-authenticated,
CSRF-protected and supports the dependency-free mock plus an optional OpenAI
router configured only in the backend environment. It derives
the tenant from `request.user.profile.family`, exposes six statically registered
read tools and rejects caller-supplied tenant identifiers. Assistant budget/status
tools use `BudgetService(materialize=False)` so they do not create Month or
occurrence rows. See `docs/assistant-ai/` for the complete contract.

Known Spanish monthly questions are routed before the provider through a
deterministic engine. Successful matches return visual schema `1.0`, source
`deterministic`, a registered intent, an optional configured-timezone period,
and up to ten validated blocks. The nine allowed block types and twelve intents
are static registries. Deterministic responses cannot contain recommendation or
question blocks and initially expose at most two objective alerts. Detail actions
post only an allowlisted intent plus year/month back to the same endpoint.

The verified frontend navigation allowlist is `/`, `/dashboard`, `/expenses`,
`/incomes`, `/recurring`, `/categories`, and `/account`. External URLs, danger
actions, caller-supplied visual blocks, tenant identifiers, and write intents are
rejected. Unmatched requests return HTTP 409 `ai_consent_required` without constructing a provider.
Only a retry with the JSON boolean `allow_ai: true` permits the configured provider.
This is per-message consent, never persisted; deterministic reads remain unchanged. The OpenAI provider
receives only the question and selected/default period, chooses one allowlisted
read intent through Responses API function calling, and never receives tenant
ids or raw financial DTOs. ControlAnts then queries the database and renders the
visual response deterministically. The browser never receives the provider token.

`planned` and `recurring` now expose consistent category fields:

- `category`: numeric category id
- `category_name`
- `category_detail`

`recurring` items also expose payer fields when available:

- `payer`: numeric user id or `null`
- `payer_detail`: family-member payload or `null`

### Payer contract

The backend supports "quien paga" without introducing a separate member model.
The payer is a `User` constrained by `Profile.family`.

Current contract:

- `GET /api/family/members/` returns active users in the authenticated user's family for payer selectors.
- `Expense.payer` is optional and accepts a family user id.
- Creating an expense without `payer` defaults it to the authenticated user.
- `GET /api/expenses/?payer={user_id}` filters expenses by payer.
- `RecurringPayment.payer` is optional and accepts a family user id.
- Generated recurring expenses inherit `RecurringPayment.payer`; if absent, they fall back to the authenticated user.
- Expense and recurring-payment serializers return both `payer` and `payer_detail`.

### Planned expense plan linkage

Expenses may link to the legacy `planned_expense` or the newer
`planned_expense_plan`, but never to more than one planned/recurring source.
New-plan budget spend is aggregated only through `planned_expense_plan`, avoiding
category-based double counting. Budget plan rows expose numeric `plan_id` while
retaining the existing prefixed display `id`.

Changing a planned plan amount requires `effective_month` (a family month id).
The previous version is closed on the preceding month and future versions are
preserved without overlap.

Frontend-specific notes live in [PAYER_FRONT.md](/Users/juancruzballadares/Desktop/Proyectos/back_ControlAnts2.0/PAYER_FRONT.md).

### Recurring payment detail contract

`GET /api/recurring-payments/{id}/payments/` returns the recurring payment itself plus a `payments` array with all associated `Expense` rows linked by `Expense.recurring_payment`.
This is the intended backend contract for the frontend "detalle rapido del gasto" use case and avoids client-side joins across separate endpoints.

### Recurring payment monthly status contract

`RecurringPaymentOccurrence` stores whether one recurring obligation has been
explicitly completed for a specific family month. Real money movements remain
represented by `Expense` rows linked through `Expense.recurring_payment`.

- `GET /api/recurring-payments/{id}/month-status/?year=YYYY&month=MM` returns
  `planned_amount`, `paid_amount`, `pending_amount`, signed `difference_amount`,
  `is_completed` and `payment_status`.
- `PATCH` on the same endpoint accepts `{"is_completed": true|false}`.
- Possible payment states are `pending`, `partially_paid`, `covered`,
  `exceeded` and `completed`.
- Completing an occurrence forces its pending amount to zero but does not
  create or alter an `Expense`.
- Completed occurrences reject movement changes and are skipped by recurring
  expense generation until reopened.
- Closed months reject status changes.
- Budget recurring rows expose the same canonical amounts and payment status,
  plus top-level `recurring_pending_amount` and `total_pending_amount`.

### Planned payment monthly status contract

Legacy `PlannedExpense` rows and versioned `PlannedExpensePlan` rows use the
same explicit monthly completion semantics as recurring payments.

- Their dedicated `month-status` endpoints accept `PATCH {"is_completed": true|false}`.
- Budget `planned` rows expose `paid_amount`, `pending_amount`,
  `difference_amount`, `is_completed` and `payment_status`.
- Completing a planned occurrence makes its monthly pending amount zero without
  changing the planned definition, its version history, or any real `Expense`.
- Completion is allowed with zero, partial, exact or excess payments.
- Completed occurrences reject movement changes until reopened, and closed
  family months reject completion changes.
- `Expense` responses expose `planned_payment_month` when linked to either
  planned-expense system.

### Seed commands

Preferred complete demo scenario:

- [core/management/commands/seed_demo.py](/Users/juancruzballadares/Desktop/Proyectos/back_ControlAnts2.0/core/management/commands/seed_demo.py)
- Run all: `./venv/bin/python manage.py seed_all`
- Custom range: `./venv/bin/python manage.py seed_demo --months 6`
- Safe cleanup: `./venv/bin/python manage.py seed_demo --reset`
- Full documentation: [Seed.md](/Users/juancruzballadares/Desktop/Proyectos/back_ControlAnts2.0/Seed.md)

The command is idempotent, transactional, isolated in `Familia Demo ControlAnts`,
and blocked when `DEBUG=False` unless `ALLOW_DEMO_SEEDS=true` is explicitly set.

Demo login credentials are intentionally local and fixed:

- `demo@controlants.local` / `ControlAntsDemo2026!`
- `blanca.demo@controlants.local` / `ControlAntsDemo2026!`

These credentials and all demo business values are loaded from JSON files under
`core/seeds/demo/`. The historical `seed_users` command still loads its separate
users and passwords from `core/seeds/users.json`.

Available local seeds:

- [core/management/commands/seed_users.py](/Users/juancruzballadares/Desktop/Proyectos/back_ControlAnts2.0/core/management/commands/seed_users.py)
- [core/management/commands/seed_categories.py](/Users/juancruzballadares/Desktop/Proyectos/back_ControlAnts2.0/core/management/commands/seed_categories.py)
- [core/management/commands/seed_recurring_payments.py](/Users/juancruzballadares/Desktop/Proyectos/back_ControlAnts2.0/core/management/commands/seed_recurring_payments.py)

Seed payloads:

- [core/seeds/users.json](/Users/juancruzballadares/Desktop/Proyectos/back_ControlAnts2.0/core/seeds/users.json)
- [core/seeds/categories.json](/Users/juancruzballadares/Desktop/Proyectos/back_ControlAnts2.0/core/seeds/categories.json)
- [core/seeds/recurring_payments.json](/Users/juancruzballadares/Desktop/Proyectos/back_ControlAnts2.0/core/seeds/recurring_payments.json)

Typical local usage:

- `./venv/bin/python manage.py seed_users`
- `./venv/bin/python manage.py seed_categories`
- `./venv/bin/python manage.py seed_recurring_payments`

Recurring-payment seed rows may include optional `payer` as a username. The command validates that the payer belongs to the same family.

## Periodo de presupuesto

- El mes puede empezar el día 1 o con la primera nómina (`Family.period_mode`). Reglas, API y límites en `docs/periods.md`.
- Para saber a qué `Month` pertenece una fecha usa siempre `core.periods.month_for`; nunca `date.year/date.month`.
- Ideas aparcadas de producto en `docs/roadmap.md`.
- Cuentas (saldo por cuenta, opcional y apagado por defecto): `docs/accounts.md`.

## Important Files

- [core/models.py](/Users/juancruzballadares/Desktop/Proyectos/back_ControlAnts2.0/core/models.py)
- [core/views/auth_view.py](/Users/juancruzballadares/Desktop/Proyectos/back_ControlAnts2.0/core/views/auth_view.py)
- [core/views/budget_view.py](/Users/juancruzballadares/Desktop/Proyectos/back_ControlAnts2.0/core/views/budget_view.py)
- [core/services/budget_service.py](/Users/juancruzballadares/Desktop/Proyectos/back_ControlAnts2.0/core/services/budget_service.py)
- [core/views/income_viewset.py](/Users/juancruzballadares/Desktop/Proyectos/back_ControlAnts2.0/core/views/income_viewset.py)
- [core/views/planned_income_plan_viewset.py](/Users/juancruzballadares/Desktop/Proyectos/back_ControlAnts2.0/core/views/planned_income_plan_viewset.py)
- [core/views/plannedIncome_viewset.py](/Users/juancruzballadares/Desktop/Proyectos/back_ControlAnts2.0/core/views/plannedIncome_viewset.py)
- [core/views/planned_expense_plan_viewset.py](/Users/juancruzballadares/Desktop/Proyectos/back_ControlAnts2.0/core/views/planned_expense_plan_viewset.py)
- [core/serializers/planned_expense_plan_serializer.py](/Users/juancruzballadares/Desktop/Proyectos/back_ControlAnts2.0/core/serializers/planned_expense_plan_serializer.py)
- [core/serializers/family_member_serializer.py](/Users/juancruzballadares/Desktop/Proyectos/back_ControlAnts2.0/core/serializers/family_member_serializer.py)
- [core/views/family_member_view.py](/Users/juancruzballadares/Desktop/Proyectos/back_ControlAnts2.0/core/views/family_member_view.py)
- [core/tests.py](/Users/juancruzballadares/Desktop/Proyectos/back_ControlAnts2.0/core/tests.py)

## Audit Snapshot

Audit remediated on July 12, 2026. The current implementation now has explicit
plan linkage, chronological month queries, non-overlapping planned versions,
admin-only configuration mutations, authentication throttling, pagination and
database constraints for core numeric/range invariants. Historical local seed
identities are fictitious.

### Remaining test scope

The current tests cover multi-tenant boundaries, budget category payload shape,
recurring payment detail and monthly status, payer validation/defaulting/filtering,
family-member listing, recurring generation payer inheritance, forward income-plan
adjustments, auth profile/password operations, and the isolated demo seed's
idempotency, reset isolation and production guard.
Additional regression coverage verifies chronological month ordering, explicit
plan spend allocation, planned version closure, role permissions and invalid
budget months. Closed-month enforcement across every endpoint remains a useful
future expansion.

Relevant file:

- [core/tests.py](/Users/juancruzballadares/Desktop/Proyectos/back_ControlAnts2.0/core/tests.py)
- [core/test_seed_demo.py](/Users/juancruzballadares/Desktop/Proyectos/back_ControlAnts2.0/core/test_seed_demo.py)

## Operational Notes

- Use the project virtualenv when running management commands:
  - `./venv/bin/python manage.py ...`
- `README.md` provides setup and local demo guidance; this file documents the
  sensitive functional contracts and known risks in greater depth.
- Session/CORS settings are environment-driven and safer than before, but there is still no dedicated `dev` vs `prod` settings split.
- Local verification in this workspace is easiest through the project virtualenv and lightweight checks such as `py_compile` when DB access is not available.

## Recommended Next Steps

1. Expand tests around closed months across every mutation endpoint.
2. Consider a dedicated production settings module as deployment complexity grows.
3. Add observability for throttled authentication attempts and permission denials.

### Explicit assistant movement proposals

Additive authenticated endpoints `assistant/movement-drafts/`,
`assistant/movement-proposals/` and `assistant/movement-proposals/{uuid}/confirm/`
provide deterministic batch drafting and explicit confirmation. The existing
messages endpoint remains read-only. Proposals are immutable, actor/family-bound,
expire after 15 minutes and create all movements atomically with idempotent
confirmation. Family category aliases are learned only with an explicit per-row
opt-in after successful confirmation. See `docs/assistant-ai/movement-proposals.md`.

## Hogar: nombres limpios, órdenes de lista y secciones del súper

Detalle en `docs/household.md`. Las decisiones viven en módulos puros (sin Django) con tests
ejecutables con `python3 -m unittest`:

- `household/naming_rules.py`: `store_name`, `product_name`, `similar_products`.
- `household/section_rules.py`: `SECTIONS`, `section_for`.
- `household/shopping_list.py`: `split_items`, `list_command`, `need_items`.

**Regla general:** toda función pura que procese datos guardados o texto libre tolera vacío, `None`,
solo símbolos y tipos que no sean texto, y nunca lanza. Se aplican a filas que ya existen
(`PriceRecord.store`, claves de alias, nombres de producto): una fila rara no puede dar un 500.

### Tickets

- `receipts.proposal` devuelve `store` limpio («LIDL SUPERMERCADOS S.A.U» → «Lidl») y, por línea,
  `name` limpio y `candidates: [{id, name}]` (0–3 posibles duplicados; solo en líneas `new`, solo
  informativo). Si el nombre limpio coincide exactamente con un producto existente, la línea llega
  como `match: "guess"` con ese producto (al confirmar se fundiría igualmente).
- `receipts.confirm` guarda la tienda limpia en el gasto, `last_store`, `PriceRecord`, la huella y
  la clave de los alias nuevos. `ReceiptScan.data` conserva el texto leído.
- **Compatibilidad sin migrar:** alias (`normalize(tienda cruda)[:40]`), huellas de compra y gastos
  antiguos no se reescriben. `receipts.store_keys` busca por la clave nueva, luego por la antigua y
  luego por cualquier clave de alias de la familia que `store_name` reduzca a la misma tienda; la
  huella de ticket repetido usa esas mismas claves; `guess_category` toma el gasto más reciente con
  el nombre limpio o el crudo y, si no hay, otra forma del mismo nombre. No cambies `normalize`,
  `fingerprint` ni `store_name` sin mantener esa búsqueda.
- `product_name` (lo que devuelve `suggested_name`) expande abreviaturas, quita gramos, recuentos,
  códigos y restos de marca blanca, y conserva al final los formatos que distinguen productos:
  L, cl, ml y kg («Coca-cola zero 2 L»). Solo afecta a productos nuevos.
- `prices.summary` agrupa por `store_name(tienda)`: los precios antiguos con la razón social y los
  nuevos con el nombre limpio cuentan como la misma tienda. `stores[].store` sale limpio.

### Secciones del súper

- `section_rules.SECTIONS` es contrato con el frontend (orden de la lista de la compra): Fruta y
  verdura, Panadería, Carne y pescado, Charcutería y quesos, Lácteos y huevos, Despensa, Bebidas,
  Congelados, Limpieza, Higiene, Bebé, Mascotas, Otros.
- `Product.save` rellena `aisle` con `section_for(name)` solo al crear y solo si viene vacío. El
  pasillo que alguien pone, cambia o vacía a mano se respeta siempre. «Otros» no se persiste: lo que
  la regla no reconoce queda con `aisle` vacío, para poder clasificarlo cuando mejore el diccionario.
- Migración `household.0009_fill_sections` (depende de `0008_rhythm_notices`): rellena `aisle` solo
  donde estaba vacío y la regla reconoce el producto; reverso inocuo.

### Órdenes de lista

- `commands.interpret` usa `shopping_list.list_command`. La frase de la orden nunca se guarda como
  producto, tampoco cuando la web («Añadir a la lista») o Telegram («Añadir producto») anteponen
  «Apunta» a lo escrito. Una orden sin producto responde «Dime qué quieres apuntar…».
- Son conservadoras; ante la duda no se apunta. Un texto que acaba en importe («Anota taxi 12,30»)
  nunca es orden de lista. «Necesito/Falta/Compra…» solo apuntan si lo que sigue parece un producto
  (`need_items`). Solo la cantidad inicial es cantidad: un número al final es parte del nombre
  («pañales talla 4»). `parse_item` y `split_items` no han cambiado.
- `household/telegram_checkout.py` no se toca para esto: el gasto directo («Comercio 12,50») sigue
  teniendo prioridad en Telegram.

## Nombre de persona y aviso de ritmo

- `core.serializers.family_member_serializer.display_name(user)`: nombre y apellidos → nombre →
  usuario. Es el nombre que se enseña en miembros, pagadores, `auth/me` y `owner_name` de Cuentas
  (el presupuesto y el asistente aplican la misma regla). No muestres `username` si hay nombre.
- `GET/PATCH /api/auth/me/` devuelve `user.first_name` (1–40 caracteres; no admite vacío),
  `user.last_name` (0–60), `user.display_name` (solo lectura), además de `id`, `username` y `email`.
  Los espacios se compactan y los mensajes de validación están en español.
- **Aviso de ritmo por Telegram** (`household/pace_rules.py`, puro; `household/digests.py`): compara
  el gasto «libre» acumulado del periodo con la media al mismo día de los 3 periodos anteriores.
  Gasto libre = sin pago fijo, sin planificado (antiguo o plan), sin pago de financiación y sin amortización
  extraordinaria identificable (`household/debt_repayment_rules.py`): categoría vinculada a deuda de
  la familia más concepto inequívoco y nombre de deuda/entidad. No excluye compras solo por su categoría
  y no cambia gastos reales, saldos ni presupuesto. Solo
  cuentan los periodos anteriores con gasto libre > 0 a ese día, mínimo 2. Avisa si va ≥ 20 % y
  ≥ 50 € por encima, nunca antes del día 5 del periodo. Una vez por periodo y cuenta
  (`Notice` kind `"pace"`), y no sale si ya salió el del 80 % o el 100 %. El cálculo se hace una vez
  por familia y pasada, y un fallo no impide los demás avisos.

## Contratos con el frontend añadidos en esta tanda

- `auth/me`: `user.display_name`, límites de `first_name`/`last_name`.
- Propuesta de ticket: `store` limpio, `lines[].name` limpio, `lines[].candidates`.
- `Product.aisle`: una de `SECTIONS`, texto propio de la familia o vacío (= «Otros»).
- `products[].prices.stores[].store`: nombre de tienda limpio.
- `accounts[].owner_name`: nombre de persona.

Solo se añaden campos; ninguno existente cambia de nombre ni desaparece.

## Evaluación de cambios

Las reglas con las que se acepta o rechaza un cambio del backend están en
`skills/controlants-evaluacion/SKILL.md`. Léela antes de programar y antes de evaluar. Las pruebas
de Django no se ejecutan en el entorno de trabajo de los agentes: se dice siempre en el informe.
