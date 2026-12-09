# Kasane — Paiement en Double Arrêté

![Kasane](docs/banner.svg)

Un centinela de pagos duplicados y créditos sin aplicar para
cuentas por pagar (IDEA n.º 32 del programa de ideas de ingresos
de OVIA). El equipo de cuentas por pagar de un comprador paga
miles de facturas de proveedores al año sin una segunda lectura
antes de que el dinero salga. Kasane lee el libro de
cuentas por pagar, compara cada factura con todas las demás y
marca las fugas: la misma factura introducida dos veces, la
factura ya pagada dos veces y la nota de crédito del proveedor
emitida pero nunca aplicada. Produce los dos artefactos que una
recuperación necesita: un **registro fechado** con los registros
exactos detrás de cada hallazgo, y un **borrador de paquete de
recuperación** con una acción por proveedor marcado, listo para
una aprobación.

Solo biblioteca estándar de Python. Solo local: CSV de entrada,
archivos de salida, no se envía nada a ninguna parte.

## Qué marca

| Hallazgo | Regla |
|---|---|
| Duplicado exacto | Mismo proveedor, número de factura e importe al céntimo, tras la normalización |
| Casi duplicado (A) | Mismo proveedor + mismo número normalizado, importe dentro de 0,05 $, fechas dentro de un año: una reintroducción con una oscilación de redondeo de impuestos |
| Casi duplicado (B) | Mismo proveedor + misma orden de compra no vacía, números diferentes, importe dentro de 0,05 $, fechas dentro de 45 días: reemitida con un número nuevo |
| Crédito sin aplicar | Una nota de crédito que la entrada no marca como `applied` |

La normalización es determinista y está documentada en
`ap_sentinel/model.py`: los nombres de proveedores pierden
mayúsculas, acentos, puntuación y sufijos legales («UNIBEC INC»
y «Unibec inc.» coinciden); los números de factura pierden
separadores, ceros a la izquierda y un prefijo de una letra
cuando el resto es numérico («INV-004521» y «4521» coinciden).
Las abreviaturas nunca se expanden: «St-Laurent» y
«Saint-Laurent» no se fusionan, porque expandirlas inventaría
una identidad que la entrada no prueba. Una fila de importe
negativo introducida como factura es una nota de crédito
archivada como factura y se reclasifica como nota de crédito;
el registro lo dice.

Clasificación dentro de un grupo de duplicados: el registro
legítimo es la primera copia **pagada** cuando alguna copia se
pagó; en caso contrario, la copia más antigua. Toda otra copia
es un excedente: un excedente pagado se cuenta **por recuperar**
(el dinero ya salió dos veces), un excedente sin pagar se cuenta
**detenido** (sigue abierto; pagarlo pagaría la factura dos
veces).

Regla de importes: un registro es excedente en como máximo un
hallazgo: los grupos exactos se reclaman primero, la
coincidencia aproximada trabaja solo sobre lo que dejó la
coincidencia exacta. Los importes nunca se cuentan dos veces,
por muchos patrones que cumpla un registro.

## Formato de entrada

CSV con una fila de encabezado. Columnas requeridas:

```
buyer, vendor, doc_type, invoice_number, po_number, doc_date,
amount, tax, status
```

- `buyer`: la empresa a la que pertenecen estas cuentas por
  pagar; las filas se agrupan por él (un comprador por archivo
  es el caso normal).
- `vendor`: nombre del proveedor tal como está impreso; las
  variantes son esperadas y se normalizan.
- `doc_type`: `invoice` o `credit_memo`.
- `invoice_number`: número del documento tal como está impreso;
  las variantes son esperadas y se normalizan.
- `po_number`: puede estar en blanco; una orden de compra en
  blanco simplemente no puede formar un enlace de la regla (B):
  nunca se adivina.
- `doc_date`: `AAAA-MM-DD`.
- `amount`: total del documento. Las notas de crédito pueden
  registrarse positivas o negativas; el signo se normaliza.
- `tax`: parte de impuestos; puede estar en blanco, se traslada
  al registro tal cual.
- `status`: facturas: `paid` o `unpaid`; notas de crédito:
  `applied` o `unapplied`.

**Regla de no invención:** un campo que el CSV deja en blanco
permanece desconocido en cada salida. Nada se estima, se supone
ni se rellena. Una nota de crédito se marca sin aplicar solo
porque la entrada no la marca aplicada, nunca porque el motor
no encontrara una coincidencia.

Véase `samples/payables-sample.csv`: un distribuidor ficticio,
123 filas de enero a noviembre de 2026, con hallazgos plantados
de cada tipo: una factura introducida dos veces, una factura
pagada reintroducida con una variante de número, una factura
pagada dos veces, dos reemisiones con la misma orden de compra,
tres créditos nunca aplicados (uno archivado como factura
negativa) y dos créditos aplicados que se cuentan, no se marcan.

## Ejecución

```bash
python -m ap_sentinel samples/payables-sample.csv --out out
python -m ap_sentinel payables.csv --out out --today 2026-11-30
```

`--today` fija la fecha estampada en el registro (por defecto:
la fecha actual real).

Por comprador, tres archivos llegan al directorio de salida:

- `register-<buyer>-<date>.md`: el registro fechado: registros
  leídos, duplicados detenidos y por recuperar, créditos sin
  aplicar y aplicados, total en juego, y cada hallazgo con los
  registros exactos detrás (fila de origen, número, fecha,
  importe, estado).
- `register-<buyer>-<date>.json`: el mismo registro,
  estructurado.
- `recovery-pack-<buyer>-<date>.md`: una acción de aprobación
  por proveedor marcado (HOLD / REQUEST A REFUND OR CREDIT /
  APPLY CREDIT) con redacción neutral respecto a los
  proveedores, EN con una sección FR. Borrador interno; las
  cifras son los datos de cuentas por pagar propios del
  comprador, no precios.

## Pruebas

```bash
python -m pytest tests/ -q
```

19 pruebas: normalización de variantes de proveedor y de
número, detección de duplicados exactos y aproximados,
clasificación de pagados dos veces (incl. el caso en que la
copia pagada es la que se conserva y la división en tres
copias), seguimiento de créditos sin aplicar, reclasificación
de la factura negativa, deduplicación de importes entre patrones
solapados, la regla de no invención para importes en blanco, y
el archivo de ejemplo de principio a fin contra sus totales
plantados.

## Límites honestos

- **Prototipo.** Solo entrada CSV: sin flujos de cuentas por
  pagar en directo, sin OCR. La especificación de construcción
  en producción (IDEAS.md n.º 32) contempla primero una tubería
  por lotes en CUDA para la extracción de facturas en PDF y
  escaneadas y conectores de flujo en directo; este prototipo
  prueba el motor de coincidencia, el registro y el paquete
  sobre datos exportados.
- La coincidencia vale lo que vale la exportación que produjo el
  CSV; el centinela lee, no verifica contra los documentos de
  origen.
- Las reglas de casi duplicado son deliberadamente estrechas (un
  número compartido o una orden de compra compartida, más una
  tolerancia de importe ajustada y una ventana de fechas). Dos
  facturas realmente distintas que simplemente cuestan lo mismo
  nunca se marcan, y, por la misma razón, un duplicado
  introducido con otra orden de compra, otro número y una fecha
  movida pasará inadvertido. El registro es una segunda lectura,
  no una prueba.
- Una nota de crédito está «sin aplicar» exactamente en la
  medida en que la entrada lo dice; si la exportación marca las
  aplicaciones en un campo de texto libre en lugar de la columna
  de estado, ese mapeo es una decisión del conector, no algo que
  el motor adivine.
- Las decisiones de pago, proveedor y compra quedan en el
  comprador, nunca en la máquina; cada acción del paquete espera
  una marca humana.
