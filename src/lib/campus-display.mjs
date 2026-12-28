// Display corrections only. Keep the original assets and credit records intact.
export function campusDisplay(id, hash) {
  if (id === 'Q1136829' && hash === '627514a2898abf8bca395ea88adb6674a5493b9ed1e633c0fb3112fa6e42dfe3') return 'omit';
  if ((id === 'Q1134606' && hash === 'f1d41aeccaeb9487ef23db1dfeee4b0b983510f4a22b8dee19c414db31741780') ||
      (id === 'Q758659' && hash === '350b106d6168ea41ad8a78847b2b72facd7eeec8a933d94a66ae5f80a3db42c9')) return 'clockwise';
  return 'normal';
}
