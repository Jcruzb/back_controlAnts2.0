---
name: controlants-evaluacion
description: Reglas con las que se evalúa y acepta cualquier cambio del backend de ControlAnts. Léela antes de programar un paquete y antes de evaluarlo.
---

# Evaluación de cambios — ControlAnts (backend)

Complementa la skill general de dirección por agentes: allí está el método; aquí, lo propio de esta
app. El frontend tiene su gemela (con los criterios de UX/UI) en
`front_ControlAnts2.0/skills/controlants-evaluacion/SKILL.md`.

## Qué recibe un evaluador

El plan del paquete, sus criterios de aceptación y el diff (`git diff` sobre `main`, más archivos
nuevos). No se fía del resumen del programador. Devuelve, por criterio, **cumple / no cumple /
no comprobable** con evidencia, y al final **ACEPTAR** o **RECHAZAR**. No modifica archivos.

## Comprobaciones obligatorias

En el entorno de trabajo no hay Django ni PostgreSQL ni red: las pruebas de Django **no se pueden
ejecutar** y eso se dice siempre en el informe. Por eso:

| Qué | Cómo |
| --- | --- |
| Sintaxis | `python3 -m py_compile <archivos tocados>` |
| Nombres sin definir e imports que faltan | revisión AST de cada archivo tocado (nombres usados que no se definen ni importan) |
| Reglas puras | toda decisión nueva (limpiar, clasificar, comparar) vive en un módulo **sin Django** con su `test_*.py` ejecutable con `python3 -m unittest` o `python3 <archivo>`; se ejecuta y pasa |
| Pruebas Django | se escriben igualmente (`household/test_*.py`, `core/test_*.py`) y se leen con lupa, porque no se ejecutan |
| Migraciones | numeración consecutiva, `dependencies` correctas, una sola hoja por app; leer a mano |

## Invariantes funcionales

- **Datos de producción reales.** Ninguna migración ni comando borra o reescribe datos existentes.
  Las migraciones de datos solo rellenan campos vacíos y son reversibles o inocuas (`RunPython.noop`).
- Toda consulta filtra por `family`. Nada cruza familias.
- Fecha → mes solo con `core/periods.py`. Ver `docs/periods.md`.
- Operaciones que tocan inventario, lista o gasto: atómicas y con `lock_family`; repetirlas no duplica.
- Compatibilidad hacia atrás de lo aprendido: alias de tickets, huellas de compra y nombres ya
  guardados deben seguir encontrándose después del cambio.
- La API no rompe al frontend desplegado: se añaden campos, no se renombran ni se quitan.
- Telegram: los avisos se deduplican con `Notice`; un fallo al enviar nunca tumba el bot
  (`controlants-telegram.service` se reinicia con cada despliegue del backend).
- Importes con `Decimal`; nunca `float`.
- Un paquete solo toca sus archivos. Cambios fuera de alcance → rechazo.

## Documentación

Todo cambio de comportamiento actualiza `Agent.md` y el documento de `docs/` que corresponda
(`household.md`, `periods.md`, `accounts.md`).

## Límites

- Prohibido borrar la base de datos o datos de la familia, por ningún motivo.
- Ningún agente escribe ni pide credenciales.
- Los agentes no hacen commit ni despliegan: eso lo hace la dirección tras aceptar.

## Lecciones de la primera tanda

- **Comparar contra HEAD.** Para detectar regresiones en interpretación de texto, copia el módulo
  de HEAD a `/tmp` (`git show HEAD:ruta > /tmp/…`) y compara salidas de una batería de frases con
  el módulo nuevo. Lo que antes abría un borrador de gasto o devolvía la ayuda no puede pasar a
  crear productos sin confirmación.
- **Probar las reglas puras con vacío, `None`, solo símbolos y tipos que no sean texto.** Se aplican
  a datos ya guardados (tiendas, alias, nombres): una fila rara no puede dar un error 500.
- **Nada de «mejoras leves» de interpretación de texto sin batería de regresión.** El caso
  «cantidad al final» («leche 2») rompía «pañales talla 4» y «champú 2 en 1» y hubo que retirarlo.
