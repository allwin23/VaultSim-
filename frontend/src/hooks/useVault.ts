"""useVault hook"""

export function useVault() {
  return {
    encrypt: (data: string) => Promise.resolve(""),
    decrypt: (encrypted: string) => Promise.resolve(""),
  };
}
