import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import ShortlinePilot from './ShortlinePilot';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('../../api', () => ({ default: { get } }));
vi.mock('../../contexts/UiLanguageContext', () => ({ useUiLanguage: () => ({language:'en'}) }));

describe('ShortlinePilot history response', () => {
  it('keeps screening available when history returns an unexpected object', async () => {
    get.mockResolvedValue({data:{items:[],total:0}});
    render(<ShortlinePilot/>);
    expect(await screen.findByText('Unable to load HK/US history: invalid response.')).toBeInTheDocument();
    expect(screen.getByRole('button',{name:'Run HK/US screening'})).toBeEnabled();
  });
});
