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
const markers = new Map();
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
        const map = L.map(root.querySelector('#store-map')).setView([43.6187555, -79.5320147], 15);
        L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
            maxZoom: 19,
            attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
        }).on('tileerror', () => mapNotice('Some map tiles are unavailable.'))
          .on('tileload', () => mapNotice(''))
          .addTo(map);
        markerIcon = new L.Icon.Default({ imagePath: base + '/assets/leaflet/images/' });
        storeMap = map;
        if (window.ResizeObserver) {
            const observer = new ResizeObserver(() => map.invalidateSize({ pan: false }));
            observer.observe(map.getContainer());
        }
    } catch {
        mapNotice('Map unavailable. Store search still works.');
    }
}

function renderMarkers() {
    if (!storeMap) return;
    currentStores.forEach((store, index) => {
        const { latitude, longitude, store_id } = store;
        if (!Number.isFinite(latitude) || Math.abs(latitude) > 90 ||
            !Number.isFinite(longitude) || Math.abs(longitude) > 180) return;

        const card = results.children[index];
        const popup = document.createElement('div');
        for (const selector of ['h4', '.store-retailer', '.store-address', '.store-distance']) {
            const line = document.createElement(selector === 'h4' ? 'strong' : 'div');
            line.textContent = card.querySelector(selector).textContent;
            popup.append(line);
        }
        const marker = L.marker([latitude, longitude], { icon: markerIcon, alt: card.querySelector('h4').textContent })
            .addTo(storeMap).bindPopup(popup, { maxWidth: Math.min(190, storeMap.getSize().x - 64), maxHeight: 120 });
        markers.set(store_id, marker);
        marker.on('popupopen', () => {
            results.querySelector('.is-selected')?.classList.remove('is-selected');
            card.classList.add('is-selected');
            const offset = card.getBoundingClientRect().top - results.getBoundingClientRect().top;
            if (offset < 0 || offset + card.offsetHeight > results.clientHeight) results.scrollTop += offset;
        });
        card.tabIndex = 0;
        function focusStore(event) {
            if (event.target.closest('a')) return;
            if (event.type === 'keydown' && !['Enter', ' '].includes(event.key)) return;
            event.preventDefault();
            const selected = markers.get(store_id);
            storeMap.setView(selected.getLatLng(), 14, { animate: false });
            selected.openPopup();
        }
        card.addEventListener('click', focusStore);
        card.addEventListener('keydown', focusStore);
    });
    if (markers.size) {
        storeMap.fitBounds(Array.from(markers.values(), marker => marker.getLatLng()),
            { padding: [32, 48], maxZoom: 14, animate: false });
    }
}

function resetResults() {
    markers.forEach(marker => marker.remove());
    markers.clear();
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
        if (storeMap && data.center) storeMap.setView(data.center, 11);
        results.innerHTML = '<p class="results-empty">No stores carrying this product were found in the selected area.</p>';
        setCount(0);
        message.textContent = data.message || 'No nearby stores found.';
        return;
    }
    renderStoreCards();
    renderMarkers();
    message.textContent = `Found ${currentStores.length} nearby location${currentStores.length === 1 ? '' : 's'} carrying this product near ${data.fsa}.`;
}

// Either the catalogue or the location can arrive first.
let suggestedArea = false;
function searchWhenReady() {
    if ((productSelect ? productSelect.value : productSku) && FSA_PATTERN.test(fsaInput.value)) {
        findStores();
    }
}

function releaseSearch() {
    requestController = null;
    searchButton.disabled = false;
    searchButton.innerHTML = 'Find stores <span aria-hidden="true">&rarr;</span>';
}

async function findStores() {
    if (searchButton.disabled) return;
    const sku = productSelect ? productSelect.value : productSku;
    const fsa = normalizeFsa(fsaInput.value.trim());
    resetResults();
    if (!sku) {
        message.textContent = 'Please choose a product.';
        return;
    }
    if (!FSA_PATTERN.test(fsa)) {
        message.textContent = 'Please enter a valid Canadian postal code area, for example L5N.';
        return;
    }

    searchButton.disabled = true;
    searchButton.textContent = 'Searching…';
    message.textContent = 'Looking for nearby stores…';
    const controller = new AbortController();
    requestController = controller;
    try {
        const params = new URLSearchParams({ sku, fsa });
        const response = await fetch(`${base}/api/stores?${params}`, { signal: controller.signal });
        const data = await response.json();
        if (controller !== requestController) return;
        if (!response.ok || data.error) {
            message.textContent = data.message || 'We could not complete this search.';
            results.innerHTML = '<p class="results-empty">We could not complete this search. Please check the postal code area and try again.</p>';
            return;
        }
        showResults(data);
    } catch (error) {
        if (controller === requestController && error.name !== 'AbortError') {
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
