# Tradeoffs

**SQLite over PostgreSQL** 
Since this is a local assignment and not production - no Docker dep for local dev. 
The schema is Postgres-compatible so switching to Postgres is straight-forward. 

**One centroid per topic**
A centroid is just the embedding vector for a topic's description string, a fixed point in vector space
that represents what that topic "sounds like" to MiniLM. 
Each topic's description are encoded once on startup and keep the vectors in memory. 
On every `/protect` request I encode the prompt and measure cosine similarity against each centroid,
and whichever topic is closest wins, if it passes the threshold.

I chose this over calling the LLM every time because it's local, fast (~10ms vs ~1200+ms for llm), and needs no API call.
The weakness is one string per topic is a thin representation and a richer centroid would avg embeddings across many
example prompts. Single-string works here because the four topics have distinct enough vocabulary, but it'd break down 
on overlapping or niche topics.

**Cosine threshold choice**
I decided on a heuristic of 0.35 which I approximated as an initial threshold guess.
The `confidence_mismatch` audit field is then used for calibrating it properly later.

**Cache key used is sha256(prompt + policy_id)**
policy_id included so the same prompt under different policies doesn't share an entry, and so PATCH can invalidate by policy. 
Cost: templated pipelines with one shifting field miss every time.

**Rate limiting** 
I've addressed rate limiting per policy, but not per client.
I didn't add an auth layer at this scope, so policy_id is the main identity I'm using.
using sliding window + token bucket to prevent bursts on the LLM proxy.

**No auth** 
This I didn't build it. Everything is currently unauthenticated. Would be the first thing to deal with if I had more time

**LLM proxy goes down** 
`/detect` 502s immediately, and `/protect` works only if MiniLM passes the threshold. 
No circuit breaker or retry queue, this kills the whole deal.

**`rate_limit_log` has no TTL**
rows accumulate all the time, correctness is fine (window only looks back 60s) but the table grows unbounded.
That would change on production.
