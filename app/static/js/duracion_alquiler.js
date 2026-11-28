class DuracionAlquiler {
    constructor(grupo, alEditar, alConfirmar) {
        this.grupo = grupo;
        this.unidad = grupo.querySelector('.unidad-alquiler');
        this.dias = grupo.querySelector('[data-dias]');
        this.horas = grupo.querySelector('[data-horas]');
        this.aviso = grupo.querySelector('[data-error-duracion]');

        grupo.addEventListener('input', evento => {
            if (evento.target.matches('input')) {
                this.validar();
                alEditar(this);
            }
        });
        grupo.addEventListener('change', evento => {
            if (evento.target === this.unidad) {
                const antes = this.dias.disabled ? this.horas.valueAsNumber :
                    this.dias.valueAsNumber * 24 + this.horas.valueAsNumber;
                const minimo = this.porDias ? 24 : 1;
                this.mostrar(Math.max(minimo, Number.isInteger(antes) ? antes : minimo), this.porDias);
            }
            this.confirmar(alConfirmar, evento.target !== this.unidad);
        });
        grupo.querySelectorAll('[data-paso]').forEach(boton => {
            boton.addEventListener('click', () => {
                const total = this.total();
                if (total === null) return this.validar();
                const nuevo = total + Number(boton.dataset.paso);
                if (nuevo < 1 || nuevo > 2147483647) return;
                this.mostrar(nuevo, this.porDias || nuevo >= 24);
                this.confirmar(alConfirmar);
            });
        });
    }

    get porDias() {
        return this.unidad.value === '24';
    }

    total() {
        const dias = this.porDias ? this.dias.valueAsNumber : 0;
        const horas = this.horas.valueAsNumber;
        const total = dias * 24 + horas;
        if (![dias, horas].every(n => Number.isInteger(n) && n >= 0)) return null;
        return total >= 1 && total <= 2147483647 ? total : null;
    }

    validar() {
        const valido = this.total() !== null;
        this.aviso.textContent = valido ? '' :
            'Usa números enteros de cero en adelante. El total debe estar entre 1 y 2.147.483.647 horas.';
        return valido;
    }

    mostrar(total, porDias) {
        this.unidad.value = porDias ? '24' : '1';
        this.grupo.querySelector('[data-grupo-dias]').hidden = !porDias;
        this.grupo.querySelector('[data-etiqueta-horas]').textContent = porDias ? 'Horas adicionales' : 'Horas';
        this.dias.disabled = !porDias;
        this.dias.value = porDias ? Math.floor(total / 24) : 0;
        this.horas.min = porDias ? 0 : 1;
        this.horas.value = porDias ? total % 24 : total;
    }

    confirmar(alConfirmar, convertir = true) {
        // Convertir después de escribir permite introducir valores como 125 completos.
        if (this.validar() && convertir && this.horas.valueAsNumber >= 24) {
            this.mostrar(this.total(), true);
        }
        alConfirmar(this);
    }
}