export type Kind = "passage" | "facts" | "list" | "relation";
export type Show = "groups" | "species" | "breeds" | "genera";

export interface Animal {
  id: string;
  name: string;
  scientific?: string | null;
  rank: string;
  status?: string | null;
  extinct?: boolean;
  picture?: string | null;
  species: number;
}

export interface AnimalDetails extends Animal {
  aliases?: string[];
  extinct_species?: number;
  source: string;
  places: string[];
  habitats: string[];
  food: string[];
  breeds: number;
  parts: number;
  lineage: Animal[];
  about?: StoredRecord | null;
}

export interface StoredRecord {
  record_id: string;
  collection: string;
  dimensions: number;
  vector_start: number[];
  passage_id: string;
  animal_id: string;
  title: string;
  section: string;
  text: string;
  url: string;
  revision: number;
}

export interface EvidenceData {
  animal?: string;
  group?: string;
  name?: string;
  show?: Show;
  total?: number;
  status?: string | null;
  place?: string | null;
  extinct?: boolean | null;
  count_by?: string;
  counts?: { id: string | null; name: string; count: number }[];
  common?: Animal;
  first?: Animal[];
  second?: Animal[];
  revision?: number;
}

export interface Evidence {
  kind: Kind;
  title: string;
  text: string;
  sources: { title: string; url: string }[];
  ids: string[];
  record: string | null;
  data: EvidenceData;
  score: number;
}

export interface StepEvent {
  type: "step";
  node: string;
  detail: string;
  ms: number;
  tool?: string;
}

export interface ChoiceEvent {
  type: "choice";
  run_id: string;
  question: string;
  options: { id: string; label: string }[];
}

export interface ResultEvent {
  type: "result";
  status: "answered" | "not_found" | "off_topic" | "unverified" | "budget" | "error";
  answer: string;
  evidence: Evidence[];
  llm_calls: number;
  cost_usd: number;
  seconds: number;
  cached: boolean;
  hidden?: string[];
  model?: string;
}

export type ServerEvent = StepEvent | ChoiceEvent | ResultEvent | { type: "error"; message: string };

export interface Exchange {
  id: number;
  question: string;
  hide: string[];
  steps: StepEvent[];
  choice?: ChoiceEvent;
  result?: ResultEvent;
  error?: string;
}

export interface Turn {
  question: string;
  answer: string;
}

export interface Status {
  ready: { graph: boolean; passages: boolean };
  passages: number;
  species: number;
  extinct_species: number;
}

export interface CustomAnimal {
  id: string;
  name: string;
  group: string;
}
