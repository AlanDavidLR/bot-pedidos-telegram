#!/usr/bin/env python3
"""bot.py — Bot de pedidos para Telegram (long polling, solo `requests`).

Cliente:  /start → menú por categorías → agrega productos → carrito → confirma.
Dueño:    recibe cada pedido con un botón "Marcar entregado"; /pedidos lista
          los pendientes. Al entregar, el cliente recibe un aviso.

Variables de entorno:
    TELEGRAM_TOKEN   token del bot (BotFather)            [obligatoria]
    ADMIN_CHAT_ID    tu id de Telegram (el dueño)         [recomendada]
    CATALOGO         ruta del JSON (def. catalogo.ejemplo.json)
    PEDIDOS_DB       ruta de la base SQLite (def. pedidos.db)
"""
import logging
import os
import time

import requests

from tienda import Carrito, Catalogo, Pedidos, formato_precio

log = logging.getLogger("bot-pedidos")


class ErrorTelegram(Exception):
    pass


class TelegramAPI:
    def __init__(self, token):
        self._base = f"https://api.telegram.org/bot{token}/"

    def llamar(self, metodo, **params):
        try:
            r = requests.post(self._base + metodo, json=params, timeout=40)
            data = r.json()
        except (requests.RequestException, ValueError):
            # No se incluye la excepción original: su texto trae la URL con el token.
            raise ErrorTelegram(f"Fallo de red o respuesta inválida en {metodo}") from None
        if not data.get("ok"):
            raise ErrorTelegram(f"{metodo}: {data.get('description', 'error')}")
        return data["result"]


def _teclado(filas):
    return {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in fila]
                                for fila in filas]}


class Manejador:
    """Traduce mensajes y botones de Telegram en acciones del negocio."""

    def __init__(self, api, catalogo, pedidos, admin_id=None):
        self.api = api
        self.cat = catalogo
        self.pedidos = pedidos
        self.admin_id = int(admin_id) if admin_id else None
        self.carritos = {}  # chat_id -> Carrito (en memoria: es una demo)

    # ---------- entrada ----------
    def procesar(self, update):
        if "message" in update:
            self._mensaje(update["message"])
        elif "callback_query" in update:
            self._callback(update["callback_query"])

    def _carrito(self, chat_id):
        return self.carritos.setdefault(chat_id, Carrito())

    def _es_admin(self, user_id):
        return self.admin_id is not None and user_id == self.admin_id

    def _mensaje(self, msg):
        chat_id = msg["chat"]["id"]
        texto = (msg.get("text") or "").strip().lower()
        if texto in ("/start", "/inicio"):
            self._inicio(chat_id)
        elif texto == "/menu":
            self._menu(chat_id)
        elif texto == "/carrito":
            self._carrito_vista(chat_id)
        elif texto == "/pedidos":
            self._lista_pedidos(chat_id, msg.get("from", {}).get("id"))
        else:
            self._enviar(chat_id, "No entendí 🤔. Usa el botón «Ver menú» o escribe /start.",
                         _teclado([[("🍽 Ver menú", "menu")]]))

    def _callback(self, cb):
        chat_id = cb["message"]["chat"]["id"]
        mid = cb["message"]["message_id"]
        user_id = cb["from"]["id"]
        datos = cb.get("data", "")
        accion, _, arg = datos.partition(":")
        aviso = None

        if accion == "menu":
            self._menu(chat_id, mid)
        elif accion == "inicio":
            self._inicio(chat_id, mid)
        elif accion == "cat" and arg.isdigit():
            self._categoria(chat_id, int(arg), mid)
        elif accion == "add":
            aviso = self._agregar(chat_id, arg)
        elif accion == "rem":
            self._carrito(chat_id).quitar(arg)
            self._carrito_vista(chat_id, mid)
        elif accion == "cart":
            self._carrito_vista(chat_id, mid)
        elif accion == "clear":
            self._carrito(chat_id).vaciar()
            self._carrito_vista(chat_id, mid)
        elif accion == "confirm":
            aviso = self._confirmar(chat_id, cb["from"])
        elif accion == "done" and arg.isdigit():
            aviso = self._entregar(int(arg), user_id)
        elif accion == "horario":
            aviso = self.cat.horario or "Sin horario registrado."
        # Siempre se responde al callback para quitar el "reloj" del botón
        params = {"callback_query_id": cb["id"]}
        if aviso:
            params["text"] = aviso
        self.api.llamar("answerCallbackQuery", **params)

    # ---------- vistas ----------
    def _inicio(self, chat_id, mid=None):
        texto = (f"¡Hola! Bienvenido a {self.cat.nombre_negocio} 👋\n"
                 "Arma tu pedido desde aquí, sin llamadas ni esperas.")
        kb = _teclado([[("🍽 Ver menú", "menu")], [("🛒 Mi carrito", "cart")],
                       [("🕒 Horario", "horario")]])
        self._mostrar(chat_id, mid, texto, kb)

    def _menu(self, chat_id, mid=None):
        filas = [[(c, f"cat:{i}")] for i, c in enumerate(self.cat.categorias())]
        filas.append([("🛒 Mi carrito", "cart")])
        self._mostrar(chat_id, mid, "¿Qué se te antoja? Elige una categoría:", _teclado(filas))

    def _categoria(self, chat_id, indice, mid=None):
        cats = self.cat.categorias()
        if not 0 <= indice < len(cats):
            return
        filas = [[(f"➕ {p['nombre']} · {formato_precio(p['precio'])}", f"add:{p['id']}")]
                 for p in self.cat.por_categoria(cats[indice])]
        filas.append([("⬅️ Categorías", "menu"), ("🛒 Mi carrito", "cart")])
        self._mostrar(chat_id, mid, f"{cats[indice]}: toca para agregar", _teclado(filas))

    def _agregar(self, chat_id, producto_id):
        p = self.cat.producto(producto_id)
        if not p:
            return "Ese producto ya no está disponible."
        if not self._carrito(chat_id).agregar(p["id"]):
            return "Llegaste al máximo para este producto."
        return f"Agregado: {p['nombre']}"

    def _carrito_vista(self, chat_id, mid=None):
        car = self._carrito(chat_id)
        lineas = car.lineas(self.cat)
        if not lineas:
            self._mostrar(chat_id, mid, "Tu carrito está vacío 🛒",
                          _teclado([[("🍽 Ver menú", "menu")]]))
            return
        texto = ["🛒 Tu pedido:"]
        for p, c in lineas:
            texto.append(f"{c} × {p['nombre']} — {formato_precio(p['precio'] * c)}")
        texto.append(f"\nTotal: {formato_precio(car.total(self.cat))}")
        filas = [[(f"➖ {p['nombre']}", f"rem:{p['id']}")] for p, _ in lineas]
        filas.append([("✅ Confirmar pedido", "confirm")])
        filas.append([("🗑 Vaciar", "clear"), ("🍽 Seguir pidiendo", "menu")])
        self._mostrar(chat_id, mid, "\n".join(texto), _teclado(filas))

    # ---------- pedidos ----------
    def _confirmar(self, chat_id, usuario):
        car = self._carrito(chat_id)
        lineas = car.lineas(self.cat)
        if not lineas:
            return "Tu carrito está vacío."
        total = car.total(self.cat)
        cliente = usuario.get("first_name") or "Cliente"
        pid = self.pedidos.crear(chat_id, cliente, lineas, total)
        car.vaciar()
        self._enviar(chat_id, f"✅ ¡Pedido #{pid} recibido! Total {formato_precio(total)}.\n"
                              "Te avisamos por aquí cuando esté listo.",
                     _teclado([[("🍽 Hacer otro pedido", "menu")]]))
        if self.admin_id:
            self._enviar(self.admin_id, self._texto_pedido(self.pedidos.obtener(pid)),
                         _teclado([[("✅ Marcar entregado", f"done:{pid}")]]))
        return None

    def _entregar(self, pedido_id, user_id):
        if not self._es_admin(user_id):
            return "Solo el dueño puede hacer esto."
        if not self.pedidos.marcar_entregado(pedido_id):
            return "Ese pedido ya estaba entregado o no existe."
        ped = self.pedidos.obtener(pedido_id)
        self._enviar(ped["chat_id"], f"🎉 Tu pedido #{pedido_id} está listo. ¡Gracias!")
        return f"Pedido #{pedido_id} entregado ✔"

    def _lista_pedidos(self, chat_id, user_id):
        if not self._es_admin(user_id):
            self._enviar(chat_id, "Este comando es solo para el dueño del negocio.")
            return
        pendientes = self.pedidos.pendientes()
        if not pendientes:
            self._enviar(chat_id, "No hay pedidos pendientes 🎉")
            return
        for ped in pendientes:
            self._enviar(chat_id, self._texto_pedido(ped),
                         _teclado([[("✅ Marcar entregado", f"done:{ped['id']}")]]))

    @staticmethod
    def _texto_pedido(ped):
        lineas = [f"🔔 Pedido #{ped['id']} de {ped['cliente']}"]
        for i in ped["items"]:
            lineas.append(f"{i['cantidad']} × {i['nombre']} — {formato_precio(i['precio'] * i['cantidad'])}")
        lineas.append(f"Total: {formato_precio(ped['total'])}")
        return "\n".join(lineas)

    # ---------- envío ----------
    def _enviar(self, chat_id, texto, teclado=None):
        params = {"chat_id": chat_id, "text": texto}
        if teclado:
            params["reply_markup"] = teclado
        return self.api.llamar("sendMessage", **params)

    def _mostrar(self, chat_id, mid, texto, teclado):
        """Edita el mensaje del botón (si lo hay) para no llenar el chat."""
        if mid is None:
            self._enviar(chat_id, texto, teclado)
            return
        try:
            self.api.llamar("editMessageText", chat_id=chat_id, message_id=mid,
                            text=texto, reply_markup=teclado)
        except ErrorTelegram as e:
            if "not modified" not in str(e):  # mismo contenido: no es un error real
                raise


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    token = os.environ.get("TELEGRAM_TOKEN")
    if not token:
        raise SystemExit("Falta la variable de entorno TELEGRAM_TOKEN (créalo con @BotFather).")
    aqui = os.path.dirname(os.path.abspath(__file__))
    catalogo = Catalogo.desde_json(os.environ.get(
        "CATALOGO", os.path.join(aqui, "catalogo.ejemplo.json")))
    pedidos = Pedidos(os.environ.get("PEDIDOS_DB", os.path.join(aqui, "pedidos.db")))
    admin = os.environ.get("ADMIN_CHAT_ID")
    if not admin:
        log.warning("ADMIN_CHAT_ID no definido: nadie recibirá los avisos de pedidos.")
    manejador = Manejador(TelegramAPI(token), catalogo, pedidos, admin)

    log.info("Bot iniciado (%s).", catalogo.nombre_negocio)
    offset = None
    espera = 1
    while True:
        try:
            params = {"timeout": 30, "allowed_updates": ["message", "callback_query"]}
            if offset:
                params["offset"] = offset
            for upd in manejador.api.llamar("getUpdates", **params):
                offset = upd["update_id"] + 1
                try:
                    manejador.procesar(upd)
                except Exception:  # un update malo no debe tumbar el bot
                    log.exception("Error procesando el update %s", upd.get("update_id"))
            espera = 1
        except ErrorTelegram as e:
            log.warning("%s; reintento en %ss", e, espera)
            time.sleep(espera)
            espera = min(espera * 2, 60)
        except KeyboardInterrupt:
            log.info("Bot detenido.")
            break


if __name__ == "__main__":
    main()
