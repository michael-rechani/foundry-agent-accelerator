"""The one benchmark engine core the Lab and the offline experiment runner share.

- `datasets`: the library cases and the list prices, one copy each, and the case model (inputs and turns).
- `pricing`: list-price cost of a model call or a conversation, and run estimates.
- `targets`: what a target returns for one question, and how a failed question is classified.
- `results`: one configuration's attempts rolled into one report result.
- `runner`: the one run loop. It asks every case once per repeat through a target adapter, resumes, retries a busy
  model and classifies failures; each caller adds its own rules as a `Policy`.
- `streaming`: time to first token from a streamed reply; a reply that wasn't streamed has none (not 0).

The outcome names and pass-rate denominators are in `scoring_contract`, the answer checks in `case_scoring` and the
verdict rules in `verdict_rules`. The package ships in the Lab image. `evaluations/` imports it from `workbench/`,
so nothing here may need the Lab's web-server dependencies.
"""
