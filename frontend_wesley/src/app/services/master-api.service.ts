import { HttpClient, HttpParams } from '@angular/common/http';
import { Service, inject } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import {
  CarOption,
  CreateDeploymentRequest,
  CreateLiveryRequest,
  CreateRigRequest,
  CreateRigResponse,
  DeployJob,
  DeploymentMutationResponse,
  LiveryListResponse,
  LiverySummary,
  LookupBrandRequest,
  LookupBrandResponse,
  RemoveDeploymentRequest,
  RigSummary,
  RotateRigTokenResponse,
} from '../models/api';

@Service()
export class MasterApiService {
  private readonly http = inject(HttpClient);
  private readonly baseUrl = '/api/v1';

  getCars(): Promise<CarOption[]> {
    return firstValueFrom(this.http.get<CarOption[]>(`${this.baseUrl}/cars`));
  }

  lookupBrand(payload: LookupBrandRequest): Promise<LookupBrandResponse> {
    return firstValueFrom(
      this.http.post<LookupBrandResponse>(`${this.baseUrl}/liveries/lookup-brand`, payload),
    );
  }

  createLivery(payload: CreateLiveryRequest): Promise<LiverySummary> {
    return firstValueFrom(this.http.post<LiverySummary>(`${this.baseUrl}/liveries`, payload));
  }

  async listLiveries(filters: {
    car_id?: string;
    q?: string;
    limit?: number;
    offset?: number;
  } = {}): Promise<LiveryListResponse> {
    let params = new HttpParams();
    if (filters.car_id?.trim()) {
      params = params.set('car_id', filters.car_id.trim());
    }
    if (filters.q?.trim()) {
      params = params.set('q', filters.q.trim());
    }
    if (filters.limit !== undefined) {
      params = params.set('limit', String(filters.limit));
    }
    if (filters.offset !== undefined) {
      params = params.set('offset', String(filters.offset));
    }

    const raw = await firstValueFrom(
      this.http.get<LiveryListResponse | LiverySummary[]>(`${this.baseUrl}/liveries`, { params }),
    );
    if (Array.isArray(raw)) {
      return {
        items: raw,
        total: raw.length,
        limit: filters.limit ?? raw.length,
        offset: filters.offset ?? 0,
      };
    }
    return raw;
  }

  deleteLivery(liveryId: string): Promise<void> {
    return firstValueFrom(this.http.delete<void>(`${this.baseUrl}/liveries/${liveryId}`));
  }

  fetchImageBlob(url: string): Promise<Blob> {
    return firstValueFrom(this.http.get(url, { responseType: 'blob' }));
  }

  getRigs(): Promise<RigSummary[]> {
    return firstValueFrom(this.http.get<RigSummary[]>(`${this.baseUrl}/rigs`));
  }

  createRig(payload: CreateRigRequest): Promise<CreateRigResponse> {
    return firstValueFrom(this.http.post<CreateRigResponse>(`${this.baseUrl}/rigs`, payload));
  }

  rotateRigToken(rigId: string): Promise<RotateRigTokenResponse> {
    return firstValueFrom(
      this.http.post<RotateRigTokenResponse>(`${this.baseUrl}/rigs/${rigId}/rotate-token`, {}),
    );
  }

  deployLivery(payload: CreateDeploymentRequest): Promise<DeploymentMutationResponse> {
    return firstValueFrom(
      this.http.post<DeploymentMutationResponse>(`${this.baseUrl}/deployments`, payload),
    );
  }

  removeSkinFromRigs(payload: RemoveDeploymentRequest): Promise<DeploymentMutationResponse> {
    return firstValueFrom(
      this.http.post<DeploymentMutationResponse>(`${this.baseUrl}/deployments/remove`, payload),
    );
  }

  async getDeployments(filters: { rig_id?: string; limit?: number } = {}): Promise<DeployJob[]> {
    let params = new HttpParams();
    if (filters.rig_id?.trim()) {
      params = params.set('rig_id', filters.rig_id.trim());
    }
    if (filters.limit !== undefined) {
      params = params.set('limit', String(filters.limit));
    }

    const raw = await firstValueFrom(
      this.http.get<DeployJob[] | { items: DeployJob[] }>(`${this.baseUrl}/deployments`, {
        params,
      }),
    );
    return Array.isArray(raw) ? raw : (raw.items ?? []);
  }
}
