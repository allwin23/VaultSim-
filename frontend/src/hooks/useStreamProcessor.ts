"""useStreamProcessor hook"""

export function useStreamProcessor() {
  return {
    processStream: (stream: any) => Promise.resolve(""),
  };
}
