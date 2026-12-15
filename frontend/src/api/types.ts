export type Level = 1 | 2 | 3;
export const LEVELS: { value: Level; label: string }[] = [
  { value: 1, label: "Beginner" },
  { value: 2, label: "Intermediate" },
  { value: 3, label: "Advanced" },
];

export interface User {
  id: number;
  email: string;
  display_name: string;
  role: "learner" | "admin";
  preferred_level: Level | null;
  interests: string[];
}

export interface CourseCard {
  slug: string;
  title: string;
  provider: string;
  difficulty: string | null;
  rating: number | null;
  url: string;
  domain: string | null;
  category: string | null;
  n_reviews: number;
  share_positive: number | null;
  snippet?: string;
  saved_at?: string;
}

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface Aspect {
  aspect: string;
  mentions: number;
  reviews: number;
  share_positive: number;
  share_negative: number;
}

export interface ReviewSummary {
  n_reviews: number;
  avg_stars?: number;
  stars?: Record<string, number>;
  star_share_positive?: number;
  star_share_negative?: number;
  model_share_positive?: number | null;
  model_share_neutral?: number | null;
  model_share_negative?: number | null;
  model_version?: string | null;
  aspects?: Aspect[];
}

export interface CourseDetail extends CourseCard {
  description: string;
  difficulty_rank: number | null;
  rating_status: string;
  is_active: boolean;
  has_encoding_loss: boolean;
  domain_slug: string | null;
  category_slug: string | null;
  skills: string[];
  reviews: ReviewSummary;
  saved: boolean;
}

export interface Review {
  id: string;
  text: string;
  rating: number;
  language: string;
  star_sentiment: Sentiment;
  model_sentiment: Sentiment | null;
  confidence: number | null;
}

export type Sentiment = "negative" | "neutral" | "positive";

export interface Category {
  slug: string;
  name: string;
  courses: number;
  categories: { slug: string; name: string; courses: number }[];
}

export interface Recommendation {
  course: CourseCard;
  score: number;
  components: Record<string, number>;
  reasons: string[];
  matched_skills: string[];
}

export interface RecommendationsResponse {
  items: Recommendation[];
  meta: {
    retrieval: string;
    retrieval_version: string | null;
    sentiment_source: string;
    explanation_source: string;
    latency_ms: number;
  };
}

export interface ExplainResponse {
  summary: string | null;
  items: { slug: string; explanation: string; source: "llm" | "template" }[];
  meta: {
    explanation_source: "llm" | "mixed" | "template";
    model: string;
    latency_ms: number;
    cached: boolean;
    validation: { rejected: string[]; codes: string[] };
  };
}

export interface ReviewInsights {
  available: boolean;
  reason?: string;
  overview?: string;
  strengths?: { point: string; evidence: string[] }[];
  concerns?: { point: string; evidence: string[] }[];
  evidence?: { id: string; text: string; stars: number; sentiment: Sentiment }[];
  meta?: { source: "llm" | "mixed" | "template"; model: string; latency_ms: number; cached: boolean; n_reviews: number; excerpts_considered: number };
}
