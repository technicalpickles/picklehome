// Checks the two search keys nothing else exercises: Gemini (rollback only) and Brave
// (the shim's fallback). Runs inside the gateway container, which holds the Gemini key:
//
//   ssh picklelab docker exec -i openclaw-openclaw-1 node --input-type=module - \
//     < homelab/services/openclaw/check-keys.mjs
//
// Prints a verdict per key and exits 0 only when both are OK or THROTTLED. Never prints a
// key or an API's error message, which can quote the key. The Gemini fingerprint (start
// of a SHA-256) shows whether the container picked up a new value.
//
// Gemini: GET /v1beta/models needs a valid key and names no model that could be retired.
// Statuses: https://aistudio.google.com/docs/api-errors, reasons: ErrorReason in
// https://github.com/googleapis/googleapis/blob/master/google/api/error_reason.proto
import { createHash } from "node:crypto";

const get = async (url, headers = {}) => {
  const res = await fetch(url, { headers, signal: AbortSignal.timeout(30_000) });
  return { http: res.status, body: await res.json().catch(() => ({})) };
};

async function gemini() {
  const key = process.env.GEMINI_API_KEY;
  if (!key) return ["BAD", "GEMINI_API_KEY is not set"];
  const { http, body } = await get("https://generativelanguage.googleapis.com/v1beta/models?pageSize=1", {
    "x-goog-api-key": key,
  });
  const reason = body.error?.details?.find((d) => d.reason)?.reason;
  const detail = [
    `HTTP ${http}`, body.error?.status, reason,
    `fingerprint ${createHash("sha256").update(key).digest("hex").slice(0, 8)}`,
  ].filter(Boolean).join(" ");
  if (http === 200) return ["OK", detail];
  if (http === 429) return ["THROTTLED", detail];
  // A bad key is a 400 here, but so are other mistakes, so go by the reason.
  if (http === 401 || http === 403 || reason === "API_KEY_INVALID") return ["BAD", detail];
  return ["UNKNOWN", detail];
}

async function brave() {
  // backend=brave skips Ollama. The query is unique because the shim caches answers.
  const { http, body } = await get(`http://search-shim:8080/search?format=json&backend=brave&q=weather+${Date.now()}`);
  const kind = body.backends?.[0]?.kind;
  const detail = [`HTTP ${http}`, kind].filter(Boolean).join(" ");
  if (http === 200) return ["OK", detail];
  if (kind === "rate_limit") return ["THROTTLED", detail];
  return [kind === "auth" ? "BAD" : "UNKNOWN", detail];
}

for (const [name, check] of [["gemini", gemini], ["brave", brave]]) {
  const [verdict, detail] = await check().catch((err) => ["UNKNOWN", err.cause?.code ?? err.name]);
  console.log(`${name.padEnd(7)} ${verdict.padEnd(9)} ${detail}`);
  if (verdict !== "OK" && verdict !== "THROTTLED") process.exitCode = 1;
}
