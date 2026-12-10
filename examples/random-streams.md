# Reproduce the random stream comparison

Start VU using the [README](../README.md). In the lab, choose weather insertion (插入一段天气), seed 12, and 32 samples. Select Run comparison (运行比较).

| Random stream | Samples with changes outside the edited paragraph | Role identity failures | Sampling addresses |
| --- | ---: | ---: | ---: |
| Whole story | 32/32 | 0/32 | 1 |
| Per paragraph | 0/32 | 0/32 | 6 |

Select the first market witness (集市). In the follow-up select Find a change that affects an existing sentence (找出会影响原句的改动). With a fixed sentence, 0/32 samples change an existing sentence in the target paragraph under either mode. With a one-rule tag, the tag consumes a draw and the results are 30/32 for per-paragraph streams and 0/32 for per-sentence streams. Including sampling address count as another criterion brings the 6-address paragraph approach and the 11-address sentence approach back onto the same nondominated frontier.

The experiment measures changes to this grammar and the address count. It does not measure runtime cost or generalize to every text edit. Reproduce the lab calculation without the browser using `node web/verify_lab.mjs` after installing dependencies.
