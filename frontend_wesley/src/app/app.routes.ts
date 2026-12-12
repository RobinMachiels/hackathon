import { Routes } from '@angular/router';
import { authGuard, guestGuard } from './guards/auth.guard';

export const routes: Routes = [
  {
    path: 'login',
    canActivate: [guestGuard],
    loadComponent: () => import('./pages/login/login').then((m) => m.LoginPage),
    title: 'Sign In · AC Multi-Rig Livery Studio',
  },
  {
    path: '',
    canActivate: [authGuard],
    loadComponent: () =>
      import('./pages/dashboard-shell/dashboard-shell').then((m) => m.DashboardShellPage),
    children: [
      {
        path: '',
        pathMatch: 'full',
        redirectTo: 'studio',
      },
      {
        path: 'studio',
        loadComponent: () =>
          import('./pages/livery-studio/livery-studio').then((m) => m.LiveryStudioPage),
        title: 'Livery Studio · AC Multi-Rig Control',
      },
      {
        path: 'rigs',
        loadComponent: () =>
          import('./pages/rigs-board/rigs-board').then((m) => m.RigsBoardPage),
        title: 'Multi-Rig Control Board · AC Multi-Rig Control',
      },
    ],
  },
  {
    path: '**',
    redirectTo: '',
  },
];
