const { getDefaultConfig } = require('expo/metro-config');
const config = getDefaultConfig(__dirname);
// Keep local backend/test artifacts out of the frontend file watcher.
config.resolver.blockList = [
  /[/\\]pytest-cache-files-[^/\\]+[/\\]/,
  /[/\\]\.venv[/\\]/,
  /[/\\]\.cache[/\\]/,
  /[/\\]vendor[/\\]screenward[/\\]/,
];
module.exports = config;
