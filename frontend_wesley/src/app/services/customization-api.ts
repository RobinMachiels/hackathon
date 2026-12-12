import { Injectable, signal } from '@angular/core';
import {
  CustomizationSubmitPayload,
  CustomizationSubmitResult,
} from '../models/customization';

// ---------- Native Fetch API Client ----------

@Injectable({ providedIn: 'root' })
export class CustomizationApi {
  readonly apiBaseUrl = signal<string>('');
  readonly submitting = signal<boolean>(false);
  readonly lastResult = signal<CustomizationSubmitResult | null>(null);
  readonly lastError = signal<string | null>(null);

  // Updates the backend base URL; empty string switches back to local mock mode.
  setApiBaseUrl(url: string): void {
    this.apiBaseUrl.set(url.trim());
  }

  // Submits customization artifacts via mock delay or POST /api/skins using native fetch.
  async submitCustomization(
    payload: CustomizationSubmitPayload,
  ): Promise<CustomizationSubmitResult> {
    this.submitting.set(true);
    this.lastError.set(null);

    try {
      const baseUrl = this.apiBaseUrl().trim().replace(/\/+$/, '');

      if (!baseUrl) {
        await new Promise<void>((resolve) => setTimeout(resolve, 500));
        const slug =
          payload.uiSkinJson.skinname
            .toLowerCase()
            .replace(/[^a-z0-9]+/g, '_')
            .replace(/^_|_$/g, '') || 'custom_skin';

        const mockResult: CustomizationSubmitResult = {
          ok: true,
          mode: 'mock',
          skinId: `${slug}_${Date.now()}`,
          timestamp: new Date().toISOString(),
          message: `Mock export prepared for "${payload.uiSkinJson.skinname || payload.customization.carId}".`,
        };
        this.lastResult.set(mockResult);
        return mockResult;
      }

      const response = await fetch(`${baseUrl}/api/skins`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          customization: payload.customization,
          uiSkinJson: payload.uiSkinJson,
          skinIni: payload.skinIni,
        }),
      });

      if (!response.ok) {
        throw new Error(`API request failed (${response.status} ${response.statusText})`);
      }

      const data = (await response.json()) as Partial<CustomizationSubmitResult>;
      const apiResult: CustomizationSubmitResult = {
        ok: data.ok ?? true,
        mode: 'api',
        skinId: data.skinId ?? `api_${Date.now()}`,
        timestamp: data.timestamp ?? new Date().toISOString(),
        message: data.message ?? 'Skin saved to API endpoint.',
      };
      this.lastResult.set(apiResult);
      return apiResult;
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Unexpected submission error';
      this.lastError.set(message);
      throw error;
    } finally {
      this.submitting.set(false);
    }
  }
}
