import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { CustomizationApi } from '../../services/customization-api';
import { CustomizationStore } from '../../services/customization-store';

export type ExportPreviewFile = 'ui_skin.json' | 'skin.ini';

@Component({
  selector: 'app-export-drawer',
  templateUrl: './export-drawer.html',
  styleUrl: './export-drawer.css',
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: {
    class: 'export-drawer-host',
  },
})
export class ExportDrawer {
  readonly store = inject(CustomizationStore);
  readonly api = inject(CustomizationApi);

  readonly activeFile = signal<ExportPreviewFile>('ui_skin.json');
  readonly copiedFile = signal<ExportPreviewFile | null>(null);
  readonly connectionOpen = signal<boolean>(false);
  readonly apiUrlDraft = signal<string>(this.api.apiBaseUrl());

  private copyResetTimer: ReturnType<typeof setTimeout> | null = null;

  readonly isLiveMode = computed<boolean>(() => this.api.apiBaseUrl().trim().length > 0);

  readonly activeCode = computed<string>(() =>
    this.activeFile() === 'ui_skin.json' ? this.store.uiSkinJson() : this.store.skinIni(),
  );

  readonly validationSummaryCount = computed<number>(
    () => Object.keys(this.store.validationErrors()).length,
  );

  // Switches the code preview tab between ui_skin.json and skin.ini.
  selectFile(file: ExportPreviewFile): void {
    this.activeFile.set(file);
  }

  // Copies the active serialized export text to the clipboard with temporary feedback.
  async copyActiveFile(): Promise<void> {
    const file = this.activeFile();
    const content = this.activeCode();

    try {
      if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(content);
      }
      this.copiedFile.set(file);
      if (this.copyResetTimer !== null) {
        clearTimeout(this.copyResetTimer);
      }
      this.copyResetTimer = setTimeout(() => {
        this.copiedFile.set(null);
        this.copyResetTimer = null;
      }, 2000);
    } catch {
      // ignore clipboard permission errors in restricted environments
    }
  }

  // Creates a Blob download for either ui_skin.json or skin.ini.
  downloadFile(file: ExportPreviewFile): void {
    const content = file === 'ui_skin.json' ? this.store.uiSkinJson() : this.store.skinIni();
    const mimeType = file === 'ui_skin.json' ? 'application/json;charset=utf-8' : 'text/plain;charset=utf-8';
    const blob = new Blob([content], { type: mimeType });
    const url = URL.createObjectURL(blob);

    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = file;
    anchor.style.display = 'none';
    document.body.appendChild(anchor);
    anchor.click();
    document.body.removeChild(anchor);
    URL.revokeObjectURL(url);
  }

  // Toggles visibility of the backend connection configuration drawer.
  toggleConnectionPanel(): void {
    this.connectionOpen.update((open) => !open);
  }

  // Updates the draft API URL input signal.
  updateApiUrlDraft(value: string): void {
    this.apiUrlDraft.set(value);
  }

  // Applies the draft backend URL to CustomizationApi (empty switches to mock mode).
  applyApiBaseUrl(): void {
    this.api.setApiBaseUrl(this.apiUrlDraft());
    this.apiUrlDraft.set(this.api.apiBaseUrl());
  }

  // Resets backend URL to empty string so submissions use local mock mode.
  useMockMode(): void {
    this.apiUrlDraft.set('');
    this.api.setApiBaseUrl('');
  }

  // Submits the current customization and generated Assetto Corsa files to the API client.
  async submitConfiguration(): Promise<void> {
    if (!this.store.isValid() || this.api.submitting()) {
      return;
    }

    try {
      await this.api.submitCustomization({
        customization: this.store.state(),
        uiSkinJson: this.store.uiSkinData(),
        skinIni: this.store.skinIni(),
      });
    } catch {
      // error state is captured on api.lastError signal
    }
  }
}
