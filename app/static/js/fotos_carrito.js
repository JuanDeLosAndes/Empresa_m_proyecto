document.querySelectorAll('[data-foto-carrito]').forEach(imagen => {
    const leyenda = imagen.parentElement.querySelector('small');
    function usarRespaldo() {
        const referencia = imagen.dataset.referencia;
        const siguiente = referencia || imagen.dataset.sinFoto;
        imagen.dataset.referencia = '';
        if (!referencia) imagen.removeEventListener('error', usarRespaldo);
        leyenda.hidden = false;
        leyenda.textContent = referencia ? 'Imagen de referencia de la categoría' : 'Sin foto disponible';
        imagen.alt = referencia ? 'Referencia de ' + imagen.dataset.categoria : 'Sin foto disponible';
        if (imagen.getAttribute('src') !== siguiente) imagen.src = siguiente;
    }
    imagen.addEventListener('error', usarRespaldo);
    if (imagen.complete && imagen.naturalWidth === 0) usarRespaldo();
});