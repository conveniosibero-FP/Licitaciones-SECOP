"""Almacenamiento local en SQLite. Cada tabla guarda documentos JSON."""
import json
import sqlite3
from contextlib import closing

TABLAS = ("ajustes", "procesos", "evaluaciones", "seguimiento")


class Datos:
    def __init__(self, ruta):
        self.ruta = str(ruta)
        with closing(self._con()) as c, c:
            for t in TABLAS:
                c.execute(f"create table if not exists {t}(id text primary key, json text not null)")

    def _con(self):
        return sqlite3.connect(self.ruta, timeout=15)

    def leer(self, tabla, clave, defecto=None):
        with closing(self._con()) as c:
            f = c.execute(f"select json from {tabla} where id=?", (clave,)).fetchone()
        return json.loads(f[0]) if f else defecto

    def todos(self, tabla):
        with closing(self._con()) as c:
            return {k: json.loads(v) for k, v in c.execute(f"select id,json from {tabla}")}

    def guardar(self, tabla, clave, valor):
        self.guardar_varios(tabla, {clave: valor})

    def guardar_varios(self, tabla, valores):
        with closing(self._con()) as c, c:
            c.executemany(f"insert or replace into {tabla}(id,json) values(?,?)",
                          [(k, json.dumps(v, ensure_ascii=False)) for k, v in valores.items()])

    def borrar(self, tabla, clave):
        with closing(self._con()) as c, c:
            c.execute(f"delete from {tabla} where id=?", (clave,))
