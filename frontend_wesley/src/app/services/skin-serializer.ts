import { RacecarCustomization, UiSkinJson } from '../models/customization';

function normalizeIniValue(value: string): string {
  const trimmed = value.trim();
  if (!trimmed) {
    return '\\';
  }
  return trimmed.startsWith('\\') ? trimmed : `\\${trimmed}`;
}

// Builds the plain object matching Assetto Corsa's ui_skin.json schema.
export function buildUiSkinData(state: RacecarCustomization): UiSkinJson {
  return {
    skinname: state.skinname.trim(),
    drivername: state.drivername.trim(),
    country: state.country.trim(),
    team: state.team.trim(),
    number: state.number.trim(),
    priority: Number.isFinite(state.priority) ? Math.trunc(state.priority) : 1,
  };
}

// Serializes the ui_skin.json payload with 2-space indentation.
export function serializeUiSkinJson(state: RacecarCustomization): string {
  return JSON.stringify(buildUiSkinData(state), null, 2);
}

// Serializes [driver_no_HANS] and [CREW] sections matching Assetto Corsa skin.ini format.
export function serializeSkinIni(state: RacecarCustomization): string {
  const lines = [
    '[driver_no_HANS]',
    `SUIT=${normalizeIniValue(state.driverSuit)}`,
    `GLOVES=${normalizeIniValue(state.driverGloves)}`,
    `HELMET=${normalizeIniValue(state.driverHelmet)}`,
    '',
    '[CREW]',
    `SUIT=${normalizeIniValue(state.crewSuit)}`,
    `HELMET=${normalizeIniValue(state.crewHelmet)}`,
    `BRAND=${normalizeIniValue(state.crewBrand)}`,
  ];

  return lines.join('\n');
}
