// A plot's own page (core/tomt.html): «Solforhold på tomten» opens the sun's path for the plot
// (sun.js). The button stays hidden without JavaScript – the suncalc.org link is there instead.
// «Avtal visning» is handled by plot-inquiry.js.

document.addEventListener('DOMContentLoaded', function(){
    const toggle = document.querySelector('[data-sun-toggle]');
    const holder = document.querySelector('[data-sun-panel]');
    if (!toggle || !holder || typeof window.sunPanel !== 'function') return;

    toggle.hidden = false;
    let drawn = false;

    toggle.addEventListener('click', function(){
        const open = toggle.getAttribute('aria-expanded') !== 'true';
        toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
        if (open && !drawn) {
            // Worked out on first open only – a few thousand sun positions
            holder.appendChild(window.sunPanel(Number(holder.dataset.lat), Number(holder.dataset.lon)));
            drawn = true;
        }
        holder.hidden = !open;
    });
});
