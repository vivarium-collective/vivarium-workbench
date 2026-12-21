import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ReactFlow, Background, Controls, ReactFlowProvider, SelectionMode,
  useNodesState, useEdgesState, getNodesBounds, getViewportForBounds,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { toPng, toSvg, getFontEmbedCSS } from 'html-to-image';

// ProcessNode and StoreNode are default exports from the loom node modules
import ProcessNode from './nodes/ProcessNode';
import StoreNode from './nodes/StoreNode';
import FloatingStoreEdge from './edges/FloatingStoreEdge';
import LightWireEdge from './edges/LightWireEdge';
import PlaceEdge from './edges/PlaceEdge';
import BoundaryLabels from './edges/BoundaryLabels';
import { useLayoutMode } from './hooks/useLayoutMode';
import { useFocus } from './hooks/useFocus';
import { getMode } from './layouts/registry';
import { egoLayout } from './layouts/egoLayout';
import { pickDrawnEdges } from './layouts/pickDrawnEdges';
import { tierForZoom } from './layouts/processColumn';
import type { ZoomTierId } from './layouts/types';
import type { ProcessNodeData } from './types';
import { readersAndWriters, hubStoreIds } from './storeFacts';
import {
  loadLayout, saveLayout, clearLayout,
  applySavedPositions, positionsFromNodes, debounce,
} from './layoutStore';
import { stateToReactFlow, defaultCollapsedIds, defaultHiddenIds, initialEmitSet } from './convert';
import { placeNewNodesNoOverlap } from './layouts/incremental';
import {
  collapseRedundantProcesses, collapseRedundantStores, processesToHyperedges, relaxHyperedgePositions,
} from './collapseRedundant';
import { chooseInitialView } from './layoutPolicy';
import { prefetchInner, setInnerCompositeOverrides } from './nodes/InnerCompositePreview';
import { isHiddenByAncestor, retargetEdgesToVisible, hiddenNodeIds } from './panels/filterHidden';
import ViewsMenu from './panels/ViewsMenu';
import LayoutMenu from './panels/LayoutMenu';
import DetailMenu from './panels/DetailMenu';
import { getDefaultView, decodeView, fetchView, normalizeView, shareableUrl, type View } from './viewStore';
import { isPlaybackStep } from './topoPlayback';
import { DockContainer, type DockPanelSpec } from './panels/DockContainer';
import { ProcessPanel } from './panels/ProcessPanel';
import { NodesPanel } from './panels/NodesPanel';
import { InspectorPanel } from './panels/InspectorPanel';
import { ConfigPanel } from './panels/ConfigPanel';
import { ExploreRunBar } from './panels/ExploreRunBar';
import { CompositeInfo } from './panels/CompositeInfo';
import { TopoTransport } from './panels/TopoTransport';
import { OutputsPanel } from './panels/OutputsPanel';
import { ViewTabs, type MainTab, type ViewTabSpec } from './panels/ViewTabs';
import { WiringAuditPanel } from './panels/WiringAuditPanel';
import { JsonSpecPanel } from './panels/JsonSpecPanel';
import { EmitContext } from './EmitContext';
import {
  postReady, postInspect, postEmitChanged, postAutoHeight, postCollapseCard, onCompositeLoad, decodeUrlComposite,
  resolveComposite, fetchInnerComposite, parseUrlOverrides, apiRoot, postOpenSource,
} from './api';
import type { ExploreInspectMsg, ParameterDecl } from './api';
import { resolveCompositeSrc } from './staticSource';

// Layout runs go through the mode registry (see hooks/useLayoutMode): a mode's
// run() returns { nodes, bands? }, so call sites destructure `nodes`.
//
// PERSISTENT PLACEMENT: the layout is ALWAYS computed at the largest (`full`)
// tier's card footprint, regardless of the live zoom tier. Bigger cards → there
// is always room, so smaller tiers render smaller cards in the SAME positions.
// Node POSITIONS therefore never depend on `tier` (the layout effect no longer
// lists `tier` as a dep, and does not clear the saved layout on a tier change),
// so zooming reveals card content but does NOT move nodes.
const LAYOUT_TIER: ZoomTierId = 'full';

// Wait for an image export to be SAFE to capture. Turning off
// onlyRenderVisibleElements (setExporting) re-mounts every node, and each
// KatexBlock then typesets its governing equation and measures a fit-to-width
// scale that only settles once the KaTeX web fonts have loaded — its correct
// re-measure fires on `document.fonts.ready` and a 400ms backstop (see
// Katex.tsx). A bare 250ms sleep raced that: on a not-yet-settled graph the
// capture caught a stale fit and typeset equations came out as an empty box
// (only the font-independent fraction rule survived) in the figure. So: let the
// nodes mount, await the fonts, then wait past the 400ms backstop so the final
// scale has been applied before html-to-image reads the DOM.
async function awaitExportSettle(): Promise<void> {
  await new Promise((r) => setTimeout(r, 80));          // freshly-mounted nodes lay out
  try { await (document as any).fonts?.ready; } catch { /* no CSS Font Loading API */ }
  await new Promise((r) => setTimeout(r, 450));         // exceed KatexBlock's 400ms re-measure
}
// Per-feature Detail overrides (the Detail menu). Each feature is 'auto' (follow
// the zoom-driven tier) or forced; ports has a 3rd state for showing types. They
// layer on top of the tier-derived `show` inside the nodes.
export type PortsDetail = 'auto' | 'none' | 'plain' | 'types';
export type StoresDetail = 'auto' | 'name' | 'value' | 'type';
export type TriDetail = 'auto' | 'on' | 'off';
export type ContractDetail = 'auto' | 'on' | 'off' | 'full' | 'math';
export type DetailOverrides = {
  ports: PortsDetail; stores: StoresDetail; config: TriDetail; contract: ContractDetail;
  // The symbol legend under a process's equations ("μ — growth rate"). 'auto'
  // shows it with the contract; 'off' drops it (dense print panels where the
  // legend is redundant / too small). Driven by ?symbols=off.
  symbols: TriDetail;
  // A per-node illustrative figure (data-URI / inline SVG on the spec's `_figure`).
  // 'auto' = show when a node carries one; 'on'/'off' force it.
  figures: TriDetail;
  // The process's registry address ("local:Chemotaxis"). Useful interactively but
  // clutter in a print figure — 'auto' shows it (from the types tier up); 'off'
  // hides it. Driven by `?address=off` / render-loom --hide-address.
  address: TriDetail;
};
export const DETAIL_AUTO: DetailOverrides = { ports: 'auto', stores: 'auto', config: 'auto', contract: 'auto', symbols: 'auto', figures: 'auto', address: 'auto' };
const NODE_TYPES = { process: ProcessNode, store: StoreNode };
// `light` is the cheap default wire (straight, no floating anchors / labels);
// `floating` is the rich labelled edge, used only for FOCUSED wires. Non-wire
// place edges keep React Flow's default renderer.
const EDGE_TYPES = { floating: FloatingStoreEdge, light: LightWireEdge, place: PlaceEdge };

/** Bounding rect of laid-out nodes, using known node sizes (process 140×60,
 *  store 80×80) so we can frame the graph without waiting for DOM measurement. */
type TabId = 'setup' | 'outputs' | 'wiring' | 'document';

type TrajectoryRow = { step: number; time?: number; state: Record<string, unknown> };

export default function App() {
  const [state, setState] = useState<any | null>(decodeUrlComposite());
  // A composite-state build/resolve failure (HTTP 4xx/5xx, or a { error } body)
  // is held here and rendered as a clean error panel — NOT setState'd, which
  // would draw the error dict as an "error"/string store node in the canvas.
  const [loadError, setLoadError] = useState<string | null>(null);
  // Bumped by the error panel's Retry to re-trigger the composite-state fetch.
  const [retryTick, setRetryTick] = useState(0);
  const [selection, setSelection] = useState<Omit<ExploreInspectMsg, 'type'> | null>(null);
  // Bumped on every plain node click so the Inspector dock panel un-collapses
  // (a locked process must have a visible detail panel). See DockContainer's
  // expandRequest.
  const [inspectorReveal, setInspectorReveal] = useState(0);
  // Collapsed group-node ids — children of these nodes are filtered out of the graph.
  const [collapsed, setCollapsed] = useState<Set<string>>(
    () => defaultCollapsedIds(decodeUrlComposite()),
  );
  // Explicitly hidden node ids (via the sidebar Processes/Nodes toggles). Seeded
  // with the noisy bookkeeping processes (unique_update*/allocator_*/*listener*)
  // so the default view is clean; re-show any via the Processes sidebar.
  const [hidden, setHidden] = useState<Set<string>>(
    () => {
      // ?only=processes → a process-contract view: hide every store so only the
      // process card(s) remain (Fig 4b / Fig 7). Headless render + interactive.
      let onlyProc = false;
      try { onlyProc = new URLSearchParams(window.location.search).get('only') === 'processes'; } catch { /* no-op */ }
      return defaultHiddenIds(decodeUrlComposite(), onlyProc);
    },
  );
  // Mirror `hidden` in a ref so the (async) layout effect can read the LATEST
  // hidden set without taking it as a dependency — which would force an ELK
  // relayout on every toggle. Needed so rebuilt edges stay hidden-correct: the
  // layout effect's setEdges otherwise clobbers the [hidden] effect's flags
  // (race when applying a view that sets collapsed + hidden together → wires to
  // removed processes kept rendering).
  const hiddenRef = useRef(hidden);
  hiddenRef.current = hidden;
  // Guards the once-per-composite startup-view apply (declared here, up top, so
  // the postMessage composite-load handler can RESET it — a re-open of the same
  // composite must re-apply its saved default view, not keep the reset defaults).
  const startupViewRef = useRef<string | null>(null);
  // Explicit-emit store paths (joined by '/'). Descendants inherit emission.
  // Seeded from the composite's declared emit-all paths when it declares an
  // emitter step, else every top-level store (see `initialEmitSet`).
  const [emitSet, setEmitSet] = useState<Set<string>>(
    () => initialEmitSet(decodeUrlComposite()),
  );
  // Which layout mode arranges the graph, and the dispatcher that runs it.
  // Adding a mode to layouts/registry makes it selectable from the toolbar
  // with no change here.
  // Stripped embed mode defaults to the compact 'hierarchy' (relationship)
  // packing rather than the wide 'flow-down' tree, which fits a report iframe's
  // aspect ratio far better (the tree renders as an unreadable wide strip).
  const layoutMode = useLayoutMode((() => {
    try {
      return new URLSearchParams(window.location.search).get('embed') === '1'
        ? 'hierarchy' : undefined;
    } catch { return undefined; }
  })());
  // Collapse view: 'none' (both), 'stores' (process-only graph), 'processes'
  // (stores + processes shrunk to hyperedge junctions).
  // Which processes are "active" (hovered / selected / pinned). Modes that
  // implement `edgeVisibility` use this to cull wires; modes that don't
  // (hierarchy) ignore it entirely and keep drawing every edge.
  const focus = useFocus();
  // Whether the ACTIVE mode reveals edges in response to FOCUS (hover /
  // selection / pins). `layoutMode.mode` is a module-level singleton from the
  // registry, so this is stable between renders that don't switch modes.
  // Process-column mode is focus-driven; hierarchy mode culls hub wires
  // STRUCTURALLY via a toggle (its `edgeVisibility` is defined but ignores
  // focus), so its focus is inert — hover tracking, the focus hint, and pin
  // pruning stay gated off, exactly as before hierarchy gained hub-hiding.
  // `culls` (focus-culling: start with wires hidden, hover/click/pin to reveal)
  // is defined AFTER `raw` below — it now also depends on the wire-edge count so
  // small composites never cull (every mode shows all wires; `○` matches flow).
  // Hub-store wires (bulk/listeners/…) are always hidden in the overview — the
  // former "Show hub wires" toggle was removed as noise. Kept as a const so the
  // drawn-edge seam (drawFocus / culls) still reads it; focusing a process still
  // reveals its hub wires on demand.
  const showHubWires = false;
  // Initial tab honours ?tab=<id> (used by the workbench to embed a single
  // view — e.g. the Visualizations/Results panel inside the card's Outputs).
  // The surface has no tab chrome anymore — the bigraph is always shown, so `tab`
  // is pinned to 'wiring'. Kept as state only because a few internal effects still
  // reference it (fit-on-mount, topology arm). The old ?tab=/?tabs= deep-link
  // plumbing is gone with the tabs.
  const [tab, setTab] = useState<TabId>('wiring');
  // Chromeless embed mode (?chrome=off): the workbench ProcessCard already
  // provides Configure/Run/Outputs, so when embedded we hide the loom's own
  // breadcrumb + tab strip and show only the Explore (wiring) graph.
  const chromeless = (() => {
    try {
      const p = new URLSearchParams(window.location.search);
      return p.get('chrome') === 'off' || p.get('embed') === '1';  // embed implies chromeless
    } catch { return false; }
  })();
  // Embedded FULL surface (in a workbench card): show the whole stacked surface
  // but hide the loom's own breadcrumb — the card header already names the
  // composite (avoids a double header). `?header=off`.
  const hideHeader = (() => {
    try { return new URLSearchParams(window.location.search).get('header') === 'off'; } catch { return false; }
  })();
  // Stripped embed mode (?embed=1): a simple, read-only bigraph surface for
  // inlining in reports — implies chromeless PLUS hiding the side dock rail
  // (Processes/Inspector/Nodes) and the top-right layout/export toolbar, leaving
  // just the wiring canvas + zoom controls + the hover hint.
  const embed = (() => {
    try { return new URLSearchParams(window.location.search).get('embed') === '1'; } catch { return false; }
  })();
  // Full-window viewer mode (?view=full): the loom OWNS the whole surface — a top
  // bar (identity + Share/JSON/Wiring/Code + Run) plus a top tab strip (Graph ·
  // Outputs · Wiring · JSON), each tab filling the window. The workbench card
  // becomes a thin full-height mount (no duplicate header, no collapse-bar, no
  // bottom-stacked run/outputs). Gated so the legacy card/chromeless embeds are
  // untouched until the workbench opts in.
  const fullViewer = (() => {
    try { return new URLSearchParams(window.location.search).get('view') === 'full'; } catch { return false; }
  })();
  // Which VIEW of the composite the full-viewer shows. Orthogonal to the drill-in
  // openTabs (which COMPOSITE). Honours ?tab=<id> for deep links.
  const [mainTab, setMainTab] = useState<MainTab>(() => {
    try {
      const t = new URLSearchParams(window.location.search).get('tab');
      if (t === 'outputs' || t === 'wiring' || t === 'json' || t === 'graph') return t;
    } catch { /* default below */ }
    return 'graph';
  });
  const [compositeId, setCompositeId] = useState<string | null>(() => {
    // Bootstrap from URL query if present (for popups deep-linked with ?id=)
    const p = new URLSearchParams(window.location.search);
    return p.get('id');
  });
  // Static / view-only mode (?static=1): no dashboard server is available (e.g.
  // GitHub Pages), so show ONLY the View tab and load the composite state from a
  // committed JSON snapshot (?stateUrl=) instead of the /api/* endpoints.
  const STATIC = useMemo(
    () => new URLSearchParams(window.location.search).get('static') === '1',
    [],
  );
  // Read-only render mode: the headless figure renderer sets ?nopersist=1 so it
  // NEVER writes node positions back to the workspace. Without this, opening a
  // composite to render it re-ran auto-layout and persisted THOSE positions,
  // silently overwriting the user's hand-arranged default layout.
  const NO_PERSIST = useMemo(
    () => new URLSearchParams(window.location.search).get('nopersist') === '1',
    [],
  );
  // ?cardw=N widens process cards (App.css --proc-card-w) so a text-heavy
  // single-card figure (e.g. Fig 3b/6b contract cards) wraps less and reads
  // wider + shorter. Applied once from the URL to the document root.
  useEffect(() => {
    const w = new URLSearchParams(window.location.search).get('cardw');
    if (w && /^\d+$/.test(w)) {
      document.documentElement.style.setProperty('--proc-card-w', `${w}px`);
    }
  }, []);
  // Transparent export: with ?bg=transparent (or ?transparent=1), SVG/PNG export
  // omits the white backdrop so a figure composited onto a colored panel lets the
  // panel background show through. Default stays white.
  const exportBg = useMemo(() => {
    try {
      const p = new URLSearchParams(window.location.search);
      return (p.get('bg') === 'transparent' || p.get('transparent') === '1')
        ? undefined : '#ffffff';
    } catch { return '#ffffff'; }
  }, []);
  const [runContext, setRunContext] = useState<string>('');
  // Display metadata for the top bar — composite name + the library it's from.
  const [name, setName] = useState<string | null>(null);
  const [description, setDescription] = useState<string | null>(null);
  const [library, setLibrary] = useState<string | null>(null);
  // Composite-Process drill-down. `drillHops` is the accumulated list of node
  // paths (one per level) into successive inner composites; `drillCrumbs` the
  // matching human labels for the breadcrumb. `rootIdRef`/`rootNameRef` hold the
  // TOP composite's id + name (drilling repoints `compositeId`/`name` at the
  // inner view, but every /api/composite-inner-state call keys off the root).
  const [drillHops, setDrillHops] = useState<string[][]>([]);
  const [drillCrumbs, setDrillCrumbs] = useState<string[]>([]);
  const rootIdRef = useRef<string | null>(null);
  const rootNameRef = useRef<string | null>(null);
  // Persistent drill TABS: double-clicking a Composite Process opens it as a
  // tab that stays until closed (× ), even after switching back to the root
  // ("Super-sim"). Replaces the breadcrumb. `activeTabKey` '' = the root.
  type DrillTab = { key: string; name: string; hops: string[][] };
  const [openTabs, setOpenTabs] = useState<DrillTab[]>([]);
  const [activeTabKey, setActiveTabKey] = useState<string>('');
  // Composite parameters + current overrides (for the Configure tab).
  const [parameters, setParameters] = useState<Record<string, ParameterDecl>>({});
  // ?overrides=<json>: a study deep-links its composite with the study's real
  // config (conditions.baseline.params) as overrides. Parse once so the Configure
  // panel shows the STUDY config (not the composite's bare defaults) and the live
  // resolve builds the composite WITH it. Absent/invalid → {}.
  const urlOverrides = useMemo<Record<string, unknown>>(
    () => parseUrlOverrides(window.location.search), []);
  const [overrides, setOverrides] = useState<Record<string, unknown>>(urlOverrides);
  // From the composite_generator decorator's `default_n_steps=` argument.
  // SetupRunPanel seeds its steps input from this when a new composite loads.
  const [defaultSteps, setDefaultSteps] = useState<number | undefined>(undefined);
  // Run output, lifted up so Results / Visualizations tabs can read it.
  const [trajectory, setTrajectory] = useState<TrajectoryRow[] | null>(null);
  const [vizHtml, setVizHtml] = useState<Record<string, { html: string }> | null>(null);
  // Visualizations the composite declares up front (resolve payload) — the
  // Outputs → Visualizations tab shows these as expected cards before render.
  const [declaredViz, setDeclaredViz] =
    useState<Array<{ name?: string; config?: { title?: string } | null }> | null>(null);
  // Latest run id + downloadable flag, lifted from SetupRunPanel via onRunState.
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [downloadable, setDownloadable] = useState(false);
  // The most recent run's status + failure detail, lifted from the run bar via
  // onRunState, so the Results tab labels itself from the AUTHORITATIVE status
  // ("Running…"/"Run complete"/"Run failed") rather than a proxy that can read
  // "complete" mid-run.
  const [runStatus, setRunStatus] = useState<string | null>(null);
  const [runFailed, setRunFailed] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);
  // The docked Outputs panel starts collapsed (just its tab strip) so the empty
  // dock doesn't eat vertical space before a run; it auto-expands on completion.
  const [outputsOpen, setOutputsOpen] = useState(false);
  useEffect(() => {
    if (trajectory !== null || vizHtml !== null) setOutputsOpen(true);
  }, [trajectory, vizHtml]);
  // Height of the open Outputs dock. Draggable via the surface's bottom bar (card
  // embed): drag to make the output window taller, double-click to fully collapse
  // the whole loom back to the card's pre-mount strip.
  const [outputsHeight, setOutputsHeight] = useState(300);

  // Draggable + snap-collapsible GRAPH height. The grip sits between the graph
  // and the run bar and behaves like a normal splitter: drag it DOWN to grow the
  // graph (the viewer) continuously — the run + outputs strip below just slides
  // down with it — and drag UP to shrink the graph, which at/near zero SNAPS it
  // closed into the collapsed view (graph gone, the run + outputs strip persists
  // unchanged). Double-click the grip to reopen a collapsed graph.
  // graphHeight=null means "fill" (flex:1, the default full-graph state).
  const GRAPH_SNAP_PX = 56;
  // In the card embed (?header=off) the surface is content-height (it grows the
  // embedding iframe downward), so the graph needs a CONCRETE default height
  // rather than flex:1 "fill" — there is no fixed frame to fill. Standalone /
  // popout / full-window uses keep flex-fill (graphHeight=null).
  const DEFAULT_CARD_GRAPH_PX = 440;
  // A single CLICK on the grip pops the graph wide open (vs. drag for fine control).
  const WIDE_CARD_GRAPH_PX = 720;
  const CLICK_SLOP_PX = 4;   // pointer travel under this = a click, not a drag
  const [graphHeight, setGraphHeight] = useState<number | null>(hideHeader ? DEFAULT_CARD_GRAPH_PX : null);
  // `?graph=open` forces the graph visible even in the card embed — the card's
  // "fill the pane" / pop-out pass it so a full view lands on the graph directly,
  // without the extra grip-click.
  const graphOpenParam = (() => {
    try { return new URLSearchParams(window.location.search).get('graph') === 'open'; } catch { return false; }
  })();
  // Card embed: mount with the graph COLLAPSED so the compact run + outputs strip
  // leads (the loom owns run/outputs; the graph is one grip-click away) — UNLESS
  // ?graph=open is set. Standalone / popout open with the graph visible anyway.
  const [graphCollapsed, setGraphCollapsed] = useState(hideHeader && !graphOpenParam);
  const surfaceRootRef = useRef<HTMLDivElement | null>(null);
  const graphRowRef = useRef<HTMLDivElement | null>(null);
  const graphDragRef = useRef<{ startY: number; startH: number; moved: boolean } | null>(null);
  const onGraphGripDown = useCallback((e: React.PointerEvent) => {
    const startH = graphCollapsed ? 0 : (graphRowRef.current?.offsetHeight ?? 0);
    graphDragRef.current = { startY: e.clientY, startH, moved: false };
    try { (e.currentTarget as HTMLElement).setPointerCapture?.(e.pointerId); } catch { /* no active pointer */ }
    e.preventDefault();
  }, [graphCollapsed]);
  const onGraphGripMove = useCallback((e: React.PointerEvent) => {
    const d = graphDragRef.current;
    if (!d) return;
    const dy = e.clientY - d.startY;           // drag down → dy>0 → taller graph
    if (!d.moved && Math.abs(dy) < CLICK_SLOP_PX) return;  // still a click, not a drag
    d.moved = true;
    const h = d.startH + dy;
    if (h < GRAPH_SNAP_PX) {
      setGraphCollapsed(true);
    } else {
      setGraphCollapsed(false);
      // Fill-mode (standalone): cap to the viewport. Card embed: the iframe grows
      // to fit, so window.innerHeight is our OWN height — capping to it would fight
      // the growth. Use a generous absolute cap there instead.
      const cap = hideHeader ? 2400 : window.innerHeight * 0.9;
      setGraphHeight(Math.min(cap, h));
    }
  }, [hideHeader]);
  const onGraphGripUp = useCallback((e: React.PointerEvent) => {
    const d = graphDragRef.current;
    graphDragRef.current = null;
    try { (e.currentTarget as HTMLElement).releasePointerCapture?.(e.pointerId); } catch { /* no active pointer */ }
    // A click (no meaningful drag) toggles: collapsed → pop WIDE open, open → collapse.
    // Dragging is left to onGraphGripMove for fine control.
    if (d && !d.moved) {
      if (d.startH === 0) {   // was collapsed → open wide (card) or fill (standalone)
        setGraphHeight(hideHeader ? WIDE_CARD_GRAPH_PX : null);
        setGraphCollapsed(false);
      } else {
        setGraphCollapsed(true);
      }
    }
  }, [hideHeader]);
  const toggleGraphCollapsed = useCallback(() => setGraphCollapsed((c) => {
    if (c) setGraphHeight(hideHeader ? WIDE_CARD_GRAPH_PX : null);
    return !c;
  }), [hideHeader]);

  // Bottom bar of the card surface: DRAG to make the Outputs window taller/shorter,
  // DOUBLE-CLICK to fully collapse the whole loom back to the card's pre-mount strip
  // (via postCollapseCard → the embedding card closes it).
  const outputsDragRef = useRef<{ startY: number; startH: number } | null>(null);
  const onOutputsGripDown = useCallback((e: React.PointerEvent) => {
    if (!outputsOpen) setOutputsOpen(true);
    outputsDragRef.current = { startY: e.clientY, startH: outputsHeight };
    try { (e.currentTarget as HTMLElement).setPointerCapture?.(e.pointerId); } catch { /* no active pointer */ }
    e.preventDefault();
  }, [outputsOpen, outputsHeight]);
  const onOutputsGripMove = useCallback((e: React.PointerEvent) => {
    const d = outputsDragRef.current;
    if (!d) return;
    const dy = e.clientY - d.startY;   // drag down → taller outputs
    setOutputsHeight(Math.max(80, Math.min(1600, d.startH + dy)));
  }, []);
  const onOutputsGripUp = useCallback((e: React.PointerEvent) => {
    outputsDragRef.current = null;
    try { (e.currentTarget as HTMLElement).releasePointerCapture?.(e.pointerId); } catch { /* no active pointer */ }
  }, []);

  // Card embed (?header=off): report the surface's natural content height to the
  // embedding page so it can size the iframe to fit. Wired via a CALLBACK REF (not
  // a mount effect) because the surface div mounts only AFTER the composite loads
  // — a plain effect with a stable dep runs once, before the div exists, and never
  // re-attaches. The callback fires when the div actually mounts, so a ResizeObserver
  // catches every layout change (graph resize/collapse, outputs open/close, a run
  // arriving) and the frame grows/shrinks downward to match — no fixed frame, no gap.
  const autoHeightRoRef = useRef<ResizeObserver | null>(null);
  const autoHeightRafRef = useRef(0);
  const attachSurfaceRoot = useCallback((el: HTMLDivElement | null) => {
    surfaceRootRef.current = el;
    if (autoHeightRoRef.current) { autoHeightRoRef.current.disconnect(); autoHeightRoRef.current = null; }
    cancelAnimationFrame(autoHeightRafRef.current);
    if (!hideHeader || !el || typeof ResizeObserver === 'undefined') return;
    const report = () => {
      cancelAnimationFrame(autoHeightRafRef.current);
      autoHeightRafRef.current = requestAnimationFrame(() => postAutoHeight(Math.ceil(el.offsetHeight)));
    };
    report();
    const ro = new ResizeObserver(report);
    ro.observe(el);
    autoHeightRoRef.current = ro;
  }, [hideHeader]);

  // ── Topology playback (loom-live-play) ───────────────────────────────────
  // When a run's trajectory carries a place-graph that CHANGES over steps
  // (cell division, aggregation), step the graph itself through the frames.
  // Gated to topology runs so ordinary scalar runs leave the canvas alone.
  const [frameIdx, setFrameIdx] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const baseStateRef = useRef<any>(null);
  const isTopoTraj = useMemo(() => !!trajectory && trajectory.length >= 2 &&
    trajectory.some((r) => Object.values(r.state || {}).some(
      (v) => v && typeof v === 'object' && !Array.isArray(v))), [trajectory]);
  // Refs so the (state-driven) graph-build effect can tell it's rebuilding for a
  // HISTORY frame step — then it keeps existing node positions and only places
  // NEW nodes (incremental, overlap-free) instead of re-laying out everything.
  const isTopoTrajRef = useRef(isTopoTraj);
  const frameIdxRef = useRef(frameIdx);
  useEffect(() => { isTopoTrajRef.current = isTopoTraj; }, [isTopoTraj]);
  useEffect(() => { frameIdxRef.current = frameIdx; }, [frameIdx]);
  // Set by applyView so the next layout-effect pass does a FULL apply of the
  // view's saved positions, even while a topology trajectory is armed. Without
  // it the topo-playback branch below would keep the current on-screen positions
  // and silently drop the applied view — "restore default does nothing on a live
  // run" (see applyView). Consumed (reset) once the effect applies it.
  const applyingViewRef = useRef(false);
  // Set (via window.__loomSetFreshLayout) while exporting a snapshot series in
  // "clean layout" mode: each frame is laid out FRESH (ignore both the playback
  // keep-positions branch and any saved/dragged positions), so every snapshot is
  // a tidy tree rather than the accumulated on-screen playback arrangement.
  const freshLayoutRef = useRef(false);
  // Print-figure compact layout (?compact=1): the layout packs tighter and sizes
  // cards to the narrowed width. Held in a ref so the layout effects read it
  // without a dependency (they already skip re-running on unrelated changes).
  const compactRef = useRef(false);
  // ?style=minimal: read by the layout effects (like compactRef) so the minimal
  // process is laid out as a compact box (centered under its stores), not a
  // full-width bar. Initialized SYNCHRONOUSLY from the URL so the very first
  // layout pass already sees it (the startup view effect that also sets it may
  // run after the layout effect).
  const minimalRef = useRef((() => {
    try { return new URLSearchParams(window.location.search).get('style') === 'minimal'; }
    catch { return false; }
  })());
  // A new topology trajectory arms the transport at frame 0 (pristine state
  // captured so we can restore it on exit).
  useEffect(() => {
    if (isTopoTraj) {
      baseStateRef.current = state; setFrameIdx(0); setPlaying(false);
      setTab('wiring');   // stay on the graph so the topology is watchable
    } else { setFrameIdx(null); setPlaying(false); baseStateRef.current = null; }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [trajectory, isTopoTraj]);
  // Apply the current frame: overlay its emitted stores onto the pristine
  // composite (so processes/other stores persist), preserving each store's
  // _type so a tree[node] still renders as one.
  useEffect(() => {
    if (frameIdx === null || !trajectory || !trajectory[frameIdx]) return;
    const base = baseStateRef.current || {};
    const emitted = trajectory[frameIdx].state || {};
    const frame: any = { ...base };
    for (const k of Object.keys(emitted)) {
      if (k === 'time' || k === 'global_time') continue;
      const b = (base as any)[k];
      const bt = (b && typeof b === 'object' && b._type) ? b._type : undefined;
      frame[k] = bt ? { _type: bt, ...(emitted[k] as object) } : emitted[k];
    }
    setState(frame);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [frameIdx, trajectory]);
  // Playback timer.
  useEffect(() => {
    if (!playing || frameIdx === null || !trajectory) return;
    if (frameIdx >= trajectory.length - 1) { setPlaying(false); return; }
    const id = setTimeout(() => setFrameIdx((i) => (i === null ? 0 : i + 1)), 700);
    return () => clearTimeout(id);
  }, [playing, frameIdx, trajectory]);
  const exitPlayback = useCallback(() => {
    if (baseStateRef.current !== null) setState(baseStateRef.current);
    setFrameIdx(null); setPlaying(false); baseStateRef.current = null;
  }, []);

  // ---- Save-points --------------------------------------------------------
  // Capture the state currently ON the graph: the emitted frame when a
  // trajectory is armed, else the store subtrees of the base state (skip
  // processes/steps — a save-point is a STATE snapshot, forked runs rebuild the
  // processes). Returns null when there's nothing meaningful to save.
  const captureFrameState = useCallback((): Record<string, unknown> | null => {
    if (trajectory && frameIdx != null && trajectory[frameIdx]) {
      return trajectory[frameIdx].state as Record<string, unknown>;
    }
    if (state && typeof state === 'object') {
      const out: Record<string, unknown> = {};
      for (const [k, v] of Object.entries(state as Record<string, unknown>)) {
        const o = v as { _type?: string; _control?: string } | null;
        if (o && typeof o === 'object' && !Array.isArray(o)
          && (o._type || o._control) && o._type !== 'process' && o._type !== 'step') {
          out[k] = v;
        }
      }
      return Object.keys(out).length ? out : null;
    }
    return null;
  }, [trajectory, frameIdx, state]);

  // View a saved state: overlay its stores onto whatever's loaded (preserving
  // each store's _type) and exit any active playback so the frame effect
  // doesn't overwrite it.
  const viewSavedState = useCallback((saved: Record<string, unknown>) => {
    setFrameIdx(null); setPlaying(false);
    setState((cur: unknown) => {
      const base = (cur && typeof cur === 'object') ? (cur as Record<string, unknown>) : {};
      const frame: Record<string, unknown> = { ...base };
      for (const k of Object.keys(saved)) {
        if (k === 'time' || k === 'global_time') continue;
        const b = base[k] as { _type?: string } | undefined;
        const bt = (b && typeof b === 'object' && b._type) ? b._type : undefined;
        frame[k] = bt ? { _type: bt, ...(saved[k] as object) } : saved[k];
      }
      return frame;
    });
  }, []);

  // Download the composite as JSON (name · description · parameters · state) —
  // the workbench card's "{ } JSON" action, available in the standalone loom.
  const downloadCompositeJson = useCallback(() => {
    const doc = { name, description, parameters, state };
    const blob = new Blob([JSON.stringify(doc, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = (compositeId ? compositeId.split('.').pop()! : (name || 'composite')) + '.composite.json';
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 0);
  }, [name, description, parameters, state, compositeId]);

  // "Pop into" the full workbench view (Modules card + rail) for this composite.
  const openInWorkbench = useCallback(() => {
    // The loom is served under the workbench root (<base>/bigraph-loom/…); the
    // workbench SPA is that same root. Under a HeLx sub-path ingress the root is
    // NOT the origin root, so derive it via apiRoot() (same helper the download
    // URL uses) rather than a bare "/". Carry the composite id so it can focus.
    const url = apiRoot() + '/' + (compositeId ? ('?composite=' + encodeURIComponent(compositeId)) : '');
    window.open(url, '_blank', 'noopener');
  }, [compositeId]);

  // Full-viewer "</> Code": ask the embedding workbench to open its code rail for
  // this composite (the loom has no code viewer of its own). Uses the existing
  // explore:open-source message, which loom-embed.js already handles. Harmless
  // no-op when there is no embedding parent.
  const onOpenCode = useCallback(() => {
    if (compositeId) postOpenSource(compositeId);
  }, [compositeId]);

  const readyFiredRef = useRef(false);
  // React Flow instance, captured via onInit, so Re-layout can frame the
  // freshly-consolidated set (App is the ReactFlowProvider's PARENT, so it can't
  // call useReactFlow() directly). canvasWrapRef measures the viewport size so
  // we can compute the zoom deterministically.
  const rfRef = useRef<any>(null);
  const canvasWrapRef = useRef<HTMLDivElement | null>(null);

  // Use React Flow's controlled-state hooks so drag changes persist across
  // re-renders. Without these, every parent re-render would reset positions
  // to the auto-layout output.
  const [nodes, setNodes, onNodesChange] = useNodesState<any>([]);

  // Auto-frame the graph whenever the Explore tab is active and there are nodes.
  // The canvas is display:none on other tabs (zero size → fitView can't measure),
  // and the default-collapse + node mount settle a beat after the composite
  // loads, so fire fitView across a short window; the last one lands over the
  // settled (collapsed) bounds. Simpler + more reliable than gating on refs.
  const fitTab = tab === 'wiring';
  const haveNodes = nodes.length > 0;
  // Zoom-fight guard: once the user pans/zooms, a still-pending auto-fit timer
  // must NOT yank the viewport back. Set on user-initiated onMove (below);
  // reset per composite so a fresh load / drill still gets its initial fit.
  const userMovedRef = useRef(false);
  useEffect(() => { userMovedRef.current = false; }, [compositeId]);
  useEffect(() => {
    if (!fitTab || !haveNodes) return;
    const fit = () => {
      if (userMovedRef.current) return;  // user took over — don't fight them
      rfRef.current?.fitView?.({ padding: 0.2, duration: 300 });
    };
    const timers = [120, 500, 1200, 2400, 4000].map((d) => window.setTimeout(fit, d));
    return () => timers.forEach(clearTimeout);
  }, [fitTab, haveNodes, compositeId]);

  // Refit when the canvas transitions from zero size to visible. When the loom
  // is embedded (iframe) inside a hidden / display:none container — e.g. the
  // study Visualizations tab, which is `hidden` until selected — the ReactFlow
  // viewport is 0×0 for the entire timed-fit window above, so every fitView is a
  // no-op and the nodes render stacked at the origin (the "overlapping / broken"
  // symptom). A ResizeObserver catches the 0→non-zero transition when the tab is
  // finally shown and lands one more fit then. Respects userMovedRef so it never
  // fights a user who has already panned/zoomed.
  useEffect(() => {
    if (!haveNodes || typeof ResizeObserver === 'undefined') return;
    const el = canvasWrapRef.current;
    if (!el) return;
    let wasZero = el.clientWidth === 0 || el.clientHeight === 0;
    const ro = new ResizeObserver(() => {
      const isZero = el.clientWidth === 0 || el.clientHeight === 0;
      if (wasZero && !isZero && !userMovedRef.current) {
        // Let layout settle a frame, then frame the graph once.
        window.setTimeout(() => {
          if (!userMovedRef.current) rfRef.current?.fitView?.({ padding: 0.2, duration: 300 });
        }, 60);
      }
      wasZero = isZero;
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [haveNodes, compositeId]);

  // Scroll-to-zoom, handled ourselves instead of React Flow's `zoomOnScroll`
  // (disabled below). React Flow's pane-level wheel handler proved flaky in
  // some embeds/browsers (e.g. Safari in the read-only workbench iframe: the
  // wheel zoomed over a node but not over the empty pane between nodes). A
  // single non-passive listener on the canvas WRAPPER catches the wheel wherever
  // it lands — pane, edge, or node — via bubbling, so the gesture is uniform.
  // Standard canvas mapping (Figma/tldraw): a plain wheel / two-finger trackpad
  // scroll PANS the field; ⌘/Ctrl+wheel or a trackpad PINCH zooms about the
  // cursor. This makes two-finger-drag pan the graph (the native Mac expectation)
  // instead of zooming it. The inner-composite mini-map stops propagation +
  // carries `nowheel`, so its own zoom/scroll is untouched.
  useEffect(() => {
    const el = canvasWrapRef.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      if (!(e.target as Element)?.closest?.('.react-flow')) return; // toolbar/hint: ignore
      const inst = rfRef.current;
      if (!inst?.getViewport || !inst.setViewport) return;
      // ⌘/Ctrl + wheel, or a trackpad pinch (which the browser reports as
      // ctrlKey+wheel) → ZOOM about the cursor (keep the point under the pointer
      // fixed). Everything else (plain wheel, two-finger scroll) → PAN.
      if (e.ctrlKey || e.metaKey) {
        e.preventDefault();
        let dy = e.deltaY;
        if (e.deltaMode === 1) dy *= 16;                        // lines → px
        else if (e.deltaMode === 2) dy *= el.clientHeight;      // pages → px
        const { x, y, zoom } = inst.getViewport();
        const next = Math.min(12, Math.max(0.02, zoom * Math.exp(-dy * 0.0015)));
        if (next === zoom) return;
        const rect = el.getBoundingClientRect();
        const px = e.clientX - rect.left;
        const py = e.clientY - rect.top;
        const k = next / zoom;                                  // zoom about the cursor
        inst.setViewport({ x: px - (px - x) * k, y: py - (py - y) * k, zoom: next });
        userMovedRef.current = true;
        return;
      }
      // Pan: translate the viewport by the scroll delta (units normalized across
      // mouse/trackpad). Position is in screen px, so it is zoom-independent.
      e.preventDefault();
      let dx = e.deltaX, dy = e.deltaY;
      if (e.deltaMode === 1) { dx *= 16; dy *= 16; }            // lines → px
      else if (e.deltaMode === 2) { dx *= el.clientWidth; dy *= el.clientHeight; }
      if (dx === 0 && dy === 0) return;
      const { x, y, zoom } = inst.getViewport();
      inst.setViewport({ x: x - dx, y: y - dy, zoom });
      userMovedRef.current = true;
    };
    el.addEventListener('wheel', onWheel, { passive: false });
    return () => el.removeEventListener('wheel', onWheel);
    // Re-attach once the canvas is actually mounted (the wrapper renders after
    // state loads; a mount-only effect would bind to a null ref and never zoom).
  }, [haveNodes, compositeId]);

  // Double-click empty canvas → fit the whole graph in view (a quick "reset
  // view"). We disable React Flow's own zoomOnDoubleClick and handle the PANE
  // dblclick here; a dblclick on a card is left to onNodeDoubleClick (expand).
  useEffect(() => {
    const el = canvasWrapRef.current;
    if (!el) return;
    const onDblClick = (e: MouseEvent) => {
      const t = e.target as Element | null;
      if (!t?.closest?.('.react-flow')) return;               // outside the canvas
      // Only the empty pane / background — not a node, edge, handle, or control.
      if (t.closest?.('.react-flow__node, .react-flow__edge, .react-flow__controls, .react-flow__handle')) return;
      const inst = rfRef.current;
      if (!inst?.fitView) return;
      e.preventDefault();
      inst.fitView({ padding: 0.2, duration: 300 });
      userMovedRef.current = true;
    };
    el.addEventListener('dblclick', onDblClick);
    return () => el.removeEventListener('dblclick', onDblClick);
  }, [haveNodes, compositeId]);

  // Esc → clear the current selection (deselect every node/edge). React Flow has
  // no built-in Escape-to-clear; wire it once so the key does the expected thing.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      const inst = rfRef.current;
      if (!inst?.setNodes) return;
      inst.setNodes((ns: any[]) => ns.map((n) => (n.selected ? { ...n, selected: false } : n)));
      inst.setEdges?.((es: any[]) => es.map((ed: any) => (ed.selected ? { ...ed, selected: false } : ed)));
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);
  const [edges, setEdges, onEdgesChange] = useEdgesState<any>([]);
  // Mirror `nodes` for the edge-visibility seam below (same reason hiddenRef
  // exists): dragging a node rewrites `nodes` on every animation frame, and a
  // filter that took `nodes` as a dependency would re-run — and hand React Flow
  // a brand-new edges array — on each of those frames for an identical result.
  const nodesRef = useRef<any[]>([]);
  nodesRef.current = nodes;

  // Commit a hand-set node size into APP's node state (useNodesState), so it
  // survives layout rebuilds AND gets persisted. A node's own resizer used
  // useReactFlow().setNodes, which writes React Flow's internal store but does
  // NOT flow back into this useNodesState `nodes` array — so `data._size` never
  // reached positionsFromNodes and the size silently reset on the next reload.
  const commitNodeSize = useCallback(
    (id: string, size: { width: number; height: number }) => {
      setNodes((ns: any[]) => ns.map((n) =>
        n.id === id ? { ...n, data: { ...n.data, _size: size } } : n));
      // Flush the size to persistence IMMEDIATELY (not via the 250 ms debounce),
      // so a resize can never be lost if the user reloads/navigates right after.
      // setNodes is async, so compute the positions from the latest nodes with
      // this one node's size overridden rather than reading stale state.
      if (NO_PERSIST || !compositeId) return;
      const updated = (nodesRef.current || []).map((n: any) =>
        n.id === id ? { ...n, data: { ...n.data, _size: size } } : n);
      const positions = positionsFromNodes(updated as any);
      saveLayout(compositeId, positions, layoutMode.modeId);
      void fetch('/api/composite-layout', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: compositeId, mode: layoutMode.modeId, positions }),
      }).catch(() => {});
    }, [setNodes, NO_PERSIST, compositeId, layoutMode.modeId]);

  // Semantic-zoom tier, driven by the live viewport zoom (process-column mode
  // only). The tier decides how much detail each process card shows AND how
  // tall it is, so the column must re-flow when it changes. `tierForZoom`'s
  // hysteresis keeps cards from flickering when the user scrolls back and forth
  // across a tier boundary.
  // The live semantic-zoom tier drives only CARD CONTENT (how much detail each
  // card reveals), NOT node positions — the layout is always computed at the
  // `full` tier (LAYOUT_TIER), so a tier change re-renders cards in place and
  // never re-runs the layout. `tieredNodes` stamps `_tier` from this for card
  // rendering; the layout effect deliberately does not depend on it.
  const [tier, setTier] = useState<ZoomTierId>('ports');
  // Manual DETAIL override (top-toolbar dropdown). `null` = Auto: the card
  // detail follows the zoom-driven `tier`. Set to a tier to PIN card detail to
  // exactly that level at ANY zoom — from `minimal` (name only) up through
  // `full` — so you can force less OR more detail than the zoom would give.
  const [detailFloor, setDetailFloor] = useState<ZoomTierId | null>(() => {
    // ?detail=<tier> pins the detail level on load (used by the headless SVG
    // renderer to force e.g. `glyph` for big array composites). Empty/invalid
    // → null (Auto, zoom-driven).
    try {
      const d = new URLSearchParams(window.location.search).get('detail');
      const valid = ['glyph', 'ports', 'types', 'config', 'contract', 'full'];
      return d && valid.includes(d) ? (d as ZoomTierId) : null;
    } catch { return null; }
  });
  const effTier: ZoomTierId = detailFloor ?? tier;
  // Per-feature Detail overrides (the Detail menu) — each 'auto' follows the
  // zoom tier; anything forced layers on top of the node's tier-derived `show`.
  const [detailOverrides, setDetailOverrides] = useState<DetailOverrides>(DETAIL_AUTO);
  // ?style=minimal — the stripped bigraph-grammar figure. Beyond hiding chrome
  // (via the detail-override preset), it colors wires by DIRECTION rather than
  // per-store — teal reads, gold writes — so the read+write loop on a shared
  // store reads as the grammar the opening figure teaches.
  const [minimalStyle, setMinimalStyle] = useState(false);
  // Node text scale (Font control). Multiplies every node font size via the
  // --loom-fs CSS var on the canvas; saved in the view so a headless render of a
  // default view keeps the chosen size. Clamped to a sane range.
  const [fontScale, setFontScale] = useState<number>(1);
  const bumpFont = useCallback((delta: number) =>
    setFontScale((f) => Math.min(4, Math.max(0.6, Math.round((f + delta) * 20) / 20))), []);
  // Zoom-fight fix: applying a new tier resizes every card, and doing that on
  // EVERY wheel step mid-gesture makes React Flow re-measure growing nodes while
  // the user is still zooming — which reads as the canvas shoving back / zooming
  // out. Defer the tier (card-size) change until the zoom settles (~130ms idle),
  // so zooming stays smooth and cards refine once the user pauses.
  const tierTimerRef = useRef<number | null>(null);
  const onMove = useCallback((event: unknown, vp: { zoom: number }) => {
    // Any DOM-event-driven move means the user took over (gate auto-fit).
    if (event) userMovedRef.current = true;
    if (!layoutMode.mode.tiers) return;
    if (tierTimerRef.current) clearTimeout(tierTimerRef.current);
    tierTimerRef.current = window.setTimeout(() => {
      setTier((cur) => tierForZoom(vp.zoom, cur));
    }, 130);
  }, [layoutMode.mode]);

  // Wire postMessage protocol. Use a ref guard so StrictMode's double-effect
  // doesn't fire `explore:ready` twice during dev.
  useEffect(() => {
    const off = onCompositeLoad((msg) => {
      setState(msg.state);
      // A (re)loaded composite must re-apply its saved default view — this handler
      // resets collapsed/hidden to defaults, so without re-arming the startup-view
      // guard a re-open of the SAME composite would keep the reset defaults (the
      // "default view keeps resetting" bug).
      startupViewRef.current = null;
      setCollapsed(defaultCollapsedIds(msg.state));  // light overview by default
      setHidden(defaultHiddenIds(msg.state));   // re-seed the noisy-process hide
      // Node ids are dotted paths, so a same-named path in the NEXT composite
      // would otherwise silently inherit whatever hover/selection/pins were
      // left over from this one — drop all three on every new composite.
      focus.clear();
      // Seed from the composite's declared emit-all paths when present, else
      // every top-level store, and broadcast so the dashboard's run-emit
      // selection stays in sync.
      const seeded = initialEmitSet(msg.state);
      setEmitSet(seeded);
      postEmitChanged([...seeded].sort());
      if (msg.metadata?.id) setCompositeId(msg.metadata.id);
      setRunContext(msg.metadata?.context || '');
      setName(msg.metadata?.name ?? null);
      setDescription(msg.metadata?.description ?? msg.description ?? null);
      setLibrary(msg.metadata?.library ?? null);
      setParameters(msg.parameters ?? {});
      setOverrides(msg.overrides ?? {});
      setDefaultSteps(msg.default_n_steps);
      // A new composite loaded — clear any prior run output.
      setTrajectory(null);
      setVizHtml(null);
      setActiveRunId(null);
      setDownloadable(false);
      setRunStatus(null);
      setRunFailed(false);
      setRunError(null);
    });
    if (!readyFiredRef.current) {
      readyFiredRef.current = true;
      postReady();
    }
    return off;
  }, []);

  // Popout fallback: if the URL has ?id=<ref>, fetch state directly from the
  // server. This avoids any postMessage race with the opener — the popup
  // self-hydrates as soon as the API responds. The opener's postMessage
  // (which arrives later) is harmless because the state is already loaded.
  useEffect(() => {
    if (state) return;
    const params = new URLSearchParams(window.location.search);
    // Forward the config overrides to the live state build so the GRAPH is
    // config-applied (e.g. n_generations>1 → the batch `batch_runner` wiring,
    // injected_processes wired) — matching the Configure form, which already
    // resolves with overrides. A static snapshot has no live build, so it keeps
    // its baked state.
    const ovParam = (urlOverrides && Object.keys(urlOverrides).length)
      ? '&overrides=' + encodeURIComponent(JSON.stringify(urlOverrides)) : '';
    let cancelled = false;
    // Where to fetch the composite document from, static-first (see staticSource):
    // ?stateUrl=/?src= a direct URL; ?id= resolved via a static ?manifest= (or the
    // conventional ./composites/manifest.json under ?static=1); else the live API.
    setLoadError(null);
    resolveCompositeSrc({
      params,
      compositeId,
      isStatic: STATIC,
      apiFallback: (id) => '/api/composite-state?ref=' + encodeURIComponent(id) + ovParam,
    }).then((src) => {
      if (cancelled || !src) return;
      return fetch(src)
      .then((r) => r.json().then((data) => ({ ok: r.ok, status: r.status, data })))
      .then(({ ok, status, data }) => {
        if (cancelled) return;
        // A build/resolve failure comes back as { error, [unresolved], [ref] } at
        // HTTP 4xx/5xx (e.g. "generator build failed: Cache at 'out/cache' is
        // stale or unversioned"). Render it as a clean error panel instead of
        // letting the error dict flow into setState — otherwise convert.ts draws
        // it as an "error" store node whose value is the message (type "string").
        // Guard the { error } test on a *string* error so a bona-fide store named
        // "error" (an object leaf) still renders as state.
        if (!ok || (data && typeof data === 'object' && !('state' in data) && typeof data.error === 'string')) {
          if (!state) setLoadError(
            (data && typeof data === 'object' && typeof data.error === 'string')
              ? data.error : `Composite state unavailable (HTTP ${status}).`);
          return;
        }
        // Accept either an /api/composite-state response ({state: ...}) or a
        // bare state object (a committed snapshot may be either shape).
        let st = (data && typeof data === 'object' && 'state' in data) ? data.state : data;
        // A discovered static composite spec is
        //   { name, description, requires, state: {...bigraph document} }
        // so the actual document is one level deeper. Unwrap it (guarded on the
        // spec markers + absence of a leaf `_type`) so the graph renders the
        // stores/processes, not the spec's metadata keys.
        if (st && typeof st === 'object' && 'state' in st && !('_type' in st) &&
            ('requires' in st || 'parameters' in st || 'description' in st)) {
          st = (st as { state: unknown }).state;
        }
        if (st && !state) {
          setState(st);
          setEmitSet(initialEmitSet(st));
          setCollapsed(defaultCollapsedIds(st));
          setHidden(defaultHiddenIds(st));
          // The published composite-state JSON is the full resolve dict — it also
          // carries the configure-form inputs. Seed them so Setup & Run renders
          // (read-only) in static mode. Absent on bare-state snapshots — tolerate.
          if (data && typeof data === 'object' && data !== st) {
            if (data.parameters) setParameters(data.parameters);
            if (data.overrides) setOverrides(data.overrides);
            if (data.default_n_steps != null) setDefaultSteps(data.default_n_steps);
            if (data.name) setName(data.name);
            if (data.description) setDescription(data.description);
            if (data.library) setLibrary(data.library);
            if (data.id) setCompositeId(data.id);
          }
          // Static (read-only) mode: also load the composite's BAKED run-viz
          // (publish copies reports/composite-viz → api/composite-viz), so the
          // Visualizations panel shows its Plotly / movie without a live run.
          // The viz JSON is the state URL's sibling; best-effort (bundles that
          // didn't bake viz simply keep the panel's "run in a live dashboard").
          if (STATIC && src) {
            const vizUrl = src.replace('composite-state', 'composite-viz');
            if (vizUrl !== src) {
              fetch(vizUrl)
                .then((r) => (r.ok ? r.json() : null))
                .then((vz) => {
                  if (!cancelled && vz && typeof vz === 'object' && Object.keys(vz).length) {
                    setVizHtml(vz as Record<string, { html: string }>);
                  }
                })
                .catch(() => { /* no baked viz for this composite */ });
            }
          }
        }
      })
      .catch(() => { /* fall through to postMessage path */ });
    });
    return () => { cancelled = true; };
  }, [compositeId, state, urlOverrides, retryTick]);

  // Standardize Setup & Run: /api/composite-state carries the wiring but NOT the
  // config, so when a composite is opened by id (live mode) and no parameters
  // arrived (state fetch above, or a postMessage), fetch /api/composite-resolve
  // so EVERY composite shows the same parameter form — not just Steps + Run.
  useEffect(() => {
    if (STATIC || !compositeId) return;
    if (Object.keys(parameters).length > 0) return;   // already have config
    let cancelled = false;
    resolveComposite(compositeId, urlOverrides)
      .then((res) => {
        if (cancelled || !res || res.error) return;
        if (res.parameters) setParameters(res.parameters);
        if (res.overrides) setOverrides(res.overrides);
        if (res.default_n_steps != null) setDefaultSteps(res.default_n_steps);
        if (res.name) setName((n) => n ?? res.name ?? null);
        if (res.description) setDescription((d) => d ?? res.description ?? null);
        if (res.visualizations) setDeclaredViz(res.visualizations);
      })
      .catch(() => { /* leave Setup & Run with Steps + Run only */ });
    return () => { cancelled = true; };
  }, [STATIC, compositeId, parameters, urlOverrides]);

  // Debounced save of current node positions to localStorage. Built once;
  // stable across re-renders. The callback closes over `compositeId` via the
  // effect below that reads the latest nodes.
  // Positions are scoped to the active layout mode, so switching modes doesn't
  // overwrite the arrangement the user built in the other one.
  const debouncedPersistRef = useRef<
    ((id: string, positions: ReturnType<typeof positionsFromNodes>, modeId: string) => void) | null
  >(null);
  if (!debouncedPersistRef.current) {
    debouncedPersistRef.current = debounce(
      (id: string, positions: ReturnType<typeof positionsFromNodes>, modeId: string) => {
        saveLayout(id, positions, modeId);
        // Also persist to the WORKSPACE so a hand-tuned layout survives reloads
        // across sessions AND is picked up by headless renders (the study figure
        // SVGs). Best-effort — offline/static mode just keeps the local cache.
        fetch('/api/composite-layout', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ id, mode: modeId, positions }),
        }).catch(() => {});
      },
      250,
    );
  }

  // Walk the composite state ONCE per state change. On the whole-cell baseline
  // the state is ~6 MB / 345 nodes, so this graph walk is expensive; the layout
  // effect, the reset handler, and the sidebar lists all derive from this.
  // "Collapse repeated processes": merge topologically-identical array elements
  // (dFBA[0,0], dFBA[1,0], … → one dFBA[*] with a count). Initialised from
  // ?collapse=1 so a headless figure render can request it; also captured in
  // saved views (see captureCurrentView/applyView).
  const [collapseRedundant, setCollapseRedundant] = useState<boolean>(() => {
    try { return new URLSearchParams(window.location.search).get('collapse') === '1'; }
    catch { return false; }
  });
  // Milner view: replace processes with hyperedges over their stores.
  const [hyperedgeMode, setHyperedgeMode] = useState<boolean>(() => {
    try { return new URLSearchParams(window.location.search).get('hyperedges') === '1'; }
    catch { return false; }
  });
  const raw = useMemo(
    () => {
      let g = state ? stateToReactFlow(state) : { nodes: [] as any[], edges: [] as any[] };
      if (collapseRedundant) {
        g = collapseRedundantProcesses(g.nodes as any[], g.edges as any[]) as typeof g;
        g = collapseRedundantStores(g.nodes as any[], g.edges as any[]) as typeof g;
      }
      if (hyperedgeMode) g = processesToHyperedges(g.nodes as any[], g.edges as any[]) as typeof g;
      return g;
    },
    [state, collapseRedundant, hyperedgeMode],
  );

  // Focus-culling (hover/click/pin to reveal wiring, with the "N pinned" hint)
  // is a DENSITY tool for big graphs. Only enable it when a mode asks for it AND
  // the graph is actually large — so small composites show ALL wires in every
  // mode and `○` is consistent with the flow (↓ / →) modes.
  const wireEdgeCount = useMemo(
    () => (raw.edges as any[]).filter((e) => {
      const k = (e.data as { edgeType?: string } | undefined)?.edgeType;
      return k === 'input' || k === 'output';
    }).length,
    [raw],
  );
  const culls = !!layoutMode.mode.focusReveals && wireEdgeCount > 120;

  // (Re)generate nodes + edges whenever the composite state OR the set of
  // collapsed groups changes. Saved positions take precedence over the
  // ELK-computed positions — drags survive page reloads and collapse/expand.
  useEffect(() => {
    if (!state) {
      setNodes([]);
      setEdges([]);
      return;
    }
    let cancelled = false;

    // Collapsed groups hide their descendants (path-prefix check). ELK lays out
    // the FULL collapsed-visible set regardless of `hidden` — explicitly-hidden
    // nodes keep their slot and are toggled off via React Flow's `node.hidden`
    // CSS flag in the separate effect below (no relayout, no remount).
    const isHidden = (n: any) => {
      const path: string[] = n.data?.path ?? [];
      for (let i = 1; i < path.length; i++) {
        if (collapsed.has(path.slice(0, i).join('.'))) return true;
      }
      return false;
    };

    const visibleNodes = raw.nodes
      .filter((n) => !isHidden(n))
      .map((n) => {
        let d: any = n.data;
        if (collapsed.has(n.id)) d = { ...d, isCollapsed: true };
        // Minimal figure: mark process nodes so treeFootprint sizes them as a
        // compact box, which centers the process under its stores.
        if (minimalRef.current && n.type === 'process') d = { ...d, _minimal: true };
        return d === n.data ? n : ({ ...n, data: d } as any);
      });
    const visibleIds = new Set(visibleNodes.map((n) => n.id));
    // Re-target wires into collapsed branches to the nearest visible ancestor
    // (so a process still shows a wire to the branch it connects into).
    const visibleEdges = retargetEdgesToVisible(raw.edges as any[], visibleIds);

    (async () => {
      let saved = loadLayout(compositeId, layoutMode.modeId);
      // Prefer WORKSPACE-persisted positions (shared across sessions + used by
      // headless renders) over the local cache; merge so any local-only nodes
      // keep their spot. Best-effort — offline/static mode uses the local cache.
      // SKIP under nopersist: a headless render must be reproducible from its
      // ?view= alone (applyView already seeded `saved`); merging the machine-local
      // server layout here would let a STALE .pbg entry (e.g. an old generator-id
      // layout) clobber a node's saved size — the "simulations kept the wrong
      // size" bug. See render_loom_svgs' reproducibility note.
      if (compositeId && !NO_PERSIST) {
        try {
          const r = await fetch(
            `/api/composite-layout?id=${encodeURIComponent(compositeId)}&mode=${encodeURIComponent(layoutMode.modeId)}`);
          if (r.ok) {
            const serverPos = (await r.json())?.positions;
            if (serverPos && Object.keys(serverPos).length) saved = { ...saved, ...serverPos };
          }
        } catch { /* no server — use local cache */ }
      }
      // Always lay out at the LARGEST (full) tier so cards never overlap at any
      // zoom and positions are stable across tier changes (persistent placement).
      const { nodes: laidOut } = await layoutMode.runLayout(
        visibleNodes as any, visibleEdges as any, compositeId, LAYOUT_TIER, compactRef.current,
      );
      // Clean-layout snapshot export: ignore saved/dragged positions so the
      // frame lays out FRESH (a tidy tree), not the accumulated arrangement.
      const effectiveSaved = freshLayoutRef.current ? {} : saved;
      let withSaved = applySavedPositions(laidOut as any, effectiveSaved) as any[];
      // Milner view: settle each hyperedge vertex to the centroid of the ports it
      // links, so the dashed spokes fan naturally from the middle instead of from
      // the collapsed process's old corner. Pinned (saved-position) vertices stay.
      if (hyperedgeMode) {
        withSaved = relaxHyperedgePositions(
          withSaved, visibleEdges as any[], new Set(Object.keys(effectiveSaved)));
      }
      if (cancelled) return;
      // Apply the CURRENT hidden set to the freshly-rebuilt nodes + edges (read
      // via ref, not a dep). Without this, rebuilding edges here would drop the
      // [hidden] effect's flags and render wires to hidden ("removed") processes.
      const hiddenIds = hiddenNodeIds(raw.nodes as any[], hiddenRef.current);
      // Preserve object identity for nodes that didn't move (or change hidden
      // state) so React Flow does NOT unmount+remount them on collapse/expand.
      setNodes((prev: any[]) => {
        const prevById = new Map(prev.map((n) => [n.id, n]));
        // HISTORY frame step (topology playback): keep every node already on
        // screen exactly where it is, and place ONLY the new nodes into free
        // space (no overlap). A full re-layout here would jitter stable cards
        // and, mixed with saved/dragged positions, stack cards on top of each
        // other — the overlap the user sees while stepping through a run.
        // EXCEPT when applyView asked for a full apply (restore/apply a saved
        // view): then fall through so `withSaved` (the view's positions) wins,
        // instead of pinning the current on-screen mess.
        if (isPlaybackStep(
          isTopoTrajRef.current, frameIdxRef.current, prev.length, applyingViewRef.current)) {
          const merged = withSaved.map((n) => {
            const p = prevById.get(n.id);
            const h = hiddenIds.has(n.id);
            return p ? { ...p, data: n.data, hidden: h } : { ...n, hidden: h };
          });
          placeNewNodesNoOverlap(merged, new Set(prev.map((n) => n.id)));
          return merged;
        }
        return withSaved.map((n) => {
          const h = hiddenIds.has(n.id);
          const p = prevById.get(n.id);
          if (p
            && p.position?.x === n.position?.x
            && p.position?.y === n.position?.y
            && (p.hidden ?? false) === h
            && (p.data?.isCollapsed ?? false) === (n.data?.isCollapsed ?? false)) {
            // Same slot — but the node's DATA can still change (e.g. an Apply
            // Inputs edits a store value without moving anything). Keep identity
            // only when data is unchanged too; otherwise refresh data in place
            // (same id+position → React Flow updates content, no remount).
            let sameData = false;
            try { sameData = JSON.stringify(p.data) === JSON.stringify(n.data); } catch { sameData = false; }
            if (sameData) return p;
            return { ...p, data: n.data };
          }
          return { ...(p ?? n), position: n.position, data: n.data, hidden: h };
        });
      });
      setEdges(visibleEdges.map((e: any) => {
        const h = hiddenIds.has(e.source) || hiddenIds.has(e.target);
        return h ? { ...e, hidden: true } : e;
      }));
      // Consumed: a one-shot full-apply requested by applyView has now been
      // applied; later passes (frame steps) go back to keep-position playback.
      applyingViewRef.current = false;
    })();

    return () => { cancelled = true; };
    // layoutMode.modeId / runLayout: switching layout mode re-runs the layout.
    // `tier` is deliberately NOT a dep: the layout is computed at LAYOUT_TIER
    // (full) regardless of the live tier, so zooming reveals card content but
    // does not move nodes (persistent placement).
    // `hidden` is deliberately NOT a dep — see hiddenRef above.
  }, [state, raw, collapsed, compositeId, setNodes, setEdges,
      layoutMode.modeId, layoutMode.runLayout]);

  // Toggle the `hidden` CSS flag on existing nodes/edges WITHOUT relayout or
  // remount. O(changed nodes): only nodes/edges whose hidden state actually
  // flips get a new object; everything else keeps identity, so React Flow
  // leaves the DOM untouched (no ELK, no blank flash). Hidden nodes keep their
  // layout slot until the user clicks Re-layout (which re-packs).
  useEffect(() => {
    // Derive the hidden-id set from the memoized full node list (stable; has
    // data.path). Edges then hide when either endpoint is hidden.
    const hiddenIds = hiddenNodeIds(raw.nodes as any[], hidden);
    setNodes((ns: any[]) => ns.map((n) => {
      const h = hiddenIds.has(n.id);
      return (n.hidden ?? false) === h ? n : { ...n, hidden: h };
    }));
    setEdges((es: any[]) => es.map((e) => {
      const h = hiddenIds.has(e.source) || hiddenIds.has(e.target);
      return (e.hidden ?? false) === h ? e : { ...e, hidden: h };
    }));
  }, [hidden, raw, setNodes, setEdges]);

  // ?only=processes — hide EVERY store once the composite's nodes exist, so only
  // the process card(s) remain (a headless render loads the composite BY ID after
  // mount, so the initial `hidden` seed had no store ids to work with yet).
  const onlyProcesses = useMemo(() => {
    try { return new URLSearchParams(window.location.search).get('only') === 'processes'; }
    catch { return false; }
  }, []);
  useEffect(() => {
    if (!onlyProcesses) return;
    const storeIds = (raw.nodes as any[]).filter((n) => n.type === 'store').map((n) => n.id);
    if (!storeIds.length) return;
    setHidden((prev) => {
      let changed = false;
      const next = new Set(prev);
      for (const id of storeIds) if (!next.has(id)) { next.add(id); changed = true; }
      return changed ? next : prev;
    });
  }, [onlyProcesses, raw]);

  // A pinned node that then gets explicitly hidden (sidebar Processes/Nodes
  // toggle) would otherwise be unreachable — nothing on screen to shift-click
  // to un-pin it, so the focus hint keeps asserting "N pinned" over an empty
  // canvas. Prune any pin the current hidden set swallows. Gated on `culls`:
  // in hierarchy mode pins are inert, so there is nothing worth pruning.
  useEffect(() => {
    if (!culls) return;
    const hiddenIds = hiddenNodeIds(raw.nodes as any[], hidden);
    focus.prunePins((id) => !hiddenIds.has(id));
  }, [culls, hidden, raw, focus.prunePins]);

  // What actually gets drawn: the edge state, minus whatever the active layout
  // mode culls for the current focus. Hierarchy mode declares no
  // `edgeVisibility`, so it short-circuits to `edges` — same array identity,
  // same rendering as before this existed. Process-column mode drops every wire
  // that doesn't touch a focused/pinned node, leaving just the store hierarchy
  // until the user hovers something.
  //
  // Deps are all identity-stable between real changes: `focus.ctx` is memoized
  // inside useFocus, `layoutMode.mode` is a module-level singleton from the
  // registry, and the filter itself is O(edges) with no node scan. `nodes` is
  // passed through for the seam's signature but the shipped modes don't read
  // it, so it is deliberately NOT a dependency — including it would re-filter
  // on every frame of a node drag for no change in output.
  // Focus context handed to the drawn-edge seam, augmented with the hierarchy
  // "Show hub wires" toggle. Identity-stable between real changes so the memo
  // below (and hierarchy's identity-preserving edgeVisibility) don't churn.
  const drawFocus = useMemo(
    () => ({ ...focus.ctx, showHubWires }),
    [focus.ctx, showHubWires],
  );
  const drawnEdges = useMemo(
    // Only cull when `culls` is on (a focus-reveal mode AND a large graph).
    // Otherwise draw every wire — so small composites show all wiring in every
    // mode, with no "hover/pin to reveal" surprise in the `○` view.
    () => (culls
      ? pickDrawnEdges(layoutMode.mode, edges as any[], drawFocus, nodesRef.current as any[])
      : edges as any[]),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [edges, drawFocus, layoutMode.mode, culls],
  );

  /** Distinct nodes whose wiring is currently drawn (hover/selection ∪ pins). */
  const activeFocusCount = useMemo(
    () => new Set([...focus.ctx.focused, ...focus.ctx.pinned]).size,
    [focus.ctx],
  );

  // Stamp the current semantic-zoom tier (and pinned-open flag) onto each
  // process node's data so ProcessNode can gate its rows. Applies to any mode
  // with a tier ladder (process-column and hierarchy); a mode without `.tiers`
  // leaves its nodes un-stamped, so ProcessNode renders its legacy fixed card
  // and that mode is entirely unaffected. New data objects are minted only when
  // `nodes`, `tier`, or the pin set changes (useMemo), so a plain re-render or a
  // pan within a tier does not defeat the identity guarantee the layout effect's
  // setNodes reducers rely on to avoid remounting the graph.
  // Hub stores whose wire fan hierarchy mode is currently hiding. Their
  // reader/writer counts must be surfaced on the card at EVERY tier (not just
  // contract+ like ordinary stores) so the hidden fan reads as "41 read · 12
  // write" instead of vanishing. Only meaningful in hierarchy mode with the
  // toggle off; empty otherwise so process-column is untouched.
  const hubIds = useMemo(
    // Any mode that culls edges (defines edgeVisibility — Packing / Tree / Grid)
    // hides hub-store wire fans; those stores must surface their read/write count
    // at every tier so the hidden fan reads as a count, not a vanished wire. Flow
    // draws every wire (no edgeVisibility) → no hub hiding, empty set.
    () => (layoutMode.mode.edgeVisibility != null && !showHubWires
      ? hubStoreIds(edges as any[])
      : new Set<string>()),
    [layoutMode.mode.edgeVisibility, showHubWires, edges],
  );

  // Lineage spotlight: when a node is selected (plain click → focus.locked), walk
  // the PLACE graph to its containment path UP to the root plus its immediate
  // children, so selecting a node reveals "where it sits in the hierarchy and
  // what's inside it." Returns the node ids + place-edge ids on that lineage;
  // `active` is false when nothing is selected (no spotlight, nothing dimmed).
  const lineage = useMemo(() => {
    const sel = focus.locked;
    const empty = { active: false, nodes: null as Set<string> | null, edges: null as Set<string> | null, wired: null as Set<string> | null };
    if (!sel) return empty;
    const parentOf = new Map<string, string>();
    const childrenOf = new Map<string, string[]>();
    const edgeIdOf = new Map<string, string>();       // `${source}>${target}` → edge id
    const wired = new Set<string>();                  // WIRE-connected neighbours (reads/writes)
    for (const e of edges as any[]) {
      const kind = (e.data as any)?.edgeType;
      if (kind === 'place') {
        parentOf.set(e.target, e.source);
        let ch = childrenOf.get(e.source);
        if (!ch) { ch = []; childrenOf.set(e.source, ch); }
        ch.push(e.target);
        edgeIdOf.set(`${e.source}>${e.target}`, e.id);
      } else if (kind === 'input' || kind === 'output') {
        // Directly wired to the selection → its other endpoint is a neighbour.
        if (e.source === sel) wired.add(e.target);
        else if (e.target === sel) wired.add(e.source);
      }
    }
    if (!parentOf.has(sel) && !childrenOf.has(sel) && wired.size === 0) {
      return empty;                                   // nothing connected — no spotlight
    }
    const nodes = new Set<string>([sel]);
    const edgeIds = new Set<string>();
    // Ancestors: chain to the root.
    let cur = sel;
    for (let guard = 0; guard < 500 && parentOf.has(cur); guard++) {
      const p = parentOf.get(cur)!;
      if (nodes.has(p)) break;                         // cycle guard
      nodes.add(p);
      const eid = edgeIdOf.get(`${p}>${cur}`);
      if (eid) edgeIds.add(eid);
      cur = p;
    }
    // Immediate children.
    for (const c of childrenOf.get(sel) ?? []) {
      nodes.add(c);
      const eid = edgeIdOf.get(`${sel}>${c}`);
      if (eid) edgeIds.add(eid);
    }
    // A node that is BOTH contained-lineage and wired reads as lineage (blue).
    for (const id of nodes) wired.delete(id);
    return { active: true, nodes, edges: edgeIds, wired };
  }, [focus.locked, edges]);

  const tieredNodes = useMemo(() => {
    if (!layoutMode.mode.tiers) return nodes;
    // Reader/writer facts are only surfaced from the 'contract' tier up;
    // computing them for every store at every tier would be wasted work — EXCEPT
    // for hub stores, whose hidden fan must show its count at any tier.
    const wiringTier = effTier === 'contract' || effTier === 'full';
    // Lineage spotlight stamps: keep the selected node's CONTAINMENT lineage
    // (blue) and its WIRE-connected neighbours (teal) lit + raised, dim the rest.
    const lin = (id: string) => {
      if (!lineage.active) return { _dim: false, _lineage: false, _wired: false, z: undefined as number | undefined };
      const on = lineage.nodes!.has(id);
      const wired = !on && lineage.wired!.has(id);
      return {
        _dim: !on && !wired,
        _lineage: on && focus.locked !== id,
        _wired: wired,
        z: (on || wired) ? 10 : undefined,
      };
    };
    return (nodes as any[]).map((n) => {
      const L = lin(n.id);
      if (n.type === 'process') {
        return {
          ...n,
          zIndex: L.z,
          data: {
            ...n.data, _tier: effTier, _detailOverrides: detailOverrides, _minimal: minimalStyle,
            _compact: compactRef.current,
            _dim: L._dim, _lineage: L._lineage, _wired: L._wired,
            // Full-detail ("open") card = explicitly kept-open ONLY. A plain
            // single click just SELECTS (drives the Inspector + wire highlight)
            // and must NOT change the card's size/detail — so the user can drag
            // and arrange without the card jumping to full detail. DOUBLE click
            // toggles keep-open (see handleNodeDoubleClick) to blow the card up
            // to full detail + full size for the current tier.
            _pinnedOpen: focus.keptOpen.has(n.id),
            _locked: focus.locked === n.id,
            // Drill context for the in-card inner-composite mini-map: the root
            // composite id + the accumulated hops to THIS view. The card appends
            // its own path to fetch its inner composite (Composite Processes).
            _rootId: rootIdRef.current,
            _hops: drillHops,
            _commitSize: commitNodeSize,
          },
        };
      }
      const isHub = hubIds.has(n.id);
      const wiring = (wiringTier || isHub)
        ? readersAndWriters(n.id, edges as any[])
        : { readers: [], writers: [] };
      return {
        ...n,
        zIndex: L.z,
        data: {
          ...n.data, _tier: effTier, _detailOverrides: detailOverrides, _minimal: minimalStyle, _isHub: isHub,
          _dim: L._dim, _lineage: L._lineage, _wired: L._wired,
          _readers: wiring.readers, _writers: wiring.writers, _commitSize: commitNodeSize,
        },
      };
    });
  }, [nodes, edges, effTier, detailOverrides, minimalStyle, focus.keptOpen, focus.selected, focus.locked, lineage, layoutMode.modeId, hubIds, drillHops, commitNodeSize]);

  // Assign each DRAWN wire its renderer.
  //
  // PERF: the default (non-focused) fan renders through the cheap `light` edge
  // (straight, no floating-anchor recompute) — ~110 wires that used to each
  // recompute a floating circle anchor per render. Only FOCUSED wires (a handful)
  // keep the rich `floating` renderer. Place edges keep React Flow's default
  // renderer untouched.
  //
  // New objects are minted only when the drawn set or tier changes — so a plain
  // pan/hover-within-a-tier does not churn the edge array.
  const tieredEdges = useMemo(() => {
    // Small composites: route EVERY wire around the cards (the floating edge's
    // perpendicular port exit) so dashed wires stay trackable instead of
    // cutting straight under the process boxes. Large composites keep the cheap
    // straight `light` edge for non-focused wires (the ~400-edge perf path).
    const wireCount = (drawnEdges as any[]).filter((e) => {
      const k = (e.data as any)?.edgeType;
      return k === 'input' || k === 'output';
    }).length;
    const routeAroundAll = wireCount <= 120;
    // Minimal style colors wires by direction (teal read / gold write) instead
    // of per-store, so the grammar-intro figure reads the way its study spec
    // describes ("teal read wires, gold write wires").
    const minWire = (edge: any, kind: string) => {
      if (!minimalStyle) return edge;
      const col = kind === 'output' ? '#a9781f' : '#1f7a72';
      return {
        ...edge,
        style: { ...(edge.style as any), stroke: col },
        markerEnd: edge.markerEnd ? { ...edge.markerEnd, color: col } : edge.markerEnd,
      };
    };
    return (drawnEdges as any[]).map((e) => {
      const kind = (e.data as any)?.edgeType;
      if (kind !== 'input' && kind !== 'output') {          // place edge: default renderer
        if (!lineage.active) return e;
        const on = lineage.edges!.has(e.id);
        // Bold + raise the selected lineage's containment edges; fade the rest.
        return { ...e, zIndex: on ? 11 : undefined, data: { ...e.data, _lineage: on, _dim: !on } };
      }
      e = minWire(e, kind);
      const focused = (e.data as any)?._focused === true;
      // Non-focused wire → straight `light` edge in big graphs (perf); in small
      // graphs, route it around the cards like the focused wires do.
      if (!focused) return { ...e, type: routeAroundAll ? 'floating' : 'light' };
      // Focused wire → rich floating edge, routed around the cards. No mid-span
      // label is drawn: the wire's colored endpoints — the port name on the card
      // and the named store it binds — already identify what it carries.
      return { ...e, type: 'floating' };
    });
  }, [drawnEdges, effTier, lineage, layoutMode.modeId, minimalStyle]);

  // Persist node positions on every change. The layout effect itself sets
  // node positions; we save those too so the layout is "pinned" the first
  // time a composite renders. Subsequent drags update the same store.
  useEffect(() => {
    if (NO_PERSIST) return;   // headless render: never write layouts back
    if (!compositeId || nodes.length === 0) return;
    debouncedPersistRef.current?.(compositeId, positionsFromNodes(nodes as any), layoutMode.modeId);
  }, [nodes, compositeId, layoutMode.modeId, NO_PERSIST]);

  // ("Stack stores by depth" was retired — the flow-direction switch supersedes
  // it. `depthStackLayout` remains on disk, exercised by its unit tests.)

  // "Adjust ▸ Center on this process": one-shot — its read-only stores to the
  // left, write-only to the right, read+write below, everything else parked out
  // of frame — then fit to that ego set. The nodes stay where they land.
  const handleCenterOnProcess = useCallback((procId: string) => {
    let egoIds: string[] = [];
    setNodes((ns: any[]) => {
      const { positions, egoIds: ids } = egoLayout(ns as any, edges as any, procId);
      egoIds = ids;
      if (!positions.size) return ns;
      return ns.map((n) =>
        positions.has(n.id) ? { ...n, position: positions.get(n.id)! } : n,
      );
    });
    if (egoIds.length) {
      window.setTimeout(
        () => rfRef.current?.fitView?.({
          nodes: egoIds.map((id) => ({ id })), padding: 0.25, duration: 500,
        }),
        80,
      );
    }
  }, [edges, setNodes]);

  const handleResetLayout = useCallback(() => {
    if (!compositeId) return;
    clearLayout(compositeId, layoutMode.modeId);
    // Force a re-layout by bumping a dependency. Simplest: clear nodes so the
    // layout effect sees `!state` is false but `nodes.length === 0`, then on
    // the next state-driven tick it lays out fresh. Cleaner: just toggle
    // collapsed temporarily — but the effect already re-runs whenever
    // `compositeId` changes, and we keep `compositeId` stable. So instead,
    // we directly invoke the layout pipeline here.
    (async () => {
      const isHidden = (n: any) => {
        const path: string[] = n.data?.path ?? [];
        for (let i = 1; i < path.length; i++) {
          if (collapsed.has(path.slice(0, i).join('.'))) return true;
        }
        return isHiddenByAncestor(path, hidden);
      };
      const visibleNodes = raw.nodes
        .filter((n) => !isHidden(n))
        .map((n) => {
          let d: any = n.data;
          if (collapsed.has(n.id)) d = { ...d, isCollapsed: true };
          if (minimalRef.current && n.type === 'process') d = { ...d, _minimal: true };
          return d === n.data ? n : ({ ...n, data: d } as any);
        });
      const visibleIds = new Set(visibleNodes.map((n) => n.id));
      const visibleEdges = retargetEdgesToVisible(raw.edges as any[], visibleIds);
      const { nodes: laidOut } = await layoutMode.runLayout(
        visibleNodes as any, visibleEdges as any, compositeId, LAYOUT_TIER, compactRef.current,
      );
      const laid = laidOut as any[];
      // Reuse unchanged node objects so consolidating the layout doesn't remount
      // nodes that kept their position + hidden state.
      setNodes((prev: any[]) => {
        const prevById = new Map(prev.map((n) => [n.id, n]));
        return laid.map((n) => {
          const p = prevById.get(n.id);
          if (p
            && p.position?.x === n.position?.x
            && p.position?.y === n.position?.y
            && (p.hidden ?? false) === (n.hidden ?? false)) {
            return p;
          }
          return p ? { ...p, position: n.position, data: n.data } : n;
        });
      });
      setEdges(visibleEdges as any);
      window.setTimeout(
        () => rfRef.current?.fitView?.({ padding: 0.2, duration: 400 }), 120,
      );
    })();
  }, [compositeId, state, raw, collapsed, hidden, setNodes, setEdges,
      layoutMode.modeId, layoutMode.runLayout]);

  // ---- Saved views ---------------------------------------------------------
  // A "view" snapshots the current arrangement + visibility. Capturing reads the
  // live node positions plus the collapsed/hidden selections.
  const captureCurrentView = useCallback((): View => ({
    v: 1,
    positions: positionsFromNodes(nodes as any),
    collapsed: [...collapsed],
    hidden: [...hidden],
    // Record the mode the arrangement was captured in, so applying the view
    // restores the layout it was built for.
    mode: layoutMode.modeId,
    // Record the manual detail override (Detail dropdown) — null = Auto — so a
    // saved/default view restores the level of detail it was captured at.
    detail: detailFloor,
    // Record whether repeated processes were collapsed, so the view restores it.
    collapse: collapseRedundant,
    // Record the Milner (processes → hyperedges) view.
    hyperedges: hyperedgeMode,
    // Record the per-feature Detail overrides (Detail menu).
    detailOverrides,
    // Record the node text scale (Font control).
    fontScale,
  }), [nodes, collapsed, hidden, layoutMode.modeId, detailFloor, collapseRedundant, hyperedgeMode, detailOverrides, fontScale]);

  // Copy a self-contained shareable link to the CURRENT view — the whole View
  // (positions, detail mix, collapse, font) is lz-compressed into `?view=`, so
  // the link reopens the exact arrangement anywhere, including the static
  // read-only workbench (no server needed). Unmodified, this is the default view.
  const [shareCopied, setShareCopied] = useState(false);
  const onCopyViewLink = useCallback(() => {
    const url = shareableUrl(captureCurrentView());
    const done = () => { setShareCopied(true); window.setTimeout(() => setShareCopied(false), 1800); };
    if (navigator.clipboard?.writeText) navigator.clipboard.writeText(url).then(done).catch(() => window.prompt('Copy this view link:', url));
    else window.prompt('Copy this view link:', url);
  }, [captureCurrentView]);

  // Applying a view pins its positions (via the layout store, which the layout
  // effect reads) and sets collapsed/hidden — the existing effects re-lay-out
  // and toggle visibility. Then re-fit so the saved arrangement is framed.
  const applyView = useCallback((view: View) => {
    if (!compositeId || !view) return;
    // Ask the layout effect to do a FULL apply of this view's positions on its
    // next pass — otherwise, while a topology trajectory is armed, the
    // keep-position playback branch would ignore the view (restore/apply a saved
    // view "does nothing" on a live run).
    applyingViewRef.current = true;
    // Legacy views carry no mode and resolve to the default, 'hierarchy' —
    // which is the arrangement they were captured in.
    // A view can also name a mode THIS build does not register — a `?view=`
    // link or a `.view.json` file made by a newer build, neither of which is
    // validated on the way in (normalizeView only checks it is a string). Run
    // it through the registry so an unknown id falls back to the default
    // instead of desyncing the mode <select> from state and persisting
    // positions under a phantom localStorage key.
    const viewMode = getMode(view.mode).id;
    saveLayout(compositeId, view.positions || {}, viewMode);
    // ALSO overwrite the WORKSPACE-persisted layout. The layout effect prefers
    // server positions (/api/composite-layout) over the local cache, so without
    // this a node you moved AFTER saving the default would win — "restore default"
    // would appear to do nothing. Skip under nopersist (headless render).
    if (!NO_PERSIST) {
      try {
        void fetch('/api/composite-layout', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ id: compositeId, mode: viewMode, positions: view.positions || {} }),
        });
      } catch { /* offline — localStorage is enough */ }
    }
    if (viewMode !== layoutMode.modeId) layoutMode.setModeId(viewMode);
    setCollapsed(new Set(view.collapsed || []));
    // Union the view's hidden set with the always-noise defaults (top-level
    // global_time, emitters, allocators, listeners, timing scratch). Those are
    // bookkeeping, never biology — so they must STAY hidden even when a saved or
    // bootstrapped view (captured while they were visible, e.g. hidden:[]) is
    // applied. Without this, hiding global_time never "sticks" across a reload
    // or a headless figure render — it kept reappearing.
    setHidden(new Set([...(view.hidden || []), ...defaultHiddenIds(state)]));
    // Restore the detail override (null / absent = Auto). Older views without a
    // `detail` field leave the current setting untouched? No — normalizeView
    // fills detail:null for them, so a legacy view resets to Auto, matching how
    // it actually rendered when captured (before the override existed).
    setDetailFloor((view.detail as ZoomTierId | null) ?? null);
    // Restore the collapse-repeats + Milner-hyperedge toggles (absent = off).
    setCollapseRedundant(view.collapse === true);
    setHyperedgeMode(view.hyperedges === true);
    // Restore the per-feature Detail overrides (absent = all Auto).
    setDetailOverrides({
      ports: (view.detailOverrides?.ports ?? 'auto') as PortsDetail,
      stores: (view.detailOverrides?.stores ?? 'auto') as StoresDetail,
      config: (view.detailOverrides?.config ?? 'auto') as TriDetail,
      contract: (view.detailOverrides?.contract ?? 'auto') as ContractDetail,
      symbols: ((view.detailOverrides as { symbols?: string } | undefined)?.symbols ?? 'auto') as TriDetail,
      figures: ((view.detailOverrides as { figures?: string } | undefined)?.figures ?? 'auto') as TriDetail,
      address: ((view.detailOverrides as { address?: string } | undefined)?.address ?? 'auto') as TriDetail,
    });
    // Restore the node text scale (absent = 1).
    setFontScale((view as { fontScale?: number }).fontScale ?? 1);
    window.setTimeout(() => rfRef.current?.fitView?.({ padding: 0.15, duration: 400 }), 240);
  }, [compositeId, state, layoutMode.modeId, layoutMode.setModeId]);

  // On open, apply a startup view ONCE per composite, in priority order:
  //   1. ?view=<encoded>   (ad-hoc shareable link)
  //   2. ?viewUrl=<url>    (committed view file — README-featured link)
  //   3. the saved default view for this composite (localStorage)
  //   4. the WORKSPACE default view (server) — the only one a headless figure
  //      render can see, so this is what makes renders match "Save as default".
  //  (startupViewRef is declared up top so the postMessage handler can reset it.)
  useEffect(() => {
    if (!state || !compositeId) return;
    if (startupViewRef.current === compositeId) return;
    startupViewRef.current = compositeId;
    (async () => {
      const params = new URLSearchParams(window.location.search);
      // ?fresh=1 forces a clean auto-layout: ignore ANY committed default view
      // AND saved drag positions so the graph lays out from scratch. Used by
      // `render-loom --fresh-layout` to re-render with the current layout engine
      // (e.g. after a renderer change) instead of stale saved positions.
      const fresh = params.get('fresh') === '1';
      if (fresh) freshLayoutRef.current = true;
      // Embed (?embed=1) keeps its own compact 'hierarchy' default (set in the
      // useLayoutMode initializer) — the adaptive policy below is skipped for it.
      const embed = params.get('embed') === '1';
      // Whether a saved/committed view was applied below; if not, the adaptive
      // layout policy seeds the initial mode + collapse from the graph's shape.
      let view: View | null = null;
      // ?compact=1 — a print-figure preset for BUSY multi-process composites:
      // narrow the cards, drop config/symbols/address/figures so the science
      // (name + role + governing equation) leads, and tell the layout to pack
      // tight. Individual ?cardw / ?detail / ?config params below still override.
      const compact = params.get('compact') === '1';
      if (compact) {
        compactRef.current = true;
        if (!params.get('cardw')) {
          document.documentElement.style.setProperty('--proc-card-w', '440px');
        }
        if (!params.get('detail')) setDetailFloor('contract');
        // Lead with the science; the explicit ?config/?address/?figures params
        // below still win over these compact defaults.
        setDetailOverrides((o) => ({ ...o, config: 'off', address: 'off', figures: 'off' }));
      }
      if (!fresh) {
        view = decodeView(params.get('view'));
        const viewUrl = params.get('viewUrl');
        if (!view && viewUrl) view = await fetchView(viewUrl);
        if (!view) view = getDefaultView(compositeId);
        // Static snapshot (?static=1&stateUrl=…/composite-state/<id>.json): derive
        // the committed default view URL from the state URL so the read-only loom
        // applies the author's saved positions instead of a fresh auto-layout.
        if (!view) {
          const stateUrl = params.get('stateUrl');
          if (stateUrl && stateUrl.includes('/composite-state/')) {
            view = await fetchView(stateUrl.replace('/composite-state/', '/composite-default-view/'));
          }
        }
        if (!view) {
          try {
            const r = await fetch(
              `/api/composite-default-view?id=${encodeURIComponent(compositeId)}`);
            if (r.ok) {
              const raw = (await r.json())?.view;
              if (raw) view = normalizeView(raw);
            }
          } catch { /* offline / static — no server default */ }
        }
        if (view) applyView(view);
      }
      // No saved/committed view → adaptive default: read the graph's shape and
      // pick the initial layout mode + collapse-repeats (big/wide graphs get
      // Grid + collapse so they don't render as an unreadable flat band). Only
      // seeds the initial view; the first Layout-menu interaction replaces it.
      // Skipped in embed mode; the explicit ?layout / ?collapse below still win.
      if (!view && !embed) {
        const init = chooseInitialView(state);
        layoutMode.setModeId(init.modeId);
        setCollapseRedundant(init.collapseRedundant);
      }
      // Explicit URL params OVERRIDE the applied view: a headless
      // `?hyperedges=1` / `?collapse=1` / `?detail=` render must win over a
      // default view that was saved in the opposite mode (e.g. rendering Fig 2a
      // with hyperedges from a default view saved in process mode). Applied
      // AFTER applyView, which would otherwise reset these to the view's values.
      if (params.get('hyperedges') === '1') setHyperedgeMode(true);
      if (params.get('collapse') === '1') setCollapseRedundant(true);
      const dParam = params.get('detail');
      if (dParam) setDetailFloor(dParam as ZoomTierId);
      // Node text scale from the URL (?font=1.3) — a headless render can force a
      // font size over the saved view, same as the Detail overrides above.
      const pFont = parseFloat(params.get('font') || '');
      if (pFont > 0) setFontScale(Math.min(4, Math.max(0.6, pFont)));
      // Per-feature Detail overrides from the URL (?ports= / ?config= / ?contract=)
      // so a headless render can force a specific detail mix over the saved view.
      const pPorts = params.get('ports');
      const pStores = params.get('stores');
      const pConfig = params.get('config');
      const pContract = params.get('contract');
      const pSymbols = params.get('symbols');
      const pFigures = params.get('figures');
      const pAddress = params.get('address');
      if (pPorts || pStores || pConfig || pContract || pSymbols || pFigures || pAddress) {
        setDetailOverrides((o) => ({
          ports: (['none', 'plain', 'types'].includes(pPorts || '') ? pPorts : o.ports) as PortsDetail,
          stores: (['name', 'value', 'type'].includes(pStores || '') ? pStores : o.stores) as StoresDetail,
          config: (['on', 'off'].includes(pConfig || '') ? pConfig : o.config) as TriDetail,
          contract: (['on', 'off', 'full', 'math'].includes(pContract || '') ? pContract : o.contract) as ContractDetail,
          symbols: (['on', 'off'].includes(pSymbols || '') ? pSymbols : o.symbols) as TriDetail,
          figures: (['on', 'off'].includes(pFigures || '') ? pFigures : o.figures) as TriDetail,
          address: (['on', 'off'].includes(pAddress || '') ? pAddress : o.address) as TriDetail,
        }));
      }
      // ?layout=<modeId> forces a specific layout engine (clusterGrid 'hierarchy',
      // tree 'flow-down', grid 'tree-grid', ELK 'flow-right') over the saved view's
      // mode — so a figure render can pick the packing that reads best in print.
      const pLayout = params.get('layout');
      if (pLayout && getMode(pLayout).id === pLayout) layoutMode.setModeId(pLayout);
      // ?style=minimal — a stripped bigraph-grammar figure (chapter-1 opener):
      // store NAMES + process NAMES + directed colored wires only. Everything
      // else off (port labels/types, store value + read/write counts, the
      // process meta line, config, contract, address). Implemented as a preset:
      // ports:'none' also drops the meta line (gated on show.ports), and the low
      // 'ports' detail floor keeps the store card to just its name.
      if (params.get('style') === 'minimal') {
        setMinimalStyle(true);
        minimalRef.current = true;
        setDetailFloor('ports');
        setDetailOverrides((o) => ({
          ...o, ports: 'none', stores: 'name',
          config: 'off', contract: 'off', figures: 'off', address: 'off',
        }));
      }
      // ?figure=1 — clean print figure: hide the process address. (The reads/writes
      // text is always off now, so this only needs to drop the address. Explicit
      // ?address still wins via the override merge above.)
      if (params.get('figure') === '1') {
        setDetailOverrides((o) => ({ ...o, address: 'off' }));
      }
    })();
  }, [state, compositeId, applyView, layoutMode]);

  // Export the CURRENT layout (all nodes in their positions) to an image on a
  // WHITE background. Captures the React Flow viewport element via html-to-image,
  // framed to the full nodes bounds (not just the on-screen viewport).
  const [showExport, setShowExport] = useState(false);
  const [showNavHelp, setShowNavHelp] = useState(false);
  // While true, onlyRenderVisibleElements is disabled so the WHOLE graph (all
  // nodes AND edges) is in the DOM for html-to-image to capture. Otherwise the
  // off-viewport edges are culled and the export comes out wireless.
  const [exporting, setExporting] = useState(false);
  const exportImage = useCallback(async (format: 'png' | 'svg' | 'pdf') => {
    setShowExport(false);
    if (nodes.length === 0) return;
    setExporting(true);  // render everything, then wait for React Flow to paint
    await awaitExportSettle();
    try {
      const el = canvasWrapRef.current?.querySelector('.react-flow__viewport') as HTMLElement | null;
      if (!el) return;
      // Frame the VISIBLE nodes only. getNodesBounds does not honour the
      // `hidden` flag (fitView does), so exporting the raw node list padded the
      // image with the empty rectangle of whatever is toggled off — e.g. in
      // process-column mode the hidden bookkeeping band's ~2,096px tail. Fall
      // back to everything if the user hid literally the whole graph.
      const framed = (nodes as any[]).filter((n) => !n.hidden);
      const rawBounds = getNodesBounds((framed.length ? framed : nodes) as any);
      // Extra horizontal room so side wire-loops — which bow out past the node
      // bounds toward the canvas edge — never clip in the exported figure.
      const HPAD = 72;
      const bounds = { ...rawBounds, x: rawBounds.x - HPAD, width: rawBounds.width + HPAD * 2 };
      const PAD = 60, MAX = 6000;
      const rawW = bounds.width + PAD * 2, rawH = bounds.height + PAD * 2;
      // Longest-side clamp (both formats).
      let scale = Math.min(1, MAX / Math.max(rawW, rawH, 1));
      // Raster (png/pdf) additionally must fit the browser's canvas AREA limit.
      // Safari caps a canvas at ~16.78M px² — far below Chrome — so at
      // pixelRatio 2 a tall graph needs a 12000×N canvas that silently returns
      // BLANK. That's why png + pdf (pdf rasterizes via png) broke here while svg
      // (vector, no canvas) worked. Clamp so (w·pr)·(h·pr) stays Safari-safe.
      const PIXEL_RATIO = 2;
      if (format !== 'svg') {
        const RASTER_AREA_CAP = 16_000_000;
        const areaScale = Math.sqrt(
          RASTER_AREA_CAP / Math.max(1, rawW * rawH * PIXEL_RATIO * PIXEL_RATIO));
        scale = Math.min(scale, areaScale);
      }
      const w = Math.max(1, Math.ceil(rawW * scale)), h = Math.max(1, Math.ceil(rawH * scale));
      const vp = getViewportForBounds(bounds, w, h, 0.02, 4, 0.08);
      const style = {
        width: `${w}px`, height: `${h}px`,
        transform: `translate(${vp.x}px, ${vp.y}px) scale(${vp.zoom})`,
      };
      const baseName = (name || compositeId || 'composite').replace(/[^\w.-]+/g, '_');
      const grab = (url: string, ext: string) => {
        const a = document.createElement('a');
        a.href = url; a.download = `${baseName}.${ext}`; a.click();
      };
      // Pre-embed @font-face fonts (incl. KaTeX's math fonts) as data URIs so
      // the SVG-foreignObject rasterization has the glyphs — otherwise typeset
      // equations export as empty boxes (only the font-independent fraction
      // rules survive). Best-effort: a fetch failure just falls back to the
      // exporter's own embedding.
      const fontEmbedCSS = await getFontEmbedCSS(el).catch(() => undefined);
      if (format === 'svg') {
        // Re-encode the SVG as a proper UTF-8 blob with an XML prolog. The
        // data-URL html-to-image returns can be read back as Latin-1 by a
        // standalone .svg viewer, mojibake-ing every unicode math symbol
        // (∂, ∇, λ, −, —, ·). A UTF-8 blob + `encoding="UTF-8"` fixes it.
        const dataUrl = await toSvg(el, { backgroundColor: exportBg, width: w, height: h, style, fontEmbedCSS });
        const svgText = decodeURIComponent(dataUrl.slice(dataUrl.indexOf(',') + 1));
        const withProlog = svgText.startsWith('<?xml')
          ? svgText
          : '<?xml version="1.0" encoding="UTF-8"?>\n' + svgText;
        const blobUrl = URL.createObjectURL(
          new Blob([withProlog], { type: 'image/svg+xml;charset=utf-8' }),
        );
        grab(blobUrl, 'svg');
        setTimeout(() => URL.revokeObjectURL(blobUrl), 2000);
      } else {
        const rasterOpts = { backgroundColor: exportBg, width: w, height: h, style, pixelRatio: PIXEL_RATIO, fontEmbedCSS };
        // Safari rasterizes the FIRST html-to-image capture with the embedded
        // web fonts not yet applied — typeset equations come out as empty boxes
        // (only the fraction rule survives) even though the fonts are embedded.
        // A throwaway warm-up capture primes the font application so the real
        // render has the glyphs; a no-op cost on browsers that don't need it.
        try { await toPng(el, rasterOpts); } catch { /* prime only */ }
        const png = await toPng(el, rasterOpts);
        if (format === 'png') {
          // Download via a Blob URL rather than the multi-MB data: URL directly
          // — large data-URL downloads are unreliable in some browsers (the
          // SVG and PDF paths already go through blobs).
          const blob = await (await fetch(png)).blob();
          const blobUrl = URL.createObjectURL(blob);
          grab(blobUrl, 'png');
          setTimeout(() => URL.revokeObjectURL(blobUrl), 2000);
        } else {
          const { jsPDF } = await import('jspdf');
          const pdf = new jsPDF({ orientation: w >= h ? 'landscape' : 'portrait', unit: 'px', format: [w, h] });
          pdf.addImage(png, 'PNG', 0, 0, w, h);
          pdf.save(`${baseName}.pdf`);
        }
      }
    } catch (err) {
      console.error('[bigraph-loom] export failed', err);
    } finally {
      setExporting(false);
    }
  }, [nodes, name, compositeId]);

  // Headless export hook: returns the SVG string directly (no download), so a
  // renderer (playwright) can grab it via page.evaluate() — blob-URL downloads
  // are unreliable to capture headlessly. Same framing/font-embedding as the
  // Download → svg path. Returns null if the graph has not rendered yet.
  useEffect(() => {
    // Toggle clean-layout mode for the snapshot-series export (ExploreRunBar).
    (window as any).__loomSetFreshLayout = (b: boolean) => { freshLayoutRef.current = !!b; };
    (window as any).__loomExportSvg = async (): Promise<string | null> => {
      if (nodes.length === 0) return null;
      setExporting(true);
      await awaitExportSettle();
      try {
        const el = canvasWrapRef.current?.querySelector('.react-flow__viewport') as HTMLElement | null;
        if (!el) return null;
        const framed = (nodes as any[]).filter((n) => !n.hidden);
        const rawBounds = getNodesBounds((framed.length ? framed : nodes) as any);
        // Extra horizontal room so side wire-loops — which bow out past the node
        // bounds toward the canvas edge — never clip in the exported figure.
        const HPAD = 72;
        const bounds = { ...rawBounds, x: rawBounds.x - HPAD, width: rawBounds.width + HPAD * 2 };
        const PAD = 60, MAX = 6000;
        const rawW = bounds.width + PAD * 2, rawH = bounds.height + PAD * 2;
        const scale = Math.min(1, MAX / Math.max(rawW, rawH, 1));
        const w = Math.max(1, Math.ceil(rawW * scale)), h = Math.max(1, Math.ceil(rawH * scale));
        const vp = getViewportForBounds(bounds, w, h, 0.02, 4, 0.08);
        const style = { width: `${w}px`, height: `${h}px`, transform: `translate(${vp.x}px, ${vp.y}px) scale(${vp.zoom})` };
        const fontEmbedCSS = await getFontEmbedCSS(el).catch(() => undefined);
        const dataUrl = await toSvg(el, { backgroundColor: exportBg, width: w, height: h, style, fontEmbedCSS });
        const svgText = decodeURIComponent(dataUrl.slice(dataUrl.indexOf(',') + 1));
        return svgText.startsWith('<?xml') ? svgText : '<?xml version="1.0" encoding="UTF-8"?>\n' + svgText;
      } catch (err) {
        console.error('[bigraph-loom] __loomExportSvg failed', err);
        return null;
      } finally {
        setExporting(false);
      }
    };
    // PNG twin of __loomExportSvg — same framing/font-embedding, rasterised via
    // toPng at 2× so a headless renderer can emit a .png alongside the .svg.
    // Returns a `data:image/png;base64,…` URL (or null if not yet rendered).
    (window as any).__loomExportPng = async (): Promise<string | null> => {
      if (nodes.length === 0) return null;
      setExporting(true);
      await awaitExportSettle();
      try {
        const el = canvasWrapRef.current?.querySelector('.react-flow__viewport') as HTMLElement | null;
        if (!el) return null;
        const framed = (nodes as any[]).filter((n) => !n.hidden);
        const rawBounds = getNodesBounds((framed.length ? framed : nodes) as any);
        // Extra horizontal room so side wire-loops — which bow out past the node
        // bounds toward the canvas edge — never clip in the exported figure.
        const HPAD = 72;
        const bounds = { ...rawBounds, x: rawBounds.x - HPAD, width: rawBounds.width + HPAD * 2 };
        const PAD = 60, MAX = 6000;
        const rawW = bounds.width + PAD * 2, rawH = bounds.height + PAD * 2;
        const scale = Math.min(1, MAX / Math.max(rawW, rawH, 1));
        const w = Math.max(1, Math.ceil(rawW * scale)), h = Math.max(1, Math.ceil(rawH * scale));
        const vp = getViewportForBounds(bounds, w, h, 0.02, 4, 0.08);
        const style = { width: `${w}px`, height: `${h}px`, transform: `translate(${vp.x}px, ${vp.y}px) scale(${vp.zoom})` };
        const fontEmbedCSS = await getFontEmbedCSS(el).catch(() => undefined);
        return await toPng(el, { backgroundColor: exportBg, width: w, height: h, style, pixelRatio: 2, fontEmbedCSS });
      } catch (err) {
        console.error('[bigraph-loom] __loomExportPng failed', err);
        return null;
      } finally {
        setExporting(false);
      }
    };
  }, [nodes]);

  const handleNodeClick = useCallback((ev: any, node: any) => {
    const payload = {
      path: node.data?.path ?? [],
      kind: node.type as 'store' | 'process',
      details: node.data ?? {},
    };
    setSelection(payload);
    postInspect(payload);
    // Shift/⌘-click PINS (accumulates), so two processes' wiring can be held on
    // screen and compared. A plain click LOCKS: it selects (drives the Inspector),
    // persistently highlights the node's wiring at any zoom, and — via the reveal
    // nonce below — ensures the Inspector panel is visible. Clicking another node
    // switches the lock; clicking empty canvas unlocks (see handlePaneClick).
    if (ev?.shiftKey || ev?.metaKey) {
      focus.togglePin(node.id);
    } else {
      focus.lock(node.id);
      setInspectorReveal((n) => n + 1);
    }
  }, [focus.lock, focus.togglePin]);

  // Hovering reveals a node's wiring in modes that cull edges; leaving hides it
  // again unless the node is also selected or pinned.
  const handleNodeMouseEnter = useCallback(
    (_: any, node: any) => focus.hover(node.id), [focus.hover]);
  const handleNodeMouseLeave = useCallback(() => focus.hover(null), [focus.hover]);
  // Clicking empty canvas UNLOCKS: drops the lock + selection (comparison pins
  // survive) — the way back to the clean, structure-only view.
  const handlePaneClick = useCallback(() => focus.lock(null), [focus.lock]);

  // Shift-held drag = axis lock: constrain movement to pure horizontal or pure
  // vertical from the drag origin (whichever the pointer has moved further).
  // We snapshot the start position(s) of every node in the drag (the dragged
  // node plus any co-selected nodes move together) and, while Shift is held,
  // re-pin the off-axis coordinate to its start value on each drag tick.
  const dragStartRef = useRef<Map<string, { x: number; y: number }>>(new Map());
  const handleNodeDragStart = useCallback((_ev: any, _node: any, dragged: any[]) => {
    const m = new Map<string, { x: number; y: number }>();
    for (const n of dragged ?? []) m.set(n.id, { x: n.position.x, y: n.position.y });
    dragStartRef.current = m;
  }, []);
  const handleNodeDrag = useCallback((ev: any, _node: any, dragged: any[]) => {
    if (!ev?.shiftKey) return;
    const starts = dragStartRef.current;
    const group = dragged ?? [];
    // Decide the lock axis from the leader's total displacement.
    const lead = group[0];
    const s0 = lead && starts.get(lead.id);
    if (!lead || !s0) return;
    const horizontal = Math.abs(lead.position.x - s0.x) >= Math.abs(lead.position.y - s0.y);
    rfRef.current?.setNodes?.((ns: any[]) => ns.map((n) => {
      const s = starts.get(n.id);
      if (!s) return n;
      return horizontal
        ? { ...n, position: { x: n.position.x, y: s.y } }
        : { ...n, position: { x: s.x, y: n.position.y } };
    }));
  }, []);

  // Jump the canvas to a process picked in the rail, matching handleResetLayout's
  // deterministic setCenter (with a clamped zoom). setCenter frames the node so
  // the edge-culling reveal of its wiring is actually on screen.
  const handleRailNavigate = useCallback((id: string) => {
    const n = nodes.find((x) => x.id === id);
    const inst = rfRef.current;
    if (!n || !inst) return;
    const zoom = Math.max(0.05, Math.min(1.2, inst.getZoom?.() ?? 1));
    inst.setCenter?.(n.position.x + 110, n.position.y + 30, { zoom, duration: 300 });
  }, [nodes]);

  // Keep the ROOT composite id/name current while at the top level, so drill-in
  // (which repoints compositeId/name at the inner view) can always resolve back
  // to the real generator for /api/composite-inner-state.
  useEffect(() => {
    if (drillHops.length === 0) {
      rootIdRef.current = compositeId;
      rootNameRef.current = name;
    }
  }, [compositeId, name, drillHops.length]);

  // Apply a freshly-fetched composite state (an inner drill target, or the root
  // when popping back) to the canvas — resetting the derived view sets + focus
  // exactly like a fresh composite load.
  const applyLoadedState = useCallback((st: any) => {
    setState(st);
    setCollapsed(defaultCollapsedIds(st));
    setHidden(defaultHiddenIds(st));
    const seeded = initialEmitSet(st);
    setEmitSet(seeded);
    postEmitChanged([...seeded].sort());
    focus.clear();
    setTrajectory(null);
    setVizHtml(null);
    setActiveRunId(null);
    setDownloadable(false);
    setRunStatus(null);
    setRunFailed(false);
    setRunError(null);
  }, [focus]);

  // Drill INTO a Composite Process: fetch its inner composite and show it in
  // place, pushing a breadcrumb. Recursive — the inner view's own Composite
  // Processes are flagged too, so it works all the way down.
  const drillInto = useCallback(async (node: any) => {
    const data = node?.data as ProcessNodeData | undefined;
    if (!data?.isCompositeProcess) return;
    const root = rootIdRef.current;
    if (!root) return;
    const newHops = [...drillHops, data.path];
    try {
      const res = await fetchInnerComposite(root, newHops, overrides);
      if (!res?.state) return;
      applyLoadedState(res.state);
      setDrillHops(newHops);
      setDrillCrumbs(
        res.crumbs && res.crumbs.length === newHops.length
          ? res.crumbs
          : [...drillCrumbs, data.label],
      );
      // Synthetic id so layout persistence / saved views are scoped per level.
      setCompositeId(root + ' ▸ ' + newHops.map((h) => h.join('.')).join(' ▸ '));
      setName(data.label);
      setTab('wiring');
      // Open (or focus) a persistent tab for this drilled composite.
      const key = newHops.map((h) => h.join('.')).join('▸');
      setOpenTabs((ts) => (ts.some((t) => t.key === key) ? ts : [...ts, { key, name: data.label, hops: newHops }]));
      setActiveTabKey(key);
    } catch (e) {
      console.error('[bigraph-loom] drill failed', e);
    }
  }, [drillHops, drillCrumbs, applyLoadedState, overrides]);

  // Switch to a drill tab (hops:[] = the root "Super-sim"). Re-fetches that
  // level so the shown state stays consistent (cached server-side).
  const selectTab = useCallback(async (tab: DrillTab) => {
    const root = rootIdRef.current;
    if (!root) return;
    try {
      if (!tab.hops.length) {
        // Re-fetch the ROOT WITH overrides so switching back to the root tab
        // restores the config-applied top-level view (e.g. the batch's
        // batch_runner), not the bare default composite.
        const ov = (overrides && Object.keys(overrides).length)
          ? '&overrides=' + encodeURIComponent(JSON.stringify(overrides)) : '';
        const r = await fetch('/api/composite-state?ref=' + encodeURIComponent(root) + ov);
        const data = await r.json();
        const st = (data && typeof data === 'object' && 'state' in data) ? data.state : data;
        if (!st) return;
        applyLoadedState(st);
        setDrillHops([]);
        setDrillCrumbs([]);
        setCompositeId(root);
        setName(rootNameRef.current);
      } else {
        const res = await fetchInnerComposite(root, tab.hops, overrides);
        if (!res?.state) return;
        applyLoadedState(res.state);
        setDrillHops(tab.hops);
        setDrillCrumbs(res.crumbs && res.crumbs.length === tab.hops.length ? res.crumbs : tab.hops.map(() => tab.name));
        setCompositeId(root + ' ▸ ' + tab.hops.map((h) => h.join('.')).join(' ▸ '));
        setName(tab.name);
      }
      setActiveTabKey(tab.key);
      setTab('wiring');
    } catch (e) {
      console.error('[bigraph-loom] tab switch failed', e);
    }
  }, [applyLoadedState, overrides]);

  // Close a drill tab; if it was active, fall back to the root "Super-sim".
  const closeTab = useCallback((key: string, e: { stopPropagation: () => void }) => {
    e.stopPropagation();
    setOpenTabs((ts) => ts.filter((t) => t.key !== key));
    setActiveTabKey((cur) => {
      if (cur !== key) return cur;
      void selectTab({ key: '', name: rootNameRef.current || 'Super-sim', hops: [] });
      return '';
    });
  }, [selectTab]);

  // Keep the inner-composite previews resolving with the CURRENT applied config
  // (n_generations>1 → the batch_runner exists to drill into), not the bare
  // default composite — otherwise the preview fetches a root without that node
  // and hangs on "building inner model…".
  useEffect(() => {
    setInnerCompositeOverrides(overrides);
  }, [overrides]);

  // Prefetch every Composite Process's inner composite in the BACKGROUND as soon
  // as the composite loads, so its in-card mini-map renders instantly when the
  // user zooms in (no "building…" flash). Deferred + best-effort; the env worker
  // is serial so these just queue. Re-runs per composite / drill level / config.
  useEffect(() => {
    if (STATIC) return;
    const root = drillHops.length === 0 ? compositeId : rootIdRef.current;
    if (!root) return;
    const comps = (raw.nodes as any[]).filter(
      (n) => n.type === 'process' && n.data?.isCompositeProcess,
    );
    if (!comps.length) return;
    const t = window.setTimeout(() => {
      for (const n of comps) prefetchInner(root, [...drillHops, n.data.path], overrides);
    }, 400);
    return () => clearTimeout(t);
  }, [raw, compositeId, drillHops, STATIC, overrides]);

  const handleNodeDoubleClick = useCallback((_: any, node: any) => {
    // A Composite Process drills into its inner composite (all the way down).
    if (node.type === 'process' && (node.data as any)?.isCompositeProcess) {
      drillInto(node);
      return;
    }
    // A group store (synthesized container node) toggles collapse.
    if ((node.data as any)?.isGroup) {
      setCollapsed((prev) => {
        const next = new Set(prev);
        if (next.has(node.id)) next.delete(node.id);
        else next.add(node.id);
        return next;
      });
      return;
    }
    // Any other PROCESS: double-click blows it up to full detail + full size for
    // the current tier (single click only selects, keeping the compact card for
    // easy dragging/arrangement). Double-clicking again collapses it back.
    if (node.type === 'process') focus.toggleKeepOpen(node.id);
  }, [drillInto, focus.toggleKeepOpen]);

  const handleApplied = useCallback(
    (newOverrides: Record<string, unknown>, newState: unknown) => {
      setOverrides(newOverrides);
      setState(newState);
    },
    [setState],
  );

  // All nodes (pre-visibility-filter) for the sidebar Processes/Nodes lists, so
  // hidden nodes can still be listed and re-shown. The graph itself renders the
  // filtered `nodes` array. Derived from the single `raw` walk above.
  const allNodes = raw.nodes;
  // Top-level store nodes are the emit candidates the run-bar's emit chip toggles.
  const emitCandidates = useMemo(
    () => (allNodes as any[])
      .filter((n) => n.type === 'store' && Array.isArray(n.data?.path) && n.data.path.length === 1)
      .map((n) => n.id as string),
    [allNodes],
  );
  const toggleEmit = useCallback((key: string) => {
    setEmitSet((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key); else next.add(key);
      postEmitChanged([...next].sort());
      return next;
    });
  }, [setEmitSet]);

  // Run kind: a TEMPORAL composite has ≥1 time-driven Process (runs forward over
  // time on its own timestep) → Setup&Run offers a Duration. A WORKFLOW composite
  // is a Step network only (each Step runs when its inputs are ready) → it just
  // "Run"s once, no duration. Detected from the node inventory; defaults to
  // temporal when there's nothing to judge yet.
  const runKind: 'temporal' | 'workflow' = useMemo(() => {
    const hasProcess = allNodes.some((n) => n.type === 'process');
    const hasStep = allNodes.some((n) => n.type === 'step');
    return hasProcess ? 'temporal' : (hasStep ? 'workflow' : 'temporal');
  }, [allNodes]);

  const toggleHidden = useCallback((id: string) => {
    setHidden((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);

  const showAll = useCallback((kind: 'process' | 'store') => {
    setHidden((prev) => {
      const ids = new Set(
        allNodes.filter((n) => n.type === kind).map((n) => n.id),
      );
      const next = new Set([...prev].filter((id) => !ids.has(id)));
      return next;
    });
    // Stores also UNFOLD: clear the viewer's collapse set so the whole store
    // hierarchy expands at once (the Nodes tree's "Show all" = show + unfold).
    if (kind === 'store') setCollapsed(new Set());
  }, [allNodes]);

  // Fold/unfold a group store on the canvas from the Nodes tree (caret /
  // check-to-unfold). Idempotent: returns the same set when nothing changes.
  const setNodeCollapsed = useCallback((id: string, val: boolean) => {
    setCollapsed((prev) => {
      if (val ? prev.has(id) : !prev.has(id)) return prev;
      const next = new Set(prev);
      if (val) next.add(id); else next.delete(id);
      return next;
    });
  }, []);

  // Reveal a node's PATH: show the node and unhide + unfold its ancestors, but
  // leave siblings untouched — checking `DNA` shows DNA (and molecules > cell >
  // …) while mRNA/protein stay hidden. Off-path children of a NEWLY-revealed
  // ancestor are hidden so unfolding it doesn't dump every sibling into view;
  // ancestors already open keep their visible children. A checked GROUP also
  // unfolds so its own children appear.
  const revealPath = useCallback((nodeId: string) => {
    const childrenByParent = new Map<string, string[]>();
    for (const n of allNodes) {
      const path: string[] = n.data?.path ?? [];
      if (path.length < 1) continue;
      const parent = path.slice(0, -1).join('.');
      if (!parent) continue;                       // top-level: parent is root
      const list = childrenByParent.get(parent) ?? [];
      list.push(path.join('.'));
      childrenByParent.set(parent, list);
    }
    const parts = nodeId.split('.');
    const onPath = new Set<string>();
    for (let i = 1; i <= parts.length; i++) onPath.add(parts.slice(0, i).join('.'));

    const nextHidden = new Set(hidden);
    const nextCollapsed = new Set(collapsed);
    nextHidden.delete(nodeId);
    for (let i = 1; i < parts.length; i++) {
      const anc = parts.slice(0, i).join('.');
      const wasFolded = collapsed.has(anc) || hidden.has(anc);   // not currently showing children
      nextHidden.delete(anc);
      nextCollapsed.delete(anc);
      if (wasFolded) {
        for (const c of childrenByParent.get(anc) ?? []) {
          if (!onPath.has(c)) nextHidden.add(c);
        }
      }
    }
    // A checked group unfolds so its own children render (siblings-of-children
    // are all its children → all shown, which is the "unfold this branch" case).
    if (childrenByParent.has(nodeId)) nextCollapsed.delete(nodeId);
    setHidden(nextHidden);
    setCollapsed(nextCollapsed);
  }, [allNodes, hidden, collapsed]);

  // The three dockable panels around the canvas. Process starts LEFT; Inspector
  // and Nodes stack on the RIGHT. `render` closes over the latest props so each
  // panel always sees current selection / hidden / focus. Rebuilt when any of
  // those inputs change identity — the DockContainer just calls render().
  const dockPanels: DockPanelSpec[] = useMemo(() => ([
    {
      id: 'config',
      title: 'Configure & Inputs',
      defaultSide: 'left',
      // In the card embed (registry / study surfaces) the composite WIRING is the
      // focus, so the config panel starts collapsed to a slim left tab and the
      // graph canvas gets the full width — one click reopens it. Standalone /
      // popout (hideHeader=false) keep config open, where configuring+running leads.
      defaultCollapsed: hideHeader,
      render: () => (
        <ConfigPanel
          compositeId={compositeId}
          parameters={parameters}
          overrides={overrides}
          readOnly={STATIC}
          onApplied={handleApplied}
          state={state}
          onInputsApplied={(s) => setState(s)}
        />
      ),
    },
    {
      id: 'process',
      title: 'Processes',
      defaultSide: 'right',
      defaultCollapsed: true,
      render: () => (
        <ProcessPanel
          nodes={allNodes}
          focus={focus}
          onNavigate={handleRailNavigate}
          hidden={hidden}
          onToggleHidden={toggleHidden}
          onShowAll={showAll}
          rootId={drillHops.length === 0 ? compositeId : rootIdRef.current}
          hopsPrefix={drillHops}
        />
      ),
    },
    {
      id: 'inspector',
      title: 'Inspector',
      defaultSide: 'right',
      defaultCollapsed: true,
      render: () => (
        <InspectorPanel
          selection={selection}
          // The selected node is "locked" when it is the focus lock target
          // (node id = dotted path). Drives the lock chip in the header.
          locked={!!focus.locked && focus.locked === (selection?.path.join('.') ?? null)}
        />
      ),
    },
    {
      id: 'nodes',
      title: 'Nodes',
      defaultSide: 'right',
      defaultCollapsed: true,
      render: () => (
        <NodesPanel
          nodes={allNodes}
          hidden={hidden}
          onToggleHidden={toggleHidden}
          onShowAll={showAll}
          collapsedGroups={collapsed}
          onSetCollapsed={setNodeCollapsed}
          onRevealPath={revealPath}
          selectedId={selection?.kind === 'store' ? (selection.path.join('.') || '<root>') : null}
          revealNonce={inspectorReveal}
        />
      ),
    },
  ] as DockPanelSpec[]).filter((p) => !embed && !(chromeless && p.id === 'config')), [allNodes, focus, handleRailNavigate, hidden, toggleHidden, showAll, collapsed, setNodeCollapsed, revealPath, selection, inspectorReveal,
      compositeId, parameters, overrides, handleApplied, STATIC, chromeless, embed, state, setState]);

  if (!state) {
    if (loadError) {
      // A stale-cache / build failure surfaces the message so the rebuild path is
      // clear, and offers a Retry that re-triggers the composite-state fetch.
      const cacheHint = /cache/i.test(loadError) && /stale|unversioned/i.test(loadError);
      return (
        <div style={{ padding: 24, fontFamily: 'system-ui', maxWidth: 680 }}>
          <h3 style={{ margin: '0 0 8px' }}>⚠ Composite build failed</h3>
          <p style={{ color: '#334155', margin: '0 0 12px' }}>
            {compositeId
              ? <>Couldn’t build <code>{compositeId}</code>.</>
              : 'Couldn’t build this composite.'}
          </p>
          <pre style={{
            whiteSpace: 'pre-wrap', wordBreak: 'break-word', background: '#fef2f2',
            border: '1px solid #fecaca', color: '#991b1b', borderRadius: 6,
            padding: '10px 12px', fontSize: 12, margin: '0 0 12px',
          }}>{loadError}</pre>
          {cacheHint && (
            <p style={{ color: '#64748b', fontSize: 12, margin: '0 0 12px' }}>
              The ParCa cache (<code>out/cache</code>) is missing or built from
              different source. Rebuild it for this workspace, then Retry.
            </p>
          )}
          <button
            onClick={() => { setLoadError(null); setRetryTick((t) => t + 1); }}
            style={{
              fontFamily: 'system-ui', fontSize: 13, padding: '6px 14px',
              border: '1px solid #cbd5e1', borderRadius: 6, background: '#fff',
              color: '#334155', cursor: 'pointer',
            }}
          >Retry</button>
        </div>
      );
    }
    return (
      <div style={{ padding: 24, fontFamily: 'system-ui' }}>
        <h3>bigraph-loom</h3>
        <p style={{ color: '#666' }}>
          {compositeId ? `Loading composite "${compositeId}"…` : 'Waiting for composite data…'}
        </p>
        {compositeId && (
          <p style={{ color: '#888', fontSize: 12 }}>
            Fetching from <code>/api/composite-state?ref={compositeId}</code>.
            If this hangs, the dashboard server may be unreachable.
          </p>
        )}
        {!compositeId && (
          <p style={{ color: '#888', fontSize: 12 }}>
            Embed this page and post a <code>composite:load</code> message,
            or open with <code>?id=&lt;ref&gt;</code>.
          </p>
        )}
      </div>
    );
  }

  // All tabs are available in static mode too. Setup & Run renders read-only
  // (form visible, Run/Preview disabled); Results/Visualizations show a
  // read-only empty state (no run data in the snapshot).
  // The loom is a self-contained, pop-out-able STACKED SURFACE — no workbench
  // tab chrome. The bigraph leads (always visible); Configure/Inputs is the side
  // panel, Run/Step the bottom bar, and Outputs a docked panel below. Other apps
  // can embed this same surface standalone. (`tab` stays 'wiring' internally.)
  // Full-viewer top tab strip: Graph · Outputs · Wiring · JSON. A run/viz result
  // badges the Outputs tab so a result is noticed from any tab.
  const viewTabs: ViewTabSpec[] = [
    { id: 'graph', label: 'Graph' },
    { id: 'outputs', label: 'Outputs', badge: (trajectory !== null || vizHtml !== null) ? 'run ready' : undefined },
    { id: 'wiring', label: 'Wiring' },
    { id: 'json', label: 'JSON' },
  ];

  // Playback transport for a completed run's trajectory. Hoisted to component
  // scope so BOTH the bottom run bar (default layout) and the top run bar
  // (full-viewer) can fold it in — in full-viewer it animates the graph, so it
  // shows only on the Graph tab (graphCollapsed gates it off elsewhere).
  const transport = (frameIdx !== null && trajectory && trajectory.length > 1) ? {
    frameIdx,
    frameCount: trajectory.length,
    frameTime: trajectory[frameIdx]?.time,
    frameTimes: trajectory.map((r) => r.time),
    playing,
    onPrev: () => { setPlaying(false); setFrameIdx((i) => Math.max(0, (i ?? 0) - 1)); },
    onNext: () => { setPlaying(false); setFrameIdx((i) => Math.min(trajectory.length - 1, (i ?? 0) + 1)); },
    onToggle: () => setPlaying((p) => !p),
    onScrub: (i: number) => { setPlaying(false); setFrameIdx(i); },
    onExit: exitPlayback,
  } : null;

  return (
    <ReactFlowProvider>
      <div
        ref={attachSurfaceRoot}
        style={{
          display: 'flex', flexDirection: 'column', width: '100vw',
          // Card embed (?header=off): content-height so the surface grows the
          // embedding iframe downward. Everywhere else: fill the viewport.
          height: hideHeader ? 'auto' : '100vh',
          minHeight: hideHeader ? 0 : undefined,
        }}
      >
        {/* Composite top bar: name · id · library · counts, with an expandable
            description and a minimize toggle. The full workbench card supplies
            its own header, so the card embed (header=off) hides this one. */}
        {!chromeless && !hideHeader && (name || compositeId) && (
          <CompositeInfo
            name={name}
            description={description}
            compositeId={compositeId}
            library={library}
            nProcesses={state && typeof state === 'object'
              ? Object.values(state as Record<string, unknown>).filter(
                (v) => v && typeof v === 'object'
                  && ((v as { _type?: string })._type === 'process'
                    || (v as { _type?: string })._type === 'step')).length
              : undefined}
            nParams={Object.keys(parameters).length || undefined}
            onShare={onCopyViewLink}
            shareCopied={shareCopied}
            onDownloadJson={(!fullViewer && state) ? downloadCompositeJson : undefined}
            onOpenWorkbench={(!fullViewer && compositeId) ? openInWorkbench : undefined}
            actionsSlot={fullViewer ? (
              <>
                <button type="button" className="cinfobar-btn" onClick={() => setMainTab('wiring')}
                  title="Open the wiring audit">§ Wiring</button>
                <button type="button" className="cinfobar-btn" onClick={() => setMainTab('json')}
                  title="View the resolved composite JSON">{'{ } JSON'}</button>
                <button type="button" className="cinfobar-btn" onClick={onOpenCode}
                  title="View / edit this composite's source">{'</> Code'}</button>
              </>
            ) : undefined}
          />
        )}
        {fullViewer && (
          <ViewTabs active={mainTab} tabs={viewTabs} onSelect={setMainTab} />
        )}
        {/* Run control on top (full-viewer): the real ExploreRunBar, relocated
            from the bottom stack so Run · Duration · emit live above the body. */}
        {fullViewer && (
          <ExploreRunBar
            compositeId={compositeId}
            overrides={overrides}
            emitSet={emitSet}
            runContext={runContext}
            defaultSteps={defaultSteps}
            runKind={runKind}
            readOnly={STATIC}
            onTrajectory={setTrajectory}
            onVizHtml={setVizHtml}
            onCompleted={() => { setMainTab('outputs'); }}
            onRunState={(s) => { setActiveRunId(s.runId); setDownloadable(s.downloadable); setRunStatus(s.status ?? null); setRunFailed(s.status === 'failed' || s.status === 'orphaned'); setRunError(s.error ?? null); }}
            emitCandidates={emitCandidates}
            onToggleEmit={toggleEmit}
            captureState={captureFrameState}
            onViewState={viewSavedState}
            transport={transport}
            graphCollapsed={mainTab !== 'graph'}
          />
        )}
        <div style={hideHeader
          ? { flex: '0 0 auto', minHeight: 0, position: 'relative' }
          : { flex: 1, minHeight: 0, position: 'relative' }}>
          {/* Full-viewer alt-tab body (Outputs · Wiring · JSON): placeholders here,
              filled in later tasks. The graph surface below stays MOUNTED (just
              hidden) so React Flow keeps its layout/zoom across tab switches. */}
          {fullViewer && mainTab !== 'graph' && (
            <div
              data-testid="loom-view-body"
              data-tab={mainTab}
              className="loom-view-body"
              style={{ position: 'absolute', inset: 0, overflow: 'auto', background: '#fff' }}
            >
              {mainTab === 'outputs' && (
                <OutputsPanel
                  trajectory={trajectory}
                  vizHtml={vizHtml}
                  hasRun={trajectory !== null || vizHtml !== null}
                  runId={activeRunId}
                  downloadable={downloadable}
                  readOnly={STATIC}
                  baseName={compositeId ? compositeId.split('.').pop() : (name || 'composite')}
                  declaredViz={declaredViz}
                  isRunning={runStatus === 'running' || runStatus === 'queued'
                    || (runStatus == null && activeRunId != null && vizHtml == null)}
                  runStatus={runStatus}
                  runFailed={runFailed}
                  runError={runError}
                />
              )}
              {mainTab === 'wiring' && (
                <WiringAuditPanel compositeId={compositeId} overrides={overrides} readOnly={STATIC} />
              )}
              {mainTab === 'json' && (
                <JsonSpecPanel value={{ name, description, parameters, state }} />
              )}
            </div>
          )}
          {/* The bigraph surface — always rendered (no tab chrome). In the card
              embed it flows in normal document order (content-height); elsewhere
              it absolutely fills the viewport. In full-viewer it stays mounted but
              hidden when another tab is active. */}
          <div style={hideHeader ? {
            position: 'relative',
            display: 'flex',
            flexDirection: 'column',
          } : {
            position: 'absolute', inset: 0,
            display: (fullViewer && mainTab !== 'graph') ? 'none' : 'flex',
            flexDirection: 'column',
          }}>
            {/* Drill tabs: Super-sim + each opened inner composite (× to close).
                Shown once you've drilled in; visible even in chromeless embeds. */}
            {openTabs.length > 0 && (
              <div style={{
                display: 'flex', gap: 2, alignItems: 'flex-end',
                padding: '4px 8px 0', borderBottom: '1px solid #e5e7eb',
                background: '#fff', flex: '0 0 auto', overflowX: 'auto',
              }}>
                {[{ key: '', name: rootNameRef.current || 'Super-sim', hops: [] as string[][] }, ...openTabs].map((t) => {
                  const active = activeTabKey === t.key;
                  return (
                    <div
                      key={t.key || '__root'}
                      onClick={() => selectTab(t)}
                      title={t.name}
                      style={{
                        display: 'inline-flex', alignItems: 'center', gap: 6,
                        padding: '5px 11px', borderRadius: '7px 7px 0 0', cursor: 'pointer', whiteSpace: 'nowrap',
                        fontSize: 13, fontWeight: active ? 600 : 400,
                        color: active ? '#2563eb' : '#6b7280',
                        background: active ? '#eff6ff' : 'transparent',
                        border: '1px solid ' + (active ? '#bfdbfe' : 'transparent'), borderBottom: 'none',
                      }}
                    >
                      <span style={{ maxWidth: 180, overflow: 'hidden', textOverflow: 'ellipsis' }}>{t.name}</span>
                      {t.key !== '' && (
                        <span
                          onClick={(e) => closeTab(t.key, e)}
                          title="Close tab"
                          style={{ color: '#9ca3af', fontSize: 15, lineHeight: 1, cursor: 'pointer' }}
                        >×</span>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
            <EmitContext.Provider value={emitSet}>
              {/* Thin collapse bar ABOVE the viewer — mirrors the graph↔run-bar
                  grip below so a tall graph can be closed without scrolling down
                  to reach it. Click (or Enter/Space) collapses; reopening + fine
                  drag-resize stay on the bottom grip. Only while the graph is open
                  and the loom owns its layout (not chromeless embeds). */}
              {!chromeless && !fullViewer && !graphCollapsed && (
                <div
                  className="loom-graph-grip loom-graph-grip-top"
                  role="button"
                  tabIndex={0}
                  onClick={() => setGraphCollapsed(true)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setGraphCollapsed(true); }
                  }}
                  title="Collapse the graph"
                >
                  <span className="loom-graph-grip-handle" />
                  <span className="loom-graph-grip-label">⌃ collapse graph</span>
                </div>
              )}
              {/* Dock row holds the Config/Process/Inspector/Nodes panels flanking
                  the canvas; a slim run bar is pinned below so the composite can be
                  run without leaving the graph. Its height is drag-collapsible (the
                  grip below): flex:1 fills by default, a dragged pixel height
                  shrinks it, and collapsed hides it entirely so only the persistent
                  run + outputs strip remains (the "one continuous structure"). */}
              <div
                ref={graphRowRef}
                className={'loom-graph-row' + (graphCollapsed ? ' collapsed' : '')}
                style={
                  graphCollapsed
                    ? { height: 0, minHeight: 0, overflow: 'hidden', display: 'flex', flexDirection: 'row' }
                    : graphHeight != null
                      ? { height: graphHeight, minHeight: 0, overflow: 'hidden', display: 'flex', flexDirection: 'row' }
                      : { flex: 1, minHeight: 0, display: 'flex', flexDirection: 'row' }
                }
              >
              <DockContainer
                panels={dockPanels}
                expandRequest={{ id: 'inspector', nonce: inspectorReveal }}
              >
              {/* Canvas column — fills the dock center. Holds the Re-layout
                  button + ReactFlow. */}
              <div
                ref={canvasWrapRef}
                className={`loom-canvas loom-mode-${layoutMode.modeId}`}
                style={{ flex: 1, position: 'relative', minWidth: 0, ['--loom-fs' as string]: fontScale } as React.CSSProperties}
                /* Suppress the browser's default context menu over the canvas
                   (in an iframe it offered "Reload Page / Open Frame / Save to
                   Zotero …"), so right-click on a card no longer pops it. */
                onContextMenu={(e) => e.preventDefault()}
              >

                {/* Modes that cull edges start with NO wires drawn, which without
                    a word of explanation reads as a broken canvas rather than a
                    deliberate clean slate. One line, only in those modes. */}
                {culls && (
                  <div className="loom-focus-hint">
                    {activeFocusCount
                      ? `highlighting wiring for ${activeFocusCount} node`
                        + `${activeFocusCount === 1 ? '' : 's'}`
                        + (focus.ctx.pinned.size ? ` (${focus.ctx.pinned.size} pinned)` : '')
                      : 'hover or click a process to highlight its wiring · shift-click to pin'}
                  </div>
                )}
                {/* Top-right toolbar: Re-layout + Download (current layout, white bg).
                    Hidden in stripped embed mode (?embed=1). */}
                {!embed && (
                <div style={{
                  position: 'absolute', top: 8, right: 8, zIndex: 10,
                  display: 'flex', gap: 6, alignItems: 'center',
                  // Stay WITHIN the canvas and wrap when narrow, rather than
                  // overflowing left onto the docked side panels (which would
                  // cover their collapse/dock buttons).
                  flexWrap: 'wrap', justifyContent: 'flex-end',
                  maxWidth: 'calc(100% - 16px)',
                }}>
                  {/* Layout controls grouped into one dropdown to keep the top
                      bar to Layout · Detail · Views · Download. */}
                  <LayoutMenu
                    modeId={layoutMode.modeId}
                    setModeId={layoutMode.setModeId}
                    canCenter={!!focus.locked}
                    onCenter={() => { if (focus.locked) handleCenterOnProcess(focus.locked); }}
                    collapseRedundant={collapseRedundant}
                    toggleCollapse={() => setCollapseRedundant((v) => !v)}
                    hyperedgeMode={hyperedgeMode}
                    toggleHyperedges={() => setHyperedgeMode((v) => !v)}
                    onRelayout={handleResetLayout}
                  />
                  {/* Detail: per-feature toggles (ports / config / contract),
                      each Auto = follow the zoom-driven semantic tier. */}
                  {/* Detail: per-feature card toggles + text size (folded in to
                      keep the toolbar to Layout · Detail · Share · Views · Download). */}
                  <DetailMenu overrides={detailOverrides} setOverrides={setDetailOverrides}
                    fontScale={fontScale} bumpFont={bumpFont} setFontScale={setFontScale} />
                  {/* Share lives in the composite TOP BAR now (CompositeInfo),
                      so it isn't duplicated here in the graph toolbar. */}
                  {/* The two menus sit together at the end of the toolbar. */}
                  <ViewsMenu
                    compositeId={compositeId}
                    captureCurrentView={captureCurrentView}
                    applyView={applyView}
                  />
                  {/* Navigation help — a small ⓘ next to Download that explains the
                      (standard) mouse controls, so they're discoverable. */}
                  <div style={{ position: 'relative' }}>
                    <button
                      onClick={() => setShowNavHelp((v) => !v)}
                      title="How to navigate the graph"
                      aria-label="How to navigate the graph"
                      style={{
                        height: 28, width: 28, padding: 0, fontSize: 14,
                        display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
                        background: showNavHelp ? '#eff6ff' : '#fff',
                        border: '1px solid ' + (showNavHelp ? '#bfdbfe' : '#d1d5db'),
                        borderRadius: 4, cursor: 'pointer', color: '#374151',
                      }}
                    >ⓘ</button>
                    {showNavHelp && (
                      <div style={{
                        position: 'absolute', top: '100%', right: 0, marginTop: 4,
                        background: '#fff', border: '1px solid #d1d5db', borderRadius: 6,
                        boxShadow: '0 6px 20px rgba(0,0,0,.12)', padding: '10px 12px',
                        width: 288, zIndex: 20, fontSize: 12, color: '#374151',
                        lineHeight: 1.5, textAlign: 'left', cursor: 'default',
                      }}>
                        <div style={{ fontWeight: 600, marginBottom: 6, color: '#111827' }}>
                          Navigating the graph
                        </div>
                        <table style={{ borderCollapse: 'collapse' }}><tbody>
                          {([
                            ['Drag', 'pan the field'],
                            ['Scroll / two-finger', 'pan the field'],
                            ['⌘/Ctrl-scroll · pinch', 'zoom in and out'],
                            ['Shift-drag', 'box-select'],
                            ['Click', 'select a process / store'],
                            ['Drag a card', 'move it'],
                            ['Space + drag', 'pan (anywhere)'],
                            ['Double-click empty', 'fit the whole graph'],
                            ['Double-click a card', 'expand it'],
                            ['Esc', 'clear selection'],
                          ] as [string, string][]).map(([k, v]) => (
                            <tr key={k}>
                              <td style={{ padding: '2px 8px 2px 0', whiteSpace: 'nowrap',
                                           fontWeight: 600, verticalAlign: 'top' }}>{k}</td>
                              <td style={{ padding: '2px 0', color: '#6b7280' }}>{v}</td>
                            </tr>
                          ))}
                        </tbody></table>
                      </div>
                    )}
                  </div>
                  <div style={{ position: 'relative' }}>
                    <button
                      onClick={() => setShowExport((v) => !v)}
                      title="Download the current layout as an image (white background)"
                      style={{
                        height: 28, padding: '0 10px', fontSize: 12,
                        display: 'inline-flex', alignItems: 'center',
                        background: '#fff', border: '1px solid #d1d5db',
                        borderRadius: 4, cursor: 'pointer', color: '#374151',
                      }}
                    >
                      Download
                    </button>
                    {showExport && (
                      <div style={{
                        position: 'absolute', top: '100%', right: 0, marginTop: 4,
                        background: '#fff', border: '1px solid #d1d5db', borderRadius: 4,
                        boxShadow: '0 2px 8px rgba(0,0,0,0.12)', overflow: 'hidden',
                        minWidth: 90,
                      }}>
                        {(['png', 'svg', 'pdf'] as const).map((fmt) => (
                          <button
                            key={fmt}
                            onClick={() => exportImage(fmt)}
                            style={{
                              display: 'block', width: '100%', textAlign: 'left',
                              padding: '6px 12px', fontSize: 12, border: 0,
                              background: '#fff', cursor: 'pointer', color: '#374151',
                            }}
                            onMouseEnter={(e) => (e.currentTarget.style.background = '#f3f4f6')}
                            onMouseLeave={(e) => (e.currentTarget.style.background = '#fff')}
                          >
                            {fmt.toUpperCase()}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
                )}
                <ReactFlow
                  nodes={tieredNodes}
                  edges={tieredEdges}
                  onInit={(inst) => { rfRef.current = inst; }}
                  onMove={onMove}
                  onNodesChange={onNodesChange}
                  onEdgesChange={onEdgesChange}
                  nodeTypes={NODE_TYPES}
                  edgeTypes={EDGE_TYPES}
                  onNodeClick={handleNodeClick}
                  onNodeDoubleClick={handleNodeDoubleClick}
                  onNodeDragStart={handleNodeDragStart}
                  onNodeDrag={handleNodeDrag}
                  // Only wired up in modes that actually cull edges by focus
                  // (hierarchy mode's focus is inert): otherwise every node the
                  // pointer crosses sets state and re-renders App — which, on
                  // the wiring tab, re-renders the whole non-memoized Sidebar.
                  onNodeMouseEnter={culls ? handleNodeMouseEnter : undefined}
                  onNodeMouseLeave={culls ? handleNodeMouseLeave : undefined}
                  onPaneClick={handlePaneClick}
                  /* Framing is driven imperatively by fitGraph (which waits for
                     the default-collapse + node mount to settle). The `fitView`
                     prop fought that — it fit once on mount over the pre-collapse
                     bounds and clamped to minZoom. */
                  /* Big composites have hundreds of nodes + custom floating edges;
                     only render what's in the viewport so pan/zoom stays smooth. */
                  onlyRenderVisibleElements={!exporting && !STATIC}
                  /* Scroll-to-zoom is handled by our own wheel listener on the
                     canvas wrapper (see the effect above) — more reliable across
                     embeds/browsers than the pane-level handler. Pinch + double-
                     click zoom stay with React Flow. */
                  zoomOnScroll={false}
                  minZoom={0.02}
                  /* Allow zooming right in on a card / its inner-composite
                     mini-map, almost to a full-screen view of one process. */
                  maxZoom={12}
                  /* Read-only viewer for wiring/structure, but users CAN rearrange
                     node positions by dragging individual nodes. What's forbidden:
                     new edges, edge reconnects, and any delete. */
                  nodesDraggable
                  nodesConnectable={false}
                  edgesReconnectable={false}
                  connectOnClick={false}
                  deleteKeyCode={null}
                  /* Standard canvas navigation (Figma/Miro/tldraw convention):
                     LEFT-drag pans the field; hold SHIFT and drag to box-select;
                     hold SPACE and drag also pans (accelerator); MIDDLE-drag pans.
                     LEFT-click selects a process/store. Right-click is left free
                     (the canvas context menu stays suppressed via onContextMenu).
                     Double-click on empty canvas fits the whole graph (see the
                     pane dblclick handler); double-click a card expands it. */
                  selectionOnDrag={false}
                  selectNodesOnDrag={false}
                  panOnDrag={[0, 1]}
                  panActivationKeyCode="Space"
                  selectionKeyCode="Shift"
                  selectionMode={SelectionMode.Partial}
                  multiSelectionKeyCode={['Meta', 'Control']}
                  zoomOnDoubleClick={false}
                >
                  <Background />
                  <Controls />
                  {/* Off-screen store labels for focused wires. Only reads edges
                      stamped `_focused`, so it is inert until a process is
                      focused; re-renders live on pan/zoom via the RF store. */}
                  {culls && <BoundaryLabels edges={tieredEdges as any[]} />}
                </ReactFlow>
              </div>
              </DockContainer>
              </div>
              {/* Grip between the graph and the run bar: drag DOWN to grow the
                  graph (the run + outputs strip slides down with it); drag UP to
                  shrink it until it snaps closed (collapsed card view); double-
                  click to reopen. Hidden in chromeless embeds (the host card owns
                  layout there). */}
              {!chromeless && !fullViewer && (
                <div
                  className={'loom-graph-grip' + (graphCollapsed ? ' collapsed' : '')}
                  onPointerDown={onGraphGripDown}
                  onPointerMove={onGraphGripMove}
                  onPointerUp={onGraphGripUp}
                  onDoubleClick={toggleGraphCollapsed}
                  title={graphCollapsed
                    ? 'Graph collapsed — drag up or double-click to reopen'
                    : 'Drag to resize the graph (up to collapse) · double-click to toggle'}
                >
                  <span className="loom-graph-grip-handle" />
                  {graphCollapsed && <span className="loom-graph-grip-label">▸ graph</span>}
                </div>
              )}
              {/* Run + step are ONE unified control (the transport folds into the
                  run bar). Run itself is provided by the workbench card in
                  chromeless embeds, but the transport still shows there. */}
              {(() => {
                return (
                  <>
                    {!chromeless && !fullViewer && (
                      <ExploreRunBar
                        compositeId={compositeId}
                        overrides={overrides}
                        emitSet={emitSet}
                        runContext={runContext}
                        defaultSteps={defaultSteps}
                        runKind={runKind}
                        readOnly={STATIC}
                        onTrajectory={setTrajectory}
                        onVizHtml={setVizHtml}
                        onCompleted={() => { /* Outputs is docked below — always visible */ }}
                        onRunState={(s) => { setActiveRunId(s.runId); setDownloadable(s.downloadable); setRunStatus(s.status ?? null); setRunFailed(s.status === 'failed' || s.status === 'orphaned'); setRunError(s.error ?? null); }}
                        transport={transport}
                        emitCandidates={emitCandidates}
                        onToggleEmit={toggleEmit}
                        captureState={captureFrameState}
                        onViewState={viewSavedState}
                        graphCollapsed={graphCollapsed}
                      />
                    )}
                    {chromeless && transport && (
                      <div className="explore-runbar"><TopoTransport {...transport} /></div>
                    )}
                  </>
                );
              })()}
              {/* Docked OUTPUTS below the run/step bar — always part of the
                  stacked surface. In chromeless embeds the workbench card owns
                  Outputs, so it is hidden here. */}
              {!chromeless && !fullViewer && (
                <div className={'loom-outputs-dock' + (outputsOpen ? '' : ' collapsed')}
                  /* The Outputs toggle is the ONLY thing that opens/closes this
                     dock — collapsing or resizing the graph never forces it open.
                     Open → its own fixed height (Results scroll inside); closed →
                     just the toggle strip. Never a flex filler: the surface is
                     content-height, so there is no leftover space to fill and the
                     graph↔run-bar grip alone resizes the graph (growing the whole
                     surface downward). */
                  style={outputsOpen ? { height: outputsHeight, flex: '0 0 auto' } : undefined}>
                  <button className="loom-outputs-toggle" onClick={() => setOutputsOpen((o) => !o)}
                    title={outputsOpen ? 'Collapse outputs' : 'Expand outputs'}>
                    <span className="loom-outputs-chevron">{outputsOpen ? '▾' : '▸'}</span>
                    Outputs
                    {(trajectory !== null || vizHtml !== null) && !outputsOpen && (
                      <span className="loom-outputs-badge">run ready</span>
                    )}
                  </button>
                  <OutputsPanel
                    trajectory={trajectory}
                    vizHtml={vizHtml}
                    hasRun={trajectory !== null || vizHtml !== null}
                    runId={activeRunId}
                    downloadable={downloadable}
                    readOnly={STATIC}
                    baseName={compositeId ? compositeId.split('.').pop() : (name || 'composite')}
                    declaredViz={declaredViz}
                    isRunning={runStatus === 'running' || runStatus === 'queued'
                      || (runStatus == null && activeRunId != null && vizHtml == null)}
                    runStatus={runStatus}
                    runFailed={runFailed}
                    runError={runError}
                  />
                </div>
              )}
              {/* Bottom bar (card embed only): DRAG to resize the Outputs window,
                  DOUBLE-CLICK to fully collapse the loom back to the card's strip. */}
              {hideHeader && !chromeless && !fullViewer && (
                <div
                  className="loom-outputs-bottombar"
                  onPointerDown={onOutputsGripDown}
                  onPointerMove={onOutputsGripMove}
                  onPointerUp={onOutputsGripUp}
                  onDoubleClick={() => postCollapseCard()}
                  title="Drag to resize outputs · double-click to close"
                >
                  <span className="loom-graph-grip-handle" />
                </div>
              )}
            </EmitContext.Provider>
          </div>
        </div>
      </div>
    </ReactFlowProvider>
  );
}
