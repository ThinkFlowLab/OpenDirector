import { ConfigurationConstant, UIAbility } from '@kit.AbilityKit';
import { hilog } from '@kit.PerformanceAnalysisKit';
import { window } from '@kit.ArkUI';
import { stopHost } from 'libopendirectorprobe.so';
import { webview } from '@kit.ArkWeb';
import { DEBUG } from 'BuildProfile';

export default class EntryAbility extends UIAbility {
  onForeground(): void { AppStorage.setOrCreate('opendirectorForeground', true); }
  onBackground(): void { AppStorage.setOrCreate('opendirectorForeground', false); }
  onDestroy(): void {
    stopHost();
  }

  onWindowStageDestroy(): void {
    stopHost();
  }

  onWindowStageCreate(stage: window.WindowStage): void {
    webview.WebviewController.setWebDebuggingAccess(DEBUG);
    try {
      this.context.getApplicationContext().setColorMode(ConfigurationConstant.ColorMode.COLOR_MODE_DARK);
    } catch (error) {
      hilog.warn(0x0000, 'OpenDirectorHarmony', 'Could not set application color mode.');
    }
    stage.loadContent('pages/Index', (error) => {
      if (error.code) {
        hilog.error(0x0000, 'OpenDirectorHarmony', 'Page load failed: %{public}s', JSON.stringify(error));
      } else {
        hilog.info(0x0000, 'OpenDirectorHarmony', 'ArkUI page loaded; host supervisor starts from the application page.');
      }
    });
  }
}
