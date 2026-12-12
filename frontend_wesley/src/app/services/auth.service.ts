import { HttpBackend, HttpClient } from '@angular/common/http';
import { Service, computed, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { Observable, catchError, finalize, firstValueFrom, map, of, shareReplay, switchMap, tap, throwError } from 'rxjs';
import { AuthUser, LoginRequest, LoginResponse, RefreshResponse } from '../models/api';

@Service()
export class AuthService {
  private readonly httpBackend = inject(HttpBackend);
  // Dedicated HttpClient bypassing interceptors so auth calls never trigger recursive 401 refresh loops.
  private readonly rawHttp = new HttpClient(this.httpBackend);
  private readonly router = inject(Router);

  // Access JWT lives strictly in memory (never localStorage or sessionStorage).
  private readonly accessTokenSignal = signal<string | null>(null);
  private readonly userSignal = signal<AuthUser | null>(null);
  private readonly initializedSignal = signal<boolean>(false);

  private refreshInFlight$: Observable<string> | null = null;
  private initPromise: Promise<boolean> | null = null;

  readonly accessToken = this.accessTokenSignal.asReadonly();
  readonly user = this.userSignal.asReadonly();
  readonly initialized = this.initializedSignal.asReadonly();
  readonly isAuthenticated = computed<boolean>(
    () => this.accessTokenSignal() !== null && this.userSignal() !== null,
  );
  readonly isAdmin = computed<boolean>(() => this.userSignal()?.role === 'admin');

  getAccessToken(): string | null {
    return this.accessTokenSignal();
  }

  async login(credentials: LoginRequest): Promise<AuthUser> {
    const res = await firstValueFrom(
      this.rawHttp.post<LoginResponse>('/api/v1/auth/login', credentials, {
        withCredentials: true,
      }),
    );
    this.accessTokenSignal.set(res.access_token);
    this.userSignal.set(res.user);
    this.initializedSignal.set(true);
    return res.user;
  }

  refreshAccessToken(): Observable<string> {
    if (this.refreshInFlight$) {
      return this.refreshInFlight$;
    }

    const request$ = this.rawHttp
      .post<RefreshResponse>(
        '/api/v1/auth/refresh',
        {},
        { withCredentials: true },
      )
      .pipe(
        tap((res) => {
          this.accessTokenSignal.set(res.access_token);
        }),
        map((res) => res.access_token),
        catchError((err: unknown) => {
          this.clearSession();
          return throwError(() => err);
        }),
        finalize(() => {
          this.refreshInFlight$ = null;
        }),
        shareReplay({ bufferSize: 1, refCount: false }),
      );

    this.refreshInFlight$ = request$;
    return request$;
  }

  async restoreSession(): Promise<boolean> {
    if (this.isAuthenticated()) {
      this.initializedSignal.set(true);
      return true;
    }
    if (this.initializedSignal()) {
      return false;
    }
    if (this.initPromise) {
      return this.initPromise;
    }

    this.initPromise = firstValueFrom(
      this.refreshAccessToken().pipe(
        switchMap((token) =>
          this.rawHttp.get<AuthUser>('/api/v1/auth/me', {
            headers: { Authorization: `Bearer ${token}` },
            withCredentials: true,
          }),
        ),
        tap((user) => {
          this.userSignal.set(user);
        }),
        map(() => true),
        catchError(() => {
          this.clearSession();
          return of(false);
        }),
        finalize(() => {
          this.initializedSignal.set(true);
          this.initPromise = null;
        }),
      ),
    );

    return this.initPromise;
  }

  async logout(): Promise<void> {
    try {
      await firstValueFrom(
        this.rawHttp.post<void>(
          '/api/v1/auth/logout',
          {},
          { withCredentials: true },
        ),
      );
    } catch {
      // Clear local memory session even if logout network call fails.
    } finally {
      this.clearSession();
      await this.router.navigateByUrl('/login');
    }
  }

  clearSession(): void {
    this.accessTokenSignal.set(null);
    this.userSignal.set(null);
  }
}
