// ---------- Core Domain Types ----------

export type FinishType = 'gloss' | 'metallic' | 'matte';

export type LiveryStyle = 'solid' | 'stripe' | 'two-tone';

export interface CarModel {
  id: string;
  name: string;
  brand: string;
  carClass: string;
  specs: {
    power: string;
    torque: string;
    weight: string;
  };
  previewImageUrl: string | null;
  liveryImageUrl: string | null;
  hasPreviewAssets: boolean;
  fallbackAccent: string;
  defaultBrand: string;
  defaultPrimaryColor: string;
}

export interface PaintPreset {
  id: string;
  name: string;
  hex: string;
  secondaryHex: string;
  finish: FinishType;
}

export interface GearOption {
  id: string;
  label: string;
  value: string;
  swatchHex: string;
  category?: string;
}

// ---------- State & Serialization Contracts ----------

export interface RacecarCustomization {
  carId: string;
  skinname: string;
  drivername: string;
  country: string;
  team: string;
  number: string;
  priority: number;
  primaryColor: string;
  secondaryColor: string;
  accentColor: string;
  finish: FinishType;
  liveryStyle: LiveryStyle;
  driverSuit: string;
  driverGloves: string;
  driverHelmet: string;
  crewSuit: string;
  crewHelmet: string;
  crewBrand: string;
}

export interface UiSkinJson {
  skinname: string;
  drivername: string;
  country: string;
  team: string;
  number: string;
  priority: number;
}

export interface CustomizationSubmitPayload {
  customization: RacecarCustomization;
  uiSkinJson: UiSkinJson;
  skinIni: string;
}

export interface CustomizationSubmitResult {
  ok: boolean;
  mode: 'mock' | 'api';
  skinId: string;
  timestamp: string;
  message: string;
}

export interface ValidationErrors {
  skinname?: string;
  drivername?: string;
  country?: string;
  team?: string;
  number?: string;
  priority?: string;
}
