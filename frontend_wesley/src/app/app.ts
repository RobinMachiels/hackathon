<<<<<<< HEAD
import { ChangeDetectionStrategy, Component } from '@angular/core';
=======
import { ChangeDetectionStrategy, Component, signal } from '@angular/core';
>>>>>>> 5381720ca3185625b9bfb03721dfddafae0028ff
import { RouterOutlet } from '@angular/router';

@Component({
  imports: [RouterOutlet],
  selector: 'app-root',
  styleUrl: './app.css',
  templateUrl: './app.html',
  changeDetection: ChangeDetectionStrategy.OnPush,
<<<<<<< HEAD
  host: {
    class: 'app-root-host',
  },
})
export class App {}
=======
})
export class App {
  protected readonly title = signal('racecar-customizer');
}
>>>>>>> 5381720ca3185625b9bfb03721dfddafae0028ff
