// Rudolph's Where to Buy
// Only the bread picker needs the catalogue. Product blocks supply a single SKU.
function mountLocator(root, base, L) {
const productSelect = root.querySelector('#product');
const productSku = root.host?.dataset.sku?.trim();
const message = root.querySelector('#message');
const results = root.querySelector('#results');
const description = root.querySelector('#product-description');
const pageTitle = root.querySelector('#page-title');
const heroImage = root.querySelector('#hero-image');
const fsaInput = root.querySelector('#fsa');
const searchButton = root.querySelector('#search');
const resultCount = root.querySelector('#result-count');
const mapStatus = root.querySelector('#map-status');
const markers = new Set();
let areaButton, recenterButton, areaBounds = null;
let movingInternally = false;
let searchedView, areaTimer;
const NEW_AREA_THRESHOLD = 0.30;
const AREA_SETTLE_MS = 300;
let points = [];
let storeMap, markerIcon;

const FSA_PATTERN = /^[A-Z][0-9][A-Z]$/;
const DEFAULT_HANDLE = 'rudolphs-bavarian-market-sourdough-bread';
let products = [];
let currentStores = [];
let requestController = null;

function esc(value) {
    return String(value ?? '').replace(/[&<>"']/g, char => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    })[char]);
}

function normalizeFsa(value) {
    return String(value).toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 3);
}

function setCount(count) {
    if (resultCount) resultCount.textContent = `${count} ${count === 1 ? 'store' : 'stores'}`;
}

function mapNotice(text) {
    mapStatus.textContent = text;
    mapStatus.hidden = !text;
}

function initializeMap() {
    try {
        if (!L || !root.querySelector('link[href$="/leaflet.css"]')?.sheet) {
            mapNotice('Map unavailable. Store search still works.');
            return;
        }
        const container = root.querySelector('#store-map');
        // Handle native selection inside the shadow root without cancelling Leaflet's input events.
        container.addEventListener('selectstart', event => event.preventDefault());
        container.addEventListener('dragstart', event => {
            if (event.target instanceof HTMLImageElement) event.preventDefault();
        });
        const map = L.map(container, {
            minZoom: 2, zoomAnimation: false, maxBounds: [[-85, -180], [85, 180]],
            trackResize: !window.ResizeObserver
        }).setView([43.6187555, -79.5320147], 15);
        L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
            maxZoom: 19,
            attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
        }).on('tileerror', () => mapNotice('Some map tiles are unavailable.'))
          .on('tileload', () => mapNotice(''))
          .addTo(map);
        markerIcon = new L.Icon.Default({ imagePath: base + '/assets/leaflet/images/' });
        storeMap = map;
        installMapControls(map);
        if (window.ResizeObserver) {
            const observer = new ResizeObserver(() => adjustMap(() => map.invalidateSize({ pan: false })));
            observer.observe(map.getContainer());
        }
    } catch {
        mapNotice('Map unavailable. Store search still works.');
    }
}

// Fitting postal results, resizing and selecting a card are not area searches.
function adjustMap(action) {
    movingInternally = true;
    try { action(); } finally { movingInternally = false; }
}

function updateAreaPrompt() {
    // Compare screen area at the current zoom, including diagonal pans.
    const view = storeMap.getPixelBounds();
    const size = view.getSize();
    if (!size.x || !size.y) return;
    const nw = storeMap.project(searchedView.getNorthWest());
    const se = storeMap.project(searchedView.getSouthEast());
    const width = Math.max(0, Math.min(view.max.x, se.x) - Math.max(view.min.x, nw.x));
    const height = Math.max(0, Math.min(view.max.y, se.y) - Math.max(view.min.y, nw.y));
    const newlyVisible = 1 - (width * height) / (size.x * size.y);
    areaButton.hidden = newlyVisible + 1e-9 < NEW_AREA_THRESHOLD;
    recenterButton.hidden = !FSA_PATTERN.test(fsaInput.value) || (!areaBounds && areaButton.hidden);
}

function installMapControls(map) {
    searchedView = map.getBounds();
    const panel = map.getContainer().parentElement;
    function control(name, text, onClick) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = name;
        button.textContent = text;
        button.hidden = true;
        button.addEventListener('click', onClick);
        panel.append(button);
        return button;
    }
    areaButton = control('search-area', 'Search this area', () => {
        if (!(productSelect ? productSelect.value : productSku)) {
            message.textContent = 'Choose a bread to search this area.';
            return;
        }
        locationRevision++;
        if (locateButton.disabled) locationStatus.textContent = '';
        map.stop();
        const b = map.getBounds();
        const box = [Math.max(-180, b.getWest()), b.getSouth(),
            Math.min(180, b.getEast()), b.getNorth()].join(',');
        findStores(box);
    });
    recenterButton = control('recenter', 'Recenter', () => findStores());
    recenterButton.title = 'Return to the postal area in the search field';
    let popupMoving = false;
    map.on('autopanstart', () => { popupMoving = true; });
    map.on('movestart', () => clearTimeout(areaTimer));
    map.on('moveend', () => {
        clearTimeout(areaTimer);
        if (popupMoving) {
            popupMoving = false;
            return;
        }
        if (!movingInternally) areaTimer = setTimeout(updateAreaPrompt, AREA_SETTLE_MS);
    });
    map.on('zoomend', drawPins);
}

function clearPins() {
    markers.forEach(marker => marker.remove());
    markers.clear();
}

function selectPoint(point) {
    const { card, position } = point;
    results.querySelector('.is-selected')?.classList.remove('is-selected');
    card.classList.add('is-selected');
    const offset = card.getBoundingClientRect().top - results.getBoundingClientRect().top;
    if (offset < 0 || offset + card.offsetHeight > results.clientHeight) results.scrollTop += offset;
    const popup = document.createElement('div');
    for (const selector of ['h4', '.store-retailer', '.store-address', '.store-distance']) {
        const line = document.createElement(selector === 'h4' ? 'strong' : 'div');
        line.textContent = card.querySelector(selector).textContent;
        popup.append(line);
    }
    L.popup({ maxWidth: Math.min(190, storeMap.getSize().x - 64), maxHeight: 120,
        autoPan: true, autoPanPadding: [8, 8], offset: [0, -24] })
        .setLatLng(position).setContent(popup).openOn(storeMap);
}

function drawPins() {
    clearPins();
    // At most 50 points. Group neighbours in screen pixels at the current zoom.
    const groups = [];
    for (const point of points) {
        const pixel = storeMap.project(point.position);
        const group = groups.find(item => item.pixel.distanceTo(pixel) < 34);
        if (group) group.members.push(point);
        else groups.push({ pixel, members: [point] });
    }
    for (const { members } of groups) {
        const first = members[0];
        const count = members.length;
        const title = count === 1 ? first.card.querySelector('h4').textContent : count + ' stores';
        const icon = count === 1 ? markerIcon : L.divIcon({
            className: 'store-cluster', html: String(count), iconSize: [34, 34]
        });
        const marker = L.marker(first.position, { icon, title, alt: title, autoPanOnFocus: false })
            .addTo(storeMap);
        markers.add(marker);
        marker.getElement().setAttribute('aria-label', title);
        marker.on('click', () => {
            if (count === 1) return selectPoint(first);
            const bounds = L.latLngBounds(members.map(item => item.position));
            if (storeMap.getZoom() < storeMap.getMaxZoom() &&
                    !bounds.getNorthEast().equals(bounds.getSouthWest())) {
                const zoom = Math.max(storeMap.getZoom() + 1, storeMap.getBoundsZoom(bounds, false, [70, 70]));
                adjustMap(() => storeMap.setView(bounds.getCenter(), zoom, { animate: false }));
                return;
            }
            // Several stores can share exactly the same postal-area centroid.
            const list = document.createElement('div');
            list.className = 'cluster-list';
            for (const item of members) {
                const button = document.createElement('button');
                button.type = 'button';
                button.textContent = item.card.querySelector('h4').textContent + ' - ' +
                    item.card.querySelector('.store-address').textContent;
                button.addEventListener('click', () => selectPoint(item));
                list.append(button);
            }
            L.popup({ maxHeight: 130, maxWidth: 200 }).setLatLng(first.position).setContent(list).openOn(storeMap);
        });
    }
}

function renderMarkers() {
    if (!storeMap) return;
    currentStores.forEach(({ latitude, longitude }, index) => {
        if (!Number.isFinite(latitude) || Math.abs(latitude) > 90 ||
            !Number.isFinite(longitude) || Math.abs(longitude) > 180) return;
        const card = results.children[index];
        const point = { position: L.latLng(latitude, longitude), card };
        points.push(point);
        card.tabIndex = 0;
        function focusStore(event) {
            if (event.target.closest('a')) return;
            if (event.type === 'keydown' && !['Enter', ' '].includes(event.key)) return;
            event.preventDefault();
            adjustMap(() => storeMap.setView(point.position, 14, { animate: false }));
            selectPoint(point);
        }
        card.addEventListener('click', focusStore);
        card.addEventListener('keydown', focusStore);
    });
    if (!areaBounds && areaButton.hidden && points.length) {
        adjustMap(() => storeMap.fitBounds(points.map(point => point.position),
            { padding: [32, 48], maxZoom: 14, animate: false }));
    }
    drawPins();
}

function resetResults() {
    storeMap?.closePopup();
    points = [];
    clearPins();
    currentStores = [];
    results.replaceChildren();
    setCount(0);
}

function ingredientText(value) {
    const text = typeof value === 'string' ? value.trim() : '';
    return text.replace(/^Ingredients:\s*/i, '')
        .replace(/\s+Contains:/g, '\n\nContains:')
        .replace(/\s+May contain:/g, '\nMay contain:') || 'Ingredients unavailable for this product.';
}

function updateProduct(product) {
    pageTitle.textContent = product.title;
    description.textContent = product.description || 'Discover our sourdough breads.';
    heroImage.alt = product.title + ' package';
    heroImage.src = base + product.image;
    const ingredients = root.querySelector('#ingredients');
    const [recipe, allergens] = ingredientText(product.ingredients).split('May contain:');
    ingredients.textContent = recipe;
    if (allergens) {
        const label = document.createElement('strong');
        label.textContent = 'May contain:';
        ingredients.append(label, allergens);
    }
    root.querySelector('#nutrition').textContent =
        product.nutritionFacts || product.nutrition || 'Nutrition information unavailable for this product.';
}

async function loadProducts() {
    try {
        const response = await fetch(base + '/api/products');
        if (!response.ok) throw new Error('Could not load products. Refresh the page.');
        const data = await response.json();
        if (!Array.isArray(data)) throw new Error('The product catalogue response is invalid.');
        products = data.filter(product => product.brand === "Rudolph's");
        if (!products.length) throw new Error('No breads are available at the moment.');
        productSelect.innerHTML = '<option value="">Choose a bread</option>' +
            products.map(product => `<option value="${esc(product.sku)}">${esc(product.title)}</option>`).join('');
        const selected = products.find(product => product.handle === DEFAULT_HANDLE) || products[0];
        if (selected) {
            productSelect.value = selected.sku;
            updateProduct(selected);
            if (suggestedArea) searchWhenReady();
        }
        if (!fsaInput.value) message.textContent = 'Enter the first three characters of your Canadian postal code.';
    } catch (error) {
        message.textContent = error.message || 'Could not load products.';
    }
}

function renderStoreCards() {
    const visible = currentStores;
    results.innerHTML = visible.map(store => {
        const distance = Number(store.distance_km);
        const distanceText = Number.isFinite(distance) ? `${distance.toFixed(1)} km away` : 'Distance unavailable';
        const directions = store.directions_url
            ? `<a class="directions-link" href="${esc(store.directions_url)}" target="_blank" rel="noopener noreferrer">Directions <span aria-hidden="true">↗</span></a>`
            : '<span class="directions-unavailable">Directions unavailable</span>';
        return `<article class="store-result">
            <div class="store-result-main">
                <div>
                    <h4>${esc(store.name)}${store.demo_only ? ' <span class="demo-tag">DEMO</span>' : ''}</h4>
                    <p class="store-retailer">${esc(store.retailer_name)}</p>
                    <p class="store-address">${esc(store.address)}</p>
                    <p class="store-distance">${store.distance_is_approximate ? 'Approx. ' : ''}${distanceText}</p>
                    <p class="carry-label">Carried at this location</p>
                </div>
                <div class="store-result-action">${directions}</div>
            </div>
        </article>`;
    }).join('');
    setCount(currentStores.length);
}

function showResults(data) {
    currentStores = Array.isArray(data.stores) ? data.stores : [];
    if (data.status === 'no_results' || !currentStores.length) {
        if (storeMap && !areaBounds && areaButton.hidden && data.center) adjustMap(() => storeMap.setView(data.center, 11, { animate: false }));
        results.innerHTML = '<p class="results-empty">No stores carrying this product were found in the selected area.</p>';
        setCount(0);
        message.textContent = data.message || 'No nearby stores found.';
        return;
    }
    renderStoreCards();
    renderMarkers();
    if (areaBounds) {
        const prefix = data.total > currentStores.length ? `Showing ${currentStores.length} of ${data.total} stores` : resultCount.textContent;
        message.textContent = prefix + ' in this area. Distances are from the map centre.';
        return;
    }
    message.textContent = `Found ${currentStores.length} nearby location${currentStores.length === 1 ? '' : 's'} carrying this product near ${data.fsa}.`;
}

// Either the catalogue or the location can arrive first.
let suggestedArea = false;
function searchWhenReady() {
    if ((productSelect ? productSelect.value : productSku) && (areaBounds || FSA_PATTERN.test(fsaInput.value))) {
        findStores(areaBounds);
    }
}

function releaseSearch() {
    requestController = null;
    searchButton.disabled = false;
    searchButton.innerHTML = 'Find stores <span aria-hidden="true">&rarr;</span>';
}

async function findStores(box = null) {
    if (requestController) invalidatePreviousSearch();
    areaBounds = box;
    if (areaButton) {
        clearTimeout(areaTimer);
        areaButton.hidden = true;
        recenterButton.hidden = !box || !FSA_PATTERN.test(fsaInput.value);
    }
    const sku = productSelect ? productSelect.value : productSku;
    const fsa = normalizeFsa(fsaInput.value.trim());
    resetResults();
    if (!sku) {
        message.textContent = 'Please choose a product.';
        return;
    }
    if (!box && !FSA_PATTERN.test(fsa)) {
        message.textContent = 'Please enter a valid Canadian postal code area, for example L5N.';
        return;
    }

    searchButton.disabled = true;
    searchButton.textContent = 'Searching…';
    message.textContent = 'Looking for nearby stores…';
    const controller = new AbortController();
    requestController = controller;
    try {
        const params = new URLSearchParams(box ? { sku, bbox: box } : { sku, fsa });
        const response = await fetch(`${base}/api/stores?${params}`, { signal: controller.signal });
        const data = await response.json();
        if (controller !== requestController) return;
        if (!response.ok || data.error) {
            if (box) areaButton.hidden = false;
            message.textContent = data.message || 'We could not complete this search.';
            results.innerHTML = '<p class="results-empty">We could not complete this search. Please check the postal code area and try again.</p>';
            return;
        }
        showResults(data);
        if (storeMap) {
            // Keep the actual submitted bounds even if the shopper moved while loading.
            if (box) {
                const [west, south, east, north] = box.split(',').map(Number);
                searchedView = L.latLngBounds([south, west], [north, east]);
            } else if (areaButton.hidden) {
                searchedView = storeMap.getBounds();
            }
        }
    } catch (error) {
        if (controller === requestController && error.name !== 'AbortError') {
            if (box) areaButton.hidden = false;
            message.textContent = 'Store search is unavailable. Please try again later.';
            results.innerHTML = '<p class="results-empty">The local store lookup is unavailable.</p>';
        }
    } finally {
        if (controller === requestController) releaseSearch();
    }
}

function invalidatePreviousSearch() {
    if (requestController) {
        requestController.abort();
        releaseSearch();
    }
    message.textContent = '';
    resetResults();
}

const locateButton = root.querySelector('#locate');
const locationStatus = root.querySelector('#location-status');
// Any edit, even clearing the field, retires earlier suggestions.
let locationRevision = 0;

async function requestSuggestion(source, revision, coordinates) {
    const options = { signal: AbortSignal.timeout(15000) };
    if (coordinates) {
        options.method = 'POST';
        options.headers = { 'Content-Type': 'application/json' };
        options.body = JSON.stringify(coordinates);
    }
    const response = await fetch(base + '/api/location/' + source, options);
    const data = await response.json();
    if (revision !== locationRevision || (source === 'ip-suggestion' && fsaInput.value)) return;
    if (!response.ok || data.status !== 'suggested' || !FSA_PATTERN.test(data.fsa)) {
        throw new Error('No supported location');
    }
    if (fsaInput.value !== data.fsa) {
        invalidatePreviousSearch();
        fsaInput.value = data.fsa;
        message.textContent = '';
    }
    areaBounds = null;
    suggestedArea = true;
    const label = coordinates ? 'Suggested postal area' : data.is_demo ? 'Test IP suggestion' : 'Approximate area from your IP';
    locationStatus.textContent = label + ': ' + data.fsa + '. You can change it.';
    searchWhenReady();
}

async function locateMe() {
    const revision = ++locationRevision;
    locateButton.disabled = true;
    locationStatus.textContent = 'Detecting your location...';
    try {
        const position = await new Promise((resolve, reject) => {
            navigator.geolocation.getCurrentPosition(resolve, reject, {
                timeout: 30000, maximumAge: 60000, enableHighAccuracy: false
            });
        });
        if (revision !== locationRevision) return;
        locationStatus.textContent = 'Checking your postal area...';
        const { latitude, longitude } = position.coords;
        await requestSuggestion('browser', revision, { latitude, longitude });
    } catch (error) {
        if (revision === locationRevision) {
            const reason = error?.code === 1 ? 'Location permission denied. Allow location in your browser and device settings.' :
                error?.code === 2 ? 'Your device could not determine its location.' :
                error?.code === 3 ? 'Your browser timed out. Check your device location settings and site permissions.' :
                error?.name === 'TimeoutError' ? 'The local postal area lookup timed out.' :
                'Could not determine a supported postal area.';
            locationStatus.textContent = reason + ' Please enter your postal area manually.';
        }
    } finally {
        locateButton.disabled = false;
    }
}

function initialize() {
    if (productSelect) {
        const kicker = root.querySelector('.kicker');
        if (kicker) kicker.textContent = "RUDOLPH'S \u00b7 OUR BREADS";
        productSelect.addEventListener('change', () => {
            invalidatePreviousSearch();
            message.textContent = '';
            const selected = products.find(product => product.sku === productSelect.value);
            if (selected) {
                updateProduct(selected);
                searchWhenReady();
            }
        });
        loadProducts();
    } else if (!productSku) {
        message.textContent = 'Store search is unavailable for this bread.';
        locateButton.disabled = searchButton.disabled = fsaInput.disabled = true;
        return;
    }

    fsaInput.addEventListener('input', event => {
        locationRevision++;
        suggestedArea = false;
        areaBounds = null;
        if (recenterButton) recenterButton.hidden = true;
        locationStatus.textContent = '';
        event.target.value = normalizeFsa(event.target.value);
        invalidatePreviousSearch();
    });


    searchButton.addEventListener('click', event => {
        event.preventDefault();
        findStores();
    });
    fsaInput.addEventListener('keydown', event => {
        if (event.key === 'Enter') {
            event.preventDefault();
            findStores();
        }
    });
    locateButton.addEventListener('click', locateMe);
    const credit = document.createElement('a');
    credit.href = 'https://db-ip.com/';
    credit.textContent = 'IP Geolocation by DB-IP';
    credit.target = '_blank';
    credit.rel = 'noopener noreferrer';
    const note = root.querySelector('.demo-note');
    if (note) note.append(' ', credit);
    else locationStatus.after(credit);
    if (!fsaInput.value) {
        requestSuggestion('ip-suggestion', locationRevision).catch(() => {
            // IP prefill is optional. Leave the manual prompt in place.
        });
    }
    initializeMap();
}

initialize();
}

if (document.currentScript?.hasAttribute('data-shopify-locator')) {
    const leaflet = window.L?.noConflict();
    // Keep already-installed Shopify sections working during the rename.
    for (const tag of ['rudolphs-store-locator', 'casa-store-locator']) {
        if (customElements.get(tag)) continue;
        customElements.define(tag, class extends HTMLElement {
            connectedCallback() {
                if (this.shadowRoot) return;
                const root = this.attachShadow({ mode: 'open' });
                root.append(this.querySelector('template').content.cloneNode(true));
                const styles = [...root.querySelectorAll('link[rel="stylesheet"]')];
                Promise.all(styles.map(link => new Promise(resolve => {
                    if (link.sheet) return resolve();
                    link.onload = link.onerror = resolve;
                }))).then(() => mountLocator(root, this.dataset.base, leaflet));
            }
        });
    }
} else {
    mountLocator(document, '', window.L);
}
