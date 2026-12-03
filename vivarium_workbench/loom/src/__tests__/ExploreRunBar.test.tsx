// @vitest-environment jsdom
// Tests for the Explore run bar's Stop control: while a run is live a "■ Stop"
// button appears, and clicking it POSTs to the run's /stop endpoint (the worker
// is SIGTERM'd server-side; the partial trajectory is kept). Drives the run via
// the hook's re-attach path (an active run recorded in sessionStorage) so the
// bar mounts straight into a "running" state without the click-Run + timer dance.
import { describe, it, expect, vi, afterEach, beforeEach } from 'vitest';
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react';
import { ExploreRunBar } from '../panels/ExploreRunBar';

const ACTIVE_RUN_KEY = 'bigraph-loom:active-run';
const COMPOSITE_ID = 'some.composite.id';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); sessionStorage.clear(); });

/** Route fetch by URL: status → running, trajectory → empty, stop → signalled. */
function mockRoutes() {
  const spy = vi.fn((url: string, _init?: RequestInit) => {
    const u = String(url);
    if (u.endsWith('/status')) {
      return Promise.resolve({ ok: true, status: 200, json: async () => ({
        run_id: 'r-1', status: 'running', progress_step: 3, n_steps: 10,
      }) });
    }
    if (u.endsWith('/stop')) {
      return Promise.resolve({ ok: true, status: 200, json: async () => ({
        run_id: 'r-1', outcome: 'signalled', status: 'cancelled',
      }) });
    }
    // trajectory (…/composite-run/r-1)
    return Promise.resolve({ ok: true, status: 200, json: async () => ({
      run_id: 'r-1', trajectory: [],
    }) });
  });
  vi.stubGlobal('fetch', spy as unknown as typeof fetch);
  return spy;
}

const BASE_PROPS = {
  compositeId: COMPOSITE_ID,
  overrides: {},
  emitSet: new Set<string>(),
};

describe('ExploreRunBar Stop control', () => {
  beforeEach(() => {
    sessionStorage.setItem(ACTIVE_RUN_KEY, JSON.stringify({
      run_id: 'r-1', composite_id: COMPOSITE_ID,
    }));
  });

  it('shows a Stop button while running and POSTs to /stop on click', async () => {
    const spy = mockRoutes();
    render(<ExploreRunBar {...BASE_PROPS} />);

    // The re-attach effect polls status → running → the Stop button appears.
    const stopBtn = await screen.findByRole('button', { name: /Stop/i });
    expect(stopBtn).toBeTruthy();

    fireEvent.click(stopBtn);

    await waitFor(() => {
      expect(spy).toHaveBeenCalledWith(
        '/api/composite-run/r-1/stop',
        expect.objectContaining({ method: 'POST' }),
      );
    });
    // Optimistic feedback: the button reads "Stopping…" until a terminal poll.
    expect(screen.getByRole('button', { name: /Stopping/i })).toBeTruthy();
  });

  it('shows no Stop button when idle (no active run)', () => {
    sessionStorage.clear();
    mockRoutes();
    render(<ExploreRunBar {...BASE_PROPS} />);
    expect(screen.queryByRole('button', { name: /Stop/i })).toBeNull();
  });
});

describe('ExploreRunBar run settings (a compose-api run\'s environment)', () => {
  /** Answers the readiness check with `dispatch` (absent: a local workspace) and records every request. */
  function routes(dispatch: string | null) {
    const spy = vi.fn((url: string, _init?: RequestInit) => {
      const u = String(url);
      if (u === '/api/remote-dispatch-preflight') {
        return Promise.resolve({ ok: true, status: 200, json: async () => (
          dispatch ? { target: 'deployment', dispatch, ok: true } : { target: 'local', ok: true }) });
      }
      if (u === '/api/composite-test-run') {
        return Promise.resolve({ ok: true, status: 202, json: async () => ({ run_id: 'r-5' }) });
      }
      return Promise.resolve({ ok: true, status: 200, json: async () => ({}) });
    });
    vi.stubGlobal('fetch', spy as unknown as typeof fetch);
    return spy;
  }
  const startBodies = (spy: ReturnType<typeof routes>) => spy.mock.calls
    .filter(([u, i]) => String(u) === '/api/composite-test-run' && (i as RequestInit | undefined)?.method === 'POST')
    .map(([, i]) => JSON.parse(String((i as RequestInit).body)));
  afterEach(() => { localStorage.clear(); });

  /** Falsifies: the settings typed on a compose-api workspace's card are not sent with its run. */
  it('sends the typed settings with a compose-api run, as compose-api\'s runner reads them', async () => {
    const spy = routes('compose-api');
    render(<ExploreRunBar {...BASE_PROPS} />);
    fireEvent.click(await screen.findByRole('button', { name: /settings: none/i }));
    fireEvent.change(screen.getByLabelText(/Run settings/), {
      target: { value: '# mine\nexport V2ECOLI_DNAA_RIDA=1\nRIDA_RATE_MULTIPLIER=0.5' } });
    expect(screen.getByRole('button', { name: /settings: 2/i })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /▶ Run/ }));
    await waitFor(() => expect(startBodies(spy).length).toBe(1));
    expect(startBodies(spy)[0].environment).toEqual({ V2ECOLI_DNAA_RIDA: '1', RIDA_RATE_MULTIPLIER: '0.5' });
  });

  /** Falsifies: a run starts without settings the person typed because one line does not read. */
  it('does not start a run whose settings have a line that does not read', async () => {
    const spy = routes('compose-api');
    render(<ExploreRunBar {...BASE_PROPS} />);
    fireEvent.click(await screen.findByRole('button', { name: /settings: none/i }));
    fireEvent.change(screen.getByLabelText(/Run settings/), { target: { value: 'V2ECOLI_DNAA_RIDA=1\noops' } });
    expect(screen.getByRole('button', { name: /settings: ⚠ fix/i })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /▶ Run/ }));
    expect(await screen.findByText(/line 2: expected NAME=value/)).toBeTruthy();
    expect(startBodies(spy).length).toBe(0);
  });

  /** Falsifies: pressing Run with settings that do not read wipes the previous run's trajectory and figure, though
   *  no run starts. */
  it('keeps the previous run on screen when the settings do not read', async () => {
    const spy = routes('compose-api');
    const onTrajectory = vi.fn();
    const onVizHtml = vi.fn();
    render(<ExploreRunBar {...BASE_PROPS} onTrajectory={onTrajectory} onVizHtml={onVizHtml} />);
    fireEvent.click(await screen.findByRole('button', { name: /settings: none/i }));
    fireEvent.change(screen.getByLabelText(/Run settings/), { target: { value: 'oops' } });
    fireEvent.click(screen.getByRole('button', { name: /▶ Run/ }));
    expect(await screen.findByText(/line 1: expected NAME=value/)).toBeTruthy();
    expect(startBodies(spy).length).toBe(0);
    expect(onTrajectory).not.toHaveBeenCalled();
    expect(onVizHtml).not.toHaveBeenCalled();
  });

  /** Falsifies: after a click refused for settings that do not read, the bar counts a start as still in flight, so
   *  the run with the settings fixed (and the card's "Run remotely") never starts until the page is reloaded. */
  it('starts the run on the next click once the settings are fixed', async () => {
    const spy = routes('compose-api');
    render(<ExploreRunBar {...BASE_PROPS} />);
    fireEvent.click(await screen.findByRole('button', { name: /settings: none/i }));
    fireEvent.change(screen.getByLabelText(/Run settings/), { target: { value: 'oops' } });
    fireEvent.click(screen.getByRole('button', { name: /▶ Run/ }));
    expect(await screen.findByText(/line 1: expected NAME=value/)).toBeTruthy();
    expect(startBodies(spy).length).toBe(0);
    fireEvent.change(screen.getByLabelText(/Run settings/), { target: { value: 'V2ECOLI_DNAA_RIDA=1' } });
    fireEvent.click(screen.getByRole('button', { name: /▶ Run/ }));
    await waitFor(() => expect(startBodies(spy).length).toBe(1));
    expect(startBodies(spy)[0].environment).toEqual({ V2ECOLI_DNAA_RIDA: '1' });
  });

  /** Falsifies: a local workspace with no saved settings is offered a field its runs cannot use, or sends any. */
  it('offers no settings and sends none on a workspace whose runs are local', async () => {
    const spy = routes(null);
    render(<ExploreRunBar {...BASE_PROPS} />);
    await waitFor(() => expect(spy.mock.calls.some(([u]) => String(u) === '/api/remote-dispatch-preflight')).toBe(true));
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByRole('button', { name: /settings:/i })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /▶ Run/ }));
    await waitFor(() => expect(startBodies(spy).length).toBe(1));
    expect(startBodies(spy)[0].environment).toBeUndefined();
  });

  /** Falsifies: saved settings are hidden and quietly not sent when the readiness check does not say compose-api
   *  (it failed, or compose-api was unreachable): the run must carry them, and the server refuse it if it must. */
  it('shows and sends saved settings whatever the readiness check answers', async () => {
    localStorage.setItem(`loom.runSettings.${COMPOSITE_ID}`, 'V2ECOLI_DNAA_RIDA=1');
    const spy = routes(null);
    render(<ExploreRunBar {...BASE_PROPS} />);
    expect(await screen.findByRole('button', { name: /settings: 1/i })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /▶ Run/ }));
    await waitFor(() => expect(startBodies(spy).length).toBe(1));
    expect(startBodies(spy)[0].environment).toEqual({ V2ECOLI_DNAA_RIDA: '1' });
  });

  /** Falsifies: a run started before the readiness check answers (the bar's Run is live at once) goes without the
   *  saved settings. */
  it('sends saved settings with a run started before the readiness check answers', async () => {
    localStorage.setItem(`loom.runSettings.${COMPOSITE_ID}`, 'V2ECOLI_DNAA_RIDA=1');
    const spy = vi.fn((url: string, _init?: RequestInit) => (String(url) === '/api/remote-dispatch-preflight'
      ? new Promise(() => {})   // never answers
      : Promise.resolve({ ok: true, status: 202, json: async () => ({ run_id: 'r-6' }) })));
    vi.stubGlobal('fetch', spy as unknown as typeof fetch);
    render(<ExploreRunBar {...BASE_PROPS} />);
    fireEvent.click(screen.getByRole('button', { name: /▶ Run/ }));
    await waitFor(() => expect(startBodies(spy as unknown as ReturnType<typeof routes>).length).toBe(1));
    expect(startBodies(spy as unknown as ReturnType<typeof routes>)[0].environment).toEqual({ V2ECOLI_DNAA_RIDA: '1' });
  });

  /** Falsifies: the settings are lost between visits, so a sweep's settings must be pasted again for every run. */
  it('remembers the settings per composite', async () => {
    routes('compose-api');
    const first = render(<ExploreRunBar {...BASE_PROPS} />);
    fireEvent.click(await screen.findByRole('button', { name: /settings: none/i }));
    fireEvent.change(screen.getByLabelText(/Run settings/), { target: { value: 'V2ECOLI_DNAA_RIDA=1' } });
    first.unmount();
    render(<ExploreRunBar {...BASE_PROPS} />);
    expect(await screen.findByRole('button', { name: /settings: 1/i })).toBeTruthy();
  });
});

describe('ExploreRunBar explore:run (the card\'s "Run remotely")', () => {
  /** Falsifies: the card's message does not start a run, or one from another origin or another window does. */
  it('starts a run on the embedding page\'s message only', async () => {
    const spy = vi.fn((_url: string, _init?: RequestInit) => Promise.resolve({
      ok: true, status: 202, json: async () => ({ run_id: 'r-9' }),
    }));
    vi.stubGlobal('fetch', spy as unknown as typeof fetch);
    render(<ExploreRunBar {...BASE_PROPS} />);
    const started = () => spy.mock.calls.filter(([u, i]) =>
      String(u) === '/api/composite-test-run' && (i as RequestInit | undefined)?.method === 'POST').length;

    window.dispatchEvent(new MessageEvent('message', { data: { type: 'explore:run' }, origin: 'https://elsewhere.example',
      source: window }));
    window.dispatchEvent(new MessageEvent('message', { data: { type: 'explore:run' }, origin: window.location.origin }));
    await new Promise((r) => setTimeout(r, 20));
    expect(started()).toBe(0);

    window.dispatchEvent(new MessageEvent('message', { data: { type: 'explore:run' }, origin: window.location.origin,
      source: window }));
    await waitFor(() => expect(started()).toBe(1));
  });

  /** Falsifies: a double-click on the card (two messages before the first start answers) launches two runs. */
  it('starts one run for two messages sent before the first start answers', async () => {
    let answer: (v: unknown) => void = () => {};
    // The start's POST is held open (its answer is what turns the bar to running); every other call answers at once.
    const spy = vi.fn((_url: string, init?: RequestInit) => (init?.method === 'POST'
      ? new Promise((resolve) => { answer = resolve; })
      : Promise.resolve({ ok: true, status: 200, json: async () => ({}) })));
    vi.stubGlobal('fetch', spy as unknown as typeof fetch);
    render(<ExploreRunBar {...BASE_PROPS} />);
    const msg = () => window.dispatchEvent(new MessageEvent('message', { data: { type: 'explore:run' },
      origin: window.location.origin, source: window }));
    msg();
    await new Promise((r) => setTimeout(r, 0));
    msg();
    await new Promise((r) => setTimeout(r, 20));
    const posts = spy.mock.calls.filter(([u, i]) =>
      String(u) === '/api/composite-test-run' && (i as RequestInit | undefined)?.method === 'POST');
    expect(posts.length).toBe(1);
    answer({ ok: true, status: 202, json: async () => ({ run_id: 'r-1' }) });
  });
});
