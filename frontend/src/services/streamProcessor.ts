"""Stream processor service"""

export const StreamProcessor = {
  process: (stream: any) => Promise.resolve(""),
  intercept: (data: any) => ({}),
};
