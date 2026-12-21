// JsonSpecPanel — the full-viewer "JSON" tab. Renders the resolved composite
// spec as formatted, read-only JSON (the same document the header's JSON download
// produces). Pure/presentational so it is trivially testable.

export interface JsonSpecPanelProps {
  /** The composite document to show (e.g. { name, description, parameters, state }). */
  value: unknown;
}

export function JsonSpecPanel({ value }: JsonSpecPanelProps) {
  const empty = value == null
    || (typeof value === 'object' && value !== null && Object.keys(value as object).length === 0);
  if (empty) {
    return (
      <div style={{ padding: 16, color: '#94a3b8', fontSize: 13 }}>
        Composite not resolved yet — no JSON to show.
      </div>
    );
  }
  let text: string;
  try {
    text = JSON.stringify(value, null, 2);
  } catch {
    text = String(value);
  }
  return (
    <pre
      data-testid="json-spec"
      style={{
        margin: 0, padding: 16, fontSize: 12, lineHeight: 1.5,
        fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace',
        color: '#1e293b', whiteSpace: 'pre', overflow: 'auto',
      }}
    >
      {text}
    </pre>
  );
}

export default JsonSpecPanel;
