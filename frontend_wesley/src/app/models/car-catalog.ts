import { CarModel, FinishType, GearOption, LiveryStyle, PaintPreset } from './customization';

// ---------- Car Models ----------

export const CAR_MODELS: readonly CarModel[] = [
  {
    id: 'crimson_red',
    name: 'BMW 1M Coupe',
    brand: 'BMW',
    carClass: 'Street GT',
    specs: {
      power: '340 bhp',
      torque: '450 Nm',
      weight: '1495 kg',
    },
    previewImageUrl: 'assets/cars/crimson_red/preview.jpg',
    liveryImageUrl: 'assets/cars/crimson_red/livery.png',
    hasPreviewAssets: true,
    fallbackAccent: '#9e0b22',
    defaultBrand: '\\bmw',
    defaultPrimaryColor: '#9e0b22',
  },
  {
    id: 'abarth500',
    name: 'Abarth 500 EsseEsse',
    brand: 'Abarth',
    carClass: 'Club Hatch',
    specs: {
      power: '160 bhp',
      torque: '230 Nm',
      weight: '1025 kg',
    },
    previewImageUrl: 'assets/cars/abarth500/preview.jpg',
    liveryImageUrl: 'assets/cars/abarth500/livery.png',
    hasPreviewAssets: true,
    fallbackAccent: '#c8102e',
    defaultBrand: '\\abarth',
    defaultPrimaryColor: '#eef1f5',
  },
];

// ---------- Paint & Livery Options ----------

export const PAINT_PRESETS: readonly PaintPreset[] = [
  {
    id: 'crimson-red',
    name: 'Crimson Red',
    hex: '#9e0b22',
    secondaryHex: '#1c1f24',
    finish: 'metallic',
  },
  {
    id: 'pearl-white',
    name: 'Pearl White',
    hex: '#eef1f5',
    secondaryHex: '#c8102e',
    finish: 'gloss',
  },
  {
    id: 'racing-blue',
    name: 'Racing Blue',
    hex: '#1557b0',
    secondaryHex: '#eef1f5',
    finish: 'metallic',
  },
  {
    id: 'carbon-black',
    name: 'Carbon Black',
    hex: '#1c1f24',
    secondaryHex: '#c8102e',
    finish: 'matte',
  },
  {
    id: 'racing-yellow',
    name: 'Racing Yellow',
    hex: '#d99b00',
    secondaryHex: '#1c1f24',
    finish: 'gloss',
  },
  {
    id: 'emerald-green',
    name: 'Emerald Green',
    hex: '#0f6b4a',
    secondaryHex: '#d99b00',
    finish: 'metallic',
  },
];

export const FINISH_OPTIONS: readonly { id: FinishType; label: string }[] = [
  { id: 'gloss', label: 'Gloss' },
  { id: 'metallic', label: 'Metallic' },
  { id: 'matte', label: 'Matte' },
];

export const LIVERY_STYLES: readonly { id: LiveryStyle; label: string }[] = [
  { id: 'solid', label: 'Solid' },
  { id: 'stripe', label: 'Racing Stripe' },
  { id: 'two-tone', label: 'Two-Tone' },
];

// ---------- Driver Gear Catalog ----------

export const DRIVER_SUITS: readonly GearOption[] = [
  { id: 'sparco-blue', label: 'Sparco Blue', value: '\\sparco\\blue', swatchHex: '#1557b0', category: 'Sparco' },
  { id: 'sparco-red', label: 'Sparco Red', value: '\\sparco\\red', swatchHex: '#c8102e', category: 'Sparco' },
  { id: 'sparco-white', label: 'Sparco White', value: '\\sparco\\white', swatchHex: '#eef1f5', category: 'Sparco' },
  { id: 'sparco-black', label: 'Sparco Black', value: '\\sparco\\black', swatchHex: '#1c1f24', category: 'Sparco' },
];

export const DRIVER_GLOVES: readonly GearOption[] = [
  {
    id: 'arrow-rg7-blue-silver-red',
    label: 'Arrow RG7 Blue / Silver / Red',
    value: '\\sparco_racecars_arrow_rg7\\blue silver red',
    swatchHex: '#1557b0',
    category: 'Racecars Arrow RG7',
  },
  {
    id: 'arrow-rg7-red-silver-black',
    label: 'Arrow RG7 Red / Silver / Black',
    value: '\\sparco_racecars_arrow_rg7\\red_silver_black',
    swatchHex: '#c8102e',
    category: 'Racecars Arrow RG7',
  },
  {
    id: 'arrow-rg7-white-black-red',
    label: 'Arrow RG7 White / Black / Red',
    value: '\\sparco_racecars_arrow_rg7\\white_black_red',
    swatchHex: '#eef1f5',
    category: 'Racecars Arrow RG7',
  },
  {
    id: 'tide-rg9-red',
    label: 'Tide RG9 Red',
    value: '\\sparco_racecars_tide_rg9\\red',
    swatchHex: '#9e0b22',
    category: 'Racecars Tide RG9',
  },
  {
    id: 'roadcars-rg31-blue',
    label: 'Roadcars RG3.1 Blue',
    value: '\\sparco_roadcars_rg3.1\\blue',
    swatchHex: '#1d4ed8',
    category: 'Roadcars RG3.1',
  },
  {
    id: 'roadcars-rg31-red',
    label: 'Roadcars RG3.1 Red',
    value: '\\sparco_roadcars_rg3.1\\red',
    swatchHex: '#b91c1c',
    category: 'Roadcars RG3.1',
  },
  {
    id: 'roadcars-rg31-black',
    label: 'Roadcars RG3.1 Black',
    value: '\\sparco_roadcars_rg3.1\\black',
    swatchHex: '#1c1f24',
    category: 'Roadcars RG3.1',
  },
];

export const DRIVER_HELMETS: readonly GearOption[] = [
  { id: 'helmet-blue-3', label: 'Base Blue #3', value: '\\helmet_base_blue\\3', swatchHex: '#1557b0', category: 'Blue' },
  { id: 'helmet-blue-7', label: 'Base Blue #7', value: '\\helmet_base_blue\\7', swatchHex: '#1d4ed8', category: 'Blue' },
  { id: 'helmet-red-5', label: 'Base Red #5', value: '\\helmet_base_red\\5', swatchHex: '#c8102e', category: 'Red' },
  { id: 'helmet-red-6', label: 'Base Red #6', value: '\\helmet_base_red\\6', swatchHex: '#9e0b22', category: 'Red' },
  { id: 'helmet-white-4', label: 'Base White #4', value: '\\helmet_base_white\\4', swatchHex: '#eef1f5', category: 'White' },
  { id: 'helmet-white-5', label: 'Base White #5', value: '\\helmet_base_white\\5', swatchHex: '#d5dbe5', category: 'White' },
  { id: 'helmet-black-4', label: 'Base Black #4', value: '\\helmet_base_black\\4', swatchHex: '#1c1f24', category: 'Black' },
];

// ---------- Pit Crew Catalog ----------

export const CREW_SUITS: readonly GearOption[] = [
  { id: 'crew-type1-purple-white', label: 'Type 1 Purple / White', value: '\\type1\\purple_white', swatchHex: '#6d28d9' },
  { id: 'crew-type1-red-black', label: 'Type 1 Red / Black', value: '\\type1\\red_black', swatchHex: '#c8102e' },
  { id: 'crew-type1-blue-white', label: 'Type 1 Blue / White', value: '\\type1\\blue_white', swatchHex: '#1557b0' },
  { id: 'crew-type1-blue-black', label: 'Type 1 Blue / Black', value: '\\type1\\blue_black', swatchHex: '#1e3a8a' },
  { id: 'crew-type1-white-black', label: 'Type 1 White / Black', value: '\\type1\\white_black', swatchHex: '#eef1f5' },
  { id: 'crew-type1-red-white', label: 'Type 1 Red / White', value: '\\type1\\red_white', swatchHex: '#9e0b22' },
];

export const CREW_HELMETS: readonly GearOption[] = [
  { id: 'crew-helmet-purple', label: 'Crew Purple', value: '\\purple', swatchHex: '#6d28d9' },
  { id: 'crew-helmet-red', label: 'Crew Red', value: '\\red', swatchHex: '#c8102e' },
  { id: 'crew-helmet-white', label: 'Crew White', value: '\\white', swatchHex: '#eef1f5' },
  { id: 'crew-helmet-black', label: 'Crew Black', value: '\\black', swatchHex: '#1c1f24' },
];

export const CREW_BRANDS: readonly GearOption[] = [
  { id: 'brand-bmw', label: 'BMW Motorsport', value: '\\bmw', swatchHex: '#1557b0' },
  { id: 'brand-abarth', label: 'Abarth Racing', value: '\\abarth', swatchHex: '#c8102e' },
  { id: 'brand-abarth2', label: 'Abarth Corse Alt', value: '\\abarth2', swatchHex: '#d99b00' },
];
