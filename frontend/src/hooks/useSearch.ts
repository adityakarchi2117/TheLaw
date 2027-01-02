import { useEffect, useState } from "react";
export function useSearch(value: string) {
  const [query, set] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => set(value), 200);
    return () => clearTimeout(t);
  }, [value]);
  return query;
}
