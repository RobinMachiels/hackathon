export type UserRole = 'admin' | 'operator';

export interface AuthUser {
  id: string;
  username: string;
  role: UserRole;
}

export interface LoginRequest {
  username: string;
  password: string;
}

export interface LoginResponse {
  access_token: string;
  expires_in: number;
  user: AuthUser;
}

export interface RefreshResponse {
  access_token: string;
  expires_in: number;
}

export interface CarOption {
  car_id: string;
  display_name: string;
  base_skins: string[];
  mapped?: boolean;
  has_plates?: boolean;
}

export interface LiverySpec {
  car_id: string;
  skin_folder_name: string;
  skin_name: string;
  brand_name: string;
  primary_color: string;
  accent_color: string;
  text_color: string;
  logo_path: string | null;
  pattern_path: string | null;
  plate_text: string;
  country_code: string;
  country_name: string;
  driver_name: string;
  team_name: string;
  car_number: string;
  base_skin: string;
}

export interface LookupBrandRequest {
  company_name: string;
  car_id: string;
}

export interface LookupBrandResponse {
  company_name?: string;
  brand_name?: string;
  primary_color?: string;
  accent_color?: string;
  text_color?: string;
  source?: string;
  logo_preview_url?: string | null;
  spec?: Partial<LiverySpec>;
  livery_defaults?: Partial<LiverySpec>;
}

export type LiveryMode = 'brand' | 'custom';
export type ArtKind = 'pattern' | 'logo';

export interface CreateLiveryRequest {
  mode: LiveryMode;
  spec: LiverySpec;
  art_prompt?: string | null;
  art_kind?: ArtKind;
}

export interface LiverySummary {
  id: string;
  car_id: string;
  skin_folder_name: string;
  skin_name: string;
  brand_name: string;
  zip_sha256: string;
  zip_size_bytes?: number;
  preview_url: string;
  spec?: LiverySpec;
  created_by?: string;
  created_at: string;
}

export interface LiveryListResponse {
  items: LiverySummary[];
  total: number;
  limit: number;
  offset: number;
}

export type RigStatus = 'online' | 'offline' | 'error';

export interface RigSummary {
  id: string;
  name: string;
  status: RigStatus;
  writable_ok: boolean;
  last_seen_at: string | null;
  installed_count: number;
  ac_cars_dir?: string | null;
  error_message?: string | null;
  created_at?: string;
}

export interface CreateRigRequest {
  id: string;
  name: string;
}

export interface CreateRigResponse {
  id: string;
  name: string;
  rig_token: string;
}

export interface RotateRigTokenResponse {
  rig_token: string;
}

export type DeployTarget = 'all' | string[];

export interface CreateDeploymentRequest {
  livery_id: string;
  target: DeployTarget;
}

export interface RemoveDeploymentRequest {
  car_id: string;
  skin_folder_name: string;
  target: DeployTarget;
}

export type DeployJobStatus = 'queued' | 'downloading' | 'installed' | 'removed' | 'failed';
export type DeployJobAction = 'install' | 'remove';

export interface DeployJob {
  id: string;
  rig_id: string;
  livery_id?: string | null;
  action?: DeployJobAction;
  car_id?: string;
  skin_folder_name?: string;
  status: DeployJobStatus;
  error_message?: string | null;
  requested_by?: string;
  created_at?: string;
  updated_at?: string;
}

export interface DeploymentMutationResponse {
  jobs: DeployJob[];
}
