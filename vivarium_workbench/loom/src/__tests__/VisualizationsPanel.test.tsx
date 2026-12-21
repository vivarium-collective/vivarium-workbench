// @vitest-environment jsdom
import { describe, it, expect, afterEach } from 'vitest';
import { render, screen, cleanup } from '@testing-library/react';
import { VisualizationsPanel } from '../panels/VisualizationsPanel';

afterEach(cleanup);

// A terminal run publishes `vizHtml = {}` on ANY outcome (see useCompositeRun),
// so the empty-state line must read the run status rather than always claim the
// run completed (issue #1817).
describe('VisualizationsPanel — empty-state truthfulness (#1817)', () => {
  it('says "Run complete" only for a completed run with an empty viz result', () => {
    render(<VisualizationsPanel vizHtml={{}} hasRun runStatus="completed" />);
    expect(screen.getByText(/Run complete — no visualizations declared/i)).toBeTruthy();
  });

  it('says "Run stopped" (not "Run complete") for a cancelled run', () => {
    render(<VisualizationsPanel vizHtml={{}} hasRun runStatus="cancelled" />);
    expect(screen.getByText(/Run stopped — no visualizations/i)).toBeTruthy();
    expect(screen.queryByText(/Run complete/i)).toBeNull();
  });

  it('says "Run failed" (not "Run complete") for a failed run', () => {
    render(<VisualizationsPanel vizHtml={{}} hasRun runStatus="failed" runFailed />);
    expect(screen.getByText(/Run failed — no visualizations/i)).toBeTruthy();
    expect(screen.queryByText(/Run complete/i)).toBeNull();
  });

  it('says "Run failed" for an orphaned run too', () => {
    render(<VisualizationsPanel vizHtml={{}} hasRun runStatus="orphaned" />);
    expect(screen.getByText(/Run failed — no visualizations/i)).toBeTruthy();
    expect(screen.queryByText(/Run complete/i)).toBeNull();
  });

  it('defaults to "Run complete" when no status is supplied (back-compat)', () => {
    render(<VisualizationsPanel vizHtml={{}} hasRun />);
    expect(screen.getByText(/Run complete — no visualizations declared/i)).toBeTruthy();
  });

  it('shows the no-run guidance before any run', () => {
    render(<VisualizationsPanel vizHtml={null} hasRun={false} />);
    expect(screen.getByText(/No run yet/i)).toBeTruthy();
  });

  it('shows the read-only message in a published mirror', () => {
    render(<VisualizationsPanel vizHtml={null} hasRun={false} readOnly />);
    expect(screen.getByText(/read-only mirror|live dashboard/i)).toBeTruthy();
  });
});
