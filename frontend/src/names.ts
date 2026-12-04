/** Whether two names are the same name: Wallets and Members are matched
 * ignoring case and the spaces around, as the server matches them. */
export const sameName = (a: string, b: string) =>
  a.trim().toLowerCase() === b.trim().toLowerCase()
