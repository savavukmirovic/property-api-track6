# NYC Due Diligence — Design System & Build Guide for Agents

> **Audience:** a coding agent (and the humans reviewing it).
> **Source of truth for visuals:** the Claude Design canvas [NYC Due Diligence Screens](https://claude.ai/artifact/4grNdcWsVqrBB7cRVCNa9G) — artboards *Web · search*, *Web · property profile*, *Mobile · search*, *Mobile · profile*, *Panel states · spec*.
> **Source of truth for behaviour:** [REQUIREMENTS.md](REQUIREMENTS.md).
>
> Every value below was taken from those artboards. If something you need is not here, **compose it from existing tokens and components — do not invent a new colour, size, radius or shadow.** If that is impossible, stop and ask.

---

## 0. The non-negotiables (read first)

1. **Failed is never drawn like empty.** Every data panel renders exactly one of: `loading`, `loaded`, `stale`, `empty`, `failed`. The type system must make it impossible to render `failed` with the `empty` UI (§4.1).
2. **Every panel shows its own as-of date**, from the BFF's `sources[]`. Freshness is design, never a footnote.
3. **The risk score never appears without its drivers.** `RiskScoreCard` will not compile with an empty drivers list.
4. **Match confidence is visible before the click.** `EXACT` and `FALLBACK` are different component states, different colours, different borders.
5. **No raw values in app code.** No hex colours, no px font sizes, no `style={{…}}` in `apps/web`. Only tokens (via `@nyc/ui` components or CSS variables).
6. **Accessibility as drawn:** real `<button>` / `<a href>`, every input has a `<label>`, 44px minimum touch targets, visible focus ring, 4.5:1 text contrast.
7. **The UI never computes domain values.** Freshness verdicts (`fresh | lagging | stale`) and the risk score come from the BFF. The UI only maps them to appearance.

---

## 1. Packages and where things live

```
packages/
  design-tokens/          # @nyc/design-tokens — the ONE token set (web + Expo)
    src/tokens.ts         # source of truth (TS object)
    scripts/build-css.ts  # emits dist/tokens.css (CSS custom properties)
  ui/                     # @nyc/ui — reusable React (web) components
    src/primitives/       # Button, TextField, Card, Pill, Skeleton, Callout…
    src/domain/           # DataPanel, FreshnessBadge, MatchRow, RiskScoreCard…
    src/layout/           # AppHeader, PageContainer, PanelGrid
    src/index.ts          # named exports only
  shared/                 # @nyc/shared — GENERATED API types (never edit)
apps/
  web/                    # Next.js App Router — pages compose @nyc/ui
    src/features/search/
    src/features/property/
    src/features/watchlist/
    src/features/auth/
  mobile/                 # Track 3 — Expo; consumes @nyc/design-tokens (TS object), not tokens.css
```

**Styling approach (web):** CSS Modules + CSS custom properties generated from `tokens.ts`. No Tailwind, no CSS-in-JS. Reasons: zero runtime, tokens are shared verbatim with React Native as a TS object, and CSS Modules keep each component's styles next to it where an agent can't leak them elsewhere.

`apps/web/next.config.ts` must include `transpilePackages: ['@nyc/ui', '@nyc/design-tokens']`, and `app/layout.tsx` imports `@nyc/design-tokens/dist/tokens.css` once.

**Font:** Inter 400/500/600/700 via `next/font/google`, exposed as `--font-sans`. Fallback `system-ui, sans-serif`.

**Icons:** `lucide-react` (stroke icons, 24 viewBox, round caps — matches the canvas). Decorative icons get `aria-hidden`. Icon-only buttons get `aria-label`.

---

## 2. Design tokens (exact values)

### 2.1 `packages/design-tokens/src/tokens.ts`

```ts
export const tokens = {
  color: {
    text: {
      primary:   '#14161F', // ink — headings, body
      secondary: '#464B5C', // muted — meta, helper text, inactive nav
      inverse:   '#FFFFFF',
    },
    surface: {
      page:   '#F6F7FA', // app background, selected list row
      card:   '#FFFFFF',
      skeleton:      '#EEF0F4',
      skeletonLine:  '#DCDFE7',
      skeletonLine2: '#E5E7ED',
    },
    border: {
      default: '#E3E5EC', // cards, panels, rows, header bottom
      strong:  '#C4C8D4', // secondary buttons, plain inputs
    },
    brand: {
      solid:  '#4B3BC4', // primary button, logo mark, active tab, focused input border, links
      hover:  '#2F2396', // link hover, strong brand text
      soft:   '#EFEDFC', // active nav bg, chips, callout bg
      border: '#C9C3F5', // chip border
      text:   '#3A2CA8', // text on brand.soft
      ink:    '#2A2160', // callout body text
      focus:  '#8A7DF0', // focus ring
    },
    state: {
      loaded: { solid: '#0A7A55', text: '#0A6B4B', textStrong: '#0A5A3F', soft: '#E6F5EF', border: '#A9DCC6', panelBg: '#FFFFFF', panelBorder: '#E3E5EC' },
      empty:  { solid: '#4B3BC4', text: '#3A2CA8', textStrong: '#2F2396', soft: '#EFEDFC', border: '#C9C3F5', panelBg: '#FFFFFF', panelBorder: '#E3E5EC' },
      stale:  { solid: '#B87A1E', fill: '#8A5300', text: '#6B4100', soft: '#FDF3E1', border: '#EBC98E', panelBg: '#FFFBF3', panelBorder: '#EBC98E' },
      failed: { solid: '#B42318', text: '#7A1810', soft: '#FDECEA', border: '#F1B4AD', panelBg: '#FDECEA', panelBorder: '#F1B4AD', badgeBg: '#FFFFFF' },
    },
    match: {
      exact:    { bg: '#0A7A55', fg: '#FFFFFF', rowBg: '#FFFFFF', rowBorder: '#E3E5EC', rowBorderStyle: 'solid' },
      fallback: { bg: '#8A5300', fg: '#FFFFFF', rowBg: '#FDF3E1', rowBorder: '#B87A1E', rowBorderStyle: 'dashed', meta: '#6B4100' },
    },
    risk: { tileBg: '#8A5300', tileFg: '#FFFFFF' },
  },

  font: {
    family: { sans: 'Inter, system-ui, sans-serif' },
    weight: { regular: 400, medium: 500, semibold: 600, bold: 700 },
    size: {
      caption: 13, // pills, eyebrows, tab labels, panel meta, footnotes
      meta:    14, // sub-lines, helper text, hints
      small:   15, // nav links, panel body, chips
      body:    16, // default body
      lead:    17, // panel title (web), brand name, search input text
      h3:      18, // card titles ("Risk drivers")
      h2:      20, // section titles
      h1Mobile: 26, // property name on mobile
      titleMobile: 28, // screen title on mobile ("Search")
      h1:      34, // page title (web)
      display: 48, // risk number
    },
    lineHeight: { tight: 1.15, mobile: 1.45, body: 1.5, display: 1 },
    tracking: { title: '-0.02em', pill: '0.04em', eyebrow: '0.06em', eyebrowWide: '0.1em' },
  },

  space: { 0: 0, 0.5: 2, 1: 4, 1.5: 6, 2: 8, 2.5: 10, 3: 12, 3.5: 14, 4: 16, 4.5: 18, 5: 20, 6: 24, 7: 28, 8: 32, 10: 40, 12: 48, 14: 56, 16: 64 },

  radius: { xs: 6, sm: 8, md: 10, lg: 12, xl: 14, pill: 999 },

  shadow: { card: '0 1px 2px rgba(20, 22, 31, 0.04)' },

  size: {
    control:   44, // min height: secondary/danger buttons, chips, icon buttons, BBL input
    controlLg: 52, // primary search button, search field, mobile risk pill, tab item
    rowWeb:    64, // match row (web)
    rowMobile: 68, // match row (mobile)
    panelRowMobile: 60, // collapsed panel row (mobile)
    header:    64, // web app header
    riskTileW: 128, riskTileH: 112,
    dot: 8, swatch: 20, logo: 28,
    icon: { xs: 14, sm: 16, md: 18, lg: 20, xl: 22, alert: 28 },
  },

  border: { width: 1, focusInput: 2, focusRing: 3, focusOffset: 2 },

  layout: {
    containerSearch:  1040,
    containerProfile: 1120,
    gutter: 24,       // page side padding (web)
    gutterMobile: 16,
    panelMin: 420,    // profile panel grid min column
    stateCardMin: 280,
    breakpoint: { sm: 640, md: 768, lg: 1024 },
  },
} as const;

export type Tokens = typeof tokens;
```

### 2.2 Generated CSS variables (`dist/tokens.css`)

`scripts/build-css.ts` flattens the object to kebab-case custom properties on `:root`, adding `px` to numeric size/space/radius values. Examples of the resulting names (use these exact names in CSS Modules):

```css
:root {
  --color-text-primary: #14161F;
  --color-text-secondary: #464B5C;
  --color-surface-page: #F6F7FA;
  --color-border-default: #E3E5EC;
  --color-brand-solid: #4B3BC4;
  --color-brand-focus: #8A7DF0;
  --color-state-failed-panel-bg: #FDECEA;
  --color-match-fallback-row-border: #B87A1E;
  --font-size-body: 16px;
  --space-4: 16px;   /* keys with a dot become dashes: space-2.5 → --space-2-5 */
  --radius-xl: 14px;
  --size-control: 44px;
  --shadow-card: 0 1px 2px rgba(20, 22, 31, 0.04);
  /* … every token … */
}
```

The build script is the only code that knows hex values. A CI check fails if `tokens.css` is out of date with `tokens.ts` (regenerate + `git diff --exit-code`, same pattern as `packages/shared`).

### 2.3 Contrast pairs that are allowed

Only these text/background pairs exist in the design. Use them; don't create new combinations.

| Text | On | Used for |
|---|---|---|
| `text.primary` | `surface.card`, `surface.page` | body, headings |
| `text.secondary` | `surface.card`, `surface.page` | meta, helper |
| `text.inverse` | `brand.solid`, `state.loaded.solid`, `state.stale.fill`, `state.failed.solid` | buttons, pills, risk tile |
| `brand.text` | `brand.soft` | chips, active nav, empty pill |
| `brand.ink` | `brand.soft` | callout body |
| `state.loaded.text` | `state.loaded.soft` | loaded badge |
| `state.loaded.textStrong` | `state.loaded.soft` | offline/saved banner |
| `state.stale.text` | `state.stale.soft`, `state.stale.panelBg` | stale badge, caveat, fallback meta |
| `state.failed.text` | `state.failed.soft` | failed copy |
| `state.failed.solid` | `color.surface.card` (`state.failed.badgeBg`) | failed badge, retry outline button |

Playwright runs `@axe-core/playwright` on every page; contrast violations fail the build.

---

## 3. Primitive components (`@nyc/ui/primitives`)

Rules for every component in `@nyc/ui`:

- **Named export**, file under 200 lines, one folder per component: `Button.tsx`, `Button.module.css`, `Button.stories.tsx`, `Button.test.tsx`.
- **Props are a closed union of variants** — no `className` or `style` passthrough on domain components (primitives may accept `className` only for layout: margin/grid placement).
- Forward refs on anything focusable. Spread remaining native props (`...rest`) on the underlying element so `aria-*` and `data-*` work.
- A Storybook story **per state/variant**; Playwright screenshots the stories (§7).
- CSS uses only `var(--…)` tokens. A stylelint rule (`color-no-hex`, `declaration-property-unit-disallowed-list` for `px` on font-size) runs on `packages/ui` and `apps/web`, with `packages/design-tokens` exempt.

### 3.1 Button

| Variant | Background | Text | Border | Min height | Radius | Weight | Used where |
|---|---|---|---|---|---|---|---|
| `primary` | `brand.solid` | `text.inverse` | none | `controlLg` (52) or `control` (44) via `size` | `md` (10) | 600 | Search submit, Printable report |
| `secondary` | `surface.card` | `text.primary` | 1px `border.strong` | 44 | `md` | 600 | Save to watchlist |
| `danger` | `state.failed.solid` | `text.inverse` | none | 44 | `md` | 600 | "Try again", "Retry all" |
| `dangerOutline` | `surface.card` | `state.failed.solid` | 1px `state.failed.solid` | 44 | `md` | 600 | Per-panel "Retry {title}" |
| `chip` | `brand.soft` | `brand.text` | 1px `brand.border` | 44 | `pill` | 600, 14px | Borough suggestions |

Padding: `0 22px` (primary lg), `0 18px` (primary/secondary/danger md), `0 16px` (dangerOutline), `0 14px` (chip). Optional leading icon at 18px with 8px gap. Focus: `outline: 3px solid var(--color-brand-focus); outline-offset: 2px` (all focusable elements — put this in a shared `focus.module.css` and compose it).

```tsx
type ButtonProps = React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant: 'primary' | 'secondary' | 'danger' | 'dangerOutline' | 'chip';
  size?: 'md' | 'lg';          // md = 44, lg = 52
  icon?: React.ReactNode;      // leading, decorative
};
export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ variant, size = 'md', icon, children, type = 'button', ...rest }, ref) => (
    <button ref={ref} type={type} className={cx(s.base, s[variant], s[size])} {...rest}>
      {icon && <span aria-hidden className={s.icon}>{icon}</span>}
      {children}
    </button>
  ),
);
```

`ButtonLink` is the same styles on `next/link` (`<a href>`) — used for "Printable report". Never wrap a `<button>` inside a link.

### 3.2 IconButton
44×44, radius `md`, `surface.card` bg, 1px border in the tone's solid colour, 20px icon. `aria-label` is a **required** prop. Used for mobile "Retry violations".

### 3.3 TextField / SearchField
- `label` is a **required** prop; rendered as a visible `<label htmlFor>` (15px/600 web, 16px/600 mobile). No placeholder-as-label.
- `TextField`: min-height 44, radius `md`, 1px `border.strong`, padding `0 12px`, 15px text.
- `SearchField`: min-height 52, radius `md` (web) / `lg` (mobile), **2px `brand.solid` border**, padding `0 14px`, leading 20px search icon in `text.secondary`, 10px gap, input text 17px, `type="search"`, `autoComplete="off"`.
- `hint` prop renders below at 14px `text.secondary` (e.g. "↑ ↓ to move · Enter to open profile · Esc to clear").

### 3.4 Card
`surface.card` bg, 1px `border.default`, radius `xl` (14) web / `lg` (12) mobile, padding 20, `shadow.card` (search card only — prop `elevated`). Flex column, gap 14.

### 3.5 Pill (badge)
Inline-flex, gap 6, padding `4px 10px` (status) or `5px 12px` (match), radius `pill`, 13px. Two families:
- **Solid** (match pills, uppercase, 700, tracking `pill`): `bg`/`fg` from `match.exact` / `match.fallback`, with a 14px leading icon (check / alert-circle).
- **Soft** (status badges, sentence case, 600): `state.*.soft` bg + `state.*.text` text + leading 8px `StatusDot`. Failed badge uses `state.failed.badgeBg` (white) instead of soft.

### 3.6 StatusDot
8×8 circle, `state.*.solid` (stale uses `state.stale.solid` `#B87A1E`). Always `aria-hidden` — the text beside it carries the meaning.

### 3.7 Skeleton
Row block: height 56, radius `md`, bg `surface.skeleton`, padding `0 14px`, two lines (12px tall `skeletonLine`, 10px tall `skeletonLine2`, radius `xs`, widths vary 30–66%). Container has `aria-busy="true"` and an `aria-label` ("Loading matches"). Respect `prefers-reduced-motion` if you add a shimmer.

### 3.8 Callout
Variants:
- `info` — `brand.soft` bg, radius `lg`, padding `16px 20px`, 40px round `brand.solid` icon disc, text `brand.ink` 16px with a bold lead-in.
- `success` — `state.loaded.soft` bg, 1px `state.loaded.border`, radius `lg`, padding `12px 14px`, 20px icon, text `state.loaded.textStrong` (offline/saved banner).
- `caveat` — `surface.card` bg, 1px `state.stale.border`, radius `sm`, padding `10px 12px`, 14px `state.stale.text`, bold "Coverage caveat." lead-in.
- `alert` — `state.failed.soft` bg, 1px `state.failed.border`, radius `xl`, padding 20, `role="alert"`, 28px warning icon in `state.failed.solid`, title 700 + body 14px both `state.failed.text`.

### 3.9 Text helpers
`Eyebrow` (13px, 700, uppercase, tracking `eyebrow`), `PageTitle` (34px / 700 / tight / tracking `title`; mobile 28px), `SectionTitle` (20px / 700), `Meta` (14px `text.secondary`). Headings keep a correct `h1 → h2` order per page — the visual component takes an `as` prop.

---

## 4. Domain components (`@nyc/ui/domain`)

### 4.1 `DataPanel` — the most important component

**State type (export from `@nyc/ui`; build it from `@nyc/shared` data):**

```ts
export type FreshnessVerdict = 'fresh' | 'lagging' | 'stale'; // from BFF, never computed in UI

export type PanelState<T> =
  | { status: 'loading' }
  | { status: 'loaded'; data: T; asOf: string }                                      // verdict === 'fresh'
  | { status: 'stale';  data: T; asOf: string; verdict: Exclude<FreshnessVerdict, 'fresh'>; lagLabel: string }
  | { status: 'empty';  asOf: string; message: string }                              // positive sentence, required
  | { status: 'failed'; message: string; onRetry: () => void };                      // never optional
```

**Props:**

```ts
type DataPanelProps<T> = {
  title: string;                 // "Violations"
  source: string;                // "ECB · HPD"
  state: PanelState<T>;
  renderData: (data: T) => React.ReactNode; // only called for loaded/stale
  caveat?: string;               // coverage caveat, shown for loaded AND stale
};
```

Render with an exhaustive `switch (state.status)` and a `const _never: never = state` default. **No `default` branch that renders something.** A `data.length === 0` check inside `renderData` is a bug — emptiness must arrive as `status: 'empty'`.

**Visual spec per state (web):**

| | Panel bg | Panel border | Badge | Body |
|---|---|---|---|---|
| loading | `surface.card` | `border.default` | none | 2 skeleton lines, `aria-busy` |
| loaded | `state.loaded.panelBg` | `state.loaded.panelBorder` | soft green: "as of {asOf}" | `renderData(data)` + optional caveat |
| stale | `state.stale.panelBg` | `state.stale.panelBorder` | soft amber: "as of {asOf} — {lagLabel}" | `renderData(data)` + optional caveat |
| empty | `state.empty.panelBg` | `state.empty.panelBorder` | soft purple: "as of {asOf}" | 20px check-circle icon (`brand.solid`) + message in `state.empty.textStrong`, 15px |
| failed | `state.failed.panelBg` | `state.failed.panelBorder` | white bg, red text: "could not load" | `role="alert"`: 20px warning icon + message in `state.failed.text` 15px, then `Button variant="dangerOutline"` "Retry {title}" |

Panel box: radius `xl` (14), padding `18px 20px`, flex column gap 14, min-height 150. Header row: `title` (h2 visually 17px/700) + `source` (13px `text.secondary`) baseline-aligned with 8px gap on the left; badge right; wraps with 8px gap. The `<section>` gets `aria-label={title}`.

**Stale escalation:** `verdict: 'lagging'` → soft amber badge. `verdict: 'stale'` → same panel, but the badge switches to the **solid** style (`state.stale.fill` bg, white text) so the escalation is visible at a glance. Thresholds live in the BFF.

**Mobile density (Expo, Track 3, and web < `sm`):** the panel collapses to a 60px row button (`aria-expanded`), radius `lg`, padding `0 14px`: title 600 left; right side = dot + short state text in the state's `text` colour + 18px chevron. Short texts: loaded → date ("12 Aug"), stale → "Lagging 21 mo", empty → "No records", failed → **not collapsible**: always-open alert row with "Couldn't load — not “none”" and a 44px `IconButton` retry.

### 4.2 `KeyValueList`
`<dl>` grid `minmax(0,1fr) minmax(0,1.4fr)`, gap `6px 16px`, 15px. `dt` in `text.secondary`, `dd` 500 weight, margin 0. Used inside `renderData`.

### 4.3 `FreshnessBadge`
Thin wrapper over soft `Pill` + `StatusDot` that takes `PanelState['status']` and the label. Exported separately so the report page can reuse it.

### 4.4 `MatchRow` and `MatchPill`

```ts
type MatchRowProps = {
  label: string;              // "350 5th Ave, Manhattan"
  detail: string;             // "BBL 1008350035 · BIN …" or the fallback warning
  confidence: number;         // 0–1, rendered as "confidence 0.42" (2 decimals, tabular-nums)
  matchType: 'exact' | 'fallback'; // derived in BFF from GeoSearch confidence/match_type
  selected: boolean;
  onSelect: () => void;
  density?: 'web' | 'mobile';
};
```

- A `<button role="option" aria-selected>` inside a `role="listbox"` container. Min-height 64 (web) / 68 (mobile), padding `14px 16px`, radius `md` web / `lg` mobile, flex row wrap, space-between, gap 12.
- **exact:** bg `surface.card` (or `surface.page` when selected), 1px solid `border.default`, green solid `MatchPill` "EXACT" with check icon.
- **fallback:** bg `match.fallback.rowBg`, **1px dashed** `match.fallback.rowBorder`, detail and confidence text in `match.fallback.meta`, amber solid `MatchPill` "FALLBACK" with alert-circle icon. Detail copy must say what was guessed ("street matched, house number guessed").
- Selected / keyboard-active row: `outline: 3px solid brand.focus; outline-offset: 2px`.
- Condo billing lots (BBL ending `7501`) append "condo billing lot — sale history may be incomplete" to `detail`.

### 4.5 `SearchResults` (state container)

```ts
type SearchState =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'results'; matches: Match[] }
  | { status: 'empty'; query: string }
  | { status: 'failed'; onRetry: () => void };
```
- `loading` → 3 `Skeleton` rows.
- `empty` → eyebrow "NO RESULTS" (`brand.solid`), "No matches for “{query}”" (600), "Try adding a borough:" + `chip` buttons (Manhattan, Brooklyn, Queens, Bronx, Staten Island), then a labelled `TextField` "Or enter a BBL" (`inputMode="numeric"`, placeholder "10-digit BBL, e.g. 1008350035").
- `failed` → `Callout alert` variant: eyebrow "REQUEST FAILED", "We couldn’t reach the address service.", "This is not “no results” — we don’t know yet. Your search is kept.", `Button danger` "Try again". Keep the query in the input.

### 4.6 `RiskScoreCard` / `RiskUnavailable`

```ts
type RiskScoreCardProps = {
  score: number;                       // from BFF/Python — never computed in UI
  drivers: [string, ...string[]];      // non-empty tuple: compile error if empty
  asOf: string;
  density?: 'web' | 'mobile';
};
```
- **Web:** Card with flex wrap gap 24. Left tile 128×112, radius `lg`, `risk.tileBg`, score 48px/700/tabular-nums, label "RISK · OF 100" 13px/600/tracking `eyebrow`. Right: `h2` "Risk drivers" 18px/700, `<ul>` of drivers, footnote 13px `text.secondary`: "Computed once, by the Property API · as of {asOf}."
- **Mobile:** a 52px full-width pill button, `risk.tileBg`, white 700 16px: "Risk {score} · {n} drivers" + chevron; expands to the list (`aria-expanded`).
- **`RiskUnavailable`:** `Callout alert` with "Risk score unavailable — we couldn’t reach the Property API." / "Nothing below is a clean record. Every section says what failed." + `Button danger` "Retry all". Rendered instead of `RiskScoreCard` whenever the profile query failed.

### 4.7 `PropertyHeader`
Back link ("← Back to search", 14px/500), `PageTitle` address, meta line "{Borough} · BBL {bbl} · BIN {bin} · <match quality>" where match quality is 600 in `state.loaded.text` for exact or `state.stale.text` for fallback. Right side (wraps under on narrow): `Button secondary` "Save to watchlist" (bookmark icon) and `ButtonLink primary` "Printable report" (printer icon), gap 10.

### 4.8 Layout components
- **`AppHeader`:** white bg, 1px bottom `border.default`, inner container same max-width as the page, min-height 64, padding `0 24px`, flex wrap space-between. Brand = 28px `brand.solid` rounded-8 square with 16px white building icon + "NYC Due Diligence" 17px/700. Nav links: padding `10px 14px`, radius `sm`, 15px; active = `brand.soft` bg + `brand.solid` text + 600 + `aria-current="page"`; inactive = `text.secondary` 500.
- **`PageContainer`:** `max-width` `containerSearch` | `containerProfile`, `margin: 0 auto`, padding `48px 24px 64px` (search) or `32px 24px 64px` (profile), flex column, gap 40 (search) / 24 (profile).
- **`PanelGrid`:** `display: grid; grid-template-columns: repeat(auto-fit, minmax(min(420px, 100%), 1fr)); gap: 16px`. (The `min(…, 100%)` stops overflow at phone width.)
- **`StateCardGrid`:** same pattern with 280px.
- **`BottomTabBar`** (mobile only): 3-column grid (Search · Saved · Me), white, 1px top border, padding `6px 8px 26px`, items 52px tall, 22px icon over 13px label; active `brand.solid` 600, inactive `text.secondary` 500.

---

## 5. Copy rules (exact strings)

| Situation | Copy |
|---|---|
| Empty panel | "No {thing} on record for this BBL. Checked against {source} as of {date}." — always positive, always dated |
| Failed panel | "We could not load {thing}. This is not the same as “no {thing}” — don’t rely on this section until it loads." |
| Failed panel (whole API down) | "We could not load {thing} — the Property API is unreachable. This is not an empty record." |
| Stale badge | "as of {Mon YYYY} — lagging {n} mo" |
| Fresh badge | "as of {D Mon YYYY}" |
| Search failed | "We couldn’t reach the address service." / "This is not “no results” — we don’t know yet. Your search is kept." |
| Fallback match | "Fallback match — street matched, house number guessed. Check before you continue." |
| Coverage caveat (sale history) | "Co-op transfers are absent from ACRIS, and condo unit sales sit on unit lots. Treat this history as incomplete." |
| Offline (mobile) | "**Saved · offline.** Last synced {relative}. Saved profiles show their own as-of dates." |

Dates: `Intl.DateTimeFormat('en-US')`, through one helper `formatAsOf()` in `@nyc/ui` — not ad hoc.

---

## 6. Building the pages

Every page = **feature hook (data) → state mapping → `@nyc/ui` composition.** Pages contain no styling of their own beyond picking layout components.

### 6.1 Data → UI mapping (`apps/web/src/features/property/toPanelState.ts`)

```ts
// profile: generated PropertyProfile type from @nyc/shared
export function toPanelState<T>(
  query: UseQueryResult<PropertyProfile>,
  pick: (p: PropertyProfile) => PanelPayload<T> | undefined, // per-panel slice incl. status from BFF
  refetch: () => void,
  copy: { thing: string },
): PanelState<T> {
  if (query.isPending) return { status: 'loading' };
  if (query.isError)   return { status: 'failed', message: failedApiDown(copy.thing), onRetry: refetch };
  const panel = pick(query.data);
  if (!panel || panel.error) return { status: 'failed', message: failedPanel(copy.thing), onRetry: refetch }; // BFF "partial data"
  if (panel.records === 0)   return { status: 'empty', asOf: panel.asOf, message: emptyCopy(copy.thing, panel) };
  if (panel.freshness !== 'fresh') return { status: 'stale', data: panel.data, asOf: panel.asOf, verdict: panel.freshness, lagLabel: panel.lagLabel };
  return { status: 'loaded', data: panel.data, asOf: panel.asOf };
}
```
Field names follow whatever `@nyc/shared` generates; the **branch order** (pending → error → missing/partial → empty → stale → loaded) is what matters. Unit-test every branch.

### 6.2 Search page — `app/page.tsx` (artboard *Web · search*)

```
<AppHeader active="search" container="search" />
<PageContainer width="search">
  <section>
    <PageTitle>Find a property</PageTitle>
    <Meta>Search an address or BBL. Match confidence is shown before you click — …</Meta>
    <Card elevated>
      <SearchField label="Address or BBL" … />  + <Button variant="primary" size="lg">Search</Button>
      <SearchResults state={searchState} />     // listbox of MatchRow
      <Meta>↑ ↓ to move · Enter to open profile · Esc to clear</Meta>
    </Card>
  </section>
</PageContainer>
```
- Data: `useAddressSearch(q)` in `features/search` → BFF `GET /api/search?q=` (never GeoSearch directly from the browser in production; the BFF owns caching). TanStack Query with 250ms debounce, `AbortSignal` cancellation, `keepPreviousData`.
- Keyboard: ↑/↓ moves `aria-selected`, Enter navigates to `/properties/{bbl}`, Esc clears. Focus stays in the input (`aria-activedescendant`).
- Done: Playwright screenshots of loading, results (with one exact and one fallback), empty, failed.

### 6.3 Property profile — `app/properties/[bbl]/page.tsx` (artboard *Web · property profile*)

```
<AppHeader container="profile" />
<PageContainer width="profile">
  <PropertyHeader … />
  {query.isError ? <RiskUnavailable onRetry={refetch}/> : <RiskScoreCard … />}
  <PanelGrid>
    <DataPanel title="Ownership"    source="ACRIS"     state={…} renderData={OwnershipBody} />
    <DataPanel title="Zoning"       source="PLUTO"     state={…} renderData={ZoningBody} />
    <DataPanel title="Sale history" source="ACRIS"     state={…} renderData={SalesBody} caveat={…} />
    <DataPanel title="Permits"      source="DOB"       state={…} renderData={PermitsBody} />
    <DataPanel title="Violations"   source="ECB · HPD" state={…} renderData={ViolationsBody} />
  </PanelGrid>
  <Meta>Five panels, four different truths. Every section is dated by its own source.</Meta>
</PageContainer>
```
- One query (`useProperty(bbl)` → `GET /api/properties/:bbl`); panels derive from it via `toPanelState`. Panel bodies (`OwnershipBody` etc.) live in `features/property/panels/` and only use `KeyValueList` / lists — no colours.
- Extension: make it a server component that streams; each `DataPanel` gets a `Suspense` boundary whose fallback is `{status:'loading'}`.
- Below `sm`, render panels in mobile density (collapsed rows), per §4.1.
- Done: screenshots of all four panel states, **and** a Playwright test that intercepts `/api/properties/*` with a 503 and asserts every panel shows "could not load" and `RiskUnavailable` is visible.

### 6.4 Printable report — `app/properties/[bbl]/report/page.tsx` *(not drawn on the canvas — compose, don't invent)*
- Same `PageContainer width="profile"`, no `AppHeader` in print.
- One section per panel: `SectionTitle` + `FreshnessBadge` + content. **Every claim line ends with "— {source}, as of {date}".** A claim without both does not render (type: `{ text, source, asOf }` all required).
- Failed sections print as "Not available — could not load {thing} at {timestamp}". Never omitted.
- `@media print`: white background, no shadows, panels `break-inside: avoid`, 12pt minimum body, links printed with URLs.

### 6.5 Watchlist — `app/watchlist/page.tsx` *(not drawn — compose)*
- `PageContainer width="search"`, `PageTitle` "Watchlist", list of `Card`s each with address (600), meta "BBL … · saved {date}", a `FreshnessBadge` for the profile's oldest source, and a `ButtonLink` to the profile.
- Empty: `Callout info` "No saved properties yet. Save one from any profile." Failed: `Callout alert` + retry. Loading: skeleton rows.

### 6.6 Sign in — `app/login/page.tsx` *(not drawn — compose)*
- Centered `Card` (max-width 420) with `TextField`s (labelled), `Button primary lg`, error as `Callout alert`. Tokens in memory + httpOnly refresh cookie; never `localStorage`. After login, redirect only to a same-origin path from an allow-listed `returnTo`.

### 6.7 Mobile (Track 3, Expo) — artboards *Mobile · search* and *Mobile · profile*
- Import `tokens` from `@nyc/design-tokens` (numbers, not CSS) into `StyleSheet.create`. Build `@nyc/ui-native` mirrors with **the same component names and props** (`DataPanel`, `MatchRow`, `RiskScoreCard`…) so the state types are shared.
- Search field sits **above the tab bar** (thumb reach), results scroll above it, offline `Callout success` in the list.
- Profile: risk pill under the title, collapsed panel rows, failed rows always open with retry.

---

## 7. Verification (the agent's definition of done)

1. `pnpm build` passes TypeScript strict, no `any`.
2. `pnpm lint` passes: no hex/px outside `design-tokens`, no `style=` in `apps/web`, jsx-a11y rules on.
3. Storybook has a story per component **per state**; Playwright visual snapshots of every story are committed.
4. Page-level Playwright tests: search (4 states), profile (4 panel states + API-down), report prints (PDF snapshot), watchlist (3 states), axe check on each.
5. **Screenshots attached to the PR** for every new state. Reading the diff is not verification — open the app, stop the API, look at the screen.

---

## 8. Build order and prompts for the agent

Run these in order; each step's "done" gates the next.

**Step 1 — tokens**
> Create `packages/design-tokens` with `src/tokens.ts` exactly as in DESIGN_SYSTEM.md §2.1 and a build script that emits `dist/tokens.css` (§2.2). Add a CI check that regenerating changes nothing. Done: `tokens.css` contains every token; importing it in `apps/web/app/layout.tsx` works.

**Step 2 — primitives**
> Build `@nyc/ui` primitives per §3 (Button, ButtonLink, IconButton, TextField, SearchField, Card, Pill, StatusDot, Skeleton, Callout, text helpers). CSS Modules using only `var(--…)`. Named exports, < 200 lines each, a story per variant. Done: Storybook screenshots of every variant; stylelint clean.

**Step 3 — domain components**
> Build §4 components. `DataPanel` must use the `PanelState<T>` discriminated union with an exhaustive switch; `RiskScoreCard` drivers is a non-empty tuple. Stories for every state, including mobile density. Done: screenshots of loading/loaded/stale(lagging)/stale(stale)/empty/failed panels side by side, and exact vs fallback match rows.

**Step 4 — search page** (§6.2) → **Step 5 — profile page** (§6.3) → **Step 6 — report** (§6.4) → **Step 7 — watchlist + auth** (§6.5–6.6).
> For each page: compose only from `@nyc/ui`; data via a feature hook; screenshots of every state; Playwright test with the upstream API stopped.

**Review prompt (different tool, fresh context):**
> Review this diff against DESIGN_SYSTEM.md. Don't ask "is it correct" — list what is **missing**: states without a story, panels that could render failed as empty, inputs without labels, raw colours, risk score without drivers, undated claims. Report file and line.

---

## 9. Agent rule file — `.cursor/rules/design-system.mdc`

```markdown
---
description: NYC Due Diligence design system — tokens, components, page composition
globs: packages/ui/**/*.{ts,tsx,css}, apps/web/**/*.{ts,tsx,css}
alwaysApply: false
---
## Source of truth
- Visual spec: DESIGN_SYSTEM.md. Tokens: packages/design-tokens/src/tokens.ts.
- Never invent a colour, size, radius, shadow or font size. Compose from tokens.

## Styling
- CSS Modules + var(--token) only. No hex, no px font sizes, no style={{}} in apps/web.
- Focus ring: 3px solid var(--color-brand-focus), offset 2px, on everything focusable.

## Components
- Pages compose @nyc/ui. New visual pattern = new @nyc/ui component + story per state.
- Named exports, < 200 lines, real <button>/<a href>, every input has a visible <label>.

## Data panels
- Use DataPanel with PanelState<T>. Never check data.length in a render to decide "empty".
- failed is never rendered like empty. Every panel shows its own as-of date.
- RiskScoreCard always gets drivers. The UI never computes risk or freshness.

## Done means
- Screenshots of every state, axe clean, and the page tested with the API stopped.

Follow the patterns in @packages/ui/src/domain/DataPanel/
```

---

## 10. Open decisions (need a human answer)

1. **Minimum text size.** The deck says "16px min text". The canvas uses 13–15px for supporting text on web (pills, meta, panel body) and 13px for mobile tab labels and pills. This guide keeps the canvas values for supporting text and 16px+ for body copy. If the 16px rule should be absolute, raise `caption`/`meta`/`small` tokens to 16 and re-check layouts.
2. **Dark mode** is not designed. Tokens are structured so a `[data-theme="dark"]` block can be added to `tokens.css` later; don't build it now.
3. **Report, watchlist, login** have no artboards yet. §6.4–6.6 compose them from existing parts; add artboards to the canvas if you want them reviewed visually first.
