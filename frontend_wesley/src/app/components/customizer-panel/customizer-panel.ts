import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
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
} from '../../models/car-catalog';
import { PaintPreset, RacecarCustomization } from '../../models/customization';
import { CustomizationStore } from '../../services/customization-store';

export type CustomizerTab = 'exterior' | 'identity' | 'driver' | 'crew';

interface TabItem {
  id: CustomizerTab;
  label: string;
}

const TABS: readonly TabItem[] = [
  { id: 'exterior', label: 'Exterior' },
  { id: 'identity', label: 'Identity' },
  { id: 'driver', label: 'Driver' },
  { id: 'crew', label: 'Crew' },
];

const COUNTRY_QUICK_CODES: readonly string[] = ['ITA', 'GBR', 'DEU', 'USA', 'FRA', 'JPN'];

type TextFieldKey = 'skinname' | 'drivername' | 'team' | 'country' | 'number';
type ColorFieldKey = 'primaryColor' | 'secondaryColor' | 'accentColor';

@Component({
  selector: 'app-customizer-panel',
  imports: [],
  templateUrl: './customizer-panel.html',
  styleUrl: './customizer-panel.css',
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: {
    class: 'customizer-panel studio-panel',
  },
})
export class CustomizerPanel {
  protected readonly store = inject(CustomizationStore);

  protected readonly tabs = TABS;
  protected readonly activeTab = signal<CustomizerTab>('exterior');

  protected readonly carModels = CAR_MODELS;
  protected readonly paintPresets = PAINT_PRESETS;
  protected readonly finishOptions = FINISH_OPTIONS;
  protected readonly liveryStyles = LIVERY_STYLES;
  protected readonly countryCodes = COUNTRY_QUICK_CODES;

  protected readonly driverSuits = DRIVER_SUITS;
  protected readonly driverGloves = DRIVER_GLOVES;
  protected readonly driverHelmets = DRIVER_HELMETS;

  protected readonly crewSuits = CREW_SUITS;
  protected readonly crewHelmets = CREW_HELMETS;
  protected readonly crewBrands = CREW_BRANDS;

  protected readonly state = this.store.state;
  protected readonly errors = this.store.validationErrors;

  protected readonly priorityInputValue = computed(() => {
    const val = this.state().priority;
    return Number.isFinite(val) ? String(val) : '';
  });

  // Switches the active configuration tab.
  protected selectTab(tab: CustomizerTab): void {
    this.activeTab.set(tab);
  }

  // Supports left, right, home, and end keyboard navigation across tabs.
  protected onTabKeyDown(event: KeyboardEvent, currentIndex: number): void {
    let nextIndex = currentIndex;
    if (event.key === 'ArrowRight') {
      nextIndex = (currentIndex + 1) % this.tabs.length;
    } else if (event.key === 'ArrowLeft') {
      nextIndex = (currentIndex - 1 + this.tabs.length) % this.tabs.length;
    } else if (event.key === 'Home') {
      nextIndex = 0;
    } else if (event.key === 'End') {
      nextIndex = this.tabs.length - 1;
    } else {
      return;
    }

    event.preventDefault();
    const nextTab = this.tabs[nextIndex];
    this.activeTab.set(nextTab.id);

    const target = event.currentTarget as HTMLElement | null;
    const nextButton = target?.parentElement?.querySelector<HTMLElement>(
      `#tab-${nextTab.id}`,
    );
    nextButton?.focus();
  }

  // Checks whether a paint preset matches the active paint colors and finish.
  protected isPresetActive(preset: PaintPreset): boolean {
    const current = this.state();
    return (
      current.primaryColor.toLowerCase() === preset.hex.toLowerCase() &&
      current.secondaryColor.toLowerCase() === preset.secondaryHex.toLowerCase() &&
      current.finish === preset.finish
    );
  }

  // Patches a hex color field from a native color input event.
  protected onColorInput(field: ColorFieldKey, event: Event): void {
    const input = event.target as HTMLInputElement;
    this.store.patch({ [field]: input.value } as Partial<RacecarCustomization>);
  }

  // Patches a text identity field from an input event.
  protected onTextInput(field: TextFieldKey, event: Event): void {
    const input = event.target as HTMLInputElement;
    this.store.patch({ [field]: input.value } as Partial<RacecarCustomization>);
  }

  // Parses and patches the race priority integer (1-99) from an input event.
  protected onPriorityInput(event: Event): void {
    const raw = (event.target as HTMLInputElement).value.trim();
    if (!raw) {
      this.store.patch({ priority: Number.NaN });
      return;
    }
    const parsed = Number(raw);
    this.store.patch({ priority: parsed });
  }
}
