# bot-pedidos-telegram

Bot de **Telegram para tomar pedidos** de un negocio pequeño (cafetería, taquería, papelería, florería…). El cliente arma su pedido con botones, y el dueño recibe cada pedido en su Telegram y lo marca como entregado con un toque. Sin apps que instalar ni llamadas.

> Demo con un catálogo de ejemplo ("Cafetería Demo"). Se adapta a cualquier negocio editando un archivo JSON.

## Cómo funciona

```
CLIENTE                                         DUEÑO
/start → Ver menú → categoría → ➕ producto
        → Mi carrito → ✅ Confirmar pedido ───▶ 🔔 Pedido #12 de Sofía
                                                  2 × Café americano — $70.00
        ◀── ✅ Pedido #12 recibido                Total: $135.00
                                                  [✅ Marcar entregado]
        ◀── 🎉 Tu pedido #12 está listo ◀────────  (toca el botón)
```

- **Cliente:** menú por categorías, carrito con ➕/➖, total y confirmación.
- **Dueño:** aviso inmediato de cada pedido, `/pedidos` para ver los pendientes y botón para marcar entregado (el cliente recibe el aviso).
- Los pedidos se guardan en **SQLite** y sobreviven a reinicios.

## Capturas (bot funcionando en Telegram)

| Pedido completo: carrito, confirmación, aviso al dueño y entrega | Bienvenida, menú por categorías y horario |
|---|---|
| ![Flujo de un pedido](docs/flujo-pedido.png) | ![Menú y bienvenida](docs/menu-y-bienvenida.png) |

En la captura el mismo usuario hace de cliente y de dueño, por eso los dos mensajes aparecen en el mismo chat. Con cuentas distintas, el aviso del pedido le llega solo al dueño.

## Puesta en marcha

1. En Telegram habla con **@BotFather** → `/newbot` → copia el *token*.
2. Averigua tu **id de Telegram** (por ejemplo con el bot @userinfobot). Ese será el del dueño.
3. Instala y ejecuta:

```bash
pip install -r requirements.txt
export TELEGRAM_TOKEN="el-token-de-botfather"
export ADMIN_CHAT_ID="tu-id-numerico"
python bot.py
```

4. Abre tu bot en Telegram y escribe `/start`.

| Variable | Para qué |
|---|---|
| `TELEGRAM_TOKEN` | Token del bot (obligatoria) |
| `ADMIN_CHAT_ID` | Quién recibe los pedidos y puede marcarlos entregados |
| `CATALOGO` | Ruta de tu catálogo JSON (por defecto `catalogo.ejemplo.json`) |
| `PEDIDOS_DB` | Ruta de la base de datos (por defecto `pedidos.db`) |

## Adáptalo a tu negocio

Edita `catalogo.ejemplo.json` (o crea el tuyo): nombre del negocio, horario y productos con `id`, `nombre`, `categoria` y `precio`.

## Decisiones de diseño

- **Precios en centavos (enteros)**, no decimales, para evitar errores de redondeo (por ejemplo, `0.29 × 100` en coma flotante da `28.999…`).
- **Seguridad:** solo el dueño puede marcar pedidos como entregados; los datos de los botones se validan (un botón manipulado se ignora); el token **no aparece en los mensajes de error**; el token y la base de datos no se versionan.
- **Lógica separada de Telegram** (`tienda.py`), por eso se prueba sin conexión.
- Solo usa `requests` (long polling), ligero para un servidor pequeño.

## Pruebas

```bash
python -m pytest -q tests      # 13 pruebas, no necesitan internet
```

Las pruebas usan una API de Telegram simulada y cubren el flujo completo, los permisos del dueño, botones manipulados, redondeo de precios y que el token no se filtre.

## Limitaciones (es una demo)

- El carrito vive en memoria: si el bot se reinicia, los carritos abiertos se pierden (los pedidos confirmados no).
- No cobra en línea. El pago se acuerda con el negocio (efectivo, transferencia…).
- Un solo negocio por bot.

## Siguientes pasos posibles

Pagos en línea, horarios de atención automáticos, notas por producto, reporte diario de ventas para el dueño.

## Tecnologías

Python · Telegram Bot API · SQLite · requests · pytest

## Autor

Alan David López Rojas — Ingeniero en Desarrollo de Software. Hecho con asistencia de IA; el diseño, las pruebas y la revisión son del autor.

## Licencia

MIT
