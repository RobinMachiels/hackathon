import { TestBed } from '@angular/core/testing';
<<<<<<< HEAD
import { provideRouter, Router } from '@angular/router';
import { App } from './app';
import { routes } from './app.routes';
import { ExportDrawer } from './components/export-drawer/export-drawer';
import { ConfiguratorPage } from './pages/configurator/configurator';
import { CustomizationApi } from './services/customization-api';
import { CustomizationStore } from './services/customization-store';

describe('App & Configurator Integration', () => {
  let store: CustomizationStore;
  let api: CustomizationApi;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [App, ConfiguratorPage, ExportDrawer],
      providers: [provideRouter(routes)],
    }).compileComponents();

    store = TestBed.inject(CustomizationStore);
    api = TestBed.inject(CustomizationApi);
    store.reset();
    api.setApiBaseUrl('');
    api.lastResult.set(null);
    api.lastError.set(null);
  });

  it('creates the root app and routes empty path to ConfiguratorPage', async () => {
    const fixture = TestBed.createComponent(App);
    const router = TestBed.inject(Router);
    await router.navigateByUrl('/');
    await fixture.whenStable();

    const compiled = fixture.nativeElement as HTMLElement;
    expect(fixture.componentInstance).toBeTruthy();
    expect(compiled.querySelector('h1')?.textContent).toContain('Racecar Livery & Pit Studio');
    expect(compiled.querySelector('app-showroom-stage')).toBeTruthy();
    expect(compiled.querySelector('app-customizer-panel')).toBeTruthy();
    expect(compiled.querySelector('app-export-drawer')).toBeTruthy();
  });

  it('redirects unknown paths back to ConfiguratorPage', async () => {
    const fixture = TestBed.createComponent(App);
    const router = TestBed.inject(Router);
    await router.navigateByUrl('/unknown-pit-lane');
    await fixture.whenStable();

    const compiled = fixture.nativeElement as HTMLElement;
    expect(router.url).toBe('/');
    expect(compiled.querySelector('app-configurator-page')).toBeTruthy();
  });

  it('updates header status badges reactively from store and api signals', async () => {
    const fixture = TestBed.createComponent(ConfiguratorPage);
    await fixture.whenStable();
    const compiled = fixture.nativeElement as HTMLElement;

    const carBadge = compiled.querySelector('[data-testid="active-car-badge"]');
    const validationBadge = compiled.querySelector('[data-testid="validation-status-badge"]');
    const apiBadge = compiled.querySelector('[data-testid="api-mode-badge"]');

    expect(carBadge?.textContent).toContain('BMW 1M Coupe');
    expect(validationBadge?.textContent).toContain('Valid Config');
    expect(validationBadge?.classList.contains('status-pill--valid')).toBe(true);
    expect(apiBadge?.textContent).toContain('Mock Mode');

    store.selectCar('abarth500');
    store.patch({ skinname: '' });
    api.setApiBaseUrl('http://localhost:8000');
    await fixture.whenStable();

    expect(carBadge?.textContent).toContain('Abarth 500 EsseEsse');
    expect(validationBadge?.textContent).toContain('Validation Needed');
    expect(validationBadge?.classList.contains('status-pill--invalid')).toBe(true);
    expect(apiBadge?.textContent).toContain('Live API');
  });

  it('switches export preview tabs and toggles backend connection mode', async () => {
    const fixture = TestBed.createComponent(ExportDrawer);
    await fixture.whenStable();
    const compiled = fixture.nativeElement as HTMLElement;

    const codePanel = compiled.querySelector('#export-code-panel');
    expect(codePanel?.textContent).toContain('"skinname": "Crimson Red 04"');

    const iniTab = compiled.querySelector('#tab-skin-ini') as HTMLButtonElement;
    iniTab.click();
    await fixture.whenStable();

    expect(iniTab.classList.contains('file-tab--active')).toBe(true);
    expect(codePanel?.textContent).toContain('[driver_no_HANS]');
    expect(codePanel?.textContent).toContain('[CREW]');

    const toggleBtn = compiled.querySelector('.backend-toggle') as HTMLButtonElement;
    toggleBtn.click();
    await fixture.whenStable();

    const urlInput = compiled.querySelector('#api-base-url-input') as HTMLInputElement;
    urlInput.value = 'https://pit-api.example.com';
    urlInput.dispatchEvent(new Event('input'));
    const applyBtn = Array.from(compiled.querySelectorAll('button')).find(
      (btn) => btn.textContent?.trim() === 'Apply',
    ) as HTMLButtonElement;
    applyBtn.click();
    await fixture.whenStable();

    expect(api.apiBaseUrl()).toBe('https://pit-api.example.com');
    expect(compiled.textContent).toContain('Live API');
  });

  it('disables submit when invalid and shows mock success banner on valid submit', async () => {
    const fixture = TestBed.createComponent(ExportDrawer);
    await fixture.whenStable();
    const compiled = fixture.nativeElement as HTMLElement;

    const submitBtn = compiled.querySelector('.submit-btn') as HTMLButtonElement;
    expect(submitBtn.disabled).toBe(false);

    store.patch({ drivername: '' });
    await fixture.whenStable();
    expect(submitBtn.disabled).toBe(true);

    store.reset();
    await fixture.whenStable();
    expect(submitBtn.disabled).toBe(false);

    await fixture.componentInstance.submitConfiguration();
    await fixture.whenStable();

    const successBanner = compiled.querySelector('.status-banner--success');
    expect(successBanner).toBeTruthy();
    expect(successBanner?.textContent).toContain('Mock Export');
    expect(successBanner?.textContent).toContain('ID:');
=======
import { App } from './app';

describe('App', () => {
  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [App],
    })
      .compileComponents();
  });

  it('should create the app', () => {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance;
    expect(app).toBeTruthy();
  });

  it('should render title', async () => {
    const fixture = TestBed.createComponent(App);
    await fixture.whenStable();
    const compiled = fixture.nativeElement as HTMLElement;
    expect(compiled.querySelector('h1')?.textContent).toContain('Hello, racecar-customizer');
>>>>>>> 5381720ca3185625b9bfb03721dfddafae0028ff
  });
});
