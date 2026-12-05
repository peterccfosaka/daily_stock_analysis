import { describe, expect, it } from 'vitest';
import { pilotStockNames, pilotStockName } from '../pilotStockNames';

describe('pilot stock display labels', () => {
  it('contains 60 HK and 60 US symbols with nonempty bilingual labels', () => {
    const entries = Object.entries(pilotStockNames);
    expect(entries).toHaveLength(120);
    expect(entries.filter(([k]) => /^[0-9]{4}\.HK$/.test(k))).toHaveLength(60);
    expect(entries.filter(([k]) => /^[A-Z]+(?:-[A-Z]+)?$/.test(k))).toHaveLength(60);
    for (const [symbol, labels] of entries) {
      expect(labels).toHaveLength(2);
      expect(labels.every(v => typeof v === 'string' && v.trim().length > 0)).toBe(true);
      expect(pilotStockName(symbol,true)).toBe(labels[0]);
      expect(pilotStockName(symbol,false)).toBe(labels[1]);
    }
  });
  it('keeps exact symbol identity and supports HK and US labels', () => {
    expect(pilotStockName('0700.HK',true)).toBe('騰訊控股');
    expect(pilotStockName('0700.HK',false)).toBe('Tencent');
    expect(pilotStockName('TMUS',false)).toBe('T-Mobile US');
    expect(pilotStockName('BRK-B',false)).toBe('Berkshire Hathaway Class B');
  });
  it.each(['UNKNOWN.HK','700','00700','tmus','__proto__','constructor','toString',''])('does not infer identity for %s', symbol => {
    expect(pilotStockName(symbol,true)).toBe('');
    expect(pilotStockName(symbol,false)).toBe('');
  });
});
