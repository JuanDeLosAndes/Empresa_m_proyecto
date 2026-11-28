from app.database import transaccion
from app.models.credenciales import CampoInvalido, confirmar_clave, validar_contrasena
from app.security import hash_password, verify_password


# Los identificadores SQL se eligen por el tipo autenticado en el servidor.
_CUENTAS = {
    "persona_natural": ("usuarios", "id_usuario", "persona"),
    "empresa": ("empresas", "id_empresa", "empresa"),
}


def _titular(db, tipo, ident, actual):
    tabla, clave, _ = _CUENTAS[tipo]
    fila = db.execute(f"SELECT contrasena_hash FROM {tabla} WHERE {clave} = ?", (ident,)).fetchone()
    if not fila or not verify_password(actual, fila["contrasena_hash"]):
        raise CampoInvalido("actual", "La contraseña actual es incorrecta.")
    return tabla, clave, fila["contrasena_hash"]


def cambiar_nombre(tipo, ident, nombre, actual):
    nombre = nombre.strip()
    if not 1 <= len(nombre) <= 120:
        raise CampoInvalido("nombre", "Escribe un nombre de 1 a 120 caracteres.")
    with transaccion(serializar="registro") as db:
        tabla, clave, huella = _titular(db, tipo, ident, actual)
        if tipo == "persona_natural" and db.execute(
            """SELECT 1 FROM usuarios u LEFT JOIN personas_naturales p USING (id_usuario)
               WHERE u.id_usuario <> ? AND (u.nombre = ? OR lower(p.correo) = lower(?) OR p.cedula = ?)""",
            (ident, nombre, nombre, nombre),
        ).fetchone():
            raise CampoInvalido("nombre", "Ese usuario ya está en uso.")
        cambio = db.execute(f"UPDATE {tabla} SET nombre = ? WHERE {clave} = ? AND contrasena_hash = ?",
                            (nombre, ident, huella))
        if not cambio.rowcount:
            raise CampoInvalido("actual", "La cuenta cambió. Introduce tu contraseña actual.")


def cambiar_clave(tipo, ident, actual, nueva, confirmacion):
    validar_contrasena(nueva)
    confirmar_clave(nueva, confirmacion)
    with transaccion(serializar="recuperacion") as db:
        tabla, clave, _ = _titular(db, tipo, ident, actual)
        db.execute(f"UPDATE {tabla} SET contrasena_hash = ? WHERE {clave} = ?", (hash_password(nueva), ident))
        db.execute("DELETE FROM recuperaciones WHERE tipo = ? AND titular = ?", (_CUENTAS[tipo][2], ident))