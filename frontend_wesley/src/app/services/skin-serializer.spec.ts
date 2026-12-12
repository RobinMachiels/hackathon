import { DEFAULT_CUSTOMIZATION } from './customization-store';
import {
  buildUiSkinData,
  serializeSkinIni,
  serializeUiSkinJson,
} from './skin-serializer';

describe('skin-serializer', () => {
  it('builds ui_skin.json data with exact trimmed keys', () => {
    const data = buildUiSkinData({
      ...DEFAULT_CUSTOMIZATION,
      skinname: '  Crimson Red  ',
      drivername: '  Alex Vance ',
      country: ' ITA ',
      team: ' Scuderia ',
      number: ' 04 ',
      priority: 2.9,
    });

    expect(data).toEqual({
      skinname: 'Crimson Red',
      drivername: 'Alex Vance',
      country: 'ITA',
      team: 'Scuderia',
      number: '04',
      priority: 2,
    });
  });

  it('serializes ui_skin.json with the six expected fields', () => {
    const raw = serializeUiSkinJson({
      ...DEFAULT_CUSTOMIZATION,
      skinname: '',
      drivername: '',
      country: '',
      team: '',
      number: '04',
      priority: 2,
    });

    const parsed = JSON.parse(raw) as Record<string, unknown>;
    expect(Object.keys(parsed)).toEqual([
      'skinname',
      'drivername',
      'country',
      'team',
      'number',
      'priority',
    ]);
    expect(parsed['number']).toBe('04');
    expect(parsed['priority']).toBe(2);
  });

  it('serializes skin.ini matching Assetto Corsa [driver_no_HANS] and [CREW] sections', () => {
    const ini = serializeSkinIni(DEFAULT_CUSTOMIZATION);

    expect(ini).toBe(
      [
        '[driver_no_HANS]',
        'SUIT=\\sparco\\blue',
        'GLOVES=\\sparco_racecars_arrow_rg7\\blue silver red',
        'HELMET=\\helmet_base_blue\\3',
        '',
        '[CREW]',
        'SUIT=\\type1\\purple_white',
        'HELMET=\\purple',
        'BRAND=\\bmw',
      ].join('\n'),
    );
  });

  it('normalizes leading backslashes in skin.ini values', () => {
    const ini = serializeSkinIni({
      ...DEFAULT_CUSTOMIZATION,
      driverSuit: 'sparco\\red',
      crewBrand: 'abarth',
    });

    expect(ini).toContain('SUIT=\\sparco\\red');
    expect(ini).toContain('BRAND=\\abarth');
  });
});
