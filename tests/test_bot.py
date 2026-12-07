import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bot import ErrorTelegram, Manejador
from tienda import Carrito, Catalogo, Pedidos, formato_precio

CATALOGO = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "catalogo.ejemplo.json")
ADMIN, CLIENTE = 111, 222


class FakeAPI:
    """Sustituye a Telegram: guarda cada llamada para poder comprobarla."""

    def __init__(self):
        self.llamadas = []
        self.fallar_edicion = None

    def llamar(self, metodo, **params):
        if metodo == "editMessageText" and self.fallar_edicion:
            raise ErrorTelegram(self.fallar_edicion)
        self.llamadas.append((metodo, params))
        return {}

    def enviados(self, chat_id):
        return [p["text"] for m, p in self.llamadas
                if m == "sendMessage" and p["chat_id"] == chat_id]

    def avisos(self):
        return [p.get("text") for m, p in self.llamadas if m == "answerCallbackQuery"]


@pytest.fixture
def bot(tmp_path):
    api = FakeAPI()
    m = Manejador(api, Catalogo.desde_json(CATALOGO), Pedidos(str(tmp_path / "p.db")), ADMIN)
    return m, api


def boton(data, user=CLIENTE, mid=10):
    return {"update_id": 1, "callback_query": {
        "id": "cb1", "data": data, "from": {"id": user, "first_name": "Sofía"},
        "message": {"message_id": mid, "chat": {"id": user}}}}


def mensaje(texto, user=CLIENTE):
    return {"update_id": 2, "message": {"chat": {"id": user}, "from": {"id": user},
                                         "text": texto}}


# ---------- lógica de negocio ----------
def test_precios_en_centavos_sin_error_de_redondeo():
    # 0.29*100 = 28.999999999999996 y 1.15*100 = 114.99999999999999 en coma flotante
    c = Catalogo([{"id": "a", "nombre": "A", "categoria": "X", "precio": 0.29},
                  {"id": "b", "nombre": "B", "categoria": "X", "precio": 1.15}])
    assert c.producto("a")["precio"] == 29
    assert c.producto("b")["precio"] == 115
    car = Carrito()
    car.agregar("a"); car.agregar("b")
    assert car.total(c) == 144
    assert formato_precio(car.total(c)) == "$1.44"


def test_carrito_agregar_quitar_y_limite():
    car = Carrito()
    for _ in range(20):
        assert car.agregar("x")
    assert car.agregar("x") is False            # máximo 20 por producto
    car.quitar("x")
    assert car.items["x"] == 19
    car.vaciar()
    assert car.vacio


def test_pedidos_persisten_y_se_entregan_una_sola_vez(tmp_path):
    cat = Catalogo.desde_json(CATALOGO)
    ped = Pedidos(str(tmp_path / "p.db"))
    pid = ped.crear(1, "Ana", [(cat.producto("cafe-am"), 2)], 7000)
    assert ped.obtener(pid)["items"][0]["cantidad"] == 2
    assert len(ped.pendientes()) == 1
    assert ped.marcar_entregado(pid) is True
    assert ped.marcar_entregado(pid) is False   # no se entrega dos veces
    assert ped.pendientes() == []
    assert Pedidos(str(tmp_path / "p.db")).obtener(pid) is not None   # sobrevive al reinicio


# ---------- flujo en Telegram ----------
def test_start_muestra_bienvenida_con_botones(bot):
    m, api = bot
    m.procesar(mensaje("/start"))
    texto = api.enviados(CLIENTE)[0]
    assert "Cafetería Demo" in texto
    assert api.llamadas[0][1]["reply_markup"]["inline_keyboard"]


def test_flujo_completo_pedido_y_entrega(bot):
    m, api = bot
    m.procesar(boton("add:cafe-am"))
    m.procesar(boton("add:cafe-am"))
    m.procesar(boton("add:cheesecake"))
    m.procesar(boton("cart"))
    vista = [p for mt, p in api.llamadas if mt == "editMessageText"][-1]["text"]
    assert "2 × Café americano — $70.00" in vista
    assert "Total: $135.00" in vista             # 70 + 65

    m.procesar(boton("confirm"))
    assert any("Pedido #1 recibido" in t for t in api.enviados(CLIENTE))
    aviso_dueno = api.enviados(ADMIN)[-1]
    assert "Pedido #1 de Sofía" in aviso_dueno and "$135.00" in aviso_dueno
    assert m._carrito(CLIENTE).vacio             # el carrito se vació

    m.procesar(boton("done:1", user=ADMIN))
    assert any("está listo" in t for t in api.enviados(CLIENTE))   # el cliente recibe el aviso


def test_cliente_no_puede_marcar_entregado(bot):
    m, api = bot
    m.procesar(boton("add:cafe-am")); m.procesar(boton("confirm"))
    m.procesar(boton("done:1", user=CLIENTE))
    assert m.pedidos.obtener(1)["estado"] == "pendiente"
    assert "Solo el dueño" in api.avisos()[-1]


def test_sin_admin_configurado_nadie_puede_entregar(tmp_path):
    api = FakeAPI()
    m = Manejador(api, Catalogo.desde_json(CATALOGO), Pedidos(str(tmp_path / "p.db")), None)
    m.procesar(boton("add:cafe-am")); m.procesar(boton("confirm"))
    m.procesar(boton("done:1", user=0))
    assert m.pedidos.obtener(1)["estado"] == "pendiente"


def test_confirmar_con_carrito_vacio_no_crea_pedido(bot):
    m, api = bot
    m.procesar(boton("confirm"))
    assert m.pedidos.pendientes() == []
    assert "vacío" in api.avisos()[-1]


def test_datos_de_boton_manipulados_se_ignoran(bot):
    m, api = bot
    for malo in ("add:../../etc", "cat:999", "cat:-1", "done:abc", "rem:zzz", "algo:raro", ""):
        m.procesar(boton(malo))                  # no debe lanzar excepción
    assert m._carrito(CLIENTE).vacio
    assert m.pedidos.pendientes() == []


def test_pedidos_solo_para_el_dueno(bot):
    m, api = bot
    m.procesar(mensaje("/pedidos", user=CLIENTE))
    assert "solo para el dueño" in api.enviados(CLIENTE)[-1]
    m.procesar(boton("add:cafe-am")); m.procesar(boton("confirm"))
    m.procesar(mensaje("/pedidos", user=ADMIN))
    assert "Pedido #1" in api.enviados(ADMIN)[-1]


def test_editar_mensaje_sin_cambios_no_es_error(bot):
    m, api = bot
    api.fallar_edicion = "Bad Request: message is not modified"
    m.procesar(boton("menu"))                    # no debe lanzar
    api.fallar_edicion = "Bad Request: otro problema"
    with pytest.raises(ErrorTelegram):
        m.procesar(boton("menu"))                # los errores reales sí se propagan


def test_texto_libre_responde_con_ayuda(bot):
    m, api = bot
    m.procesar(mensaje("quiero una pizza"))
    assert "No entendí" in api.enviados(CLIENTE)[-1]


def test_error_de_red_no_filtra_el_token(monkeypatch):
    import requests
    from bot import TelegramAPI

    def falla(*a, **k):
        raise requests.ConnectionError("https://api.telegram.org/botSECRETO123/x falló")
    monkeypatch.setattr(requests, "post", falla)
    with pytest.raises(ErrorTelegram) as e:
        TelegramAPI("SECRETO123").llamar("getUpdates")
    assert "SECRETO123" not in str(e.value)
