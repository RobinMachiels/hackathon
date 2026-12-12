import { ChangeDetectionStrategy, Component, computed, inject } from '@angular/core';
import {
  CREW_BRANDS,
  CREW_HELMETS,
  CREW_SUITS,
  DRIVER_GLOVES,
  DRIVER_HELMETS,
  DRIVER_SUITS,
} from '../../models/car-catalog';
import { FinishType, GearOption, LiveryStyle } from '../../models/customization';
import { CustomizationStore } from '../../services/customization-store';

// ---------- Pure Color & Gear Helpers ----------

interface HslColor {
  h: number;
  s: number;
  l: number;
}

export interface ResolvedGearItem {
  role: string;
  label: string;
  swatchHex: string;
  rawValue: string;
}

const FINISH_LABELS: Record<FinishType, string> = {
  gloss: 'Gloss',
  metallic: 'Metallic',
  matte: 'Matte',
};

const LIVERY_LABELS: Record<LiveryStyle, string> = {
  solid: 'Solid',
  stripe: 'Racing Stripe',
  'two-tone': 'Two-Tone',
};

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value));
}

// Normalizes #rgb or #rrggbb into a 6-digit #rrggbb hex string, or returns a fallback.
function normalizeHex6(hex: string, fallback = '#9e0b22'): string {
  const cleaned = hex.trim().replace('#', '');
  const full =
    cleaned.length === 3
      ? cleaned
          .split('')
          .map((ch) => ch + ch)
          .join('')
      : cleaned;

  return /^[0-9a-fA-F]{6}$/.test(full) ? `#${full.toLowerCase()}` : fallback;
}

// Parses a #rrggbb or #rgb hex string into normalized HSL components.
function hexToHsl(hex: string): HslColor {
  const full = normalizeHex6(hex, '#808080').slice(1);

  const r = parseInt(full.slice(0, 2), 16) / 255;
  const g = parseInt(full.slice(2, 4), 16) / 255;
  const b = parseInt(full.slice(4, 6), 16) / 255;

  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  const l = (max + min) / 2;

  if (max === min) {
    return { h: 0, s: 0, l };
  }

  const delta = max - min;
  const s = l > 0.5 ? delta / (2 - max - min) : delta / (max + min);

  let h = 0;
  if (max === r) {
    h = (g - b) / delta + (g < b ? 6 : 0);
  } else if (max === g) {
    h = (b - r) / delta + 2;
  } else {
    h = (r - g) / delta + 4;
  }

  return { h: h * 60, s, l };
}

function normalizeHueDelta(targetHue: number, baseHue: number): number {
  let delta = ((targetHue - baseHue + 540) % 360) - 180;
  if (delta === -180) {
    delta = 180;
  }
  return delta;
}

// Computes a CSS filter chain calibrated to the car's default paint color and finish.
function computePaintFilter(primaryHex: string, baseHex: string, finish: FinishType): string {
  const finishContrast = finish === 'gloss' ? 1.06 : finish === 'matte' ? 0.94 : 1.02;
  const finishBrightness = finish === 'matte' ? 0.94 : 1.0;

  if (primaryHex.trim().toLowerCase() === baseHex.trim().toLowerCase()) {
    const baseSat = finish === 'gloss' ? 1.05 : finish === 'matte' ? 0.9 : 1.0;
    return `saturate(${baseSat.toFixed(2)}) brightness(${finishBrightness.toFixed(2)}) contrast(${finishContrast.toFixed(2)})`;
  }

  const target = hexToHsl(primaryHex);
  const base = hexToHsl(baseHex);

  // low-saturation light paints (e.g. pearl white)
  if (target.s < 0.28 && target.l > 0.62) {
    const lightBright = clamp(1.26 * finishBrightness, 1.08, 1.38);
    return `saturate(0.10) brightness(${lightBright.toFixed(2)}) contrast(${(finishContrast + 0.04).toFixed(2)})`;
  }

  // very dark paints (e.g. carbon black)
  if (target.l < 0.2) {
    const darkBright = clamp(0.76 * finishBrightness, 0.68, 0.85);
    return `saturate(0.18) brightness(${darkBright.toFixed(2)}) contrast(${(finishContrast + 0.08).toFixed(2)})`;
  }

  const hueDelta = Math.round(normalizeHueDelta(target.h, base.h));
  const satAdjust = finish === 'matte' ? 0.88 : finish === 'gloss' ? 1.06 : 1.0;
  const satRatio = clamp((target.s / Math.max(base.s, 0.35)) * satAdjust, 0.78, 1.34);
  const brightRatio = clamp((0.86 + target.l * 0.44) * finishBrightness, 0.84, 1.24);

  return `hue-rotate(${hueDelta}deg) saturate(${satRatio.toFixed(2)}) brightness(${brightRatio.toFixed(2)}) contrast(${finishContrast.toFixed(2)})`;
}

// Resolves an Assetto Corsa INI value against catalog gear options with a clean fallback.
function resolveGearOption(
  options: readonly GearOption[],
  rawValue: string,
  role: string,
): ResolvedGearItem {
  const normalized = rawValue.trim();
  const matched = options.find((item) => item.value === normalized);

  return {
    role,
    label: matched?.label ?? (normalized || 'Unassigned'),
    swatchHex: matched?.swatchHex ?? '#6f7889',
    rawValue: normalized,
  };
}

// ---------- Component ----------

@Component({
  selector: 'app-showroom-stage',
  templateUrl: './showroom-stage.html',
  styleUrl: './showroom-stage.css',
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: {
    class: 'showroom-stage',
  },
})
export class ShowroomStage {
  readonly store = inject(CustomizationStore);
  readonly state = this.store.state;
  readonly selectedCar = this.store.selectedCar;
  readonly liveryGradient = this.store.liveryGradient;

  readonly specChips = computed(() => {
    const specs = this.selectedCar().specs;
    return [
      { label: 'Power', value: specs.power },
      { label: 'Torque', value: specs.torque },
      { label: 'Weight', value: specs.weight },
    ];
  });

  readonly isDefaultBasePaint = computed(
    () =>
      this.state().primaryColor.trim().toLowerCase() ===
      this.selectedCar().defaultPrimaryColor.trim().toLowerCase(),
  );

  readonly carImageFilter = computed(() =>
    computePaintFilter(
      this.state().primaryColor,
      this.selectedCar().defaultPrimaryColor,
      this.state().finish,
    ),
  );

  readonly paintTintGradient = computed(() => {
    const color = this.state().primaryColor;
    return `radial-gradient(ellipse 68% 54% at 50% 56%, ${color} 0%, transparent 72%)`;
  });

  readonly studioFloorGlow = computed(() => {
    const current = this.state();
    const primary = normalizeHex6(current.primaryColor);
    const secondary = normalizeHex6(current.secondaryColor, '#1c1f24');
    const accent = normalizeHex6(current.accentColor, '#eef1f5');

    if (current.liveryStyle === 'two-tone') {
      return `radial-gradient(ellipse 52% 28% at 38% 82%, ${primary}55, transparent 70%), radial-gradient(ellipse 46% 24% at 68% 80%, ${secondary}55, transparent 70%)`;
    }
    if (current.liveryStyle === 'stripe') {
      return `radial-gradient(ellipse 62% 28% at 50% 82%, ${primary}48, transparent 72%), radial-gradient(ellipse 36% 16% at 52% 84%, ${accent}30, transparent 70%)`;
    }
    return `radial-gradient(ellipse 60% 28% at 50% 82%, ${primary}4d, transparent 72%)`;
  });

  readonly finishLabel = computed(() => FINISH_LABELS[this.state().finish]);
  readonly liveryLabel = computed(() => LIVERY_LABELS[this.state().liveryStyle]);

  readonly displaySkinName = computed(() => this.state().skinname.trim() || 'Untitled Livery');
  readonly displayDriverName = computed(() => this.state().drivername.trim() || 'Unassigned Driver');
  readonly displayTeam = computed(() => this.state().team.trim() || 'Privateer Entry');
  readonly displayNumber = computed(() => this.state().number.trim() || '00');
  readonly displayCountry = computed(() => this.state().country.trim() || 'AC');
  readonly plateCountry = computed(() => this.displayCountry().slice(0, 4).toUpperCase());

  readonly driverGear = computed<readonly ResolvedGearItem[]>(() => {
    const current = this.state();
    return [
      resolveGearOption(DRIVER_SUITS, current.driverSuit, 'Suit'),
      resolveGearOption(DRIVER_GLOVES, current.driverGloves, 'Gloves'),
      resolveGearOption(DRIVER_HELMETS, current.driverHelmet, 'Helmet'),
    ];
  });

  readonly crewGear = computed<readonly ResolvedGearItem[]>(() => {
    const current = this.state();
    return [
      resolveGearOption(CREW_SUITS, current.crewSuit, 'Suit'),
      resolveGearOption(CREW_HELMETS, current.crewHelmet, 'Helmet'),
      resolveGearOption(CREW_BRANDS, current.crewBrand, 'Brand'),
    ];
  });
}
