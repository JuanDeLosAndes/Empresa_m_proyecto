// El detalle y el carrito envían la duración completa en horas.
class DuracionAlquiler {
    constructor(grupo, alEditar, alConfirmar) {
        this.dias = grupo.querySelector('[data-dias]');
        this.horas = grupo.querySelector('[data-horas]');
        this.aviso = grupo.querySelector('[data-error-duracion]');

        grupo.addEventListener('input', () => {
            this.validar();
            alEditar(this);
        });
        grupo.addEventListener('change', () => {
            if (!this.validar()) return;
            const total = this.total();
            this.dias.value = Math.floor(total / 24);
            this.horas.value = total % 24;
            alConfirmar(this);
        });
    }

    get porDias() {
        return this.total() >= 24;
    }

    total() {
        const dias = this.dias.valueAsNumber;
        const horas = this.horas.valueAsNumber;
        if (![dias, horas].every(n => Number.isSafeInteger(n) && n >= 0)) return null;
        const total = dias * 24 + horas;
        return total >= 1 && total <= 2147483647 ? total : null;
    }

    validar() {
        const valido = this.total() !== null;
        this.aviso.textContent = valido ? '' :
            'Usa números enteros de cero en adelante. El total debe estar entre 1 y 2.147.483.647 horas.';
        return valido;
    }
}
