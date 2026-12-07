"""tienda.py — Lógica del negocio, sin nada de Telegram (fácil de probar).

- Catalogo: productos leídos de un JSON.
- Carrito: lo que el cliente va agregando.
- Pedidos: se guardan en SQLite (archivo local), con estado pendiente/entregado.

Los precios se manejan en CENTAVOS (enteros) para evitar errores de redondeo
con decimales.
"""
import json
import sqlite3
from datetime import datetime

MAX_POR_PRODUCTO = 20


def formato_precio(centavos):
    return f"${centavos / 100:,.2f}"


class Catalogo:
    def __init__(self, productos, nombre_negocio="Mi negocio", horario=""):
        self.nombre_negocio = nombre_negocio
        self.horario = horario
        self._productos = {}
        for p in productos:
            self._productos[str(p["id"])] = {
                "id": str(p["id"]), "nombre": p["nombre"],
                "categoria": p["categoria"],
                "precio": int(round(float(p["precio"]) * 100)),
            }

    @classmethod
    def desde_json(cls, ruta):
        with open(ruta, encoding="utf-8") as f:
            d = json.load(f)
        return cls(d["productos"], d.get("nombre_negocio", "Mi negocio"),
                   d.get("horario", ""))

    def categorias(self):
        vistas = []
        for p in self._productos.values():
            if p["categoria"] not in vistas:
                vistas.append(p["categoria"])
        return vistas

    def por_categoria(self, categoria):
        return [p for p in self._productos.values() if p["categoria"] == categoria]

    def producto(self, producto_id):
        return self._productos.get(str(producto_id))


class Carrito:
    def __init__(self):
        self.items = {}  # id de producto -> cantidad

    def agregar(self, producto_id):
        """Devuelve False si ya llegó al máximo por producto."""
        actual = self.items.get(producto_id, 0)
        if actual >= MAX_POR_PRODUCTO:
            return False
        self.items[producto_id] = actual + 1
        return True

    def quitar(self, producto_id):
        if producto_id in self.items:
            self.items[producto_id] -= 1
            if self.items[producto_id] <= 0:
                del self.items[producto_id]

    def vaciar(self):
        self.items.clear()

    @property
    def vacio(self):
        return not self.items

    def lineas(self, catalogo):
        """[(producto, cantidad)] ignorando ids que ya no existan en el catálogo."""
        out = []
        for pid, cant in self.items.items():
            p = catalogo.producto(pid)
            if p:
                out.append((p, cant))
        return out

    def total(self, catalogo):
        return sum(p["precio"] * c for p, c in self.lineas(catalogo))


class Pedidos:
    """Almacén de pedidos en SQLite."""

    def __init__(self, ruta="pedidos.db"):
        self.ruta = ruta
        with self._con() as con:
            con.execute("""CREATE TABLE IF NOT EXISTS pedidos (
                id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER NOT NULL,
                cliente TEXT NOT NULL, total INTEGER NOT NULL,
                estado TEXT NOT NULL DEFAULT 'pendiente', creado TEXT NOT NULL)""")
            con.execute("""CREATE TABLE IF NOT EXISTS items (
                pedido_id INTEGER NOT NULL REFERENCES pedidos(id),
                nombre TEXT NOT NULL, cantidad INTEGER NOT NULL, precio INTEGER NOT NULL)""")

    def _con(self):
        con = sqlite3.connect(self.ruta)
        con.row_factory = sqlite3.Row
        return con

    def crear(self, chat_id, cliente, lineas, total):
        with self._con() as con:
            cur = con.execute(
                "INSERT INTO pedidos (chat_id, cliente, total, creado) VALUES (?,?,?,?)",
                (chat_id, cliente, total, datetime.now().isoformat(timespec="seconds")))
            pid = cur.lastrowid
            con.executemany(
                "INSERT INTO items (pedido_id, nombre, cantidad, precio) VALUES (?,?,?,?)",
                [(pid, p["nombre"], c, p["precio"]) for p, c in lineas])
        return pid

    def obtener(self, pedido_id):
        with self._con() as con:
            ped = con.execute("SELECT * FROM pedidos WHERE id=?", (pedido_id,)).fetchone()
            if not ped:
                return None
            items = con.execute("SELECT nombre, cantidad, precio FROM items WHERE pedido_id=?",
                                (pedido_id,)).fetchall()
        return {**dict(ped), "items": [dict(i) for i in items]}

    def pendientes(self):
        with self._con() as con:
            ids = [r["id"] for r in con.execute(
                "SELECT id FROM pedidos WHERE estado='pendiente' ORDER BY id")]
        return [self.obtener(i) for i in ids]

    def marcar_entregado(self, pedido_id):
        """True si estaba pendiente y se marcó; False si no existe o ya estaba entregado."""
        with self._con() as con:
            cur = con.execute(
                "UPDATE pedidos SET estado='entregado' WHERE id=? AND estado='pendiente'",
                (pedido_id,))
            return cur.rowcount == 1
