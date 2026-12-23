# Council Evaluation — Corma

- **Source**: `thesaasnews`
- **Slug**: `corma-raises-60m-seed`
- **Session**: `20261222T031701Z_council_504ba484`
- **Consensus Score**: 12 / 100 (mean=12.7, spread=4)
- **Consensus Verdict**: Corma is disqualified: the dossier shows no verifiable product, pricing, customer, or workflow surface to reproduce, and defensive cybersecurity AI carries a trust and compliance burden a solo operator cannot clear in 48 hours.
- **Verified Judges**: 3 / 3
- **Evaluated At**: 2026-12-22T03:17:25Z

## Judge Scores

| Model | Backend | Status | Score | Tier | 48h | Latency | Verdict |
| --- | --- | --- | :---: | --- | :---: | ---: | --- |
| `opencode:opencode/nemotron-3.5-lightning-free` | opencode | ok | 15 | Disqualified | no | 8.8s | Not viable: defensive cybersecurity AI requires specialized domain expertise, compliance certification, and trust that a solo beginner cannot bootstrap in 48 hours |
| `opencode:opencode/deepseek-v4.1-flash-free` | opencode | ok | 11 | Disqualified | no | 4.4s | A $60M Sequoia-backed 'frontier defensive cybersecurity AI lab' with no public product, pricing, customers, or reviews offers no reproducible, sellable surface for a solo beginner agency. |
| `opencode:opencode/mimo-v2.6-flash-free` | opencode | ok | 12 | Disqualified | no | 16.1s | A well-funded cybersecurity AI lab whose product, mechanics, and pricing are entirely absent from the dossier, leaving nothing a solo beginner could reproduce or sell. |

## Chair Synthesis (`opencode:opencode/deepseek-v4.1-flash-free`)

# Council Synthesis — Corma

## Consensus

All three judges converge without dissent: **Disqualified**. No judge found a reproducible 48-hour path, and none proposed a service offer. Scores cluster tightly (15 / 11 / 12 — a 4-point spread), which is a sign of genuine agreement rather than collapsed independent reasoning: the three arrived at the same conclusion via slightly different routes.

## Where the judges actually agree

1. **No product surface exists in the dossier.** Two judges (deepseek, mimo) anchor their verdict almost entirely on this: no public product, pricing, customers, workflow, or reviews. This is the strongest and most checkable claim in the set.
2. **Frontier security R&D is not beginner-reproducible.** All three treat deep threat-intelligence, research, and credentialing requirements as an insurmountable barrier within 48 hours.
3. **Trust is the product.** Defensive cybersecurity sells on credibility (certifications, references, incident history) — precisely the asset a new entrant cannot manufacture quickly.

## Real disagreements (minor, but worth naming)

- **Different load-bearing arguments.** nemotron rests on *capability/compliance* ("security expertise, threat-intelligence integration, compliance scaffolding"). deepseek and mimo rest on *evidence absence* ("zero verifiable product or buyer evidence"). These are not the same critique: one says "even with full information, a beginner couldn't do this"; the others say "we have no information at all." The second is more defensible because it doesn't require assuming the user's skill level.
- **Score calibration.** nemotron's 15 is the outlier — mildly generous relative to the other two, consistent with it reasoning about the *category* rather than the *dossier*. deepseek (11) is the strictest, reasoning purely from absence of evidence.

## Unsupported assumptions to flag

- **deepseek's "$60M Sequoia-backed"** — a specific funding and investor claim not established by the provided materials. If true it strengthens the "not replicable" case, but it should not be treated as verified. It also cuts both ways: heavy funding implies a real company with real resources, not necessarily a real *sellable* surface.
- **"Solo beginner" framing** — nemotron and mimo both assume the operator's skill level. The dossier does not establish this. The verdict survives without the assumption (the evidence gap alone disqualifies), so the conclusion is robust, but the reasoning is over-specified.
- **"Frontier lab" characterization** — all three use this label; none substantiate it. It's plausible but inherited, not demonstrated.

## Chair's ruling

The verdict does not depend on the contested claims. Strip out the funding figure, the "frontier lab" label, and the beginner assumption, and the core finding still stands: **there is no verifiable product, buyer, or pricing surface to reproduce or resell.** Absence of evidence is decisive here because the entire premise of a 48-hour agency offer requires a concrete, observable mechanism to copy.

I adopt the stricter evidence-based framing (deepseek/mimo) over the capability-based one (nemotron), while keeping nemotron's useful point that *even if* details emerged, the compliance and trust burden would remain a second, independent disqualifier. Score set at 12 — the median of the panel, reflecting a marginally stronger case than the strictest judge allowed but well below any viable threshold.

```json
{
  "score": 12,
  "verdict": "Corma is disqualified: the dossier shows no verifiable product, pricing, customer, or workflow surface to reproduce, and defensive cybersecurity AI carries a trust and compliance burden a solo operator cannot clear in 48 hours.",
  "can_reproduce_48h": false,
  "agency_tier": "Disqualified",
  "primary_risk": "Zero verifiable product, buyer, or pricing evidence, compounded by a domain that requires security expertise, threat data, and credentials a new entrant cannot credibly supply.",
  "target_service_offer": "N/A"
}
```

## Full Critique — `opencode:opencode/nemotron-3.5-lightning-free`

**Evaluation: Corma**

Corma presents as a "frontier defensive cybersecurity AI lab" that raised $60M in a Seed round led by Sequoia Capital (August 10, 2026). The website detects only "Team" and "Enterprise" pricing tiers with no public pricing disclosed. Critically, no product page content, case studies, customer references, or user reviews are available—partly because the site is unreachable, bot-blocked, or uncached.

The core value proposition is defensive cybersecurity AI. This domain demands deep security expertise, threat-intelligence integration, compliance scaffolding (SOC 2, ISO 27001, etc.), and substantial compute/resources. A solo beginner cannot replicate or meaningfully repackage this capability in 48 hours. The $60M funding round underscores the capital intensity and complexity of the space; there is no "quick clone" pathway. Without product details, go-to-market evidence, or a discernible sales model, any agency attempt would lack credibility, compliance footing, and a defensible value claim. Selling a "high-ticket" service built on such foundations would be practically impossible for a newcomer.

**Score: 15/100** — the opportunity is effectively closed to a solo beginner agency due to the specialized, capital-intensive nature of the domain and the complete absence of reproducible, packageable assets.

```json
{
  "score": 15,
  "verdict": "Not viable: defensive cybersecurity AI requires specialized domain expertise, compliance certification, and trust that a solo beginner cannot bootstrap in 48 hours",
  "can_reproduce_48h": false,
  "agency_tier": "Disqualified",
  "primary_risk": "Cybersecurity AI domain demands security expertise, threat-intelligence integration, and compliance scaffolding far beyond a beginner's capability",
  "target_service_offer": "N/A"
}
```

## Full Critique — `opencode:opencode/deepseek-v4.1-flash-free`

## Corma — Analyst Evaluation

**What the dossier actually proves:** almost nothing about the product. We have a publisher-reported $60M seed (Aug 10, 2026) led by Sequoia with Khosla and Coatue, a self-description as "the first frontier defensive cybersecurity AI lab," and a category tag of Cybersecurity. The article text is empty ("No article text available"), so the round itself is unverified.

**Product evidence:** none. No product page cached, no case studies, no customers, no reviews, no testimonials. Pricing is unpublished, only "Team" and "Enterprise" tiers are detected, and the sales model is explicitly "Undetermined / hidden."

**Reproducibility in 48 hours: false.** A "frontier defensive cybersecurity AI lab" backed by $60M implies proprietary threat models, security research talent, and detection data — none of which a solo beginner can stand up in two days. There is no visible, narrow workflow to clone.

**Sellability:** the buyer economics are unknowable. Hidden enterprise pricing plus zero proof points means an agency cannot price, position, or demo a comparable offer. Selling "defensive cybersecurity AI" to security buyers without credentials is a trust problem money can't shortcut for a solo operator.

**Verdict:** a well-funded research lab with an opaque, unverifiable surface. Not an agency opportunity — it's a competitor-adjacent deep-tech play. Disqualified.

```json
{
  "score": 11,
  "verdict": "A $60M Sequoia-backed 'frontier defensive cybersecurity AI lab' with no public product, pricing, customers, or reviews offers no reproducible, sellable surface for a solo beginner agency.",
  "can_reproduce_48h": false,
  "agency_tier": "Disqualified",
  "primary_risk": "Zero verifiable product or buyer evidence; frontier security AI requires deep research, threat data, and credentials a solo operator cannot replicate or credibly sell.",
  "target_service_offer": "N/A"
}
```

## Full Critique — `opencode:opencode/mimo-v2.6-flash-free`

The dossier is nearly empty of product evidence. Corma has strong funding signals — a $60M seed led by Sequoia with Khosla and Coatue (Aug 10, 2026) — but funding is not product. The dossier explicitly states no product page content was fetched, no case studies, no reviews, and no public pricing (only Team/Enterprise tiers detected). The category "Cybersecurity" plus a vague label ("frontier defensive cybersecurity AI lab" in the source URL) tells us nothing about the actual mechanism, workflow, or deliverable.

Core question: can a solo beginner reproduce the core value in 48 hours? Unknown and unverifiable — with zero description of how the product works, there is nothing to reproduce. "Frontier defensive cybersecurity AI lab" implies proprietary research, frontier-model work, and heavy R&D that a beginner cannot clone in any timeframe, let alone 48 hours. The absence of a product description is itself disqualifying evidence for reproduction feasibility.

What could be packaged: essentially nothing specific. The only vaguely sellable angle would be generic AI-security auditing, but the dossier provides no basis for that claim tied to Corma.

The primary risk is total opacity: we are scoring a brand name and a cap-table, not a product or a market.

```json
{
  "score": 12,
  "verdict": "A well-funded cybersecurity AI lab whose product, mechanics, and pricing are entirely absent from the dossier, leaving nothing a solo beginner could reproduce or sell.",
  "can_reproduce_48h": false,
  "agency_tier": "Disqualified",
  "primary_risk": "Zero product, workflow, or pricing evidence; frontier-security R&D is not reproducible by a beginner.",
  "target_service_offer": "N/A"
}
```
