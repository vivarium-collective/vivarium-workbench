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

describe('ExploreRunBar explore:run (the card\'s "Run on compose-api")', () => {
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
