import { DatePipe } from '@angular/common';
import { HttpErrorResponse } from '@angular/common/http';
import { Component, OnInit, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { AuthImage } from '../../components/auth-image/auth-image';
import {
  ArtKind,
  CarOption,
  LiveryMode,
  LiverySpec,
  LiverySummary,
  RigSummary,
} from '../../models/api';
import { AuthService } from '../../services/auth.service';
import { MasterApiService } from '../../services/master-api.service';

const DEFAULT_SPEC: LiverySpec = {
  car_id: 'abarth500',
  skin_folder_name: 'custom_racing',
  skin_name: 'Custom Racing',
  brand_name: 'Custom',
  primary_color: '#121212',
  accent_color: '#C8102E',
  text_color: '#F5F5F5',
  logo_path: null,
  pattern_path: null,
  plate_text: 'CUSTOM',
  country_code: 'BE',
  country_name: 'Belgium',
  driver_name: 'Custom Driver',
  team_name: 'Custom Racing',
  car_number: '01',
  base_skin: 'black_red',
};

function sanitizeFolderSlug(value: string): string {
  const cleaned = value
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '');
  return cleaned || 'custom_skin';
}

function extractApiError(error: unknown, fallback: string): string {
  if (error instanceof HttpErrorResponse) {
    const body = error.error;
    if (typeof body === 'object' && body !== null && 'detail' in body) {
      const detail = (body as { detail: unknown }).detail;
      if (typeof detail === 'string') {
        return detail;
      }
      return JSON.stringify(detail);
    }
    return `${fallback} (${error.status})`;
  }
  return error instanceof Error ? error.message : fallback;
}

@Component({
  selector: 'app-livery-studio-page',
  imports: [AuthImage, DatePipe, RouterLink],
  templateUrl: './livery-studio.html',
  styleUrl: './livery-studio.css',
  host: {
    class: 'livery-studio-host',
  },
})
export class LiveryStudioPage implements OnInit {
  private readonly api = inject(MasterApiService);
  protected readonly auth = inject(AuthService);

  // Cars & Rigs
  protected readonly cars = signal<CarOption[]>([]);
  protected readonly rigs = signal<RigSummary[]>([]);
  protected readonly loadingCars = signal<boolean>(false);

  // Builder state
  protected readonly mode = signal<LiveryMode>('brand');
  protected readonly companyQuery = signal<string>('');
  protected readonly lookingUpBrand = signal<boolean>(false);
  protected readonly brandSourceLabel = signal<string | null>(null);
  protected readonly brandLogoPreviewUrl = signal<string | null>(null);

  protected readonly spec = signal<LiverySpec>({ ...DEFAULT_SPEC });
  protected readonly folderManuallyEdited = signal<boolean>(false);
  protected readonly artPrompt = signal<string>('');
  protected readonly artKind = signal<ArtKind>('pattern');

  protected readonly compiling = signal<boolean>(false);
  protected readonly studioBanner = signal<{ kind: 'success' | 'error'; text: string } | null>(null);

  // Active Preview
  protected readonly activeLivery = signal<LiverySummary | null>(null);

  // Livery Library
  protected readonly libraryItems = signal<LiverySummary[]>([]);
  protected readonly libraryTotal = signal<number>(0);
  protected readonly libraryLoading = signal<boolean>(false);
  protected readonly filterCarId = signal<string>('');
  protected readonly searchQuery = signal<string>('');
  protected readonly selectedSingleRig = signal<string>('');
  protected readonly deployingKey = signal<string | null>(null);
  protected readonly deletingId = signal<string | null>(null);

  protected readonly selectedCar = computed<CarOption | null>(() => {
    const carId = this.spec().car_id;
    return this.cars().find((c) => c.car_id === carId) ?? this.cars()[0] ?? null;
  });

  protected readonly availableBaseSkins = computed<string[]>(() => {
    const car = this.selectedCar();
    return car?.base_skins?.length ? car.base_skins : ['black_red', '0_white_scorpion'];
  });

  protected readonly folderValid = computed<boolean>(() =>
    /^[a-z0-9_]+$/.test(this.spec().skin_folder_name.trim()),
  );

  protected readonly canCompile = computed<boolean>(() => {
    const current = this.spec();
    return (
      !this.compiling() &&
      current.car_id.trim().length > 0 &&
      current.skin_name.trim().length > 0 &&
      current.brand_name.trim().length > 0 &&
      this.folderValid()
    );
  });

  ngOnInit(): void {
    void this.loadInitialData();
  }

  private async loadInitialData(): Promise<void> {
    this.loadingCars.set(true);
    try {
      const [carsList, rigsList] = await Promise.all([
        this.api.getCars(),
        this.api.getRigs().catch(() => [] as RigSummary[]),
      ]);
      this.cars.set(carsList);
      this.rigs.set(rigsList);
      if (rigsList.length > 0 && !this.selectedSingleRig()) {
        this.selectedSingleRig.set(rigsList[0].id);
      }
      if (carsList.length > 0) {
        const firstCar = carsList[0];
        this.spec.update((s) => ({
          ...s,
          car_id: firstCar.car_id,
          base_skin: firstCar.base_skins[0] ?? s.base_skin,
        }));
      }
    } catch (error: unknown) {
      this.studioBanner.set({
        kind: 'error',
        text: extractApiError(error, 'Failed to load supported cars'),
      });
    } finally {
      this.loadingCars.set(false);
    }

    await this.loadLibrary();
  }

  protected setMode(nextMode: LiveryMode): void {
    this.mode.set(nextMode);
    this.studioBanner.set(null);
  }

  protected onCarChange(carId: string): void {
    const matched = this.cars().find((c) => c.car_id === carId);
    const defaultBase = matched?.base_skins[0] ?? 'black_red';
    this.spec.update((s) => ({
      ...s,
      car_id: carId,
      base_skin: defaultBase,
    }));
  }

  protected updateSpecField<K extends keyof LiverySpec>(field: K, value: LiverySpec[K]): void {
    this.spec.update((current) => {
      const updated = { ...current, [field]: value };
      if (field === 'skin_name' && !this.folderManuallyEdited() && typeof value === 'string') {
        updated.skin_folder_name = sanitizeFolderSlug(value);
      }
      return updated;
    });
  }

  protected onFolderNameInput(raw: string): void {
    this.folderManuallyEdited.set(true);
    this.spec.update((current) => ({
      ...current,
      skin_folder_name: raw.toLowerCase().replace(/[^a-z0-9_]/g, '_'),
    }));
  }

  protected async onLookupBrand(event: Event): Promise<void> {
    event.preventDefault();
    const company = this.companyQuery().trim();
    if (!company || this.lookingUpBrand()) {
      return;
    }

    this.lookingUpBrand.set(true);
    this.studioBanner.set(null);

    try {
      const carId = this.spec().car_id || 'abarth500';
      const result = await this.api.lookupBrand({
        company_name: company,
        car_id: carId,
      });

      const resolvedDefaults = result.spec ?? result.livery_defaults ?? {};
      this.spec.update((current) => ({
        ...current,
        ...resolvedDefaults,
        car_id: carId,
        brand_name: resolvedDefaults.brand_name ?? result.brand_name ?? company,
        primary_color: resolvedDefaults.primary_color ?? result.primary_color ?? current.primary_color,
        accent_color: resolvedDefaults.accent_color ?? result.accent_color ?? current.accent_color,
        text_color: resolvedDefaults.text_color ?? result.text_color ?? current.text_color,
        logo_path: resolvedDefaults.logo_path ?? null,
      }));
      this.folderManuallyEdited.set(true);
      this.brandLogoPreviewUrl.set(result.logo_preview_url ?? null);
      this.brandSourceLabel.set(result.source ?? 'resolved');
      this.studioBanner.set({
        kind: 'success',
        text: `Autofilled brand palette & identity for ${result.brand_name ?? company}.`,
      });
    } catch (error: unknown) {
      this.studioBanner.set({
        kind: 'error',
        text: extractApiError(error, 'Brand lookup failed'),
      });
    } finally {
      this.lookingUpBrand.set(false);
    }
  }

  protected async onCompileLivery(event: Event): Promise<void> {
    event.preventDefault();
    if (!this.canCompile()) {
      return;
    }

    this.compiling.set(true);
    this.studioBanner.set(null);

    const currentSpec = this.spec();
    const prompt = this.artPrompt().trim();

    try {
      const created = await this.api.createLivery({
        mode: this.mode(),
        spec: {
          ...currentSpec,
          plate_text: currentSpec.plate_text.trim().toUpperCase().slice(0, 8) || 'CUSTOM',
          country_code: currentSpec.country_code.trim().toUpperCase().slice(0, 2) || 'BE',
        },
        art_prompt: prompt ? prompt : null,
        art_kind: this.artKind(),
      });

      this.activeLivery.set(created);
      this.studioBanner.set({
        kind: 'success',
        text: `Compiled "${created.skin_name}" (${created.car_id}/${created.skin_folder_name}). Ready to sync!`,
      });
      await this.loadLibrary();
    } catch (error: unknown) {
      this.studioBanner.set({
        kind: 'error',
        text: extractApiError(error, 'Livery compilation failed'),
      });
    } finally {
      this.compiling.set(false);
    }
  }

  protected async loadLibrary(): Promise<void> {
    this.libraryLoading.set(true);
    try {
      const res = await this.api.listLiveries({
        car_id: this.filterCarId() || undefined,
        q: this.searchQuery() || undefined,
        limit: 50,
      });
      this.libraryItems.set(res.items);
      this.libraryTotal.set(res.total);
      if (!this.activeLivery() && res.items.length > 0) {
        this.activeLivery.set(res.items[0]);
      }
    } catch (error: unknown) {
      this.studioBanner.set({
        kind: 'error',
        text: extractApiError(error, 'Failed to load livery library'),
      });
    } finally {
      this.libraryLoading.set(false);
    }
  }

  protected onSearchSubmit(event: Event): void {
    event.preventDefault();
    void this.loadLibrary();
  }

  protected selectPreview(livery: LiverySummary): void {
    this.activeLivery.set(livery);
  }

  protected async deployLivery(livery: LiverySummary, target: 'all' | string): Promise<void> {
    const opKey = `${livery.id}:${target}`;
    if (this.deployingKey()) {
      return;
    }

    this.deployingKey.set(opKey);
    this.studioBanner.set(null);

    try {
      const res = await this.api.deployLivery({
        livery_id: livery.id,
        target: target === 'all' ? 'all' : [target],
      });
      const count = res.jobs.length;
      const targetLabel = target === 'all' ? 'all rigs' : target;
      this.studioBanner.set({
        kind: 'success',
        text: `Queued ${count} deploy job${count === 1 ? '' : 's'} for "${livery.skin_name}" -> ${targetLabel}.`,
      });
    } catch (error: unknown) {
      this.studioBanner.set({
        kind: 'error',
        text: extractApiError(error, 'Failed to queue deploy job'),
      });
    } finally {
      this.deployingKey.set(null);
    }
  }

  protected async deleteLivery(livery: LiverySummary): Promise<void> {
    if (!this.auth.isAdmin() || this.deletingId()) {
      return;
    }
    this.deletingId.set(livery.id);
    this.studioBanner.set(null);

    try {
      await this.api.deleteLivery(livery.id);
      if (this.activeLivery()?.id === livery.id) {
        this.activeLivery.set(null);
      }
      this.studioBanner.set({
        kind: 'success',
        text: `Deleted "${livery.skin_name}" from Master Box library.`,
      });
      await this.loadLibrary();
    } catch (error: unknown) {
      this.studioBanner.set({
        kind: 'error',
        text: extractApiError(error, 'Failed to delete livery'),
      });
    } finally {
      this.deletingId.set(null);
    }
  }
}
