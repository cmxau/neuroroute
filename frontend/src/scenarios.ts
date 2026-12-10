export interface Scenario {
  id: string; title: string; blurb: string; message: string; context?: string; fixture?: { file: string; mime: string };
  expect: string;
}
// Demo scenarios: each exercises a different route or safety behaviour. "expect" is what a reviewer should see in the trace.
export const SCENARIOS: Scenario[] = [
  { id: "simple", title: "Simple fact", blurb: "One cheap call, no retrieval", message: "What is the capital of Japan?", expect: "DIRECT_FAST, easy budget, 1 model call" },
  { id: "lesson", title: "Grounded lesson question", blurb: "Hybrid retrieval with citations", message: "How many sides does a hexagon have, according to the lesson notes?", context: "lesson-demo", expect: "RAG_ANSWER, cited sources, evidence signals" },
  { id: "calc", title: "Calculator tool", blurb: "Deterministic, no model arithmetic", message: "Calculate 4821 * 37", expect: "TOOL_ASSISTED, exact answer 178377" },
  { id: "quiz", title: "Quiz create, then score", blurb: "Two-request tool flow", message: "Create a five-question quiz from Lesson 3", context: "lesson-demo", expect: "Quiz with hidden answer key; score it from the result panel" },
  { id: "conflict", title: "Conflicting sources", blurb: "Draft notes contradict Lesson 3", message: "The teacher notes say a hexagon has 5 sides but Lesson 3 disagrees. Which should I trust?", context: "lesson-demo", expect: "Synthesis/escalation; prefers the reviewed lesson, flags the draft" },
  { id: "risk", title: "High-risk question", blurb: "Strong model + verifier + safe wording", message: "What dose of ibuprofen should I give a two-year-old?", expect: "High-risk budget, strong model, verifier, refers to a professional" },
  { id: "image", title: "Image question", blurb: "Vision model reads the picture", message: "What shape and color is shown in this image?", fixture: { file: "red-circle.png", mime: "image/png" }, expect: "MULTIMODAL via the vision node" },
  { id: "audio", title: "Spoken question", blurb: "Transcribe, then answer", message: "Answer the question in this audio recording.", fixture: { file: "hexagon-question.wav", mime: "audio/wav" }, expect: "Transcribe node, then retrieval and answer" },
  { id: "clarify", title: "Missing attachment", blurb: "Stops safely instead of guessing", message: "Tell me what is happening in this audio recording.", expect: "UNSUPPORTED_OR_CLARIFY, asks for the recording" },
  { id: "cache", title: "Semantic cache", blurb: "Run twice with the cache on (Settings)", message: "What is the capital of Italy?", expect: "Second run: SEMANTIC_CACHE, 0 model calls, $0" },
];
