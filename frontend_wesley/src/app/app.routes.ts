import { Routes } from '@angular/router';
import { ConfiguratorPage } from './pages/configurator/configurator';

export const routes: Routes = [
  {
    path: '',
    component: ConfiguratorPage,
    title: 'Racecar Livery & Pit Studio',
  },
  {
    path: '**',
    redirectTo: '',
  },
];
