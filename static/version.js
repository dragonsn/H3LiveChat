// The shipped page already identifies its build if the version request fails.
(async () => {
  try {
    const response = await fetch('/api/version', {cache: 'no-store', priority: 'low'});
    if (!response.ok) return;
    const {version} = await response.json();
    if (typeof version === 'string' && /^\d+(?:\.\d+){3}$/.test(version)) {
      document.getElementById('appVersion').textContent = 'v' + version;
    }
  } catch {
    // Keep the local label. Version lookup is independent of call connectivity.
  }
})();
