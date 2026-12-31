const fs = require('fs');
const path = require('path');
const config = require('@rancher/shell/vue.config');

const baseConfig = config(__dirname, {
  excludes: [],
  // excludes: ['harvester']
});

const baseConfigureWebpack = baseConfig.configureWebpack;

// Deduplicate CodeMirror 6 / Lezer packages so @codemirror/lang-yaml and
// @rancher/shell's RcCodeMirror share a single facet/tag instance.
const DEDUPE_PKGS = [
  '@codemirror/language',
  '@codemirror/view',
  '@codemirror/autocomplete',
  '@codemirror/state',
  '@lezer/highlight',
  '@lezer/common',
];

baseConfig.configureWebpack = (webpackConfig) => {
  if (typeof baseConfigureWebpack === 'function') {
    baseConfigureWebpack(webpackConfig);
  }

  const shellNodeModules = path.resolve(__dirname, 'node_modules/@rancher/shell/node_modules');
  const rootNodeModules = path.resolve(__dirname, 'node_modules');
  const dedupeAliases = {};

  for (const pkg of DEDUPE_PKGS) {
    const shellPkg = path.join(shellNodeModules, pkg);
    const rootPkg = path.join(rootNodeModules, pkg);

    if (fs.existsSync(shellPkg)) {
      dedupeAliases[pkg] = shellPkg;
    } else if (fs.existsSync(rootPkg)) {
      dedupeAliases[pkg] = rootPkg;
    }
  }

  webpackConfig.resolve = webpackConfig.resolve || {};
  webpackConfig.resolve.alias = {
    ...(webpackConfig.resolve.alias || {}),
    ...dedupeAliases,
  };
};

module.exports = baseConfig;
