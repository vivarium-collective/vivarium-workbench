# Mobile navigation simplification — design

**Date:** 2026-12-30 · **Branch:** `feat/mobile-nav-simplify`

## Intent / why

On a phone (`<=640px`) the desktop IA — **Perspectives** (full-window pages + user-created
layouts), **Views** (dockable panels, *plus* a duplicate view-launcher for each of the six
workspace surfaces), **Center tabs**, and **dock/split/pop-out** geometry — is ported wholesale.
None of it can tile on a phone (every panel is already a full-screen sheet), so the four
concepts buy nothing and cost a lot: the six surfaces each appear in **three** places, the
hamburger drawer is a long double-grouped list with ＋/✕/customize controls, and the bottom
panel bar duplicates the views as sheets. Two parallel navigation systems, heavy overlap,
confusing.

## Goal

One simple mobile navigation model. **Erase the perspective / view / center-tab / dock
distinction below 640px.** On a phone there are only *places*, each full-screen.

- **Bottom tab bar = primary nav.** A curated, context-aware set of the top destinations
  (drawn from both perspectives and views), ≤4 inline + **More**. Active destination highlighted.
  Tapping a destination shows it full-screen; tapping an open view-sheet toggles back to its page.
- **Hamburger drawer = overflow + switching.** Workspace name/switch · Search · **one flat,
  de-duplicated list of every destination** · investigations. **More** on the bar opens this
  drawer — a single overflow surface, not two.
- **De-duplicate:** each of the six surfaces appears **once** (suppress the `.viv-rail-view-ex`
  duplicates on mobile).
- **Drop on mobile only:** PERSPECTIVES/VIEWS group headings, ＋ new / ✕ delete perspective,
  rail-customize, dock/split/pop-out affordances, the separate "More" overflow sheet.

## Non-goals / anti-goals

- Desktop (≥640px) behavior is **untouched**. These static files stay inert above the breakpoint.
- **Not** a full authoring-on-mobile pass. Primary mobile use = **review + light actions**
  (browse studies, read reports/composites/runs; Chat, trigger/rerun, flip verdicts). Light
  actions already live inside the full-screen content surfaces (Chat is a bar destination when
  live); we only verify the mobile CSS doesn't bury them.
- No backend change. Static files auto-ship to the published read-only bundle (publish copies
  all of `static/`); the read-only snapshot has no Chat/Code → context relevance hides them.

## Approaches considered

1. **Bottom tab bar + drawer overflow (chosen).** Reuses the existing two mobile files; biggest
   simplification with the least new surface; matches native-app mental model.
2. *Perspectives in drawer, views as in-page sections.* Rejected: still teaches two concepts;
   in-page section control is new chrome to build and style.
3. *One flat drawer, no bottom bar.* Rejected: loses one-tap access to the few things a reviewer
   actually switches between; everything becomes a two-tap drawer trip.

## The build (how)

Source of truth stays `rail-tabs.js` `TABS` (6 pages + Catalog + Search; 7 dock views) and
`perspective-views.js`. The mobile destination manifest derives from `TABS`.

- **NEW `static/mobile-destinations.js`** — pure, `require()`-able. Builds the ordered
  destination manifest from `VivRailTabs.TABS` (each `{id,label,kind:'page'|'view'}`), a priority
  order (default inline: **Studies · Graph · Catalog · Chat**), and context-relevance predicates
  (`graph` only when an investigation is open; `chat`/`code` live-only; `study` only when a study
  is open; de-dup so each surface appears once). Exposes `relevantDestinations(ctx)`,
  `barModel(list, activeId, cap)`, `activeId(ctx)`. `ctx = {live, currentPage, studyOpen,
  investigationOpen, openViewKey}`.
- **`static/mobile-panels.js`** — controller: builds the bar from `relevantDestinations` +
  `barModel`; drops the "Content" button and the separate More-list; **More opens the drawer**
  (via `VivMobileNav.open()`). Activating a destination: `page` → `window._switchPage(id)` and
  close any open view-sheet; `view` → open-only that dock panel (keep `StudyPanel.hideSoft`
  study-pin). Active detection from `ctx`. Keeps the `viv:panel-layout` / rail-mutation refresh
  machinery and the pure test seams.
- **`static/mobile-nav.js`** — expose `VivMobileNav.open()/close()/toggle()` for the bar's More;
  behavior otherwise unchanged.
- **`static/responsive.css`** — flat-drawer rules at the breakpoint: hide group-heading labels,
  ＋/✕, rail-customize trigger, and `.viv-rail-view-ex` duplicates; remove the dead More-list
  styling. Bottom-bar styling unchanged (now carries page+view items).

### Tests (`tests/js`, plain node, source-contract/pure-fn)

- NEW `test_mobile_destinations.js`: manifest de-dup (each surface once), priority ordering,
  context relevance (graph/chat/code/study cases incl. read-only snapshot → no chat/code),
  `barModel` inline/More split, `activeId`.
- Update `test_mobile_panels_{discovery,overflow,study_pin}.js` to the generalized page+view
  behavior; keep study-pin semantics.

## Left to the builder

Exact icon sourcing for page-kind bar items (clone from the rail launcher, as `views-rail.js`
does) and the precise priority/relevance table, refined against the real rail at QA.
