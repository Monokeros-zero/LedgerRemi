{{flutter_js}}
{{flutter_build_config}}

const config = {
  entrypointBaseUrl: '/ui/',
  assetBase: '/ui/',
  canvasKitBaseUrl: '/ui/canvaskit/',
  fontFallbackBaseUrl: '/ui/fonts/',
};

_flutter.loader.load({
  config,
  onEntrypointLoaded: async (initializer) => {
    const runner = await initializer.initializeEngine(config);
    await runner.runApp();
    document.getElementById('startup')?.remove();
  },
}).catch(() => {
  const status = document.getElementById('startup');
  if (status) status.textContent = '知余启动失败，请刷新页面重试。';
});
