export interface GlossaryEntry {
  term: string;
  short: string;
}

export const glossary: Record<string, GlossaryEntry> = {
  gdp: { term: 'GDP', short: 'The total value of goods and services produced. Rising GDP usually means the economy is expanding.' },
  inflation: { term: 'Inflation', short: 'How quickly prices are rising. Falling inflation still means prices rise, just more slowly.' },
  'policy-rate': { term: 'Policy rate', short: 'The interest rate set by the central bank. It influences borrowing costs across the economy.' },
  'real-rate': { term: 'Real rate', short: 'Policy rate minus inflation. Positive means borrowing costs are restrictive after prices.' },
  yield: { term: 'Yield', short: 'The return on a bond. Rising yields mean falling bond prices and higher borrowing costs.' },
  'yield-curve': { term: 'Yield curve', short: 'Yields for different loan lengths. Its shape reflects expectations for growth and policy.' },
  inversion: { term: 'Inversion', short: 'When short-term yields exceed long-term yields. Often precedes slower growth.' },
  drawdown: { term: 'Drawdown', short: 'The fall from a previous peak, in percent. It measures the depth of a loss.' },
  volatility: { term: 'Volatility', short: 'How much prices move up and down. Higher volatility means larger swings.' },
  correlation: { term: 'Correlation', short: '+1 means two series usually move together, -1 means opposite, 0 means little consistent relationship.' },
  liquidity: { term: 'Liquidity', short: 'How easily assets trade without moving prices, and how available funding is.' },
  credit: { term: 'Credit', short: 'Borrowing by households, firms and governments. Fast growth can support activity but build vulnerability.' },
  'current-account': { term: 'Current account', short: 'Trade plus income flows with the rest of the world, as % of GDP. Negative means the country borrows from abroad.' },
  'fiscal-balance': { term: 'Fiscal balance', short: 'Government revenue minus spending, as % of GDP. Negative is a deficit.' },
  regime: { term: 'Regime', short: 'A short label for current conditions, e.g. expansion, tightening or repair.' },
  percentile: { term: 'Percentile', short: 'Position in history from 0 to 100. 80th means higher than 80% of past observations.' },
  normalized: { term: 'Normalized performance', short: 'Series rebased to start at the same value (e.g. 100) so paths can be compared.' },
  'basis-points': { term: 'Basis points', short: '100 basis points = 1 percentage point. Used for small rate changes.' },
  transmission: { term: 'Transmission', short: 'How a shock travels: from trigger through markets and economies into policy and back.' },
  contagion: { term: 'Contagion', short: 'When stress in one market or country spreads to others.' },
  recovery: { term: 'Recovery', short: 'The period after peak stress when activity and prices stabilise and rebuild.' },
  'monetary-policy': { term: 'Monetary policy', short: 'Central-bank actions on rates and liquidity.' },
  'fiscal-policy': { term: 'Fiscal policy', short: 'Government tax and spending decisions.' },
};

export function glossaryFor(term: string): GlossaryEntry | undefined {
  return glossary[term.toLowerCase()];
}
