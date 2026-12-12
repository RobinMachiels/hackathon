import { DatePipe } from '@angular/common';
import { HttpErrorResponse } from '@angular/common/http';
import { Component, DestroyRef, OnInit, computed, inject, signal } from '@angular/core';
import { AuthImage } from '../../components/auth-image/auth-image';
import {
  RigProvisionModal,
  TokenRevealState,
} from '../../components/rig-provision-modal/rig-provision-modal';
import { DeployJob, LiverySummary, RigSummary } from '../../models/api';
import { AuthService } from '../../services/auth.service';
import { MasterApiService } from '../../services/master-api.service';

function extractApiError(error: unknown, fallback: string): string {
  if (error instanceof HttpErrorResponse) {
    const body = error.error;
    if (typeof body === 'object' && body !== null && 'detail' in body) {
      const detail = (body as { detail: unknown }).detail;
      return typeof detail === 'string' ? detail : JSON.stringify(detail);
    }
    return `${fallback} (${error.status})`;
  }
  return error instanceof Error ? error.message : fallback;
}

@Component({
  selector: 'app-rigs-board-page',
  imports: [AuthImage, RigProvisionModal, DatePipe],
  templateUrl: './rigs-board.html',
  styleUrl: './rigs-board.css',
  host: {
    class: 'rigs-board-host',
    '(document:visibilitychange)': 'onVisibilityChange()',
  },
})
export class RigsBoardPage implements OnInit {
  private readonly api = inject(MasterApiService);
  private readonly destroyRef = inject(DestroyRef);
  protected readonly auth = inject(AuthService);

  protected readonly rigs = signal<RigSummary[]>([]);
  protected readonly deployments = signal<DeployJob[]>([]);
  protected readonly liveries = signal<LiverySummary[]>([]);
  protected readonly selectedLiveryId = signal<string>('');
  protected readonly filterRigId = signal<string>('');

  protected readonly pollingPaused = signal<boolean>(
    typeof document !== 'undefined' && document.visibilityState === 'hidden',
  );
  protected readonly lastSyncedAt = signal<string | null>(null);
  protected readonly pollError = signal<string | null>(null);
  protected readonly actionBanner = signal<{ kind: 'success' | 'error'; text: string } | null>(
    null,
  );
  protected readonly busyKey = signal<string | null>(null);

  // Admin modal state
  protected readonly modalOpen = signal<boolean>(false);
  protected readonly modalReveal = signal<TokenRevealState | null>(null);

  private pollTimer: ReturnType<typeof setInterval> | null = null;
  private pollInFlight = false;

  protected readonly selectedLivery = computed<LiverySummary | null>(() => {
    const id = this.selectedLiveryId();
    return this.liveries().find((item) => item.id === id) ?? this.liveries()[0] ?? null;
  });

  protected readonly onlineRigCount = computed<number>(
    () => this.rigs().filter((rig) => rig.status === 'online').length,
  );

  ngOnInit(): void {
    void this.loadLiveries();
    void this.pollOnce();

    this.pollTimer = setInterval(() => {
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') {
        this.pollingPaused.set(true);
        return;
      }
      void this.pollOnce();
    }, 2000);

    this.destroyRef.onDestroy(() => {
      if (this.pollTimer !== null) {
        clearInterval(this.pollTimer);
        this.pollTimer = null;
      }
    });
  }

  protected onVisibilityChange(): void {
    const hidden = typeof document !== 'undefined' && document.visibilityState === 'hidden';
    this.pollingPaused.set(hidden);
    if (!hidden) {
      void this.pollOnce();
    }
  }

  protected async loadLiveries(): Promise<void> {
    try {
      const res = await this.api.listLiveries({ limit: 100 });
      this.liveries.set(res.items);
      if (res.items.length > 0 && !this.selectedLiveryId()) {
        this.selectedLiveryId.set(res.items[0].id);
      }
    } catch {
      // keep existing library list if transient poll error occurs
    }
  }

  protected async pollOnce(): Promise<void> {
    if (this.pollInFlight) {
      return;
    }
    this.pollInFlight = true;

    try {
      const rigFilter = this.filterRigId().trim() || undefined;
      const [rigsList, jobsList] = await Promise.all([
        this.api.getRigs(),
        this.api.getDeployments({ rig_id: rigFilter, limit: 50 }),
      ]);
      this.rigs.set(rigsList);
      this.deployments.set(jobsList);
      this.lastSyncedAt.set(new Date().toISOString());
      this.pollError.set(null);
    } catch (error: unknown) {
      this.pollError.set(extractApiError(error, 'Polling Master Box failed'));
    } finally {
      this.pollInFlight = false;
    }
  }

  protected async syncToAllRigs(): Promise<void> {
    const livery = this.selectedLivery();
    if (!livery || this.busyKey()) {
      return;
    }

    this.busyKey.set('sync:all');
    this.actionBanner.set(null);
    try {
      const res = await this.api.deployLivery({
        livery_id: livery.id,
        target: 'all',
      });
      this.actionBanner.set({
        kind: 'success',
        text: `Synced "${livery.skin_name}" to all rigs (${res.jobs.length} job${res.jobs.length === 1 ? '' : 's'} queued).`,
      });
      await this.pollOnce();
    } catch (error: unknown) {
      this.actionBanner.set({
        kind: 'error',
        text: extractApiError(error, 'Failed to sync to all rigs'),
      });
    } finally {
      this.busyKey.set(null);
    }
  }

  protected async deployToRig(rigId: string): Promise<void> {
    const livery = this.selectedLivery();
    if (!livery || this.busyKey()) {
      return;
    }

    this.busyKey.set(`deploy:${rigId}`);
    this.actionBanner.set(null);
    try {
      await this.api.deployLivery({
        livery_id: livery.id,
        target: [rigId],
      });
      this.actionBanner.set({
        kind: 'success',
        text: `Queued "${livery.skin_name}" install for ${rigId}.`,
      });
      await this.pollOnce();
    } catch (error: unknown) {
      this.actionBanner.set({
        kind: 'error',
        text: extractApiError(error, `Failed to deploy to ${rigId}`),
      });
    } finally {
      this.busyKey.set(null);
    }
  }

  protected async removeFromTarget(target: 'all' | string): Promise<void> {
    const livery = this.selectedLivery();
    if (!livery || this.busyKey()) {
      return;
    }

    this.busyKey.set(`remove:${target}`);
    this.actionBanner.set(null);
    try {
      const res = await this.api.removeSkinFromRigs({
        car_id: livery.car_id,
        skin_folder_name: livery.skin_folder_name,
        target: target === 'all' ? 'all' : [target],
      });
      const label = target === 'all' ? 'all rigs' : target;
      this.actionBanner.set({
        kind: 'success',
        text: `Queued removal of "${livery.skin_folder_name}" on ${label} (${res.jobs.length} job${res.jobs.length === 1 ? '' : 's'}).`,
      });
      await this.pollOnce();
    } catch (error: unknown) {
      this.actionBanner.set({
        kind: 'error',
        text: extractApiError(error, 'Failed to queue skin removal'),
      });
    } finally {
      this.busyKey.set(null);
    }
  }

  protected openProvisionModal(): void {
    this.modalReveal.set(null);
    this.modalOpen.set(true);
  }

  protected async rotateToken(rig: RigSummary): Promise<void> {
    if (!this.auth.isAdmin() || this.busyKey()) {
      return;
    }
    this.busyKey.set(`rotate:${rig.id}`);
    this.actionBanner.set(null);

    try {
      const res = await this.api.rotateRigToken(rig.id);
      this.modalReveal.set({
        rigId: rig.id,
        rigName: rig.name,
        token: res.rig_token,
        action: 'rotated',
      });
      this.modalOpen.set(true);
      await this.pollOnce();
    } catch (error: unknown) {
      this.actionBanner.set({
        kind: 'error',
        text: extractApiError(error, `Failed to rotate token for ${rig.id}`),
      });
    } finally {
      this.busyKey.set(null);
    }
  }

  protected closeModal(): void {
    this.modalOpen.set(false);
    this.modalReveal.set(null);
  }

  protected onRigFilterChange(rigId: string): void {
    this.filterRigId.set(rigId);
    void this.pollOnce();
  }
}
