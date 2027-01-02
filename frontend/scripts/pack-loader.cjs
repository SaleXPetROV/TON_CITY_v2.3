/**
 * Build step for src/lib/lang/packs/<lang>.js: runs the module during the build and puts its RESULT into the bundle —
 * the texts of one language instead of the dictionaries of all nine. Set up in craco.config.js (production build only:
 * `craco start` and the tests run the same modules as they are).
 */
module.exports = function packLoader() {
  const done = this.async();
  this.importModule(`!!${this.resourcePath}`).then(
    (m) => done(null, `export default JSON.parse(${JSON.stringify(JSON.stringify(m.default))});`),
    done,
  );
};
