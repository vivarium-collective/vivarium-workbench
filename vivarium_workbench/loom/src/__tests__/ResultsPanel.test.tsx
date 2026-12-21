// @vitest-environment jsdom
import { describe, it, expect, afterEach } from 'vitest';
import { render, screen, cleanup } from '@testing-library/react';
import { ResultsPanel } from '../panels/ResultsPanel';
import { runDownloadUrl } from '../api';

const HOME = window.location.pathname + window.location.search;
afterEach(() => {
  cleanup();
  window.history.replaceState({}, '', HOME);
  delete (window as unknown as { __BASE_PATH__?: string }).__BASE_PATH__;
});

describe('runDownloadUrl', () => {
  it('returns a bare endpoint path when served at the root (no sub-path)', () => {
    expect(runDownloadUrl('r1')).toBe('/api/composite-run/r1/download');
    expect(runDownloadUrl('abc-123')).toBe('/api/composite-run/abc-123/download');
  });

  it('keeps the download inside a HeLx sub-path ingress', () => {
    // The loom iframe is served at <prefix>/bigraph-loom/index.html; the
    // download must be prefixed too, or it escapes to the ingress root.
    window.history.replaceState({}, '',
      '/user/phil/proxy/8080/bigraph-loom/index.html?id=demo');
    expect(runDownloadUrl('r1')).toBe(
      '/user/phil/proxy/8080/api/composite-run/r1/download');
  });

  it('honours an explicit ?apiBase= (published static bundle)', () => {
    window.history.replaceState({}, '', '/bigraph-loom/index.html?apiBase=/proj/site');
    expect(runDownloadUrl('r1')).toBe('/proj/site/api/composite-run/r1/download');
  });

  it('honours window.__BASE_PATH__ when a host injects it (matches Phil)', () => {
    (window as unknown as { __BASE_PATH__?: string }).__BASE_PATH__ = '/user/phil/proxy/8080';
    // even served at a bare path, the injected global wins
    expect(runDownloadUrl('r1')).toBe(
      '/user/phil/proxy/8080/api/composite-run/r1/download');
  });
});

describe('ResultsPanel download link', () => {
  it('renders the download link when downloadable=true and runId is set', () => {
    render(
      <ResultsPanel
        trajectory={null}
        hasRun={true}
        runId="run-42"
        downloadable={true}
      />
    );
    const link = screen.getByRole('link', { name: /download results/i });
    expect(link).toBeTruthy();
    expect((link as HTMLAnchorElement).href).toContain('/api/composite-run/run-42/download');
    expect(link.hasAttribute('download')).toBe(true);
  });

  it('does NOT render the download link when downloadable=false', () => {
    render(
      <ResultsPanel
        trajectory={null}
        hasRun={true}
        runId="run-42"
        downloadable={false}
      />
    );
    expect(screen.queryByRole('link', { name: /download results/i })).toBeNull();
  });

  it('does NOT render the download link when runId is null', () => {
    render(
      <ResultsPanel
        trajectory={null}
        hasRun={true}
        runId={null}
        downloadable={true}
      />
    );
    expect(screen.queryByRole('link', { name: /download results/i })).toBeNull();
  });

  it('does NOT render the download link when neither prop is provided', () => {
    render(
      <ResultsPanel
        trajectory={null}
        hasRun={false}
      />
    );
    expect(screen.queryByRole('link', { name: /download results/i })).toBeNull();
  });

  it('readOnly + no trajectory shows the live-only message', () => {
    render(<ResultsPanel trajectory={null} hasRun={false} readOnly />);
    expect(screen.getByText(/read-only mirror|live dashboard/i)).toBeTruthy();
  });

  it('renders the download link alongside trajectory data', () => {
    const trajectory = [
      { step: 1, state: { obs: { val: 1 } } },
      { step: 2, state: { obs: { val: 2 } } },
    ];
    render(
      <ResultsPanel
        trajectory={trajectory}
        hasRun={true}
        runId="run-99"
        downloadable={true}
      />
    );
    const link = screen.getByRole('link', { name: /download results/i });
    expect(link).toBeTruthy();
    expect((link as HTMLAnchorElement).href).toContain('/api/composite-run/run-99/download');
    // The observable table is also rendered.
    expect(screen.getByText('obs')).toBeTruthy();
  });
});

describe('ResultsPanel run-in-progress status', () => {
  // Empty-observables trajectory (mid-run the stream can yield rows with no
  // observable columns yet). While a run is live we must NOT claim it's done.
  const emptyTraj = [{ step: 1, state: {} }];

  it('does NOT say "Run complete" while a run is still in flight', () => {
    render(<ResultsPanel trajectory={emptyTraj} hasRun={false} isRunning />);
    expect(screen.queryByText(/Run complete/i)).toBeNull();
    expect(screen.getByText(/Running…/i)).toBeTruthy();
  });

  it('says "Run complete — no observables emitted" only once the run is done', () => {
    render(<ResultsPanel trajectory={emptyTraj} hasRun={true} isRunning={false} />);
    expect(screen.getByText(/Run complete — no observables emitted/i)).toBeTruthy();
  });

  it('shows a running message (not "Loading trajectory") before any rows arrive', () => {
    render(<ResultsPanel trajectory={null} hasRun={false} isRunning />);
    expect(screen.getByText(/Running…/i)).toBeTruthy();
    expect(screen.queryByText(/Run complete/i)).toBeNull();
  });
});

describe('ResultsPanel — failed run', () => {
  it('says the run failed (not "no observables") when runFailed with no trajectory', () => {
    render(<ResultsPanel trajectory={null} hasRun={true} runFailed={true}
                         runError={'generator build failed: boom'} />);
    expect(screen.getByText(/Run failed — no results produced/)).toBeTruthy();
    expect(screen.getByText(/generator build failed: boom/)).toBeTruthy();
    expect(screen.queryByText(/no observables emitted/)).toBeNull();
  });

  it('points at the run bar when no error detail is available', () => {
    render(<ResultsPanel trajectory={null} hasRun={true} runFailed={true} />);
    expect(screen.getByText(/See the run bar above/)).toBeTruthy();
  });

  it('still shows "no observables" for a genuinely empty SUCCESSFUL run', () => {
    render(<ResultsPanel trajectory={[{ step: 0, state: {} }]} hasRun={true} />);
    expect(screen.getByText(/no observables emitted/)).toBeTruthy();
  });

  it('does not claim failure while a run is still live', () => {
    render(<ResultsPanel trajectory={null} hasRun={true} runFailed={true} isRunning={true} />);
    expect(screen.queryByText(/Run failed/)).toBeNull();
  });
});

describe('ResultsPanel — authoritative status', () => {
  it('says "Running…" (not "Run complete") while status is running with no observables', () => {
    render(<ResultsPanel trajectory={[{ step: 0, state: {} }]} hasRun={true}
                         runStatus={'running'} />);
    expect(screen.getByText(/Running… no observables captured yet/)).toBeTruthy();
    expect(screen.queryByText(/Run complete/)).toBeNull();
  });

  it('says "Run complete" only once status is completed', () => {
    render(<ResultsPanel trajectory={[{ step: 0, state: {} }]} hasRun={true}
                         runStatus={'completed'} />);
    expect(screen.getByText(/Run complete — no observables emitted/)).toBeTruthy();
  });

  it('does not assert completion for an unknown terminal status', () => {
    render(<ResultsPanel trajectory={[{ step: 0, state: {} }]} hasRun={true}
                         runStatus={'cancelled'} />);
    expect(screen.getByText(/No observables captured yet\./)).toBeTruthy();
    expect(screen.queryByText(/Run complete/)).toBeNull();
  });
});

describe('ResultsPanel — latest preview of a flat observable (#1817)', () => {
  // A compose-api / cloud run lands each observable as a bare NUMBER (not a
  // nested store). The preview must show that value, not "—".
  it('previews a flat number value (not "—")', () => {
    const trajectory = [
      { step: 1, state: { biomass: 0.5 } },
      { step: 2, state: { biomass: 1.25 } },
    ];
    render(<ResultsPanel trajectory={trajectory} hasRun runId="r1" />);
    const row = screen.getByText('biomass').closest('tr')!;
    // latest = last step's value.
    expect(row.textContent).toContain('1.25');
    expect(row.textContent).not.toContain('—');
  });

  it('previews a falsy-but-valid scalar like 0 (not "—")', () => {
    const trajectory = [{ step: 1, state: { count: 0 } }];
    render(<ResultsPanel trajectory={trajectory} hasRun runId="r1" />);
    const row = screen.getByText('count').closest('tr')!;
    expect(row.textContent).toContain('0');
    expect(row.textContent).not.toContain('—');
  });

  it('describes a top-level list observable as list[n]', () => {
    const trajectory = [{ step: 1, state: { fields: [1, 2, 3] } }];
    render(<ResultsPanel trajectory={trajectory} hasRun runId="r1" />);
    const row = screen.getByText('fields').closest('tr')!;
    expect(row.textContent).toContain('list[3]');
  });

  it('still previews the first field of a nested-store observable', () => {
    const trajectory = [{ step: 1, state: { cell: { volume: 42 } } }];
    render(<ResultsPanel trajectory={trajectory} hasRun runId="r1" />);
    const row = screen.getByText('cell').closest('tr')!;
    expect(row.textContent).toContain('42');
  });
});
