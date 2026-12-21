// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, cleanup, fireEvent } from '@testing-library/react';
import { ViewTabs } from '../panels/ViewTabs';

afterEach(() => cleanup());

describe('ViewTabs', () => {
  const tabs = [
    { id: 'graph' as const, label: 'Graph' },
    { id: 'outputs' as const, label: 'Outputs' },
  ];

  it('renders each tab label', () => {
    render(<ViewTabs active="graph" tabs={tabs} onSelect={() => {}} />);
    expect(screen.getByRole('tab', { name: 'Graph' })).toBeTruthy();
    expect(screen.getByRole('tab', { name: 'Outputs' })).toBeTruthy();
  });

  it('marks the active tab selected', () => {
    render(<ViewTabs active="graph" tabs={tabs} onSelect={() => {}} />);
    expect(screen.getByRole('tab', { name: 'Graph' }).getAttribute('aria-selected')).toBe('true');
    expect(screen.getByRole('tab', { name: 'Outputs' }).getAttribute('aria-selected')).toBe('false');
  });

  it('calls onSelect with the clicked tab id', () => {
    const onSelect = vi.fn();
    render(<ViewTabs active="graph" tabs={tabs} onSelect={onSelect} />);
    fireEvent.click(screen.getByRole('tab', { name: 'Outputs' }));
    expect(onSelect).toHaveBeenCalledWith('outputs');
  });

  it('renders a badge when a tab supplies one', () => {
    render(<ViewTabs active="graph" tabs={[{ id: 'outputs', label: 'Outputs', badge: 'run ready' }]} onSelect={() => {}} />);
    expect(screen.getByText('run ready')).toBeTruthy();
  });
});
