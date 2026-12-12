import { ChangeDetectionStrategy, Component, computed, inject } from '@angular/core';
import { CustomizerPanel } from '../../components/customizer-panel/customizer-panel';
import { ExportDrawer } from '../../components/export-drawer/export-drawer';
import { ShowroomStage } from '../../components/showroom-stage/showroom-stage';
import { CustomizationApi } from '../../services/customization-api';
import { CustomizationStore } from '../../services/customization-store';

@Component({
  selector: 'app-configurator-page',
  imports: [ShowroomStage, CustomizerPanel, ExportDrawer],
  templateUrl: './configurator.html',
  styleUrl: './configurator.css',
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: {
    class: 'configurator-page-host',
  },
})
export class ConfiguratorPage {
  readonly store = inject(CustomizationStore);
  readonly api = inject(CustomizationApi);

  readonly isLiveApi = computed<boolean>(() => this.api.apiBaseUrl().trim().length > 0);
}
