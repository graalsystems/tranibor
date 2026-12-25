# 0381 — A reranking model may order a search's passages, off until a deployment names one and an organisation admits it

- **Status**: proposed, 2026-12-24, for the mechanism, which is off by default. Where such a model runs is each
  deployment's choice and is not decided here
- **Concerns**: `apps/api/src/tranibor_api/knowledge/index.py` (`search`, `evaluate`), a new `knowledge/rerank.py`,
  three settings, the usage `rerank` of `tranibor_core.models.USAGES` and of the model catalogue
  ([ADR 0060](0060-a-gateway-agnostic-model-catalogue.md)), the field `reranked` of a search's answer and of an eval's result (a
  `contract-change`), the data policy's report; builds on [ADR 0051](0051-knowledge-bases.md) (the index),
  [ADR 0005](0005-adapters-and-fakes.md) (a fake per integration) and
  [ADR 0351](0351-data-classes-bound-the-model-a-run-may-use.md) (a base's data class bounds the model that reads it)

## Context

The built-in index ranks by words and by meaning, and fuses the two. Neither reads the question and a passage
together. A reranking model does: it scores each pair, which is too slow for a whole base and cheap for ten passages.

Measured on 2026-12-24 on the answers of two production bases, 39 questions in two languages, 42 expected
documents. "Found" is among the first five documents, "first" is the first answer. Each document has one seat (S88-34).

| Order of the passages | Parameters | Passages read | Found | First |
|:--|--:|--:|--:|--:|
| The fusion alone | | | 90 % | 62 % |
| mmarco-mMiniLMv2-L12-H384-v1 | 118 M | 20 | 95 % | 87 % |
| the same | 118 M | 10 | 93 % | 85 % |
| bge-reranker-v2-m3 | 568 M | 20 | 93 % | 82 % |
| the same | 568 M | 10 | 93 % | 79 % |
| bge-reranker-base, passages whole | 278 M | 20 | 90 % | 67 % |

Passages are cut at 800 characters, except on the last line. One question is 2.6 points: this set does not tell the
two best models apart, and puts both clearly above the fusion. The gain is in the first answer, the one an agent
reads first; the documents found were nearly all there already.

On a busy desktop machine without its graphics card, ten passages cost the small model about 3 seconds of processor
time quantised to 8 bits, and 10 seconds as published. The larger one did not answer 20 whole passages in 100 seconds.

The small model was also called through a gateway (LiteLLM 1.108.12 in front of Text Embeddings Inference 1.8), with
the client of decision 2: 14 first answers right of 15. That chain **refused every passage when one was over 512
tokens**: the gateway tells the server not to cut and has no setting for it.

## Decision

1. **A step between the fusion and the seats.** The model reads the best passages of the fusion (10 by default)
   and orders them; the passages it did not read follow in the fusion's order. Each document then takes one seat. The
   scores shown stay the fusion's: a model's score is on a scale of its own.
2. **Off by default, named by the deployment.** `TRANIBOR_KNOWLEDGE_RERANK_MODEL` is empty, and a search then does
   exactly what it did. The model is a name of the gateway, called on `/v1/rerank`: Tranibor holds no
   provider's key and no provider's code, as for every other model. A passage is cut at 800 characters and the question
   at 400 before they are sent, so that they fit the 512 tokens of a small reranker.
3. **Admitted by the organisation.** The model reads passages, so it needs an entry in the organisation's catalogue
   even in `open` mode, enabled, priced, with the usage `rerank`, and its data handling must satisfy the class of
   **every** base searched, whatever the data policy's mode, as for OCR
   ([ADR 0354](0354-a-pdf-page-without-text-is-read-by-ocr-on-a-base-that-allows-it.md) §6). One base that refuses it
   means that nothing is sent. A model the gateway lists with the mode `rerank` arrives with that usage alone.
4. **Never a reason for a search to fail.** Refused, unreachable, slower than the deadline (3 seconds, one try), or
   answering without a finite score for every passage: the search answers as it would without the model, and logs why.
5. **Said.** `reranked` tells whether a model ordered an answer, and whether one ordered every answer of an
   eval: two evals are comparable only when it is the same.
6. **The built-in index only.** An external index keeps its own order.

## Consequences

- A search waits for one more call: at worst the deadline, on every search while the model is down. The log says so.
- The call is billed on the platform's key at the gateway, like the embedding of the question; Tranibor's ledger
  does not book it.
- A model that is up and orders badly is not detected by the platform: only the base's eval shows it, before and after.
- Changing the model needs no reindexing.

## Alternatives discarded

- **Asking a chat model to order the passages**: slower, dearer by orders of magnitude, and its answer has to be parsed.
- **Running the model inside the API**: half a gigabyte of runtime and seconds of processor in the process that serves
  the console.
- **Moving the bases to an external index that reranks**: measured the same day, with the same reranker, it found
  88 % and put 74 % first. The reranker brings the gain, not the index.
- **On by default when the gateway lists a reranker**: a base's passages would start going to a model nobody chose
  for that.
- **A setting per base**: the class of the base already says which model may read it.
