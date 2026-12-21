// ViewTabs — the composite viewer's top tab strip (full-viewer layout).
//
// A flush, full-bleed strip (no card bubble) matching the workbench's dock
// menu bars: one row of role="tab" buttons with a bottom border, the active
// one underlined/tinted. It picks WHICH VIEW of the composite is shown
// (Graph · Outputs · Wiring · JSON); the drill-in sub-composite tabs (which
// COMPOSITE) are a separate, orthogonal row owned by App.
export type MainTab = 'graph' | 'outputs' | 'wiring' | 'json';

export interface ViewTabSpec {
  id: MainTab;
  label: string;
  badge?: string;
}

export interface ViewTabsProps {
  active: MainTab;
  tabs: ViewTabSpec[];
  onSelect: (id: MainTab) => void;
}

export function ViewTabs({ active, tabs, onSelect }: ViewTabsProps) {
  return (
    <div
      role="tablist"
      className="loom-viewtabs"
      style={{
        display: 'flex', alignItems: 'stretch', gap: 2,
        padding: '0 10px', background: '#f8fafc',
        borderBottom: '1px solid #e5e7eb', flex: '0 0 auto',
        overflowX: 'auto',
      }}
    >
      {tabs.map((t) => {
        const isActive = t.id === active;
        return (
          <button
            key={t.id}
            type="button"
            role="tab"
            aria-selected={isActive}
            onClick={() => onSelect(t.id)}
            className={'loom-viewtab' + (isActive ? ' is-active' : '')}
            style={{
              display: 'inline-flex', alignItems: 'center', gap: 6,
              padding: '8px 14px', border: 'none', background: 'transparent',
              cursor: 'pointer', whiteSpace: 'nowrap',
              fontSize: 13, fontWeight: isActive ? 600 : 500,
              color: isActive ? '#2563eb' : '#64748b',
              borderBottom: '2px solid ' + (isActive ? '#2563eb' : 'transparent'),
              marginBottom: -1,
            }}
          >
            <span>{t.label}</span>
            {t.badge && (
              <span
                className="loom-viewtab-badge"
                style={{
                  fontSize: 10, fontWeight: 600, lineHeight: 1,
                  padding: '2px 6px', borderRadius: 9,
                  background: '#dcfce7', color: '#166534',
                }}
              >
                {t.badge}
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}

export default ViewTabs;
