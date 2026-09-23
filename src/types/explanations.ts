export type ExplanationDepth = 'simple' | 'student' | 'analyst';

export interface SectionExplanation {
  id: string;
  route: string;
  section: string;
  simple: string;
  student: string;
  analyst: string;
  whatShows?: string;
  whyItMatters?: string;
  whatToNotice?: string;
  glossaryTerms?: string[];
  sourceContext?: string;
}

export interface ExplanationProvider {
  get(id: string): SectionExplanation | undefined;
  ids(): string[];
}
