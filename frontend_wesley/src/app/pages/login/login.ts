import { HttpErrorResponse } from '@angular/common/http';
import { Component, inject, signal } from '@angular/core';
import { FormField, form, required } from '@angular/forms/signals';
import { Router } from '@angular/router';
import { AuthService } from '../../services/auth.service';

interface LoginModel {
  username: string;
  password: string;
}

@Component({
  selector: 'app-login-page',
  imports: [FormField],
  templateUrl: './login.html',
  styleUrl: './login.css',
  host: {
    class: 'login-page-host',
  },
})
export class LoginPage {
  private readonly auth = inject(AuthService);
  private readonly router = inject(Router);

  protected readonly loginModel = signal<LoginModel>({
    username: '',
    password: '',
  });

  protected readonly loginForm = form(this.loginModel, (schemaPath) => {
    required(schemaPath.username, { message: 'Username is required.' });
    required(schemaPath.password, { message: 'Password is required.' });
  });

  protected readonly submitting = signal<boolean>(false);
  protected readonly errorMessage = signal<string | null>(null);

  protected async onSubmit(event: Event): Promise<void> {
    event.preventDefault();
    this.loginForm.username().markAsTouched();
    this.loginForm.password().markAsTouched();

    if (this.loginForm().invalid() || this.submitting()) {
      return;
    }

    this.submitting.set(true);
    this.errorMessage.set(null);

    const { username, password } = this.loginModel();
    try {
      await this.auth.login({
        username: username.trim(),
        password,
      });
      await this.router.navigateByUrl('/studio');
    } catch (error: unknown) {
      if (error instanceof HttpErrorResponse) {
        const detail =
          typeof error.error === 'object' && error.error && 'detail' in error.error
            ? String((error.error as { detail: unknown }).detail)
            : null;
        this.errorMessage.set(detail || `Login failed (${error.status}).`);
      } else {
        this.errorMessage.set('Unable to reach the Master Box API.');
      }
    } finally {
      this.submitting.set(false);
    }
  }
}
