import { hapTasks, OhosPluginId, OhosHapContext, Target } from '@ohos/hvigor-ohos-plugin';
import { getNode, hvigor } from '@ohos/hvigor';
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';

hvigor.nodesEvaluated(() => {
  const node = getNode(__filename);
  if (!node) {
    throw new Error('HNP probe: cannot resolve the entry Hvigor node. Open the project root in DevEco and sync again.');
  }
  const context = node.getContext(OhosPluginId.OHOS_HAP_PLUGIN) as OhosHapContext | undefined;
  if (!context) {
    throw new Error('HNP probe: the entry node has no OHOS HAP context. Check the module plugin configuration.');
  }
  context.targets((target: Target) => {
    const name = target.getTargetName();
    const output = target.getBuildTargetOutputPath();
    const root = path.resolve(__dirname, '..');
    const hnp = path.join(root, 'hnp', 'arm64-v8a', 'opendirectorruntime.hnp');
    node.registerTask({
      name: `${name}@PrepareOpenDirectorHnp`,
      run() {
        if (process.platform !== 'win32') { throw new Error('This project builds on Windows and runs on HarmonyOS PC.'); }
        execFileSync('powershell.exe', ['-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', path.join(root, 'scripts', 'Prepare-Hnp.ps1'), '-Node', process.execPath], { cwd: root, stdio: 'inherit' });
      },
      postDependencies: [`${name}@PreBuild`]
    });
    node.registerTask({
      name: `${name}@InjectOpenDirectorHnp`,
      run() {
        // Hvigor's IDE daemon can retain CommonJS exports across source updates.
        // Execute the current on-disk helper in a fresh Node process per task.
        const receipt = JSON.parse(execFileSync(process.execPath,
          [path.join(root, 'scripts', 'inject-hnp.cjs'), 'inject-output', output, hnp],
          { cwd: root, encoding: 'utf8', stdio: ['ignore', 'pipe', 'inherit'] }));
        fs.mkdirSync(path.join(root, '.hnp-work'), { recursive: true });
        fs.writeFileSync(path.join(root, '.hnp-work', 'injection-receipt.json'), JSON.stringify(receipt, null, 2));
        console.log('Private CPython HNP injected before SignHap.');
      },
      dependencies: [`${name}@PackageHap`, `${name}@PrepareOpenDirectorHnp`],
      postDependencies: [`${name}@SignHap`]
    });
    node.registerTask({
      name: `${name}@VerifyOpenDirectorHnp`,
      run() {
        const receipt = JSON.parse(execFileSync(process.execPath,
          [path.join(root, 'scripts', 'inject-hnp.cjs'), 'verify-output', output, hnp],
          { cwd: root, encoding: 'utf8', stdio: ['ignore', 'pipe', 'inherit'] }));
        console.log(receipt.signed ? 'Signed HAP payload verified.' : 'Unsigned HAP payload verified; configure OpenDirector signing before device installation.');
      },
      dependencies: [`${name}@SignHap`],
      postDependencies: ['assembleHap']
    });
  });
});
export default { system: hapTasks, plugins: [] };
