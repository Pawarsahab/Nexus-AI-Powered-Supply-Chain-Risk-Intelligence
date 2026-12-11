# ADR 0012: Next.js frontend (Phase 14)

Status: accepted, 2026-12-11. Requirements: FR-P-3, P-4, P-6, the page requirements in groups A to I,
NFR-USE-1 to -3, NFR-ML-3, NFR-SEC-1, NFR-REL-2.

## Context

Phase 13 left one HTTP API with login, roles and audit. This phase adds the user interface: 13 pages that read
and act through that API. No page may compute a business figure of its own or show one the API did not send.

## Decisions

1. **Stack as approved in Phase 1.** Next.js 16 (App Router), React 19, TypeScript, Tailwind 4, Recharts and
   React Flow. Phase 1 left the map library open ("e.g. react-simple-maps"): the region map is drawn with
   `d3-geo` and `topojson-client` from the `world-atlas` file in the package, so it needs no map service, key or
   network call. SWR handles loading, caching and refresh.
2. **Page scripts never see a token.** The browser talks only to the Next.js server. `/api/session` logs in and keeps
   both tokens in httpOnly, SameSite=Strict cookies; `/api/nexus/*` passes calls on to FastAPI with the token
   added. Because refresh tokens are single use and reuse revokes the login (ADR 0011), refreshes are
   single-flight: many calls at once share one refresh. Token endpoints cannot be reached through the proxy, and
   a write must come from the same site. The API therefore needs no CORS change.
3. **Roles are shown in the interface and enforced by the API.** Buttons a role cannot use are hidden or
   disabled, and the menu puts each role's own pages first. The API still checks every call.
4. **Filters live in the address.** They follow the user between pages and can be shared as a link. When a page
   or the API does not use a filter, the page says so instead of ignoring it silently.
5. **Every panel names its data source** (real, synthetic, derived, mixed, config), read from the API response
   and not written in the page. A banner says that "now" means 29 January 2018.
6. **Honest numbers.** A missing value is a dash, never zero. A probability is never rounded to 100%. A change in
   a share is shown in points. The Models page compares the delay model with the one-line shipping-mode rule,
   including the metrics where the rule wins.
7. **Colour is never the only signal.** Risk levels have an icon and a word, and every chart has a table view.
   The chart colours were checked for colour-blind separation in both themes.
8. **API additions.** The pages needed data the API did not yet give: weekly or monthly trend, the region map,
   supplier method, comparison and alternatives, forecast products and series, and the executive report as PDF
   (66 endpoints now). Three Phase 12 and 13 faults were found and fixed: the scenario list and the executive
   report failed when called over HTTP, and the threshold `min_risk_increase` refused every value above 1,
   although it is in points and its default is 10.

## Alternatives considered

- **Tokens in localStorage, browser calls FastAPI directly.** Less code, but any script injection could read the
  tokens, and CORS would have to be opened.
- **Server-rendered data on every page.** The pages are filter-driven and refresh after actions, so client
  fetching through one cache is simpler. The page shell is still rendered on the server.
- **A tile map (Leaflet, Mapbox).** Needs an outside service; the points are region centres, not addresses.

## Consequences

- Two processes run locally: FastAPI (8001) and Next.js (3001).
- The Next.js server forwards the caller's address in `X-Forwarded-For`, and a client can send a false one, so the
  login limit per address is weaker than it looks. The account lockout after five failures still applies. Phase 16
  must set the trusted proxy correctly, and set `NEXUS_COOKIE_SECURE=1` behind HTTPS.
- The content security policy allows inline scripts, which Next.js needs without per-request nonces. Revisit in
  Phase 16.
