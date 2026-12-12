import { HttpErrorResponse } from '@angular/common/http';
import { Component, effect, inject, input, output, signal } from '@angular/core';
import { FormField, form, pattern, required } from '@angular/forms/signals';
import { MasterApiService } from '../../services/master-api.service';

interface RigFormModel {
  id: string;
  name: string;
}

export interface TokenRevealState {
  rigId: string;
  rigName: string;
  token: string;
  action: 'created' | 'rotated';
}

@Component({
  selector: 'app-rig-provision-modal',
  imports: [FormField],
  templateUrl: './rig-provision-modal.html',
  styleUrl: './rig-provision-modal.css',
  host: {
    '(document:keydown.escape)': 'onEscape()',
  },
})
export class RigProvisionModal {
  private readonly api = inject(MasterApiService);

  readonly open = input<boolean>(false);
  readonly initialReveal = input<TokenRevealState | null>(null);
  readonly closed = output<void>();
  readonly rigUpdated = output<void>();

  protected readonly rigModel = signal<RigFormModel>({ id: '', name: '' });
  protected readonly rigForm = form(this.rigModel, (schemaPath) => {
    required(schemaPath.id, { message: 'Rig ID is required.' });
    pattern(schemaPath.id, /^[a-z0-9][a-z0-9_-]{0,63}$/, {
      message: 'Use lowercase letters, digits, hyphens, or underscores (e.g. rig-02).',
    });
    required(schemaPath.name, { message: 'Display name is required.' });
  });

  protected readonly submitting = signal<boolean>(false);
  protected readonly errorMessage = signal<string | null>(null);
  protected readonly revealedToken = signal<TokenRevealState | null>(null);
  protected readonly copied = signal<boolean>(false);

  constructor() {
    effect(() => {
      const externalReveal = this.initialReveal();
      if (this.open()) {
        this.revealedToken.set(externalReveal);
        this.errorMessage.set(null);
        this.copied.set(false);
        if (!externalReveal) {
          this.rigModel.set({ id: '', name: '' });
          this.rigForm.id().reset();
          this.rigForm.name().reset();
        }
      }
    });
  }

  protected onEscape(): void {
    if (this.open()) {
      this.closeModal();
    }
  }

  protected closeModal(): void {
    this.revealedToken.set(null);
    this.errorMessage.set(null);
    this.copied.set(false);
    this.closed.emit();
  }

  protected async onSubmit(event: Event): Promise<void> {
    event.preventDefault();
    this.rigForm.id().markAsTouched();
    this.rigForm.name().markAsTouched();

    if (this.rigForm().invalid() || this.submitting()) {
      return;
    }

    this.submitting.set(true);
    this.errorMessage.set(null);

    const payload = {
      id: this.rigModel().id.trim(),
      name: this.rigModel().name.trim(),
    };

    try {
      const created = await this.api.createRig(payload);
      this.revealedToken.set({
        rigId: created.id,
        rigName: created.name,
        token: created.rig_token,
        action: 'created',
      });
      this.rigUpdated.emit();
    } catch (error: unknown) {
      if (error instanceof HttpErrorResponse) {
        const detail =
          typeof error.error === 'object' && error.error && 'detail' in error.error
            ? String((error.error as { detail: unknown }).detail)
            : null;
        this.errorMessage.set(detail || `Failed to provision rig (${error.status}).`);
      } else {
        this.errorMessage.set('Failed to provision rig.');
      }
    } finally {
      this.submitting.set(false);
    }
  }

  protected async copyToken(): Promise<void> {
    const token = this.revealedToken()?.token;
    if (!token || typeof navigator === 'undefined' || !navigator.clipboard?.writeText) {
      return;
    }
    try {
      await navigator.clipboard.writeText(token);
      this.copied.set(true);
    } catch {
      // ignore clipboard errors in restricted environments
    }
  }
}
