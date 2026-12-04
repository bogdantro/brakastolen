// Plot picker (tomtevelger) on the homepage, /tomter/ and /kontakt/: filter the plots, pick one
// in the list or on the map, and ask for a viewing (plot-inquiry.js).
// The list and the map come from the server (core/plot-picker.html), every plot a link to its own
// page, so they work without JavaScript. This script only shows, hides, sorts and selects them –
// it never rebuilds them, so keyboard focus stays where the visitor is. The plot data it filters
// on comes from the database as JSON in the page (#plot-picker-data).

document.addEventListener('DOMContentLoaded', function(){
    const root = document.querySelector('[data-plot-picker]');
    const dataScript = document.getElementById('plot-picker-data');
    if (!root || !dataScript) return;

    const PRICE_STEP = 50000;
    // Never smaller than the frame: zoomed out, the map would float with empty edges around it
    const ZOOM_MIN = 1;
    const ZOOM_MAX = 2.4;
    const ZOOM_STEP = 0.25;
    const SVG_NS = 'http://www.w3.org/2000/svg';
    // A chosen plot is put in the address, so it can be shared: /tomter/#tomt-11
    const HASH_PREFIX = '#tomt-';
    // On a phone the chosen plot's card is under the map: after a tap on the map, this much of
    // it (px) is brought into view – its name and price – while most of the map stays in sight
    const DETAIL_PEEK = 160;
    const canHover = window.matchMedia('(hover: hover)').matches;
    const scrollBehavior = window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth';

    const plots = JSON.parse(dataScript.textContent);
    const byId = new Map(plots.map(function(plot){ return [plot.id, plot]; }));
    const bySlug = new Map(plots.map(function(plot){ return [String(plot.slug), plot]; }));
    const numberFormat = new Intl.NumberFormat('nb-NO', {maximumFractionDigits: 0});

    const filters = root.querySelector('[data-picker-filters]');
    const priceMin = root.querySelector('[data-price-min]');
    const priceMax = root.querySelector('[data-price-max]');
    const cardsBox = root.querySelector('[data-cards]');
    const emptyState = cardsBox.querySelector('[data-empty]');
    const countLabel = root.querySelector('[data-count]');
    const listHint = root.querySelector('[data-list-hint]');
    const mapBox = root.querySelector('.picker-map');
    const viewport = root.querySelector('[data-map-viewport]');
    const svg = viewport.querySelector('svg');
    const plotLayer = svg.querySelector('[data-plot-layer]');
    const tooltip = root.querySelector('[data-tooltip]');
    const detail = root.querySelector('.picker-detail');
    const selectedCard = root.querySelector('[data-selected-card]');

    // The plots' cards in the list and shapes on the map, as the server rendered them
    const cardsById = new Map();
    cardsBox.querySelectorAll('.lot-card[data-id]').forEach(function(card){
        cardsById.set(Number(card.dataset.id), card);
    });
    const shapesById = new Map();
    plotLayer.querySelectorAll('.plot[data-id]').forEach(function(shape){
        shapesById.set(Number(shape.dataset.id), shape);
    });

    let selectedId = null;
    // The plot whose details are in the card now: the card is rebuilt only when this changes,
    // so a screen reader doesn't read it out again on every filter change
    let shownId = null;
    let zoom = 1;
    let panX = 0;
    let panY = 0;

    function formatPrice(value){
        return numberFormat.format(value) + ' kr';
    }

    function formatArea(value){
        return numberFormat.format(value) + ' m²';
    }

    function plotLabel(plot){
        return 'Tomt ' + plot.number;
    }

    function el(tag, className, text){
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    }

    // ------------------------------------------------------------
    // Price range – the slider covers the prices of the plots that have one
    // ------------------------------------------------------------
    const prices = plots.map(function(plot){ return plot.price; }).filter(Boolean);
    const lowestPrice = prices.length ? Math.floor(Math.min.apply(null, prices) / PRICE_STEP) * PRICE_STEP : 0;
    const highestPrice = prices.length ? Math.ceil(Math.max.apply(null, prices) / PRICE_STEP) * PRICE_STEP : 0;
    const priceField = root.querySelector('.price-field');

    if (prices.length < 2 || lowestPrice === highestPrice) {
        priceField.hidden = true;
    }
    [priceMin, priceMax].forEach(function(input){
        input.min = lowestPrice;
        input.max = highestPrice;
    });
    priceMin.value = lowestPrice;
    priceMax.value = highestPrice;

    function updatePriceRange(changed){
        let low = Number(priceMin.value);
        let high = Number(priceMax.value);
        if (low > high - PRICE_STEP) {
            if (changed === 'min') {
                priceMin.value = high - PRICE_STEP;
            } else {
                priceMax.value = low + PRICE_STEP;
            }
            low = Number(priceMin.value);
            high = Number(priceMax.value);
        }
        root.querySelector('[data-price-min-label]').textContent = formatPrice(low);
        root.querySelector('[data-price-max-label]').textContent = formatPrice(high);
        const span = (highestPrice - lowestPrice) || 1;
        const fill = root.querySelector('[data-range-fill]');
        fill.style.left = ((low - lowestPrice) / span * 100) + '%';
        fill.style.right = (100 - (high - lowestPrice) / span * 100) + '%';
    }

    // ------------------------------------------------------------
    // Filtering and sorting
    // ------------------------------------------------------------
    function filteredPlots(){
        const low = Number(priceMin.value);
        const high = Number(priceMax.value);
        const minArea = Number(filters.elements.area.value);
        const query = filters.elements.search.value.trim().toLowerCase();
        const onlyAvailable = filters.elements.only_available.checked;

        const result = plots.filter(function(plot){
            if (onlyAvailable && plot.status !== 'available') return false;
            if (minArea && !(plot.area >= minArea)) return false;
            // Plots without a price ("ta kontakt") are never hidden by the price filter
            if (!priceField.hidden && plot.price && (plot.price < low || plot.price > high)) return false;
            if (query && String(plot.number).toLowerCase().indexOf(query) === -1) return false;
            return true;
        });

        const NO_PRICE = Number.MAX_SAFE_INTEGER;
        const sorters = {
            number: function(a, b){ return String(a.number).localeCompare(String(b.number), 'nb', {numeric: true}); },
            priceAsc: function(a, b){ return (a.price || NO_PRICE) - (b.price || NO_PRICE); },
            priceDesc: function(a, b){ return (b.price || 0) - (a.price || 0); },
            areaDesc: function(a, b){ return (b.area || 0) - (a.area || 0); },
        };
        result.sort(sorters[filters.elements.sort.value] || sorters.number);
        return result;
    }

    // ------------------------------------------------------------
    // The list: show the matching cards in the chosen order, hide the rest
    // ------------------------------------------------------------
    function renderList(list){
        countLabel.textContent = list.length + (list.length === 1 ? ' tomt' : ' tomter');
        listHint.textContent = list.length ? 'Trykk på en tomt for detaljer' : 'Ingen treff med disse filtrene';
        if (emptyState) emptyState.hidden = list.length > 0;

        const visible = new Set(list.map(function(plot){ return plot.id; }));
        cardsById.forEach(function(card, id){
            const selected = id === selectedId;
            card.hidden = !visible.has(id);
            card.classList.toggle('is-selected', selected);
            card.querySelector('.lot-pick').setAttribute('aria-pressed', selected ? 'true' : 'false');
        });

        // Sorting moves the cards themselves. Only when the order really changed: moving an
        // element drops keyboard focus from it, so focus is put back afterwards.
        const wanted = list.map(function(plot){ return cardsById.get(plot.id); }).filter(Boolean);
        const current = Array.prototype.filter.call(cardsBox.children, function(card){ return !card.hidden && card.dataset.id; });
        const same = wanted.length === current.length && wanted.every(function(card, i){ return card === current[i]; });
        if (same) return;
        const focused = document.activeElement;
        wanted.forEach(function(card){ cardsBox.appendChild(card); });
        cardsById.forEach(function(card){ if (card.hidden) cardsBox.appendChild(card); });
        if (emptyState) cardsBox.appendChild(emptyState);
        if (focused && cardsBox.contains(focused) && document.activeElement !== focused) {
            focused.focus({preventScroll: true});
        }
    }

    // Scroll inside the list only. scrollIntoView would scroll the page too, and on a phone
    // that pulled the map the visitor had just tapped out of sight.
    function revealInList(card, behavior){
        const box = cardsBox.getBoundingClientRect();
        const rect = card.getBoundingClientRect();
        let delta = 0;
        if (rect.top < box.top) delta = rect.top - box.top;
        else if (rect.bottom > box.bottom) delta = rect.bottom - box.bottom;
        if (delta) cardsBox.scrollBy({top: delta, behavior: behavior || scrollBehavior});
    }

    // ------------------------------------------------------------
    // The map – one link per plot from the server; here they pick the plot instead
    // ------------------------------------------------------------
    function showTooltip(plot){
        tooltip.replaceChildren();
        tooltip.appendChild(el('strong', '', plotLabel(plot)));
        const parts = [];
        if (plot.area) parts.push(formatArea(plot.area));
        parts.push(plot.status === 'available' && plot.price ? formatPrice(plot.price) : plot.statusLabel);
        tooltip.appendChild(el('span', '', parts.join(' · ')));
        // Height and view, when the client has filled them in (Dashboard → Tomter)
        const place = [];
        if (plot.altitude) place.push('ca. ' + numberFormat.format(plot.altitude) + ' moh.');
        if (plot.view) place.push('Utsikt ' + plot.view.toLowerCase());
        if (place.length) tooltip.appendChild(el('span', 'tooltip-place', place.join(' · ')));
        tooltip.hidden = false;
    }

    function moveTooltip(e){
        const box = viewport.getBoundingClientRect();
        tooltip.style.left = Math.min(e.clientX - box.left + 14, box.width - 170) + 'px';
        tooltip.style.top = Math.max(12, e.clientY - box.top - 52) + 'px';
    }

    function renderMap(list){
        const visible = new Set(list.map(function(plot){ return plot.id; }));
        shapesById.forEach(function(shape, id){
            const plot = byId.get(id);
            if (!plot) return;
            const selected = id === selectedId;
            shape.setAttribute('class', 'plot status-' + plot.status +
                (selected ? ' is-selected' : '') + (!visible.has(id) && !selected ? ' is-filtered' : ''));
            shape.setAttribute('aria-pressed', selected ? 'true' : 'false');
        });
    }

    // A link to the plot's page without JavaScript; here a button that picks the plot.
    // Ctrl/⌘- or shift-click still opens the page itself.
    function makePicker(link, id, fromMap){
        link.setAttribute('role', 'button');
        link.addEventListener('click', function(e){
            if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
            e.preventDefault();
            choose(id, fromMap);
        });
        link.addEventListener('keydown', function(e){
            if (e.key === ' ') {
                e.preventDefault();
                choose(id, fromMap);
            }
        });
    }

    cardsById.forEach(function(card, id){
        makePicker(card.querySelector('.lot-pick'), id, false);
    });
    shapesById.forEach(function(shape, id){
        const plot = byId.get(id);
        if (!plot) return;
        makePicker(shape, id, true);
        // The hover tooltip is for mice only – on a phone a tap selects the plot instead
        shape.addEventListener('mouseenter', function(){ if (canHover) showTooltip(plot); });
        shape.addEventListener('mousemove', moveTooltip);
        shape.addEventListener('mouseleave', function(){ tooltip.hidden = true; });
    });

    // ------------------------------------------------------------
    // The card for the chosen plot
    // ------------------------------------------------------------
    function renderSelectedCard(){
        if (selectedId === shownId) return;
        shownId = selectedId;
        const plot = byId.get(selectedId);
        selectedCard.replaceChildren();
        if (!plot) {
            selectedCard.hidden = true;
            return;
        }
        selectedCard.hidden = false;

        const top = el('div', 'card-top');
        const heading = el('div');
        heading.appendChild(el('strong', '', plotLabel(plot)));
        heading.appendChild(el('span', 'status status-' + plot.status, plot.statusLabel));
        top.appendChild(heading);
        const close = el('button', 'card-close', '×');
        close.type = 'button';
        close.setAttribute('aria-label', 'Lukk detaljene');
        close.addEventListener('click', function(){
            const closedId = selectedId;
            selectedId = null;
            render();
            forgetInAddress();
            focusPlot(closedId);
        });
        top.appendChild(close);
        selectedCard.appendChild(top);

        const price = el('p', 'card-price');
        if (plot.status === 'sold') {
            price.textContent = 'Solgt';
        } else if (plot.price) {
            price.textContent = formatPrice(plot.price);
            // The asterisk leads to the one place the costs are listed
            const costs = el('small', '', ' + ');
            const costsLink = el('a', '', 'omk.*');
            costsLink.href = '#omkostninger';
            costsLink.setAttribute('aria-label', 'pluss omkostninger – se oversikten');
            costs.appendChild(costsLink);
            price.appendChild(costs);
        } else {
            price.textContent = 'Ta kontakt for pris';
        }
        selectedCard.appendChild(price);

        // The facts the client fills in for each plot (Dashboard → Tomter)
        const facts = el('dl', 'card-facts');
        [
            ['Størrelse', plot.area ? formatArea(plot.area) : ''],
            ['Høyde over havet', plot.altitude ? 'ca. ' + numberFormat.format(plot.altitude) + ' moh.' : ''],
            ['Utsikt', plot.view],
            ['Adresse', plot.street],
        ].forEach(function(row){
            if (!row[1]) return;
            const item = el('div');
            item.appendChild(el('dt', '', row[0]));
            item.appendChild(el('dd', '', row[1]));
            facts.appendChild(item);
        });
        if (facts.children.length) selectedCard.appendChild(facts);
        if (plot.note) selectedCard.appendChild(el('p', 'card-note', plot.note));

        const action = el('button', 'button');
        action.type = 'button';
        if (plot.status === 'available') {
            action.textContent = 'Avtal visning av tomten';
            action.addEventListener('click', function(){
                if (window.plotInquiry) window.plotInquiry.open(plot);
            });
        } else {
            action.textContent = plot.status === 'reserved' ? 'Tomten er reservert' : 'Tomten er solgt';
            action.disabled = true;
        }
        selectedCard.appendChild(action);

        // Solforhold: sunrise, sunset and the sun's path, opened right here in the card (sun.js)
        // – simpler than suncalc.org, which the client found hard to use. suncalc stays as a
        // link inside the panel for those who want the details.
        if (plot.lat !== null && typeof window.sunPanel === 'function') {
            const sun = el('button', 'card-sun');
            sun.type = 'button';
            sun.setAttribute('aria-expanded', 'false');
            const icon = document.createElementNS(SVG_NS, 'svg');
            icon.setAttribute('viewBox', '0 0 24 24');
            icon.setAttribute('aria-hidden', 'true');
            const rays = document.createElementNS(SVG_NS, 'path');
            rays.setAttribute('d', 'M12 2v2.5M12 19.5V22M2 12h2.5M19.5 12H22M4.9 4.9l1.8 1.8M17.3 17.3l1.8 1.8M4.9 19.1l1.8-1.8M17.3 6.7l1.8-1.8');
            const disc = document.createElementNS(SVG_NS, 'circle');
            disc.setAttribute('cx', '12');
            disc.setAttribute('cy', '12');
            disc.setAttribute('r', '4.5');
            icon.appendChild(rays);
            icon.appendChild(disc);
            sun.appendChild(icon);
            sun.appendChild(el('span', '', 'Solforhold på tomten'));
            selectedCard.appendChild(sun);

            let panel = null;
            sun.addEventListener('click', function(){
                const open = sun.getAttribute('aria-expanded') !== 'true';
                sun.setAttribute('aria-expanded', open ? 'true' : 'false');
                if (open && !panel) {
                    // Worked out on first open only – a few thousand sun positions
                    panel = window.sunPanel(plot.lat, plot.lon);
                    panel.id = 'sun-panel-' + plot.id;
                    sun.setAttribute('aria-controls', panel.id);
                    if (plot.sunUrl) {
                        const more = el('a', 'sun-more', 'Mer detaljert på suncalc.org');
                        more.href = plot.sunUrl;
                        more.target = '_blank';
                        more.rel = 'noopener';
                        more.appendChild(el('span', 'visually-hidden', ' (åpnes i ny fane)'));
                        panel.appendChild(more);
                    }
                    sun.after(panel);
                }
                panel.hidden = !open;
            });
        }

        // Everything about the plot – map, costs, documents – on its own page, to read or share
        const page = el('a', 'card-page-link', 'Alt om ' + plotLabel(plot).toLowerCase());
        page.href = plot.url;
        selectedCard.appendChild(page);

        if (plot.finnUrl) {
            const finn = el('a', 'card-link', 'Se annonsen på FINN');
            finn.href = plot.finnUrl;
            finn.target = '_blank';
            finn.rel = 'noopener';
            finn.appendChild(el('span', 'visually-hidden', ' (åpnes i ny fane)'));
            selectedCard.appendChild(finn);
        }
    }

    // ------------------------------------------------------------
    // Choosing a plot
    // ------------------------------------------------------------
    // On a phone the details sit under the map. After a tap on the map, bring the top of them
    // into view – just enough to see which plot was chosen – instead of jumping to the list.
    function peekDetail(){
        const card = detail.getBoundingClientRect();
        if (card.top < mapBox.getBoundingClientRect().bottom - 1) return;  // beside the map: already in view
        const hidden = card.top + DETAIL_PEEK - window.innerHeight;
        if (hidden > 0) window.scrollBy({top: hidden, behavior: scrollBehavior});
    }

    function choose(id, fromMap){
        selectedId = id;
        render();
        showInAddress(byId.get(id));
        const card = cardsById.get(id);
        if (card && !card.hidden) revealInList(card);
        if (fromMap) peekDetail();
    }

    // After the details close, focus goes back to the plot in the list (or on the map) instead
    // of falling to the top of the page
    function focusPlot(id){
        const card = cardsById.get(id);
        if (card && !card.hidden) {
            card.querySelector('.lot-pick').focus({preventScroll: true});
            return;
        }
        const shape = shapesById.get(id);
        if (shape) {
            shape.focus({preventScroll: true});
            return;
        }
        focusFirstCard();
    }

    function focusFirstCard(){
        const first = Array.prototype.find.call(cardsBox.children, function(card){ return !card.hidden && card.dataset.id; });
        if (first) {
            first.querySelector('.lot-pick').focus({preventScroll: true});
        } else {
            filters.elements.search.focus({preventScroll: true});
        }
    }

    function render(){
        const list = filteredPlots();
        renderList(list);
        renderMap(list);
        renderSelectedCard();
    }

    function resetFilters(){
        filters.reset();
        priceMin.value = lowestPrice;
        priceMax.value = highestPrice;
        updatePriceRange();
        render();
    }

    // ------------------------------------------------------------
    // The chosen plot in the address: /tomter/#tomt-11 (or ?tomt=11) opens the picker on it.
    // replaceState, not pushState: picking ten plots must not take ten presses of «Tilbake».
    // ------------------------------------------------------------
    function pageAddress(hash){
        // ?tomt=11 has done its job once a plot is picked by hand
        const params = new URLSearchParams(window.location.search);
        params.delete('tomt');
        const query = params.toString();
        return window.location.pathname + (query ? '?' + query : '') + hash;
    }

    function showInAddress(plot){
        if (plot) history.replaceState(history.state, '', pageAddress(HASH_PREFIX + plot.slug));
    }

    function forgetInAddress(){
        if (window.location.hash.indexOf(HASH_PREFIX) === 0 || window.location.search.indexOf('tomt=') !== -1) {
            history.replaceState(history.state, '', pageAddress(''));
        }
    }

    function plotFromAddress(){
        let key = '';
        if (window.location.hash.indexOf(HASH_PREFIX) === 0) {
            try {
                key = decodeURIComponent(window.location.hash.slice(HASH_PREFIX.length));
            } catch (error) {  // a broken %-escape in a hand-typed link
                key = '';
            }
        } else {
            key = new URLSearchParams(window.location.search).get('tomt') || '';
        }
        // The same form as the plot's slug on the server: 'T10' -> 't10'
        key = key.trim().toLowerCase().replace(/\s+/g, '-');
        return key ? bySlug.get(key) || null : null;
    }

    // A shared sold or reserved plot must still show in the list
    function makeListable(plot){
        if (plot.status !== 'available') filters.elements.only_available.checked = false;
    }

    // The map and the details first – the browser's own jump to #tomt-11 would show only the list card
    function showPicker(){
        root.querySelector('.picker-grid').scrollIntoView({block: 'start', behavior: 'auto'});
        const card = cardsById.get(selectedId);
        if (card && !card.hidden) revealInList(card, 'auto');
    }

    window.addEventListener('hashchange', function(){
        const plot = plotFromAddress();
        if (!plot) return;
        makeListable(plot);
        choose(plot.id, false);
        showPicker();
    });

    // ------------------------------------------------------------
    // Zoom and drag the map. At normal size the map stays put; zoomed in, it can be
    // dragged around, but never further than its own edges – no empty space beside it.
    // ------------------------------------------------------------
    function clampPan(){
        // The map scales from its centre, so at zoom z it reaches (z - 1) / 2 of the
        // frame's size past each edge – that is how far it may move each way
        const box = viewport.getBoundingClientRect();
        const maxX = (zoom - 1) * box.width / 2;
        const maxY = (zoom - 1) * box.height / 2;
        panX = Math.min(maxX, Math.max(-maxX, panX));
        panY = Math.min(maxY, Math.max(-maxY, panY));
    }

    function applyTransform(){
        clampPan();
        svg.style.transform = 'translate(' + panX + 'px, ' + panY + 'px) scale(' + zoom + ')';
        viewport.classList.toggle('is-zoomed', zoom > ZOOM_MIN);
    }

    // The whole drawing, as the map's SVG declares it (720 × 1000, standing). Below desktop
    // width the map frames the area where the plots are instead, so they come out larger.
    const FULL_VIEW = svg.getAttribute('viewBox').split(' ').map(Number);
    const NARROW_SCREEN = 1140;
    const FRAME_PADDING = 55;

    function fitMapToScreen(){
        const placed = plots.filter(function(plot){ return plot.x !== null && plot.y !== null; });
        if (window.innerWidth >= NARROW_SCREEN || !placed.length) {
            svg.setAttribute('viewBox', FULL_VIEW.join(' '));
            return;
        }
        const xs = placed.map(function(plot){ return plot.x; });
        const ys = placed.map(function(plot){ return plot.y; });
        let minX = Math.min.apply(null, xs) - FRAME_PADDING;
        let maxX = Math.max.apply(null, xs) + FRAME_PADDING;
        let minY = Math.min.apply(null, ys) - FRAME_PADDING;
        let maxY = Math.max.apply(null, ys) + FRAME_PADDING;
        // Grow the frame to the map box's shape, so nothing is stretched
        const box = viewport.getBoundingClientRect();
        const ratio = box.width / (box.height || 1);
        let width = maxX - minX;
        let height = maxY - minY;
        if (width / height < ratio) {
            const extra = height * ratio - width;
            minX -= extra / 2;
            width += extra;
        } else {
            const extra = width / ratio - height;
            minY -= extra / 2;
            height += extra;
        }
        svg.setAttribute('viewBox', [minX, minY, width, height].map(Math.round).join(' '));
    }

    root.querySelectorAll('[data-zoom]').forEach(function(button){
        button.addEventListener('click', function(){
            const action = button.dataset.zoom;
            if (action === 'in') zoom = Math.min(ZOOM_MAX, zoom + ZOOM_STEP);
            if (action === 'out') zoom = Math.max(ZOOM_MIN, zoom - ZOOM_STEP);
            if (action === 'reset') {
                zoom = 1;
                panX = 0;
                panY = 0;
                fitMapToScreen();
            }
            applyTransform();
        });
    });

    // Ctrl/⌘ + scroll zooms; a plain scroll still scrolls the page
    viewport.addEventListener('wheel', function(e){
        if (!e.ctrlKey && !e.metaKey) return;
        e.preventDefault();
        zoom = Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, zoom + (e.deltaY < 0 ? 0.12 : -0.12)));
        applyTransform();
    }, {passive: false});

    let drag = null;
    viewport.addEventListener('pointerdown', function(e){
        if (e.button !== 0 || e.target.closest('.plot') || zoom <= ZOOM_MIN) return;
        drag = {x: e.clientX, y: e.clientY, panX: panX, panY: panY};
        viewport.classList.add('is-dragging');
        viewport.setPointerCapture(e.pointerId);
    });
    viewport.addEventListener('pointermove', function(e){
        if (!drag) return;
        panX = drag.panX + (e.clientX - drag.x);
        panY = drag.panY + (e.clientY - drag.y);
        applyTransform();
    });
    function stopDrag(){
        drag = null;
        viewport.classList.remove('is-dragging');
    }
    viewport.addEventListener('pointerup', stopDrag);
    viewport.addEventListener('pointercancel', stopDrag);

    // ------------------------------------------------------------
    // Wire up and draw
    // ------------------------------------------------------------
    priceMin.addEventListener('input', function(){ updatePriceRange('min'); render(); });
    priceMax.addEventListener('input', function(){ updatePriceRange('max'); render(); });
    filters.querySelectorAll('[data-filter]').forEach(function(input){
        input.addEventListener(input.type === 'search' ? 'input' : 'change', render);
    });
    filters.addEventListener('submit', function(e){ e.preventDefault(); });
    root.querySelector('[data-reset]').addEventListener('click', function(e){
        e.preventDefault();
        resetFilters();
    });
    // «Nullstill filtrene» in the empty list disappears once it has worked, so focus moves on
    // to the first plot instead of being lost
    const emptyReset = root.querySelector('[data-empty-reset]');
    if (emptyReset) {
        emptyReset.addEventListener('click', function(){
            resetFilters();
            focusFirstCard();
        });
    }

    // A plot from the address (/tomter/#tomt-11), or else the first free plot, so the card
    // shows what the picker does
    const linked = plotFromAddress();
    if (linked) {
        selectedId = linked.id;
        makeListable(linked);
    } else {
        const firstFree = plots.find(function(plot){ return plot.status === 'available' && plot.x !== null; });
        selectedId = firstFree ? firstFree.id : null;
    }

    fitMapToScreen();
    updatePriceRange();
    render();

    if (linked) {
        showPicker();
        // The browser jumps to #tomt-11 by itself while the page loads – come back to the map after it
        window.addEventListener('load', showPicker, {once: true});
    }

    let resizeTimer = null;
    window.addEventListener('resize', function(){
        clearTimeout(resizeTimer);
        resizeTimer = setTimeout(fitMapToScreen, 150);
    });
});
