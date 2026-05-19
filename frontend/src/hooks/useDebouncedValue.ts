import { useEffect, useState } from 'react';

/**
 * Returns a value that only updates after `delayMs` of input quiet.
 * Use to decouple a fast-changing input (e.g. a search field) from a
 * slow consumer (e.g. a network fetch).
 */
export function useDebouncedValue<T>(value: T, delayMs: number = 300): T {
  const [debounced, setDebounced] = useState(value);

  useEffect(() => {
    const id = setTimeout(() => setDebounced(value), delayMs);
    return () => clearTimeout(id);
  }, [value, delayMs]);

  return debounced;
}
