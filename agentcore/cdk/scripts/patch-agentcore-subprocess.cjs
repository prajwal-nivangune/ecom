/**
 * Workaround for @aws/agentcore-cdk on Windows: spawnSync with shell:true splits
 * paths at spaces (e.g. C:\Users\Prajwal Nivangune\...), breaking uv pip install.
 */
const fs = require('fs');
const path = require('path');

const target = path.join(
  __dirname,
  '..',
  'node_modules',
  '@aws',
  'agentcore-cdk',
  'dist',
  'lib',
  'utils',
  'subprocess.js'
);

if (!fs.existsSync(target)) {
  process.exit(0);
}

const original = fs.readFileSync(target, 'utf8');
const broken = 'shell: options.shell ?? platform_1.isWindows,\n        encoding: \'utf-8\',';
const fixed =
  "// shell:true on Windows breaks paths containing spaces\n        shell: options.shell ?? false,\n        encoding: 'utf-8',";

if (original.includes(fixed)) {
  process.exit(0);
}

if (!original.includes(broken)) {
  console.warn(
    'patch-agentcore-subprocess: expected subprocess.js pattern not found; skip patch'
  );
  process.exit(0);
}

fs.writeFileSync(target, original.replace(broken, fixed));
console.log('patch-agentcore-subprocess: applied Windows path-spaces fix');
