const { withProjectBuildGradle } = require('expo/config-plugins');

module.exports = config => withProjectBuildGradle(config, result => {
  const build = result.modResults;
  const repositories = /(allprojects\s*\{\s*repositories\s*\{)/;
  if (!repositories.test(build.contents)) throw Error('Cannot locate Android project repositories for Open Wearables.');
  if (!/allprojects\s*\{\s*repositories\s*\{\s*mavenLocal\(\)/.test(build.contents)) {
    build.contents = build.contents.replace(repositories, '$1\n        mavenLocal()');
  }
  return result;
});
