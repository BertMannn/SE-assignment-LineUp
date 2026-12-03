declare const httpsOrigin: unique symbol;
export type ApiOrigin = string & { readonly [httpsOrigin]: true };

export type ApiConfig =
  | { kind: 'ready'; origin: ApiOrigin }
  | { kind: 'missing' | 'invalid' };

export function validateApiOrigin(value: string | undefined): ApiConfig {
  const input = value?.trim();
  if (!input) {
    return { kind: 'missing' };
  }

  // Accept an origin only, optionally followed by a single slash.
  if (!/^https:\/\/[^/?#@\\\s%]+\/?$/i.test(input)) {
    return { kind: 'invalid' };
  }

  try {
    const url = new URL(input);
    if (url.protocol === 'https:' && url.hostname) {
      return { kind: 'ready', origin: url.origin as ApiOrigin };
    }
  } catch {
    return { kind: 'invalid' };
  }
  return { kind: 'invalid' };
}

export function readApiConfig(): ApiConfig {
  return validateApiOrigin(process.env.EXPO_PUBLIC_API_BASE_URL);
}
