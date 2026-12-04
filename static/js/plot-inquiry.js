// «Avtal visning» for one plot (core/plot-inquiry-dialog.html): the dialog with the plot and the
// form, posted to the normal contact form in the background, so the request gets the same spam
// checks and lands in the dashboard inbox linked to the plot.
//
// Opened by the plot picker (plot-picker.js) with window.plotInquiry.open(plot), and on a plot's
// own page by any link with data-plot-inquiry – which goes to the contact page without JavaScript.
// plot: the plot as Plot.as_picker_data() gives it.

document.addEventListener('DOMContentLoaded', function(){
    const dialog = document.querySelector('[data-picker-dialog]');
    if (!dialog) return;
    const form = dialog.querySelector('[data-picker-form]');

    // Same rules and wording as apps/core/forms.py (and static/js/contact.js)
    const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
    const PHONE_RE = /^[\d\s+().-]+$/;
    const PHONE_MIN_DIGITS = 8;
    const PHONE_MAX_DIGITS = 15;
    const MESSAGE_MAX_LENGTH = 5000;  // forms.MESSAGE_MAX_LENGTH
    // The chosen plot, cut out of the site plan and zoomed in, for the dialog's side panel
    const MINI_MAP_SIZE = [240, 170];
    const SVG_NS = 'http://www.w3.org/2000/svg';

    const numberFormat = new Intl.NumberFormat('nb-NO', {maximumFractionDigits: 0});
    const status = form.querySelector('[data-form-status]');
    const submit = form.querySelector('button[type="submit"]');
    const doneView = dialog.querySelector('[data-dialog-done]');

    // «Når passer det best?» is added to the message as «Passer best: …» (requestBody), so the
    // textarea leaves room for the longest choice – otherwise a message typed right up to the
    // server's limit would be turned away after it was sent
    const WHEN_ROOM = Math.max.apply(null, Array.prototype.map.call(
        form.querySelectorAll('input[name="when"]'), function(input){ return ('\n\nPasser best: ' + input.value).length; }
    ).concat([0]));
    form.elements.message.maxLength = MESSAGE_MAX_LENGTH - WHEN_ROOM;
    // The phone number in the dialog («Heller ringe …?»), offered when sending fails
    const phoneLink = dialog.querySelector('.dialog-call a[href^="tel:"]');
    const phoneText = phoneLink ? phoneLink.textContent.trim() : '';

    function el(tag, className, text){
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    }

    function plotLabel(plot){
        return 'Tomt ' + plot.number;
    }

    // ------------------------------------------------------------
    // The plot panel: name, facts and a zoomed cut of the site plan
    // ------------------------------------------------------------
    function drawMiniMap(plot){
        const box = dialog.querySelector('[data-dialog-map]');
        const map = document.querySelector('svg.site-map');
        const planImage = map ? map.querySelector('image') : null;
        box.replaceChildren();
        if (plot.x === null || plot.y === null || !planImage) {
            box.hidden = true;
            return;
        }
        box.hidden = false;
        const mini = document.createElementNS(SVG_NS, 'svg');
        mini.setAttribute('viewBox', [plot.x - MINI_MAP_SIZE[0] / 2, plot.y - MINI_MAP_SIZE[1] / 2,
            MINI_MAP_SIZE[0], MINI_MAP_SIZE[1]].join(' '));
        const image = document.createElementNS(SVG_NS, 'image');
        image.setAttribute('href', planImage.getAttribute('href'));
        image.setAttribute('width', planImage.getAttribute('width'));
        image.setAttribute('height', planImage.getAttribute('height'));
        mini.appendChild(image);
        // The other plots, faintly, so the chosen one is seen among its neighbours – copied from
        // the map on the page (only real outlines: a standard parcel is placed by its group)
        map.querySelectorAll('.plot[data-id]').forEach(function(group){
            const outline = group.querySelector(':scope > .parcel');
            if (!outline || Number(group.dataset.id) === plot.id) return;
            const path = document.createElementNS(SVG_NS, 'path');
            path.setAttribute('d', outline.getAttribute('d'));
            const statusClass = Array.prototype.find.call(group.classList, function(name){ return name.indexOf('status-') === 0; });
            path.setAttribute('class', 'mini-other ' + (statusClass || ''));
            mini.appendChild(path);
        });
        const chosen = document.createElementNS(SVG_NS, 'path');
        chosen.setAttribute('class', 'mini-chosen');
        chosen.setAttribute('d', plot.shape || ('M' + (plot.x - 24) + ' ' + (plot.y - 18) + ' h48 v36 h-48 Z'));
        mini.appendChild(chosen);
        const label = document.createElementNS(SVG_NS, 'text');
        label.setAttribute('x', plot.x);
        label.setAttribute('y', plot.y + 1);
        label.textContent = plot.number;
        mini.appendChild(label);
        box.appendChild(mini);
    }

    function fillPlotPanel(plot){
        dialog.querySelector('[data-dialog-plot-name]').textContent = plotLabel(plot);
        const facts = dialog.querySelector('[data-dialog-facts]');
        facts.replaceChildren();
        const rows = [];
        if (plot.street) rows.push(['Adresse', plot.street]);
        if (plot.area) rows.push(['Størrelse', numberFormat.format(plot.area) + ' m²']);
        if (plot.altitude) rows.push(['Høyde', 'ca. ' + numberFormat.format(plot.altitude) + ' moh.']);
        if (plot.view) rows.push(['Utsikt', plot.view]);
        rows.push(['Pris', plot.price ? numberFormat.format(plot.price) + ' kr + omk.*' : 'Ta kontakt']);
        rows.forEach(function(row){
            const item = el('div');
            item.appendChild(el('dt', '', row[0]));
            item.appendChild(el('dd', '', row[1]));
            facts.appendChild(item);
        });
        drawMiniMap(plot);
    }

    // ------------------------------------------------------------
    // Open and close
    // ------------------------------------------------------------
    // Focus goes back to what opened the dialog when it closes
    let opener = null;

    function clearErrors(){
        form.querySelectorAll('ul.errorlist').forEach(function(list){ list.remove(); });
        form.querySelectorAll('[aria-invalid]').forEach(function(input){ input.removeAttribute('aria-invalid'); });
    }

    function openDialog(plot){
        opener = document.activeElement;
        clearErrors();
        status.hidden = true;
        submit.disabled = false;
        form.hidden = false;
        doneView.hidden = true;
        form.elements.plot.value = plot.id;
        fillPlotPanel(plot);
        dialog.querySelector('[data-dialog-intro]').textContent =
            'Uforpliktende visning av ' + plotLabel(plot).toLowerCase() + '. Vi tar kontakt for å finne et tidspunkt som passer.';
        const suggestion = 'Hei! Jeg ønsker mer informasjon og gjerne en visning av ' + plotLabel(plot).toLowerCase() + '.';
        // Keep what the visitor wrote themselves; only swap our own suggestion for the new plot
        const message = form.elements.message;
        if (!message.value || message.value === message.dataset.suggested) {
            message.value = suggestion;
            message.dataset.suggested = suggestion;
        }
        document.documentElement.classList.add('dialog-open');
        if (typeof dialog.showModal === 'function') {
            dialog.showModal();
        } else {
            dialog.setAttribute('open', '');
        }
        // Start at the top, with the heading in view, even if the form was scrolled last time
        dialog.querySelector('.dialog-main').scrollTop = 0;
        form.elements.name.focus({preventScroll: true});
    }

    function closeDialog(){
        if (typeof dialog.close === 'function') {
            dialog.close();
        } else {
            dialog.removeAttribute('open');
            document.documentElement.classList.remove('dialog-open');
        }
    }

    // Escape, the close buttons and «Se flere tomter» all end here
    dialog.addEventListener('close', function(){
        document.documentElement.classList.remove('dialog-open');
        if (opener && document.contains(opener) && typeof opener.focus === 'function') {
            opener.focus({preventScroll: true});
        }
    });
    dialog.querySelectorAll('[data-dialog-close]').forEach(function(button){
        button.addEventListener('click', closeDialog);
    });
    // A click on the dimmed background (outside the dialog's box) closes it
    dialog.addEventListener('click', function(e){
        if (e.target === dialog) closeDialog();
    });

    window.plotInquiry = {open: openDialog};

    // A plot's own page: «Avtal visning» opens the dialog here instead of going to the contact page
    const pageData = document.getElementById('plot-page-data');
    if (pageData) {
        const pagePlot = JSON.parse(pageData.textContent);
        document.querySelectorAll('[data-plot-inquiry]').forEach(function(link){
            link.addEventListener('click', function(e){
                if (e.ctrlKey || e.metaKey || e.shiftKey || e.button !== 0) return;
                e.preventDefault();
                openDialog(pagePlot);
            });
        });
    }

    // ------------------------------------------------------------
    // Sending
    // ------------------------------------------------------------
    function showFieldError(name, message){
        const input = form.elements[name];
        if (!input || input.type === 'hidden') return false;
        input.setAttribute('aria-invalid', 'true');
        const list = el('ul', 'errorlist');
        list.appendChild(el('li', '', message));
        input.closest('.field').appendChild(list);
        return true;
    }

    function showStatus(message, isError){
        status.textContent = message;
        status.classList.toggle('is-error', Boolean(isError));
        status.hidden = false;
    }

    function orCall(){
        return phoneText ? ' – eller ring oss på ' + phoneText + '.' : '.';
    }

    function showDone(name, plotName){
        const firstName = name.trim().split(/\s+/)[0];
        dialog.querySelector('[data-done-title]').textContent = firstName ? 'Takk, ' + firstName + '!' : 'Takk!';
        dialog.querySelector('[data-done-text]').textContent =
            'Forespørselen om visning av ' + plotName.toLowerCase() + ' er sendt. Vi tar kontakt med deg så snart som mulig for å avtale tid.';
        form.hidden = true;
        doneView.hidden = false;
        doneView.focus();
        // The same short burst as after the contact form (confetti.js), inside the dialog
        if (typeof window.confetti === 'function') window.confetti(dialog);
    }

    // «Når passer det best?» goes into the message, so it reaches the inquiry as plain text
    function requestBody(){
        const body = new FormData(form);
        const when = body.get('when');
        body.delete('when');
        if (when) body.set('message', (body.get('message') + '\n\nPasser best: ' + when).trim());
        return body;
    }

    function validate(){
        const rules = [
            ['name', function(v){ return /\p{L}/u.test(v); }, 'Skriv inn navnet ditt.'],
            ['email', function(v){ return EMAIL_RE.test(v); }, 'Skriv inn en gyldig e-postadresse.'],
            ['phone', function(v){
                const digits = v.replace(/\D/g, '').length;
                return v === '' || (PHONE_RE.test(v) && digits >= PHONE_MIN_DIGITS && digits <= PHONE_MAX_DIGITS);
            }, 'Skriv inn et gyldig telefonnummer, f.eks. 482 58 000.'],
            ['message', function(){ return (requestBody().get('message') || '').length <= MESSAGE_MAX_LENGTH; },
                'Beskjeden er for lang – den kan være på høyst ' + numberFormat.format(MESSAGE_MAX_LENGTH - WHEN_ROOM) +
                ' tegn. Kort den ned litt, så sender vi den.'],
        ];
        let firstInvalid = null;
        rules.forEach(function(rule){
            const input = form.elements[rule[0]];
            if (rule[1](input.value.trim())) return;
            showFieldError(rule[0], rule[2]);
            firstInvalid = firstInvalid || input;
        });
        if (!form.elements.consent.checked) {
            showFieldError('consent', 'Du må godta personvernerklæringen for å sende skjemaet.');
            firstInvalid = firstInvalid || form.elements.consent;
        }
        return firstInvalid;
    }

    // The form's security token has expired (an old tab, or a login in another tab). Fetch the
    // page again for a fresh one – the token cookie is HttpOnly, so it can only come from a page –
    // and send once more, so the visitor never has to reload and type it all again.
    function freshToken(){
        return fetch(window.location.pathname, {credentials: 'same-origin', headers: {'Accept': 'text/html'}})
            .then(function(response){ return response.text(); })
            .then(function(html){
                const page = new DOMParser().parseFromString(html, 'text/html');
                const input = page.querySelector('input[name="csrfmiddlewaretoken"]');
                if (!input || !input.value) throw new Error('no token');
                form.elements.csrfmiddlewaretoken.value = input.value;
            });
    }

    function send(retried){
        return fetch(form.action, {
            method: 'POST',
            body: requestBody(),
            headers: {'Accept': 'application/json', 'X-CSRFToken': form.elements.csrfmiddlewaretoken.value},
            credentials: 'same-origin',
        }).then(function(response){
            if (response.status === 403 && !retried) {
                return freshToken().then(function(){ return send(true); });
            }
            const isJson = (response.headers.get('Content-Type') || '').indexOf('application/json') !== -1;
            if (!isJson) return {ok: false, serverError: true};
            return response.json().then(function(data){ return {ok: response.ok, data: data}; });
        });
    }

    form.addEventListener('submit', function(e){
        e.preventDefault();
        clearErrors();
        const firstInvalid = validate();
        if (firstInvalid) {
            firstInvalid.focus();
            return;
        }

        submit.disabled = true;
        showStatus('Sender ...', false);
        const sentName = form.elements.name.value;
        const sentPlot = dialog.querySelector('[data-dialog-plot-name]').textContent;

        send(false).then(function(result){
            if (result.ok && result.data.ok) {
                status.hidden = true;
                form.elements.message.value = '';
                form.querySelectorAll('input[name="when"]').forEach(function(input){ input.checked = false; });
                showDone(sentName, sentPlot);
                return;
            }
            submit.disabled = false;
            if (result.serverError) {
                // The server answered, but with an error page – not the visitor's connection
                showStatus('Noe gikk galt hos oss, og forespørselen ble ikke sendt. Teksten din er tatt vare på – prøv igjen om litt' + orCall(), true);
                return;
            }
            const fields = result.data.fields || {};
            Object.keys(fields).forEach(function(name){
                showFieldError(name, fields[name][0]);
            });
            showStatus(result.data.error || 'Noe gikk galt. Prøv igjen' + orCall(), true);
        }).catch(function(){
            // fetch itself failed: no connection, or the new token could not be fetched
            submit.disabled = false;
            showStatus('Fikk ikke kontakt med serveren. Sjekk nettforbindelsen og prøv igjen' + orCall(), true);
        });
    });
});
