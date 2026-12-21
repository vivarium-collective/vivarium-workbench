// @vitest-environment jsdom
import { describe, it, expect, afterEach } from 'vitest';
import { render, screen, cleanup } from '@testing-library/react';
import { JsonSpecPanel } from '../panels/JsonSpecPanel';

afterEach(() => cleanup());

describe('JsonSpecPanel', () => {
  it('renders the composite spec keys and values', () => {
    render(<JsonSpecPanel value={{ name: 'demo', parameters: { seed: 7 } }} />);
    const text = screen.getByTestId('json-spec').textContent || '';
    expect(text).toContain('name');
    expect(text).toContain('demo');
    expect(text).toContain('seed');
  });

  it('shows an empty-state when there is nothing to show', () => {
    render(<JsonSpecPanel value={null} />);
    expect(screen.getByText(/not resolved|no json|nothing/i)).toBeTruthy();
  });
});
