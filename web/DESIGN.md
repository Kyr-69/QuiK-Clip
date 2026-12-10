# QuiK-Clip — Design System Contract (`v3.3`)

> Synthesis of **Raycast** (obsidian local power-tool energy + rare crimson signal), **Linear** (precision 1px hairline hierarchy, tabular telemetry, dense engineering clarity), and **Runway** (media-first cinema framing where real 9:16 clip footage leads and chrome recedes).

---

## 1. Visual Thesis & Atmosphere

QuiK-Clip is a **local-first, zero-cloud NLE clipping engine** (CLI, Local Studio UI, OBS Replay Buffer watcher, and 12-tool FastMCP server). The site reads like a **broadcast control room and desktop tool scaled to the web** — continuous dark obsidian, crisp hairline containers, tabular timecodes, and genuine 9:16 vertical clip monitors doing the talking.

- **Canvas continuity**: Single continuous dark mode (`#09080C`). Never alternate light/dark bands or muddy ambient washes.
- **Media first**: Real 9:16 vertical clip output and live studio surfaces carry visual weight; UI chrome stays quiet and structurally sharp.
- **One chromatic hierarchy**: Crimson (`#FF0033` / `#C40029`) owns REC state and primary actions; virality gold (`#F59E0B`), Twitch signal (`#9146FF` / `#B380FF`), and local-verified emerald (`#10B981`) appear strictly for semantic state.

---

## 2. Surface Ladder & Borders

| Role | Token | Value | Use |
| :--- | :--- | :--- | :--- |
| Canvas | `--color-bg-base` | `#09080C` | Page root, hero backdrop, deep monitor mat |
| Surface | `--color-bg-surface` | `#110F16` | Primary cards, terminal frames, studio panels |
| Raised | `--color-bg-raised` | `#17151F` | Nested controls, active tabs, monitor bezel, keycaps |
| Elevated / Hover | `--color-bg-elevated` (`--color-bg-hover`) | `#1F1C2A` | Interactive card/button hover, popovers |
| Frosted Chrome | `--color-bg-glass` | `rgba(17, 15, 22, 0.78)` | Scrolled sticky header, media HUD pills |
| Hairline Border | `--color-border-hairline` | `rgba(255, 255, 255, 0.08)` | Default 1px structural containment |
| Hover Border | `--color-border-hover` | `rgba(255, 255, 255, 0.14)` | Interactive hover border, monitor bezel rim |
| Strong Border | `--color-border-strong` | `rgba(255, 255, 255, 0.18)` | Focused controls, active button outline |
| Top Specular | `--color-border-specular` | `rgba(255, 255, 255, 0.10)` | `inset 0 1px 0` razor highlight on cards/bezel |

---

## 3. Semantic Text & Signal Contrast Matrix (WCAG 2.1 Verified)

Every text and interactive label token is mathematically verified `>= 4.5:1` (AA normal text) on **every** surface in the ladder (`#09080C` base, `#110F16` surface, `#16131D` legacy surface, `#17151F` raised, `#1F1C2A` elevated).

> **Hard ban**: `#767284` (previous `--color-text-muted`) is permanently retired — it failed WCAG AA across 64 live elements. Never drop below `#9F9AB2` for readable copy or metadata.

| Role | Token | Hex | on `#09080C` | on `#110F16` | on `#17151F` | on `#1F1C2A` | Compliance |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| Primary text | `--color-text-primary` | `#F5F4F8` | `18.24:1` | `17.38:1` | `16.48:1` | `15.25:1` | AAA everywhere |
| Secondary text | `--color-text-secondary` | `#C7C3D4` | `11.59:1` | `11.04:1` | `10.47:1` | `9.69:1` | AAA everywhere |
| Muted / tertiary text | `--color-text-muted` | `#9F9AB2` | `7.36:1` | `7.01:1` | `6.65:1` | `6.15:1` | AAA base/surface, AA+ raised/elevated (`6.76:1` on `#16131D`) |
| Crimson text label | `--color-accent-text` | `#FF4D6D` | `6.21:1` | `5.92:1` | `5.62:1` | `5.20:1` | AA everywhere |
| Crimson REC / signal | `--color-accent` | `#FF0033` | `5.04:1` | `4.80:1` | `4.56:1` | `4.21:1` | Icons, REC dot, accents (use `--color-accent-text` for small text on `#1F1C2A`) |
| Virality gold | `--color-gold` | `#F59E0B` | `9.30:1` | `8.86:1` | `8.40:1` | `7.77:1` | AAA everywhere |
| Twitch text label | `--color-stream-text` | `#B380FF` | `7.08:1` | `6.75:1` | `6.40:1` | `5.92:1` | AA+ everywhere |
| Twitch brand signal | `--color-stream` | `#9146FF` | `4.30:1` | `4.10:1` | `3.89:1` | `3.60:1` | Graphical icons/borders (`>= 3:1` UI); never small body text |
| Verified emerald | `--color-verified` | `#10B981` | `7.87:1` | `7.50:1` | `7.12:1` | `6.58:1` | AAA base/surface/raised, AA+ elevated |
| Verified emerald text | `--color-verified-text` | `#34D399` | `10.39:1` | `9.90:1` | `9.39:1` | `8.68:1` | AAA everywhere |

### Filled Primary CTA Contrast (Verified)

| Button State | Background Token | Hex | Foreground (`#F5F4F8`) | Ratio |
| :--- | :--- | :--- | :--- | :---: |
| Default | `--color-accent-btn` | `#C40029` | `#F5F4F8` | `5.68:1` (AA) |
| Hover | `--color-accent-btn-hover` | `#D1002B` | `#F5F4F8` | `5.12:1` (AA) |
| Active / Press | `--color-accent-btn-active` | `#A80023` | `#F5F4F8` | `7.13:1` (AAA) |

Never set `#F5F4F8` text directly on `#FF0033` (`3.62:1` — fails AA normal text).

---

## 4. Typography Scale

Three purposeful faces loaded with exact weights — zero synthesized weights:

- **Display**: `--font-display` (`Bricolage Grotesque`, weights `500`, `600`, `700`) — hero headline, section headings, monitor titles.
- **Body & UI**: `--font-sans` (`Plus Jakarta Sans`, weights `400`, `500`, `600`) — body prose, buttons, navigation, labels.
- **Technical / Telemetry**: `--font-mono` (`JetBrains Mono`, weights `400`, `500`) — CLI commands, FastMCP tool names, timecodes, bitrate/fps telemetry, keycaps.

| Role | Family | Size | Weight | Line-height | Tracking | Notes |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- |
| Hero H1 | Display | `clamp(2.5rem, 5vw, 4rem)` | `700` | `1.04` | `-0.03em` | `text-wrap: balance`, single weight/color |
| Section H2 | Display | `clamp(1.75rem, 3vw, 2.5rem)` | `600` | `1.12` | `-0.025em` | Left-aligned, clear hierarchy |
| Card / Subhead H3 | Display | `1.125rem`–`1.25rem` | `600` | `1.25` | `-0.015em` | Concise noun phrase |
| Lead copy | Sans | `1.0625rem`–`1.125rem` | `400` | `1.55` | `0` | Max `60ch`, `--color-text-secondary` |
| Body copy | Sans | `0.9375rem`–`1rem` | `400` | `1.6` | `0` | `text-wrap: pretty`, max `68ch` |
| UI label / Button | Sans | `0.875rem` | `500`–`600` | `1.25` | `0` | Sentence case, untracked |
| Metadata / Caption | Sans | `0.8125rem` | `400`–`500` | `1.4` | `0` | `--color-text-muted` (`#9F9AB2`), floor `12px` |
| Code / Timecode / Stat | Mono | `0.8125rem`–`0.875rem` | `400`–`500` | `1.5` | `0` | `.tabular` (`tabular-nums`) on changing numbers |

---

## 5. Spacing, Radius & Layout Rhythm

- **Grid & container**: `max-w-6xl` (`1152px`) centered with equal inline gutters (`px-6`). Gutters grow at `1920px`; measure stays fixed.
- **Section rhythm**: Generous `py-20 lg:py-28` (`80px`–`112px`) vertical separation; group by space first, hairline containers second, separator lines last.
- **Radius ladder**:
  - `6px` (`rounded-md`) — keycaps, inline tags, nav links
  - `8px` (`rounded-lg`) — buttons, inputs, code lines
  - `12px` (`rounded-xl`) — standard cards, panels, terminals
  - `16px` (`rounded-2xl`) — hero NLE studio monitor bezel, major showcase frames
  - `9999px` (`rounded-full`) — status indicators only (REC dot)
- **Overflow & shrink guards**:
  - `overflow-x: clip` on `html` and `body` (never `overflow-x: hidden`, never `100vw`).
  - `scroll-padding-block-start: 4.5rem` on `html` so anchor jumps clear the `56px` sticky header.
  - `minmax(0, 1fr)` on all image/text grid tracks; `min-width: 0` on text flex children; `flex-shrink: 0` on icons.

---

## 6. Motion & Micro-Interaction Contract (Emil-Style)

Sub-300ms, GPU-composited (`transform`, `opacity`, `color`, `background-color`, `border-color` only). **Never `transition: all`**, **never `ease-in`**, **never animate `width`/`height`/`top`/`left`**.

| Token | Value | Purpose |
| :--- | :--- | :--- |
| `--ease-out-quart` | `cubic-bezier(0.25, 1, 0.5, 1)` | Default responsive UI hover/reveal |
| `--ease-out-expo` | `cubic-bezier(0.16, 1, 0.3, 1)` | Decisive panel & monitor transitions |
| `--ease-out-ui` | `cubic-bezier(0.23, 1, 0.32, 1)` | Press feedback, small popovers, tabs |
| `--ease-in-out` | `cubic-bezier(0.77, 0, 0.175, 1)` | On-screen layout shifts & tab indicators |
| `--ease-drawer` | `cubic-bezier(0.32, 0.72, 0, 1)` | Mobile nav drawer / sheets |
| `--duration-press` | `120ms` | `:active` scale press (`scale(0.975)`) |
| `--duration-fast` | `160ms` | Color, border, button hover, tooltips |
| `--duration-base` | `220ms` | Cards, tab crossfades, dropdowns |
| `--duration-panel` | `260ms` | Dialogs, mobile menu, view switches |

- **No `scale(0)` entrances**: Enter from `scale(0.96)` + `opacity: 0`.
- **Instant focus**: `:focus-visible` appears with `transition: none` (`2px solid #F5F4F8`, `2px` offset).
- **Reduced motion**: Full `@media (prefers-reduced-motion: reduce)` collapses all animations/transitions to `0.01ms` and freezes `.rec-dot`.

---

## 7. Anti-Slop Rules (Strictly Enforced)

1. **Retire all 8 stacked React Bits effects**: No `ClickSpark`, `SoftAurora` WebGL canvas, `SplashCursor`, `DecryptedText`, `BlurText`, `ShinyText`, `Particles`, or `GlitchText`. Restrained CSS + purposeful `motion/react` layout/tab transitions only.
2. **No hero bloom mud**: `.hero-horizon-bloom` (orange/crimson horizontal radial haze) is deleted permanently — subtitles and lead copy sit on clean obsidian `#09080C`.
3. **Zero nested cards**: Never place a bordered card inside another bordered card; use surface contrast or spacing instead.
4. **No tracked uppercase eyebrow slop**: Section labels use sentence case, `Plus Jakarta Sans` or `JetBrains Mono` (only for technical tags like `v3.3.0` / `MCP`), zero wide tracking.
5. **No decorative dots or middle-dot strings**: `.rec-dot` is strictly reserved for the live 9:16 NLE monitor bezel; never use pulsing dots on badges or marketing headers, and never join metadata with `·`.
6. **One primary filled button per viewport**: Secondary actions stay obsidian hairline (`.btn-secondary`).
7. **Zero invented proof**: Every metric, tool count (`12` FastMCP tools), codec, and workflow step must match real QuiK-Clip v3.3.0 capabilities.
8. **Zero emojis as icons**: Use crisp `lucide-react` strokes (`strokeWidth={1.5}`–`1.75`) or real brand SVGs.
