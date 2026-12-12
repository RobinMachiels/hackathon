import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter, Router } from '@angular/router';
import { vi } from 'vitest';
import { App } from './app';
import { routes } from './app.routes';
import { AuthImage } from './components/auth-image/auth-image';
import { ExportDrawer } from './components/export-drawer/export-drawer';
import { authInterceptor } from './interceptors/auth.interceptor';
import { ConfiguratorPage } from './pages/configurator/configurator';
import { RigsBoardPage } from './pages/rigs-board/rigs-board';
import { AuthService } from './services/auth.service';
import { CustomizationApi } from './services/customization-api';
import { CustomizationStore } from './services/customization-store';
import { MasterApiService } from './services/master-api.service';

describe('Multi-Rig AC Livery Dashboard & Auth Integration', () => {
  let store: CustomizationStore;
  let customizationApi: CustomizationApi;
  let httpMock: HttpTestingController;
  let auth: AuthService;

  beforeEach(async () => {
    localStorage.clear();
    sessionStorage.clear();

    await TestBed.configureTestingModule({
      imports: [App, AuthImage, ConfiguratorPage, ExportDrawer, RigsBoardPage],
      providers: [
        provideRouter(routes),
        provideHttpClient(withInterceptors([authInterceptor])),
        provideHttpClientTesting(),
      ],
    }).compileComponents();

    store = TestBed.inject(CustomizationStore);
    customizationApi = TestBed.inject(CustomizationApi);
    httpMock = TestBed.inject(HttpTestingController);
    auth = TestBed.inject(AuthService);

    store.reset();
    customizationApi.setApiBaseUrl('');
    customizationApi.lastResult.set(null);
    customizationApi.lastError.set(null);
    auth.clearSession();
  });

  afterEach(() => {
    httpMock.verify();
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('redirects unauthenticated root navigation to /login after refresh fails', async () => {
    const fixture = TestBed.createComponent(App);
    const router = TestBed.inject(Router);

    const navPromise = router.navigateByUrl('/');
    const refreshReq = await vi.waitFor(() => {
      const matches = httpMock.match('/api/v1/auth/refresh');
      expect(matches.length).toBe(1);
      return matches[0];
    });
    expect(refreshReq.request.method).toBe('POST');
    expect(refreshReq.request.withCredentials).toBe(true);
    refreshReq.flush(
      { detail: 'Missing refresh token cookie' },
      { status: 401, statusText: 'Unauthorized' },
    );

    await navPromise;
    await fixture.whenStable();

    expect(router.url).toBe('/login');
    const compiled = fixture.nativeElement as HTMLElement;
    expect(compiled.querySelector('h1')?.textContent).toContain('AC Multi-Rig Livery Control');
  });

  it('stores JWT in memory only, injects Bearer header, and refreshes on 401', async () => {
    const loginPromise = auth.login({ username: 'admin', password: 'secret' });
    const loginReq = httpMock.expectOne('/api/v1/auth/login');
    expect(loginReq.request.withCredentials).toBe(true);
    loginReq.flush({
      access_token: 'jwt_initial',
      expires_in: 900,
      user: { id: 'u1', username: 'admin', role: 'admin' },
    });
    await loginPromise;

    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
    expect(auth.getAccessToken()).toBe('jwt_initial');

    const api = TestBed.inject(MasterApiService);
    const carsPromise = api.getCars();

    const firstCarsReq = httpMock.expectOne('/api/v1/cars');
    expect(firstCarsReq.request.headers.get('Authorization')).toBe('Bearer jwt_initial');
    expect(firstCarsReq.request.url).not.toContain('jwt_initial');
    firstCarsReq.flush({ detail: 'Token expired' }, { status: 401, statusText: 'Unauthorized' });

    const refreshReq = httpMock.expectOne('/api/v1/auth/refresh');
    expect(refreshReq.request.withCredentials).toBe(true);
    refreshReq.flush({ access_token: 'jwt_refreshed', expires_in: 900 });

    const retryCarsReq = httpMock.expectOne('/api/v1/cars');
    expect(retryCarsReq.request.headers.get('Authorization')).toBe('Bearer jwt_refreshed');
    retryCarsReq.flush([
      { car_id: 'abarth500', display_name: 'Abarth 500', base_skins: ['black_red'] },
    ]);

    const cars = await carsPromise;
    expect(cars.length).toBe(1);
    expect(auth.getAccessToken()).toBe('jwt_refreshed');
  });

  it('fetches preview.jpg as an authenticated blob without putting tokens in the URL', async () => {
    const loginPromise = auth.login({ username: 'operator', password: 'secret' });
    httpMock.expectOne('/api/v1/auth/login').flush({
      access_token: 'jwt_preview_token',
      expires_in: 900,
      user: { id: 'u2', username: 'operator', role: 'operator' },
    });
    await loginPromise;

    const createObjectUrlSpy = vi
      .spyOn(URL, 'createObjectURL')
      .mockReturnValue('blob:http://localhost/preview-123');
    const revokeObjectUrlSpy = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {});

    const fixture = TestBed.createComponent(AuthImage);
    fixture.componentRef.setInput('src', '/api/v1/liveries/liv-1/preview.jpg');
    fixture.componentRef.setInput('alt', 'Spotify Racing preview');
    fixture.detectChanges();

    const imgReq = httpMock.expectOne('/api/v1/liveries/liv-1/preview.jpg');
    expect(imgReq.request.responseType).toBe('blob');
    expect(imgReq.request.headers.get('Authorization')).toBe('Bearer jwt_preview_token');
    expect(imgReq.request.url).not.toContain('token');

    imgReq.flush(new Blob(['fake-jpeg'], { type: 'image/jpeg' }));
    await fixture.whenStable();
    fixture.detectChanges();

    const imgEl = fixture.nativeElement.querySelector('img') as HTMLImageElement | null;
    expect(imgEl).toBeTruthy();
    expect(imgEl?.src).toBe('blob:http://localhost/preview-123');
    expect(createObjectUrlSpy).toHaveBeenCalledTimes(1);

    fixture.destroy();
    expect(revokeObjectUrlSpy).toHaveBeenCalledWith('blob:http://localhost/preview-123');
  });

  it('polls rigs and deployments every 2s when visible and pauses when tab is hidden', async () => {
    vi.useFakeTimers();

    const visibilitySpy = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible');
    const fixture = TestBed.createComponent(RigsBoardPage);
    fixture.detectChanges();

    httpMock
      .expectOne('/api/v1/liveries?limit=100')
      .flush({ items: [], total: 0, limit: 100, offset: 0 });
    httpMock.expectOne('/api/v1/rigs').flush([]);
    httpMock.expectOne('/api/v1/deployments?limit=50').flush([]);
    await Promise.resolve();

    await vi.advanceTimersByTimeAsync(2000);
    httpMock.expectOne('/api/v1/rigs').flush([]);
    httpMock.expectOne('/api/v1/deployments?limit=50').flush([]);

    visibilitySpy.mockReturnValue('hidden');
    document.dispatchEvent(new Event('visibilitychange'));
    await vi.advanceTimersByTimeAsync(4000);
    httpMock.expectNone('/api/v1/rigs');
    httpMock.expectNone('/api/v1/deployments?limit=50');

    fixture.destroy();
  });

  it('preserves ConfiguratorPage and ExportDrawer behavior', async () => {
    const fixture = TestBed.createComponent(ConfiguratorPage);
    await fixture.whenStable();
    const compiled = fixture.nativeElement as HTMLElement;

    expect(compiled.querySelector('[data-testid="active-car-badge"]')?.textContent).toContain(
      'BMW 1M Coupe',
    );
    expect(compiled.querySelector('[data-testid="validation-status-badge"]')?.textContent).toContain(
      'Valid Config',
    );

    const drawerFixture = TestBed.createComponent(ExportDrawer);
    await drawerFixture.whenStable();
    await drawerFixture.componentInstance.submitConfiguration();
    await drawerFixture.whenStable();
    expect(
      drawerFixture.nativeElement.querySelector('.status-banner--success')?.textContent,
    ).toContain('Mock Export');
  });
});
