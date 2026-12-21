// WiringAuditPanel — the full-viewer "Wiring" tab. Fetches the real composite
// wiring audit (/api/composite-contract-audit) and renders its roll-up: the
// overall status + process count, and each wiring finding (do processes sharing a
// store agree on its type/units). Lazy: it fetches on mount, so App mounts it only
// when the Wiring tab is active. Degrades to a notice when the audit can't build.
import { useEffect, useState } from 'react';
import { apiRoot } from '../api';

interface WiringFinding {
  severity?: string;
  code?: string;
  where?: string;
  message?: string;
}
interface AuditData {
  status?: string;
  n_processes?: number;
  wiring?: { status?: string; findings?: WiringFinding[] };
  notice?: string;
}

export interface WiringAuditPanelProps {
  compositeId: string | null;
  overrides?: Record<string, unknown>;
  /** Read-only / published-snapshot mode: there is no live audit endpoint, so
   * never fetch — show an "unavailable in read-only" notice instead of letting
   * the fetch 404 and surface a raw parse error in the shipped bundle. */
  readOnly?: boolean;
}

export function WiringAuditPanel({ compositeId, overrides, readOnly }: WiringAuditPanelProps) {
  const [data, setData] = useState<AuditData | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (readOnly) {
      setData({ status: 'unavailable', notice: 'not available in read-only mode' });
      return;
    }
    if (!compositeId) { setData({ status: 'unavailable', notice: 'No composite loaded.' }); return; }
    let cancelled = false;
    setData(null); setError(null);
    const ov = encodeURIComponent(JSON.stringify(overrides || {}));
    const url = `${apiRoot()}/api/composite-contract-audit?id=${encodeURIComponent(compositeId)}&overrides=${ov}`;
    fetch(url)
      .then((r) => r.json())
      .then((j) => { if (!cancelled) setData(j as AuditData); })
      .catch((e) => { if (!cancelled) setError(String(e)); });
    return () => { cancelled = true; };
  }, [compositeId, overrides, readOnly]);

  if (error) {
    return <div style={{ padding: 16, color: '#b91c1c', fontSize: 13 }}>Could not load wiring audit: {error}</div>;
  }
  if (!data) {
    return <div style={{ padding: 16, color: '#64748b', fontSize: 13 }}>Auditing wiring… (loading)</div>;
  }
  if (data.status === 'unavailable' || !data.wiring) {
    return (
      <div style={{ padding: 16, color: '#92400e', fontSize: 13 }}>
        Wiring audit unavailable{data.notice ? ` — ${data.notice}` : ''}.
      </div>
    );
  }

  const findings = data.wiring.findings || [];
  return (
    <div style={{ padding: 16, fontSize: 13, color: '#1e293b' }}>
      <div style={{ fontWeight: 600, marginBottom: 8 }}>
        Wiring: {data.wiring.status || data.status}
        {typeof data.n_processes === 'number'
          && ` · ${data.n_processes} process${data.n_processes === 1 ? '' : 'es'}`}
      </div>
      {findings.length === 0 ? (
        <div style={{ color: '#166534' }}>All shared stores type-consistent — no wiring issues.</div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          {findings.map((f, i) => (
            <div key={i} style={{ borderLeft: '3px solid #f59e0b', paddingLeft: 8 }}>
              <strong>{f.severity}</strong> <code>{f.code || ''}</code> {f.where || ''} — {f.message || ''}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export default WiringAuditPanel;
