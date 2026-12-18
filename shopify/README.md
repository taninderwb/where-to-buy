## Shopify Where to Buy

Deploy this repo to Render first. The section loads JavaScript, CSS, images and the public API from https://where-to-buy.onrender.com. Only use a trusted host because the script runs in the storefront.

1. In a copy of the theme, add snippets/rd-store-locator.liquid first. Then update blocks/rd-where-to-buy.liquid and sections/where-to-buy.liquid using the files in this folder. The existing product.json already places the block between badges and ingredients.
2. In the existing Where to Buy JSON template, change only rd_wtb to match templates/page.where-to-buy.json. Preserve any newer theme editor changes. Leave the original rd-where-to-buy-page.liquid file in place for rollback.
3. Preview the page. Verify the hero, product selection, M8V search, pins, location permission and claims strip on desktop and mobile. Keep the demo private until store data and mappings have been approved.

Render accepts https://casamendosa.ca, https://www.casamendosa.ca and https://cuavgy-sx.myshopify.com by default. For another storefront or preview origin, set SHOPIFY_ORIGINS on Render to a comma-separated list of all allowed origins including production. Use the exact storefront origin from the browser, without a page path. No API key is needed. Browser location sends coordinates to Render after permission. IP suggestions are optional and may be unavailable behind a proxy.

## Product pages

The block reads the selected or first available Shopify variant on Liquid render. The five mock SKUs and corresponding RD aliases are in the case statement. Verify aliases against Shopify before rollout. Preserve inventory SKUs by changing the alias in the block if needed. Unmapped breads retain MikMak or the theme's retailer list. For a multi-variant theme that changes variants without rendering the product block again, refresh the block on variant changes before using it.

Only the Where to Buy section renders a bread selector. Both layouts use the same snippet. Test the templates with python scripts/check_shopify_liquid.py after installing python-liquid 3 in a test environment. This dependency is unnecessary on Render.
