// craco.config.js
const path = require("path");
require("dotenv").config();
// the build time, shown in the admin header — to see at a glance which build the server serves
if (!process.env.REACT_APP_BUILD_TIME) process.env.REACT_APP_BUILD_TIME = new Date().toISOString();

// Check if we're in development/preview mode (not production build)
// Craco sets NODE_ENV=development for start, NODE_ENV=production for build
const isDevServer = process.env.NODE_ENV !== "production";

// Environment variable overrides
const config = {
  enableHealthCheck: process.env.ENABLE_HEALTH_CHECK === "true",
};

// Conditionally load health check modules only if enabled
let WebpackHealthPlugin;
let setupHealthEndpoints;
let healthPluginInstance;

if (config.enableHealthCheck) {
  WebpackHealthPlugin = require("./plugins/health-check/webpack-health-plugin");
  setupHealthEndpoints = require("./plugins/health-check/health-endpoints");
  healthPluginInstance = new WebpackHealthPlugin();
}

// The player downloads the texts of ONE language (src/lib/lang/): its pack is made here, and the page asks for it at once,
// together with the app, instead of after it.
function packLanguages(webpackConfig) {
  webpackConfig.module.rules.push({
    test: /[\\/]lib[\\/]lang[\\/]packs[\\/]\w+\.js$/,
    enforce: "post",
    loader: path.resolve(__dirname, "scripts/pack-loader.cjs"),
  });
  // Terser writes every non-English letter as \uXXXX: three times the size. The packs are compact as they are.
  const terser = (webpackConfig.optimization.minimizer || []).find((m) => m.constructor.name === "TerserPlugin");
  if (terser) terser.options.exclude = /[\\/]lang-\w+\./;
  webpackConfig.plugins.push({
    apply(compiler) {
      const html = webpackConfig.plugins.find((p) => p.constructor.name === "HtmlWebpackPlugin");
      if (!html) return;
      compiler.hooks.compilation.tap("LanguagePreload", (compilation) => {
        html.constructor.getHooks(compilation).beforeEmit.tap("LanguagePreload", (data) => {
          const files = {};
          for (const name of Object.keys(compilation.assets)) {
            const m = name.match(/[\\/]lang-(\w+)\.[^\\/]*\.js$/);
            if (m) files[m[1]] = (webpackConfig.output.publicPath || "/") + name;
          }
          // the same choice as in src/index.js: ?lang=, then the saved one, then English
          const script = `(function(f){try{var q=new URLSearchParams(location.search).get("lang"),`
            + `l=f[q]?q:localStorage.getItem("ton_city_lang"),e=document.createElement("link");e.rel="preload";e.as="script";`
            + `e.href=f[l]||f.en;document.head.appendChild(e)}catch(e){}})(${JSON.stringify(files)})`;
          data.html = data.html.replace("</title>", () => `</title><script>${script}</script>`);
          return data;
        });
      });
    },
  });
}

let webpackConfig = {
  jest: {
    configure: { moduleNameMapper: { "^@/(.*)$": "<rootDir>/src/$1" } },
  },
  eslint: {
    configure: {
      extends: ["plugin:react-hooks/recommended"],
      rules: {
        "react-hooks/rules-of-hooks": "error",
        "react-hooks/exhaustive-deps": "warn",
      },
    },
  },
  webpack: {
    alias: {
      '@': path.resolve(__dirname, 'src'),
    },
    configure: (webpackConfig) => {

      // Add ignored patterns to reduce watched directories
        webpackConfig.watchOptions = {
          ...webpackConfig.watchOptions,
          ignored: [
            '**/node_modules/**',
            '**/.git/**',
            '**/build/**',
            '**/dist/**',
            '**/coverage/**',
            '**/public/**',
        ],
      };

      if (!isDevServer) packLanguages(webpackConfig);

      // Add health check plugin to webpack if enabled
      if (config.enableHealthCheck && healthPluginInstance) {
        webpackConfig.plugins.push(healthPluginInstance);
      }
      return webpackConfig;
    },
  },
};

webpackConfig.devServer = (devServerConfig) => {
  // Add health check endpoints if enabled
  if (config.enableHealthCheck && setupHealthEndpoints && healthPluginInstance) {
    const originalSetupMiddlewares = devServerConfig.setupMiddlewares;

    devServerConfig.setupMiddlewares = (middlewares, devServer) => {
      // Call original setup if exists
      if (originalSetupMiddlewares) {
        middlewares = originalSetupMiddlewares(middlewares, devServer);
      }

      // Setup health endpoints
      setupHealthEndpoints(devServer, healthPluginInstance);

      return middlewares;
    };
  }

  return devServerConfig;
};

// Wrap with visual edits (automatically adds babel plugin, dev server, and overlay in dev mode)
// Disabled: causes large bundles (TON City) to fail mounting under the preview proxy.
if (false && isDevServer) {
  try {
    const { withVisualEdits } = require("@emergentbase/visual-edits/craco");
    webpackConfig = withVisualEdits(webpackConfig);
  } catch (err) {
    if (err.code === 'MODULE_NOT_FOUND' && err.message.includes('@emergentbase/visual-edits/craco')) {
      console.warn(
        "[visual-edits] @emergentbase/visual-edits not installed — visual editing disabled."
      );
    } else {
      throw err;
    }
  }
}

module.exports = webpackConfig;
