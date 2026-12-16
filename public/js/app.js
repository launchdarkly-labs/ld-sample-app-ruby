// ToggleWear Mini: the browser half of the sample.
//
// What to look for in this file:
//   1. Starting the SDK with a context   -> start()
//   2. Listening for flag changes        -> start()
//   3. Reading flag values               -> showAnnouncement(), showEarlyAccess()
//   4. Switching to a different context  -> switchShopper()
//   5. Finding out why a flag has its value -> showFlags(), describeReason()
//   6. Sending a custom event            -> addToCart()

let ldClient;        // the LaunchDarkly client
let shopper;         // the shopper we are currently "shopping as"
let memberPricing;   // last value of the memberPricing flag, as evaluated in Ruby
let memberPricingReason;   // and the reason Ruby gave for that value

// What each value of the announcementOffer flag looks like on the page.
const ANNOUNCEMENTS = {
    'free-shipping': { text: 'Free shipping on swag orders over $75 USD', color: '#DDFF46' },
    'first-order-discount': { text: 'New customer, new perks: 10% off your first order. Use code WELCOME', color: '#3DD6F5' },
    'member-message': { text: 'Loyalty status: activated. Enjoy early access and member-only pricing.', color: '#405BFF' },
};

// A context tells LaunchDarkly who a flag is being evaluated for.
// Targeting rules match on its attributes (here: role and tier).
// The Ruby server builds the same context in app.rb.
function buildContext(shopper) {
    return {
        kind: 'user',
        key: shopper.key,
        name: shopper.name,
        anonymous: shopper.anonymous,
        role: shopper.role,
        tier: shopper.tier,
    };
}

async function start() {
    // Ask our Ruby server for the client-side ID and the list of shoppers.
    const response = await fetch('/api/config');
    const config = await response.json();

    // Fill the "Shop as" menu. The first shopper (Guest) starts selected.
    const select = document.getElementById('shopper-select');
    for (const each of config.shoppers) {
        select.add(new Option(each.name, each.key));
    }
    select.addEventListener('change', () => {
        switchShopper(config.shoppers.find((each) => each.key === select.value));
    });
    shopper = config.shoppers[0];

    // Start the SDK. It opens a streaming connection to LaunchDarkly.
    // evaluationReasons asks LaunchDarkly to also send the reason for each
    // flag value. The SDK leaves reasons out unless you ask.
    ldClient = LDClient.initialize(config.clientSideId, buildContext(shopper), {
        evaluationReasons: true,
    });

    // Listen for flag changes. Each listener runs when someone changes that
    // flag in LaunchDarkly and the change affects the current context.
    // No page reload is needed.
    ldClient.on('change:announcementOffer', showAnnouncement);
    ldClient.on('change:earlyAccessDrop', showEarlyAccess);

    // memberPricing is evaluated in Ruby, not here. When it changes, we ask
    // the server for the products again so Ruby can re-evaluate it.
    // The browser and the Ruby server each hear about a change separately,
    // so we wait a second to let the server catch up before asking.
    ldClient.on('change:memberPricing', () => setTimeout(loadProducts, 1000));

    // This listener hears about every flag change. We use it for the log.
    ldClient.on('change', logChanges);

    // Wait up to 5 seconds for the first set of flag values.
    try {
        await ldClient.waitForInitialization(5);
    } catch (error) {
        console.error('LaunchDarkly did not initialize. Using fallback values.', error);
    }

    showEverything();
}

// Tell LaunchDarkly we are now a different shopper. The SDK fetches the
// flag values for the new context, then we redraw the page.
async function switchShopper(newShopper) {
    shopper = newShopper;

    // Lock the menu until this switch finishes. Two switches at the same
    // time could finish in the wrong order and show the wrong shopper.
    const select = document.getElementById('shopper-select');
    select.disabled = true;

    // If LaunchDarkly cannot be reached, identify() fails. We still redraw
    // the page for the new shopper, and the flags use their fallback values.
    try {
        await ldClient.identify(buildContext(shopper));
    } catch (error) {
        console.error('LaunchDarkly could not switch shoppers. Using fallback values.', error);
    }

    select.disabled = false;
    select.focus();
    showEverything();
}

function showEverything() {
    showAnnouncement();
    showEarlyAccess();
    showContext();
    loadProducts();
}

// --- Flag: announcementOffer (string) ---------------------------------------

function showAnnouncement() {
    // The second argument is the fallback value, used when the flag does not
    // exist or LaunchDarkly cannot be reached.
    const offer = ldClient.variation('announcementOffer', 'free-shipping');

    const announcement = ANNOUNCEMENTS[offer] || ANNOUNCEMENTS['free-shipping'];
    const bar = document.getElementById('announcement');
    bar.textContent = announcement.text;
    bar.style.background = announcement.color;
    bar.style.color = offer === 'member-message' ? '#FFFFFF' : '#191919';
    showFlags();
}

// --- Flag: earlyAccessDrop (boolean) ----------------------------------------

function showEarlyAccess() {
    const enabled = ldClient.variation('earlyAccessDrop', false);

    document.getElementById('early-access').hidden = !enabled;
    showFlags();
}

// --- Flag: memberPricing (boolean, evaluated in Ruby) -----------------------

async function loadProducts() {
    const response = await fetch('/api/products?shopper=' + encodeURIComponent(shopper.key));
    const data = await response.json();
    memberPricing = data.memberPricing;
    memberPricingReason = data.memberPricingReason;

    const earlyAccess = data.products.filter((product) => product.earlyAccess);
    document.getElementById('early-access-grid').innerHTML = earlyAccess.map(productCard).join('');
    document.getElementById('best-sellers-grid').innerHTML = data.products.map(productCard).join('');
    showFlags();
}

function productCard(product) {
    let price = `$${product.price} USD`;
    if (product.memberPrice !== null) {
        price = `<s>$${product.price}</s> $${product.memberPrice} USD <span class="badge">Member price</span>`;
    }
    return `
        <article class="card">
            <img src="/img/${product.image}" alt="${product.name}">
            <h3>${product.name}</h3>
            <p>${price}</p>
            <button type="button" data-product="${product.name}">Add to cart</button>
        </article>`;
}

// --- Custom event: add-to-cart (sent from Ruby) -----------------------------

// Ask the Ruby server to send the event. The server SDK's track() call is
// in app.rb.
async function addToCart(product) {
    const response = await fetch(
        '/api/cart?shopper=' + encodeURIComponent(shopper.key) + '&product=' + encodeURIComponent(product),
        { method: 'POST' },
    );
    const data = await response.json();

    const item = document.createElement('li');
    item.textContent = `${new Date().toLocaleTimeString()}  ${data.event}: ${data.product}`;
    document.getElementById('event-log').prepend(item);
}

// One listener for every "Add to cart" button, including buttons that are
// drawn later.
document.addEventListener('click', (event) => {
    if (event.target.dataset.product) {
        addToCart(event.target.dataset.product);
    }
});

// --- "What LaunchDarkly sees" panel -----------------------------------------

function showContext() {
    document.getElementById('context-view').textContent = JSON.stringify(ldClient.getContext(), null, 2);
}

function showFlags() {
    // variation() gives only the value. variationDetail() also gives the
    // reason for the value, such as which rule matched.
    const announcementOffer = ldClient.variationDetail('announcementOffer', 'free-shipping');
    const earlyAccessDrop = ldClient.variationDetail('earlyAccessDrop', false);

    const rows = [
        ['announcementOffer', announcementOffer.value, 'Browser (JavaScript)', announcementOffer.reason],
        ['earlyAccessDrop', earlyAccessDrop.value, 'Browser (JavaScript)', earlyAccessDrop.reason],
        ['memberPricing', memberPricing, 'Server (Ruby)', memberPricingReason],
    ];
    document.getElementById('flag-view').innerHTML = rows
        .map(([key, value, where, reason]) =>
            `<tr><td>${key}</td><td>${value}</td><td>${where}</td><td>${describeReason(reason)}</td></tr>`)
        .join('');
}

// A reason looks like { kind: 'RULE_MATCH', ruleIndex: 0, ruleId: '...' }.
// The kinds you will see most are:
//   OFF          the flag is off
//   FALLTHROUGH  the flag is on, and no rule matched: the default rule
//   RULE_MATCH   a targeting rule matched
//   ERROR        the flag could not be evaluated, so you got the fallback
function describeReason(reason) {
    if (!reason) {
        return '';
    }
    if (reason.kind === 'RULE_MATCH') {
        return `RULE_MATCH (rule ${reason.ruleIndex + 1})`;
    }
    if (reason.kind === 'ERROR') {
        return `ERROR (${reason.errorKind})`;
    }
    return reason.kind;
}

// `changes` looks like: { flagKey: { current: newValue, previous: oldValue } }
function logChanges(changes) {
    const log = document.getElementById('change-log');
    const time = new Date().toLocaleTimeString();
    for (const [key, change] of Object.entries(changes)) {
        // A flag's settings can change without changing the value we get.
        if (change.current === change.previous) {
            continue;
        }
        const item = document.createElement('li');
        item.textContent = `${time}  ${key}: ${change.previous} → ${change.current}`;
        log.prepend(item);
    }
}

start();
