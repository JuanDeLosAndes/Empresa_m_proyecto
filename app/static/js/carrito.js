const pesos = new Intl.NumberFormat('es-CO', {maximumFractionDigits: 2});
const estadoCarrito = document.getElementById('estado-carrito');
const pagar = document.querySelector('.btn-pagar');
const duraciones = new Map();
let cambios = Promise.resolve();

// La sesión del carrito viaja en una cookie. Procesar los cambios en orden evita
// que dos respuestas simultáneas sobrescriban la duración de otra máquina.
function encolar(accion) {
    cambios = cambios.then(accion).catch(error => {
        estadoCarrito.textContent = error.message || 'No se pudo guardar el carrito.';
    });
    return cambios;
}

async function solicitar(fila, opciones) {
    const respuesta = await fetch('/api/carrito/items/' + fila.dataset.id, opciones);
    if (!respuesta.ok) {
        const datos = await respuesta.json().catch(() => ({}));
        throw new Error(typeof datos.detail === 'string' ? datos.detail : 'No se pudo guardar el carrito.');
    }
    return respuesta.json();
}

async function guardar(fila, horas) {
    if (horas === Number(fila.dataset.horasGuardadas)) return;
    fila.dataset.horasGuardadas = '';
    estadoCarrito.textContent = 'Guardando…';
    const datos = await solicitar(fila, {
        method: 'PATCH', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({horas})
    });
    fila.dataset.horasGuardadas = datos.horas;
    fila.querySelector('.total-precio').textContent = '$' + pesos.format(datos.total_linea) + ' COP';
    for (const [id, valor] of Object.entries({subtotal: datos.subtotal, impuesto: datos.iva, total: datos.total})) {
        document.getElementById(id).textContent = '$' + pesos.format(valor);
    }
    estadoCarrito.textContent = 'Duración actualizada: ' + datos.horas + ' h.';
}

function bloquear(bloqueado) {
    for (const elemento of document.querySelectorAll('[data-duracion], .btn-eliminar, .btn-pagar')) {
        elemento.disabled = bloqueado;
    }
}

document.querySelectorAll('.carrito-item').forEach(fila => {
    const duracion = new DuracionAlquiler(fila.querySelector('[data-duracion]'),
        () => { estadoCarrito.textContent = ''; },
        control => {
            const horas = control.total();
            if (horas !== null) encolar(() => guardar(fila, horas));
        }
    );
    duraciones.set(fila, duracion);
    fila.querySelector('.btn-eliminar').addEventListener('click', () => {
        if (!confirm('¿Eliminar esta máquina del carrito?')) return;
        bloquear(true);
        encolar(async () => {
            try {
                await solicitar(fila, {method: 'DELETE'});
                location.reload();
            } catch (error) {
                bloquear(false);
                throw error;
            }
        });
    });
});

pagar?.addEventListener('click', () => {
    for (const duracion of duraciones.values()) {
        if (!duracion.validar()) {
            duracion.horas.focus();
            return;
        }
    }
    bloquear(true);
    encolar(async () => {
        try {
            for (const [fila, duracion] of duraciones) await guardar(fila, duracion.total());
            location.assign('/checkout');
        } catch (error) {
            bloquear(false);
            throw error;
        }
    });
});