import { Component, DestroyRef, effect, inject, input, signal } from '@angular/core';
import { MasterApiService } from '../../services/master-api.service';

@Component({
  selector: 'app-auth-image',
  template: `
    @if (objectUrl(); as resolvedUrl) {
      <img [src]="resolvedUrl" [alt]="alt()" class="auth-img" />
    } @else if (loading()) {
      <div class="auth-img-state" role="status" aria-label="Loading preview image">
        <span class="auth-img-spinner" aria-hidden="true"></span>
        <span>Loading preview…</span>
      </div>
    } @else if (hasError()) {
      <div class="auth-img-state auth-img-state--error">
        <span>Preview unavailable</span>
      </div>
    } @else {
      <div class="auth-img-state">
        <span>No preview</span>
      </div>
    }
  `,
  styles: `
    :host {
      display: block;
      width: 100%;
      height: 100%;
      overflow: hidden;
    }
    .auth-img {
      width: 100%;
      height: 100%;
      object-fit: cover;
      display: block;
    }
    .auth-img-state {
      width: 100%;
      height: 100%;
      min-height: 88px;
      display: flex;
      align-items: center;
      justify-content: center;
      gap: 0.5rem;
      font-size: 0.78rem;
      color: var(--text-secondary);
      background: rgba(10, 11, 14, 0.72);
      border: 1px dashed var(--border-subtle);
      border-radius: inherit;
      padding: 0.5rem;
      text-align: center;
    }
    .auth-img-state--error {
      color: #fecdd3;
      border-color: rgba(200, 16, 46, 0.4);
    }
    .auth-img-spinner {
      width: 14px;
      height: 14px;
      border-radius: 50%;
      border: 2px solid rgba(255, 255, 255, 0.22);
      border-top-color: var(--accent-crimson);
      animation: spin 0.75s linear infinite;
    }
    @keyframes spin {
      to {
        transform: rotate(360deg);
      }
    }
  `,
})
export class AuthImage {
  private readonly api = inject(MasterApiService);
  private readonly destroyRef = inject(DestroyRef);

  readonly src = input<string | null | undefined>(null);
  readonly alt = input<string>('Livery preview');

  protected readonly objectUrl = signal<string | null>(null);
  protected readonly loading = signal<boolean>(false);
  protected readonly hasError = signal<boolean>(false);

  private activeObjectUrl: string | null = null;
  private requestToken = 0;

  constructor() {
    this.destroyRef.onDestroy(() => {
      this.revokeCurrentUrl();
    });

    effect(() => {
      const targetSrc = this.src()?.trim() || null;
      const currentToken = ++this.requestToken;

      if (!targetSrc) {
        this.revokeCurrentUrl();
        this.objectUrl.set(null);
        this.loading.set(false);
        this.hasError.set(false);
        return;
      }

      this.loading.set(true);
      this.hasError.set(false);

      void this.loadProtectedBlob(targetSrc, currentToken);
    });
  }

  private async loadProtectedBlob(url: string, token: number): Promise<void> {
    try {
      const blob = await this.api.fetchImageBlob(url);
      if (token !== this.requestToken) {
        return;
      }
      const nextUrl = URL.createObjectURL(blob);
      this.revokeCurrentUrl();
      this.activeObjectUrl = nextUrl;
      this.objectUrl.set(nextUrl);
      this.hasError.set(false);
    } catch {
      if (token !== this.requestToken) {
        return;
      }
      this.revokeCurrentUrl();
      this.objectUrl.set(null);
      this.hasError.set(true);
    } finally {
      if (token === this.requestToken) {
        this.loading.set(false);
      }
    }
  }

  private revokeCurrentUrl(): void {
    if (this.activeObjectUrl) {
      URL.revokeObjectURL(this.activeObjectUrl);
      this.activeObjectUrl = null;
    }
  }
}
