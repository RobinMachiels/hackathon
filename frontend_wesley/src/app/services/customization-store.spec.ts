import { TestBed } from '@angular/core/testing';
import { CAR_MODELS, PAINT_PRESETS } from '../models/car-catalog';
import { CustomizationStore, DEFAULT_CUSTOMIZATION } from './customization-store';

describe('CustomizationStore', () => {
  let store: CustomizationStore;

  beforeEach(() => {
    TestBed.configureTestingModule({});
    store = TestBed.inject(CustomizationStore);
    store.reset();
  });

  it('initializes with valid default state and resolved BMW 1M Coupe car', () => {
    expect(store.state()).toEqual(DEFAULT_CUSTOMIZATION);
    expect(store.selectedCar().id).toBe('crimson_red');
    expect(store.selectedCar().hasPreviewAssets).toBe(true);
    expect(store.isValid()).toBe(true);
    expect(store.validationErrors()).toEqual({});
  });

  it('updates state and computed serializers on patch', () => {
    store.patch({
      skinname: 'Monza Spec',
      drivername: 'L. Bianchi',
      number: '27',
    });

    expect(store.uiSkinData().skinname).toBe('Monza Spec');
    expect(store.uiSkinJson()).toContain('"number": "27"');
  });

  it('switches car model and updates crew brand default', () => {
    const abarth = CAR_MODELS.find((car) => car.id === 'abarth500');
    expect(abarth).toBeDefined();

    store.selectCar('abarth500');

    expect(store.selectedCar().id).toBe('abarth500');
    expect(store.selectedCar().hasPreviewAssets).toBe(false);
    expect(store.state().crewBrand).toBe('\\abarth');
    expect(store.skinIni()).toContain('BRAND=\\abarth');
  });

  it('applies paint preset colors and finish', () => {
    const racingBlue = PAINT_PRESETS.find((preset) => preset.id === 'racing-blue');
    expect(racingBlue).toBeDefined();

    store.applyPaintPreset('racing-blue');

    expect(store.state().primaryColor).toBe('#1557b0');
    expect(store.state().secondaryColor).toBe('#eef1f5');
    expect(store.state().finish).toBe('metallic');
    expect(store.liveryGradient()).toContain('#1557b0');
  });

  it('validates required fields and number/priority ranges', () => {
    store.patch({
      skinname: '   ',
      drivername: '',
      number: 'ABC',
      priority: 0,
    });

    const errors = store.validationErrors();
    expect(store.isValid()).toBe(false);
    expect(errors.skinname).toBeDefined();
    expect(errors.drivername).toBeDefined();
    expect(errors.number).toBeDefined();
    expect(errors.priority).toBeDefined();
  });

  it('randomizes while preserving validity and resets back to defaults', () => {
    store.randomize();
    expect(store.isValid()).toBe(true);

    store.reset();
    expect(store.state()).toEqual(DEFAULT_CUSTOMIZATION);
  });
});
