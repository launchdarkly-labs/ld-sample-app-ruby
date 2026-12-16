# ToggleWear Mini: a small storefront that shows how to use LaunchDarkly
# feature flags and targeting from Ruby (this file) and from JavaScript
# in the browser (public/js/app.js).
#
# What to look for in this file:
#   1. Connecting to LaunchDarkly      -> "Connect to LaunchDarkly" below
#   2. Building a context              -> build_context()
#   3. Evaluating a flag for a context -> get "/api/products"
#   4. Sending a custom event          -> post "/api/cart"

require "dotenv"
require "json"
require "ldclient-rb"
require "sinatra/base"

# The port the site runs on.
PORT = 3000

# Print each line as soon as it is written, even when the output is not a
# terminal.
$stdout.sync = true

# ---------------------------------------------------------------------------
# Sample data
# ---------------------------------------------------------------------------

# The people you can "shop as". Each one becomes a LaunchDarkly context.
# `role` and `tier` are the attributes the targeting rules look at.
#   role: "shopper", "beta" or "developer"
#   tier: "none", "gold" or "platinum"
SHOPPERS = [
  { key: "guest",          name: "Guest",          role: "shopper",   tier: "none",     anonymous: true },
  { key: "alex-rivera",    name: "Alex Rivera",    role: "shopper",   tier: "gold",     anonymous: false },
  { key: "diane-whitaker", name: "Diane Whitaker", role: "shopper",   tier: "platinum", anonymous: false },
  { key: "megan-caldwell", name: "Megan Caldwell", role: "beta",      tier: "none",     anonymous: false },
  { key: "chris-donovan",  name: "Chris Donovan",  role: "developer", tier: "none",     anonymous: false },
]

# `price` is in whole US dollars.
# `earlyAccess` means the product is part of the "early access drop".
PRODUCTS = [
  { name: "ToggleWear Hoodie",  price: 68, image: "hoodie.webp",     earlyAccess: true },
  { name: "ToggleWear Tee",     price: 34, image: "tee.webp",        earlyAccess: true },
  { name: "Bucket Hat",         price: 34, image: "bucket-hat.webp", earlyAccess: true },
  { name: "Checkerboard Socks", price: 18, image: "socks.webp",      earlyAccess: true },
  { name: "ToggleWear Cap",     price: 32, image: "cap.webp",        earlyAccess: false },
  { name: "Enamel Mug Set",     price: 28, image: "mugs.webp",       earlyAccess: false },
  { name: "Sticker Pack",       price: 12, image: "stickers.webp",   earlyAccess: false },
  { name: "Canvas Tote",        price: 24, image: "tote.webp",       earlyAccess: false },
]

# ---------------------------------------------------------------------------
# LaunchDarkly
# ---------------------------------------------------------------------------

# Reads a key from the environment. If the key is missing, this prints a
# message and stops the app.
def read_key(name)
  abort "#{name} is not set. Add it to the .env file, or set it as an environment variable." unless ENV.key?(name)
  ENV[name]
end

# Read LD_SDK_KEY and LD_CLIENT_KEY from a .env file, if there is one.
Dotenv.load
sdk_key = read_key("LD_SDK_KEY")
CLIENT_SIDE_ID = read_key("LD_CLIENT_KEY")

# Connect to LaunchDarkly. Create one client and share it for the life
# of the app. It keeps a streaming connection open, so flag changes
# arrive within moments and every evaluation uses the latest rules.
#
# The last argument is how many seconds to wait for the first set of flag
# data.
CLIENT = LaunchDarkly::LDClient.new(sdk_key, LaunchDarkly::Config.new, 5)

if CLIENT.initialized?
  puts "LaunchDarkly SDK successfully initialized!"
else
  warn "LaunchDarkly SDK failed to initialize. Flags will use fallback values."
end

# Note: the Ruby SDK can also tell you when a flag changes, with
# CLIENT.flag_tracker.add_listener(...). This app does not need it: the
# client always holds the latest flag data, so each request evaluates the
# current rules. The browser listens for changes instead
# (see public/js/app.js).

# A context tells LaunchDarkly who a flag is being evaluated for.
# Targeting rules match on its attributes (here: `role` and `tier`).
# The browser builds the same context in public/js/app.js.
def build_context(shopper)
  LaunchDarkly::LDContext.create({
    key: shopper[:key],
    kind: "user",
    name: shopper[:name],
    anonymous: shopper[:anonymous],
    role: shopper[:role],
    tier: shopper[:tier],
  })
end

# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

# Finds the shopper the browser asked for. Falls back to the guest.
def find_shopper(key)
  SHOPPERS.find { |shopper| shopper[:key] == key } || SHOPPERS[0]
end

class App < Sinatra::Base
  set :port, PORT
  set :bind, "0.0.0.0"

  # Everything that is not listed here is a plain file from the public
  # folder. no-cache makes the browser check for a newer file each time, so
  # edits show up on reload.
  set :public_folder, File.join(__dir__, "public")
  set :static_cache_control, [:no_cache]

  # Keep the output short: hide Sinatra's and Puma's own startup lines.
  set :quiet, true
  set :server_settings, { Silent: true }

  get "/" do
    cache_control :no_cache
    send_file File.join(settings.public_folder, "index.html")
  end

  # GET /api/config
  # Gives the browser what it needs to start the JavaScript SDK.
  # The client-side ID is safe to share with browsers. The SDK key is not.
  get "/api/config" do
    content_type :json
    { clientSideId: CLIENT_SIDE_ID, shoppers: SHOPPERS }.to_json
  end

  # GET /api/products?shopper=alex-rivera
  # Evaluates the `memberPricing` flag in Ruby for the chosen shopper.
  get "/api/products" do
    context = build_context(find_shopper(params["shopper"]))

    # Evaluate the flag. The last argument is the fallback value, used when
    # the flag does not exist or LaunchDarkly cannot be reached.
    #
    # variation() gives only the value. variation_detail() also gives the
    # reason for the value, such as which rule matched.
    detail = CLIENT.variation_detail("memberPricing", context, false)
    member_pricing = detail.value

    products = PRODUCTS.map do |product|
      # Members get 15% off, rounded to the nearest dollar.
      member_price = member_pricing ? (product[:price] * 0.85).round : nil
      product.merge(memberPrice: member_price)
    end

    content_type :json
    { memberPricing: member_pricing, memberPricingReason: detail.reason, products: products }.to_json
  end

  # POST /api/cart?shopper=alex-rivera&product=Bucket%20Hat
  # Sends a custom event to LaunchDarkly. Metrics count these events, so
  # you can measure what a flag change does to your shoppers.
  post "/api/cart" do
    context = build_context(find_shopper(params["shopper"]))
    product = params["product"] || ""

    # "add-to-cart" is the event key. A metric in LaunchDarkly listens for
    # this key. The data is optional and can be any JSON.
    CLIENT.track("add-to-cart", context, { product: product })

    content_type :json
    { event: "add-to-cart", product: product }.to_json
  end
end

# ---------------------------------------------------------------------------
# Start up
# ---------------------------------------------------------------------------

begin
  # Sinatra runs on the Puma web server. after_booted runs once Puma is
  # listening on the port.
  App.run! do |puma|
    puma.events.after_booted do
      puts "ToggleWear Mini is running at http://localhost:#{PORT}"
    end
  end
rescue Errno::EADDRINUSE => e
  abort "Could not start the server on port #{PORT}: #{e.message}"
end

# App.run! returns when you press Ctrl+C. Send any analytics events
# that are still waiting, then disconnect.
CLIENT.close
puts "Service closed successfully"
