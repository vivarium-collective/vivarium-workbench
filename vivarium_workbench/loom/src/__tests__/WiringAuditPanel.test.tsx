// @vitest-environment jsdom
import { describe, it, expect, afterEach, vi } from 'vitest';
import { render, screen, cleanup } from '@testing-library/react';
import { WiringAuditPanel } from '../panels/WiringAuditPanel';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe('WiringAuditPanel', () => {
  it('fetches on mount and renders findings', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({
      ok: true, status: 200,
      json: async () => ({
        status: 'ok', n_processes: 4,
        wiring: { status: 'warn', findings: [{ severity: 'warn', code: 'TYPE_MISMATCH', where: 'stores/x', message: 'float vs int' }] },
      }),
    })) as unknown as typeof fetch);

    render(<WiringAuditPanel compositeId="test.composites.demo" />);
    // Loading first.
    expect(screen.getByText(/loading|auditing/i)).toBeTruthy();
    // Then the finding.
    expect(await screen.findByText(/TYPE_MISMATCH/)).toBeTruthy();
    expect(screen.getByText(/float vs int/)).toBeTruthy();
  });

  it('shows a clean message when there are no findings', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({
      ok: true, status: 200,
      json: async () => ({ status: 'ok', n_processes: 2, wiring: { status: 'ok', findings: [] } }),
    })) as unknown as typeof fetch);

    render(<WiringAuditPanel compositeId="test.composites.demo" />);
    expect(await screen.findByText(/type-consistent|no wiring issues|consistent/i)).toBeTruthy();
  });

  it('shows an unavailable notice when the audit cannot build', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({
      ok: true, status: 200,
      json: async () => ({ status: 'unavailable', notice: 'audit worker error: boom' }),
    })) as unknown as typeof fetch);

    render(<WiringAuditPanel compositeId="test.composites.demo" />);
    expect(await screen.findByText(/audit worker error: boom|unavailable/i)).toBeTruthy();
  });

  it('does NOT fetch in read-only mode (no audit endpoint in a published bundle)', async () => {
    const f = vi.fn(async () => ({ ok: true, status: 200, json: async () => ({}) }));
    vi.stubGlobal('fetch', f as unknown as typeof fetch);

    render(<WiringAuditPanel compositeId="test.composites.demo" readOnly />);
    // The read-only notice shows and fetch was never called.
    expect(screen.getByText(/read-only|not available|unavailable/i)).toBeTruthy();
    expect(f).not.toHaveBeenCalled();
  });
});
