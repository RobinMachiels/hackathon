import { computed, Injectable, signal } from '@angular/core';
import {
  CAR_MODELS,
  CREW_BRANDS,
  CREW_HELMETS,
  CREW_SUITS,
  DRIVER_GLOVES,
  DRIVER_HELMETS,
  DRIVER_SUITS,
  FINISH_OPTIONS,
  LIVERY_STYLES,
  PAINT_PRESETS,
} from '../models/car-catalog';
import {
  CarModel,
  RacecarCustomization,
  UiSkinJson,
  ValidationErrors,
} from '../models/customization';
import {
  buildUiSkinData,
  serializeSkinIni,
  serializeUiSkinJson,
} from './skin-serializer';

// ---------- Default State ----------

export const DEFAULT_CUSTOMIZATION: RacecarCustomization = {
  carId: 'crimson_red',
  skinname: 'Crimson Red 04',
  drivername: 'Alex Vance',
  country: 'ITA',
  team: 'Scuderia Crimson',
  number: '04',
  priority: 2,
  primaryColor: '#9e0b22',
  secondaryColor: '#1c1f24',
  accentColor: '#eef1f5',
  finish: 'metallic',
  liveryStyle: 'stripe',
  driverSuit: '\\sparco\\blue',
  driverGloves: '\\sparco_racecars_arrow_rg7\\blue silver red',
  driverHelmet: '\\helmet_base_blue\\3',
  crewSuit: '\\type1\\purple_white',
  crewHelmet: '\\purple',
  crewBrand: '\\bmw',
};

function pickRandom<T>(items: readonly T[]): T {
  return items[Math.floor(Math.random() * items.length)];
}

function validateCustomization(state: RacecarCustomization): ValidationErrors {
  const errors: ValidationErrors = {};

  const skinname = state.skinname.trim();
  if (!skinname) {
    errors.skinname = 'Skin name is required.';
  } else if (skinname.length > 64) {
    errors.skinname = 'Skin name must be 64 characters or fewer.';
  }

  const drivername = state.drivername.trim();
  if (!drivername) {
    errors.drivername = 'Driver name is required.';
  } else if (drivername.length > 64) {
    errors.drivername = 'Driver name must be 64 characters or fewer.';
  }

  if (state.country.trim().length > 32) {
    errors.country = 'Country must be 32 characters or fewer.';
  }

  if (state.team.trim().length > 64) {
    errors.team = 'Team must be 64 characters or fewer.';
  }

  const carNumber = state.number.trim();
  if (!carNumber) {
    errors.number = 'Car number is required.';
  } else if (!/^\d{1,3}$/.test(carNumber)) {
    errors.number = 'Car number must be 1 to 3 digits.';
  }

  if (!Number.isInteger(state.priority) || state.priority < 1 || state.priority > 99) {
    errors.priority = 'Priority must be an integer between 1 and 99.';
  }

  return errors;
}

// Computes a preview gradient reflecting the current colors, livery layout, and paint finish.
function buildLiveryGradient(state: RacecarCustomization): string {
  const sheen =
    state.finish === 'gloss'
      ? 'rgba(255, 255, 255, 0.22)'
      : state.finish === 'metallic'
        ? 'rgba(215, 224, 240, 0.14)'
        : 'rgba(0, 0, 0, 0.12)';

  switch (state.liveryStyle) {
    case 'stripe':
      return `linear-gradient(125deg, ${state.primaryColor} 0%, ${state.primaryColor} 41%, ${state.accentColor} 41%, ${state.accentColor} 45%, ${state.secondaryColor} 45%, ${state.secondaryColor} 55%, ${state.accentColor} 55%, ${state.accentColor} 59%, ${state.primaryColor} 59%, ${state.primaryColor} 100%), linear-gradient(180deg, ${sheen}, transparent)`;
    case 'two-tone':
      return `linear-gradient(135deg, ${state.primaryColor} 0%, ${state.primaryColor} 52%, ${state.secondaryColor} 52%, ${state.secondaryColor} 92%, ${state.accentColor} 92%, ${state.accentColor} 100%)`;
    case 'solid':
    default:
      return `linear-gradient(145deg, ${state.primaryColor} 0%, ${state.primaryColor} 72%, ${sheen} 100%)`;
  }
}

// ---------- Signal Store ----------

@Injectable({ providedIn: 'root' })
export class CustomizationStore {
  private readonly stateSignal = signal<RacecarCustomization>({ ...DEFAULT_CUSTOMIZATION });

  readonly state = this.stateSignal.asReadonly();

  readonly selectedCar = computed<CarModel>(() => {
    const carId = this.stateSignal().carId;
    return CAR_MODELS.find((car) => car.id === carId) ?? CAR_MODELS[0];
  });

  readonly uiSkinData = computed<UiSkinJson>(() => buildUiSkinData(this.stateSignal()));

  readonly uiSkinJson = computed<string>(() => serializeUiSkinJson(this.stateSignal()));

  readonly skinIni = computed<string>(() => serializeSkinIni(this.stateSignal()));

  readonly validationErrors = computed<ValidationErrors>(() =>
    validateCustomization(this.stateSignal()),
  );

  readonly isValid = computed<boolean>(() => Object.keys(this.validationErrors()).length === 0);

  readonly liveryGradient = computed<string>(() => buildLiveryGradient(this.stateSignal()));

  // Merges partial updates into the current customization state.
  patch(partial: Partial<RacecarCustomization>): void {
    this.stateSignal.update((current) => ({ ...current, ...partial }));
  }

  // Switches the active car model and aligns its default crew brand when matched.
  selectCar(carId: string): void {
    const car = CAR_MODELS.find((item) => item.id === carId);
    if (!car) {
      return;
    }

    this.stateSignal.update((current) => ({
      ...current,
      carId: car.id,
      crewBrand: car.defaultBrand,
    }));
  }

  // Applies a paint preset's primary color, secondary color, and finish.
  applyPaintPreset(presetId: string): void {
    const preset = PAINT_PRESETS.find((item) => item.id === presetId);
    if (!preset) {
      return;
    }

    this.stateSignal.update((current) => ({
      ...current,
      primaryColor: preset.hex,
      secondaryColor: preset.secondaryHex,
      finish: preset.finish,
    }));
  }

  // Generates a randomized valid racecar livery and pit gear configuration.
  randomize(): void {
    const car = pickRandom(CAR_MODELS);
    const preset = pickRandom(PAINT_PRESETS);
    const accent = pickRandom(PAINT_PRESETS);
    const finish = pickRandom(FINISH_OPTIONS).id;
    const liveryStyle = pickRandom(LIVERY_STYLES).id;
    const driverSuit = pickRandom(DRIVER_SUITS).value;
    const driverGloves = pickRandom(DRIVER_GLOVES).value;
    const driverHelmet = pickRandom(DRIVER_HELMETS).value;
    const crewSuit = pickRandom(CREW_SUITS).value;
    const crewHelmet = pickRandom(CREW_HELMETS).value;
    const crewBrand = pickRandom(CREW_BRANDS).value;
    const randomNum = String(Math.floor(Math.random() * 98) + 1).padStart(2, '0');

    this.stateSignal.update((current) => ({
      ...current,
      carId: car.id,
      skinname: `${preset.name} ${randomNum}`,
      number: randomNum,
      primaryColor: preset.hex,
      secondaryColor: preset.secondaryHex,
      accentColor: accent.hex,
      finish,
      liveryStyle,
      driverSuit,
      driverGloves,
      driverHelmet,
      crewSuit,
      crewHelmet,
      crewBrand,
    }));
  }

  // Restores the store back to its initial studio defaults.
  reset(): void {
    this.stateSignal.set({ ...DEFAULT_CUSTOMIZATION });
  }
}
